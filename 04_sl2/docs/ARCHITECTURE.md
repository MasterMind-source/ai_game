# 04_sl2（九重回响 / 杀戮尖塔 2 AI 爬塔竞技场）· 技术架构方案（v1.0 · 冻结基准）

> **修订说明（v0.2 → v1.0）**：完整吸收两轮 Codex 代码级评审报告（`codex/plan_review_report.md`、`codex/plan_review_report_v2.md`），定稿双平台隔离边界、三件套只读基准模板、单一全屏控制权与游戏内返回热键、受控倍速白名单与生效边界；Protocol 0.4 精确契约已拆分至唯一事实源 [`docs/PROTOCOL_0_4.md`](./PROTOCOL_0_4.md)，实施进度与门禁见 [`PROJECT_PLAN.md`](../PROJECT_PLAN.md)。

---

## 1. 总体架构与双模式布局（方案 A · 可折叠 HUD）

### 1.1 系统三层解耦
采用 **原生等比游戏画面 + 独立 Web HUD**（零魔改游戏内部 UI，避免破坏 Godot `NOverlayStack` / 卡牌拖拽 / Tooltip 坐标系）：

1. **引擎与宿主 Mod 层（`ninefold.sim`，跨平台纯托管 .NET 9 DLL）**
   - 运行在 Linux 独立发行包（`ninefold/`）或 Windows 侧 STS2 安装目录的 `mods/ninefold.sim/` 下；
   - 负责主线程原子观测快照、引擎侧合法动作生成、幂等动作提交与结算确认、倍速控制、终局与 A10 双 Boss 状态上报。
2. **AI 编排、窗口控制与赛事后端（`backend/`，Python 3.12 + FastAPI + WebSocket）**
   - 跨平台进程与隔离沙箱管理（Linux / Windows 适配器）；
   - 跨平台窗口几何与全屏切换控制（`WindowController`）；
   - 统一 `Agent` 调度（启发式/搜索算法、实时 LLM、确定性轨迹重放）；
   - 同种子锦标赛管理与轻量时间线落盘。
3. **Web HUD 与控制台前端（`frontend/`，React 19 + Vite 6 + Tailwind）**
   - 深色高可读主题（复用 `03_xiangq` 配色体系，无 emoji）；
   - 支持 **分屏观战模式** 与 **全屏沉浸模式** 一键切换。

### 1.2 两种视图模式与一键全屏切换

```text
[分屏观战模式 layout_mode="split"（1920×1080 基准）]
┌─────────────────────────────────────────────┬────────────────────────┐
│                                             │   右侧栏 (448×1080)     │
│        原生游戏窗口 (1472×828, 16:9)         │  1. 选手名牌/角色/进阶  │
│        (等比不变形，游戏 UI 零修改)          │  2. 倍速/暂停/全屏按钮  │
│                                             │  3. 同种子赛事爬塔榜    │
├─────────────────────────────────────────────┤  4. 实时思考流 Thinking │
│           底部栏 (1472×252)                  │                        │
│  • 左：模型调用记录 (延迟/Token/动作/状态)   │                        │
│  • 右：构筑变动条 (新增/升级/删牌/遗物)      │                        │
│  • 下沿预留后期字幕落位区（允许适度叠底栏）   │                        │
└─────────────────────────────────────────────┴────────────────────────┘

[全屏沉浸模式 layout_mode="fullscreen"]
┌──────────────────────────────────────────────────────────────────────┐
│                                                                      │
│                   原生游戏窗口全屏 (1920×1080 / 显示器全屏)            │
│                 (右侧与底部数据栏全部收回，纯粹观看对局)               │
│                                                        [展开面板 (F)] │
└──────────────────────────────────────────────────────────────────────┘
```

- **切换机制与单一控制权（解决全屏焦点遮挡）**：
  - **进入全屏**：浏览器聚焦时按 `F` 或点击按钮触发 `POST /api/ui/layout {"mode":"fullscreen"}`；
  - **退出全屏（关键闭环）**：单屏进入全屏后 Godot 窗口位于最前会遮挡浏览器并拿走焦点，网页 `F` 与 DOM 按钮可能无法触发。因此由 `ninefold.sim` 常驻根节点 `SimNode` 监听可配置的返回热键（过滤按键回响、文本输入与冲突绑定），登记带序号的 `layout.request("split")` 事件交由后端处理；同时支持平台系统/合成器修饰热键作为兜底入口；
  - **单一布局控制器**：所有来自网页、游戏热键或系统热键的切换均由后端单一控制器串行处理——先通过 Mod `window.mode` 请求 Godot 全屏/窗口化，再由平台适配器（Linux `NiriWindowAdapter` 按 `pid/app_id/id` 定位并校验，Windows `Win32WindowAdapter` 按 `EnumWindows` + `GetWindowThreadProcessId` 换算客户区与 DPI）完成定位并读回稳定几何状态，确认后再广播 `layout_changed` 展开或收回 HUD；
  - 竞技观战模式下统一收敛 `ApplyDisplaySettings` 与 Windows `Alt+Enter` 冲突入口，防止窗口状态与 HUD 失步。
- **字幕预留**：本期不引入复杂 OBS/alpha 离线合成流水线；底部栏布局预留常规下沿落位区，允许后期压制无黑底字幕时适度覆盖底栏边缘。

---

## 2. Linux 与 Windows 双平台兼容设计

| 维度 | Linux（当前开发机：Wayland / niri） | Windows（目标运行环境） | 抽象层设计 |
| :--- | :--- | :--- | :--- |
| **宿主 Mod (`ninefold.sim.dll`)** | .NET 9 纯托管 DLL | **同一份 DLL 直接复用**（无平台原生依赖） | `Ninefold.Sim.csproj` 保持纯托管 C# |
| **游戏运行时** | `ninefold/dist/ninefold/ninefold` + `ninefold.npk` | Windows 版 STS2 安装目录（硬链接或挂载 `mods/ninefold.sim/`） | `PlatformProfile` 配置可执行路径与参数 |
| **启动脚本** | `run-isolated.sh` / `run-headless.sh` | `run-isolated.ps1` / `run-headless.ps1` | 后端 Python `ProcessLauncher` 直接拼参启动，不强依赖 shell |
| **存档与缓存隔离** | 独立目录注入 `XDG_DATA_HOME` / `XDG_CACHE_HOME` / `XDG_CONFIG_HOME`（直启引擎，不走覆写路径的 `run.sh`） | 优先注入子进程专用 `APPDATA` 重定向 Godot `user://`（辅以 `LOCALAPPDATA` 隔离缓存），配合 `--force-steam off` 关闭 Steam 云存档，并经双进程 A/B 实写验收 | `SandboxDirManager` 按 `sys.platform` 分派环境变量 |
| **窗口尺寸与全屏控制** | `NiriWindowAdapter`（`niri msg` 浮动 + 尺寸/全屏切换） | `Win32WindowAdapter`（`SetWindowPos` + 无边框/全屏切换） | `WindowController` 统一接口，找不到窗口管理器时优雅降级为提示手动调整 |
| **后端 & 前端** | Python 3.12 (`uv`) + Node/pnpm | Python 3.12 (`uv`) + Node/pnpm | 全程使用 `pathlib.Path`、UTF-8、`127.0.0.1` 回环 TCP |

> **关键约束**：`ninefold.sim` 侧不写死 Linux 路径或 `/` 分隔符；Python 后端所有子进程启动统一走 `subprocess.Popen(list_args)`，不依赖 bash 特性。

---

## 3. 游戏宿主层（`ninefold.sim` · Protocol 0.4）精确改造清单

针对首轮评审指出的 5 项 P0，将宿主协议从 `0.3` 升级为 **`0.4`**（保留旧命令兼容或显式版本号协商）：

### 3.1 P0-1：进程生命周期、开局唯一所有者与窗口治理
- **一进程一局（Phase 1 冻结）**：明确单进程只跑一局，消除 `SimFlows` 跨局静态残留（`_mapOpened`、`_lastProceed`、屏幕引用等）；重开新局由后端回收旧进程并拉起新隔离进程。
- **唯一开局所有者与三件套只读基准模板**：
  - 每次启动显式指定唯一开局模式（`bootstrap` 或 `rpc`），启动器强制清除继承的 `NINEFOLD_AUTOSTART` 环境变量；
  - `bootstrap` 模式（Headless 批量与标准直启）：进程自启动开局，**禁止**后端再发 `start`；
  - `rpc` 模式（GUI 菜单接入）：后端等待 `hostPhase == "menu_ready"`（菜单已挂载、初始化完成、无阻断模态、Mod 已激活）后发且仅发一次 `start`；主线程原子占位 `starting`，重复或超时重试返回同一开局结果；
  - 启动前从只读基准模板 `userdata.template/` 拷贝三类存档到隔离目录：
    1. `settings.save`：`fullscreen = false`、`window_size = 1472×828`、`limit_fps_in_background = false`、`seen_ea_disclaimer = true`（及已初始化的 `ModSettings` 防止弹 Mod 确认）；
    2. profile `prefs.save`：`fast_mode = "fast"`、`mute_in_background = false`；
    3. profile `progress.save`：预先完成 66 Epochs / 6 角色 A10 / 全图鉴解锁、`enable_ftues = false`、无残留旧局；赛事与重放启动时设 `NINEFOLD_UNLOCK_ALL=0`，确保首局牌池 100% 由模板决定而非首帧异步改写。
- **明确生命周期状态**：`state` / `observe` 暴露 `hostPhase`（`booting` / `menu_ready` / `starting` / `in_run` / `ended` / `start_failed`），详细字段与状态迁移见 [`PROTOCOL_0_4.md`](./PROTOCOL_0_4.md)。

### 3.2 P0-2：引擎侧原子观测、合法动作枚举与幂等结算协议
- **主线程原子观测（`observe` 命令）**：单次 RPC 在主线程同一帧返回完整观测包：
  - `runId`、`decisionSeq`（单调递增）、`observationVersion`（每次状态实质变化递增）、`awaiting`、`canAct`、`canEndTurn`（真正可提交结束回合，修复原 `IsPlayerReadyToEndTurn` 语义反转）与 `readyToEndTurn`；
  - `legalActions[]`：由引擎直接基于原生规则生成，每项包含稳定语义句柄（而非脆弱裸下标）：
    - **出牌**：仅包含 `card.CanPlay()` 为真的牌（兼容 X 费、0 费、星辉与 Hook 修正，**移除** `SimRpc.PlayCard` 中与 `CanPlay()` 冲突的手动 `cost > energy` 拦截）；敌方目标池严格取 `HittableEnemies` 并给出独立 `targetIndex` 与实例句柄；友方目标池严格取 `Allies` 存活可命中单位；攻击伤害字段显式区分 `totalDamage` 与 `repeats`（注明 `totalDamage` 已含多段，前端与后端禁止二次相乘）。
    - **药水**：与房间阶段正交输出，严格校验原生 `Usage`（战斗内 / `AnyTime` 战斗外 / 排除 `Automatic`）、`PassesCustomUsabilityCheck`、`CanUseOrRemovePotions`、`IsPotionUseLocked`、有效目标（含 `AnyAlly` 排除自身约束），同时在槽满或需要腾位时暴露合法 `potion.drop`。
    - **选牌/手牌/卡包（`select`）**：不展开组合爆炸（避免 30 选 5 产生 142,506 项），而是返回 `selectionScope`（`screen`, `min`, `max`, `ordered`, `cancelable`, `allowEmpty`, `candidates[]`），提交时使用结构化 `indices: int[]`（宿主严格校验越界、**拒绝重复下标**、校验原生 `min..max` 含 `NCombatPileCardSelectScreen` 真实约束）。
    - **奖励/商店/事件/休息/宝箱/地图**：统一对齐原生状态，如奖励替代选项（`CardRewardAlternative` 通用提交而不限于 `Skip`）、商店购药容量检查与删牌后进入子选择的父子关联、`map.list` 改为**无副作用纯读**（地图打开由显式状态推进完成，不再在首次 `list` 里偷偷 `Proceed()`）。
- **版本化幂等提交与结算确认（`submit` 命令）**：
  - 请求携带 `{ "cmd": "submit", "actionSeq": 12, "observationVersion": 45, "action": { ... } }`；
  - 宿主校验 `observationVersion` 一致性与幂等键 `actionSeq`（重复提交返回上次结果，不重复入队）；
  - 返回明确生命周期状态：`accepted`（已入队）→ 宿主异步跟踪执行器/切房/选牌屏完成后推进 `observationVersion` 并上报 `lastActionResult`（`committed` / `canceled` / `selection_opened` / `rejected` / `failed`）；
  - 修复 `SimRpc.Serve` 30s 超时后延迟回调写已释放 `ManualResetEventSlim` 的潜在异常，移除死代码 `Wait()`，对每帧 `Pump()` 设单帧最大派发数上限。

### 3.3 P0-3：终局判定、进阶字段与 A10 双 Boss 修复
- **真实字段采集（`SimState`）**：
  - `ascension`：直接读取 `RunState.AscensionLevel`（不读静态配置）；
  - `outcome`：通过 Harmony Hook 拦截 `RunManager.OnEnded(bool isVictory)`，在首次触发时锁定终局快照（`victory` / `defeat`，且在真胜利路径 `GuaranteeKillAllPlayers` 执行**之前**采集最终 HP 与牌组快照）；
  - 显式弃局（`run.abandon`）先标记 `outcome = "abandoned"` 并保存终局快照再清理；
  - `bossesDefeated` & `defeatedBossIds[]`：监听 `CombatManager.CombatWon(CombatRoom)` 且 `RoomType == RoomType.Boss`，按 `(runId, actIndex, mapCoord)` 去重计数，战败绝不误记。
- **修复 A10 双 Boss 推进缺口（`SimFlows`）**：
  - 参照原生 `NRewardsScreen.OnProceedButtonPressed`：在末幕第一 Boss 击杀后，若地图存在未击杀的 `SecondBossMapPoint`，`awaiting` 返回 `"map"`（允许 `map.go` 前往第二 Boss），而非直接返回 `"act"` 跳过第二 Boss 进入胜利事件；
  - 仅在真正需要切幕或最终 Boss 击杀后才返回 `"act"` 并允许 `act.proceed`；
  - 用切幕事务状态标志替换现有 `2 秒 DateTime.UtcNow` 防抖，彻底消除倍速下的竞态。

### 3.4 必须支持的倍速与暂停机制（分档受控实现）
- **双层倍速方案**：
  1. **原生 FastMode（默认开启）**：在只读基准模板的 profile `prefs.save` 中设置 `fast_mode = "fast"`（首版仅使用 `normal` / `fast`），安全加速动画且不扭曲引擎时钟与音频。
  2. **受控 `speed.set` RPC（`Engine.TimeScale`）**：
     - 白名单档位：`1.0`（默认）、`1.5`（观战推荐）、`2.0`（快进）；`2.5` 保留为候选档位，需完成双平台规则哈希与真实音频驱动回归后再开放；
     - **安全红线**：主线程与 `submit` 串行处理，仅在当前动作、已排队动作、挂起子选择与切房/切幕事务全部结算后的普通 `decision_ready` 边界生效并读回实际 `Engine.TimeScale`；忙时返回明确的待生效或拒绝原因；新局/结束/异常恢复自动复位 `1.0`；受控模式下屏蔽直接改 `TimeScale` 的原生调试入口；
     - 后端所有超时与防抖全部使用单调墙钟；首版维持 FMOD 原音播放速率，GUI 实测 SFX/BGM 无异常叠加后再默认启用加速档。
- **暂停机制（`pause` / `resume`）**：
  - 定义为「决策边界暂停」：后端停止向引擎提交下一条动作，允许当前已入队动作自然结算到下一个 `decision_ready` 点，引擎本身与 RPC 泵保持活跃（不冻结 Godot 主循环），随时可恢复或切换全屏。

---

## 4. 本地化渲染与 AI 决策契约

### 4.1 中文语义渲染（引擎渲染为主，静态字典为辅）
针对首轮评审发现的 `cards.json` / `relics.json` 嵌套占位符（如 `{Damage:diff()}`、`{IfUpgraded:show:所有牌|一张牌}`、`choose/cond`）问题：
- **主路径（引擎侧导出）**：在 `SimState` / `observe` 中，对当前手牌、奖励候选、商店条目、事件选项与当前怪物招式，直接调用引擎原生 `CardModel.GetDescriptionForPile(...)` / `LocString.GetFormattedText()` 导出**已代入动态数值与升级分支的纯文本**（剥离已知 BBCode 颜色/图标标签，将能量/星辉图标转为 `[能量]` / `[星辉]` 语义文本）；
- **辅助路径（Python 静态字典）**：加载 `localization/zhs/*.json` 用于牌名/遗物名/能力名/怪物名查表与离线回放补全；静态降级解析器支持嵌套花括号，未解析变量保留显式占位提示而非粗暴删空。

### 4.2 统一公开视界与 LLM 预算控制
- **公平公开视界**：算法与 LLM 统一只接收对玩家公开的信息（抽牌堆默认仅给计数与无序构成，仅在规则公开牌序时给顺序；隐藏 RNG/内部哈希仅写入审计轨迹）。
- **按阶段紧凑序列化**：战斗阶段优先输出回合、资源、手牌（含引擎渲染的准确数值文本）、可命中敌人意图、双方能力与 `legalActions`；非战斗阶段仅在需要构筑决策时附带精简主牌组统计，将常规单步输入控制在约 `2k–4k` tokens。
- **整步截止时间与容错**：
  - 区分连接超时、首 token 超时与整步总时限；
  - 输出结构化 JSON：`{ action_id | indices, thinking, summary }`；
  - 非法/越界输出在剩余预算内最多重试 2 次；仍失败且赛制允许兜底时，回退至当前动作窗口校验过的 `HeuristicAgent` 并显式记录 `fallback_used = true`（赛事战报必须单列 `fallback_rate`）。

---

## 5. 确定性重放（P0-4）与同种子锦标赛（P0-5）

### 5.1 优先定位并闭环「Headless vs GUI 首战奖励漂移」
首轮评审已实测复现：同种子 `FLOWTEST` + 同 12 条战斗指令，Headless 奖励金币 `16`（首牌 `SETUP_STRIKE`），GUI 奖励金币 `18`（首牌 `BREAKTHROUGH`）。
- **Phase 1 第一个前置实验（必须先做）**：
  - 拆解为 2×2 对照矩阵：`{Headless, GUI} × {--bootstrap 启动, 菜单 RPC start}`，使用**同一份预先解锁完毕的只读模板**；
  - 在 `RunState` 创建后、首战生成后、奖励生成前各打印 `RunRngSet` / `PlayerRngSet` 各流种子与 counter 以及 `UnlockState` 摘要，精确定位最早分歧点并修复，确保同一配置下 Headless 与 GUI 规则结果完全一致。

### 5.2 四类轨迹记录与严格重放校验
- 轨迹文件 `data/traces/<run_id>.jsonl` 包含四类事件：`trace_header`（二进制/Mod/模板哈希、有效配置）、`decision`（`observationVersion`、候选集摘要、`canonical_pre_hash`、动作语义句柄、模型耗时/tokens/thinking）、`settlement`（`canonical_post_hash`、执行结果、RNG counter）、`terminal`（终局快照与 `outcome`）。
- 重放器 `ReplayAgent` 逐步校验**候选集语义身份 + `pre_hash` + `post_hash`**，出现首个分歧立即停止并输出 diff 报告，绝不静默拿错牌。
- 公开承诺限定为：**在固定构建、固定预解锁模板、已验证用例集合与 `1.0x`（及通过回归的倍速档位）下，逐决策与终局规则摘要完全一致。**

### 5.3 赛事公平与进程资源隔离
- **统一标准起点**：赛事默认采用标准进幕路径（`RoomType.Unassigned` → `EnterAct(0)`），不再默认跳进调试首房；所有选手从同一只读预解锁模板拷贝私有 `userdata`、`cache`、`config` 与独立端口租约（`SimRpc` 回报实际绑定端口与 `pid`）。
- **受控并发**：基于本机实测单进程约 `893 MiB` RSS/PSS（可用内存约 `6.6 GiB`），默认并发上限设为 `2`（后续按 `1 → 2 → 4` 压测曲线动态调优），每个进程带硬超时与退出清理。
- **记分口径**：主排名 `victory (cleared) > total_floor > bosses_defeated > terminal_hp_ratio > gold`（其中 `terminal_hp_ratio` 采集于胜利强制杀玩家之前）；明确区分宕机/超时的执行失败与正常战败；延迟与 Token 仅作效率参考指标单列。

---

## 6. 前后端接口契约（FastAPI + WebSocket）

- **REST API（`http://127.0.0.1:8000`）**：
  - `GET /api/health`：后端、平台类型（`linux`/`windows`）、当前进程与窗口适配器状态
  - `POST /api/runs`：创建并启动单局（`mode: headless|live|replay`、`seed`、`character`、`ascension`、`agent_config`、`speed`）
  - `POST /api/runs/{id}/control`：`pause` / `resume` / `speed`（`1.0 | 1.5 | 2.0 | 2.5`）/ `abort`
  - `POST /api/ui/layout`：`{"mode": "split" | "fullscreen"}`（联动 Web HUD 折叠与 `WindowController` 窗口切换）
  - `POST /api/tournaments` & `GET /api/tournaments/{id}`：创建并查询同种子锦标赛进度、排行榜与 `tournament_report.json`
- **WebSocket（`/ws/hud`）**：
  - 广播事件：`layout_changed`、`run_meta`、`state_snapshot`、`thinking_delta`、`decision_committed`、`call_log_append`、`deck_relic_diff`、`leaderboard_update`、`run_finished`、`drift_alert`

---

## 7. 分阶段实施路线与验收门禁

| 阶段 | 核心交付 | 验收门禁 |
| :--- | :--- | :--- |
| **Phase 0.5（前置止血）** | 定位并解决 Headless vs GUI 首战奖励漂移；制作只读预解锁 `userdata.template`（Linux/Windows 通用结构） | 2×2 对照定位根因；同模板同种子 `FLOWTEST` 下 Headless 与 GUI 首战及奖励金币/牌序 100% 一致 |
| **Phase 1（宿主 0.4 + Python 引擎闭环）** | 升级 `ninefold.sim` 到 Protocol 0.4（`observe`/`submit`/幂等结算/原生中文描述/终局与 A10 双 Boss/`speed.set`）；实现 Python 跨平台 `ProcessLauncher` + `SandboxDirManager` + `HeuristicAgent` + `LLMAgent` + `ReplayAgent` | ① A10 双 Boss、死亡、胜利、弃局四条终局路径实测通过；② `1.0x`/`1.5x`/`2.0x` 倍速回归无竞态；③ Headless→Headless 与 Headless→GUI 重放逐决策摘要一致；④ 两进程并发隔离无串档 |
| **Phase 2（可折叠 Web HUD + 全屏联动）** | FastAPI + WS；React `/hud`（右侧思考流/爬塔榜/倍速暂停 + 底部调用记录/构筑变动）与 `/lobby`；`NiriWindowAdapter` 与 `Win32WindowAdapter` | ① 分屏模式下 `1472×828` 与 HUD 对齐正常；② 按 `F`/点按钮可在分屏与全屏观看间流畅切换；③ 实时 LLM 与离线重放均可驱动 HUD 同步展示 |
| **Phase 3（同种子锦标赛 + 轻量时间线）** | 同种子多模型并发调度器、`tournament_report.json`、轻量 `recording_timeline.json` 事件打点（供后续接视频管线） | 至少 2 个策略/模型完成同种子对比爬塔并输出完整可复算战报 |
