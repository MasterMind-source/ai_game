"""Frozen deterministic rankings, usable with only a tournament report."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..results import result_qualification

SCHEMA_VERSION = 1
RANKING_RULE_VERSION = "sl2-same-seed-v1"
LEGACY_MATRIX_RANKING_RULE_VERSION = "sl2-tournament-v2"
MATRIX_RANKING_RULE_VERSION = "sl2-tournament-v3"
DECISION_SPEED_REFERENCE_MS = 1000.0
SCORED = frozenset({"completed", "stopped"})


class ScoringRule(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    type: Literal["standard_climb", "points_weighted"] = "standard_climb"
    win_points: float = Field(default=100, ge=0, le=1_000_000)
    boss_points: float = Field(default=20, ge=0, le=1_000_000)
    floor_points: float = Field(default=1, ge=0, le=1_000_000)
    hp_weight: float = Field(default=0, ge=0, le=1_000_000)
    speed_bonus: float = Field(default=0, ge=0, le=1_000_000)


def rank_results(results: list[dict]) -> list[dict]:
    def key(row):
        terminal = row.get("terminal") or {}
        status = row.get("status")
        outcome = terminal.get("outcome") if status == "completed" else status
        if row.get("is_live"):
            outcome = "stopped"
        return (
            -{"victory": 2, "defeat": 1, "stopped": 1}.get(outcome, 0),
            -(terminal.get("bossesDefeated") or 0),
            -(terminal.get("totalFloor") or 0),
            -(terminal.get("hpBeforeKill") or 0),
            -(row.get("decisions") or 0),
            row["participant_id"],
        )

    return [
        {**row, "rank": rank} for rank, row in enumerate(sorted(results, key=key), 1)
    ]


def _matrix_standings(report: dict) -> list[dict]:
    legacy_matrix = report["ranking_rule_version"] == LEGACY_MATRIX_RANKING_RULE_VERSION
    rule = report["scoring_rule"]
    weighted = rule["type"] == "points_weighted"
    ladder = report["format"] == "ascension_ladder"
    speed_reference_ms = (
        report["per_run_timeout_sec"] * 1000
        if legacy_matrix
        else DECISION_SPEED_REFERENCE_MS
    )
    groups = {entrant["entrant_id"]: [] for entrant in report["entrants"]}
    for match in report["matches"]:
        groups[match["entrant_id"]].append(match)

    standings = []
    for entrant in report["entrants"]:
        matches = groups[entrant["entrant_id"]]
        scored = [
            row
            for row in matches
            if (
                row["status"] in SCORED
                if legacy_matrix
                else result_qualification(row, check_trace=False)["competitive"]
            )
        ]
        wins = [
            row
            for row in scored
            if row["status"] == "completed"
            and (row.get("terminal") or {}).get("outcome") == "victory"
        ]
        floors = [row.get("floor") or 0 for row in scored]
        bosses = sum(row.get("bosses") or 0 for row in scored)
        hp = sum(row.get("hp") or 0 for row in scored)
        durations = [
            row["elapsed_ms"] for row in scored if row.get("elapsed_ms") is not None
        ]
        decision_times = [
            row["avg_decision_ms"]
            for row in scored
            if row.get("avg_decision_ms") is not None
        ]
        speed_times = durations if legacy_matrix else decision_times
        score = sum(floors)
        if weighted:
            score = (
                len(wins) * rule["win_points"]
                + bosses * rule["boss_points"]
                + score * rule["floor_points"]
                + hp * rule["hp_weight"]
                + rule["speed_bonus"]
                * sum(max(0, 1 - ms / speed_reference_ms) for ms in speed_times)
            )
        # Same-seed standings retain all fields used by Phase A clients.
        legacy = matches[0] if report["format"] == "same_seed" else {}
        standings.append(
            {
                **entrant,
                **legacy,
                "total_score": round(score, 6),
                "wins": len(wins),
                "win_rate": round(
                    len(wins) / (len(matches) if legacy_matrix else len(scored)), 6
                )
                if scored
                else 0.0,
                "average_floor": round(sum(floors) / len(floors), 6) if floors else 0,
                "highest_floor": max(floors, default=0),
                "total_bosses": bosses,
                "average_elapsed_ms": round(sum(durations) / len(durations), 3)
                if durations
                else None,
                **(
                    {}
                    if legacy_matrix
                    else {
                        "average_decision_ms": round(
                            sum(decision_times) / len(decision_times), 3
                        )
                        if decision_times
                        else None
                    }
                ),
                "highest_cleared_ascension": max(
                    (row["ascension"] for row in wins), default=None
                ),
                "scored_matches": len(scored),
                "total_matches": len(matches),
            }
        )

    def score_key(row):
        highest = row["highest_cleared_ascension"]
        return (
            -(highest if ladder and highest is not None else -1),
            -row["total_score"] if weighted else 0,
            -row["win_rate"],
            -row["total_bosses"],
            -row["average_floor"],
            -row["scored_matches"],
            row["entrant_id"],
        )

    if report["format"] == "same_seed" and not weighted:
        return rank_results(standings)
    return [
        {**row, "rank": rank}
        for rank, row in enumerate(sorted(standings, key=score_key), 1)
    ]


def recompute_standings(report: dict) -> list[dict]:
    if report.get("schema_version") == SCHEMA_VERSION:
        version = report.get("ranking_rule_version")
        if version == RANKING_RULE_VERSION:
            return rank_results(report["participants"])
        if version in {LEGACY_MATRIX_RANKING_RULE_VERSION, MATRIX_RANKING_RULE_VERSION}:
            return _matrix_standings(report)
    raise ValueError("Unsupported tournament report or ranking rule version")


def recalculate_standings(report: dict) -> list[dict]:
    return recompute_standings(report)


def verify_standings(report: dict) -> bool:
    return report.get("standings") == recompute_standings(report)
