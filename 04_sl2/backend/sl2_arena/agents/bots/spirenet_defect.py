from sl2_arena.agents.spirenet import SpireNetAgent

ALGORITHMS = {
    "spirenet_defect": (
        lambda params: SpireNetAgent("DEFECT", ux_guard=params["ux_guard"]),
        {
            "display_name": "SpireNet · 故障机器人",
            "family": "SpireNet-RL",
            "color": "#38bdf8",
            "version": "0.114.0",
            "description": "CPU 强化学习策略，使用故障机器人 EMA 权重。",
            "default_params": {"ux_guard": True},
        },
    )
}
