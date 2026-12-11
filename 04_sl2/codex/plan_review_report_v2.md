# 04_sl2 技术架构 v0.2 第二轮代码级评审

评审日期为 2026 年 12 月 6 日。复审范围包括 v0.2 对首轮五项 P0 的修订，以及双平台、倍速、全屏往返和轻量制作时间线。代码基线为 Linux 发行版 0.4.3-alpha、内容线 0.114.0、现行宿主协议 0.3。依据包括项目源码、发行包与本机平台资料。首战漂移和 niri 窗口尺寸的实跑结果沿用首轮，Windows 目标构建和 v0.4 新接口均待实测。[架构 v0.2](../docs/ARCHITECTURE.md) · [首轮报告](plan_review_report.md) · [制作规范](../../AI_GAME_VIDEO_PRODUCTION_SPEC.md)

**裁决：v0.2 暂缓冻结。Phase 0.5 的漂移排查、模板制作与 Windows 启动探针可立即开始。Phase 1 的正式实现以第 5 节的契约和前置验收为开工条件。** 五项旧 P0 中，P0-3 的设计已闭合，P0-1、P0-2、P0-4、P0-5 尚有冻结缺口。全屏缺少可达的返回入口，属于 Phase 2 的产品验收阻塞。

## 1. 首轮五项 P0 闭环

| 项目 | 复审结论 | 剩余缺口与验收 |
| --- | --- | --- |
| **P0-1 启动生命周期与窗口治理** | **部分闭合。** 一进程一局、模板、启动阶段和开局所有者已入方案。 | 每次 launch 显式选择 `bootstrap` 或 `rpc`，清掉继承的 `NINEFOLD_AUTOSTART`。`rpc` 模式须在主线程先原子占用 `starting` 再建节点，重复或超时重试返回同一开局结果。`menu_ready` 要求菜单挂载、引擎初始化完成、无阻断模态且 Mod 已激活。EA 提示之外，源码还会在 `ModSettings == null` 时弹 Mod 确认。`started`、`in_run` 和首个 `decision_ready` 分别验收，失败回报原因并由启动器回收。窗口部分冻结第 2、4 节的所有权与读回约定，真实摆放验收到 Phase 2。 [启动入口](../ninefold/src/mods/ninefold.sim/SimRpc.cs#L514) · [自动开局](../ninefold/src/mods/ninefold.sim/SimEntry.cs#L239) · [菜单模态](../ninefold/src/Core/MegaCrit.Sts2.Core.Nodes.Screens.MainMenu/NMainMenu.cs#L874) |
| **P0-2 原子观测与提交结算** | **未闭合。** `observe`、多选、版本化 `submit` 方向成立，重连和子选择仍缺可执行契约。 | 固定协议 0.4 握手、字段与错误码。提交携带 `runId`、`decisionSeq`、`observationVersion` 和 `actionSeq`，绑定同一决策窗口及动作句柄。重试先按 `(runId, actionSeq)` 查账，再验新请求版本。同键同载荷回放已有状态，同键异载荷拒绝。同一决策只允许一个新规则动作通过校验并原子占位。按序号查结算，明确保留期限及连接超时后的查询方式。`selection_opened` 发布子窗口和父动作序号，父动作可挂起，选牌确认或取消后才记录父动作终态。传输超时结束响应等待，使用可安全迟到完成的响应对象替代当前已释放事件回调，限制入站队列深度及每帧派发量。宿主账本保留已接受动作，进程退出由后端收口。赛事／重放入口须限制旧写命令、调试和本地规则输入绕过同一门禁。 [现有等待与派发](../ninefold/src/mods/ninefold.sim/SimRpc.cs#L174) · [游戏动作入队](../ninefold/src/Core/MegaCrit.Sts2.Core.Models/CardModel.cs#L3982) |
| **P0-3 终局、进阶与 A10 双 Boss** | **设计闭合，待实现验收。** `RunState.AscensionLevel`、`OnEnded`、`CombatWon` 和原生奖励推进均有正确入口。 | 在 `OnEnded` 首次有效调用时锁存，胜利 HP 以 `GuaranteeKillAllPlayers` 之前为准。显式弃局与可用的原生弃局入口共用一次性终局记录。断线、崩溃和硬超时由后端记录执行状态及末个可用快照。Boss 台账用地图位置去重并留 encounter ID，标准赛制限定真实 Boss 路径。第一个 Boss 清完奖励后走原生奖励退出和地图打开，确认第二 Boss 为真实可达项，再允许 `map.go`。第二 Boss 战败、双 Boss 真胜利、普通死亡和弃局都要实测。 [胜利顺序](../ninefold/src/Core/MegaCrit.Sts2.Core.Runs/RunManager.cs#L3098) · [终局保护](../ninefold/src/Core/MegaCrit.Sts2.Core.Runs/RunManager.cs#L5358) · [胜利事件](../ninefold/src/Core/MegaCrit.Sts2.Core.Combat/CombatManager.cs#L1760) · [原生双 Boss 推进](../ninefold/src/Core/MegaCrit.Sts2.Core.Nodes.Screens/NRewardsScreen.cs#L792) |
| **P0-4 确定性重放** | **未闭合。** 四类事件和遇漂移即停已接纳。`FLOWTEST` 的已知反例尚无归因和修复证据。 | §5.1 称 Phase 1 前置实验，§7 将其置于 Phase 0.5，统一采用后者。用同一真实可加载模板，以同等有效配置复现 `{Headless, GUI} × {bootstrap, rpc}`，通过直启实现 headless 的无 `--bootstrap` 单元。先复现首轮 `Monster` 调试首房，再以 `Unassigned` 标准入口重验。探针固定 RunState 创建、遭遇构造前后和奖励生成前后，记录规则 RNG 流、解锁和候选池摘要。给轨迹固定 canonical schema 版本、状态域、稳定 ID、排序和采样边界，附可比较快照以定位首个差异路径。按具名轨迹验收同模式与跨显示模式，含篡改候选或过期动作的硬停止测试。 [v0.2 重放与分期](../docs/ARCHITECTURE.md#L143) · [开局路径](../ninefold/src/Core/MegaCrit.Sts2.Core.Nodes/NGame.cs#L727) · [发行 Headless 入口](../ninefold/dist/ninefold/run-headless.sh#L4) |
| **P0-5 赛事公平与进程隔离** | **部分闭合。** 标准进幕、初始并发 2、私有目录、端口和排名字段已确定方向。 | 启动器应默认 `Unassigned`，拒绝无效输入，并在首个决策前核对实际种子、角色、幕序、进阶、模板摘要和平台。禁用首帧自动解锁以验证模板十分必要。端口建议由进程 `bind(0)` 后以 PID、实际端口和本次启动标识回报，后端核验后接入，退出收口到进程级。Windows 存档和 Steam 云写入有独立门禁。赛制还需固定 seed × 角色 × 进阶配对、`TotalFloor` 计为到达层、失败／弃局／fallback 的纳入规则和同分规则，Phase 3 排行榜须能重算。 [启动参数回退](../ninefold/src/mods/ninefold.sim/SimBootstrapSettings.cs#L61) · [首帧解锁](../ninefold/src/mods/ninefold.sim/SimRpc.cs#L685) · [当前监听端口](../ninefold/src/mods/ninefold.sim/SimRpc.cs#L45) · [原生层数](../ninefold/src/Core/MegaCrit.Sts2.Core.Runs/RunState.cs#L490) |

**动作契约的代码边界。** `CardModel.CanPlay()` 校验资源、Hook 和卡牌规则，目标还要走 `CanPlayTargeting`／`IsValidTarget`。`HittableEnemies` 可作为敌方候选池。友方由实际 `TargetType` 与原生手动目标规则筛选，卡牌和药水的 `Self` 传参不同。在提交时重新校验目标和阶段。选择响应以 `selectionScope` 的身份及其版本解释候选下标，结算期有规则状态变化时推进 `observationVersion`。候选、摘要和版本均在主线程同一同步读段生成。单个 `lastActionResult` 可用于面板展示，重连恢复使用动作账本。验收至少覆盖药水跨阶段、父子选择取消、两个提交竞争同一窗口和 ACK 丢失后重试。[卡牌目标与提交](../ninefold/src/Core/MegaCrit.Sts2.Core.Models/CardModel.cs#L3899) · [药水目标](../ninefold/src/Core/MegaCrit.Sts2.Core.Models/PotionModel.cs#L654) · [可命中敌人](../ninefold/src/Core/MegaCrit.Sts2.Core.Combat/CombatState.cs#L704)

**重放摘要的最小边界。** 在明确定义的 `decision_ready`、子选择打开与最终结算等边界采样。规则摘要保留有序牌堆、当前房间和可达地图、各阶段候选、规则 RNG 与终局计数，排除时钟、语言文本、进程 ID 和表现字段。实例句柄要能区分同名同型对象并跨实跑重建语义映射。头部记录有效配置、FastMode、运行时／资源／Mod／模板指纹与 schema 版本，倍率变更记录实际生效序号。规则探针留在审计轨迹，Agent 走公开视界。Linux 与 Windows 的运行时和发行包可能不同，分别建立验收基线，跨 OS 重放须另做构建配对验证。[首轮重放风险表](plan_review_report.md#41-p0-4-按完整决策与结算证明规则一致) · [发行运行时清单](../ninefold/runtime/sts2.deps.json#L2)

## 2. Linux 与 Windows 可行性

### 同一 Mod DLL

**具备复用条件，Windows 载入仍为 `LIMITED`。** 当前工程目标 `net9.0`，Mod 源码使用托管 TCP、线程、JSON、Godot API 和 Harmony，未发现直接 P/Invoke、硬编码 Linux 路径或 Mod 自带本机库。构建引用随宿主提供的 `sts2.dll`、`GodotSharp.dll` 和 `0Harmony.dll`，Harmony 还绑定私有方法和字段。Linux 发行包有 `linux-x64` 运行时和本机插件，Windows 使用匹配的 Windows 游戏与依赖。Phase 0.5 应用同一 DLL 和 manifest 在指定 Windows 版本验证发现、启用、补丁安装、RPC 握手和首个决策。固定两侧内容线和程序集指纹，启动前拒绝未知组合。部署 Mod 时将 manifest 与 DLL 配对，Windows 启动器使用应有的工作目录与绝对路径，同卷硬链接仅为可选部署方式。[项目引用](../ninefold/src/mods/ninefold.sim/Ninefold.Sim.csproj#L3) · [Harmony 初始化](../ninefold/src/mods/ninefold.sim/SimEntry.cs#L29) · [Manifest](../ninefold/src/mods/ninefold.sim/ninefold.sim.json) · [游戏加载器](../ninefold/src/Core/MegaCrit.Sts2.Core.Modding/ModManager.cs#L1530)

### `user://` 与账户隔离

**Windows 先以子进程专用 `APPDATA` 重定向本地 `user://`，再以实际写入验收。** 本机安装的 Godot 4 API 文档将默认目录定义为 `%APPDATA%\Godot\app_userdata\<project>`，使用自定义目录时为 `%APPDATA%\<custom_name>`。项目随附文档把 `user://localization_override` 对应到 `%APPDATA%\SlayTheSpire2\localization_override`，支持实际游戏采用自定义后缀的判断。`LOCALAPPDATA` 可用于隔离本地缓存等写入，`USERPROFILE` 可影响其他组件，从 Godot 的定义看，两者都不能替代 `APPDATA` 作为此路径的首选注入点。现有 MegaDot 4.5.1-m Linux 包和本机官方 Godot 4.7.2 Mono 的 `--help` 均未列出 `--user-data-dir`。目标 Windows 导出包是否尊重环境覆盖仍待验证，兜底方案应以该目标包支持的能力为准。若 Windows 目标包忽略注入，应先确定其引擎取路径逻辑，再采用已验证的独立 Windows 用户环境或引擎支持的启动前路径覆盖。[游戏路径注释](../ninefold/runtime/sts2.xml#L94361) · [本机 Godot API 文档][godot-user-data]

**账户层独立验证。** 游戏在 `user://` 下再选平台、账户、Mod 状态和 profile，Steam 已初始化时会接入 `CloudSaveStore`。两平台以发行路径支持的 `--force-steam off` 为首个赛事实验配置，验证实际进入 Null 平台、Mod 可加载且云保存未激活。首次探针使用独立测试账户，并以 A/B 私有目录并行直启，核对 `OS.GetUserDataDir()`、`ProjectSettings.GlobalizePath("user://")`、实际 profile 路径、绑定端口和 PID。向两局写不同的标记，退出后对照两份存档、缓存和日志，并确认基准模板及常用存档无写入。模板按有效账户路径准备，操作只写独立副本。Linux 同样直启并显式传入 XDG 三目录，避免复用覆盖 `XDG_DATA_HOME` 的 GUI 脚本。[账户路径](../ninefold/src/Core/MegaCrit.Sts2.Core.Saves/UserDataPathProvider.cs#L36) · [存储选择](../ninefold/src/Core/MegaCrit.Sts2.Core.Saves/SaveManager.cs#L1240) · [Steam 启动分支](../ninefold/src/Core/MegaCrit.Sts2.Core.Nodes/NGame.cs#L1218) · [Linux GUI 脚本](../ninefold/dist/ninefold/run.sh#L4)

### 窗口身份、权限与控制权

| 适配器 | 可执行设计与验证 |
| --- | --- |
| **Win32** | 运行在同一交互用户、桌面会话与完整性级别。用 `EnumWindows` 和 `GetWindowThreadProcessId` 按已验证的游戏 PID 找可见主窗口，排除 splash、控制台和工具窗口。进程或窗口重建后重验 HWND/PID，跨权限或不同桌面时降级。`ShowWindow` 的返回值表示先前可见性，窗口状态需另读回。`SetWindowPos` 的外框尺寸要换算到目标客户区，兼顾逐显示器 DPI 和游戏内容比例。若采用外部无边框，明确样式转换及恢复，`SetWindowPos` 与最大化本身不会建立 Godot 全屏状态。切换时使用目标显示器实际矩形，分屏恢复使用原位置与客户区尺寸。前台激活受 Windows 限制，几何成功后仍要单独验焦点。 |
| **niri Wayland** | 控制器加入游戏所在 niri 会话并使用其 `NIRI_SOCKET`，普通用户权限即可，通过 IPC 核对 `pid`、`app_id` 和 `id`。用实例标题辅助消歧，不按当前焦点选窗。IPC 重连、窗口关闭或重建后刷新 ID。分屏用有目标 ID 的浮动、宽高和位置操作，并区分逻辑尺寸和实际内容像素。现场 niri 25.11 的 `windows` JSON 有位置／尺寸和焦点字段，缺独立 fullscreen 字段。`fullscreen-window --id` 是 toggle，重试前需要可信模式读回，避免把已经成功的请求切回。 [本机 niri IPC](</usr/share/doc/niri/wiki/IPC.md>) |

**建议冻结单一全屏控制权。** 由 Mod 的主线程 `window.mode` 请求 Godot 普通全屏或窗口化，后端协调平台适配器负责定位、分屏摆放和验证。全屏切换通过当前模式、目标屏幕与稳定窗口配置读回确认。`ApplyDisplaySettings` 在启动延迟回调和设置改动时会写模式、尺寸及屏幕，Windows `Alt+Enter` 也会从 `SettingsSave.Fullscreen` 切换。竞技观战模式须将这些入口纳入同一控制，或明确禁用相冲突的本地切换入口。切回分屏后等 compositor／Win32 事件与几何稳定，再恢复 HUD。以 1920×1080 为布局基准，验证高 DPI、非主屏、负坐标和符合 16:9 的内容客户区。[原生显示设置](../ninefold/src/Core/MegaCrit.Sts2.Core.Nodes/NGame.cs#L2956) · [Windows 原生快捷键](../ninefold/src/Core/MegaCrit.Sts2.Core.Nodes/NGame.cs#L3445)

## 3. FastMode、受控倍速与暂停

- **模板字段需要更正。** `PrefsSave.FastMode` 序列化为 profile `prefs.save` 的 `fast_mode`，默认 `normal`，原生设置勾选写 `fast`。枚举还定义 `none` 和 `instant`，后者在非编辑器启动时被转换为 `fast`，首版固定 `normal` 或 `fast` 即可。`mute_in_background` 同属 `prefs.save`。后台限帧由 `settings.save` 的 `limit_fps_in_background` 独立控制，`enable_ftues` 在 profile `progress.save`。探针记录实际读到的值，首版默认建议 `fast` + `Engine.TimeScale = 1.0`，该 `1.0` 指引擎时钟档位。[PrefsSave](../ninefold/src/Core/MegaCrit.Sts2.Core.Saves/PrefsSave.cs#L28) · [Prefs 路径](../ninefold/src/Core/MegaCrit.Sts2.Core.Saves.Managers/PrefsSaveManager.cs#L46) · [枚举大小写](../ninefold/src/Core/MegaCrit.Sts2.Core.Saves/SnakeCaseJsonStringEnumConverter.cs#L7) · [原生设置](../ninefold/src/Core/MegaCrit.Sts2.Core.Nodes.Screens.Settings/NFastModeTickbox.cs#L67) · [启动转换](../ninefold/src/Core/MegaCrit.Sts2.Core.Nodes/NGame.cs#L701) · [后台帧率](../ninefold/src/Core/MegaCrit.Sts2.Core.Saves/SettingsSave.cs#L256) · [FTUE 字段](../ninefold/src/Core/MegaCrit.Sts2.Core.Saves/SerializableProgress.cs#L112)
- **`speed.set` 可行，生效点必须可判定。** 只接受已启用白名单，候选档为 `1.0`、`1.5`、`2.0`、`2.5`。删掉歧义的 `3.0x` 上限表述。`2.5x` 在补齐双平台回归前应保留为未启用档位。主线程与 `submit` 串行处理，等待当前动作、已排队动作、挂起子选择和切房／切幕事务完全结算后，在下一次普通 `decision_ready`、下一条提交之前写入并读回。忙时返回明确的待生效状态或拒绝原因，记录实际倍率和生效决策序号。决策暂停只停规则提交，窗口控制与 RPC 继续工作。结束或异常恢复按宿主线程复位，进程重启以 `1.0` 起步。受控模式应屏蔽会直接改 `TimeScale` 的原生调试入口。[原生倍率写入](../ninefold/src/Core/MegaCrit.Sts2.Core.Nodes/NGame.cs#L3464) · [队列有动作检查](../ninefold/src/Core/MegaCrit.Sts2.Core.GameActions.Multiplayer/ActionQueueSet.cs#L386) · [游戏等待](../ninefold/src/Core/MegaCrit.Sts2.Core.Commands/Cmd.cs#L245)
- **各档单独验证规则与声音。** `Cmd.Wait` 走缩放后的场景计时器，`CustomScaledWait` 再受 FastMode 影响，`ActionExecutor` 还有 `Task.Delay(50)`。加速会改变这些回调的相对顺序，物理 tick 频率也不会随时钟档位自动增加。超时统一用单调墙钟。固定 FastMode 跑逐决策哈希、子选择与切幕、连续换档以及低帧率／失焦场景。Godot 自身的音频播放速率独立，游戏长音效与音乐还走 FMOD。首版维持原音播放速率，GUI 用真实音频驱动检查 SFX 重叠、循环音释放、BGM 切换和失焦静音，允许用回归结果决定默认开放档位。[ActionExecutor](../ninefold/src/Core/MegaCrit.Sts2.Core.GameActions/ActionExecutor.cs#L316) · [原生音效](../ninefold/src/Core/MegaCrit.Sts2.Core.Nodes.Audio/NAudioManager.cs#L139) · [本机 Godot `TimeScale` 文档][godot-time-scale]

## 4. 一键全屏往返与轻量时间线

**产品交互当前有断点。** 独立浏览器在游戏全屏时可能无焦点且被遮挡，页面的 `F` 和 DOM 悬浮按钮无法担保单屏恢复。默认建议浏览器聚焦时按 `F` 或点按钮进入，游戏聚焦时由 `ninefold.sim` 的常驻 Godot 节点监听可配置的返回键，向后端上报 `layout.request(split)`。复用现有主线程泵节点的生命周期，通过轻量 RPC 轮询或事件流传递带序号的请求，主线程只登记事件。过滤按键回响、文本输入、冲突绑定和重复请求。现有 Godot 节点会被挂在场景树根，适合在战斗、选牌、决策暂停和切场景期间持续接收输入。启动前应检查 HUD 连接与返回通道可用。[v0.2 交互](../docs/ARCHITECTURE.md#L49) · [常驻节点](../ninefold/src/mods/ninefold.sim/SimRpc.cs#L670)

**后端确认后再提交布局。** REST 与游戏键共用一个布局控制器，指定目标模式，串行处理切换请求。`layout_changed` 广播已读回的模式和版本，浏览器在切换失败或退出后刷新真实状态。进入失败保留分屏。离开失败应重试明确的分屏目标并提供手动恢复入口。原生 `Alt+Enter` 或 niri 手动操作导致的窗口变化，要由控制器根据实际状态协调 HUD。验收覆盖焦点留在游戏、长按、游戏和网页同时发命令、过渡中断、浏览器重连、高 DPI 和单屏连续往返。

| 其他入口 | 定位 |
| --- | --- |
| **系统／合成器热键** | 可作游戏未聚焦时的恢复入口。Windows 可用 `RegisterHotKey`／`WM_HOTKEY`，处理注册失败和快捷键冲突。niri 用用户配置绑定调用本地控制命令，若需要越过应用快捷键抑制，可按用户配置选用 `allow-inhibiting=false`。两个平台任选明确的修饰键组合，避免占用全局单字母 `F`。 [本机 niri 键绑定文档](</usr/share/doc/niri/wiki/Configuration:-Key-Bindings.md>) |
| **双屏／置顶小窗** | 双屏可将控制器留在副屏，作为附加入口。Windows 置顶窗口仍受全屏模式和焦点影响，Wayland 一般网页窗口无法自行成为合成器覆盖层。单屏默认路径以热键往返验收。 |

**制作边界符合精简要求。** 赛事／布局事件保存 `runId`、序号和后端单调时钟相对起点，供后期关联。若录制工具提供媒体起点或 PTS 映射，应一并落盘。只有单调事件时间时标注为会话相对时间，后期对齐后才输出制作规范所需的视频时间。底栏预留字幕区域和成片样片核验归制作阶段。[v0.2 字幕与时间线](../docs/ARCHITECTURE.md#L55) · [制作规范](../../AI_GAME_VIDEO_PRODUCTION_SPEC.md)

## 5. 最小冻结清单

1. **P0-1 / P0-5 · 启动与隔离。** 定稿唯一启动模式、状态转换、模板的三类存档、实际端口和进程握手。Phase 0.5 产出 Windows 目标构建的同 DLL 载入与 A/B 存档写入证据，证明 Steam 云分支关闭。记录 Linux 对应启动结果。
2. **P0-2 · 协议。** 补一页 Protocol 0.4 schema 和状态表，固定版本握手、原子占位、重试查账、父子选择、最终结算与公开视界。把四项回归写入 Phase 1 验收：过期观测、同窗口竞争、ACK 丢失、子选择取消。同步写明 `speed.set` 的档位、忙时行为和生效边界。
3. **P0-4 · 前置实验与轨迹。** 将 2×2 漂移实验统一归 Phase 0.5，完成可定位归因与复测，保留首轮调试房和标准开局两类证据。冻结 canonical 摘要、句柄映射、错误停止和具名样本矩阵之后，再实现 Phase 1 重放闭环。赛事记分与故障归属至少固定可复算字段和输入域。
4. **Phase 2 产品门禁 · 全屏可逆。** 架构先确定窗口模式所有者、游戏焦点下的返回键及切换确认约定。Phase 2 在 Windows 和原生 niri 单屏上实测往返和异常恢复。P0-3 按现有修订进入 Phase 1 实现，终局与双 Boss 实跑门禁照常保留。

本轮读取了游戏与 Mod 源码、模板、启动脚本和本机随附平台文档，核查了发行包 CLI 帮助及 niri 25.11 的只读 IPC。Windows 目标包、倍速音频、全屏往返及新协议的运行验收均有待实施后的证据。

[godot-user-data]: </home/master/data/apps/development/ide/godot/editor-mono/Godot_v4.7.2-stable_mono_linux_x86_64/GodotSharp/Api/Release/GodotSharp.xml#L159767>
[godot-time-scale]: </home/master/data/apps/development/ide/godot/editor-mono/Godot_v4.7.2-stable_mono_linux_x86_64/GodotSharp/Api/Release/GodotSharp.xml#L95601>
