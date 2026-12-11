"""Rule Registry & Assembler for declarative Xiangqi rule presets and overrides."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from xiangqi.core.adjudication import Adjudicator
from xiangqi.core.board import StandardBoard
from xiangqi.core.constants import STANDARD_INITIAL_FEN, sq

from .options import RULE_OPTIONS_SCHEMA, XiangqiRuleOptions

PROJECT_ROOT = Path(__file__).resolve().parents[4]
RULES_DIR = PROJECT_ROOT / "configs" / "rules"


@dataclass(frozen=True, slots=True)
class RulePresetSpec:
    rule_id: str
    display_name: str
    description: str
    default_options: dict[str, Any]


@dataclass(slots=True)
class AssembledRuleSet:
    rule_id: str
    display_name: str
    description: str
    options: XiangqiRuleOptions
    adjudicator: Adjudicator
    initial_fen: str
    config_hash: str
    warnings: list[str]


def _apply_handicap_to_board(board: StandardBoard, handicap: str) -> StandardBoard:
    if handicap == "none":
        return board
    # Remove Red's piece(s) from standard bottom rank (row 9)
    squares = board.squares.copy()
    if handicap == "left_horse":
        squares[sq(9, 1)] = 0
    elif handicap == "right_horse":
        squares[sq(9, 7)] = 0
    elif handicap == "two_horses":
        squares[sq(9, 1)] = 0
        squares[sq(9, 7)] = 0
    elif handicap == "left_rook":
        squares[sq(9, 0)] = 0
    return StandardBoard(squares, board.side_to_move, board.no_capture_plies, board.fullmove_number)


class RuleAssembler:
    def __init__(self, rules_dir: Path | None = None) -> None:
        self.rules_dir = rules_dir or RULES_DIR

    def list_presets(self) -> list[RulePresetSpec]:
        presets: list[RulePresetSpec] = []
        if self.rules_dir.exists():
            for fp in sorted(self.rules_dir.glob("*.yaml")):
                raw = yaml.safe_load(fp.read_text(encoding="utf-8")) or {}
                presets.append(
                    RulePresetSpec(
                        rule_id=str(raw["rule_id"]),
                        display_name=str(raw.get("display_name", raw["rule_id"])),
                        description=str(raw.get("description", "")),
                        default_options=dict(raw.get("options", {})),
                    )
                )
        if not presets:
            presets.append(
                RulePresetSpec(
                    rule_id="standard_xiangqi",
                    display_name="国标中国象棋",
                    description="标准 32 子国标竞赛规则",
                    default_options={},
                )
            )
        return presets

    def get_preset(self, rule_id: str) -> RulePresetSpec:
        for spec in self.list_presets():
            if spec.rule_id == rule_id:
                return spec
        raise KeyError(f"Unknown rule_id: {rule_id}")

    def validate_and_assemble(
        self,
        rule_id: str,
        overrides: dict[str, Any] | None = None,
        initial_fen_override: str | None = None,
    ) -> AssembledRuleSet:
        spec = self.get_preset(rule_id)
        merged: dict[str, Any] = {**spec.default_options, **(overrides or {})}
        if initial_fen_override:
            merged["initial_fen"] = initial_fen_override
        options = XiangqiRuleOptions.model_validate(merged)

        warnings: list[str] = []
        if options.hard_timeout_ms < options.move_time_budget_ms * 2:
            warnings.append("hard_timeout_ms 小于 move_time_budget_ms 的 2 倍，已自动放宽至 2.5 倍。")
            options = options.model_copy(
                update={"hard_timeout_ms": max(options.hard_timeout_ms, int(options.move_time_budget_ms * 2.5))}
            )

        # Validate FEN syntax and kings presence
        board = StandardBoard.from_fen(options.initial_fen)
        if board.king_sq[1] < 0 or board.king_sq[-1] < 0:
            raise ValueError("INVALID_FEN: 局面必须同时包含红帅与黑将")

        if options.handicap_preset != "none":
            if options.initial_fen != STANDARD_INITIAL_FEN:
                warnings.append("自定义 FEN 局面上启用让子预设时，仅对标准底线位生效。")
            board = _apply_handicap_to_board(board, options.handicap_preset)

        resolved_fen = board.to_fen()
        options = options.model_copy(update={"initial_fen": resolved_fen})

        adjudicator = Adjudicator(
            repetition_limit=options.repetition_limit,
            natural_limit_plies=options.natural_limit_plies,
            max_plies=options.max_plies,
            stalemate_is_loss=options.stalemate_is_loss,
            enable_perpetual_check_loss=options.enable_perpetual_check_loss,
            enable_perpetual_chase_loss=options.enable_perpetual_chase_loss,
            insufficient_material_draw=options.insufficient_material_draw,
        )

        canonical = json.dumps(
            {"rule_id": spec.rule_id, "options": options.model_dump()},
            sort_keys=True,
            ensure_ascii=False,
        )
        cfg_hash = "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()

        return AssembledRuleSet(
            rule_id=spec.rule_id,
            display_name=spec.display_name,
            description=spec.description,
            options=options,
            adjudicator=adjudicator,
            initial_fen=resolved_fen,
            config_hash=cfg_hash,
            warnings=warnings,
        )

    @staticmethod
    def options_schema() -> list[dict[str, Any]]:
        return RULE_OPTIONS_SCHEMA
