# 方案 A · 常驻单窗口验收

## 实现

- 桌面监督器通过 `ProcessLauncher` 启动一次 `arena_shell.tscn`，校验 READY 的 PID、端口、launch ID 和协议版本，再将连接、沙箱交给 `ArenaService`。大厅、前台对局与可视回放共用主窗。关窗和大厅退出按钮走同一个原生退出路径。
- `LobbyOverlay` 位于游戏子视口之上。显示大厅时释放游戏焦点，禁用子视口 GUI 输入并停止容器转发，原生音频静音。打开对局与点击红色返厅按钮都在原生主线程同帧切换。返厅立即盖住游戏，后台随后中止、写轨迹并重置，历史恢复到本局战报。
- Protocol 0.4 增加 `ui.view`、`run.reset` 与按局指定的 `start.sessionMode`、`start.allowHumanTakeover`。回放拒绝接管。重置取消手势、恢复 1×、等待原生加载及转场落定，再经 `NGame.ReturnToMainMenu()` 清理。随后清空局级 Mod 状态与 HUD 控制账本，重新读取沙箱的进度基线。常驻模式下 Harmony 阻止写入 `progress.save`。
- 前台编排与后台单局分别占各自运行槽。后台单局、后台回放和 Phase 3 选手仍由独立 headless 进程执行。回归复现发行版资源加载的 `Invalid Task ID` 和独立 Wayland 启动崩溃，因而让 headless 与严格协议启动路径也复用现有的分帧主线程预加载补丁。

## 连局确定性

用 `FLOWTEST`、铁甲战士、A0 和同一模板，依次执行常驻 Run 1（live，允许接管）、`run.reset`、常驻 Run 2（replay，主动请求接管仍被拒绝）和独立冷启动 headless。每局执行同一组 16 次决策。

逐项比较三局的动作与接受/结算回执，并比较每次决策前后的 `canonicalDigest` 和 16 条 RNG 流的名称、种子与计数。回执比较排除各局的 `runId`。测试同时验证重置回到 `menu_ready`、倍速为 1、所有权 epoch 归零、旧动作序号无法查询，且沙箱中的 `progress.save` 字节一致。

最终构建实测，Run 1 与 Run 2 共用 PID **667383**，冷启动 PID **683097**。三者 **16/16 决策完全一致**，两进程均以退出码 0 关闭。首个决策前 digest 为 `21a8bf47910f206f3fb7a4c15da42d330a21a22a9cb9493d4842bc2b5d5409d3`，第 16 个动作结算后为 `8292956a0dcd1bc8a569e80674ab73e02aadc25138715631ce5791747a934ee6`。[逐决策数据](scheme_a_evidence/determinism.json) · [回归日志](scheme_a_evidence/pytest.log)

## Linux 真机单窗口

2026 年 12 月 7 日 14:07:02–14:08:16（上海时间），通过 `./run_arena.sh` 在 niri 的 HDMI-A-1 输出启动 1920×1080 全屏，使用 X11/XWayland。监督器 PID **456672**，Godot READY PID **456918**，niri 窗口 ID **111**，X11 窗口 ID **8388612**。`_NET_WM_PID` 在窗口出现与关窗前均回报 **456918**。

- 从启动前采到退出后，共 792 条 niri 窗口／进程表样本。窗口序列为 18 条空 → 768 条 `[111]` → 6 条空，每条有效窗口样本的 Godot PID 均为 456918。窗口峰值 **1**，对局切换期间重建次数 **0**。采样间隔中位数 92 ms，最大 143 ms。[采样](scheme_a_evidence/window-process.jsonl)
- 两轮均进入战斗、按 F8 全屏后切回分屏、点击「人工接管」并确认切换所有权，再实点「结束并返回大厅」。两轮从输入到 RPC 观测到大厅用时 36 ms、7 ms。加载中（`starting`）实点返厅 14 ms，已结束（`ended`）实点返厅 9 ms。四次点击均在原生主线程提交视图切换，测量值包含输入和 RPC 轮询延迟。六种阶段另有 Python 返厅收尾用例。[操作日志](scheme_a_evidence/desktop-checks.log)
- 分屏实测游戏 `(0, 0, 1472, 828)`、右栏 `(1472, 0, 448, 1080)`、底栏 `(0, 828, 1472, 252)`，边界相接、重叠 0 px。F8 将游戏改为 `(0, 0, 1920, 1080)` 并隐藏两栏。该会话整段 FPS 采样中位数为 60，加载与转场最低采样 25。
- 后台 headless PID **463981** 与前台重叠运行，完成 16 决策后用其记录发起可视回放。回放在前台同 PID 完成 16 决策并自动回大厅。两局主动返厅与回放均生成对应 JSONL、`recording_timeline.json` 和历史记录。加载期在第一条决策前中止，写入时间线与历史。
- 用 compositor 的关闭命令结束主窗，监督器正常退出，FMOD 已释放，loopback 服务端口关闭，本会话相关进程残留 **0**。本机原先运行的独立 Godot PID 3881911、窗口 ID 100 已计入启动前基线。验收前后最新 coredump 均为 **2026-12-07 13:56:18 CST，PID 228934**，会话新增 **0**。[测试前](scheme_a_evidence/coredump-before.txt) · [测试后](scheme_a_evidence/coredump-after.txt)

补测点击大厅右上角「退出」，监督器 PID 832336 正常退出，Godot PID 832538 已回收，服务端口关闭，新增 coredump 为 0。[退出按钮日志](scheme_a_evidence/exit-button.log)

## 截图

| 场景 | 实机截图 |
| --- | --- |
| 大厅与战报 | [启动大厅](scheme_a_screenshots/01-lobby.png) · [关窗前大厅](scheme_a_screenshots/13-final-lobby.png) |
| 第 1 局 | [分屏战斗](scheme_a_screenshots/02-round-1-split.png) · [F8 全画布](scheme_a_screenshots/04-round-1-f8.png) · [接管](scheme_a_screenshots/06-round-1-takeover.png) · [返厅收束](scheme_a_screenshots/08-round-1-returned.png) |
| 第 2 局 | [分屏战斗](scheme_a_screenshots/03-round-2-split.png) · [F8 全画布](scheme_a_screenshots/05-round-2-f8.png) · [接管](scheme_a_screenshots/07-round-2-takeover.png) · [返厅收束](scheme_a_screenshots/09-round-2-returned.png) |
| 其他阶段 | [加载中返厅](scheme_a_screenshots/10-loading-return.png) · [已结束状态](scheme_a_screenshots/11-ended-match.png) · [已结束返厅](scheme_a_screenshots/12-ended-return.png) · [嵌入回放](scheme_a_screenshots/14-visible-replay.png) |

## 构建、回归与只读核验

| 命令 | 结果 |
| --- | --- |
| `NuGetAudit=false make -C ninefold sim` | 通过，0 警告、0 错误。[构建日志](scheme_a_evidence/build.log) |
| `make -C ninefold test` | 通过，覆盖战斗、奖励、选牌、地图推进和退出。[测试日志](scheme_a_evidence/make-test.log) |
| `ruff check backend`、`ruff format --check backend` | 均通过，38 个文件符合格式要求。 |
| `SL2_PERSISTENT_GUI_TEST=1 .venv/bin/python -m pytest -x -vv -ra backend` | 70 通过，2 项旧版 HUD GUI 用例因各自的 opt-in 条件跳过。常驻宿主复用、连局确定性、六阶段返厅、旧协议、独立进程、严格回放和锦标赛用例均通过。[回归日志](scheme_a_evidence/pytest.log) |


`ninefold/src/Core/` **3,909 文件**，`data/userdata.template/` **4 文件**。修改前后按同一顺序生成的文件路径与逐文件 SHA-256 清单逐字节一致。两份清单的 SHA-256 均为 `e80c5d69273a505563f78d2478219663579a7edffddb4e68ab4a8c66af8ddddd`。

早期排障的 coredump 记录为 13:45:07（PID 10210，headless）、13:48:37（PID 13764，常驻宿主退出）与 13:56:18（PID 228934，headless）。独立 Wayland 回归另有 14:15:53（PID 629857）一次崩溃。正式采样期间有三条发行引擎 `Invalid Task ID`，出现在返厅期间的主菜单资源加载，随后加载完成。关窗仍有发行引擎 RID 释放告警。真机覆盖 Linux niri/XWayland。
