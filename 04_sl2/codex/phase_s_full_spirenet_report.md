# Stage 3 · Phase S-Full

2026-12-09 完成本轮 Stage 3 验收。验收依据见 [SpireNet 与观战体验升级技术方案](../docs/SPIRENET_AND_VIEWER_UX_PLAN.md) 第 1、3.3、3.4 节与第 4 节 Stage 3 门禁。

## 实现

- `RunOrchestrator` 根据策略声明的帧合约自动启用 SpireBridge。单局服务与锦标赛复用这一入口。观测返回后立即提取私有帧，公开快照与轨迹沿用原格式。既有策略保留桥接默认关闭以及显式配置能力。
- `spireFrame` 在宿主和 Python 两端校验合约。推理池以 checkpoint、设备、线程数及 reset flags 为缓存键，合并冷启动，限制最多两个待处理推理，取得锁后检查取消，丢弃过期结果。
- `PublicHistory`、`CycleBan` 和 `UXGuard` 由每局策略持有；`ux_guard` 参数默认 `true`，可按选手关闭且不改变共享引擎配置。预演、重试与虚拟选牌在快照上执行。宿主确认结算后按动作序号提交，嵌套选择等待父结算，所有权变更使旧快照失效。修复了 runner 结算分支中 `failed` 的赋值顺序。
- 按模型可提交行重评分，按等价类消耗唯一原生候选索引，确认后一次提交选择。覆盖重复卡、最少选择数量大于一、候选少于原始最小值、空选、取消及束选。模型无可提交项时使用启发式回退。父动作回退清空追踪路径后，子选择不能恢复旧快照。
- HUD 在战斗决策窗口消费胜率、价值、预测战后 HP 比例与绝对值，展示中文候选概率及思考摘要。扩展信息通过 SpireNet 专用决策字段传递，`agents/base.py` 的 SHA-256 保持一致。
- 完整 `FLOWTEST` 初跑到达第 48 层并击败 3 个 Boss。最终 Architect 选项的异步胜利流程启动后，宿主仍反复开放旧选项，最终第 779 次提交与终局相撞。宿主现跟踪该事件的选项任务，将胜利结算留在原提交窗口。进一步的严格重放暴露滑桥事件在伤害 await 后才生成下一页选项，因此统一跟踪所有原生事件选项处理器的 Task；嵌套选择仍按原有父子结算推进。新无头测试用受控 continuation 确认悬挂处理器期间提交不结算。
- 完整确定性初验还发现：原生 `CombatStateTracker` 在下一帧执行卡牌/附魔值重算，动作队列已空时仍可能未完成。宿主 `EngineBusy()` 现同时检查该任务，战斗与嵌套选牌屏均等待真实重算完成后开放决策；未添加固定休眠或改写摘要。新增无头 probe 测试确认未完成时无合法动作、无私有模型帧。随后定位铁棒遗物的 `DoActivateVisuals()` 独立异步任务仍在完成后改变公开 `DisplayAmount` 与 `Status`；宿主现只读跟踪原生遗物激活任务，包含嵌套选牌在内的窗口等待真实完成。保留全部摘要字段，未修改 Core 或替换原生任务。
- `ParentStack` 跟踪事件选项、奖励列表和卡牌选择嵌套时的多层父动作。宿主在内层结算后恢复外层父动作，runner 将内层父结算写入轨迹供严格重放核对。

## 模型与环境

Python 3.12.13、PyTorch 2.9.1+cpu、NumPy 2.5.4，CPU fp32、4 个 Torch 线程，EMA 权重。可选依赖精确固定为上述已验证版本；CPU Torch 安装源须提供 `+cpu` wheel，本轮复用已安装环境且未联网安装。推理使用 `eval()` 和 `torch.inference_mode()`，同分按模型行排序。

- Checkpoint 文件为 `data/models/spirenet/IRONCLAD-S49-v41954-ema.pt`。
- SHA-256 为 `7834cb9f99c75aaee9eb7b919f4fcf1b2ed443b529907e9d014df23ee33fc686`。
- 帧合约为 `resetFlags=16775963`、`tableCount=27`、`vocabHash=-2099757099`、`catalogHash=-1799481386`，15 个抽牌追踪补丁均要求绑定。

## 门禁与证据

所有构建、脚本检查、验收宿主及 pytest 均使用以下环境前缀。Godot 宿主使用 `--headless`。

```sh
env -u DISPLAY -u WAYLAND_DISPLAY -u NIRI_SOCKET -u SL2_NATIVE_HUD_GUI_TEST -u SL2_PERSISTENT_GUI_TEST
```

| 门禁 | 结果 |
| --- | --- |
| Release sim 产物 | 复用已构建的 `ParentStack` 修复版。Release bin 与 dist 的 SHA-256 均为 `c3bf6bd733b5209440ce40fc02abf0c2451b6bc3dce419e0b673e1e84b8635c6`，全量测试前后核对一致。 |
| `make -C ninefold test` | 通过，覆盖战斗、奖励、地图、事件、退出。 |
| Godot `arena_lobby.gd --headless --check-only --quit` | 在 dist 目录执行，退出码 0。引擎输出既有 Sentry SceneTree unavailable 诊断。 |
| 无 Torch 的注册表与基础测试 | 50 passed、1 skipped（模型依赖）、9 deselected（真实宿主/模型用例）。隔离 import 路径并断言 `find_spec("torch") is None`，包含缺权重、stale、父结算、接管和中止测试。 |
| Ruff | `ruff check backend` 和 `ruff format --check backend` 通过，119 个文件已格式化。 |
| Stage 3 与 runner 定向测试 | 42 passed；含前轮两项启动超时的独立复验，覆盖延迟重算、UXGuard 开关隔离、嵌套回退历史重置、stale 重试与接管/中止。 |
| `verify_bot spirenet_ironclad --live --max-decisions 25` | 18 个合成用例、36 次合成决策及 25 次真实提交通过；平均 99.411 ms，最大 1639.914 ms。详见 `phase_s_full_evidence/verify_bot.json`。 |
| 全量 pytest | 串行无头运行 `backend/tests -k 'not (test_strict_replay and wayland)'`，退出码 0。253 passed、3 skipped、2 deselected、1 warning，耗时 765.59 秒。上一轮两项宿主启动超时用例均通过。警告来自 Starlette 的 `TestClient` 依赖。详见 [pytest 日志](phase_s_full_evidence/full-pytest-closeout.log)。 |
| 两次同种子实跑与严格重放 | `FLOWTEST`、`spirenet_ironclad`、Ironclad A0、CPU fp32、4 个 Torch 线程。两局串行实跑各 271 次决策与结算，动作序列及前后摘要 100% 一致。`ReplayAgent` 随后严格重放 271 步，零漂移。三份轨迹均在第 20 层按预算结束为 `stopped/abandoned`，终局摘要均为 `4a86828985bffebd7d073fbfbba486acb7d03b75f17e0681a3219730618f2faa`。详见 [验收结果与轨迹索引](phase_s_full_evidence/determinism/closeout/result.json)。 |
| 保护区与进程 | 全量 pytest 退出后核对 3,916 项，文件集合与逐文件 SHA-256 均和接手前清单一致。残留 `ninefold` / `pytest` 进程数为 0。 |

271 步验收覆盖 `Colorful Philosophers` 事件内打开卡牌奖励、领取一张卡、再打开并跳过下一份奖励时的多层父结算。无上限试跑从第 272 步起反复打开并跳过同一份奖励，随后人工中止。此时外层事件仍在结算中，策略历史尚未收到内层结算。本轮确定性与严格重放结论适用于 271 步范围。

保护区包括 Core 3,909 项、userdata 模板 4 项、`agents/base.py` 和 runtime、dist 两份 `sts2.dll`。两份 `sts2.dll` 的 SHA-256 均为 `3529ff1d3883f064c419047fac2439f13ea9e111fc6efec5a3808bafb49a94e6`。基线为 `/tmp/sl2-stage3.HLXNxVov/protected.before`。

交付证据位于 `codex/phase_s_full_evidence/`。原始验收日志、测量脚本、轨迹和锦标赛报告保存于 `/tmp/sl2-stage3.HLXNxVov/`。

## 双并发测量

同一 `FLOWTEST`、Ironclad A0、`concurrency=2`，正常组每选手 45 步；达到预算时以 `stopped/abandoned` 结束，锦标赛服务状态 `completed`，用于验证调度与资源门禁，不作为胜率对比。取消组两局均 `aborted`、服务 `cancelled`。四份 `tournament_report.json` 已保存到 `codex/phase_s_full_evidence/tournaments/{cold,warm,cancel,mixed}/`。

| 场景 | 模型新加载 | 锁等待均值 ms | 推理池决策均值 ms | runner 决策均值 ms | Python 峰值 MiB | 子进程峰值 MiB | 同时采样总 RSS 峰值 MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| cold | 1 | 10.734 | 65.175 | 118.767 | 294.67 | 1875.07 | 2108.0 |
| warm | 0 | 2.429 | 50.005 | 104.844 | 215.14 | 1997.28 | 2171.71 |
| cancel | 0 | 9.923 | 59.699 | 100.0 | 239.84 | 1886.75 | 2121.77 |
| mixed | 0 | 0.002 | 47.407 | 102.356 | 234.82 | 1970.41 | 2202.58 |

- 冷启动/热运行两局各 45 步，均无回退，动作与摘要相同；冷启动仅加载一次 checkpoint，热运行无新加载。取消后 `_pending == 0`、无 `arena-decision` 线程，队列峰值不超过 2。
- 混合组对手为 `ironclad_a0_gpt62sol`；实测配置分别为 SpireNet `enable_spire_bridge=True`、既有选手 `False`，未依赖公开 `effectiveConfig` 中不存在的开关字段。
- 以 20 ms 间隔读取 `/proc/*/status` 的 VmRSS，统计 Python 与其宿主/崩溃处理子进程；RSS 包含共享页，不是 PSS。总峰值取同一时刻和，不能用两个独立峰值相加。`peak_host_processes` 包含 crashpad，实际游戏并发数为 2。
- 推理池均值包含排队、冷加载与重评分；runner 均值还包含现有后台决策完成轮询（约 100 ms），两者口径不同。CPU 为 Intel Core i9-13900HX，测试时还有其他验收进程，测量为本机当时负载下的样本。
