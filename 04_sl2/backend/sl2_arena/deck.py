"""Track public deck and relic changes between decision snapshots."""

from collections import Counter


class DeckRelicDiffTracker:
    def __init__(self):
        self._previous: tuple[Counter, Counter] | None = None

    def observe(self, observation: dict) -> dict | None:
        player = observation.get("player")
        if not player or "masterDeck" not in player or "relics" not in player:
            return None
        cards = Counter((card["id"], card["upgrade"]) for card in player["masterDeck"])
        relics = Counter(relic["id"] for relic in player["relics"])
        previous = self._previous
        self._previous = cards, relics
        if previous is None:
            return None

        old_cards, old_relics = previous
        removed, added = old_cards - cards, cards - old_cards
        upgrades = []
        for card_id, level in sorted(added):
            candidates = sorted(
                (old for old in removed if old[0] == card_id and old[1] < level),
                reverse=True,
            )
            for old in candidates:
                count = min(removed[old], added[card_id, level])
                if count:
                    removed[old] -= count
                    added[card_id, level] -= count
                    upgrades.extend(
                        {"id": card_id, "from_upgrade": old[1], "to_upgrade": level}
                        for _ in range(count)
                    )
        result = {
            "added_cards": [
                {"id": key, "upgrade": level} for key, level in sorted(added.elements())
            ],
            "removed_cards": [
                {"id": key, "upgrade": level}
                for key, level in sorted(removed.elements())
            ],
            "upgraded_cards": upgrades,
            "added_relics": sorted((relics - old_relics).elements()),
            "removed_relics": sorted((old_relics - relics).elements()),
        }
        return result if any(result.values()) else None
