from sl2_arena.agents.spirenet import SpireNetAgent

ALGORITHMS = {
    "spirenet_fool": (
        lambda params: SpireNetAgent("FOOL", ux_guard=params["ux_guard"]),
        {
            "display_name": "SpireNet · 愚者",
            "family": "SpireNet-RL",
            "color": "#ec4899",
            "version": "0.114.0",
            "description": "CPU 强化学习策略，使用愚者 EMA 权重。",
            "default_params": {"ux_guard": True},
        },
    )
}
