# AI 军师提示词预设目录（热加载）

本目录用于存放大模型 AI 军师（`advisor_engine = "llm"` 或 `"hybrid"`）的可选提示词预设（`.md` 文件）。
- 默认使用 `advisor_prompt_mode: "none"`（中性客观解牌，不附带额外风格偏置）。
- 切换为 `advisor_prompt_mode: "preset"` 并选择此处任一预设时，系统实时热加载对应 `.md` 文件，无需重启后端。
- 可自由增删改 `.md` 文件（`README.md` 会被自动忽略）；第一行 `# 标题` 自动作为前端展示名。
