# 九重回响竞技场 P0 稳定性与原生 UI 验收

验收环境为 2026 年 12 月 7 日的 Fedora、niri 25.11、NVIDIA RTX 4060 Laptop GPU（驱动 580.142）、HDMI 1920×1080 @ 60 Hz、MegaDot 4.5.1、.NET 9 和 Python 3.12.13。显示对照与实拍都使用本机 compositor、发行包和实际 GPU。对局使用本地启发式智能体。

## 崩溃与卡顿

| 证据 | 结论 |
| --- | --- |
| `coredumpctl info 1666846`，2026-12-07 11:38:29 CST，SIGABRT | 中止线程从 CoreCLR 的进程退出路径进入 `__run_exit_handlers`，随后在 `libGodotFmod` 的 `std::terminate` 中中止。同一 core 的显示主线程阻塞于 `libnvidia-glcore.so.580.142 → wl_display_dispatch_queue → ppoll`。这说明渲染等待与插件退出同时存在。 |
| `coredumpctl info 1681429`，2026-12-07 11:39:15 CST，SIGSEGV | 本机 GDB 将顶部地址 `0x7f50e2840fcd` 映射到 CoreCLR JIT 的 `/memfd:doublemapper`。故障指令访问了空地址，调用链进入游戏引擎进程。转储缺少 JIT 方法名，无法把该空引用定位到具体 C# 方法。 |
| 修复前的实际对局日志 | 原生 Wayland 启动出现 `FIFO protocol not found! Frame pacing will be degraded.`。一次 XWayland 实跑仍在 Common 预加载期间打印 `Invalid Task ID`，并且 `SimArenaLayout._Input` 因重复调用 `NotifyMouseEntered()` 触发引擎告警。源代码中，嵌入原先启用每帧视口更新，并在 HUD 中逐帧更新按钮命中状态、查询富文本内容高度和反复覆盖样式。 |

同种子战斗对照使用 Vulkan Forward+、NVIDIA GPU。各组均完成 6 次决策与 3 次物理 `F8` 切换。表中的 FPS 取各组最后 15 条 Godot 秒级采样，包含交互与渲染切换。

| 显示后端 | 显示与帧率参数 | FPS 最低 / 中位 / 平均 | FIFO 降级告警 |
| --- | --- | --- | --- |
| Wayland | 窗口化，原始同步配置 | 54 / 60 / 59.3 | 有 |
| Wayland | 全屏，禁用 VSync，限 60 | 53 / 60 / 59.3 | 有 |
| XWayland（`x11`） | 全屏，禁用 VSync，限 60 | 52 / 60 / 59.5 | 无 |
| XWayland（`x11`） | 全屏，保留 VSync，限 60 | 53 / 60 / 59.3 | 无 |

niri 同时具备 XWayland 时，桌面入口默认选择 `x11`、保留 VSync 并限 60 FPS。显示后端可用 `--display-driver wayland` 显式覆盖。对照期间没有新增 core，历史 SIGSEGV 与 SIGABRT 未稳定复现。

## 修复与外观

- 大厅与嵌入局共享 1920×1080 满屏启动参数，测试可指定 `--windowed-embed`。桌面锁在第二次启动时拒绝创建窗口。监督器等待旧大厅退出并回收 PID 后才放行游戏，并在对局及沙箱回收后恢复大厅。Linux 托管子进程使用独立会话。
- RPC 退出、关窗和 Python 回收请求汇合到 Godot 主线程的退出路径。先阻断交互、释放 HUD、取消手势并停更 SubViewport，再让正在处理的资源完成并执行游戏清理。未完成 RPC 握手的嵌入实例也有沙箱内的正常退出信号。嵌入资源预加载分帧执行并复用游戏缓存，容器负责鼠标进出通知，HUD 只在控件状态或数据变化时更新布局与样式。
- 大厅采用 `01_tank` 的深蓝灰表面、广播栏、胶囊页签与红色退出控制。单局页保留配置、实时战报和回放。锦标赛页的参赛表单采用阵营色条，榜单显示名次、状态和终局胶囊，提供取消与回放。
- 嵌入控制台使用四张右栏卡片与两张底栏卡片，沿用三套包内 `zhs` 字体。底栏包含结构化调用记录、卡牌和遗物差异，保留底部 32 px 字幕区。Linux 启动脚本从项目或已有环境查找 Python 3.12 依赖与 .NET 9，本轮在项目 `.venv` 中使用本机缓存离线准备了依赖。Windows 批处理也选用相同 Python 入口，Windows 实机待验。

## 真机闭环与截图

- 通过 `./run_arena.sh --print-fps` 启动。受测 Godot 窗口在 niri 中为 1920×1080 全屏。1,118 次窗口采样中峰值为 **1**。同时启动第二个桌面实例被实例锁拒绝。两轮回大厅后均确认原游戏 PID 消失且其沙箱已移除。最后用 compositor 关闭大厅，监督器退出码为 0，回环端口停止监听。
- 每轮各切换 `F8` 6 次。RPC 确认分屏矩形分别为游戏 `(0, 0, 1472, 828)`、右栏 `(1472, 0, 448, 1080)`、底栏 `(0, 828, 1472, 252)`。游戏和控制台边界相接，遮挡为 0 px。全画布时游戏为 `(0, 0, 1920, 1080)`，两个面板隐藏。此切换在同一个输入回调完成。
- 两轮均实点暂停、三档倍速、人工接管及交还 AI。人工接管后点击游戏里的原生结束回合，战斗回合均从 1 推进到 2。恢复 AI 后，通过右栏按钮中止并返回大厅。第二轮从原生大厅表单直接提交。另从同一大厅服务发起四位启发式选手的锦标赛，实际完成并生成第 1–4 名战报。
- 进入战斗后的首个采样分别为 54 和 39 FPS。其后两轮共 27 条秒级样本，中位数 60 FPS，平均 59.6 FPS，共 22 条 60 FPS。稳定交互段包含战斗、切换、暂停和按钮操作。冷启动及房间装载仍会出现短时掉帧，其中最低首秒分别为 8 和 12 FPS。两轮均未再出现 `Invalid Task ID` 或视口重复进出告警。退出均记录了 `NGame.Quit` 和 `FMOD Sound System: System released`，发行引擎仍有退出时的资源 RID 清理告警。

| 界面 | 1920×1080 实拍 |
| --- | --- |
| 单局大厅与战报详情 | [单局对战](ui_polish_screenshots/single-match-lobby.png) |
| 锦标赛阵营、排名与回放 | [运行中](ui_polish_screenshots/tournament-running.png) · [完赛榜单](ui_polish_screenshots/tournament-lobby.png) |
| 嵌入式分屏 | [第一轮](ui_polish_screenshots/round-1-split.png) · [第二轮](ui_polish_screenshots/round-2-split.png) · [人工接管](ui_polish_screenshots/human-control.png) |
| F8 全画布 | [游戏全屏](ui_polish_screenshots/f8-fullscreen.png) |

## 构建与回归

| 检查 | 结果 |
| --- | --- |
| `NuGetAudit=false make -C ninefold sim` | 通过，0 警告、0 错误 |
| `make -C ninefold test` | 通过，覆盖首战、奖励、地图推进和 RPC 退出 |
| `ruff check backend` | 通过 |
| `ruff format --check backend` | 通过，38 个文件符合格式 |
| `bash -n run_arena.sh` | 通过。无效 Python 覆盖值返回非零状态并提示所需依赖 |
| 完整后端 `.venv/bin/python -m pytest -q backend` | 63 通过、2 项原生接管默认跳过，442.91 秒。1 条 Starlette TestClient 依赖弃用提示 |
| 原生接管专项（`SL2_NATIVE_HUD_GUI_TEST=1`） | 独立显示工作区重跑通过，2/2。覆盖 Wayland 旧窗口与真嵌入窗口、边界拖拽取消、真实出牌、所有权回交和过期动作拒绝 |

首次将接管专项并入全量运行时，两项在等待首个决策处超时，窗口曾失去前台焦点。重跑使用空的 HDMI 工作区，并由测试通过窗口 ID 指定需要全屏化的窗口。

## 收尾核验

- 测试前 coredump 列表的最新记录为 **2026-12-07 11:40:19 CST**，PID 1702895。覆盖从 12:34:43 到 13:19:15 CST 的显示对照、两轮正式桌面闭环和回归，`coredumpctl` 新增 **0** 条。
- 收尾活跃进程数为 `ninefold=0`、`uvicorn=0`、`sl2_arena.desktop=0`。niri 中没有竞技场窗口。
- 两目录在开工和收尾各生成逐文件 SHA-256 清单，路径与哈希逐字节相同。计入 `ninefold/src/Core/` 的 3,909 个文件和 `data/userdata.template/` 的 4 个文件。合并清单 SHA-256 为 `e80c5d69273a505563f78d2478219663579a7edffddb4e68ab4a8c66af8ddddd`。
