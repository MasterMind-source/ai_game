"""Pure, fair mathematical and scoring helper toolkit exposed to scripted Sichuan strategies."""

from __future__ import annotations

from collections import Counter
from typing import Any

from majiang.core.hand_eval import find_waiting_tiles
from majiang.core.tiles import SUITED_TILE_TYPES
from majiang.core.types import PlayerObservation
from majiang.rules.components.sichuan import SichuanBloodScoring

# Singleton default scorer avoids re-validating Pydantic options on hot paths.
_DEFAULT_SICHUAN_SCORER = SichuanBloodScoring()


def count_visible_public_tiles(observation: PlayerObservation) -> Counter[str]:
    """Count all tiles visible to the observing seat (own hand + all discards + public melds).

    Automatically skips concealed gang placeholders ('BACK').
    """
    counts: Counter[str] = Counter(t for t in observation.hand if t != "BACK")
    for melds in observation.melds.values():
        for meld in melds:
            for t in meld.get("tiles", ()):
                if t != "BACK":
                    counts[t] += 1
    for discards in observation.discards.values():
        for t in discards:
            if t != "BACK":
                counts[t] += 1
    return counts


def get_active_opponents(observation: PlayerObservation) -> list[int]:
    """Return seat indices of opponents still active in the round (not yet exited via HU)."""
    winners = set(observation.rule_context.get("winners", []))
    return [s for s in range(4) if s != observation.seat and s not in winners]


def estimate_sichuan_win_points(
    hand: list[str],
    melds: list[dict[str, Any]] | None = None,
    *,
    is_zimo: bool = False,
    gang_shang_hua: bool = False,
    gang_shang_pao: bool = False,
    rob_gang: bool = False,
    haidi: bool = False,
    tianhu: bool = False,
    dihu: bool = False,
) -> dict[str, Any]:
    """Compute exact default Sichuan Blood Battle fan & per-payer points for a 3n+2 winning hand.

    Returns {"total_fan": int, "multiplier": int, "points": int, "items": list[dict]}.
    """
    extra_flags: dict[str, Any] = {
        "zimo": bool(is_zimo),
        "gang_shang_hua": bool(gang_shang_hua),
        "gang_shang_pao": bool(gang_shang_pao),
        "rob_gang": bool(rob_gang),
        "haidi": bool(haidi),
        "tianhu": bool(tianhu),
        "dihu": bool(dihu),
    }
    return _DEFAULT_SICHUAN_SCORER.evaluate_hand_fan(list(hand), list(melds or []), extra_flags)


def evaluate_tenpai_waits(
    hand_3n_plus_1: list[str],
    melds: list[dict[str, Any]] | None,
    visible: Counter[str],
    missing_suit: str | None = None,
) -> dict[str, Any]:
    """Evaluate all winning waits for a 3n+1 hand under default Sichuan Blood Battle rules.

    Returns:
      - waits: list[str]
      - wait_live_counts: dict[str, int] (remaining unseen copies in [0, 4])
      - total_live: int
      - max_dianpao_points: int (used directly by 流局查大叫)
      - expected_dianpao_points: float (live-copy weighted average dianpao points)
      - expected_zimo_points: float (live-copy weighted average per-payer zimo points)
    """
    meld_list = list(melds or [])
    waits = find_waiting_tiles(
        list(hand_3n_plus_1),
        meld_list,
        candidate_tiles=SUITED_TILE_TYPES,
        missing_suit=missing_suit,
        allow_seven_pairs=True,
        allow_dragon_seven_pairs=True,
    )
    if not waits:
        return {
            "waits": [],
            "wait_live_counts": {},
            "total_live": 0,
            "max_dianpao_points": 0,
            "expected_dianpao_points": 0.0,
            "expected_zimo_points": 0.0,
        }

    wait_live_counts: dict[str, int] = {}
    max_dianpao = 0
    weighted_dianpao = 0.0
    weighted_zimo = 0.0
    total_live = 0

    for w in waits:
        live = max(0, 4 - int(visible.get(w, 0)))
        wait_live_counts[w] = live
        total_live += live
        win_hand = [*hand_3n_plus_1, w]
        dp_pts = int(estimate_sichuan_win_points(win_hand, meld_list, is_zimo=False)["points"])
        zm_pts = int(estimate_sichuan_win_points(win_hand, meld_list, is_zimo=True)["points"])
        max_dianpao = max(max_dianpao, dp_pts)
        weighted_dianpao += live * dp_pts
        weighted_zimo += live * zm_pts

    exp_dp = (weighted_dianpao / total_live) if total_live > 0 else 0.0
    exp_zm = (weighted_zimo / total_live) if total_live > 0 else 0.0

    return {
        "waits": waits,
        "wait_live_counts": wait_live_counts,
        "total_live": total_live,
        "max_dianpao_points": max_dianpao,
        "expected_dianpao_points": round(exp_dp, 4),
        "expected_zimo_points": round(exp_zm, 4),
    }


__all__ = [
    "count_visible_public_tiles",
    "estimate_sichuan_win_points",
    "evaluate_tenpai_waits",
    "get_active_opponents",
]
