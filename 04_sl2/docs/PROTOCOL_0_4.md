# Ninefold Sim 控制协议 0.4 规范（冻结契约）

> **定位**：本文档为 `ninefold.sim`（宿主 Mod）与 `backend/sl2_arena`（Python 编排后端）之间的**唯一协议事实源**。传输层沿用本机回环 TCP（`127.0.0.1`）行分隔 UTF-8 JSON（NDJSON），一请求一响应；所有游戏 API 调用严格在 Godot 主线程异步泵送，绝不阻塞主线程。

---

## 1. 连接、端口与版本握手

- **端口分配**：支持 `NINEFOLD_PORT=0`（系统分配空闲端口）或指定端口。宿主启动监听后通过 `info`（以及启动日志中的单行结构化就绪标记 `[ninefold] READY {"pid":...,"port":...,"launchId":...,"protocol":"0.4"}`）回报实际绑定端口、PID 与本次启动标识 `launchId`。
- **握手命令 `hello` / `info`**：
  ```json
  {"cmd":"info"}
  ```
  响应：
  ```json
  {
    "ok": true,
    "product": "Ninefold Echoes",
    "version": "0.4.4",
    "protocol": "0.4",
    "pid": 12345,
    "port": 41234,
    "launchId": "run-20261206-001",
    "platform": "linux",
    "userDataDir": "/tmp/.../SlayTheSpire2",
    "launchMode": "bootstrap",
    "hostPhase": "in_run",
    "timeScale": 1.0,
    "fastMode": "fast",
    "windowMode": "windowed",
    "characters": ["IRONCLAD","SILENT","REGENT","NECROBINDER","DEFECT","FOOL"],
    "acts": ["OVERGROWTH","HIVE","GLORY","UNDERDOCKS"]
  }
  ```
- **版本校验**：后端连接后必须核对 `pid`、`launchId`、`protocol == "0.4"`；不匹配立即断开并回收子进程。

---

## 2. 宿主生命周期（`hostPhase`）与唯一开局契约

| `hostPhase` | 含义 | 允许操作 |
| :--- | :--- | :--- |
| `booting` | 引擎/Mod/资源初始化中 | 仅 `ping` / `info` / `observe` / `quit` |
| `menu_ready` | 主菜单已挂载、无阻断模态、Mod 已激活（仅 `launchMode="rpc"` 出现） | 允许发且仅发一次 `start` |
| `starting` | 主线程已原子占用开局槽位，正在创建 `RunState` 与首房 | 重复同键 `start` 返回同一状态；异参 `start` 报 `ERR_START_IN_PROGRESS` |
| `in_run` | 局已就绪（正常推进中） | `observe` / `submit` / `action.status` / `speed.set` / `window.mode` / `run.abandon` |
| `ended` | 局已终结并锁存终局快照（`victory` / `defeat` / `abandoned`） | `observe`（读终局快照）/ `quit` |
| `start_failed` | 开局失败并附带原因 `startError` | `quit`（Phase 1 一进程一局，由后端回收进程） |

- **唯一开局所有者**：
  - `launchMode = "bootstrap"`：进程自行按环境变量开局，禁止再发 `start`（调用返回 `ERR_START_OWNER_MISMATCH`）；
  - `launchMode = "rpc"`：后端清除继承的 `NINEFOLD_AUTOSTART`，等待 `hostPhase == "menu_ready"` 后发一次 `start`（必须带有效参数，非法角色/幕/进阶直接拒绝而非静默回退）。

---

## 3. 原子观测接口（`observe`）

单次主线程同步读段构建完整观测，确保快照、合法动作、选牌上下文与版本号来自**完全同一帧**：

```json
{"cmd":"observe","includeAudit":false}
```

### 顶层返回字段
| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `ok` | bool | 成功为 `true` |
| `hostPhase` | string | 见第 2 节 |
| `runId` | string \| null | 当前局唯一 ID（无局时为 `null`） |
| `decisionSeq` | int | 单调递增决策窗口序号（每次进入新可决策状态 +1） |
| `observationVersion` | int | 每次规则状态发生实质变化时单调递增 |
| `decisionReady` | bool | 当前是否处于可提交规则动作的稳定决策窗口 |
| `awaiting` | string | `none` / `card` / `reward` / `select` / `shop` / `treasure` / `map` / `event` / `rest` / `act` / `booting` / `moving` / `gameover` |
| `effectiveConfig` | object | 实际生效的 `{rawSeed, stringSeed, numericSeed, character, acts[], ascension, startRoomMode, fastMode}` |
| `combat` | object \| null | `inCombat`, `turn`, `side`, `canAct`, `canEndTurn`, `readyToEndTurn`, `busy`, `playerActionsDisabled` |
| `player` | object | 血量/格挡/能量/金币/遗物（含计数状态）/药水槽/主牌组/手牌（含引擎渲染的中文 `renderedDesc`）/抽牌堆（公开视界仅给计数与无序构成；`includeAudit=true` 才给有序牌堆）/弃牌堆/消耗堆/充能球/星辉 |
| `enemies` | array | 含 `enemyInstanceId`, `monsterId`, `name`, `hp`, `maxHp`, `block`, `dead`, `hittable`, `targetIndex`（仅可命中敌人有非负下标，与 `HittableEnemies` 对齐）, `powers`, `intents[]`（攻击意图明确输出 `totalDamage` 与 `repeats`，**`totalDamage` 已乘过 `repeats`**） |
| `allies` | array | 存活友方非玩家单位，含 `allyInstanceId`, `targetIndex` |
| `legalActions` | array | 引擎直接生成的合法动作表（见 3.1） |
| `selectionScope` | object \| null | 当 `awaiting == "select"` 时的选牌/手牌/卡包上下文（见 3.2） |
| `pendingParentActionSeq` | int \| null | 若当前子选择由某个父动作触发（如出牌选弃牌、商店删牌），指向父 `actionSeq` |
| `terminal` | object \| null | 终局锁存快照：`outcome` (`victory`/`defeat`/`abandoned`), `ascension`, `totalFloor`, `bossesDefeated`, `defeatedBossIds[]`, `hpBeforeKill`, `maxHp`, `gold`, `masterDeck[]` |
| `uiEvents` | array | 宿主自上次读取以来登记的待处理 UI/热键请求（如 `[{"seq":1,"type":"layout.request","mode":"split"}]`） |
| `audit` | object \| null | 仅 `includeAudit=true` 返回：规则 RNG 各流 `(name, seed, counter)` 与 `canonicalDigest` |

### 3.1 `legalActions[]` 结构（引擎侧权威生成）
每条合法动作包含 `actionId`（本窗口内局部编号）、`kind`（动作类型）、`handle`（跨回放稳定语义句柄）与 `params`：
- `play_card`：`cardInstanceId`, `cardId`, `handIndex`, `targetType`, `targetHandle`（`AnyEnemy` 取 `HittableEnemies`，`AnyAlly` 取存活友方，其余为 `null`）, `energyCost`, `costsX`, `starCost`
- `end_turn`：绑定当前 `turn`（仅 `canEndTurn == true` 时出现）
- `use_potion`：与房间阶段正交生成，严格经原生 `Usage`、`PassesCustomUsabilityCheck`、`CanUseOrRemovePotions`、`IsPotionUseLocked` 过滤（排除 `Automatic`），含 `slot`, `potionId`, `targetHandle`
- `drop_potion`：含 `slot`, `potionId`
- `reward_take` / `reward_skip` / `card_take` / `card_alternative`（通用支持 `Skip` 及其他 `CardRewardAlternative`）
- `map_go`：仅列当前合法可达子节点（含 A10 第二 Boss 节点），且 `observe` 本身**无副作用**（不偷偷调用 `RunManager.Proceed()`）
- `event_choose` / `rest_choose` / `shop_buy` / `shop_leave` / `treasure_open` / `act_proceed`（仅最终 Boss 或常规幕 Boss 真正需切幕时出现）

### 3.2 `selectionScope`（多选不展开组合）
当 `awaiting == "select"`（覆盖 `NCardGridSelectionScreen`、`NCombatPileCardSelectScreen`、`NPlayerHand`、`NChooseACardSelectionScreen`、`NChooseABundleSelectionScreen`）时：
```json
{
  "selectionId": "sel-7",
  "screen": "NPlayerHand",
  "prompt": "选择 1 张牌来消耗",
  "min": 1,
  "max": 1,
  "ordered": false,
  "cancelable": false,
  "allowEmpty": false,
  "candidates": [
    {"index": 0, "handle": "card#14:STRIKE_IRONCLAD:0", "id": "STRIKE_IRONCLAD", "renderedDesc": "造成6点伤害。"}
  ]
}
```

---

## 4. 版本化幂等提交与结算账本（`submit` & `action.status`）

### 4.1 提交命令 `submit`
```json
{
  "cmd": "submit",
  "runId": "run-001",
  "decisionSeq": 12,
  "observationVersion": 45,
  "actionSeq": 12,
  "actionId": 0,
  "handle": "play_card:card#14->enemy#0"
}
```
多选/选牌提交（与普通 `actionId` 互斥）：
```json
{
  "cmd": "submit",
  "runId": "run-001",
  "decisionSeq": 13,
  "observationVersion": 47,
  "actionSeq": 13,
  "selection": {
    "selectionId": "sel-7",
    "mode": "take",
    "indices": [0, 2]
  }
}
```
（`mode` 取 `"take"` 或 `"cancel"`；`indices` 宿主严格校验唯一性、越界与原生 `min..max` 区间。）

### 4.2 幂等与占位语义
1. **先查账**：宿主维护当前局内存账本 `Map<(runId, actionSeq), ActionLedgerEntry>`。若已存在：
   - 载荷一致 → 直接回放该条目的最新状态（不重复入队）；
   - 载荷不一致 → 返回 `ERR_IDEMPOTENCY_CONFLICT`。
2. **原子占位**：同一 `decisionSeq` 仅允许一条新规则动作通过校验并原子占位；若 `observationVersion` 已过期返回 `ERR_STALE_OBSERVATION`；若已有动作在执行返回 `ERR_DECISION_OCCUPIED`。
3. **状态机流转**：
   - 同步回包：`accepted`（已入队）或 `rejected`（附错误码）；
   - 异步结算终态（可通过 `action.status` 按 `actionSeq` 查询，或在下次 `observe` 查看）：
     - `committed`：动作完全结算并推进 `observationVersion`；
     - `selection_opened`：动作触发了子选择（如出牌选弃牌、商店删牌），此时发布新的 `selectionScope` 与 `pendingParentActionSeq`，父动作保持挂起直至子选择确认或取消后再落终态；
     - `canceled`：动作被游戏规则或用户取消；
     - `failed`：执行异常并附诊断信息。

### 4.3 传输超时与线程安全
- `SimRpc.Serve` 使用可安全迟到完成的 `TaskCompletionSource<string>` 替代 `ManualResetEventSlim`，避免 30s 超时后延迟回调写已释放对象导致崩溃；
- 入站队列设容量上限（如 64），每帧 `Pump()` 设单帧最大派发数上限（如 8）；
- 严禁复用阻塞主线程的 `Wait()`；
- 竞技/重放模式下禁用旧版绕过账本的写命令与调试作弊命令（`player.buff`、`room.enter`、`potion.give`）。

---

## 5. 倍速、窗口控制与全屏热键

### 5.1 受控倍速 `speed.set`
```json
{"cmd":"speed.set","scale":1.5}
```
- **白名单**：`[1.0, 1.5, 2.0]`（`2.5` 为预留候选，双平台规则与音频回归通过后启用）；非白名单值返回 `ERR_INVALID_SPEED`。
- **生效边界**：主线程与 `submit` 串行；仅在无动作执行、无排队动作、无挂起子选择且无切房/切幕事务的 `decisionReady` 点生效，返回 `{ "ok": true, "scale": 1.5, "appliedAtDecisionSeq": 12 }`；忙时返回 `ERR_BUSY_SPEED_CHANGE`。
- 新局启动、局终与异常恢复自动复位 `1.0`。

### 5.2 窗口模式 `window.mode` 与游戏内返回热键
```json
{"cmd":"window.mode","mode":"fullscreen"}
{"cmd":"window.mode","mode":"windowed","width":1472,"height":828}
```
- 主线程调用 Godot `DisplayServer.WindowSetMode` / `WindowSetSize` 并读回实际模式与客户区尺寸；
- **全屏返回热键**：`SimNode` 在 `_UnhandledKeyInput` 监听可配置返回键（默认如 `F11` 或 `Ctrl+Shift+F`，避开文本输入与单字母冲突），登记 `uiEvents` 中的 `layout.request("split")`；后端读取后按单一布局控制器流程切回分屏并展开 Web HUD。

---

## 6. 标准错误码表

| 错误码 | 含义 | 客户端建议动作 |
| :--- | :--- | :--- |
| `ERR_START_OWNER_MISMATCH` | `bootstrap` 模式下收到外部 `start` | 停止重发，直接 `observe` |
| `ERR_START_IN_PROGRESS` | 重复并发 `start`（异参） | 轮询 `info` / `observe` |
| `ERR_STALE_OBSERVATION` | 提交的 `observationVersion` 已过期 | 重新 `observe` 后再决策 |
| `ERR_DECISION_OCCUPIED` | 当前 `decisionSeq` 已被占用 | 等待结算或查 `action.status` |
| `ERR_IDEMPOTENCY_CONFLICT` | 同 `actionSeq` 提交了不同载荷 | 逻辑错误，中止并告警 |
| `ERR_INVALID_ACTION` | 动作句柄/目标/多选下标不合法或含重复下标 | 修正参数或触发兜底 |
| `ERR_BUSY_SPEED_CHANGE` | 非空闲决策边界请求改倍速 | 等 `decisionReady` 后重试 |
| `ERR_INVALID_SPEED` | 倍速不在启用白名单内 | 使用合法档位 |
| `ERR_DEBUG_DISABLED` | 竞技/重放模式下调用了调试命令 | 禁止调用 |

---

## 7. Phase 1 强制契约回归清单
1. **过期观测拒绝**：构造旧 `observationVersion` 提交，断言返回 `ERR_STALE_OBSERVATION` 且不改变局状态；
2. **同窗口竞争占位**：同 `decisionSeq` 连续提交两条不同 `actionSeq`，仅首条 `accepted`，第二条 `ERR_DECISION_OCCUPIED`；
3. **ACK 丢失重试**：客户端超时后以相同 `(runId, actionSeq)` 与相同载荷重发，断言回放原结果且仅执行一次；
4. **父子选择取消与确认**：测试商店删牌取消回商店、出牌选弃牌完成父动作结算；
5. **A10 双 Boss 与四终局**：实测 A10 第一 Boss → 第二 Boss → 胜利、第二 Boss 战败、普通死亡、显式弃局；
6. **倍速回归**：`1.0x`、`1.5x`、`2.0x` 下运行同一具名轨迹，断言逐决策规则摘要完全一致。
