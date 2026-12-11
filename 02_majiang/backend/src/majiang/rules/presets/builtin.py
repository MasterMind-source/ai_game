"""Register all built-in rule components into the default RuleRegistry."""

from __future__ import annotations

from majiang.rules.components.sichuan import (
    BloodBattleUntilOneLeft,
    DingQueSetupPhase,
    SichuanBloodScoring,
    SichuanMissingSuitValidator,
    SichuanPengGangOnlyRules,
    SwapThreeSetupPhase,
    Tiles108Suits,
)
from majiang.rules.components.standard import (
    SimpleFanScoring,
    SingleWinEndsRound,
    Standard3n2AndSevenPairsValidator,
    StandardChiPengGangRules,
    Tiles136Standard,
)
from majiang.rules.registry import RuleRegistry, default_registry

_REGISTERED = False


def register_builtin_components(registry: RuleRegistry | None = None) -> RuleRegistry:
    """Idempotently register all built-in rule components."""
    global _REGISTERED
    target = registry or default_registry
    if target is default_registry and _REGISTERED:
        return target

    # Tile sets
    target.register("tile_set", "tiles_108_suits", Tiles108Suits)
    target.register("tile_set", "tiles_136_standard", Tiles136Standard)

    # Setup phases
    target.register("setup_phase", "swap_three", SwapThreeSetupPhase)
    target.register("setup_phase", "ding_que", DingQueSetupPhase)

    # Action rules
    target.register("action_rules", "sichuan_peng_gang_only", SichuanPengGangOnlyRules)
    target.register("action_rules", "standard_chi_peng_gang", StandardChiPengGangRules)

    # Win validators
    target.register(
        "win_validator", "sichuan_missing_suit_validator", SichuanMissingSuitValidator
    )
    target.register(
        "win_validator",
        "standard_3n2_and_seven_pairs",
        Standard3n2AndSevenPairsValidator,
    )

    # Scoring
    target.register("scoring", "sichuan_blood_scoring", SichuanBloodScoring)
    target.register("scoring", "simple_fan_scoring", SimpleFanScoring)

    # Round flow
    target.register("round_flow", "blood_battle_until_one_left", BloodBattleUntilOneLeft)
    target.register("round_flow", "single_win_ends_round", SingleWinEndsRound)

    if target is default_registry:
        _REGISTERED = True
    return target
