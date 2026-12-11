# 03_xiangq（master_象弈坊）提示词资产目录

- [scripted_eval_xiangqi_v1.txt](scripted_eval_xiangqi_v1.txt)：多大模型离线编写中国象棋单文件 Python 策略的权威评测提示词。
  - **冻结流程**：先通过 Stage 1 Pilot（4 模型）端到端体检确认无接口歧义后，由 `scripts/gen_xiangqi_strategies.py` 计算并固化 SHA-256 至 `prompt/prompt_sha256.json`；冻结后全梯队模型严格使用同一字不改的提示词。
