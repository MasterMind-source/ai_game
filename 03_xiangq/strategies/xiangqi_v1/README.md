# Xiangqi V1 多模型离线策略插件目录

放置在此目录下的 `<model_slot>.py` 文件将由 `StrategyRegistry` 自动发现，并在独立进程沙箱 `ProcessSandboxSupervisor` 中执行。

## 强制规范
- 统一导出 `class Strategy(BaseXiangqiStrategy)`，实现同步方法 `choose_move(self, observation: FairObservation, deadline_monotonic: float) -> DecisionResult`；
- 严禁人工改写任何一行 AI 生成代码；
- 强制通过 AST 资源审计与两级自动化冒烟门禁。
