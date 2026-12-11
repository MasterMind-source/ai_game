from sl2_arena.agents.spirenet import ALGORITHM_ID, SpireNetAgent

ALGORITHMS = {
    ALGORITHM_ID: (
        lambda params: SpireNetAgent(ux_guard=params["ux_guard"]),
        {
            "display_name": "SpireNet · 铁甲战士",
            "family": "SpireNet-RL",
            "color": "#e07a48",
            "version": "0.114.0",
            "description": "CPU 强化学习策略，使用铁甲战士 EMA 权重。",
            "default_params": {"ux_guard": True},
        },
    )
}
