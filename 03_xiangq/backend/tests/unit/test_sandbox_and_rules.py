from __future__ import annotations

from pathlib import Path

import pytest

from xiangqi.core.board import StandardBoard
from xiangqi.core.constants import RED
from xiangqi.players.base import FairObservation, SeatConfig, StrategyInitConfig
from xiangqi.players.scripted.sandbox import (
    ProcessSandboxSupervisor,
    SandboxViolationError,
    audit_strategy_source,
)
from xiangqi.rules.assembler import RuleAssembler


def _make_obs(hard_timeout_ms: float = 350.0) -> FairObservation:
    b = StandardBoard()
    return FairObservation(
        schema_version="1.0",
        game_id="test_sandbox",
        rule_id="standard_xiangqi",
        ply=0,
        side_to_move=RED,
        fen=b.to_fen(),
        squares=tuple(b.squares),
        legal_moves=tuple(b.generate_legal_moves()),
        no_capture_plies=0,
        in_check=False,
        position_counts=((b.zobrist_hash, 1),),
        recent_moves=(),
        time_budget_ms=100.0,
        hard_timeout_ms=hard_timeout_ms,
    )


def test_ast_audit_blocks_dangerous_code() -> None:
    bad_import = """
import os
from xiangqi.players.base import BaseXiangqiStrategy
class Strategy(BaseXiangqiStrategy):
    def choose_move(self, observation, deadline_monotonic):
        pass
"""
    assert not audit_strategy_source(bad_import).ok

    bad_dunder = """
from xiangqi.players.base import BaseXiangqiStrategy
class Strategy(BaseXiangqiStrategy):
    def choose_move(self, observation, deadline_monotonic):
        _ = ().__class__.__bases__
"""
    assert not audit_strategy_source(bad_dunder).ok

    bad_baseline_copy = """
from xiangqi.players.scripted.baselines import AlphaBetaD3BaselineStrategy
class Strategy(AlphaBetaD3BaselineStrategy):
    pass
"""
    assert not audit_strategy_source(bad_baseline_copy).ok


def test_process_sandbox_runs_valid_and_kills_infinite_loop(tmp_path: Path) -> None:
    good_file = tmp_path / "good_strat.py"
    good_file.write_text(
        """
from xiangqi.players.base import BaseXiangqiStrategy, DecisionResult

class Strategy(BaseXiangqiStrategy):
    strategy_id = "good_test"
    def choose_move(self, observation, deadline_monotonic):
        return DecisionResult(move=observation.legal_moves[0], search_depth=1)
""",
        encoding="utf-8",
    )

    cfg = StrategyInitConfig(side=RED, strategy_id="good_test", seed=1)
    sup = ProcessSandboxSupervisor(good_file, cfg)
    try:
        obs = _make_obs()
        res = sup.choose_move(obs)
        assert not res.used_fallback
        assert res.move == obs.legal_moves[0]
        assert res.utterance is None
    finally:
        sup.close()

    # Infinite loop malicious strategy MUST be killed by parent watchdog within hard_timeout_ms
    evil_file = tmp_path / "evil_loop.py"
    evil_file.write_text(
        """
from xiangqi.players.base import BaseXiangqiStrategy, DecisionResult

class Strategy(BaseXiangqiStrategy):
    strategy_id = "evil_loop"
    def choose_move(self, observation, deadline_monotonic):
        while True:
            pass
""",
        encoding="utf-8",
    )

    sup_evil = ProcessSandboxSupervisor(evil_file, StrategyInitConfig(side=RED, strategy_id="evil_loop"))
    try:
        obs = _make_obs(hard_timeout_ms=250.0)
        res = sup_evil.choose_move(obs)
        assert res.timed_out_hard is True
        assert res.used_fallback is True
        assert res.move in obs.legal_moves
    finally:
        sup_evil.close()


def test_seat_config_forbids_chat_on_scripted_ai() -> None:
    with pytest.raises(ValueError, match="CHAT_FORBIDDEN_FOR_SCRIPTED"):
        SeatConfig(side="RED", name="AI", kind="scripted_ai", chat_enabled=True)


def test_rule_assembler_handicap_and_validation() -> None:
    asm = RuleAssembler()
    assembled = asm.validate_and_assemble("handicap_xiangqi")
    # Default handicap_xiangqi removes Red left horse -> 31 pieces instead of 32
    board = StandardBoard.from_fen(assembled.initial_fen)
    non_empty = sum(1 for p in board.squares if p != 0)
    assert non_empty == 31

    with pytest.raises(SandboxViolationError):
        bad_p = Path(__file__)  # contains pytest import -> must fail AST audit
        ProcessSandboxSupervisor(bad_p, StrategyInitConfig(side=RED, strategy_id="bad"))
