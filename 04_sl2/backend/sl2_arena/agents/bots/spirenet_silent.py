from sl2_arena.agents.spirenet import SpireNetAgent

ALGORITHMS = {
    "spirenet_silent": (
        lambda params: SpireNetAgent("SILENT", ux_guard=params["ux_guard"]),
        {
            "display_name": "SpireNet · 静默猎手",
            "family": "SpireNet-RL",
            "color": "#2ebd5e",
            "version": "0.114.0",
            "description": "CPU 强化学习策略，使用静默猎手 EMA 权重。",
            "default_params": {"ux_guard": True},
        },
    )
}
