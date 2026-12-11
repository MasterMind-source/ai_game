from fractions import Fraction
from typing import Any


def run_result(observation: dict[str, Any]) -> dict[str, Any]:
    info = observation["roundInfo"]
    target = max(0, info["blindChips"])
    chips = max(0, info["chips"])
    victory = observation["outcome"] == "victory" or bool(info["clearedAnte8"])
    return {
        "outcome": observation["outcome"], "victory": victory,
        "ante_reached": info["ante"], "round_reached": info["round"],
        "blind_chips": target, "chips": chips,
        "blind_progress_ratio": chips / target if target else 0,
        "highest_hand_score": observation["highestHandScore"], "dollars": info["dollars"],
    }


def rank_results(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rank completed runs using the report's raw score and blind target."""
    def order(row: dict[str, Any]) -> tuple:
        if row["status"] != "completed":
            return (1, row["status"], row["agent"], row["id"])
        ratio = Fraction(str(row["chips"])) / Fraction(str(row["blind_chips"])) if row["blind_chips"] else 0
        return (
            0, -int(row["victory"]), -row["ante_reached"], -row["round_reached"],
            -ratio, -row["highest_hand_score"], -row["dollars"], row["agent"], row["id"],
        )

    return [
        {**row, "rank": place if row["status"] == "completed" else None}
        for place, row in enumerate(sorted(results, key=order), 1)
    ]
