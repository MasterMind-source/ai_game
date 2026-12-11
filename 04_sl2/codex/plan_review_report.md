# 04_sl2 技术架构 v0.1 代码级评审

评审日期 2026 年 12 月 6 日。评审对象为 [ARCHITECTURE.md](../docs/ARCHITECTURE.md) 与 [AI 游戏实况解说视频制作规范 V1.0](../../AI_GAME_VIDEO_PRODUCTION_SPEC.md)。发行包 RPC 自报 Mod 0.4.3 / Protocol 0.3，仓内 README 记录发行版 0.4.3-alpha、内容线 0.114.0 和 MegaDot 4.5.1-m。下文以现有源码、发行包行为和文件内容为依据。P0 阻塞 Phase 1 契约冻结，P1 阻塞相应录制或赛事里程碑，P2 为后续增强。

**评审结论：方案 A 的合成结构可行，v0.1 暂缓冻结。** 需要先闭合五项 P0：固定 GUI 捕获条件与开局生命周期、引擎侧合法动作与动作结算协议、最终结果和 A10 双 Boss 推进、可校验重放契约、赛事初始条件与进程隔离。架构中“100% 合法”“永不中断”“100% 重放”和“无缝复用”均超出当前协议或现有验收证据。宿主、动作空间、终局和重放是相互依赖的改动，按文档四个轻量增强估算会漏掉关键工作。

## 1. 方案 A 与录制

### 1.1 几何成立，可读性以成片为准

| 区域 | 内容像素矩形 x / y / w / h | 评审 |
| --- | --- | --- |
| 游戏 | 0 / 0 / 1472 / 828 | 精确 16:9，占成片宽和高各约 76.7%，占面积约 58.8%。游戏 1920×1080 内容等比换算为 0.767 倍。若整片缩至 640×360，游戏只剩约 491×276，游戏原始 24 px 字约为 6.1 px。必须用关键战斗截图和手机尺寸样片判断卡效、能量、血量与敌方意图是否仍能读。 |
| 右栏 | 1472 / 0 / 448 / 1080 | 640 px 宽播放时仅约 149 px。名牌、阶段和排名保留稳定位置，解释流按当前一句与有限历史分页或滚动。实测可从 32–36 px 主文字起步，约 12–13 个全角字一行，给长模型名和三行以上内容做截断与节奏控制。 |
| 底栏 | 0 / 828 / 1472 / 252 | 调用和构筑变化按事件轮播。字幕按整张画布居中于 x=960，长句会跨过 x=1472，且 MarginV=28 仅指定基线附近的下边距，字幕行数、描边和阴影决定实际遮盖范围。 |

制作规范要求 ASS 1920×1080、Alignment=2、MarginL/R=80、MarginV=28、46 号加粗 Noto Sans CJK SC、BorderStyle=1、Outline=3.6、Shadow=1.6。建议左右两栏共同留出成片底部 y≥920 的约 160 px 安全带作为初始版，底栏先在 y=828–920 布置一到两行轮播，字幕限制在两行并检查最长实际台词的边界。遵守原生比例的前提下，HUD 可精简复述关键牌效、敌方意图和回合结果，避免依赖原生小字。当前无 HUD 样片可验收，字体匹配检查已找到 Noto Sans CJK SC。依据见[制作规范 §三、§七](../../AI_GAME_VIDEO_PRODUCTION_SPEC.md#三画面与录屏规范)和[原始 ASS 生成器](../../01_tank/episodes/ep02_four_families_classic/scripts/assemble_ep02.py#L78)。

### 1.2 P0-1 窗口尺寸有应用与合成器两层门禁

1. 发行包帮助确认支持 --windowed、--resolution 和 --display-driver wayland。GUI 脚本透传参数，但同时将 XDG_DATA_HOME 固定到包内 userdata，NINEFOLD_TITLE 取第一个位置参数并继续把该参数传给引擎。Headless 脚本接受 NINEFOLD_DATA_HOME，默认仍为包内目录，硬编码 --bootstrap，且不透传额外参数。[run.sh](../ninefold/dist/ninefold/run.sh#L4) · [run-headless.sh](../ninefold/dist/ninefold/run-headless.sh#L4)
2. 游戏初始化从 SettingsSave 决定模式与尺寸。ApplyDisplaySettings 调用 ResolveFullscreen(saved, DevWindowed) 后用 DisplayServer.WindowSetMode 和 WindowSetSize 覆写窗口，默认与发行模板均为 fullscreen=true / 1920×1080。--force-steam off 的 Null 平台允许窗口与全屏，默认全屏来自设定；STS2_DEV_WINDOWED 以环境变量存在为准，可覆盖模式，尺寸依然来自存档。-wpos 分支仍回写存档尺寸，并解析两个坐标值。应用可能把 WindowSize 裁到显示器尺寸，固定 16:9 的 ContentScaleSize 为 1920×1080、Keep。正常 NGame.Quit 还有保存 settings 的路径。[NGame](../ninefold/src/Core/MegaCrit.Sts2.Core.Nodes/NGame.cs#L2956) · [SettingsSave](../ninefold/src/Core/MegaCrit.Sts2.Core.Saves/SettingsSave.cs#L53) · [DebugSettings](../ninefold/src/Core/MegaCrit.Sts2.Core.Debug/DebugSettings.cs#L20) · [SupportedWindowModeExtensions](../ninefold/src/Core/MegaCrit.Sts2.Core.Platform/SupportedWindowModeExtensions.cs#L22) · [Null 平台](../ninefold/src/Core/MegaCrit.Sts2.Core.Platform.Null/NullPlatformUtilStrategy.cs#L167)
3. **本机复现。** 原生 Wayland 日志报告 Wayland；niri 25.11 有外接屏 1920×1080、scale 1，内屏 2560×1600、scale 1.5。默认模板加两项 CLI 参数时，日志为 FULLSCREEN True / WINDOW_SIZE (1920, 1080)，随后报告全屏 1920×1080。隔离模板显式设 fullscreen=false、window_size=1472×828 后，应用请求成功日志仍紧跟 New size (918, 982)，niri IPC 同时给出平铺窗口 918×982。客户端报告的屏幕坐标为 (0, 0)，因此全局窗口位置和合成像素尺寸也须分别验证。验收以稳定的游戏内容采集帧为准，区分 Godot 窗口读回、niri 逻辑尺寸、源缓冲像素和最终 1472×828 合成区域。

落地方式是为 GUI 增加可注入的私有 userdata 启动入口，并以独立模板配置窗口、宽高比、显示器、背景帧率和声音。通过 niri 浮动窗口尺寸或明确的捕获裁剪与等比缩放固定内容区域，锁定实际显示后端和录制输出，尺寸改变即暂停出片或重新校准。若容许源窗口大于 1472×828，在文档明确 Phase 1 验收对象是匹配 16:9 的原始内容以及合成目标像素，两者分别记录。控制器还需将菜单、首次提示、开局确认与首个可决策状态作为同一个启动测试，见 §2。

### 1.3 OBS 与离线双轨的共同时间轴（P1）

- **首个生产基线推荐 OBS 合成。** 同一录制会话放置 PipeWire 窗口源、透明 Browser Source 及独立游戏音频，并保留纯游戏音轨供后期。现场已检查 OBS 的 linux-pipewire、linux-capture、obs-browser 模块存在，桌面 ScreenCast portal 报告 AvailableSourceTypes=7，未验证游戏窗口在选择器中可选、遮挡/失焦后的更新、实际采集尺寸或音轨。X11 抓取仅作为显式 X11/XWayland 路径的候选，须验证窗口可寻址、装饰裁切和遮挡行为。wf-recorder 当前 PATH 未找到，其 niri 抓窗能力留作待验证项。OBS 同一输出时钟能减少独立设备/文件的累计漂移，PipeWire、浏览器 WS/绘制和音频缓冲的固定偏差或掉帧仍要测。
- **离线自动化用一份事件时间轴重绘 HUD。** 游戏视频和原声优先同会话采集，HUD 以游戏帧 PTS 重建，输出 PNG RGBA 或经实测保留 alpha 的中间格式。普通 Playwright 录屏不能当作透明轨交付保证；即使 DOM 背景透明，也要验中间素材 alpha 和边缘，再合成，最终 H.264 yuv420p 仅负责成片。若独立录游戏、声音和 HUD，三路保存起点 PTS、PTS 缺口、掉帧和共同可观测同步标记；起中尾测偏移和漂移，按测值作重对齐。仅对三个输入各做 STARTPTS 归零会丢失真实起点差。色彩转换、BT.709 标签及 48 kHz 音频都用实际文件复核。
- **记录引擎事实与画面出现时刻。** 保存 session_id、run_id、action_seq、event_seq、后端 monotonic_ns、媒体起点和 PTS 映射。启动录制调用时刻、首帧、引擎接受/结算、HUD 实际绘制分别打标。视频事件用 PTS 换算，0.01 秒只作输出精度。30fps 一帧约 33.3ms。建议作起中尾同步标记，动作画面/HUD/声音标记对齐到 1–2 帧以内，实测至少 2 分钟并包含失焦、一次重连或录制中断，验证没有持续性漂移。实时解释与原模型延迟可作为轨迹元数据重放，录制节奏持帧单独决定。
- **接制作流水线需要适配。** 可复用的混音与字幕脚本原件是 01_tank EP02 scripts 下的 synth_ep02_bgm.py、assemble_ep02.py，制作规范 §九规定复制后重命名。现有 assemble 从 raw 第一音频轨读游戏原声，输入还要提供 VO manifest、cue_sec/text 和可选 BGM，输出规格含 1080p30、CRF18、BT.709、faststart、-14 LUFS 及无黑底逐句字幕。确认原声不混入桌面通知，游戏 BGM 与后配 BGM 的选择和负载按样片验证。按制作规范保留赛前、阶段及冠军展示节奏，时间线含原始事实与媒体时标，供文案核查。 [制作规范 §一、§三、§四、§六、§七、§九](../../AI_GAME_VIDEO_PRODUCTION_SPEC.md) · [EP02 混音与字幕](../../01_tank/episodes/ep02_four_families_classic/scripts/assemble_ep02.py#L155)

## 2. 宿主启动、倍速与终局

### 2.1 P0-1 从主菜单 RPC 开局的边界

NGame 在 --bootstrap 时创建 NSceneBootstrapper，普通 GUI 启动则走 LaunchMainMenu。RPC start 也会实例化同一 NSceneBootstrapper，挂到 NGame。_Ready 复用父 NGame，异步等待 GameStartupComplete，再执行 SetupRun、EnterFirstRoom。SetupRun 通过 RootSceneContainer.SetCurrentScene(NRun.Create(...)) 换根场景，SetCurrentScene 会移除并释放旧子节点。**老 NMainMenu 场景由容器管理，额外手工 QueueFree 会干扰现有路线。** 需要单独处理菜单里的首次 EA 提示、可能的 Mod 确认、NGame 持有的全局弹窗/过渡和启动失败。NMainMenu 直接将免责声明放入 NModalContainer，发行模板 seen_ea_disclaimer=false，SimFlows 的 500ms sweep 只清 NFtue。若走标准 EnterAct 或调试房间，清理行为还取决于具体切房路径。RunManager.ClearScreens 清 overlay/capstone/map，RunManager.CleanUp 额外清全局 modal、队列和同步器；初次 start 在无局时跳过 CleanUp。[NGame](../ninefold/src/Core/MegaCrit.Sts2.Core.Nodes/NGame.cs#L727) · [NSceneBootstrapper](../ninefold/src/Core/MegaCrit.Sts2.Core.Nodes.Debug/NSceneBootstrapper.cs#L101) · [Bootstrapper](../ninefold/src/Core/MegaCrit.Sts2.Core.Debug/Bootstrapper.cs#L467) · [NSceneContainer](../ninefold/src/Core/MegaCrit.Sts2.Core.Nodes/NSceneContainer.cs#L75) · [NMainMenu](../ninefold/src/Core/MegaCrit.Sts2.Core.Nodes.Screens.MainMenu/NMainMenu.cs#L874) · [RunManager](../ninefold/src/Core/MegaCrit.Sts2.Core.Runs/RunManager.cs#L4791) · [SimFlows](../ninefold/src/mods/ninefold.sim/SimFlows.cs#L1542)

start 的 started:true 只代表子节点已挂接。已存在 RunState 时，未发 force:false 会默认清理旧局。RunState 建立前还有重复 start 窗口，两次请求可能改写同一静态 SimBootstrapSettings.Current。Headless 已带 --bootstrap，会自主开一局，“等待服务再 start”会引入重复开局；NINEFOLD_AUTOSTART=1 还会经泵再 Submit 一次。SimFlows 的 _mapOpened 为进程级字段，代码只有首次 map.list 时置 true；_lastProceed 等会携带上局状态。建议 Phase 1 使用一进程一局，明确每模式的唯一开局所有者，禁止默认 replace，暴露 host_ready / starting / decision_ready / start_failed，报告实际生效配置和阶段。若需常驻重开，清理并绑定每局屏幕引用、挂接节点、启动请求与计时状态，单测快速重复 start、结束后再开、启动失败后重试、GUI 结算后回菜单。[SimRpc](../ninefold/src/mods/ninefold.sim/SimRpc.cs#L514) · [SimNode](../ninefold/src/mods/ninefold.sim/SimRpc.cs#L685) · [SimEntry](../ninefold/src/mods/ninefold.sim/SimEntry.cs#L237) · [SimBootstrapSettings](../ninefold/src/mods/ninefold.sim/SimBootstrapSettings.cs#L22) · [SimFlows](../ninefold/src/mods/ninefold.sim/SimFlows.cs#L840)

### 2.2 倍速和暂停（P1）

游戏已有 DebugModifyTimescale 写全局 Engine.TimeScale，RPC 分发表没有 speed.set。Godot 默认使用缩放后的 delta 推进场景动画、Tween 和计时器，明确忽略缩放的计时器和外部时钟另算。这里有可追踪的游戏逻辑耦合：Cmd.Wait 用 SceneTree.CreateTimer(seconds) 等待 Timeout 并带取消，Cmd.CustomScaledWait 还按 FastMode 改实际等待或跳过。ActionExecutor 有 Task.Delay(50)，SimRpc 使用线程等待，SimFlows 使用 DateTime.UtcNow 的切幕防抖与 FTUE 扫描，后端/OBS/音频设备亦各有时钟。TimeScale 改变场景回调与结算的相对先后，高倍速下也可能压缩帧内呈现、增加追帧和竞态。Headless 仍经过 Godot 场景与部分等待，NonInteractiveMode.IsActive 由 TestMode/AutoSlayer 决定。Fmod 的调用从 NAudioManager 和 NRunMusicController 触发，当前未证明音频采样、节拍、音高或持续事件随 Engine.TimeScale 等比改变，触发早于原声尾部和 BGM 错位均应实录验证。[NGame](../ninefold/src/Core/MegaCrit.Sts2.Core.Nodes/NGame.cs#L3464) · [Cmd](../ninefold/src/Core/MegaCrit.Sts2.Core.Commands/Cmd.cs#L245) · [ActionExecutor](../ninefold/src/Core/MegaCrit.Sts2.Core.GameActions/ActionExecutor.cs#L316) · [NonInteractiveMode](../ninefold/src/Core/MegaCrit.Sts2.Core.Helpers/NonInteractiveMode.cs#L19) · [NAudioManager](../ninefold/src/Core/MegaCrit.Sts2.Core.Nodes.Audio/NAudioManager.cs#L139)

Phase 1 契约和重放先冻结为 1.0x，暂停先定义为停止提交下一动作，当前动作可结算到决策点。若要引擎暂停，必须保留 RPC 泵和必要的唤醒路径，单独验模态、UI 和声音。之后在主线程、决策边界上启用变速，校验有限数值与范围并回读，记录每次调整所在动作序号，启动、新局和异常恢复时复位。1.25x、1.5x 及上限 4.0x 分别测试战斗、选择、切幕和音画，支持范围依据结果决定。等待 RPC 和模型的超时用单调墙钟。镜头节奏亦可在重放器的持帧和后期剪辑层调节。

### 2.3 P0-3 进阶、输赢和 Boss 统计

| 字段 | 精确取值与风险 | 修订 |
| --- | --- | --- |
| ascension | RunManager.Instance.DebugOnlyGetState()?.AscensionLevel。RunState.AscensionLevel 为 init 属性，取值经过 Bootstrapper 的进阶上限和 SimBootstrapSettings 的 0–10 clamp。SimState 缺字段，start 回包为配置值，非有效局状态。 | 从 RunState 采集生效值。保存 raw 和 effective seed、实际角色/幕列表/初房、gameMode、进阶，赛事输入错值直接拒绝。 |
| outcome | RunState.IsGameOver 只是所有玩家死亡，RunManager.IsGameOver 包装该属性。HasRunEnded 是 OnEnded 已进入的标志。源码里没有 RunState.IsVictory 或 RunManager.IsVictory。真胜利路径调用 OnEnded(true)，之后还执行 GuaranteeKillAllPlayers，再展示 GameOver；CreatureCmd 普通死亡路径调用 OnEnded(false)。原生 Abandon 先置 IsAbandoned 再杀玩家，而 RPC run.abandon 仅 CleanUp，直接让 State=null。 | 在首次有效 RunManager.OnEnded(bool isVictory) 锁定结果，优先 honor 已确认的显式弃局，保存局终快照再清理。RPC 弃局要显式上报，进程崩溃、超时和取消另报赛事执行状态。以 OnEnded/显式弃局作为结束事件提交点，临时状态保留 closing 可选值。 |
| bossesDefeated | CurrentActIndex 是幕索引，TotalFloor 是 MapPointHistory 条数。CombatManager.CombatWon(CombatRoom) 位于胜利链路，CombatEnded 同样用于失败，CombatRoom.IsPreFinished 可来自恢复过的房间。A10 末幕会生成第二 Boss，地图能返回 SecondBossMapPoint。 | 在 CombatWon 且 RoomType=Boss 时按 run_id / act / map coord / 房间实例去重计数并保留 encounter ID。重进已完成房、战败、恢复与调试 Boss 的计分约定单列。按跑完胜利终局确认 cleared。 |

**A10 推进缺口。** SimFlows.Awaiting 对打完任一 Boss 的 IsPreFinished 房返回 act，ProceedAct 只做 SetLocalPlayerReady，ActChangeSynchronizer 会派 EnterNextAct。原生 NRewardsScreen.OnProceedButtonPressed 在第一 Boss 后有第二 Boss 时走 ProceedFromTerminalRewardsScreen，只在最终 Boss 的地图点发 SetLocalPlayerReady。RunManager.EnterNextAct 在最后一幕会直接进入 TheArchitect 胜利事件，缺少第二 Boss 是否已击败的检查。现有 RPC 首个 Boss 后即可绕过这道门禁。Phase 1 必测最后一幕先到第二 Boss、第二 Boss 战败、双 Boss 后进入胜利房/真正结束。按地图后继与原生奖励/切幕流程推进，显式把第二 Boss 地图选择和幕转换区分。ProceedAct 现有两秒 UTC 防抖还会让快进与慢放产生不同的接受结果，应改为该转换的事务状态。[RunState](../ninefold/src/Core/MegaCrit.Sts2.Core.Runs/RunState.cs#L487) · [RunManager 终局标志](../ninefold/src/Core/MegaCrit.Sts2.Core.Runs/RunManager.cs#L3271) · [胜利路径](../ninefold/src/Core/MegaCrit.Sts2.Core.Runs/RunManager.cs#L3098) · [死亡路径](../ninefold/src/Core/MegaCrit.Sts2.Core.Commands/CreatureCmd.cs#L2737) · [原生弃局](../ninefold/src/Core/MegaCrit.Sts2.Core.Runs/RunManager.cs#L97) · [清理与结束](../ninefold/src/Core/MegaCrit.Sts2.Core.Runs/RunManager.cs#L5304) · [战斗胜利](../ninefold/src/Core/MegaCrit.Sts2.Core.Combat/CombatManager.cs#L1704) · [A10 生成](../ninefold/src/Core/MegaCrit.Sts2.Core.Runs/RunManager.cs#L4539) · [原生奖励推进](../ninefold/src/Core/MegaCrit.Sts2.Core.Nodes.Screens/NRewardsScreen.cs#L782) · [末幕进入胜利事件](../ninefold/src/Core/MegaCrit.Sts2.Core.Runs/RunManager.cs#L859) · [SimFlows 推进](../ninefold/src/mods/ninefold.sim/SimFlows.cs#L1178) · [ActChangeSynchronizer](../ninefold/src/Core/MegaCrit.Sts2.Core.Multiplayer.Game/ActChangeSynchronizer.cs#L39)

## 3. 本地化、观测和合法动作

### 3.1 本地化是模板解析合同（P1）

| 文件 | 本地 JSON 实读 | 需要保留的语义 |
| --- | --- | --- |
| cards.json | 1501 个平铺 key。STRIKE_IRONCLAD.title 为“打击”，.description 为“造成{Damage:diff()}点伤害。” POMMEL_STRIKE 同时使用 Damage、Cards 和换行。ARMAMENTS 有 {IfUpgraded:show:所有牌\|一张牌}。ASTRAL_PULSE 与 BURST 有嵌套 choose，SOVEREIGN_BLADE 含 choose/cond、嵌套变量及带颜色词。 | 保留数值与条件分支的意义，绑定升级、战斗、目标、配算值。能量和星辉图标分别写成有单位的文本。 |
| relics.json | 1046 个平铺 key，常见 .title、.description、.flavor，也有 .eventDescription。VAJRA 使用 [blue]{StrengthPower}[/blue]，NEOWS_BONES 有 plural，ARCHAIC_TOOTH 有 StarterCard.StringValue 的 cond 和嵌套变量。 | 区分效果、上下文专用文案、风味，保留变量名作降级或随引擎值渲染。 |
| monsters.json | 508 个平铺 key，CALCIFIED_CULTIST.name 为“钙化邪教徒”，.moves.INCANTATION.title 为“念咒”，还有 .moves.INCANTATION.banter；TEST_SUBJECT.name 含 {Count}。 | 以 monster_id+move_id 查招式，保留同种多只敌人的区分名，招式台词与通用意图词典分开。 |

还抽查到 powers 的 .smartDescription 和诸如 VULNERABLE_POWER 一类带后缀的 ID，intents 使用 ATTACK.title/description，events 用 .pages.…options.… 的层次 key。ModelId.Entry 与 ToString() 混用，卡/遗物常给 Entry，event.list 给 EVENT.… 形式，state.room 是房间实例 ID，state.enemies 目前只有 name、intent 等且缺怪物 ID。查表用分类型键及规范的 ID 转换，未命中回退原 ID 并计数。[cards](../ninefold/assets/pck/extracted/localization/zhs/cards.json) · [relics](../ninefold/assets/pck/extracted/localization/zhs/relics.json) · [monsters](../ninefold/assets/pck/extracted/localization/zhs/monsters.json) · [powers](../ninefold/assets/pck/extracted/localization/zhs/powers.json) · [intents](../ninefold/assets/pck/extracted/localization/zhs/intents.json) · [SimState](../ninefold/src/mods/ninefold.sim/SimState.cs#L318) · [SimFlows event.list](../ninefold/src/mods/ninefold.sim/SimFlows.cs#L1006)

优先以引擎已有 LocString/GetFormattedText 和 CardModel.GetDescriptionForPile 为依据，必要时导出当前上下文已填充的纯文本与结构化变量。引擎给描述加 DynamicVars、IfUpgraded、OnTable、InCombat、目标、Osty 和图标等上下文。静态模板降级时使用支持嵌套括号的解析器，保留未知变量为显式“数值未提供”及原始模板，已知视觉标签用允许列表剥离，已知图标转语义单位；文本作数据传给模型，浏览器用文本节点渲染。简单删除大括号会让“造成点伤害”进入决策，并且无法正确处理分支。状态按实际文本版本和牌实例缓存，动态数值随观测版本更新。应有真实语料用例覆盖升级、零值、未知字段、两层嵌套、商店/奖励副本，数值不明保留未知。[CardModel 描述](../ninefold/src/Core/MegaCrit.Sts2.Core.Models/CardModel.cs#L3501)

### 3.2 P0-2 动作规则归引擎，编号绑定原子观测

当前仓目录尚未出现 backend/ 或 frontend/，评审对象是拟议的枚举契约与已有宿主能力。按 awaiting 分支只是提示。awaiting 存在无局缺省、booting、moving、gameover 等不可决策态，SimState 在切房时会早返回缺字段，新局/清理也可能完全缺席。canAct 只检查 inCombat、playPhase 和 executor busy，playerActionsDisabled 另列，canEndTurn 实际读取 IsPlayerReadyToEndTurn，只表示玩家已提交结束回合。面板、玩家锁、有效目标、结算中的中间态均需由宿主统一决定。[SimState](../ninefold/src/mods/ninefold.sim/SimState.cs#L24) · [SimFlows 阶段](../ninefold/src/mods/ninefold.sim/SimFlows.cs#L1445) · [CombatManager](../ninefold/src/Core/MegaCrit.Sts2.Core.Combat/CombatManager.cs#L7232)

| 分支 | 代码级反例和影响 | 建议冻结的行为 |
| --- | --- | --- |
| 出牌、X 费、星辉与目标 | 手牌 playable 调用 CardModel.CanPlay，另报 costsX、cost=-1。CardEnergyCost.GetAmountToSpend 的 X 用运行时能量，零费或零能量时仍须让引擎判定。CardModel/PlayerCombatState 支持星辉弥补额外能量且有 Hook 和其它限制，SimRpc.PlayCard 仍另用 cost>energy 拒绝非 X，可能与 CanPlay 不一致。敌方目标索引按 HittableEnemies，当前 enemies[] 含不可打目标，alive≠hittable。友方 RPC 按存活 Allies，而快照 allies 排除玩家。Self/All/Random/Osty 等须按模型的空目标语义，精确技能玩法仍交给牌本身。PlayCardAction 在执行时再次校验 CanPlay 和 IsValidTarget，可能取消。 | 引擎同一帧产生合法的 card_instance_id→target 列表，复用资源/目标判断并清理 RPC 冲突门禁。目标数组有独立 RPC 索引与稳定句柄。冻结消费能量和星辉、X 表达、总伤害与攻击次数。SimState 的 damage 为 GetTotalDamage，多段攻击已经乘过 repeats，后端不得再乘。 |
| 结束回合 | RPC EndTurn 只检查 player、IsInProgress 和 executor，发送 EndPlayerTurnAction 即回 ended:true。原生 ReadyToEndTurn 与“现在可以提交”语义相反。 | 由宿主按回合号、当前玩家/side、锁、已 ready 和 action window 发出允许索引；结束回合命令绑定 observed turn，状态用 ready_to_end_turn 和 can_end_turn 两个明确字段。 |
| 通用选择、手牌和卡包 | ListSelect 返回 cards 或 bundles、min/max、cancelable，部分屏幕另有 requireConfirm。通用和手牌可出现 min=0，显式 indices:[] 与 cancel 分开。通用和手牌路径没拒绝重复下标；通用 ChooseACard 的列表强制 1..1，提交端依赖 GenericPrefs，卡包提交只取首个。CombatPile 跳过通用 bounds，后续写 HashSet 并调用 CompleteSelection，原生屏对可见数量动态约束。 | 按屏提供 selection_id 和候选实例 ID、有效 min/max、是否有序、是否可取消、可空提交、卡包独立选一个。提交端严格校验范围、唯一性和真实屏幕规则，按原生语义规范选择顺序，保留顺序会影响结果的屏。多选用结构化 indices（与普通 action_id 互斥）或增量选项加确认，避免全列组合，例如 30 选 5 已有 142506 种。 |
| 奖励/事件/休息 | cardOptions 来自 reward.list。extraOptions 仅列 ID，card.skip 查实际 Skip，card.take 只接受普通牌。引擎有其他奖励替代选项，当前无通用提交接口。taken、locked、enabled 与尝试条件各异；事件 proceed 走 Chosen，其他走同步器，部分路径再开 select/card。event.list 有选项 description，但直接返回 event + options，协议文档提到的事件正文没有回包。reward.skip 还可能同时放弃其余奖励。 | 奖励分组、普通卡与替代动作逐个对齐原生行为，跳过范围明确。适配器对未知替代或无动作的真实屏给诊断，Phase 1 明确支持的范围。事件/休息从当前选项列表一次发布，与后继选择作为独立决策点及父动作关联。 |
| 商店、宝箱、地图与切幕 | removal 由 shop.buy(index) 发起，MerchantCardRemovalEntry 等待 FromDeckForRemoval，实际移除后再扣费；取消应返回商店。钱够且 stocked 不能保证买药成功（容量/禁用）。ChestOpened 由反射按钮 _isEnabled 判定，treasure.open 直接触发 UI handler。map.list 首读会 RunManager.Proceed 打开地图，跨房 map.go 走 EnterMapCoordDebug 并自行处理 Unknown/Ancient，当前不能把 *.list 都当无副作用读。A10 第一 Boss 后另有第二 Boss 地图后继。 | 商店提交返回 accepted/selection_open/committed/canceled，购买/奖励售罄、容量、能否删除按引擎判断；宝箱需按真实结算完成，地图呈现调用显式化并追踪，行列坐标校验可达。 |
| 药水 | potion.list 只有槽、ID 和 targeted。RPC UsePotion 缺 Usage、PassesCustomUsabilityCheck、CanUseOrRemovePotions、IsPotionUseLocked 和排队标志等门禁。FruitJuice 为 AnyTime，某些药水（如 FoulPotion）受商店/战斗上下文约束，Automatic 药水原生 UI 不手动使用。药水 Self 目标由 EnqueueManualUse 补自身，AnyAlly 的 IsValidTarget 排除主人，且某些药水可开选牌。全槽会影响买/领药，需要合法 potion.drop。 | 药水动作与房间阶段正交。依引擎用途、当前房间、期内锁、目标、自定义条件、选择遮罩以及丢弃/容量规则产生可用集合。自动药水仅记录触发事件。 |

动作证据见 [SimRpc act/endturn](../ninefold/src/mods/ninefold.sim/SimRpc.cs#L557) · [CardModel 可用性与目标](../ninefold/src/Core/MegaCrit.Sts2.Core.Models/CardModel.cs#L3890) · [PlayerCombatState 资源](../ninefold/src/Core/MegaCrit.Sts2.Core.Entities.Players/PlayerCombatState.cs#L416) · [CardEnergyCost](../ninefold/src/Core/MegaCrit.Sts2.Core.Entities.Cards/CardEnergyCost.cs#L165) · [CombatState 目标池](../ninefold/src/Core/MegaCrit.Sts2.Core.Combat/CombatState.cs#L709) · [PlayCardAction](../ninefold/src/Core/MegaCrit.Sts2.Core.GameActions/PlayCardAction.cs#L138) · [MultiAttackIntent](../ninefold/src/Core/MegaCrit.Sts2.Core.MonsterMoves.Intents/MultiAttackIntent.cs#L30) · [SimFlows 选牌](../ninefold/src/mods/ninefold.sim/SimFlows.cs#L379) · [原生牌堆选择](../ninefold/src/Core/MegaCrit.Sts2.Core.Nodes.Screens.CardSelection/NCombatPileCardSelectScreen.cs#L381) · [奖励替代](../ninefold/src/Core/MegaCrit.Sts2.Core.Entities.CardRewardAlternatives/CardRewardAlternative.cs#L82) · [商店删牌](../ninefold/src/Core/MegaCrit.Sts2.Core.Entities.Merchant/MerchantCardRemovalEntry.cs#L294) · [购药](../ninefold/src/Core/MegaCrit.Sts2.Core.Entities.Merchant/MerchantPotionEntry.cs#L204) · [药水 UI 门禁](../ninefold/src/Core/MegaCrit.Sts2.Core.Nodes.Potions/NPotionPopup.cs#L558) · [PotionModel 目标与入队](../ninefold/src/Core/MegaCrit.Sts2.Core.Models/PotionModel.cs#L614) · [FruitJuice](../ninefold/src/Core/MegaCrit.Sts2.Core.Models.Potions/FruitJuice.cs#L85)

**提交协议。** 建议宿主在游戏主线程一次构建快照、阶段选项与合法动作，给出 run_id、decision_seq、observation_version、choice_scope。动作提交用 action_seq/幂等键、观测版本、动作引用和多选参数，执行前验证旧版本、阶段、选项身份及引擎规则。后端只持有一个写者，按回包区分 accepted、committed、canceled、rejected、failed 与 next_decision_ready。遇到一个动作打开子选择时允许在相同父动作下继续，结算事件明确父子关联，避免等待父动作完全结束造成死锁。动作执行器、切房、卡牌选择、奖励和商店异步结束各需确认点。客户端超时后按 action_seq 对账，确认未接受才可重提。应覆盖相同 observable 的合法 no-op、相同 ID 不同实例、迟到模型输出、断线重连和重复提交。

SimRpc.Pump 每帧能一次派完多个请求，Serve 的 30s timeout 不会撤掉已入队项；延迟回调还可能对生命周期已结束的 ManualResetEventSlim 调用 Set，且 item.reply 在 dispatch try/catch 外。确认超时语义、给每帧处理量上限、包长与队列上限，隔离回包生命周期，再加断线和超时的契约回归。当前文件中的 Wait 辅助实现含 Thread.Sleep 和嵌套 Pump，分发表当前没有使用它；新增 speed 或结算确认继续异步，不复用主线程阻塞等待。[SimRpc 服务线程](../ninefold/src/mods/ninefold.sim/SimRpc.cs#L148) · [Pump](../ninefold/src/mods/ninefold.sim/SimRpc.cs#L204) · [Wait](../ninefold/src/mods/ninefold.sim/SimRpc.cs#L480)

### 3.3 LLM 的观测预算、响应和失败语义（P1）

- **信息可见性先于裁剪。** SimState 给出有序 drawPile、整套主牌组、各战斗牌堆和当前状态。制定选手统一视界，默认抽牌堆给计数与可公开构成，只有规则公开牌序时才给该序列。RNG、内部快照等仅进入审计轨迹，算法、搜索和模型的正式赛统一公开视图，特权调试另设组别。状态签名、选手输入和 HUD 依据同一事实版本；HUD 展示可加词义但不要推断虚构数值。[SimState](../ninefold/src/mods/ninefold.sim/SimState.cs#L185)
- **按阶段构造紧凑观测。** 战斗优先回合、资源、手牌、目标、意图、效果与合法动作，重复牌/词条以 ID 引用并配短释义。地图给可达点和公开的前瞻，奖励/商店给本屏候选及构筑摘要，只有相关阶段提供全牌组。最近少量已结算事件用确定性摘要，模板、词典、实测 tokens 与截断策略版本化。可先以常规战斗约 2–4k 输入 token 设软预算，以代表性长局和大选择的 p50/p95 实测调整。优先裁历史与静态辞典，完整保存当前动作/约束；任何面向模型的动作子集应与赛事规则和比较口径同时公布。
- **预算是整步截止时间。** 连接、首 token、读空闲和总决策时限分开。基础输出为 schema 约束的动作引用和一句公开依据，provider 的 schema/流式模式按能力选择，最后完整校验版本和输出。流式片段可丢弃或节流，HUD 仅显示选手明确提供的可公开摘要，保留生成来源与是否已确认；运行不依赖 provider 提供私有推理内容。Token 缺报用 null，单独记录队列耗时、TTFT、总耗时和各次尝试，原始值与回放显示时间分开。错误分出 provider 超时/限流、解析失败、过期观测、游戏拒绝、宿主断线，有限重试共用剩余预算。Fallback 也要在当前动作窗口上校验，无合法动作时等待真实新状态或按赛事状态失败退出。模型彻底不可用且允许兜底时照常提交合法动作，赛事统计须显示兜底占比与配额。

## 4. 确定性重放与同种子赛事

### 4.1 P0-4 按完整决策与结算证明规则一致

固定版本和完整条件下有可复现基础。RunRngSet 保存 StringSeed 和派生数值，旧种子前缀走不同 hash，RunRngSet/PlayerRngSet 有可序列化的多流 RNG，Rng 提供种子和消耗计数。空白种子在 bootstrap 选择随机种子；RPC start 回显的是原始配置字符，SimState.seedInput 也是当前静态配置。必须留实际 RunState.Rng.StringSeed 与数值种子，赛制确定如何处理大小写、O/I、空白和旧前缀，统一验证后再交给实际 API。SimState 的 t 是采样 UTC，masterDeck 以 ID 排序，过渡态只返回标志，enemies/名字等有本地化信息。把全部 JSON 哈希会制造假阳性漂移，只对 (awaiting,floor,turn,hand_ids) 哈希则会漏掉实质差异。发行包 simrun.py 只跑首战附近，哈希动作与少量终局字段，遇拒绝时临时 endturn 未写入同等轨迹；--verify 是同模式重复跑脚本，无法支持跨模式全局回放承诺。[RunRngSet](../ninefold/src/Core/MegaCrit.Sts2.Core.Runs/RunRngSet.cs#L117) · [PlayerRngSet](../ninefold/src/Core/MegaCrit.Sts2.Core.Random/PlayerRngSet.cs#L60) · [Rng 序列化](../ninefold/src/Core/MegaCrit.Sts2.Core.Random/Rng.cs#L374) · [SeedHelper](../ninefold/src/Core/MegaCrit.Sts2.Core.Helpers/SeedHelper.cs#L17) · [SimState](../ninefold/src/mods/ninefold.sim/SimState.cs#L24) · [simrun.py](../ninefold/dist/ninefold/tools/simrun.py#L126)

**已复现跨模式奖励漂移。** 用同一份隔离设置模板、同一发行包、相同有效开局配置（FLOWTEST / IRONCLAD / act 0 / Monster / A0）同时启动 headless 与原生 Wayland GUI。Headless 走脚本的 --bootstrap，GUI 待菜单就绪后以 RPC start 进入。两端进入相同的 CUBEX_CONSTRUCT_NORMAL，并收到相同的 12 条战斗命令。每步等待两端可决策，并比较去除显示名和采样字段后的角色、战斗单位、四牌堆、资源、位置与进度，采样字段一直相等。首次奖励产生分歧：

| 观测 | Headless | GUI |
| --- | --- | --- |
| reward.list 的金币 | 16 | 18 |
| reward.take(index=1) 打开的选牌顺序 | SETUP_STRIKE、TREMBLE、BLOOD_WALL | BREAKTHROUGH、TREMBLE、SHRUG_IT_OFF |

战斗命令序列按回合分组为 act(0), act(0), act(0), endturn → act(2), act(3), endturn → act(0), act(3), endturn → act(1), act(1)，所有 act 的 target=0。若回放直接发 card.take(index=0)，会拿到不同牌。金币在客户端挑奖励前已经不同。金币常规由 PlayerRng.Rewards 的 Populate 生成，牌奖励也依赖该流和候选池。现有 RPC 无该流计数或局初解锁摘要，因此这组对照可定位到首场奖励的观察边界，尚无法断定最早差异、所属 RNG 流消耗的调用点，或启动路径与显示模式各自的影响。后续把启动方式和显示后端拆成 2×2，冻结预解锁模板，在建立 RunState、遭遇生成前后、奖励 GenerateWithoutOffering 前后记录探针，比较 RNG、奖池 ID 与调用次数。 [GoldReward](../ninefold/src/Core/MegaCrit.Sts2.Core.Rewards/GoldReward.cs#L146) · [RewardsSet](../ninefold/src/Core/MegaCrit.Sts2.Core.Rewards/RewardsSet.cs#L519) · [CardFactory](../ninefold/src/Core/MegaCrit.Sts2.Core.Factories/CardFactory.cs#L243)

| 漂移来源 | 对应防护 |
| --- | --- |
| 游戏二进制、Godot/.NET、PCK、Mod、Harmony 私有字段/签名、协议、内容表或 locale 版本改变；同一版本号可能重新打包 | 轨迹头记录 host/core/pack/mod 哈希、内容和协议版本、系统/架构、规则配置与 schema 版本。发行可回滚到原件；兼容转换是显式迁移并进行配对验收。 |
| bootstrap 与菜单参数不等价、角色/幕静默回退、随机 seed、模板/解锁和进度不同、参数临时变更、旧局残余 | 保存有效 seed/角色/幕序列/进阶/初始房间/运行模式/修饰器/解锁及进度模板摘要。启动流程一局一进程，首次决策前比对整个配置及初始 digest。 |
| 未显式记录的动作、fallback、自动结束、取消、药水、调试指令、GUI 鼠键、并发写者或 timeout 后重发 | 单写者和版本化幂等提交，日志覆盖实际提交与终态。竞技模式隔离本地输入与调试修改，发布轨迹拒绝混入未声明的控制来源。 |
| action ack 后仍有场景/任务未结算；GUI 与 headless 的加载、动态帧率、快进、挂起、GC、动画/焦点、模态、墙钟防抖与反射处理顺序不同 | 从引擎发 decision_ready 与 acknowledged/completed 事件，挂起/切房独立标记。冻结 FastMode 和 speed，限定屏生命周期。墙钟只用于诊断和截止时间。固定延时或两次相同快照可作过渡观察手段，无法证明已经结算。 |
| 状态指纹不含 RNG 各流、隐藏队列、即将生成的奖励、地图未知点、遭遇/事件消耗、历史、临时牌状态和玩家资源，或按不稳定枚举顺序序列化 | 宿主导出可长期稳定的规则摘要；保留顺序相关的队列和牌堆，集合按稳定键排序。RNG 记录流名、种子和 counter；必要时为规则数据补充稳定 ID 和引擎校验点，对缺项明确写下覆盖边界。 |
| 用 index 匹配同名牌、目标、奖励、牌包与商店条目，列表顺序跨模式或版本变化 | 录制原始索引、稳定实例/条目标识与语义、候选集摘要和有效目标。重放先验证映射，然后执行。默认分歧即停，避免把类似动作当作同一决策。 |
| 屏幕/任务或视觉 RNG 与规则流混用，GUI/Headless 音频、动作动画、资源预载与用户焦点造成表现差异 | 把规则重放和媒体重建各自验收；静态抽查存在 Rng.Chaotic 用于怪物皮肤、震屏等表现路径。对规则侧使用随机的 Hook、建图/掉落、遗物和特定卡效走范围测试，追踪两种模式下的 RNG 流消耗。录像可出现 VFX 差异，只在需要一致的规则/事件域计入哈希。 |

推荐从 trace header、decision、settlement、terminal 四类记录开始。可复用 CombatReplayWriter 的动作、恢复和玩家选择采集点以及 ChecksumTracker 的战斗校验，补齐房间、奖励和赛事终局域。 [CombatReplayWriter](../ninefold/src/Core/MegaCrit.Sts2.Core.Multiplayer.Replay/CombatReplayWriter.cs#L55) · [ChecksumTracker](../ninefold/src/Core/MegaCrit.Sts2.Core.Multiplayer.Game/ChecksumTracker.cs#L241)

每个决策存 observation/schema 版本、canonical pre_hash、候选集摘要、规范命令与语义身份、模型来源/耗时/usage/fallback、ack 和最终是否执行；记录 canonical post_hash、首个差异路径及运行结束快照。摘要覆盖位置与房间栈、回合/行动方、玩家和敌人/友方实例、资源、牌实例与升级/费用/附魔/异常、牌堆顺序、遗物计数/状态、药水槽、地图与当前可达点、当前事件/奖励/商店/选择、RNG 和终局计数。派生文本、时间戳、音画/VFX、进程号从规则摘要剔除。对行编码、空/缺省、浮点、字段顺序及稳定键规范化，保留诊断快照与可定位的差异证据。

验收矩阵至少包含固定构建和模板的 headless→headless 重放、headless→GUI 重放，各自覆盖死亡、胜利、A10 双 Boss、未知房间、复杂选择、药水与商店。对同一轨迹再用慢请求、瞬时回复和一次故障重连对照。原始错误动作与已接受未结算动作按日志语义处理。公开承诺限定为“已验证的版本、模板和用例集合中，逐决策和终局规则摘要完全一致”。跨模式一致性不能由同种子或一局首步相等推出。

### 4.2 P0-5 赛事初始条件、资源隔离和记分

- **公平开局。** 当前 Bootstrapper.SetupRun 会用 SaveManager.Instance.GenerateUnlockStateFromProgress 建玩家，并以 Settings.Act 替换默认章列表的第一幕，最后仍从 act index 0 开始；指定 act 字符串不代表从该幕序号开跑。SimBootstrapSettings 默认走 RoomType.Monster，Bootstrapper.EnterFirstRoom 将其带入调试房及指定遭遇，而 RoomType.Unassigned 分支走 RunManager.EnterAct(0)。比赛必须选择和验证实际的起点语义，推荐标准进幕路径；若保留固定调试首房，作为独立赛制字段并由快照验明。Bootstrapper 创建 RunState 和 GenerateRooms 有可能早于 Mod 泵的 UnlockAllProgress，故不能靠启动后自动解锁来证明首局池一致。制作预先解锁、教程和首次提示统一、无旧局/恢复记录的只读基准模板，每局拷贝并在加载/初始化后断言有效配置。赛事保证同一规则和初始随机流，模型选择不同路线后消耗哪条 RNG 流会不同，应按种子配对比较并报告分支差异。[Bootstrapper](../ninefold/src/Core/MegaCrit.Sts2.Core.Debug/Bootstrapper.cs#L94) · [SetupRun](../ninefold/src/Core/MegaCrit.Sts2.Core.Debug/Bootstrapper.cs#L479) · [RunManager.GenerateRooms](../ninefold/src/Core/MegaCrit.Sts2.Core.Runs/RunManager.cs#L4512) · [SimEntry 解锁](../ninefold/src/mods/ninefold.sim/SimEntry.cs#L146) · [SimNode 首帧](../ninefold/src/mods/ninefold.sim/SimRpc.cs#L685)
- **进程隔离。** 每进程使用唯一 loopback 端口与私有 XDG_DATA_HOME，启动清单给出日志/轨迹独立路径，同时隔离会写入的 XDG_CACHE_HOME、XDG_CONFIG_HOME 或发行包相关路径。启动器核对 info.pid、protocol 和预期进程，分配冲突有界重试。若用 bind(0)，服务端必须回报 listener 的实际端口，当前 SimRpc.Port 直接赋请求参数。现有 simrun.py 和 watch.py 先临时 bind 再释放选号，且硬编码共享 userdata；默认两个 shell 脚本亦指向共享目录，可能造成存档、进度、模板和缓存互相覆盖。竞赛调度应管理一个端口租约，启动超时按 PID 停止，确认 quit→退出和子进程清理，GUI 音频分流及 batch 工作进程分别配置。意外终止留下可追溯的运行状态和末尾记录。[SimRpc 监听](../ninefold/src/mods/ninefold.sim/SimRpc.cs#L45) · [simrun.py 启动](../ninefold/dist/ninefold/tools/simrun.py#L28) · [watch.py](../ninefold/dist/ninefold/tools/watch.py#L81) · [Makefile 隔离范例](../ninefold/Makefile#L33)
- **资源基线。** Headless 首战结算点一次实测 VmRSS=940420 kB、Pss=914321 kB（约 893 MiB）、58 线程。现场 nproc=32，MemTotal 约 15.3 GiB，采样时 MemAvailable 约 6.6 GiB。仅是单进程一个时点，没有测峰值、CPU 吞吐或持续并发；场景仍预载角色资源，启动 I/O、Godot worker pool 与 .NET GC 可导致并发峰值。建议从 1→2→4 逐级测冷启、常态、晚期/终局与失败重启的 RSS/PSS 峰值、CPU、IO、上下文切换、每局耗时 p50/p95 和错误率。保留录屏桌面和系统余量，以限量队列、启动错峰、进程/局超时与负载监控定上限。引擎墙钟调速与 RPC 轮询频率要记入测量条件。
- **记分与失败口径。** 固定 seed×角色×进阶配对样本、每个 seed 的重复数和参赛版本，预先定义对宕机、限流、弃局、终止和 fallback 的处理。主排名使用确认的 victory/total_floor/boss_count，明确 floor 含到达但未完成的房间；终局 HP 在胜利后强制杀玩家之前采集，或定义末个完成房的分子与分母。固定 hp_ratio 与 gold 的次序、跨种子汇总方法、缺赛记法、最终同分规则。latency 独立展示，符合文档“效率参考”。记录 seed 级配对结果、覆盖率、兜底比例和模型正式耗时，使排名能由 tournament_report 重算。Phase 1 先用固定两种策略的技术对照，Phase 3 验证正式赛制和榜单。

## 5. 修订顺序与冻结验收

| 优先级 | 修订内容 | Phase 1 冻结或后续里程碑证据 |
| --- | --- | --- |
| **P0-1** | §3、§6、§8 写明 GUI 私有存档、启动 owner、菜单模态治理、niri 浮动/采集规则与窗口稳定 readback | 用发行包核验原生 Wayland、启动前后场景和 PID、1472×828 逻辑与实际内容像素；首次提示和已准备模板都验证，跑 GUI 战斗、奖励、长选牌、商店、箱子、切幕、死亡/胜利。 |
| **P0-2** | §3、§4、§7 定义协议版本、决策窗口、原子观测、引擎合法动作、多选载荷和幂等动作结算 | 固定 JSON schema/错误码、支持阶段和公开视界；X/0 能量、星辉、目标过滤、选择 0/重复/卡包、取消删牌、药水跨阶段/槽满及 ACK 超时重试回归。 |
| **P0-3** | §3、§5 修订终局字段、死亡/胜利/弃局事件和 A10 路径 | A10 第一个 Boss 后仍可去第二 Boss，战败不记未击败的 Boss；完整胜利、弃局、掉线各保留终局或执行失败快照；排名用实际进阶与 floor。 |
| **P0-4** | §5、§8 改为固定构建和镜像模板下的逐决策一致性门禁，制定 digest、漂移报告、输入与动作回放规则 | headless→headless、headless→GUI 用同一批具名轨迹，逐项校验 options、pre/post、结局与 Boss 计数。人工注入过期动作或篡改候选，重放须停在第一分歧。 |
| **P0-5** | §3、§5、§7 明确一进程一局、端口、userdata、初始化、标准首房与参赛公平控制 | 两进程并行核验样本、有效配置与不同 PID/端口/目录，无共享存档或意外登录，先定义起点、模板摘要、fallback/故障记分，再测吞吐和胜负。 |
| **P1** | 录制时钟、声音分轨与 alpha 链路，中文变量渲染，LLM 调用预算与 fallback，倍速和暂停分期 | Phase 1 用 1.0x 规则速度，模型适配先测契约，再按阶段做指定的真实模型短局。Phase 2 做 ≥60 秒原生比例可读性采样；正式管线按制作规范先过 2 分钟样片并测漂移。 |
| **P2** | 自动化 OBS/离线产物复用、WS 断线恢复与展示事件压缩、跨构建差异定位工具和搜索分支能力 | 用同一 trace/timeline 重建 HUD。搜索若需要克隆或回滚局面，另定义快照导入或独立分支运行验证，现有 RPC 无可任意拷贝/回滚的接口。 |

冻结时逐项签字的决定为：**版本域与赛事起点**（含模板与 seed）、**宿主生命周期**（启动、首个决策、重开或退出）、**当前观测与动作 schema**（包含合法目标、多选、药水、公开信息）、**提交与恢复语义**（ack、完成、幂等、异步子选择）、**终局与评分口径**、**规则摘要和重放矩阵**、**GUI 采集验收及测试种子的覆盖范围**。以上决定先于 Phase 1 接口冻结，录制视觉定稿与满载并发数据在相应阶段补齐。

## 6. 验证记录与覆盖边界

现场检查使用指定架构及制作规范、五个 Mod 源文件、发行启动脚本、原生 Run/节点/动作实现、真实 zhs JSON、发行工具和本地 OBS/niri 状态。涉及启动的检查以只读挂载保护原工程，使用独立临时存档、独立回环端口和隔离外网，未对发行源码或资料做构建、安装或更新。GUI 用原生 --display-driver wayland、Dummy 音频；窗口观察用 Godot 日志和 niri IPC。

- **发行默认窗口启动。** 原生 Wayland，--windowed --resolution 1472x828 对默认模板仍触发游戏全屏。用隔离模板设为窗口化时，平铺配置实际为 918×982。对该测试窗口用 niri 设浮动和宽高，初次读回仍 918×982，首步结算时窗口稳定为 1472×828 逻辑尺寸。PipeWire 捕获的像素和音频队列留待验证。
- **无 --bootstrap 的 GUI 开局与同种子首步。** 首次短窗探测收到 started，但等待窗口内未见可操作首战；后续用已处理 EA 提示的隔离模板，在菜单加载完成后发 start，顺利经过 booting→moving→战斗。此对照同时改变了等待时机和模板标志，不能仅凭结果归因于 EA 模态。以 AUDIT-20261206 / IRONCLAD / act 0 / Monster / A0 对照 GUI RPC 与 headless bootstrap，两者派生 seed=15319812785165528873、首战对手方柱构装体、起手顺序及能量一致。均用第一张打击将敌方 HP 从 65 降到 59，能量 3 降到 2；仅采样首步的观测字段。
- **Headless 现有 smoke 通过。** 隔离运行 make -C ninefold test TEST_PORT=23594，首战结算、金币、卡牌奖励、跳过剩余奖励、地图列举/进入第 2 层与 quit 通过。make test 默认只执行 flowtest.py 的 combat 和 quit 模式。独立短窗探测有一次未在时限内就绪、一次终止前出现资源释放告警。稳定探测与 smoke 的覆盖范围均止于进入第 2 层。
- **GUI 现有 smoke 通过。** 用隔离 GUI 进程且不带 --bootstrap，在菜单加载完成后 RPC start(FLOWTEST)，复用 flowtest.py 的 combat 模式，首战、领奖、选牌和进入第 2 层均完成，进程正常退出。两次独立 smoke 中，GUI 金币奖励 18、首牌 BREAKTHROUGH，headless 分别为 16、SETUP_STRIKE。两者同 seed 且首战后 HP 均为 66，但初始模板设置和启动顺序有差异，且 smoke 由当时的快照在线选动作。随后以同一模板、同一动作的受控对照重现差异，详见 §4.1。
- **剩余验证。** 未跑 GUI 整局、A10 双 Boss、终局三分支、多进程持续压测、真实 LLM API、OBS 实录或离线成片。动作边界和运行时漂移表由源码给出已确认契约缺口及待证明的路径；最终门禁按 §5 执行。
