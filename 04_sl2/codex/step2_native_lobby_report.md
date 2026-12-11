# Step 2 · Godot 原生竞技场大厅与会话交接

验收环境为 2026 年 12 月 6 日，Linux、niri 25.11 / Wayland、1920×1080 逻辑画布、.NET 9、Python 3.12.13。

## 实施

- `make -C ninefold sim` 同步大厅场景与 GDScript 到发行目录。大厅由 `ninefold.npk` 的独立场景启动，使用三套包内简中字体。大厅冷启动日志没有 NGame 或游戏 Protocol READY 记录，开局后才由另一个进程加载 `arena_shell.tscn`。
- 大厅通过 Godot 的 HTTPRequest 和 WebSocketPeer 对接原有 REST 与 HUD 事件。断线重连会重读健康状态、历史列表和当前或已选对局。表单支持六角色、A0–A10、三档倍速、启发式或 LLM、三种运行模式。历史区可发起两种回放，顶部预留锦标赛入口。
- 从仓库根目录执行 `PYTHONPATH=backend python -m sl2_arena.desktop`，已安装 Python 包时可直接执行模块。入口用专用线程托管 FastAPI/Uvicorn，绑定 `127.0.0.1`，默认使用随机端口，指定端口可用 `--port`。桌面模式使用 Godot 自管布局，独立 API 入口继续提供原有 Web 客户端路由。
- 桌面监督器在独立启动目录请求 Godot 大厅正常退出，确认退出码并回收 PID 后才放行可见对局。逐局复用模板副本和 Protocol 0.4 启动身份校验。结算、trace 关闭、游戏 PID 与沙箱回收后，重开大厅并传入本局 ID。局内「结束并返回大厅」走 `hud.control abort`。Headless 局在大厅在线时运行。
- `<trace_dir>/history.json` 在受理、游戏就绪和终结时原子替换。服务重启恢复历史、结算和 trace 路径。曾在服务终止时运行的记录标为失败。回放默认 headless，显式 `replay_gui=true` 进入分屏，并由 Python 和 Mod 双重锁定人工接管。LLM 凭据使用掩码输入或 Python 环境配置，历史与 Godot 子进程环境均排除凭据。

## Wayland 真机闭环

在物理 niri 会话以 `python -m sl2_arena.desktop` 启动，使用随机 loopback 端口 46023。大厅 PID **1532809**，首个窗口在 Python 进程启动后约 **1.45 秒**出现，约 **2.40 秒**进入带中文标题的大厅。大厅显示本机服务在线和 WebSocket 已连接。验收脚本同时验证 `GET /api/health`、`GET /api/runs`、`POST /api/runs` 与 `/ws/hud` 的首条 `run_meta` 事件。提交通过本机 REST 自动化，另在隔离 Wayland 输出对表单键入并点击「开始对局」，确认大厅实际发出的请求包含种子 `FLOWTEST`。为保持窗口关闭检查独立，物理闭环使用 niri 按窗口 ID 截图和关闭窗口，Run 2 通过按钮调用的同一个 `hud.control abort` RPC 路径中止。

| 会话 | 游戏 PID | 独立沙箱 | 结果 | trace 文件 |
| --- | ---: | --- | --- | --- |
| Run 1 · `FLOWTEST` | 1534653 | `/tmp/sl2-arena-w14j7mtv` | A0、2.0 倍速，16 个决策上限收束，`stopped`，第 2 层 | `37a01202625344c3b5d679ae9cf9a340.jsonl` |
| Run 2 · `FLOWTEST2` | 1543442 | `/tmp/sl2-arena-rft2nu3l` | `hud.control abort`，`aborted`，第 2 层 | `5e63750077904c8e9a9dceb92a24a604.jsonl` |
| Run 1 GUI 回放 | 1550950 | `/tmp/sl2-arena-by1fuanm` | 2.0 倍速，接管禁用，`stopped`，第 2 层 | `a29faf3007494b7d82ea56541b7e0738.jsonl` |
| Run 1 Headless 回放 | 1559234 | `/tmp/sl2-arena-lzhiosgg` | 2.0 倍速，`--headless`，`stopped`，第 2 层 | `ba435a0590e54592bc2b6e7f43e1867a.jsonl` |

- Run 1 的大厅旧 PID 已回收后游戏才出现。Run 1 和 Run 2 各自退出、沙箱删除、trace 落盘后，大厅由新 PID 打开并聚焦刚结束的战报。两个返回大厅的 PID 分别为 **1541508** 和 **1548928**，对局窗口消失后约 0.79 秒出现新大厅窗口。Run 2 原生 HUD 中止请求至完成回收约 **1.45 秒**。
- GUI 回放通过分屏外壳启动，Python 的接管请求返回 422，Protocol 0.4 报告 `allowHumanTakeover=false`。GUI 与 Headless 回放各生成 **34 条记录**。两份回放分别与 Run 1 比对 16 个决策的候选集合、动作、选择范围、前后 canonical digest、结算状态及 RNG 计数，全部一致。完整终局为第 2 层、79/80 HP、99 金、主动放弃。终局摘要为 `55da203a733e2bb3ae8f41f3e6750bc7b92afce26f405ed03ef0cc67ec3cdf16`。
- Headless 回放期间，大厅 PID **1558595** 持续显示后台行与实时楼层。关闭最后一个大厅后，监督器 PID **1532681** 退出，API 端口停止监听。随后重启桌面入口恢复全部 4 条记录并核对 trace 路径，再次关闭窗口后所有子进程退出。
- 约每 50–70 毫秒从 niri 与进程树采样，共 **1,547** 次。前台竞技场 Godot 窗口峰值 **1**，桌面进程树浏览器峰值 **0**，启动前与退出后对比，浏览器主进程 PID 集合一致。机器原先有两个浏览器会话。在完成闭环前另一次游戏启动在首个可决策状态前超时，失败记录写入历史，并回收游戏进程。已用另一局验证 SIGTERM 会停止 API 并收束活跃对局。

原始轨迹、历史和采样日志位于 `/tmp/sl2-step2-physical.Ky4dK5/`。历史索引覆盖由服务受理并记录的对局，已有单独 JSONL 文件可通过表单路径回放。物理闭环将测试进程限定在八个 P 核。先前沙箱日志出现发行版资源预加载的 `Invalid Task ID`，超时发生在产出第一个决策前。

### 截图

大厅截图是 1920×1080。对局截图保留合成器当时的 918×982 窗口尺寸，分屏逻辑画布为 1920×1080。

- [原生大厅](step2_screenshots/01_lobby.png) · [Run 1 分屏](step2_screenshots/02_run1_split.png) · [自动返厅后聚焦 Run 1](step2_screenshots/03_lobby_run1_report.png)
- [Run 2 与返回大厅按钮](step2_screenshots/04_run2_before_abort.png) · [Run 2 中止战报](step2_screenshots/05_lobby_run2_report.png) · [锁定接管的 GUI 回放](step2_screenshots/06_gui_replay_locked.png)
- [后台回放进度](step2_screenshots/07_headless_progress.png) · [闭环结束时的历史](step2_screenshots/08_lobby_history.png) · [重启恢复历史](step2_screenshots/09_restarted_history.png)

## 构建与回归

| 检查 | 结果 |
| --- | --- |
| `NuGetAudit=false make -C ninefold sim` | 0 警告、0 错误。发行目录的大厅场景和脚本与源码逐字节一致 |
| `make -C ninefold test` | 原生 Headless 流程通过，Protocol 0.4 正常退出 |
| `ruff check backend`、`ruff format --check backend` | 通过 |
| Python 3.12 `python -m pytest -q backend` | **46 通过、2 跳过**，耗时 442.98 秒。跳过项为需显式开启 `SL2_NATIVE_HUD_GUI_TEST` 的既有接管交互测试 |
| 收尾进程检查 | `ninefold`、`uvicorn` 和 `sl2_arena.desktop` 均为 0，niri 中无 Ninefold 窗口 |

新增测试覆盖历史原子存储与中断恢复、凭据排除、回放启动参数与接管锁定、桌面实例互斥，以及使用真实子进程和 loopback HTTP 的交接集成测试。交接测试含启动失败返厅、重新派发、后台运行期间保持大厅、关闭大厅时中止后台局。首轮把 GUI 回归和 Wayland 验收并行运行，两个既有严格回放用例出现决策就绪超时，机器范围的进程清理断言也命中当时的验收进程。串行全量回归通过这三项。Windows 路径使用 Python 的无控制台子进程标志。本次实机验收环境为 Linux。

## 保护目录

| 路径 | 开工文件数 | 收尾文件数 | 逐路径逐文件 SHA-256 |
| --- | ---: | ---: | --- |
| `ninefold/src/Core/` | 3,909 | 3,909 | 一致 |
| `data/userdata.template/` | 4 | 4 | 一致 |

开工清单为 `/tmp/sl2-step2-protected-baseline.json`。排序路径与 SHA-256 的清单摘要分别为 Core `acbc821affa1eb3d4b51a5cd4780c0278c91dd4447b1b2cc7600ed6d6bf92c95` 和模板 `8b60621d694e13a0623fed9c9a4e902e1f5d3b5b2fef80fd3e57710c5c74f07b`。
