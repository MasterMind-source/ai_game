# 发言内容库目录（Speech Banks）

本目录用于外部化管理 AI 的发言短语库（彻底取代代码内硬编码台词）。
- `default.yaml`：默认中性发言库。
- 后期可新增任意 `<bank_id>.yaml`（包含 `bank_id`, `name`, `utterances: [...]`），并在任意实时 LLM 席位通过 `speech_bank_id` 热切换，或通过 `custom_utterances` 直接覆盖。
