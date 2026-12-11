"""Deterministic baseline policy over the engine's legal actions."""

import re

from .base import Agent, AgentDecision

_ROOM_ACTIONS = {
    "card": ("card_take", "card_alternative"),
    "reward": ("reward_take", "reward_skip"),
    "map": ("map_go",),
    "event": ("event_choose",),
    "rest": ("rest_choose",),
    "shop": ("shop_leave", "shop_buy"),
    "treasure": ("treasure_open",),
    "act": ("act_proceed",),
}
_MAP_PRIORITY = {
    "Monster": 0,
    "RestSite": 1,
    "Treasure": 2,
    "Shop": 3,
    "Unknown": 4,
    "Elite": 5,
    "Boss": 6,
    "SecondBoss": 6,
}


class HeuristicAgent(Agent):
    def _decide(self, observation: dict) -> AgentDecision:
        scope = observation.get("selectionScope")
        if scope is not None:
            indices = sorted(candidate["index"] for candidate in scope["candidates"])
            count = max(
                scope["min"], int(not scope.get("allowEmpty", scope["min"] == 0))
            )
            if count <= min(scope["max"], len(indices)):
                return AgentDecision(
                    indices=tuple(indices[:count]),
                    decision_summary=f"按候选顺序选取 {count} 项",
                )
            if scope["cancelable"]:
                return AgentDecision(cancel=True)
            raise ValueError("Engine selection has no legal completion")
        actions = observation["legalActions"]
        if not actions:
            raise ValueError("No actions in decision")
        player = observation["player"]
        if observation["awaiting"] == "none" and observation.get("combat"):
            scored = self._combat(player, observation["enemies"], actions)
        else:
            priority = _ROOM_ACTIONS.get(observation["awaiting"], ())
            ranked = sorted(
                actions, key=lambda item: self._room_priority(item, priority, player)
            )
            scored = [
                (action, -rank * 10.0 - detail)
                for action in ranked
                for rank, detail, _ in [self._room_priority(action, priority, player)]
            ]
        return scored_decision(scored)

    @staticmethod
    def _room_priority(action: dict, priority: tuple, player: dict) -> tuple:
        kind, params = action["kind"], action["params"]
        rank = priority.index(kind) if kind in priority else len(priority)
        detail = 0
        if kind == "map_go":
            detail = _MAP_PRIORITY.get(params["type"], 7)
        elif kind == "rest_choose":
            ideal = "HEAL" if player["hp"] * 2 < player["maxHp"] else "SMITH"
            detail = params["id"].upper() != ideal
        elif kind == "event_choose":
            detail = not params.get("proceed", False)
        return rank, detail, action["actionId"]

    @staticmethod
    def _combat(player: dict, enemies: list, actions: list) -> list:
        hand = {card["cardInstanceId"]: card for card in player["hand"]}
        targets = {enemy["enemyInstanceId"]: enemy for enemy in enemies}
        incoming = sum(
            intent.get("totalDamage", 0)
            for enemy in enemies
            if not enemy["dead"]
            for intent in enemy["intents"]
        )

        def rank(action):
            params = action["params"]
            if action["kind"] == "play_card":
                card = hand[params["cardInstanceId"]]
                desc = card.get("renderedDesc", "")
                target = targets.get(params.get("targetHandle"), {})
                damage = re.search(r"造成\s*(\d+)\s*点伤害", desc)
                lethal = (
                    damage
                    and target
                    and int(damage[1]) >= target["hp"] + target["block"]
                )
                block = re.search(r"获得\s*(\d+)\s*点格挡", desc)
                score = (
                    0
                    if lethal
                    else 1
                    if block and incoming > player["block"]
                    else 2
                    if target or damage
                    else 3
                )
                return (
                    score,
                    target.get("hp", 0) + target.get("block", 0),
                    action["actionId"],
                )
            # Prefer using a legal potion over passing the turn in a dangerous spot.
            use_potion = (
                action["kind"] == "use_potion"
                and incoming - player["block"] >= player["hp"] / 2
            )
            return (
                (4 if use_potion else 5 if action["kind"] == "end_turn" else 6),
                0,
                action["actionId"],
            )

        ranked = sorted(actions, key=rank)
        return [
            (action, -tier * 10.0 + 1 / (1 + hp))
            for action in ranked
            for tier, hp, _ in [rank(action)]
        ]


def scored_decision(scored: list[tuple[dict, float]]) -> AgentDecision:
    return AgentDecision(
        action_id=scored[0][0]["actionId"],
        decision_summary=f"评估 {len(scored)} 个动作",
        top_candidates=tuple(
            {"action_id": action["actionId"], "score": round(score, 2)}
            for action, score in scored[:3]
        ),
    )
