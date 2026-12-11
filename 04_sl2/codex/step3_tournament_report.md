# Step 3 · 同种子并发锦标赛与轻量时间线验收

验收日期为 2026 年 12 月 7 日。环境为 Linux、niri 25.11 / Wayland、1920×1080 逻辑画布、.NET SDK 9.0.321、Python 3.12.13。

## 实施

- 锦标赛调度器默认并发 2，为每位选手从同一冻结模板创建独立沙箱并启动 `--headless` 进程。FastAPI 提供开赛、查询与取消，HudHub 推送进度及排名。Godot 大厅显示当前场次和历史，分屏右栏读取同种子持久化榜单。
- `tournament_report.json` 持久化选手结果、构建与模板散列及版本化排名。单局与合并的 `recording_timeline.json` 保存轻量事件、相对时间和 JSONL 锚点，供录屏与视频剪辑使用。
- 桌面单入口为 `python -m sl2_arena.desktop`，由同一进程托管本机服务并监督 Godot 大厅与对局。Linux 从项目外调用 `run_arena.sh` 已实测进入大厅。Windows 批处理调用同一入口，实机运行待验证。

## Linux 真机闭环

通过 Linux 启动脚本打开原生大厅，使用本机 REST 提交 `FLOWTEST`、IRONCLAD、A0、标准开局、`concurrency=2`、`max_decisions=12`。两个启发式选手的 `ninefold --headless` 进程同时可见，拥有不同 PID、独立沙箱和独立引擎 `run_id`。锦标赛在 **20.437 秒**内完成。

| 名次 | 选手 | PID | 引擎 run_id | 状态 | 决策 | 耗时 |
| ---: | --- | ---: | --- | --- | ---: | ---: |
| 1 | Heuristic A | 1875294 | `e167a89d9d0a454c86e723d5bb800e6d` | `stopped` | 12 | 20.237 秒 |
| 2 | Heuristic B | 1875311 | `535921661ff048019a0e04afa89b3cc2` | `stopped` | 12 | 20.253 秒 |

- 两局完整终局相等，均为第 2 层、80/80 HP、99 金、0 Boss，达到决策上限后主动放弃。终局 canonical hash 为 `7aa2c642c2088ae43dc5847b3e781ba1064cb65980c1545839ecf56501773b9b`。
- 从磁盘读取战报，按 `sl2-same-seed-v1` 离线复算，完整排名 **2/2 行一致（100%）**。每局 JSONL 有 26 条记录，单局时间线各有 30 个事件，合并时间线共 60 个事件。两个引擎 `run_id`、24 个决策锚点、24 个动作结算锚点及 2 份完整终局全部相符，最终 `decision_seq/action_seq` 均为 `12/12`。合并时间线逐局投影与单局时间线一致，事件顺序连续。
- 退出并重启原生大厅，历史接口恢复完整战报与排名。用 `FLOWTEST` 开启可见对局，右栏显示 Heuristic A 与 Heuristic B 均到第 2 层，RPC 核对游戏区为 `(0, 0, 1472, 828)`、右栏为 `(1472, 0, 448, 1080)`。中止可见局后回收进程和沙箱，并自动返回大厅。
- 取消场在双进程就绪后发起取消，0.571 秒内收束，两名选手均为 `aborted`。超时场将单局上限设为 3 秒，两名选手均为 `timeout`，含进程回收的实际耗时分别为 6.049 和 6.062 秒。两场的进程和沙箱均回收，战报均可离线复算。

最终发行版的原始数据保存在 `data/step3_acceptance/post-fix/`。见 [完赛战报](../data/step3_acceptance/post-fix/tournaments/0e3eee9bb61449cd9ac8a5ed7c2ad155/tournament_report.json)、[合并时间线](../data/step3_acceptance/post-fix/tournaments/0e3eee9bb61449cd9ac8a5ed7c2ad155/recording_timeline.json)、[验收数据](../data/step3_acceptance/post-fix/evidence.json) 与 [最终校验](../data/step3_acceptance/post-fix/validation.json)。战报中的引擎及 Mod SHA-256、四份模板散列均与本次运行文件一致。取消和超时场也完成离线复算及回收核验。

此前的原生表单补测通过桌面单入口启动大厅，使用 niri 下的虚拟输入设备填写种子 `flowtest` 和 16 次决策上限，点击启动。两个真实 Headless 进程并发占用独立端口 40493、35487，分别在 23.379 和 23.386 秒收束，排名复算 2/2 一致。两份 JSONL 各 34 条记录，合并时间线 74 个事件，逐局及合并时间线的引擎 ID、决策与动作序号、完整终局均与 JSONL 一致。结束后两个 PID、监听端口和沙箱均已回收。见 [原生提交验收数据](../data/step3_acceptance/native-form-verified/evidence.json)。

## 截图

既有 7 张 PNG 均可解码，其中 06 与 07 均为普通大厅空表单，内容完全相同。原分屏图记录了榜单空态。已补拍有实际名次的分屏和真实填写后的锦标赛表单；最终发行版再补一张完整 1920×1080 画布的持久化榜单。保留重复的 07 原图，但不将其作为已填写表单的证据。

- [并发配置](step3_screenshots/01_concurrent.png) · [双选手同场运行](step3_screenshots/02_tournament_live.png) · [重启恢复完赛排名](step3_screenshots/03_restarted_standings.png)
- [分屏榜单空态](step3_screenshots/04_embedded_persistent_board.png) · [取消状态](step3_screenshots/05_cancelled.png) · [大厅表单](step3_screenshots/06_final_lobby_form.png)
- [同种子持久化榜单实绩](step3_screenshots/08_embedded_restored_standings.png) · [原生锦标赛表单已填写](step3_screenshots/09_native_tournament_form_filled.png)
- [最终发行版 · 完整分屏与重启恢复的同种子榜单](step3_screenshots/10_post_fix_persistent_board.png)（游戏 1472×828、右栏 448×1080、底栏 1472×252，无重叠）

## 构建与回归

| 检查 | 结果 |
| --- | --- |
| `NuGetAudit=false make -C ninefold sim` | 0 警告、0 错误。发行目录的 DLL、配置、场景、GDScript 共 5 项与构建来源逐字节一致 |
| `make -C ninefold test` | 通过。首战、金币及卡牌奖励、地图推进与 RPC 正常退出均确认 |
| `ruff check backend`、`ruff format --check backend` | 通过，38 个文件格式一致 |
| Python 3.12 `python -m pytest -q backend` | **63 通过、2 跳过**，443.12 秒。两项跳过为需显式启用的原生 HUD 接管交互测试 |

最终全量回归使用 Python 3.12.13 串行执行，包含 Headless、普通 Wayland 和嵌入 Wayland 三种严格重放。后台不可见的 Wayland 窗口曾在启动／预加载阶段超时；最终复跑在各 GUI 窗口创建时通过 niri 呈现窗口，原测试断言及超时保持不变，完整套件通过。试验性的资源加载改动已撤销；保留此前 Mod 等待预加载结束再开放开局的保护。Python 测试有一条 Starlette TestClient 依赖弃用提示。构建、原生流程、Ruff、pytest 和窗口呈现记录见 [验证日志目录](../data/step3_acceptance/post-fix/validation/)。

本目录没有 Git 元数据，无法生成 Git diff；本轮以临时备份差异、发行文件比对及保护目录清单验收。未改 `ninefold/src/Core/` 或模板。Mod 仍为纯托管 `net9.0`，Python 保持 3.12；Windows 启动与参数由既有单测覆盖，Windows 实机验收仍待部署时补做。

## 保护目录与进程

清单以排序路径为键、文件 SHA-256 为值，紧凑 JSON 序列化。Step 1 使用项目根目录相对路径，Step 2 使用各保护目录相对路径，两种计算结果均与对应报告一致。

| 目录 | 文件数 | Step 1 清单 SHA-256 | Step 2 清单 SHA-256 |
| --- | ---: | --- | --- |
| `ninefold/src/Core/` | 3,909 | `e360623416a047e52704f23fb2fb5cd031cd8487de5c09a221f712343c7ba5ed` | `acbc821affa1eb3d4b51a5cd4780c0278c91dd4447b1b2cc7600ed6d6bf92c95` |
| `data/userdata.template/` | 4 | `bde51d457e3f105285eb19e8df3b7a871f78e1c3ef6f5a36caa45a91354c542d` | `8b60621d694e13a0623fed9c9a4e902e1f5d3b5b2fef80fd3e57710c5c74f07b` |

收尾检查 `ninefold`、`uvicorn` 和 `sl2_arena.desktop` 残留均为 **0**，niri 中无 Ninefold 窗口。
