"""Copy this single-file example into backend/sl2_arena/agents/bots to register it."""

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    choose_action,
    extract_context,
    parse_card_features,
    target_enemy_for_action,
    unblocked_damage,
)


class CarefulExampleBot(BaseArenaBot):
    def __init__(self, block_weight: int):
        self.block_weight = block_weight

    def decide_combat(self, observation):
        ctx = extract_context(observation)
        threatened = unblocked_damage(observation["player"], ctx.living_enemies)

        def score(action):
            if action["kind"] != "play_card":
                return 0 if action["kind"] == "end_turn" else -1
            card = ctx.hand_by_id.get(action["params"].get("cardInstanceId"), {})
            features = parse_card_features(card)
            target = target_enemy_for_action(ctx, action)
            if target and features.can_kill(target):
                return 100
            return features.total_damage + self.block_weight * min(
                features.block, threatened
            )

        ranked = [(action, score(action)) for action in observation["legalActions"]]
        ranked.sort(key=lambda pair: (-pair[1], pair[0]["actionId"]))
        return choose_action(
            ranked[0][0],
            summary="优先击杀，根据将承受的伤害评估格挡",
            scored=(
                {"action_id": action["actionId"], "score": value}
                for action, value in ranked
            ),
        )


def factory(params):
    return CarefulExampleBot(params["block_weight"])


ALGORITHMS = {
    "careful_example": (
        factory,
        {
            "display_name": "谨慎示例",
            "family": "Example",
            "color": "#34d399",
            "version": "1.0.0",
            "description": "展示如何使用结构化 SDK 编写单文件算法。",
            "default_params": {"block_weight": 2},
        },
    )
}
