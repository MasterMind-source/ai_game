"""Automatic Mahjong rule assembler with safe rule_id allowlisting, granular overrides, and validation."""

from __future__ import annotations

import re
from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml

from majiang.rules.interfaces import AssembledRuleSet
from majiang.rules.options import SichuanRuleOptions, deep_merge_dict
from majiang.rules.presets.builtin import register_builtin_components
from majiang.rules.registry import RuleRegistry, default_registry

_SAFE_RULE_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


class RuleCompatibilityError(ValueError):
    """Raised when selected rule components conflict or miss required dependencies."""


class RuleAssembler:
    """Assembles a complete RuleSet from a YAML recipe or dict specification with optional overrides."""

    def __init__(self, registry: RuleRegistry | None = None) -> None:
        if registry is None:
            register_builtin_components(default_registry)
            self.registry = default_registry
        else:
            self.registry = registry

    def validate_spec(self, spec: dict[str, Any]) -> None:
        required = (
            "rule_id",
            "tile_set",
            "action_rules",
            "win_validator",
            "scoring",
            "round_flow",
        )
        missing = [key for key in required if key not in spec]
        if missing:
            raise RuleCompatibilityError(f"Rule spec missing required keys: {missing}")

        setup_phases = spec.get("setup_phases", [])
        options = spec.get("options", {})
        if "ding_que" in setup_phases and spec["tile_set"] != "tiles_108_suits":
            raise RuleCompatibilityError(
                "Component 'ding_que' requires 'tiles_108_suits' tile set."
            )
        if "swap_three" in setup_phases and spec["tile_set"] != "tiles_108_suits":
            raise RuleCompatibilityError(
                "Component 'swap_three' requires 'tiles_108_suits' tile set."
            )
        if (
            spec["win_validator"] == "sichuan_missing_suit_validator"
            and options.get("enable_ding_que", True)
            and "ding_que" not in setup_phases
        ):
            raise RuleCompatibilityError(
                "Validator 'sichuan_missing_suit_validator' requires 'ding_que' in setup_phases."
            )

    def _apply_sichuan_dynamic_assembly(self, spec: dict[str, Any]) -> dict[str, Any]:
        """Consistently reconcile setup_phases, round_flow, and linked options for all Sichuan recipes."""
        out = deepcopy(spec)
        raw_opts = out.get("options", {})
        validated = SichuanRuleOptions.model_validate(raw_opts)
        opts = validated.model_dump()

        phases = list(out.get("setup_phases", []))
        if opts["enable_swap_three"]:
            if "swap_three" not in phases:
                phases.insert(0, "swap_three")
        else:
            phases = [p for p in phases if p != "swap_three"]

        if opts["enable_ding_que"]:
            if "ding_que" not in phases:
                phases.append("ding_que")
        else:
            phases = [p for p in phases if p != "ding_que"]
            opts["must_discard_missing_first"] = False
            opts["check_flower_pig"] = False
            opts["gang_requires_non_missing"] = False

        if not opts["enable_gang_scoring"]:
            opts["enable_tui_shui"] = False

        out["setup_phases"] = phases
        out["round_flow"] = (
            "single_win_ends_round"
            if opts["blood_battle_mode"] == "single_win"
            else "blood_battle_until_one_left"
        )
        out["options"] = opts
        return out

    def assemble_from_dict(
        self, spec: dict[str, Any], overrides: dict[str, Any] | None = None
    ) -> AssembledRuleSet:
        working = deepcopy(spec)
        if overrides:
            working["options"] = deep_merge_dict(working.get("options", {}), overrides)

        is_sichuan = (
            working.get("rule_id") == "sichuan_blood"
            or working.get("scoring") == "sichuan_blood_scoring"
        )
        if is_sichuan:
            working = self._apply_sichuan_dynamic_assembly(working)

        self.validate_spec(working)
        options = working.get("options", {})
        tile_set = self.registry.get("tile_set", working["tile_set"])(options)
        setup_phases = [
            self.registry.get("setup_phase", name)(options)
            for name in working.get("setup_phases", [])
        ]
        action_rules = self.registry.get("action_rules", working["action_rules"])(options)
        win_validator = self.registry.get("win_validator", working["win_validator"])(options)
        scoring = self.registry.get("scoring", working["scoring"])(options)
        round_flow = self.registry.get("round_flow", working["round_flow"])(options)

        return AssembledRuleSet(
            rule_id=working["rule_id"],
            display_name=working.get("display_name", working["rule_id"]),
            tile_set=tile_set,
            setup_phases=setup_phases,
            action_rules=action_rules,
            win_validator=win_validator,
            scoring=scoring,
            round_flow=round_flow,
            options=options,
        )

    def assemble_from_yaml(
        self, yaml_path: str | Path, overrides: dict[str, Any] | None = None
    ) -> AssembledRuleSet:
        with Path(yaml_path).open("r", encoding="utf-8") as f:
            spec = yaml.safe_load(f)
        return self.assemble_from_dict(spec, overrides=overrides)

    def assemble_by_id(
        self,
        rule_id: str,
        rules_dir: str | Path | None = None,
        overrides: dict[str, Any] | None = None,
    ) -> AssembledRuleSet:
        """Load `<rules_dir>/<rule_id>.yaml` safely (blocks path traversal)."""
        if not _SAFE_RULE_ID_RE.match(rule_id):
            raise ValueError(f"Invalid rule_id {rule_id!r}: only [A-Za-z0-9_-] allowed.")

        if rules_dir is None:
            repo_root = Path(__file__).resolve().parents[4]
            rules_dir = repo_root / "configs" / "rules"
        base_dir = Path(rules_dir).resolve()
        yaml_path = (base_dir / f"{rule_id}.yaml").resolve()
        if not yaml_path.is_relative_to(base_dir):
            raise ValueError(f"Path traversal blocked for rule_id={rule_id!r}.")
        if not yaml_path.exists():
            raise FileNotFoundError(f"Rule config not found: {yaml_path}")
        return self.assemble_from_yaml(yaml_path, overrides=overrides)
