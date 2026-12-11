# 04_sl2 · 界面重置技术方案（v1.0 · 冻结基准）：游戏内原生可折叠 HUD 与人机协同

> **修订说明（v0.1 → v1.0）**：完整吸收代码级评审报告 [`codex/ui_pivot_review_report.md`](../codex/ui_pivot_review_report.md) 全部 4 项最小冻结清单：冻结 `CanvasLayer.Layer = 2`、逐控件 `MouseFilter` 与拖牌手势穿透、默认热键改用 `F8`、包内 `zhs` 字体加载、宿主 `CleanUp` 生命周期与活体 Run 校验（根治 `#21 no run`）、`allowHumanTakeover` 独立授权与 `SimHost` 写入所有权状态机、以及 `hud.push` 入队前合并 + `hud.control` 带确认队列。本文档自 v1.0 起作为界面重置实施的唯一基准。

---

## 1. 重置目标与已有资产复用边界

- **唯一观战与交互主界面**：单原生 60fps 游戏窗口（Linux / Windows 同 DLL），零画面推流编码、零双窗拼窗错位、零焦点争夺；
- **游戏内原生可折叠 HUD（`ninefold.sim` · 纯托管 C#）**：在顶层 `CanvasLayer (Layer = 2)` 绘制深色半透明观战面板，按 `F8`（或点 `[收起]`）1 帧切到 100% 纯净游戏画面；
- **人机协同**：普通单人 live 局显式开启 `allowHumanTakeover` 后，可在游戏内一键 `[人工接管]` 直接原汁原味操作游戏，完成后一键 `[交还 AI]`；竞技/重放局默认锁定禁止人工规则输入；
- **资产复用**：Phase 0.5 基准模板、Phase 1 Protocol 0.4 与 `backend/sl2_arena/`、FastAPI `/lobby` 发射台与 Phase 3 锦标赛接口全部保留复用；原 `WindowController`（niri/Win32 分屏拼窗）与 `/hud` 降级为可选辅助模块。

---

## 2. 游戏内原生 HUD 冻结规格（`SimHudOverlay.cs`）

### 2.1 层级、挂载与零坐标系破坏
- **挂载**：挂在常驻根节点 `SimNode`（`SceneTree.Root`，`ProcessMode = Always`）下，跨场景全程存活；
- **零视口破坏**：绝不修改/缩放 `NGame` 或根 `Viewport` 尺寸，原生卡牌拖拽、Tooltip（`NHoverTipSet`）与 `NOverlayStack` 坐标系 100% 保持原样；
- **`CanvasLayer.Layer = 2`**：普通游戏画布 / `NOverlayStack` / `NHoverTipSet` / 转场为 Layer 0，调试 VFX 为 Layer 1，`NDevConsole` 为 Layer 10，故 Layer 2 严格夹在游戏 UI 与控制台之间；
- **顶层原生状态让位**：当 `NDevConsole.IsConsoleVisible`、原生模态或转场激活时，HUD 隐藏或禁用交互；地图/原生选牌打开时保持非阻塞布局或允许一键收起。

### 2.2 逐控件 `MouseFilter` 与拖牌/选目标穿透
- 全屏根 `Control`、侧栏/底栏背景、布局容器、分隔、卡片与文本（含内部自动生成的 `Control`）**全部显式设 `MouseFilter = Ignore`**（不使用 `Pass`）；
- 仅真实可点击按钮与显式滚动思考区设 `MouseFilter = Stop`，普通鼠标按钮设 `FocusMode = None`；
- **原生手势优先穿透**：主线程实时检查 `NPlayerHand.InCardPlay` 与 `NTargetManager.IsInSelection`——任一为真时，**所有 HUD 交互区立即切为 `Ignore` 穿透并停用按钮激活**，直到该次鼠标手势完全结束再恢复，确保跨侧栏拖牌、边缘释放、右键取消与药水选目标零丢目标、零误触；
- 隐藏态（`hidden`）隐藏整棵内容树并释放任何 HUD 焦点，角落 `[F8]` 提示严格 `MouseFilter = Ignore`。

### 2.3 布局与视觉规范（无 emoji）
- **展开态 `expanded`**：
  - **右侧半透明侧栏**（宽约 `360–400px`，贴右缘停靠，深色半透明底 `#0B111A @ 82%` + 细边框）：
    1. 选手与状态卡（Agent/模型名、角色、进阶、种子、楼层、控制态徽标：`AI 托管` / `已暂停` / `人工接管` / `竞技锁定`）；
    2. 快捷控制条：倍速 `1.0×` / `1.5×` / `2.0×`、`暂停/继续`、`人工接管/交还 AI`、`收起 [F8]`；
    3. 同种子爬塔榜面板；
    4. 实时思考流（可滚动，遇漂移高亮 `driftAlert`，纯文本或安全转义）。
  - **底部精简信息条**（左下/底缘，高约 `110–130px`，底部预留 `32px` 字幕安全区）：
    - 左：最近 4–6 条模型调用记录（序号、动作、耗时、Token、状态/兜底）；
    - 右：构筑变动条（新增/升级/移除卡牌与遗物）。
- **隐藏态 `hidden`**：一键全屏纯净观战（仅可选极淡 `Ignore` 角标 `[F8]`）。

### 2.4 跨平台包内简中字体
- 严禁依赖 OS 字体路径；在 Godot 主线程通过 `FontManager.GetSubstituteFont("zhs", FontType.Regular / Bold / Italic)`（或 `ResourceLoader.Load<Font>(...)`）加载游戏包内已打包的简中字体：
  - 常规：`res://themes/fonts/zhs/noto_sans_mono_cjksc_regular_shared.tres`
  - 粗体/标题：`res://themes/fonts/zhs/source_han_serif_sc_bold_shared.tres`
  - 斜体槽：`res://themes/fonts/zhs/source_han_serif_sc_medium_shared.tres`
- 独立覆盖 HUD 各 Label/Button/RichTextLabel 字体槽位，绝不修改全局 `LocManager.Language` 或共享字体资源，确保即使游戏设为英文也能正确渲染中文思考流。

### 2.5 默认热键冻结为 `F8`
- 默认折叠切换热键为 **`F8`**（避开纯键盘地图键 `Tab`、`ui_focus_next` 及控制台 `Tab` 补全），支持 `NINEFOLD_HUD_TOGGLE_KEY` 覆盖；
- 在 `SimNode._UnhandledKeyInput` 中处理：忽略 `Echo`、文本编辑焦点、控制台打开、转场及拖牌/选目标手势；仅在成功切换时标记 handled；冲突时原生快捷键优先。

---

## 3. 宿主写入所有权、人工接管与 Protocol 0.4 扩展

### 3.1 `SimHost` 写入所有权与严格模式拆解
- **权限拆解**：将「禁用旧写 RPC / 调试控制台（`NINEFOLD_STRICT_PROTOCOL=1`）」与「允许单人 live 局人工接管（`NINEFOLD_ALLOW_HUMAN_TAKEOVER=1`，默认 `0`）」彻底解耦。`replay` / `headless` / 锦标赛永远禁用人工接管；
- **状态机（`SimHost` 主线程权威持有）**：`ai → entering → human_takeover → exiting → ai`（并附带单调递增的 `ownershipEpoch`）；
  - `ai`（及所有不允许接管的严格局）：仅允许来自协议 `Submit` 路径的规则动作；在 Mod 层拦截原生鼠标/键盘/暂停菜单发起的规则写入（保留悬停看牌、浏览信息与 HUD 点击）；
  - `entering`：冻结新协议写入（保留已有账本幂等查询）；若存在 AI 挂起的父选牌事务（`pendingParentActionSeq != null`），明确拒绝进入接管并提示待当前父选牌完成后重试；等当前已受理动作结算完毕后进入 `human_takeover`；
  - `human_takeover`：放行原生鼠标/键盘规则操作，拒绝协议 `Submit`；外部原生队列/房间/选牌变更在主线程 `Tick/Refresh` 持续追踪但不补写 AI 账本；
  - `exiting → ai`：停止接收新原生规则写入，等正在执行的原生手势（`InCardPlay` / `IsInSelection`）、动作队列、原生选择/购买/切房/切幕 Task 全部收束且活体 Run 仍有效后，显式失效旧 `_exposedDecisionSeq` / `_exposedObservationVersion`、递增 `ownershipEpoch` 并推进新基线，原子交还 `ai`（若期间局已终结，直接落终局而非死等 `decisionReady`）。
- **人工接管期间各场景同步修正点**：
  - 选牌/奖励屏在 `NOverlayStack.Changed`、显隐与 completion 处校验存活与栈顶；
  - 原生商店购买/离店、事件/休息/宝箱/推进幕 Task 同步纳入房间状态判定，避免原生离店绕过 `_leftShop` 或原生推进幕绕过 `_actTransition`。

### 3.2 `hud.push` 与带确认的 `hud.control` 队列（Protocol 0.4 加法兼容）
- **能力协商**：`info` 新增可选字段 `capabilities`（如 `["hud_push", "hud_control_ack", "human_takeover"]`）与当前 `controlMode` / `ownershipEpoch` / `allowHumanTakeover`。
- **`hud.push`（纯表现下行，严格模式放行）**：
  - 在 `SimRpc.Serve` 工作线程入队前对 `hud.push` 做**有界载荷校验与单槽位合并（last-write-wins）**，不占用 64 槽规则 RPC 队列；
  - 主线程按脏标记与帧/单调时钟节流刷新 HUD；HUD 渲染异常独立 `catch` 并记录诊断，**绝不进入通用 `Pump` 异常分支去复位 `Engine.TimeScale`**；
  - 零规则副作用：不触发 `Refresh/Advance`，不碰 RNG、存档、`canonicalDigest` 或 `observationVersion`。
- **`hud.control`（带确认的上行控制队列，与 `layout.request` 独立）**：
  - 宿主维护有界 `hudControlEvents` 队列（带 `runId`、`seq`、`action`、`scale?`），**不在 `observe` 时自动清空**，而是由后端显式确认（`hud.ack` 带 `seq` 或在下次 `observe` 携带 `ackHudSeq`）后才出队，杜绝超时/重连/多观察者丢控制事件；
  - `layout.request`（`F11`）独立维护，互不阻塞；HUD 显隐（`F8` / `[收起]`）纯本地生效，不发控制事件。
- **后端协同（`runner.py` + `manager.py`）**：
  - `RunOrchestrator` 在等待决策、长 LLM 调用和结算轮询期间持续消费并确认 `hud.control`；
  - `agent.decide` 返回后核对 `ownershipEpoch` 与快照，若期间已切入接管则丢弃过期决策；
  - 含人工接管段的轨迹在独立审计字段记录 `human_takeover_segments` 并标记 `strict_replayable = false`，不破坏现有严格重放轨迹 schema 与 `ReplayAgent`。

---

## 4. P0 前置修复：`#21 map_go:1,2 → failed / no run`（Run 生命周期一致化）

- **根因**：`SimObservation` 读 `SimHost.Run` 缓存引用，而 `GoTo()` 读 `RunManager.Instance.DebugOnlyGetState()`；当 `RunManager.CleanUp` 置空引擎 `State` 时，`SimHost` 未监听 `CleanUp` 仍停留在 `in_run`，导致快照仍暴露旧候选而派发报 `no run`。
- **冻结修复方案**：
  1. 在 `SimHost.Patch` 增加对 `RunManager.CleanUp` 的监控（清空前锁存最后状态与清理原因/调用方诊断日志），并在 `SimHost.Tick` 持续核对 `SimHost.Run` 与 `RunManager.Instance.DebugOnlyGetState()` 的引用一致性，区分 `IsChangingRooms` 暂忙、正常终局、主动回菜单/关窗与异常丢失；
  2. `ReadSnapshot`、`Submit`、`Dispatch` 共用同一活体 Run 校验：Run 丢失时立即撤销就绪与旧候选、终止活跃/父动作并按原 `runId` 保留账本状态；
  3. `GoTo` 保留空值防御并在进图 Task 完成后校验同一 Run 与目标坐标/房间；`TransitionError` 按动作/运行归属消费并清理；
  4. `runner.py` 区分受理后生命周期失败与普通错误，将详细原因写入 settlement 轨迹并安全收敛退出。

---

## 5. 验收门禁清单

1. **构建与回归**：`make -C ninefold sim`（0 警告 0 错误）、`make -C ninefold test`、后端全部既有单测与集成测试通过，`ruff check backend` 通过；
2. **`#21` 生命周期回归**：覆盖 `FLOWTEST` 跨 `#21` 正常进房、以及候选暴露后/受理后触发 `CleanUp` 的确定性报错与干净退出；
3. **严格模式零污染**：开启 HUD + 高频 `hud.push` + 反复按 `F8` 开关面板下，严格模式轨迹的 `canonicalDigest`、RNG 计数、`observationVersion` 与无 HUD 基准 100% 一致，且严格模式下原生鼠标/键盘规则操作被宿主阻断；
4. **原生 HUD 与人机接管真机验收（Wayland GUI）**：
   - 验证 Layer 2 叠加、包内简中字体渲染清晰、`F8` 单帧折叠/展开、边缘拖牌与选目标期间 HUD 自动穿透零误触；
   - 验证允许接管的单人 live 局：`AI 托管 → 游戏内点 [人工接管] → 原生出牌/操作 → 点 [交还 AI]` 平滑衔接无卡死；游戏内倍速/暂停按钮经带 ack 的 `hud.control` 准确生效；
   - 零残留 `./ninefold` / `uvicorn` 进程，`ninefold/src/Core/` 与 `data/userdata.template/` SHA-256 不变。
