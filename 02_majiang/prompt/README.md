# Prompt 资产目录

本目录集中管理实时 LLM 决策、牌桌发言人格以及人工辅助决策（军师）使用的 Prompt 模板：

- `decision_system.md`：AI 实时决策的系统提示词（强制从 `legal_actions` 索引中选择，严禁幻觉出牌）。
- `chat_personas.yaml`：AI 发言人格配置（**仅限 `realtime_llm` 模式启用**）。
- `assist_advisor.md`：人工 + AI 模式下，“AI 军师”辅助分析提示词（支持公平视角与作弊全知视角）。
