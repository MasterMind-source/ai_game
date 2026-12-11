"""Fast deterministic immediate-score baseline."""

from ...sim.hands import SUITS, active_jokers, is_unknown, matches_suit
from ..base import Agent, AgentDecision
from ..sdk import action_scope, search_best_plays, value_actions


def advance(obs):
    for kind in ("finish_victory", "select_blind", "cash_out", "next_round", "skip_pack"):
        if kind in obs["legalActions"]:
            return AgentDecision({"kind": kind})
    scope = action_scope(obs, "discard_hand")
    if scope:
        forced = scope["forcedHandUids"]
        uids = forced + [uid for uid in scope["uids"] if uid not in forced]
        return AgentDecision({"kind": "discard_hand", "handUids": uids[:scope["maxCards"]]})
    raise RuntimeError(f"No actionable scope in {obs['phase']}: {obs['legalActions']}")


def discard_weak_hand(obs, best, scope):
    hand = obs["hand"]
    modifiers = active_jokers(obs.get("jokers", []))
    suits = [{card["uid"] for card in hand if matches_suit(card, suit, modifiers)}
             for suit in SUITS]
    strongest_suit = max(suits, key=len)
    scoring = {hand[i]["uid"] for i in best.estimate.scoring_indices}
    preserve = strongest_suit if len(strongest_suit) >= 3 else scoring
    forced = scope["forcedHandUids"]
    optional = [card for card in hand if card["uid"] in scope["uids"] and card["uid"] not in forced]
    optional.sort(key=lambda card: (
        card["uid"] in preserve, 0 if is_unknown(card) else card.get("rank", 0),
    ))
    wanted = sum(card["uid"] not in preserve for card in optional) + len(forced)
    size = max(scope["minCards"], min(scope["maxCards"], wanted))
    uids = [*forced, *(card["uid"] for card in optional[:size - len(forced)])]
    return AgentDecision({"kind": "discard_hand", "handUids": uids}, summary="保留同花潜力或计分牌")


class GreedyScore(Agent):
    def decide(self, obs):
        plays = search_best_plays(obs, limit=1)
        if plays:
            best = plays[0]
            scope = action_scope(obs, "discard_hand")
            info = obs.get("roundInfo", {})
            target = info.get("blindChips", 0) - info.get("chips", 0)
            if scope and (not best.estimate.total or (
                best.estimate.hand_type in {"High Card", "Pair", "Two Pair"}
                and best.estimate.total * info.get("handsLeft", 1) < target
            )):
                return discard_weak_hand(obs, best, scope)
            return AgentDecision(best.action, summary=f"当前最高估分 {best.estimate.total}")
        for value, action, card in value_actions(obs, thrift=.5):
            if value >= 2 and (card.get("set") == "Joker" or action["kind"] in
                               {"pick_pack_card", "use_consumable", "buy_and_use"}):
                return AgentDecision(action)
        return advance(obs)


ALGORITHMS = {
    "greedy_score": (lambda params: GreedyScore(), {
        "display_name": "即时得分", "description": "按当前估分选择出牌，使用简单商店规则。",
    }),
}
