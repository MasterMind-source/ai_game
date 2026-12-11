"""Blind-aware strategy with draw odds and interest discipline."""

from ..base import Agent, AgentDecision
from ..sdk import (
    action_scope, evaluate_discards, recommend_joker_order, search_best_plays, skip_tag_value,
    value_actions,
)
from ...sim.scoring import estimate_score
from .greedy_score import advance

HAND_NAMES = {
    "High Card": "高牌", "Pair": "对子", "Two Pair": "两对", "Three of a Kind": "三条",
    "Straight": "顺子", "Flush": "同花", "Full House": "葫芦", "Four of a Kind": "四条",
    "Straight Flush": "同花顺", "Five of a Kind": "五条", "Flush House": "同花葫芦",
    "Flush Five": "同花五条", None: "未知牌型",
}


class EVBaseline(Agent):
    def preferred_hand(self, obs):
        levels = obs.get("handLevels", {})
        options = ("Pair", "Flush", "Straight", "High Card", "Full House", "Two Pair")
        return max(options, key=lambda name: levels.get(name, {}).get("played", 0)
                   + 3 * (levels.get(name, {}).get("level", 1) - 1))

    def synergy(self, card, obs, preferred):
        return 0

    def skip_value(self, obs, preferred):
        return skip_tag_value(obs, preferred=preferred)

    def decide(self, obs):
        preferred = self.preferred_hand(obs)
        round_info = obs.get("roundInfo", {})
        target = max(0, round_info.get("blindChips", 0) - round_info.get("chips", 0))
        plays = search_best_plays(obs, limit=5, held_value=2)
        if plays:
            best = plays[0]
            evaluation = {"projectedScore": best.estimate.total, "targetScore": target,
                          "coverage": best.estimate.coverage}
            candidates = tuple({"action": p.action, "score": p.estimate.total,
                                "hand": p.estimate.hand_type, "coverage": p.estimate.coverage}
                               for p in plays[:3])

            def decision(action, summary, thinking):
                return AgentDecision(action, thinking=thinking, summary=summary,
                                     top_candidates=candidates, metadata={"evaluation": evaluation})

            reorder = action_scope(obs, "reorder_jokers")
            if reorder:
                order = recommend_joker_order(obs, plays[:3])
                current = {card["uid"]: card for card in obs["jokers"]}
                if order != tuple(reorder["uids"]):
                    lineup = [current[uid] for uid in order]
                    projected = [estimate_score(obs, play.hand_uids, jokers=lineup)
                                 for play in plays[:3]]
                    strongest = max(projected, key=lambda score: score.total)
                    if strongest.total > best.estimate.total:
                        evaluation.update(projectedScore=strongest.total, coverage=strongest.coverage)
                        return decision({"kind": "reorder_jokers", "uids": list(order)},
                                        "调整 Joker 顺序", "调整加法、乘法和复制效果的结算位置。")
            hands_left = max(1, round_info.get("handsLeft", 1))
            if best.estimate.total < target and best.estimate.total * hands_left < target * 1.2:
                discards = evaluate_discards(obs, current=best.estimate.total,
                                             preferred=preferred, limit=1)
                if discards and (best.estimate.total == 0
                                 or discards[0].expected_gain > max(7, target / hands_left * .08)):
                    aim = HAND_NAMES[discards[0].target_hand]
                    return decision(discards[0].action, f"弃牌找{aim}",
                                    "按公开牌组构成计算补牌机会，保留已有组合。")
            hand = HAND_NAMES[best.estimate.hand_type]
            return decision(best.action, f"{hand}，估分 {best.estimate.total}",
                            f"本轮还需 {target} 分，比较 {len(plays)} 个最高估分的合法组合。")
        if "skip_blind" in obs["legalActions"] and self.skip_value(obs, preferred) >= 6:
            return AgentDecision({"kind": "skip_blind"}, thinking="标签收益高于本轮现金和利息。",
                                 summary="跳过盲注，领取标签")
        options = value_actions(obs, preferred=preferred, thrift=1.5,
                                synergy=lambda card: self.synergy(card, obs, preferred))
        if options and options[0][0] >= 1.5:
            _, action, card = options[0]
            label = HAND_NAMES.get(preferred, preferred)
            return AgentDecision(action, thinking=f"结合{label}收益、价格与利息选择。",
                                 summary=f"选择{card.get('set', '牌')}")
        step = advance(obs)
        return AgentDecision(step.action, thinking="保留现金，继续下一阶段。", summary="继续推进")


ALGORITHMS = {
    "ev_baseline": (lambda params: EVBaseline(), {
        "display_name": "期望收益", "description": "结合盲注差额、弃牌概率和利息做决策。",
    }),
}
