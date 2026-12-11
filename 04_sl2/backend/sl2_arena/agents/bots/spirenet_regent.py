from sl2_arena.agents.spirenet import SpireNetAgent

ALGORITHMS = {
    "spirenet_regent": (
        lambda params: SpireNetAgent("REGENT", ux_guard=params["ux_guard"]),
        {
            "display_name": "SpireNet · 储君",
            "family": "SpireNet-RL",
            "color": "#eab308",
            "version": "0.114.0",
            "description": "CPU 强化学习策略，使用储君 EMA 权重。",
            "default_params": {"ux_guard": True},
        },
    )
}
