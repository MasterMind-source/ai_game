# Ninefold Echoes 第二轮全项目代码级 Review

评审日期：2026-12-07。范围：`ninefold/src/mods/ninefold.sim/`、`backend/sl2_arena/`、`backend/tests/`、两端启动脚本、核心文档及发行副本。以下路径均相对于项目根目录。结论以本轮现行源码为准；既有修复报告只用于确定待核查项。本轮严格只读，唯一写入物为本报告。

## 1. 结论与计数

Linux 原生桌面、常驻宿主、单局/赛事、轨迹和大厅的主路径已经形成可继续开发的基础。首轮 P1-01～P1-08 中 **6 项主问题闭环、2 项部分闭环**；本轮确认 **P0 0、P1 2、P2 6、P3 3** 项新发现或未闭环问题。计数按根因，原编号沿用首轮含义；P1-09、P2-04/06、P3-01/02 单列为已知暂缓项，不计入上述数量。P3-03/04 仍在本轮问题数内。

**进入下一阶段的条件**：可以开展算法结构与观众界面的增量开发；在用成绩判定多算法优劣或扩大赛事规模之前，须先解决 P1-02/03、P2-09/10 及速度计分口径。Windows 交付仍受 P1-09 实机门禁约束。纯托管、字体和发行副本在源码/静态层面符合当前约束，不能据此宣称 Windows 或真实 GUI 已验收。

## 2. 首轮问题闭环

| 首轮项 | 本轮判定 | 现行源码证据与边界 |
| --- | --- | --- |
| P1-01 宿主 reset 故障 | 主路径闭环 | `backend/sl2_arena/server/manager.py:131-156` 用代次隔离 faulted；`backend/sl2_arena/desktop.py:66-113,115-144` 检测 RPC/进程故障并限次重启；`backend/sl2_arena/runner.py:592-614` 将 reset 故障上报而不覆盖已提交结果。真 GUI 长时故障仍未在本轮重测。 |
| P1-02 取消策略/等待 | **部分闭环，见 V2-P1-01** | `backend/sl2_arena/runner.py:155-171,310-342,502-511` 中断编排等待和进程；但决策及模型请求仍可在取消后运行。 |
| P1-03 RPC 过期/代次 | **部分闭环，见 V2-P1-02** | `ninefold/src/mods/ninefold.sim/SimRpc.cs:202-240,249-269` 有截止及取消；`backend/sl2_arena/rpc/client.py:120-143,220-250,296-339` 给控制附带 `runId`；但宿主 `ninefold/src/mods/ninefold.sim/SimHostControl.cs:115-118` 仍接受省略该字段。 |
| P1-04 父动作终态 | 主路径闭环 | `ninefold/src/mods/ninefold.sim/SimProtocol.cs:253-275,325-365` 追踪父动作及过渡任务并解绑执行对象；`backend/sl2_arena/runner.py:767-782,1068-1070` 等最终状态；`backend/tests/test_batch1_lifecycle.py:178-208` 覆盖取消和失败路径。 |
| P1-05 竞技资格 | 主规则闭环，另见 V2-P2-06 | `backend/sl2_arena/results.py:4-48` 排除回放、人工接管及运营异常；`backend/sl2_arena/analytics/__init__.py:34-62`、`backend/sl2_arena/server/manager.py:190-219` 复用同一规则。轨迹文件失效后的可回放展示另有缺口。 |
| P1-06 持久化容错 | 主路径闭环 | `backend/sl2_arena/server/history.py:23-85` 逐条隔离并调和终局；`backend/sl2_arena/tournament/seed_pools.py:41-76` 逐项校验；`backend/sl2_arena/tournament/__init__.py:917-970,1050-1105` 恢复与重建子时间线。完整报告已落盘后的外部二次损坏不在该主路径保证内。 |
| P1-07 512 局 WS 预算 | 主路径闭环 | `backend/sl2_arena/tournament/__init__.py:355-400,412-446` 发送摘要和限频更新；完整构筑留在单场详情。既有预算测试在 `backend/tests/test_tournament.py:644-713`，本轮未重跑。 |
| P1-08 热刷新隔离 | 主路径闭环 | `backend/sl2_arena/agents/registry.py:37-50,75-118,165-174` 隔离加载并替换快照；`backend/sl2_arena/server/manager.py:257-259,296-309` 固定局级实现元数据；`backend/sl2_arena/tournament/__init__.py:471-501` 固定赛事选手快照。下游统计混合版本见 V2-P2-04。 |

首轮已实施的 P2 共 14 项，**9 项主路径闭环、5 项部分闭环**。P2-02/03/05/07/12/13/14/15/16 的关键实现已落地：如 `ninefold/src/mods/ninefold.sim/SimProtocol.cs:359-365` 的账本解绑、`backend/sl2_arena/runner.py:688-705` 的工件指纹、`backend/sl2_arena/server/history.py:47-85` 的终局恢复、`ninefold/src/mods/ninefold.sim/arena_lobby.gd:384-400` 的 revision 拒旧、`backend/sl2_arena/native_hud.py:297-333,415-451` 的结算状态与详情裁剪。P2-01/08/09/10/11 的剩余边界分别列于第 3 节。闭环仅指已核到的代码契约，不等于本轮完成真机或长期负载验收。

## 3. 新发现与未闭环问题

### P0（0）

未确认 P0 级问题。

### P1（2）

#### V2-P1-01 · P1-02：取消后策略和模型调用未真正停止

- **位置/符号**：`backend/sl2_arena/runner.py:161-171` `RunOrchestrator.abort/terminate`、`:297-342` `_decide`；`backend/sl2_arena/agents/llm.py:396-428,462-511` `LLMAgent._complete/_decide`。
- **根因与触发**：编排器放弃等待并回收宿主，但决策 daemon 线程没有接收局级取消令牌。LLM 的 `Attempt.canceled` 仅在模型步骤自身结束/超时后设置；策略仍可在旧局取消或人工接管期间继续请求与重试。`_decide` 在 `future.done()` 后才丢弃所有权已改变的结果，所以**不能**推断同一外层 Agent 必然并发；但交还 AI 可能被旧决策阻到自身截止。
- **影响**：停止动作对模型成本和接管后的恢复延迟没有有界的局级保证，非协作插件可留下后台工作。进程关停已变为有界，这是对首轮风险的重要缓解。
- **建议**：把同一取消/所有权代次传入策略与传输调用；取消时停止后续重试、关闭正在读的响应；不协作插件用可强制回收的执行隔离，并测试取消、接管、交还三个时序。

#### V2-P1-02 · P1-03：宿主仍接受没有 `runId` 的局级写命令

- **位置/符号**：`ninefold/src/mods/ninefold.sim/SimHostControl.cs:115-118` `SimHost.MatchesRun`；`SimHost.cs:120-135` `RequestReset`；`SimProtocol.cs:215-234` `SetSpeed`；`SimArenaLayout.cs:117-134` `SetView`；`SimRpc.cs:362-371` 分派。
- **根因与触发**：`MatchesRun` 在请求完全省略 `runId` 时直接返回 true。虽现行 Python `Protocol04Client` 对这些命令附带局 ID（`backend/sl2_arena/rpc/client.py:220-250,320-339`），仍可由直连 RPC 的旧/并行客户端发送不带 ID 的 `run.reset`、`run.abandon`、`speed.set` 或 `ui.view`，作用于当前新局。
- **影响**：跨局代次隔离依赖客户端自律，前台进行中的对局可被过期控制改变或重置。这是首轮 P1-03 的宿主端剩余部分。
- **建议**：所有局级写命令强制要求显式非空 `runId` 并匹配当前局；真正的菜单级 `ui.view`/reset 单独设计带 `startEpoch` 或宿主代次的请求。补省略 ID、旧局 ID、reset 中重试的协议回归。

### P2（6）

#### V2-P2-01 · P2-01：Windows 子进程树和硬退出沙箱仍无归属恢复

- **位置/符号**：`backend/sl2_arena/rpc/launcher.py:20-43,122-130` `reap/ProcessLauncher.__enter__`；`backend/sl2_arena/rpc/sandbox.py:25-46,70-76` `SandboxDirManager`。
- **根因与影响**：Linux 新会话及 `killpg` 已覆盖辅助进程；Windows 分支仍仅 terminate/kill 直接子 PID，未建立 Job 对象。沙箱只由本进程的 `TemporaryDirectory` 上下文清理，监督器遭硬杀时没有下次启动的有证据认领/回收。Windows 辅助进程及缓存可能残留；当前没有 Windows 实机复现证据。
- **建议**：Windows 使用受测 Job 对象或等效进程树生命周期；为沙箱写入实例身份并在安全验证 PID/启动标识后回收，纳入 P1-09 平台验收。

#### V2-P2-02 · P2-09：桌面与独立服务仍可覆盖同一数据目录

- **位置/符号**：`backend/sl2_arena/desktop.py:32-51` `_desktop_instance`；`backend/sl2_arena/server/__main__.py:6-9` `main`；`backend/sl2_arena/server/app.py:55-56` `create_app`；`backend/sl2_arena/server/manager.py:104-112,386-391` `ArenaService`；`backend/sl2_arena/server/history.py:87-94` `RunHistory.save`；`backend/sl2_arena/tournament/seed_pools.py:41-76,92-121` `JsonCatalog`。
- **根因与影响**：文件锁仅围绕桌面入口。独立 server 可同时加载同一 `trace_dir` 的内存快照，随后双方以整文件原子替换提交历史/目录；原子写防截断，但不防跨进程丢失更新。Batch 2 的取消先落盘与无冲突导出解决了其它子问题，单写者约束尚未形成。
- **建议**：为所有可写入口共用按规范化数据目录加锁的单写者协议，或将多写者改为真正的事务存储；增加双进程同目录竞争用例。

#### V2-P2-03 · P2-08：新版速度分采用不相称的时间分母

- **位置/符号**：`backend/sl2_arena/tournament/ranking.py:47-52,78-96` `_matrix_standings`；`:10-12` 排名规则版本。
- **根因与影响**：v3 用平均**单步决策耗时** `avg_decision_ms`，却继续除以**整局** `per_run_timeout_sec*1000`。默认 600 秒超时时，30 ms 与 100 ms 的算法即使配置 100 点速度权重，每局仅相差约 0.012 点；速度项几乎只奖励“有值”的局，而难以区分策略速度。v2 采用整局耗时，版本已区分，旧报告复算路径仍保留。
- **建议**：冻结明确的单步基准/归一化尺度或恢复整局墙钟口径；记录缺失决策耗时的处理规则，给典型延迟差设置可解释的积分验收样例。

#### V2-P2-04 · P2-10：算法统计仍按 ID 混合实现与参数版本

- **位置/符号**：`backend/sl2_arena/analytics/__init__.py:34-62,130-165` `_effective/summarize`；`server/manager.py:296-309` 算法元数据；`runner.py:688-705` 轨迹头。
- **根因与影响**：每局已保存实现指纹和有效参数，但 `_effective` 不提取，`summarize` 只以 `algorithm_id` 分组，甚至用当前注册表 display_name 覆盖历史名称。热刷新或参数变体后的新旧成绩、耗时合并展示，无法作为下一阶段多算法比较依据。
- **建议**：以持久化的实现 SHA/版本、有效参数、模型及角色/进阶构成分析分层键；保留历史名称，配对种子样本单独汇总，并为旧记录标记身份未知。

#### V2-P2-05 · P2-11：观战榜与赛事摘要仍在更新路径全量扫描

- **位置/符号**：`backend/sl2_arena/native_hud.py:361-400` `NativeHud.push`；`server/manager.py:438-488,515-560` `_leaderboard`；`tournament/__init__.py:412-458` `_publish/_summary/_standings`；`analytics/__init__.py:65-95` `_records`。
- **根因与影响**：HUD 每次有效推送重新读取同种子历史、赛事成绩并排序；赛事摘要每次重算全部比赛行与排名。512 局消息预算和限频已修复，但历史规模增长时仍将工作量放在实时路径。此为代码复杂度确认的容量风险，本轮没有长历史性能测量，不能断言当前交互已超时。
- **建议**：按 seed/角色/进阶维护失效式索引或增量榜，赛事仅重算变化行；用真实 512 局和增长的历史规模建立延迟基线后设门限。

#### V2-P2-06 · 可回放标志不校验轨迹仍存在且完整

- **位置/符号**：`backend/sl2_arena/results.py:22-29` `result_qualification`；`server/manager.py:190-219` 历史 API；`tournament/__init__.py:392-399` 摘要；`agents/replay.py:20-54` `ReplayAgent.__init__`。
- **根因与影响**：资格函数只检查 `trace_path` 非空、状态与严格性。轨迹丢失/截断后大厅仍提供回放入口，真正创建 ReplayAgent 时才读取并拒绝，得到失败请求。竞技资格本身仍按共同规则正确剔除回放与接管。
- **建议**：加载/恢复索引时验证轨迹存在及头尾完整，缓存可回放状态与诊断；文件变化时失效，避免列表请求逐次全量解析。

### P3（3）

#### V2-P3-01 · 终局返回时大厅过早解除“结算中”门禁

- **位置/符号**：`ninefold/src/mods/ninefold.sim/SimArenaLayout.cs:136-165` `ReturnToLobby/SwitchView`；`arena_lobby.gd:268-285,384-400,493-515` `focus_match/_store/_update_form`；`backend/sl2_arena/server/manager.py:382-385` `start_run`。
- **根因与影响**：`hold_on_end` 先提交 completed，点击返回大厅后 `_settling` 会因该终态记录立刻清空，尽管宿主可能仍在 reset 或已 faulted。“开始”按钮可点击而服务端返回 409；后台仍能正确拒绝，没有发现跨局写入。
- **建议**：大厅以 `/api/health` 的 `foreground_ready/foreground_state` 控制可见局按钮及错误提示，保留 reset 进度直到服务端 ready。

#### V2-P3-02 · 首轮 P3-03 构筑差分仍是快照推断

- **位置/符号**：`backend/sl2_arena/deck.py:10-50` `DeckRelicDiffTracker.observe`；`native_hud.py:353-355` `record_diff`。
- **影响与建议**：同 ID 移除旧牌并获取更高升级牌会被推断成升级；HUD 新遗物集合只在移除时清掉。用于叙述时应标明推断，后续有稳定实例/事件源时再改为真实变化，并为“新增”设展示期限。

#### V2-P3-03 · 首轮 P3-04 真 GUI/Windows/长局门禁仍不足

- **位置/符号**：`backend/tests/test_desktop.py:487-491` 持久 GUI 显式开关；`backend/tests/test_ui_pivot.py:245-247` 的可见 GUI 条件用例；`backend/tests/test_unit.py:179-259` 的重试替身覆盖。
- **影响与建议**：新增状态机已有内存回归用例，Windows、真实鼠标/手柄/F8、长局 RSS 与异常关闭仍未进入默认快速门禁。建立独立平台验收矩阵；不以本轮静态 Review 代替真机结果。

## 4. 近期逻辑专项核查

| 主题 | 现行契约与评语 |
| --- | --- |
| `start_paused` | 大厅单局 live 默认传 `start_paused=true`，可视 replay 也传 true（`ninefold/src/mods/ninefold.sim/arena_lobby.gd:539-560`）。runner 在首个观察后构建 HUD，`_decision_at_boundary` 等待 resume 才调用策略（`backend/sl2_arena/runner.py:646-669,264-295`）。`backend/tests/test_desktop.py:189-360` 用内存宿主确认待命时未提交动作。HTTP 控制端仍可主动 resume/接管，属于显式控制能力；目前没有证据显示导致双重动作。 |
| `hold_on_end` | 仅常驻宿主生效（`backend/sl2_arena/runner.py:126-128`）；自然胜败且 `completed` 才设置保留（`backend/sl2_arena/runner.py:1101-1111`），先写轨迹/时间线和历史，再等待返回（`backend/sl2_arena/runner.py:387-399,400-414,450-476`）。大厅返回走 `abort_match` 释放等待，随后 `run.reset`（`ninefold/src/mods/ninefold.sim/SimArenaLayout.cs:136-145`、`backend/sl2_arena/runner.py:592-614`）。其它终态按普通回收；见 V2-P3-01 的按钮时序。 |
| 人工接管/F8/关窗 | `ninefold/src/mods/ninefold.sim/SimHostControl.cs:58-95` 在动作、选择和原生手势边界切所有权；`ninefold/src/mods/ninefold.sim/SimHudOverlay.cs:21-23,456-474` 以 F8 为默认切换键并检查冲突；`ninefold/src/mods/ninefold.sim/SimArenaLayout.cs:52-95,215-229` 接管窗口关闭、清理输入及切换视图。F8 在 lobby 被忽略，在 match 可切分屏/全屏；终局保留时可用。`backend/sl2_arena/desktop.py:115-144,163-194` 监控退出/心跳并关闭服务。接管中的旧策略资源问题见 V2-P1-01。 |
| 药水过渡帧 | `ninefold/src/mods/ninefold.sim/SimObservation.cs:214-230,346-354` 仅在已有其它合法房间/战斗动作时加入药水；0 能量不会单独删除 `end_turn`，因为 `canAct` 不以能量为条件，`AddCombatActions` 仍生成 `end_turn`。`ninefold/src/mods/ninefold.sim/SimFlowProtocol.cs:162-302` 的战斗外正常房间主要提供选择/离开动作。若未来引入“仅可用/弃药水”而无其它动作的稳定房间，该过滤会隐藏它；当前未找到现行可稳定复现的此类房间，作为能力边界而非本轮确认缺陷。 |
| stale 观察重试 | `backend/sl2_arena/runner.py:872-945` 在 `ERR_STALE_OBSERVATION` 后刷新观察并重决策；只在 submit 成功后增加 `action_seq`、写 decision/调用记录，严格 replay 立即报 drift。`backend/tests/test_unit.py:179-259` 有重试上限和序号断言；未发现该热修造成的直接日志/HUD/计时错位。 |
| 宿主恢复 | `backend/sl2_arena/desktop.py:66-113,115-144` 心跳阈值 15 秒、按代次上报并最多三次重启；`backend/sl2_arena/rpc/launcher.py:20-43` Linux 进程组回收。Windows 与硬退出边界见 V2-P2-01。 |
| 跨端/HUD | `backend/sl2_arena/native_hud.py:232-250,361-451` 按局 ID 消费控制，优先裁剪详情以保留关键状态；`ninefold/src/mods/ninefold.sim/SimHostControl.cs:120-143` 使用局 ID/序号队列和 ACK；`ninefold/src/mods/ninefold.sim/arena_lobby.gd:384-400` 按 revision 拒绝旧视图。极端情况下仍有最终整帧丢弃分支（`backend/sl2_arena/native_hud.py:447-449`），本轮未证实合法游戏输入可到达；终局回厅的 health 门禁见 V2-P3-01。 |
| 托管、字体、发行 | `ninefold/src/mods/ninefold.sim/Ninefold.Sim.csproj:3-20` 为 `net9.0` 托管引用。Mod 源码静态检索未发现 `DllImport`、`LibraryImport`、`NativeLibrary` 或 OS 字体路径；`ninefold/src/mods/ninefold.sim/arena_lobby.gd:3-5` 与 `ninefold/src/mods/ninefold.sim/SimHudOverlay.cs:442` 指向包内 `res://themes/fonts/zhs/`。发行 DLL 与 Release DLL SHA-256 均为 `4a25139fb95e6274e85bfc4b4d864a02ac8a10b125466e5c080ffed03d0e9f12`；两个场景、大厅脚本和清单与源码逐字节一致。仅静态证据，不宣称运行时字体或 Windows 加载通过。 |

## 5. 已知暂缓项（不计入新问题）

| 编号 | 当前边界 |
| --- | --- |
| P1-09 Windows 实机交付 | `backend/sl2_arena/rpc/config.py:37-46,79-84` 默认需要 `ninefold/dist/ninefold/ninefold.exe`；当前目录只有 Linux ELF `ninefold`。`run_arena.bat:34-50` 未能代替可执行包和实机装配验收。 |
| P2-04 多算法深度博弈 | `backend/sl2_arena/agents/heuristic.py:29-75,77-100` `HeuristicAgent` 与 `backend/sl2_arena/agents/bots/policies.py:16-55` `RankedAgent` 仍为浅规则基线；需要结构化效应与配对基准后才能提高策略深度。 |
| P2-06 实时 LLM | `backend/sl2_arena/agents/llm.py:396-428,462-518` `LLMAgent` 的供应商响应、预算与兜底契约仍按首轮暂缓；V2-P1-01 的取消边界在接入真实模型前须先处理。 |
| P3-01 旧兼容层 | `backend/sl2_arena/server/__main__.py:6-9` 与 `backend/sl2_arena/window/layout.py:52-114` 仍保留 Web/外部布局兼容路径。 |
| P3-02 文档同步 | `docs/ARCHITECTURE.md:10-20,163-183` 与 `docs/PROTOCOL_0_4.md:183-184` 仍描述旧 Web HUD/布局热键，和当前单窗口原生入口不一致。 |

## 6. 验证及限制

- 本轮未运行全量 pytest、Godot、构建或可见 GUI，也未联网。静态检查均清除 `DISPLAY`、`WAYLAND_DISPLAY`、`NIRI_SOCKET`、`SL2_NATIVE_HUD_GUI_TEST`、`SL2_PERSISTENT_GUI_TEST`；`bash -n run_arena.sh` 通过，后端与测试共 50 个 Python 文件完成只读 AST 解析。
- 对 DLL、三份 UI 文件及 Mod 清单做只读 `sha256sum`/`cmp`；`ninefold/dist/ninefold/ninefold` 经 `file` 确认是 Linux x86-64 ELF。未对 `.npk` 中资源执行运行时检查。
- 项目根目录及 `ninefold/` 无 Git 元数据、无本仓 AOCI；不能提供 Git diff 或声称以提交版本为基线。既有测试与批次报告仅作覆盖参考，本轮没有把未执行的测试称为通过。
- 确定性缺陷由所列现行源码分支触发或代码契约推出；容量和平台条目属于明确标注的待实测风险。未进行破坏性故障注入或长局性能试验。
