# 外部发言人设目录（热扩展槽）

本目录默认不绑定任何特定人设。后期可随时放入 `*.yaml` 文件，后端会自动扫描并供实时 LLM 席位热切换。

## 人设文件格式示例（如 `calm.yaml`）

```yaml
persona_id: "calm"
name: "沉稳风格"
style: "语气克制简短，只偶尔点评局势，不泄露手牌。"
talk_probability: 0.25
cooldown_turns: 3
```
