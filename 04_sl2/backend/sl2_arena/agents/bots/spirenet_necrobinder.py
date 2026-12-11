from sl2_arena.agents.spirenet import SpireNetAgent

ALGORITHMS = {
    "spirenet_necrobinder": (
        lambda params: SpireNetAgent("NECROBINDER", ux_guard=params["ux_guard"]),
        {
            "display_name": "SpireNet · 亡灵契约师",
            "family": "SpireNet-RL",
            "color": "#a855f7",
            "version": "0.114.0",
            "description": "CPU 强化学习策略，使用亡灵契约师 EMA 权重。",
            "default_params": {"ux_guard": True},
        },
    )
}
