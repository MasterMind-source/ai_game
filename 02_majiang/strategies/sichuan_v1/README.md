# 四川血战到底策略竞技场插件目录（`strategies/sichuan_v1/`）

本目录存放由大模型按权威提示词 `prompt/scripted_eval_sichuan_v1.txt` 生成的单文件 Python 策略插件（`<slot>.py`）。

- 所有 `.py` 文件必须导出 `class Strategy(BaseScriptedStrategy)` 并实现 `async def decide(self, observation: PlayerObservation) -> DecisionResult`。
- `StrategyRegistry` 会自动扫描本目录，经过 `sandbox.py` AST 安全审查与运行时熔断包装后注册为 `sichuan_v1:<文件名>`，自动出现在前端大厅「策略脚本」下拉框中，也可直接由 `scripts/run_sichuan_arena.py` 调度参与复式千局 PK。
- 严禁人工修改任何 AI 生成策略的代码；失败稿统一归档于 `data/arena/sichuan_v1/replaced_buggy/`。
