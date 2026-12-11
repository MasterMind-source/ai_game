# 04_sl2 · SpireNet 超级策略接入与拟人观战体验升级技术方案（v1.0 · 已吸收 Codex 评审）

> **修订说明（v0.1 → v1.0）**：完整吸收 Codex（`gpt-6.2-sol`）只读代码级评审的全部 4 项 P0、4 项 P1 与 1 项 P2 建议：明确 `HostSrc` 跨程序集私有成员编译方案、`Sandbox.environment()` 透传与每局能力/启用解耦、`public_view()` 帧隔离、`SpireActionMapper` 内部引用保留与虚拟选牌重评分、`runner.py` 复用控制轮询的可打断预演状态机、`GameViewport` 内坐标系转换与宿主预演失效、`AlgorithmRegistry` 轻量工厂与状态提交点、以及严格 Headless 验收命令。
>
> **目标**：在不改变当前单窗 `SubViewport` 嵌入式控制台整体布局（左侧嵌入式对战画面 + 右侧数据栏 + 下侧日志/构筑栏 + `F8` 纯净全屏 + 原生大厅）的前提下，分两期完成：
> 1. **Phase U（优先实施）**：拟人观战体验升级（嵌入视口内意图预演高亮、可打断分场景拟人节奏预设、按 owner 清理残留 Tooltip、右侧栏可选胜率条）；
> 2. **Phase S（随后实施）**：部署 `SpireNet` 强化学习神经网络作为 `04_sl2` 的“超级策略”选手（连同策略级 `UXGuard`），完整接入单局观战、双并发同种子锦标赛与严格确定性重放。

---

## 1. 强约束与开发纪律（红线）

1. **只读保护区零修改**：`ninefold/src/Core/`（3,909 文件）与 `data/userdata.template/`（4 文件）保持 SHA-256 逐字节不变；发行运行包内 `sts2.dll` 保持原样不变。
2. **宿主纯托管规范**：`ninefold.sim` 维持纯托管 .NET 9 C#，禁止新增平台 P/Invoke 或 OS 字体路径，中文一律使用游戏包内 `zhs` 字体；.NET Release 构建 0 警告 0 错误（显式检查当前 `NoWarn` 中的 `CS8785`），源码与 `ninefold/dist/ninefold/mods/ninefold.sim/` 逐字节同步。
3. **既有控制台结构不变**：保留 `SimArenaLayout`（`SubViewport` 非重叠分屏）、`SimHudOverlay`（右侧栏 + 下侧栏）和 `arena_lobby.gd` 现有结构，不在游戏顶栏额外堆叠浮窗。
4. **严格模式、指纹与确定性零污染**：
   - Phase U 的高亮、节奏停顿、Tooltip 清理仅在前台可见观战态生效；Headless 与锦标赛后台 0 额外延迟，既有 `canonicalDigest` 与 RNG 序列 100% 不变。
   - **保护既有 10 个算法指纹**：`backend/sl2_arena/agents/base.py` 参与所有既有 bot 的实现哈希，**不修改 `AgentDecision` 既有定义或 `base.py`**；SpireNet 的扩展估值（`win_prob` / `value` / `post_combat_hp_ratio`）通过 `AgentDecision.metadata`（或既有可扩展字段）传递。
   - `SpireNet` 观测帧仅传递给 SpireNet 策略，绝不进入 `public_view()` 或 `on_state_snapshot` 广播。
5. **Headless 优先开发与验证纪律**：所有 Godot/dotnet 构建、`--check-only` 脚本校验、`make -C ninefold test` 及 `pytest` 回归默认清除 `DISPLAY`、`WAYLAND_DISPLAY`、`NIRI_SOCKET`、`SL2_NATIVE_HUD_GUI_TEST`、`SL2_PERSISTENT_GUI_TEST` 全程无头执行，不弹出可见窗口、不干扰用户桌面使用；显式过滤 Wayland 参数组（如 `-k 'not (test_strict_replay and wayland)'`）。实际 Wayland 显示效果单独作为最终人工视觉验收项。

---

## 2. Phase U：更拟人的观战体验升级

### 2.1 游戏视口内意图预演与实体高亮（`SimActionOverlay.cs`）
- **挂载位置与坐标系（吸收 P1 修正）**：
  - 嵌入模式下 `SimHudOverlay` 管理外层右/下栏，而游戏逻辑画布 `GameViewport` 固定为 `1920×1080`（`F8` 切换仅改变外层容器尺寸）。
  - 因此将 `SimActionOverlay` 挂在 **`GameViewport` 内部**（而非外层 `SimHudOverlay`），通过 `overlay.GetGlobalTransformWithCanvas().AffineInverse() * target.GetGlobalTransformWithCanvas()` 将目标 `Control` 四角变换到绘制节点局部坐标，让 `SubViewportContainer` 自动承担最终缩放与 `F8` 尺寸变化，彻底消除坐标偏移。
  - 全程 `MouseFilter = Ignore`、`FocusMode = None`，严禁修改被定位节点的任何属性。
- **节点定位与活体校验（`SimUiLocator`）**：
  - 基于协议实参精确定位：卡牌按 `cardInstanceId`、药水按真实槽位 `slot`、敌人按 `enemyInstanceId`、选牌按 `selectionScope` 与索引、以及同一 `GameViewport` 归属；
  - 绘制前逐帧核验目标节点 `IsInstanceValid`、`IsInsideTree()`、`IsVisibleInTree()`、`!IsQueuedForDeletion()` 且仍承载同一模型；
  - `map_go` 继续复用 `SimMapOverlay.cs`（明确纯净隐藏态 `F8` 下是否保留地图推荐标记：默认与 `SimActionOverlay` 一致随纯净模式隐藏）。
- **宿主侧预演失效与 63/64 KiB 预算**：
  - 宿主在接受 `submit`、切窗、切换所有权（`ownershipEpoch` 变更）、进大厅或 `run.reset` 时**立即失效旧预演**，不等下一帧 `hud.push`（`hud.push` 为单槽位覆盖、渲染约 12 Hz 消费）；
  - 下行 `actionPreview` 纳入 `NativeHud.push` 63 KiB 裁剪链（同时单测校验完整 RPC ≤ 64 KiB 以及 C# 对 `indices` 默认 16 项上限）；载荷省略 `actionPreview` 时宿主主动清除旧预演。
- **自动避让**：复用 `F8`、`NativeGesture`（`InCardPlay` / `IsInSelection`）、`human_takeover` 与 `NDevConsole` 门禁。

### 2.2 复用现有控制轮询的可打断拟人节奏（`runner.py` · 吸收 P0-4）
- **关键机制（消除 `Condition.wait` 阻塞原生事件）**：
  - 原生 HUD 控制事件依赖 runner 轮询 `observe(control_only=True)`，且当前 `pause()` 无 `notify_all()`。
  - **禁止**在单次长 `Condition.wait(delay)` 里死等；改为在 `_decision_at_boundary` 所在主循环内复用 `PreparedDecision` 缓存（键为 `(runId, decisionSeq, observationVersion, ownershipEpoch)`），用单调时钟 `deadline` + 短周期轮询持续消费原生 HUD 事件（`pause`、`step`、`toggle_choice_pause`、`takeover`、`set_pacing`、`abort`），并给 `pause()` 补齐 `notify_all()`。
- **4 档节奏预设（仅前台非 headless 观战生效；Headless / 锦标赛后台恒为 `instant` = 0 ms）**：
  - `slow`（解说慢放）：出牌/用药 1000 ms、结束回合 1100 ms、选牌/奖励 1500 ms、地图/商店/事件/休息 1800 ms
  - `human`（拟人观战，默认）：600 / 750 / 1000 / 1300 ms
  - `brisk`（紧凑观战）：250 / 350 / 450 / 600 ms
  - `instant`（全速直出）：0 ms
- **精确控制状态机与提交锁顺序**：
  - 手动暂停：冻结预演剩余计时；
  - 运行中按 `step`：先切暂停（保留当前预演）；已暂停状态下按 `step`：直接放行 1 条提交；
  - `toggle_choice_pause`：仅释放选择屏暂停，不误解手动暂停；
  - `set_pacing`：立即按新档位重算剩余等待时间（同步补齐 C# `QueueHudControl` 校验与事件、Python ack、以及 REST `/api/runs/{id}/control` 的 `set_pacing` 字段）；
  - **提交原子交接**：提交前先服务完所有待处理控制，再在条件锁内领取当前窗口提交资格与单步额度，**RPC `submit` 放在锁外执行**；资格领取后到达的控制作用于下一边界；
  - **严格重放兼容**：`ReplayAgent` 每窗只准备一次记录动作，预演期不重复消费重放游标，严格遵守既有 stale 即漂移及父结算规则。

### 2.3 残留 Tooltip 精准清理与右侧栏可选胜率条（吸收 P2）
1. **Tooltip 清理**：不粗暴调用 `NHoverTipSet.Clear()`，而是记录 AI 自动推进期间的残留 hover owner，超时（如 `1000 ms` 无真实鼠标移动）后按 owner 调用 `NHoverTipSet.Remove(owner)`；人工接管、原生手势与模态激活时停用。
2. **右侧栏可选胜率条**：在 `SimHudOverlay` 右侧栏选手信息卡下方增加 1 行紧凑估值条（约 22px），消费 `hud.push` 可选字段 `evaluation: { winProb, value, postCombatHpRatio, postCombatHp }`；明确上游 `hp_pred` 为**战后 HP 比例**且仅在战斗内返回，换算绝对 HP 时统一口径（`round(hp_pred * max_hp)`）并在离开战斗或切窗时清除。无估值数据时整行折叠不占位。
3. **思考流展示条件**：`NativeHud.record_decision()` 当前仅保留 LLM 的 `thinking`，扩展为允许显式标记 `thinking` 展示来源（如 `llm` 与 `spirenet`），保留其他既有算法原有日志展示。

---

## 3. Phase S：部署 `SpireNet` 神经网络为“超级策略”

### 3.1 宿主编译边界与 `HostSrc` 集成（吸收 P0-1）
- **实测编译阻断点**：`ninefold/runtime/sts2.dll` 中 `CardModel._owner` 与 `PlayerCombatState._player` 为 `private`，上游 `HookCache.Playability` 直接访问；上游还依赖 `mod/Shim/RunContext.cs`（`RunContext`/`EpisodeCounters`/`IntentTracker`）、`mod/src/Game/DrawKnowledgeTracker.cs`（位于 `mod/src/` 而非 `HostSrc`），且 `GameAssemblies.Install` 固定的 DLL 哈希与 Ninefold 不同。
- **冻结编译方案**：
  - PoC 阶段先并入 `ninefold.sim`（子目录 `spire/`，保留 MIT `THIRD_PARTY_NOTICES.md` 与 `vocab/fair-localization-eng.json`）；
  - 对跨程序集私有成员访问，在 PoC 中二选一固化：**窄反射/访问器适配层**，或由**本机同一份 `ninefold/runtime/sts2.dll`** 在构建期生成**仅编译期使用的 publicized 引用副本**（配合 `IgnoresAccessChecksTo("sts2")`，运行包仍使用原版未改动 `sts2.dll`，`ninefold/src/Core/` 零修改）；
  - 剥离上游 Advisor 的启动循环、UI 点击与硬编码哈希校验，补齐本地 `RunContext`/`EpisodeCounters`/`IntentTracker`；
  - 将 **Release 0 警告编译（含核查 `CS8785`）**、**15 个 DrawKnowledge Hook 实际签名绑定**、以及 **首次帧编码** 列为独立验收门禁。

### 3.2 桥接启用链路、特征协商与载荷隔离（吸收 P0-2）
- **区分进程能力与每局启用**：
  - `Sandbox.environment()` 当前会过滤继承的 `NINEFOLD_*`，不能依赖外部环境变量；改为在 `ProcessLauncher` / `RunConfig` 及持久宿主 `start` / `run.reset` RPC 中显式透传 `enableSpireBridge: bool`（进程在 `info.capabilities` 声明 `"spire_bridge"`，每局按需开启，覆盖持久宿主与锦标赛冷启动）。
  - 启用局在开局首次洗牌/意图事件前即初始化 `DrawKnowledgeTracker` 与 `RunContext`，每次 `run.reset` 强制 `Templates.ClearCache()` + `LocText.ClearCache()` + 清理追踪器；
  - `Protocol04Client.wait_for_decision_ready()` 与后续重观测统一携带 `includeSpireFrame` 选项（仅对启用局为 `true`）。
- **特征协商与 fail-closed**：
  - 宿主返回 `{ frameB64, resetFlags, tableCount, vocabHash, catalogHash, actionMap, unmappedCount }`；
  - 若 15 个抽牌追踪补丁缺失任一个导致 bit 11 被屏蔽，或 `resetFlags` / 表数 / 词表 / 目录哈希与目标 `.pt` checkpoint 不兼容，**直接明确判为不兼容报错**，绝不静默带病推理。
- **严格载荷隔离**：
  - `public_view()` 会透传未知字段，因此 `spireFrame` **绝不直接挂在公开 observation 根对象上传入 `on_state_snapshot`**；由 `RunOrchestrator` 在 `observe` 后立即剥离到私有侧信道对象（仅传给 `SpireNetAgent`），不进公开快照、不进常规轨迹、不改变 `canonicalDigest`。

### 3.3 `SpireActionMapper` 按窗口部分映射与选牌适配（吸收 P0-3）
- **内部对象引用保留**：`SimProtocol.LegalAction` 仅暴露 `Kind/Handle/Params/Execute`；改造 `ReadSnapshot` 生产者在同一帧内保留内部对象引用与槽位元数据，在 `Decision.Seal` 排序后生成精确的 `modelRow → (actionId, handle)` 映射表。
- **按动作族声明支持矩阵与可提交掩码**：
  - 在模型排序前应用“可提交掩码”（仅允许成功映射到 Protocol 0.4 的 `modelRow` 参与 argmax，未映射项记入诊断日志并排除；若全不可提交则确定性回退 `HeuristicAgent` 并记录 `fallback_used = true`）；
  - 显式处理已知差异（如上游 `Rooms.Combat` 的 `AnyAlly` 仅枚举其他玩家，而 P0.4 枚举非玩家友军）。
- **选牌窗口（`select`）专项适配**：
  - **Stage 2 PoC**：优先支持语义明确的单选屏幕（`min == max == 1` 或简单单选），其余复杂多选显式回退并归因，确保 PoC 边界清晰；
  - **Stage 3 完整实现**：采用**虚拟选牌状态重评分**——在 Python 侧维护虚拟 `Picked/OptionPicked` 状态，逐次请求 `SpireNet` 选出下一张牌直至选出 `ConfirmSelection` / `Skip` / `Cancel`，按等价类为每次选中分配**唯一的原生候选索引**（支持同卡名多张、空选、取消、束选），最终一次性封装为 `submit.selection(indices=[...])`；并专项覆盖 `CaptureSelection` 将 `min` 截断到候选数而 `TakeSelect` 仍按原始 `prefs.MinSelect` 校验的边界。

### 3.4 Python 推理池、轻量注册、策略级 `UXGuard` 与双并发资源控制（吸收 P1）
1. **轻量注册与可选依赖隔离**：
   - `AlgorithmRegistry` 扫描 `bots/` 时会立即调用工厂校验；因此 `SpireNetAgent` 工厂**绝不在构造时加载 PyTorch 或 `.pt` 权重**，而是延迟到真正开局/选用该策略时才初始化，并在缺 `torch` 或缺 `.pt` 权重时于注册表/大厅清晰上报不可用原因，零影响无 `torch` 环境。
2. **有状态策略的严格提交点**：
   - 每个 `SpireNetAgent` 持有独立 `PublicHistory`、`CycleBan` 与 `UXGuard`；
   - **预演与虚拟选牌重评分均基于状态快照执行**，仅在动作真正被宿主接受并完成对应结算后才提交更新一次状态（覆盖回退、stale、人工接管、中止场景，参考上游 `prev_action / prev_step_id` 契约）；
   - **`UXGuard` 归属**：因 `UXGuard` 会改变动作选择，统一归入 Phase S 作为策略级可选护栏（默认对 `SpireNetAgent` 开启），不改动既有 10 个 bot 的规则行为。
3. **CPU 确定性与双并发资源控制**：
   - 固定经验证的 Python 3.12 CPU `torch` wheel、线程数、模型 SHA-256，使用 `eval()` + `torch.inference_mode()` + fp32 + 稳定平分排序（tie-break by row）；
   - `SpireInferencePool` 按 `(ckpt_sha256, device, num_threads, reset_flags)` 缓存单例，合并并发冷启动加载请求；
   - 针对 `runner._decide` 使用 daemon 线程的现状：限制并发待推理任务数，获取推理锁后立即二次检查取消标志，丢弃过期结果，避免取消后幽灵线程堆积。

---

## 4. 分阶段实施路线与 Headless 验收门禁

> 所有阶段统一在清除 `DISPLAY`、`WAYLAND_DISPLAY`、`NIRI_SOCKET`、`SL2_NATIVE_HUD_GUI_TEST`、`SL2_PERSISTENT_GUI_TEST` 的无头环境下构建与验收。

| 阶段 | 核心交付 | Headless 验收门禁 |
| :--- | :--- | :--- |
| **Stage 1（Phase U）** | `SimActionOverlay.cs`（挂 `GameViewport` 内 + 变换矩阵 + 宿主立即失效）、`runner.py` 复用控制轮询的可打断 4 档节奏与 `set_pacing`、按 owner 清理 Tooltip、右侧栏可选胜率条 | ① `NuGetAudit=false make -C ninefold sim` 0 警告 0 错误（核查 `CS8785`）；② 显式无头场景测试实例化 `SimActionOverlay` 核对坐标变换与释放路径；③ 可控时钟单测覆盖暂停/单步/接管/取消与预演到期并发竞争 + 严格重放不二次 `decide()` + 63/64 KiB 预算；④ 既有全量无头 pytest（排除 Wayland 组）100% 通过 + 保护目录 SHA-256 不变 |
| **Stage 2（Phase S-PoC）** | `ninefold.sim` 集成 `HostSrc` + `DrawKnowledgeTracker` + `SpireBridge`（每局按需启用）+ `SpireActionMapper`（单选全通、复杂多选显式归因回退） | ① Release 0 警告编译；② 15 个 DrawKnowledge Hook 签名绑定测试通过；③ 同一合法动作序列下开关 `SpireBridge` 前后的 RNG 与 `canonicalDigest` 100% 一致（含潘多拉惰性枚举、重复观测、持久宿主跨局、未知抽牌顺序变更稳定性）；④ `SpireFrame` 可被 `spire.proto.parse_frame` 正常解析 |
| **Stage 3（Phase S-Full）** | 安装 Python 3.12 CPU `torch`/`numpy`、落位 Ironclad `.pt` 权重、实现虚拟选牌重评分 + 策略级 `UXGuard` + `SpireNetAgent` 轻量注册与推理池 | ① 覆盖空选/取消/重复卡/束选/嵌套结算及 `CaptureSelection`/`TakeSelect` 边界；② 两次同种子实时 Headless 跑局动作序列完全一致 + 严格重放通过；③ 双并发锦标赛（**SpireNet vs SpireNet** 冷启动/热运行/取消，及 **SpireNet vs 现有 Ironclad A0 算法**）跑通并实测峰值内存、锁等待与单步延迟；④ 无 `torch` 环境下注册表与基础单测正常通过 |
