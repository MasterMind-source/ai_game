"""Reassess deck and Joker synergy from each new public observation."""

from dataclasses import replace

from ..sdk import PLANETS, SUIT_TAROTS
from ...sim.hands import active_jokers, enhancement
from .ev_baseline import HAND_NAMES, EVBaseline

ARCHETYPES = {
    "Pair": {"j_jolly", "j_sly", "j_half", "j_duo", "j_supernova", "j_card_sharp"},
    "High Card": {"j_half", "j_supernova", "j_card_sharp", "j_baron", "j_raised_fist"},
    "Flush": {"j_droll", "j_crafty", "j_tribe", "j_four_fingers", "j_smeared",
              "j_greedy_joker", "j_lusty_joker", "j_wrathful_joker", "j_gluttenous_joker"},
    "Straight": {"j_crazy", "j_devious", "j_order", "j_four_fingers", "j_shortcut", "j_runner"},
    "Face": {"j_photograph", "j_scary_face", "j_smiley", "j_sock_and_buskin", "j_pareidolia"},
}


class ArchetypePlanner(EVBaseline):
    def _build(self, obs):
        jokers = active_jokers(obs.get("jokers", []))
        deck = obs.get("deckPublic", {})
        levels = obs.get("handLevels", {})
        count = max(1, deck.get("count", 0) + deck.get("unknown", 0))
        suits = deck.get("effectiveSuits") or deck.get("suits", {})
        ranks = deck.get("ranks", {})
        weights = {"Pair": 1, "High Card": .5, "Straight": 0,
                   "Flush": max(suits.values(), default=0) / count * 5,
                   "Face": sum(ranks.get(str(rank), 0) for rank in (11, 12, 13)) / count * 4}
        for name, keys in ARCHETYPES.items():
            level = levels.get(name, {})
            weights[name] += (level.get("level", 1) - 1) * 2 + min(4, level.get("played", 0) / 2)
            weights[name] += 3 * len(jokers & keys)
        return max(weights, key=weights.get)

    def decide(self, obs):
        decision = super().decide(obs)
        build = self._build(obs)
        name = "人头牌" if build == "Face" else HAND_NAMES[build]
        return replace(decision, thinking=f"当前偏向{name}构筑。{decision.thinking}")

    def skip_value(self, obs, preferred):
        value = super().skip_value(obs, preferred)
        build = self._build(obs)
        choice = obs.get("roundInfo", {}).get("blindChoice") or {}
        if choice.get("skipTag") == {"Face": "tag_buffoon", "Flush": "tag_charm"}.get(build, "tag_meteor"):
            value += 2
        return value

    def preferred_hand(self, obs):
        build = self._build(obs)
        return super().preferred_hand(obs) if build == "Face" else build

    def synergy(self, card, obs, preferred):
        key = card.get("key")
        build = self._build(obs)
        bonus = 4 if key in ARCHETYPES[build] else 0
        if PLANETS.get(key) == preferred:
            bonus += 3
        if build == "Face" and (card.get("rank") in (11, 12, 13) or key == "c_strength"):
            bonus += 3
        if build == "Flush":
            suits = obs.get("deckPublic", {}).get("suits", {})
            main_suit = max(suits, key=suits.get) if suits else None
            if main_suit and (card.get("suit") == main_suit or SUIT_TAROTS.get(key) == main_suit):
                bonus += 3
            if enhancement(card) == "m_wild" or key == "c_lovers":
                bonus += 3
        if build in {"Pair", "High Card"} and (enhancement(card) == "m_steel" or key == "c_chariot"):
            bonus += 3
        if build == "Straight" and key == "c_strength":
            bonus += 2
        return bonus


ALGORITHMS = {
    "archetype_planner": (lambda params: ArchetypePlanner(), {
        "display_name": "构筑规划", "description": "按公开牌组与 Joker 协同调整购买和强化。",
    }),
}
