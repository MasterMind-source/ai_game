# 外部 AI 预设目录（热扩展槽）

本目录默认不预置任何强绑定预设。后期可随时在此目录下新建 `*.yaml` 文件，系统会自动扫描并在 `/api/meta` 与前端席位配置抽屉中展示。

## 预设文件格式示例（如 `aggressive_bot.yaml`）

```yaml
preset_id: "aggressive_bot"
name: "示例进攻型预设"
kind: "realtime_llm"                 # scripted_ai | realtime_llm
strategy_id: "greedy_shanten"        # scripted_ai 时生效
llm_profile: "default_fast"          # realtime_llm 时生效
decision_prompt_override: |
  你偏好快速做牌与进攻，听牌后优先争取高番。
chat_enabled: true
persona_id: null
chat_style_override: "语气温和简短，不超过20字。"
speech_bank_id: "default"
custom_utterances:
  - "这手牌不错。"
  - "先看一手。"
chat_cooldown_turns: 3
```
