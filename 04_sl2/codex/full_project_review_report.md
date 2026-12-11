# Ninefold Echoes 全项目代码评审

评审日期为 2026 年 12 月 7 日。范围为 `04_sl2` 的竞技场宿主、后端、两端启动入口、测试及协议文档。本文引用的路径均相对于项目根目录。问题按根因计数，Windows 清单、覆盖矩阵和路线图复用问题编号。

## 1. 总体评价与架构健康度

**Linux 主链架构成立，主要风险集中在异常收敛和竞技数据的可信度。** 桌面入口启动一个回环 API 和一个常驻 Godot 窗口。该窗口内的 `SubViewport` 承载游戏，Python 后端负责决策、赛事及持久化。单局前台和后台使用不同运行槽，赛事再使用独立的全局信号量。宿主已经具备主线程派发、稳定窗口、合法动作表以及逐步重放校验，可支撑下一阶段的策略框架。宿主故障后的可用状态、父动作终态、策略实现身份和统计样本资格需要先收敛。Windows 当前工作区缺默认发行目标，平台实测门禁仍待完成。

| 级别 | 数量 | 判定标准 |
| --- | ---: | --- |
| P0 阻断 | 0 | 已确认的一般主路径阻断或不可恢复损害 |
| P1 高优先 | 9 | 对局恢复、竞技结果、受支持规模或交付门禁受影响 |
| P2 中优先 | 16 | 特定条件下的正确性、扩展性或操作体验问题 |
| P3 建议优化 | 4 | 维护、文档或验收成本问题 |

| 维度 | 实际路径与健康度 | 主要关注点 |
| --- | --- | --- |
| 架构与生命周期 | `DesktopSupervisor.run/_foreground` 先绑定 API 套接字，再通过 READY 标识附接宿主。前台复用容器，后台每局复制沙箱。见 `backend/sl2_arena/desktop.py:59-86,105-128`、`backend/sl2_arena/server/manager.py:211-223,311-334`、`backend/sl2_arena/runner.py:459-506`。 | 宿主健康、单局取消、进程归属和兼容入口 |
| 宿主与协议 | `SimRpc.Serve/Pump` 分离解析和 Godot 调用，队列上限 64、每帧最多派发 8 个。HUD 的最新值邮箱有锁，渲染由场景线程消费。`SimProtocol.Submit` 用局标识、动作序号、观察版本和稳定句柄判定接受与重试。见 `ninefold/src/mods/ninefold.sim/SimRpc.cs:112-233`、`SimHudFeed.cs:16-37,75-79`、`SimProtocol.cs:119-209`。 | 过期请求、父动作最终结果、重置隔离、快照成本 |
| 算法 | `AgentDecision.resolve` 校验窗口内动作及多选约束。公开视界删除审计字段和抽牌堆顺序。三种规则基线及一个确定性随机基线都可从引擎合法动作入口运行。见 `backend/sl2_arena/agents/base.py:7-34,37-101`、`agents/bots/builtins.py:4-46`。 | 热更新隔离、有效参数、结构化特征和策略深度 |
| 赛事与统计 | 四种赛制共用 seed × ascension × character × entrant 矩阵，最多 512 局。单赛事默认并发 2，跨赛事最多 4 个工作槽。每赛事冻结模板副本，离线按版本复算结果。见 `backend/sl2_arena/tournament/__init__.py:49-52,70-166,193-214,285-378,502-537`、`tournament/ranking.py:122-137`。 | 大矩阵推送、终局恢复、统计口径和索引扩展 |
| 跨平台 | 两个脚本进入同一桌面模块。Python 分别覆写 Linux 的 XDG 路径和 Windows 的 APPDATA/LOCALAPPDATA，启动控制通道固定 UTF-8，并使用系统分配的 Godot RPC 端口。见 `run_arena.sh:16-37`、`run_arena.bat:11-50`、`backend/sl2_arena/rpc/sandbox.py:48-68`、`rpc/launcher.py:76-112,119-149`。 | Windows 装配、回收行为和存档验证 |
| 原生 UI | `arena_shell.tscn` 在统一的 1920×1080 逻辑坐标空间布局，分屏游戏区域 1472×828，游戏鼠标事件由容器裁剪。HUD 支持榜单、遗物和卡组滚动，并在切局时清扫展示。见 `ninefold/src/mods/ninefold.sim/arena_shell.tscn:12-21,37-93`、`SimHudOverlay.cs:162-194,223-252,516-541`。 | 实时同步、完整构筑、输入焦点和本地化 |
| 测试与文档 | 后端已有真机协议、隔离、重放、赛事 watchdog、离线计分及 API 测试。持久前台真机测试依赖隔离的 niri 环境，当前文档仍混有旧 Web 架构。见 `backend/tests/test_integration.py:63-216,253-407`、`test_desktop.py:293-344`、`docs/ARCHITECTURE.md:7-22,163-183`。 | 故障注入、跨平台真机矩阵、文档事实源 |

表中简写的相邻文件以同一行的完整目录为准。下文每项缺陷给出完整路径。

## 2. 分级问题清单

### P0 阻断（0）

本次审阅未确认达到 P0 定义的问题。Windows 默认发行包缺口单列为 P1-09，并纳入该平台的发布门禁。

### P1 高优先（9）

#### P1-01 · 前台宿主重置故障持续接受新对局

- **位置**　`ninefold/src/mods/ninefold.sim/SimHost.cs:108-124,127-188` 的 `RequestReset/TickReset`，`backend/sl2_arena/runner.py:459-478` 的 `_run`，`backend/sl2_arena/server/manager.py:118-149,216-223,531-541`，`backend/sl2_arena/desktop.py:59-86` 的 `_foreground`。
- **现象与根因**　重置异常会锁存 `_resetError`，后续重置直接拒绝。长时间无法进入 `MenuReady` 的重置也缺宿主端的退出策略。Python 在 `finally` 内重置，异常会覆盖已返回的比赛结果或原异常。服务随后释放槽位，`foreground_ready` 仍由 `_host` 是否存在决定。监督器只轮询进程退出，活着的坏宿主继续收单，进程崩溃则结束桌面。
- **影响与证据**　一次失败即可使本次桌面的前台连续失败，可能出现 JSONL 已有正常终局、历史列表却标为失败。内存替身已确认 `_play` 正常返回后，`ERR_RESET_FAILED` 会取代其结果。Godot 真机如何触发各类 reset 异常仍需故障注入。
- **修复**　把比赛结果和宿主回收结果分别提交。建立有代次的前台宿主状态（启动、可用、重置、隔离、关闭），隔离时拒绝开局并保留原始原因。监督器回收旧进程及沙箱后按限次策略重启，保留历史和赛事后台。覆盖已结束后重置失败、重置超时、RPC 泵失活及崩溃。

#### P1-02 · 运行取消无法可靠中断策略和等待

- **位置**　`backend/sl2_arena/runner.py:142-152,234-286,455-457,492-504,550-554,652-666` 的 `abort/terminate/_decide/_check_abort`，`backend/sl2_arena/server/manager.py:561-587,594-602`，`backend/sl2_arena/tournament/__init__.py:600-636`，`backend/sl2_arena/agents/llm.py:396-428,462-511`。
- **现象与根因**　普通无头单局在工作线程同步执行策略。取消只设置标志，等待开局和结算的轮询也仅对常驻宿主执行 `_check_abort`。可见局及赛事可以丢弃策略 Future，策略与模型请求从未收到局级取消信号。shutdown 对单局线程和锦标赛线程执行无界 join。
- **影响**　普通无头局可能等到模型或协议截止才释放；自定义策略持续阻塞时可把关停无限拖住。已取消的 LLM 局仍可能完成当前请求并发起重试；赛事归还引擎槽后，这些请求还能继续占用连接和额度。
- **修复**　给所有 slot 引入一致的取消令牌和单调时钟截止，贯通开局、动作轮询、模型重试和连接关闭。对超时或不协作策略用可回收的独立进程。保留前台有界 reset，给一次性宿主定义 abort → graceful → 强制回收阶段。

#### P1-03 · RPC 超时后仍可派发过期请求，部分命令缺少代次

- **位置**　`ninefold/src/mods/ninefold.sim/SimRpc.cs:174-193,201-232,289-311` 的 `Serve/Pump/Dispatch`，`SimHostControl.cs:114-115`，`SimHost.cs:108-114,294-308`，`SimArenaLayout.cs:119-145`；`backend/sl2_arena/rpc/client.py:75-95,130-179,224-265`。
- **现象与根因**　`WaitAsync` 超时只结束该连接的等待，排队对象继续存在，由主线程随后派发。Python 的普通请求超时比宿主等待短。相同 `submit` 靠账本幂等，`start` 的去重依赖当前 `_startConfig`，reset 时清空。`run.reset`、`run.abandon`、`speed.set` 和 `ui.view` 的普通客户端调用没有共同的局代次保护，`action.status` 查询也可以落到当前局。
- **影响**　断线、慢帧或重新开局边界上的请求，可能在客户端已判失败时改写状态。旧视图请求或缺局标识的控制尤其难以从日志归因。
- **修复**　给每项队列工作携带请求 ID、截止、宿主代及局代，主线程先核验再执行，明确区分未执行、已接受和提交未知。为 `start` 引入开局事务 ID，所有局级控制显式绑定局。保留合法同载荷重试的结果查询，补跨 reset 的慢请求回归。

#### P1-04 · 轨迹把父动作的中间态写成唯一结算

- **位置**　`ninefold/src/mods/ninefold.sim/SimProtocol.cs:232-266,301-340,368-398` 的 `Tick/TrackTransition/Finish`，`backend/sl2_arena/rpc/client.py:303-323` 的 `wait_for_settlement`，`backend/sl2_arena/runner.py:839-894`，`backend/sl2_arena/agents/replay.py:36-48,141-179`。
- **现象与根因**　宿主先把父动作标为 `selection_opened`，子选择后才调用 `Finish(parent)` 得到 `committed/canceled/failed`。客户端已有 `final=True` 入口，runner 只等待当前 actionSeq 的第一个可返回状态。JSONL 和回放解析器都建模为一条 decision 配一条 settlement。父动作在子动作提交后更新的终态缺少消费者。
- **影响**　商店删牌、卡牌触发选择等父操作最终异常时，后端可能继续下一决策，操作记录、轨迹诊断和严格重放不能判定完整事务是否成功。宿主 `Completed` 也只检查主 Task/Action，独立 `Transitions` 的完成依赖外层忙状态间接覆盖。
- **修复**　在 runner 保留父 actionSeq，子选择后核对父操作最终状态；为中间态及最终态各保留兼容旧轨迹的记录格式。把确有所有者的过渡 Task 纳入结算，增加父成功、失败、取消和终局清理的回归。

#### P1-05 · 统计计入回放并误判人工局及回放资格

- **位置**　`backend/sl2_arena/analytics/__init__.py:21-74,94-117,206-250` 的 `_effective/_records/summarize`，`backend/sl2_arena/server/manager.py:286-305,561-571`，`backend/sl2_arena/runner.py:163-212,404-428,897-927`，`backend/sl2_arena/native_hud.py:244-286`，`backend/sl2_arena/agents/replay.py:19-48`。
- **现象与根因**　统计查 `status == "replay"`，回放实际保存 `mode="replay"` 与 `status=completed/stopped`。严格筛选只看 `human_takeover/takeover_used`，忽略原生 HUD 确认后写入的 `strict_replayable=False` 和终局 `human_takeover_segments`。有路径就能把显式 `replayable=False` 翻成真。正楼层的中止、超时、失败也可进入胜率分母，并被标为“最高层惜败”。
- **影响与证据**　内存校验用原局、回放、确认发生人工接管和超时各一条，严格筛选仍得到 4 样本、3 胜、0 人工局，并把超时局标作可回放高光。赛事胜率、算法评估和高光操作均受影响。
- **修复**　统一结果资格函数，基于 mode、执行状态、outcome、确认接管标志和完整轨迹生成竞技样本、运营失败统计及回放资格。兼容旧记录并区分“请求接管”和“已接管”。用相同资格覆盖历史、看板、统计和回放按钮。

#### P1-06 · 单个损坏持久化对象能阻断整套桌面启动

- **位置**　`backend/sl2_arena/server/history.py:20-38` 的 `RunHistory.load`，`backend/sl2_arena/tournament/seed_pools.py:38-51` 的 `JsonCatalog.__init__`，`backend/sl2_arena/tournament/__init__.py:219-236,678-726,728-735` 的 `_recover/_finalize`，`backend/sl2_arena/server/manager.py:95-112`，`backend/sl2_arena/desktop.py:162-170`。
- **现象与根因**　几个历史索引仅处理文件不存在。JSON 截断、错误结构以及恢复时被记录引用的子时间线缺失或损坏，可从同步服务构造路径抛出。赛事恢复尤其依赖既有 timeline，坏条目无逐记录隔离。
- **影响**　局部数据问题可阻止大厅出现，也阻塞对仍可读取的历史和其他赛事实录的访问。
- **修复**　为索引和报告加入版本/schema 校验、逐记录容错、受影响工件定位、备份或重建。对缺失或非法子时间线从有效 JSONL 恢复，无法还原的条目保留显式诊断与占位。把恢复错误作为大厅可见状态，加入坏索引和单坏子件故障注入。

#### P1-07 · 支持的赛事矩阵会越过原生大厅实时消息预算

- **位置**　`backend/sl2_arena/tournament/__init__.py:49-52,150-166,241-262,658-676` 的 `validate_matrix/_publish/_run_participant`，`backend/sl2_arena/server/app.py:279-301`，`ninefold/src/mods/ninefold.sim/arena_lobby.gd:217-243` 的 `_process`，`SimHost.cs:387-398`，`SimState.cs:263-289`。
- **现象与根因**　赛事事件携带全部选手比赛行，终局还包括完整牌组。Godot 的实时接收缓存设为 1,048,576 字节。以代码允许的 8 种子 × 4 进阶 × 2 角色 × 8 选手、每局 20 张真实字段形状的牌组构造内存样本，经实际 `_publish` 生成的精简 UTF-8 消息为 1,081,606 字节。
- **影响**　后期赛事更新和重连初始视图没有协议尺寸保障，合法的大赛可超出客户端接收预算。具体 Godot 接收表现待真机验证。
- **修复**　WS 推送进度、版本和变化的比赛行，设置单消息上限。看板摘要分页，单局详情按需加载终局牌组和轨迹。为 512 局上界建立字节预算、慢订阅者和断线恢复测试。

#### P1-08 · 算法热刷新破坏运行中策略的版本隔离

- **位置**　`backend/sl2_arena/agents/registry.py:36-79,82-128` 的 `AlgorithmRegistry/refresh_algorithms/algorithm_metadata`，`backend/sl2_arena/agents/config.py:40-71`，`backend/sl2_arena/tournament/__init__.py:294-339,580-590`，`backend/sl2_arena/server/manager.py:204-209,247-253`。
- **现象与根因**　刷新对同一 Python module 对象原地 `reload`，旧工厂与方法依旧引用这些模块全局字典。成功刷新可改变旧实例读取的全局行为，刷新中途异常也可能留下部分变动。获取选手元数据与实际构建分多次全局查表，且轨迹常用元数据没有实现版本或内容指纹。
- **影响**　已开始或排队的比赛可能混用两个策略版本，相同赛事报告很难说明差异来自策略、刷新时序还是种子。自定义插件越多，问题越难回溯。
- **修复**　隔离插件加载代次，验证通过后整体替换；已受理的单局和整个赛事固定同一 registry 快照。每局固化版本、实现指纹、解析后的非敏感参数与模型身份。加一局运行中刷新、刷新失败回滚以及同赛事跨局固定版本测试。

#### P1-09 · 当前工作区缺 Windows 默认发行入口与配套装配证据

- **位置**　`run_arena.bat:3-10,34-50`，`backend/sl2_arena/rpc/config.py:37-50,64-79` 的 `PlatformProfile.binary/arena_scene/desktop_args`，`backend/sl2_arena/rpc/launcher.py:70-75,99-112`，`PROJECT_PLAN.md:25-33`。
- **现象与根因**　批处理默认期望 `ninefold/dist/ninefold/ninefold.exe`。本工作区该路径缺失，当前可执行 `ninefold` 是 Linux x86-64 ELF。显式指定 `--executable` 后，程序仍要求它旁边存在 Arena shell，且只有显式 `--pack` 或存在同目录 `ninefold.npk` 时传入对应包。
- **影响**　将当前树直接复制到 Windows 后，默认批处理无法启动。单独放置 Mod DLL 也无法满足桌面 shell、资源和运行时的一组依赖。尚无 Windows 实机证据支持当前分发方案。
- **修复**　交付完整 Windows 可启动目录或写明经验证的显式装配参数。启动前一并检查可执行文件、包、Mod 清单、三个场景/脚本和可用的托管运行时，直接输出缺项路径。按第 4 节验收并记录二进制、包、Mod 哈希。

### P2 中优先（16）

#### P2-01 · 进程回收限于直接子进程，监督启动和异常退出缺少归属收敛

- **位置**　`backend/sl2_arena/rpc/launcher.py:19-28,67-117,119-168` 的 `reap/ProcessLauncher`，`backend/sl2_arena/desktop.py:59-86,105-128,162-167`，`backend/sl2_arena/rpc/sandbox.py:25-46,70-76`，`backend/sl2_arena/runner.py:515-534`。
- **现象与根因**　Linux 创建新会话，回收只对单个 PID terminate/kill。Windows 亦无树归属。启动 READY 等待不观察桌面 stop event，硬退出后 `TemporaryDirectory` 清理无重新认领。桌面先附接宿主，用户目录身份校验要到第一次 `_play` 才执行。现有发行目录包含 `crashpad_handler`，实际会否在某条路径启动且残留需要测量。
- **影响**　启动卡住后交互退出可能等待 READY 截止，异常退出可留下沙箱、直接子进程或其辅助进程与端口。路径不符时可能已完成一次 Godot 初始化。
- **修复**　把桌面停止贯通启动等待。Linux 用所属会话/进程组，Windows 用可验证的 Job 对象或等效生命周期控制。READY 后立刻校验启动身份和 `user://`。跨重启只认领具有本实例持有证据的资源，用 PID + 启动标识防止误清理。

#### P2-02 · 长局账本持有可执行对象，reset 缺统一的异步排空边界

- **位置**　`ninefold/src/mods/ninefold.sim/SimProtocol.cs:16-37,193-199,320-340,350-399` 的 `Entry/Ledger/Finish/Reset`，`SimHost.cs:108-174` 的 `TickReset`，`SimFlows.cs:1178-1227` 的 `ResetRunTracking/Transitioning`，`SimNativeInput.cs:29-44,129-132`。
- **现象与根因**　每条账本 Entry 同时保存请求克隆、执行闭包、选择令牌及动作/Task 引用，直到局间清账。reset 等启动、原生切换和资产流程，随后清空 Mod 跟踪表；`SimFlows` 的 combat/reward/treasure Task、`SimNativeInput.Pending` 和 ledger 的任务没有共同的结算或代次栅栏。
- **影响**　长局会随已接收动作数持有对象图。旧异步继续体能否跨回大厅更新 tracking 取决于引擎回调次序，当前源码不足以确认持续跨局泄漏或特定崩溃。
- **修复**　将执行上下文和幂等回执分开，动作终结后立即解绑节点/Task。对可取消任务排空，对无法取消的回调校验代次再更新 Mod 状态。以多角色、多阶段重复局和长局 RSS/引用链验证。

#### P2-03 · 失败状态及重放构建指纹不完整

- **位置**　`backend/sl2_arena/runner.py:340-403,535-608,928-948` 的 `run/_play/_drive`，`backend/sl2_arena/trace/__init__.py:23-32,93-101,119-133`，`backend/sl2_arena/agents/replay.py:19-49,64-80,150-179`。
- **现象与根因**　普通单局超时的 JSONL 和 timeline 可以写 `timeout`，但 `on_run_finished` 写 `failed`，导致同一局状态来源不一致。头部记录 binary、Mod、模板，缺实际资源 pack 指纹。ReplayAgent 用首个规则分歧诊断，启动前没有工件兼容检查。
- **影响**　大厅不能区分超时与其它失败，跨发行包漂移只能等进入引擎才定位；规则包变化的解释力不足。
- **修复**　由一个结果模型生成历史、轨迹、时间线和 HUD 状态。记录实际 pack、原生版本、摘要 schema 和有效配置；重放预检显示明确差异，仍保留现有逐步 canonical 验证。

#### P2-04 · 规则策略的构筑和战斗语义覆盖过浅

- **位置**　`backend/sl2_arena/agents/heuristic.py:7-16,29-75,77-130` 的 `HeuristicAgent`，`backend/sl2_arena/agents/bots/policies.py:16-101,104-147`；`ninefold/src/mods/ninefold.sim/SimFlowProtocol.cs:169-231,245-295`，`SimObservation.cs:258-265,323-342,366-393`，`SimFlows.cs:869-900`。
- **现象与根因**　均衡启发式选首张卡，固定选最小可接受数量；三个规则策略优先离店，事件大多按首项，构筑动作缺价值比较。速攻和防反主要重加权中文说明中的首个伤害/格挡数字，未按费用、多段、增益、反伤、队友和 Boss 行为估值。药水按承伤阈值或候选顺序，缺药水效果和目标价值计算。地图可用观测仅给当前邻点，已有旧查询能生成拓扑。防反的高血量 HEAL 回落为 -2，与非理想时机的其他选项排序仍依赖均衡基线的 50% 阈值和动作 ID。
- **影响**　合法性和可重复性较强，策略胜负的可解释差异主要集中在战斗权重。长构筑、药水替换、路线与 A10 首领策略无法充分区分。随机策略固定运行 seed、salt 和决策序号后可复现，普通合法动作等权，多选实际按候选长度及取消分配概率。
- **修复**　先提供公开结构化费用、伤害/防御效应、地图拓扑及 Boss 上下文，再按战斗、构筑、事件、路线分阶段评分。用配对种子和真实回合基准验收，不改变引擎的合法性裁决。

#### P2-05 · 自定义算法参数可提交但有效性和 UI 同步缺少约束

- **位置**　`backend/sl2_arena/agents/config.py:31-71` 的 `AgentConfig`，`backend/sl2_arena/agents/registry.py:53-66,74-79`，`backend/sl2_arena/agents/bots/builtins.py:4-44`，`ninefold/src/mods/ninefold.sim/arena_lobby.gd:169-195,493-514,743-784,841-855`。
- **现象与根因**　注册表接收任意参数字典，工厂结果没有 `Agent` 校验。三个内置规则工厂直接忽略参数，随机策略仅消费未约束类型的 `seed`。赛事允许对每种算法填 JSON 变体，单局不给普通算法参数入口。目录刷新只追加参赛卡片，被移除的策略可以留在 UI 并被再次提交。
- **影响**　同一行为可被当成多个策略变体，拼错字段不会及时暴露，刷新后旧配置可到提交时才失败。
- **修复**　以策略参数 schema 驱动校验和表单，验证工厂及返回值，明确非参数化策略。大厅按策略 ID 对账，同时保留可迁移的已有选手配置并明确提示失效项。

#### P2-06 · LLM 异常形状、提示词预算与赛事兜底的契约不完整

- **位置**　`backend/sl2_arena/agents/llm.py:29-142,168-201,339-362,462-518` 的 `serialize_prompt/OpenAITransport._stream/LLMAgent._decide`，`backend/sl2_arena/agents/config.py:12-28`，`backend/sl2_arena/runner.py:783-805`，`backend/sl2_arena/trace/timeline.py:62-74`，`backend/sl2_arena/tournament/__init__.py:657-672`。
- **现象与根因**　流式事件、`choices` 子项和 `usage` 依赖 dict 形状，错误容器产生的 `AttributeError` 未进入重试或兜底。提示词裁剪只约束部分附加块，合法候选基础块可越预算。配置固定使用均衡启发式兜底，轨迹逐步记录 `fallback_used`，时间线和赛事成绩未提供可复算的兜底率。
- **影响**　供应商响应形状异常可能直接终止对局。大选择空间放大延迟和成本。计分中的模型成绩可能混合大量规则代理动作而难以辨别。
- **修复**　验证传输层 DTO 并归类故障，给合法候选保留稳定编号和可控语义预算。让赛制选择禁用/允许兜底及计分方式，在元数据中汇总模型请求、token、兜底率和取消原因。

#### P2-07 · 中断恢复可丢掉已经写入的正常终局

- **位置**　`backend/sl2_arena/tournament/__init__.py:647-676,678-726` 的 `_run_participant/_recover`，`backend/sl2_arena/tournament/ranking.py:10,49-68`，`backend/sl2_arena/server/history.py:26-38`，`backend/sl2_arena/trace/timeline.py:122-136`。
- **现象与根因**　索引还处于 running 时，恢复先改成 failed，再从完整 JSONL 提取 terminal、楼层和局部统计，没有回填实际完成状态和资格。单局历史恢复同样按活动状态直接标失败。
- **影响**　进程在轨迹与历史之间中断时，一场已经完成的比赛会从有效积分和重放列表中消失。内存恢复校验确认赛事行可同时出现 `status=failed` 和 `terminal.execution_status=completed`。
- **修复**　以结构完整且匹配尝试标识的终局、已持久化取消意图和索引写入顺序进行调和。将“轨迹已完成、索引未提交”作为固定恢复用例。

#### P2-08 · 赛事实时排名、同种子对比和速度加分口径不统一

- **位置**　`backend/sl2_arena/tournament/__init__.py:264-282,539-545,625-664,780-782` 的 `_standings/_run_participant/_finalize`，`backend/sl2_arena/tournament/ranking.py:23-41,44-119`，`backend/sl2_arena/server/manager.py:156-174,366-405,433-478`，`ninefold/src/mods/ninefold.sim/arena_lobby.gd:1092-1111`。
- **现象与根因**　同一报告及版本能确定性复算，但同种子赛事在运行中绕过复算，已完赛选手也可能直到总报告落盘才显示排名。观战榜只按 seed 汇聚角色与进阶，终局过滤与种子历史数口径不同。矩阵胜率以全部赛程为分母，平均层数以完成/停止为分母。加权速度使用包括启动、控制及回收的整局墙钟，受并发和机器影响。
- **影响**　实时榜与结算榜可给出不同的比较信号。拿不同角色/进阶同屏比较、或者拿不同负载下的速度分作算法优劣证据，会偏离竞技目标。
- **修复**　统一临时与最终排名计算，实时明确已赛/有效/总赛程。榜单默认按生效 seed、角色、进阶、起始幕与规则版本配对。把引擎耗时、策略耗时和墙钟分开，并在计分规则中冻结速度项语义或默认停用该加分。

#### P2-09 · 单文件原子替换挡不住跨进程更新丢失和多件提交分裂

- **位置**　`backend/sl2_arena/trace/timeline.py:15-29` 的 `write_json`，`backend/sl2_arena/server/history.py:40-47`，`backend/sl2_arena/tournament/seed_pools.py:38-90`，`backend/sl2_arena/tournament/__init__.py:430-439,728-782`，`backend/sl2_arena/server/__main__.py:6-9`，`backend/sl2_arena/desktop.py:29-48,162-167`。
- **现象与根因**　临时文件 flush/fsync 后同目录 replace，进程内也有锁。独立 server 与桌面可使用同一索引目录，采用各自内存快照重写全文件。赛事取消先触发 Event 再保存，保存失败时对外可报 500 且后台仍取消。timeline、report、history 依序提交，缺联合提交或代次。
- **影响**　多入口同目录运行可相互覆盖元数据，异常退出后可能看到互不匹配的状态、报告和子时间线。来自“取消失败”的重试难保证语义。
- **修复**　对数据目录提供共用单写者约束，后续用事务存储/追加日志串接运行与工件。持久化取消意图并明确失败行为。对已有 JSON 保留原子替换，补进程竞争、读者占用、权限/空间失败以及掉电恢复测试。

#### P2-10 · 大样本统计缺配对、版本身份和实际决策延迟

- **位置**　`backend/sl2_arena/analytics/__init__.py:21-49,109-203,235-289` 的 `_effective/summarize`，`backend/sl2_arena/tournament/__init__.py:539-544,629-663`，`backend/sl2_arena/runner.py:783-806`，`ninefold/src/mods/ninefold.sim/arena_lobby.gd:1473-1488`。
- **现象与根因**　算法榜只按 algorithm_id 聚合，模型、参数、实现版本、角色/难度和配对设计容易混在一个分组。所谓平均决策耗时以赛事墙钟除总动作数；普通局没有该墙钟字段，界面还把空值显示为 0 ms。幕通过使用固定楼层、Boss 数或胜利的组合门槛，跨幕启动和 A10 双 Boss 时没有直接幕通过证据。
- **影响**　榜单可能把模型变体、种子难度或环境差异当成算法能力；阶段清率和耗时可被误读。大样本放大这些口径偏差。
- **修复**　固化运行指纹和配对组，输出样本数、达成率及配对差值，按策略版本、参数、模型、有效关卡、角色与难度分层。用逐决策延迟及实际切幕/通关事件构建可审计指标，并保留缺失值。

#### P2-11 · 赛事与分析的完整表扫描进入高频热路径

- **位置**　`backend/sl2_arena/tournament/__init__.py:238-282,398-417,547-570,728-782`，`backend/sl2_arena/server/events.py:18-50,67-100`，`backend/sl2_arena/server/manager.py:374-405,433-478`，`backend/sl2_arena/analytics/__init__.py:52-74,127-289`，`ninefold/src/mods/ninefold.sim/arena_lobby.gd:1054-1156,1475-1486`。
- **现象与根因**　赛事实时跨楼层保存时持锁全量 fsync 历史并复制矩阵，终局持锁读全部时间线。HUD 榜每轮扫描、整表排序后截取，统计 API 每次读取全量报告并组装全部胜利高光。赛事大厅随每条更新重建完整 Tree。
- **影响**　历史增大后，正常工作路径会增加 HTTP、HUD 与存储延迟，同时放大重连的初始批量和 Godot 单帧解析成本。
- **修复**　先拆消息（P1-07）和摘要/详情。按运行指纹、种子和比赛 ID 建索引，维护增量历史与排行榜；将聚合和汇总写入移出锁，UI 增量更新可见行。为历史增长和合法最大矩阵建立容量基线。

#### P2-12 · 大厅 REST 与实时事件缺统一版本，连接提示可失真

- **位置**　`ninefold/src/mods/ninefold.sim/arena_lobby.gd:217-243,265-398,428-488,1017-1040,1452-1508` 的 `_sync/_refresh/_store/_store_tournament/_refresh_analytics`，`backend/sl2_arena/server/manager.py:489-492,521-541`，`backend/sl2_arena/server/events.py:18-32,67-100`。
- **现象与根因**　建连和进入 OPEN 都触发 sync。单局的保护主要是拒绝终局回退，对同一活动局的旧 REST 结果可覆盖较新 WS pause/speed/state。赛事只有 WS seq，REST 同状态无 seq 时直接跳过。统计筛选请求可以并发，未丢弃较慢的旧响应，导出使用当时的新筛选值。断线不重置 `_service_ok`。`run_finished` 增量也通常没有 GDS 用于刷新种子成绩的 seed 字段。
- **影响**　暂停按钮、状态、赛事详情或统计可能显示旧信息；重新连接期间仍可能提交；单局跑完后当前种子成绩提示可延迟更新。
- **修复**　让 REST 快照与 WS 行带同一 revision，重连走快照版本加增量，保留 API 健康和 WS 连通的各自状态。搜索/统计筛选以代次丢弃旧响应，并让导出绑定当前可见查询。终局更新携带需要失效的索引键。

#### P2-13 · HUD 调用日志和长构筑在结算、终局时容易失真

- **位置**　`backend/sl2_arena/native_hud.py:288-324,330-387` 的 `record_call/push`，`backend/sl2_arena/runner.py:818-879,895-948`，`ninefold/src/mods/ninefold.sim/SimObservation.cs:243-255`，`SimHudFeed.cs:25-43,48-72`，`SimHudOverlay.cs:530-542,674-763`。
- **现象与根因**　非强制推送合并到 120 ms，动作接收和故障等路径可以强推。HUD 在收到 `submit` 后立即标“完成”并增长步数；`canceled/selection_opened` 缺展示。终局 observation 的 player 为空，构筑未改用 terminal/最后一份可靠记录。超 63 KiB 时逐项删除文案、调用和榜单，仍超限则丢整帧，未切构筑。大卡组虽有滚动，残留节点池随峰值增长。
- **影响与证据**　选牌、较慢动作或作废动作被提前显示为完成。长构筑可连带冻结控制和比分信息。内存样本用 250 个独立长名称牌组项确认推进条件满足时整帧仍被抑制。此样本用于覆盖上限路径，未测自然游戏出现频率。
- **修复**　区分接受、待选、结算、取消和失败，步数用已提交序号。终局优先保留快照/稳定构筑。把关键 HUD 字段与可分页或可截断的详情分开，始终发送关键指标；对截断显示可见状态。

#### P2-14 · 嵌入热键绕过按键冲突检查，面板按键有粘滞焦点

- **位置**　`ninefold/src/mods/ninefold.sim/SimArenaLayout.cs:104-110,147-175,216-251` 的 `Toggle/SwitchView/OnFocusExited/_Input`，`SimHudOverlay.cs:390-395,439-467`，`SimRpc.cs:697-703`，`arena_shell.tscn:37-45`。
- **现象与根因**　嵌入路径在 `_Input` 先匹配切换键并吞掉事件，走 `IsToggleKey` 而没有 `HotkeyMatches` 的原生映射冲突检查。面板区域鼠标按下时置 `_panelFocused`，该标志在游戏点击、切视图或转全屏时才明显复位。外窗失焦只清鼠标按钮和 game GUI focus，随后无外层焦点时也可能持续阻断键盘/手柄转发。
- **影响**　自定义切换键可抢占游戏键位；观众使用 HUD 后仅靠键盘或手柄恢复操作时，可能需要先点入游戏区。已有鼠标取消逻辑支持跨面板释放。
- **修复**　统一切换键判定与优先级，限制文本和模态场景，明确外窗重获焦点和面板点击后的游戏输入归还。回归鼠标、键盘、手柄组合、选牌模态与 Alt-Tab。

#### P2-15 · 中文显示依赖导出树与本地化字段，回退契约不完整

- **位置**　`backend/sl2_arena/l10n/__init__.py:34-71,74-111` 的 `Localization`，`backend/sl2_arena/native_hud.py:39-58,112-145`，`backend/sl2_arena/agents/llm.py:368-394`，`ninefold/src/mods/ninefold.sim/SimFlowProtocol.cs:174-186,279-292`，`arena_lobby.gd:444-462`。
- **现象与根因**　Python 从展开目录找 `cards.json` 后默认六张表齐全。HUD 在找不到文件时整套降级，单表 JSON 损坏可让 HUD push 的构筑计算抛出；LLM 初始化直接依赖完整字典。HUD 把所有 `card_alternative` 写为“跳过选牌”，宿主暴露了不同 `OptionId`；商店在部分字典缺失时退为“购买商品”，即使 params 有标题。大厅实时详情仍可展示原始 roomType。
- **影响**　仅携带可运行发行目录或移植 Windows 安装时，中文标签和 LLM 模式可能先受影响。若动作是其他替代奖励，观众会看见错误叙述。
- **修复**　发布和验证明确的最小本地化资产，按单表给出可诊断降级。优先复用宿主已渲染名称，为替代选牌和房型增加明确语义字段。继续使用包内 zhs 字体。

#### P2-16 · 赛事前置校验和统计导出接口缺统一的输入及快照边界

- **位置**　`backend/sl2_arena/tournament/__init__.py:75-109,150-166,312-339`，`ninefold/src/mods/ninefold.sim/SimHost.cs:311-356`，`backend/sl2_arena/server/app.py:44-118`，`backend/sl2_arena/analytics/__init__.py:87-116,293-346`。
- **现象与根因**　赛事的角色、起始幕和房间类型主要校验字符串长度，真正校验在各 Godot 子进程；大小写及完整 ID 的同义值可绕过原始去重。未知 seed_pool_id 在统计中退回全库。POST 导出使用未定型 dict，非法 ascension 可抛 500。CSV 使用 UTF-8 BOM，当前字段投影省略 JSON 多项统计；写临时文件后 replace，最终名只有微秒时间戳，发生同名即覆盖。
- **影响**　一个无效参数可消耗整矩阵的启动成本；统计或导出可能给出比用户所选更广的样本。并行同名导出及跨源一致快照仍有缺口。
- **修复**　基于同版宿主能力表预校验并存规范 ID。共用类型化分析请求，过期种子池显式报错。用不可冲突的输出名和查询版本，声明 CSV 投影并补关键字段，按同一数据快照生成 JSON/CSV。

### P3 建议优化（4）

#### P3-01 · 旧 Web/窗口实现仍是兼容入口，并继续牵引主模块

- **位置**　`backend/sl2_arena/server/__main__.py:6-9`，`backend/sl2_arena/server/app.py:31-39,120-126,239-248,320-330`，`backend/sl2_arena/server/manager.py:83-94,228-241,494-510`，`backend/sl2_arena/window/base.py:84-111`、`window/layout.py:52-114,139-220`、`window/niri.py:18-32,62-135`、`window/win32.py:29-78,118-211`，`ninefold/src/mods/ninefold.sim/SimFlows.cs:78-101`。
- **现象与根因**　桌面入口跳过外部布局，独立服务在存在前端构建物时仍可挂载 Web 页面。niri/Win32 定位、读回、布局仲裁及旧 RPC 热键于是仍属兼容路径。独立的泛型 `PatchExit<T>` 已由 `PatchExitTree` 取代，当前源码无调用。
- **影响**　主入口、兼容服务和未使用 helper 混在同一模块，增加平台回归和支持范围判断成本。也容易误把 Python 的 Win32 适配器当 Godot 原生 Windows 验收。
- **修复**　为独立服务定义显式兼容边界和退役条件，按实际使用保留或移除挂载、适配器及其测试。删除经引用扫描证实无用的私有 helper。保留原生大厅仍在用的 REST / WebSocket 传输。

#### P3-02 · 规范首页和实施计划描述了旧的运行契约

- **位置**　`docs/ARCHITECTURE.md:7-22,52-66,130-139,156-183`，`docs/PROTOCOL_0_4.md:39-52,64-84,160-185,188-210`，`PROJECT_PLAN.md:14-19,35-56`；`backend/sl2_arena/desktop.py:105-128,131-154`，`backend/sl2_arena/server/app.py:239-248`，`backend/sl2_arena/tournament/ranking.py:23-41,102-129`，`ninefold/src/mods/ninefold.sim/SimHostControl.cs:97-110`。
- **现象与根因**　架构主描述还是 Web HUD、外部窗口布局和固定 8000；默认桌面使用随机端口和本地布局，`/api/ui/layout` 在该模式返回 409。架构把 2.5 列入控制值，代码白名单到 2.0。协议“唯一事实源”仍把开局描述为单进程一局，遗漏 `resetting/run_lost`、`run.reset/ui.view`、能力协商、ACK/接管行为与重置账本期限。Phase 3 只列同种子旧样例，榜序和兜底率说明也与现行实现有差异。
- **影响**　新策略、Windows 安装及第三方协议客户端容易按旧接口验收。历史运行结果与当前回归状态混读。
- **修复**　更新主架构、冻结协议及计划，给 RPC、旧兼容以及当前桌面分别列能力、状态和版本，记分按 `ranking_rule_version` 描述。历史报告保留日期和适用版本。

#### P3-03 · 构筑差分和 HUD 的“新增”是快照推断

- **位置**　`backend/sl2_arena/deck.py:10-50` 的 `DeckRelicDiffTracker.observe`，`backend/sl2_arena/native_hud.py:161-201,326-328`，`ninefold/src/mods/ninefold.sim/SimState.cs:263-289`。
- **现象与根因**　牌组依 ID/升级层对快照做 multiset 差分，同 ID 的移除加高等级获取可被推断为升级。HUD 又按显示名、类型、是否升级归组，丢掉 ID 和实际等级区分。新增遗物用集合存到局末或被移除。
- **影响**　轨迹叙述在同名牌、复合事件和重复遗物上可能把对象或变化原因合并，旧遗物会持续被高亮。
- **修复**　用稳定实例或明确的构筑变化事件来区分升级、替换、附魔与抓取。历史轨迹延续快照推断并注明来源，HUD 采用最近变化的期限或楼层范围。

#### P3-04 · 测试门禁仍以短程与平台替身为主

- **位置**　`backend/tests/test_desktop.py:195-261,293-344,363-407`，`backend/tests/test_integration.py:63-216,253-407`，`backend/tests/test_ui_pivot.py:145-221,245-260`，`backend/tests/test_unit.py:21-101,168-291`，`backend/tests/test_algorithms.py:51-141`，`backend/tests/test_phase_b.py:141-190`。
- **现象与根因**　已有同宿主/隔离/确定性测试有价值。持久 GUI 与真实输入用例设显式开关，Windows 主链主要由参数测试和 FakeUser32 支撑，策略对照多为单个战斗窗口或短程赛。关键故障边界和长时交互未形成同一验收矩阵。
- **影响**　默认短程成功无法覆盖本报告的多日常驻、异常恢复、最大赛事、复杂卡牌策略和 Windows native 主链。
- **修复**　按第 3、4 节分设快速无头协议与故障基准、原生 GUI 单平台专项、Windows 实机发布门禁。记录每类的真实首次失败证据与版本。

## 3. 验证证据与关键覆盖缺口

| 区域 | 已有测试证据 | 优先补足 |
| --- | --- | --- |
| 常驻与生命周期 | `backend/tests/test_desktop.py:41-105` 单实例、历史写失败及正常中断恢复，`195-261` 前后台分槽与宿主复用，`293-344` 真实两局对比冷启动、模板副本及旧账本清除，`363-407` 六阶段替身 abort | reset 失败、静默卡死、真实多阶段回收、硬退出及孤儿进程识别 |
| Protocol 0.4 | `backend/tests/test_integration.py:63-216` 陈旧版本、合法性、动作冲突及倍速，`test_ui_pivot.py:33-145` 推进与故障清理，`145-221` HUD 边界与 ACK | 延迟传输跨局、父动作最终态进入轨迹、完整 A10 双 Boss 与四类终局固定样本、多局引用残留和每帧预算 |
| 算法、LLM 与重放 | `backend/tests/test_algorithms.py:22-48,51-141` 注册表和合法确定性，`test_unit.py:168-291,319-384` 公开视界、LLM 超时/重试/SSE 与重放硬停，`test_phase_b.py:141-190` 短程无头比赛 | 生命周期取消、坏插件刷新、商店/事件/药水/路线/Boss 策略、同参数重复及版本和配对，供应商异常结构 |
| 调度及统计 | `backend/tests/test_tournament.py:44-57,102-245,499-610` 离线复算、取消/超时/恢复及跨赛并发，`test_phase_b.py:79-140,192-236` 自定义权重和 A 梯，`test_analytics.py:78-137` 筛选、去重和导出 | 崩溃时已有完整终局、单子件损坏、512 局尺寸、持有文件句柄写入、回放和人工局样本剔除、成对统计 |
| 原生视图及 Windows | `backend/tests/test_ui_pivot.py:245-467` 显式启用的真实接管/焦点，`test_algorithms.py:162-267` HUD 动作标签和较长牌组，`test_server_and_layout.py:100-208` FakeUser32，`test_unit.py:21-98` 参数化 Win32 路径 | 原生大会看板重连、统计异步覆盖、长构筑降级、真 Windows 上的 DPI、手柄、焦点及双进程隔离 |

### 托管与字体审计

`ninefold/src/mods/ninefold.sim/Ninefold.Sim.csproj:1-20` 目标 `net9.0`，依赖 Harmony、GodotSharp 和发行游戏托管程序集。本次在 Mod 源码范围内静态搜索未发现 `DllImport`、`LibraryImport`、`NativeLibrary`、`SystemFont` 或 OS 字体路径。Python 兼容层 `backend/sl2_arena/window/win32.py:26-78` 的 ctypes 不进入原生桌面布局链。

大厅直接加载 `res://themes/fonts/zhs/` 下的三个共享字体，C# HUD 使用 zhs FontManager 并回退同一资源树。展开的三个 `ninefold/assets/pck/extracted/themes/fonts/zhs/*.tres` 第 3 行指向包内 `res://fonts/zhs/*.otf`。见 `ninefold/src/mods/ninefold.sim/arena_lobby.gd:3-5`、`SimHudOverlay.cs:97-99,431-437`。当前脚本及场景与发行副本逐字节一致。上述为静态合规证据，Windows 加载、实际中文字形和发行包运行兼容性留给真机验证。

### 本轮验证边界

- 使用清除图形会话环境变量的静态命令检查 `bash -n run_arena.sh`，按 Python 3.12 语法解析 49 个目标 Python 文件，并解析后端 TOML。
- 只读检查 Mod 引用、字体资源路径、Linux 发行可执行文件类型、Windows 默认路径及三份 GDScript/场景文件的发行副本。
- 使用内存样本确认了重置覆盖已产生结果、统计资格偏差、赛事实时消息字节数、超限 HUD 整帧丢弃与终局恢复状态差异。内存样本用于证实分支和上限，结论不代表复刻某场实机赛。
- 本轮未运行 Godot、构建、全量 pytest 或 Windows 命令，未联网。当前根目录没有可用 Git 元数据，无法提交 Git diff 作为验证。仅新建本报告，保留源码、模板和构建产物。

## 4. Windows P0.5-3 前置风险与验收清单

| 优先级 | 前置风险及源码依据 | Windows 验收 |
| --- | --- | --- |
| 高 | 默认发行包缺 `ninefold.exe`，替代 exe 仍需同目录 shell 和匹配资源。见 P1-09、`backend/sl2_arena/rpc/config.py:37-79`。 | 在干净环境用默认批处理与显式覆盖各启动一次。核对 exe、MOD、PCK/NPK、.NET 9 x64 运行时和三个 UI 文件，留产品/协议/PID/launchId 及工件 SHA-256。 |
| 高 | Harmony 门禁依赖私有符号、字段及目标 IL。`SimArenaPatches.ReplaceCall` 找不到原调用即抛错。见 `ninefold/src/mods/ninefold.sim/SimArenaPatches.cs:34-80,178-191`、`SimHost.cs:64-86`、`SimEntry.cs:34-58`。 | 装载同一 Mod DLL，验 READY 能力和窗口树。走战斗拖牌/瞄准、VFX、奖励、分屏切换和第二局，确认绑定的游戏及 GodotSharp 版本。 |
| 高 | Sandbox 覆写 APPDATA/LOCALAPPDATA，`chmod` 位不能充当 Windows ACL 证据。Steam off 来自启动参数，实际云存档状态未核验。见 `backend/sl2_arena/rpc/sandbox.py:30-43,48-68`、`rpc/config.py:64-72`、`runner.py:525-534`。 | 并行两个无头与一个前台实例，核对各自绝对 `userDataDir`、模板及常用存档哈希、不同端口；观测实际 Steam/云存档路径；验证临时目录 ACL。 |
| 高 | 批处理主要处理支撑库导入与路径，Python 只接受 3.12，包声明则是 >=3.12。启动器使用无控制台标志及单进程 terminate/kill。桌面锁只有文件锁和通用异常。见 `run_arena.bat:1-50`、`run_arena.sh:17-36`、`backend/pyproject.toml:5-13`、`backend/sl2_arena/desktop.py:29-48,162-167`、`rpc/launcher.py:16-28,99-112,157-168`。 | 验覆盖变量、3.12 安装、中文/空格目录、退出码、第二启动拒绝。分别用关窗、Ctrl+C、模型超时、初始化中止和强杀监督器检查子进程树、端口和临时目录，确保可再次启动。 |
| 中 | 回环 RPC 与 JSONL 使用显式 UTF-8，CSV 为 UTF-8 BOM；共享打开文件时 rename/replace 生命周期需实测。见 `backend/sl2_arena/rpc/client.py:47-81`、`trace/__init__.py:119-128`、`trace/timeline.py:15-29`、`analytics/__init__.py:317-346`。 | 并发打开历史/报表时读写，测试中文路径和种子、Excel 打开 CSV、失败后重试。确认终局结果、索引及时间线匹配。 |
| 中 | 固定 1920×1080 canvas、鼠标变换和原生 F8 分屏不经过 Win32 适配器。见 `ninefold/src/mods/ninefold.sim/arena_shell.tscn:12-21,37-89`、`SimArenaLayout.cs:177-198,216-275`、`backend/sl2_arena/server/manager.py:83-94`。 | 100%/150% DPI 和多显示器上检查 CJK、Tooltip、焦点、实体拖拽、F8、Alt-Tab、手柄，以及窗口化和回到大厅。 |

## 5. 下一阶段 Top 5 优先路线图

| 顺序 | 交付目标 | 完成标准 |
| --- | --- | --- |
| 1 | **收敛宿主与策略生命周期**（P1-01 至 P1-04，P1-09，P2-01/02） | 注入断连、超时、旧代请求、父动作失败和重置故障，前台在有界时间内可再次使用或有明确阻断原因。后台 abort 后引擎、模型和 sandbox 均可回收。Windows 完成 P0.5-3。 |
| 2 | **固化选手身份与统一竞技结果**（P1-05、P1-08、P2-05/07/08/10） | 每局都能定位构建、策略版本、有效参数和模型；运行中刷新不改变选手。相同样本在实时榜、导出及离线复算口径一致，排除回放及不合资格的成绩，关键指标可以配对重算。 |
| 3 | **扩展可解释的多算法博弈**（P2-04/06） | 基于公开结构化效应实现战斗、行动经济、商店删牌/购买、奖励跳过、药水和 Boss 路线决策。用四个内置策略与可校验的自定义变体，在固定种子矩阵中对比完成率、层数、Boss 及决策时间。 |
| 4 | **建立可恢复的大赛数据与增量观战流**（P1-06/07、P2-09/11/16） | 有损坏工件时大厅仍可启动，完整终局可调和，512 局上界下消息符合预算；导出和详细视图通过增量/分页获取，并具有可核验的快照。 |
| 5 | **完善原生观众交互与中文语义**（P2-12 至 P2-15、P3-02/03） | HUD 分清已接收、待选、已结算、已取消及失败；长牌组与长榜可浏览，保持关键数据更新。快速筛选、重连以及分屏与接管往返保持一致，包内中文资源和布局在双平台通过验收。 |
