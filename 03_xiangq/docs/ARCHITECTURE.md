# 03_xiangq（master_象弈坊）· 架构设计与前后端冻结契约（v1.0）

> **权威性声明**：本文档为 Phase 0 冻结的**唯一事实源（Single Source of Truth）**。后端（Codex CLI 实现）与前端（主控自研实现）严格按本文档定义的坐标编码、数据 Schema、REST 路由、WebSocket 事件流、错误码与沙箱协议并行开发。如需变更字段，必须先更新本文档与版本号再同步双端。

---

## 1. 棋盘坐标系、棋子编码与记谱规范

### 1.1 棋盘坐标与红黑方向
- 棋盘尺寸：**10 行 × 9 列**，共 90 个交叉点。
- 内部二维坐标：`(row, col)`，其中 `row ∈ [0..9]` 自上而下，`col ∈ [0..8]` 自左而右。
- 一维索引：`sq = row * 9 + col`（`sq ∈ [0..89]`）；逆变换 `row = sq // 9`, `col = sq % 9`。
- **阵营方向（严禁颠倒）**：
  - **黑方（`BLACK = -1`）在上方**：底线 `row = 0`，九宫 `row ∈ [0..2], col ∈ [3..5]`，己方半场 `row ∈ [0..4]`，河界为 `row = 4` 与 `row = 5` 之间；黑卒前进方向为 `row + 1`，过河条件为 `row >= 5`。
  - **红方（`RED = +1`）在下方**：底线 `row = 9`，九宫 `row ∈ [7..9], col ∈ [3..5]`，己方半场 `row ∈ [5..9]`；红兵前进方向为 `row - 1`，过河条件为 `row <= 4`。

```text
col:   0   1   2   3   4   5   6   7   8
UCCI:  a   b   c   d   e   f   g   h   i   (黑方纵线: 1..9 左->右)
row 0: r - n - b - a - k - a - b - n - r   [UCCI rank 9 · 黑底线]
row 1: . - . - . - . - . - . - . - . - .   [UCCI rank 8]
row 2: . - c - . - . - . - . - . - c - .   [UCCI rank 7]
row 3: p - . - p - . - p - . - p - . - p   [UCCI rank 6]
row 4: . - . - . - . - . - . - . - . - .   [UCCI rank 5 · 黑河界]
       ═══════════ 楚 河   汉 界 ═══════════
row 5: . - . - . - . - . - . - . - . - .   [UCCI rank 4 · 红河界]
row 6: P - . - P - . - P - . - P - . - P   [UCCI rank 3]
row 7: . - C - . - . - . - . - . - C - .   [UCCI rank 2]
row 8: . - . - . - . - . - . - . - . - .   [UCCI rank 1]
row 9: R - N - B - A - K - A - B - N - R   [UCCI rank 0 · 红底线]
红方纵线: 九  八  七  六  五  四  三  二  一  (右->左)
```

### 1.2 棋子整型编码与 FEN 字符映射
- `EMPTY = 0`
- 红方（`> 0`，FEN 大写）：
  - `R_KING = 1` (`K`, 帅)
  - `R_ADVISOR = 2` (`A`, 仕)
  - `R_ELEPHANT = 3` (`B`, 相)
  - `R_HORSE = 4` (`N`, 马)
  - `R_ROOK = 5` (`R`, 车)
  - `R_CANNON = 6` (`C`, 炮)
  - `R_PAWN = 7` (`P`, 兵)
- 黑方（`< 0`，FEN 小写）：`B_KING = -1` (`k`, 将) ... `B_PAWN = -7` (`p`, 卒)。
- **标准初始 FEN**（冻结）：
  `rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1`
  - 轮走方字段：`w` = 红方（`RED = +1`），`b` = 黑方（`BLACK = -1`）（同时解析兼容 `r` 作为红方别名，输出统一用 `w` / `b`）。
  - 第 5 字段：`no_capture_plies`（半回合无吃子计数）；第 6 字段：`fullmove_number`（从 1 起）。

### 1.3 纯整数 `Move` 编码与 UCCI 互转
- **规范走法整型编码（14-bit 纯数据，无额外位污染）**：
  ```python
  def encode_move(from_sq: int, to_sq: int) -> int:
      return (from_sq & 0x7F) | ((to_sq & 0x7F) << 7)

  def move_from_sq(move: int) -> int:
      return move & 0x7F

  def move_to_sq(move: int) -> int:
      return (move >> 7) & 0x7F
  ```
  - 合法范围：`0 <= from_sq <= 89`, `0 <= to_sq <= 89`, `from_sq != to_sq`。
  - 引擎内部 `make_move(move) -> UndoToken` 自行记录被吃子 `captured`、历史哈希与计数，`undo_move(token)` 精确还原，策略绝不会因填错 captured bits 导致非法走法。
- **UCCI 坐标映射**：
  - `file_char = chr(ord('a') + col)`（`a..i`）
  - `rank_char = str(9 - row)`（`0..9`，红底线 `row=9 -> '0'`，黑底线 `row=0 -> '9'`）
  - 例：红炮二平五（`(7,7) -> (7,4)`）对应 `h2e2`；红马八进七（`(9,1) -> (7,2)`）对应 `b0c2`。

### 1.4 中文纵线记谱规则（完整消歧）
- 红方纵线从右到左编号为 `一二三四五六七八九`（`col 8 -> 一`, `col 0 -> 九`），移动格数/目标纵线用汉字 `一~九`。
- 黑方纵线从左到右编号为 `123456789`（`col 0 -> 1`, `col 8 -> 9`），移动格数/目标纵线用阿拉伯数字 `1~9`。
- 动作字：`平`（同行）、`进`（向敌方底线移动）、`退`（向己方底线移动）。
  - 直线子（帅将车炮兵卒）：`进/退` 接移动步数，`平` 接目标纵线；
  - 斜线子（仕士相象马）：`进/退` 接目标纵线。
- **同纵线多子消歧**（按向敌方底线方向排序，最靠近敌底线者为前）：
  - 同线 2 子：`前` / `后` + 棋子名（如 `前马进七`）；
  - 同线 3 兵/卒：`前` / `中` / `后` + `兵`/`卒`；
  - 同线 4–5 兵/卒：`一` / `二` / `三` / `四` / `五`（红）或 `1`..`5`（黑）+ `兵`/`卒`（或同线多列双兵时按国标“前/后+纵线”）。

---

## 2. 规则裁判、终局 `ReasonCode` 与 `perft` 门禁

### 2.1 合法着与 `perft` 门禁政策
- **合法着定义**：满足中国象棋七子走法（含蹩马腿、塞象眼、不过河相、九宫帅仕、炮隔一子打子、兵未过河直进/过河横进不退），且走完后满足：① 己方将帅不被对方任何子攻击；② 红帅与黑将不同列或同列中间至少隔 1 子（排除飞将/将帅照面）。
- **`perft` 验收策略**：Phase 1 实现 `perft(board, depth)` 并输出标准初始 FEN 的根节点 44 步分支分解及深度 `1..4` 节点总数，同时运行独立交叉验证脚本核对节点数（标准中国象棋初始局面参考值须由独立参考实现或强引擎复核后固化至 `tests/fixtures/perft_reference.json`，作为版本化回归 fixture）。

### 2.2 终局 `ReasonCode` 枚举与严格裁决优先级
引擎每完成一步合法着后按以下**固定优先级**裁决终局（绝不笼统只返回 `"draw"`）：

| 优先级 | `reason_code` | 胜方判定 | 触发条件 |
| :---: | :--- | :--- | :--- |
| 1 | `ILLEGAL_MOVE_LOSS` | 对手胜 | 策略/客户端返回非法走法且无法通过协议恢复 |
| 2 | `TIMEOUT_LOSS` | 对手胜 | 超过硬超时红线或累计超时熔断（按规则可配判负或降级，竞技场默认判负） |
| 3 | `STRATEGY_ERROR_LOSS` | 对手胜 | 策略运行异常/AST 违禁/沙箱进程崩溃超过容忍阈值 |
| 4 | `RESIGNATION` | 对手胜 | 人类或协议主动认输 |
| 5 | `CHECKMATE` | 走子方胜 | 对手无任何合法走法，且对手当前处于被将军状态 |
| 6 | `STALEMATE_LOSS` | 走子方胜 | 对手无任何合法走法，且对手未被将军（**中国象棋困毙判负**） |
| 7 | `PERPETUAL_CHECK_LOSS` | 非长将方胜 | 同一 `(zobrist_hash, side_to_move)` 出现达到 `repetition_limit`（默认 3 次），且循环区间内一方每步均将军对方而另一方非每步将军 |
| 8 | `PERPETUAL_CHASE_LOSS` | 非长捉方胜 | 开启 `enable_perpetual_chase_loss` 时，三次重复循环内经行为证据规则表判定单方持续捉同一无根大子（车/马/炮/过河兵）且不在禁止豁免（长兑/将帅捉/兵捉）内；未知复杂棋例降级为 `REPETITION_DRAW` |
| 9 | `NATURAL_LIMIT_DRAW` | 和棋 | `no_capture_plies >= natural_limit_plies`（默认 `120`，即 60 回合无吃子；仅吃子重置，可选配置兵过河重置） |
| 10 | `INSUFFICIENT_MATERIAL_DRAW` | 和棋 | 双方均无进攻子力（无车、马、炮，且无兵/卒；或按规则表双方仅剩无法成杀子力组合） |
| 11 | `REPETITION_DRAW` | 和棋 | 达到 `repetition_limit` 且不满足单方长将/规则表长捉（含双方互将、长兑、闲着循环、未知复杂棋例） |
| 12 | `MAX_PLIES_DRAW` | 和棋 | `ply >= max_plies`（默认 `300` 半回合防极端对局） |
| 13 | `AGREED_DRAW` | 和棋 | 双方协议和棋 |

- **行为证据历史**：引擎每步记录轻量条目 `StepEvidence(zobrist_hash, side, move, is_capture, is_check, attacked_unprotected_targets)`，仅在触发重复候选时执行规则表裁决，常态搜索零额外性能抖动。

---

## 3. 同步策略接口、独立进程沙箱与 AST 资源限额

### 3.1 同步策略基类（服务层异步边界适配）
- 所有 `scripted_ai` 策略统一导出 `class Strategy(BaseXiangqiStrategy)`，核心方法为**纯同步函数**：
  ```python
  class BaseXiangqiStrategy:
      strategy_id: str = "custom"
      display_name: str = "Custom Strategy"

      def __init__(self, config: StrategyInitConfig) -> None: ...
      def reset_game(self, game_id: str, seed: int | None = None) -> None: ...
      def choose_move(
          self,
          observation: FairObservation,
          deadline_monotonic: float,
      ) -> DecisionResult: ...
  ```
- **开放给策略的客观原语（`xiangqi.core.board` / `xiangqi.core.moves`）**：
  - 策略进程内部接收独立创建的 `StandardBoard` 副本（绝非宿主引擎对象引用），支持：
    - `board.squares`（90 格 `list[int]`）、`board.side_to_move`、`board.zobrist_hash`
    - `board.generate_pseudo_legal_moves() -> list[int]`
    - `board.is_legal_move(move: int) -> bool`
    - `board.generate_legal_moves() -> list[int]`
    - `board.generate_capture_moves() -> list[int]`
    - `board.is_in_check(side: int) -> bool`
    - `board.make_move(move: int) -> UndoToken` / `board.undo_move(token: UndoToken) -> None`
  - **严格禁令**：`xiangqi.core` 与 `toolkit` **严禁**包含任何子力分值表、PST、估值函数、Alpha-Beta/MCTS 搜索代码。
- **`FairObservation` 不可变纯数据快照**：
  - `schema_version: str` (`"1.0"`)
  - `game_id: str`, `rule_id: str`, `ply: int`, `side_to_move: int` (`1 | -1`)
  - `fen: str`, `squares: tuple[int, ...]`（90 长度只读元组）
  - `legal_moves: tuple[int, ...]`（纯整数编码列表）
  - `no_capture_plies: int`, `in_check: bool`
  - `position_counts: tuple[tuple[int, int], ...]`（当前无吃子段不可变 `(zobrist_hash, count)` 摘要）
  - `recent_moves: tuple[int, ...]`（近 16 步走法）
  - `time_budget_ms: float`, `hard_timeout_ms: float`
- **`DecisionResult` 结构**：
  - `move: int`（必填，纯整数编码）
  - `elapsed_ms: float`（由 supervisor 测量覆盖，不信任策略自报）
  - `timed_out_soft: bool`, `timed_out_hard: bool`, `used_fallback: bool`
  - `source: Literal["human", "scripted", "realtime_llm", "fallback"]`
  - `search_depth: int | None`, `nodes_searched: int | None`, `eval_cp: int | None`, `pv: list[str]`（可选遥测，UCCI 列表）
  - `reasoning_summary: str | None`, `utterance: str | None`（**`scripted_ai` 四层强校验必须为 `None`**）
  - `strategy_version: str | None`, `audit_id: str`

### 3.2 独立进程硬超时沙箱（`ProcessSandboxSupervisor`）
- **全面弃用 `signal.setitimer`**。批量模拟与人机对弈的不可信策略统一通过 `ProcessSandboxSupervisor` 运行在**独立短生命周期子进程**（`multiprocessing` `spawn` 上下文）：
  1. **静态 AST 审计（加载前执行）**：
     - 源码体积 `<= 256 KB`、AST 节点数 `<= 15,000`、AST 最大嵌套深度 `<= 64`、单字面量/集合常量长度 `<= 4,096`；
     - 严格导入白名单：`math`, `random`, `time`, `collections`, `array`, `heapq`, `bisect`, `functools`, `itertools`, `typing`, `dataclasses`, `enum`, `copy`, `xiangqi.core.*`, `xiangqi.players.base`, `xiangqi.players.scripted.base`, `xiangqi.players.scripted.toolkit`；
     - 拦截所有危险内置（`eval`, `exec`, `compile`, `open`, `__import__`, `globals`, `locals`, `vars`, `getattr`, `setattr`, `delattr`, `breakpoint`, `input`）及敏感 dunder 属性访问（`__class__`, `__bases__`, `__mro__`, `__subclasses__`, `__globals__`, `__code__`, `__builtins__`, `__dict__`）；
     - 严禁导入 `xiangqi.players.scripted.baselines` 或 `strategies.*`。
  2. **子进程资源上限**：启动 worker 后设置 `RLIMIT_AS`（默认 512MB）、`RLIMIT_NOFILE`（64）、`RLIMIT_CPU` 兜底；每局使用独立干净实例（避免跨局内存与全局缓存污染）。
  3. **父进程 Monotonic Watchdog**：
     - 每次请求发送纯数据 `FairObservation`（IPC 管道），父进程按 `deadline = time.monotonic() + hard_timeout_ms / 1000.0` 等待；
     - 超过 `time_budget_ms` 但未超 `hard_timeout_ms` 记为 `timed_out_soft=True`（遥测统计，仍采纳合法走法）；
     - 超过 `hard_timeout_ms`（默认 `max(budget * 3.0, budget + 250ms)`）：父进程立即 `terminate()` → 宽限 50ms → `kill()` 销毁 worker，标记 `timed_out_hard=True`，彻底杜绝死循环卡死！
  4. **父进程二次合法性验证**：收到返回的纯整数 `move` 后，宿主引擎强制校验 `move in legal_moves`，非法则记 `ILLEGAL_MOVE_LOSS` 或按模式触发降级。

---

## 4. 插件化规则装配与揭棋隔离边界

### 4.1 `XiangqiRuleOptions`（`/api/meta` 自描述 Schema）
- 默认预设：`standard_xiangqi`（国标竞赛中国象棋），支持前端按 `/api/meta` 返回的元数据自动渲染「规则细项装配」抽屉：
  - **基础规则**：`initial_fen`（默认标准 FEN）、`stalemate_is_loss`（默认 `true`）、`flying_general_forbidden`（默认 `true`）
  - **重复与禁着**：`repetition_limit`（默认 `3`）、`enable_perpetual_check_loss`（默认 `true`）、`enable_perpetual_chase_loss`（默认 `true`）
  - **限着与死和**：`natural_limit_plies`（默认 `120`）、`pawn_cross_resets_limit`（默认 `false`）、`insufficient_material_draw`（默认 `true`）、`max_plies`（默认 `300`）
  - **计时与让子**：`time_control_mode`（`per_move_budget` / `fischer_clock` / `unlimited`）、`move_time_budget_ms`（默认 `100`）、`hard_timeout_ms`（默认 `500`）、`allow_undo`（人机模式默认 `true`，全 AI 模式 `false`）、`handicap_preset`（`none` / `left_horse` / `right_horse` / `two_horses` / `left_rook`）
- 另置预设：`endgame_tactics`（从 `configs/openings/tactics_endgame_v1.json` 载入残局）、`handicap_xiangqi`（让子局）。

### 4.2 揭棋（`jieqi`）二期隔离规范（Phase 3 实施，MVP 不侵入热路径）
- `StandardBoard.make_move / undo_move` 保持 100% 零分支纯净实现；
- Phase 3 新增揭棋时，先冻结变体细则（暗子按原位走法首步翻开真身、被吃暗子仅吃方/双方可见选项、翻开后仕象允许过河选项、暗子不构成飞将、固定随机种子洗牌映射、仅开放内置/实时 LLM 控制器），由外层 `JieqiAdapter` 维护真身映射，AI 公平观测统一将暗子脱敏为 `R_HIDDEN=8 / B_HIDDEN=-8`，透视暗子仅通过 `CheatVisionService` 向授权人类下发并记入 `CheatUsedEvent`。

---

## 5. REST API 与 WebSocket 实时通信契约（Phase 0 冻结）

> 后端默认监听 `http://127.0.0.1:8000`；前端 Vite 开发服务器通过 `/api` 和 `/ws` 代理转发至 `127.0.0.1:8000`（生产环境可由 FastAPI 直接托管或反代）。

### 5.1 统一错误响应格式与错误码表
所有非 2xx HTTP 错误与 WS `error` 事件采用统一结构：
```json
{
  "error": {
    "code": "ILLEGAL_MOVE",
    "message": "走法 h2e2 在当前局面不合法",
    "details": {}
  }
}
```
标准错误码：`SESSION_NOT_FOUND`、`INVALID_RULE_CONFIG`、`RULE_CONFLICT`、`STRATEGY_NOT_FOUND`、`CHAT_FORBIDDEN_FOR_SCRIPTED`、`NOT_YOUR_TURN`、`ILLEGAL_MOVE`、`UNDO_NOT_ALLOWED`、`CHEAT_NOT_ALLOWED`、`GAME_ALREADY_FINISHED`、`DUPLICATE_ACTION`、`INVALID_FEN`、`REPLAY_NOT_FOUND`、`INTERNAL_ERROR`。

### 5.2 REST Endpoints（MVP Phase 1 必交付）

| Method | Path | 说明 | 核心请求/响应字段 |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/health` | 健康检查 | `{ "status": "ok", "version": "0.1.0", "python": "3.14.x" }` |
| `GET` | `/api/meta` | 玩法预设、规则细项元数据、可用策略、内置开局与残局题库 | `{ "schema_version": "1.0", "rules": [...], "rule_options_schema": [...], "strategies": [...], "openings": [...], "tactics": [...] }` |
| `POST` | `/api/rules/validate` | 校验 `rule_id + rule_overrides` 合法性与冲突 | Req: `{ "rule_id", "rule_overrides" }` -> Res: `{ "valid": bool, "resolved_options": {...}, "warnings": [...], "errors": [...] }` |
| `POST` | `/api/sessions` | 创建对局会话 | Req: `CreateSessionRequest`（`rule_id`, `rule_overrides`, `mode`, `red`, `black`, `pace`, `seed`, `initial_fen`, `allow_cheats`）-> Res: `{ "session_id", "snapshot": SessionSnapshot }` |
| `GET` | `/api/sessions` | 列出活跃会话 | `{ "sessions": [SessionSummary, ...] }` |
| `GET` | `/api/sessions/{session_id}` | 获取完整当前快照（用于页面刷新/断线恢复） | `SessionSnapshot` |
| `DELETE` | `/api/sessions/{session_id}` | 停止并销毁会话 | `{ "deleted": true }` |
| `POST` | `/api/sessions/{session_id}/start` | 启动/恢复对局循环 | `{ "status": "running" }` |
| `POST` | `/api/sessions/{session_id}/move` | 人类落子（支持幂等 `client_action_id`） | Req: `{ "ucci": "h2e2", "client_action_id": "uuid" }` -> Res: `{ "accepted": true, "seq": 12 }` |
| `POST` | `/api/sessions/{session_id}/undo` | 人类悔棋（默认回退至己方上次决策前） | Req: `{ "steps": 2 }` -> Res: `{ "snapshot": SessionSnapshot }` |
| `POST` | `/api/sessions/{session_id}/resign` | 人类认输 | Req: `{ "side": "RED" }` -> Res: `{ "snapshot": SessionSnapshot }` |
| `POST` | `/api/sessions/{session_id}/advisor` | 按需请求本地算法军师建议（Phase 3 扩展 `llm`/`hybrid`） | Req: `{ "engine": "local_algo", "candidate_ucci": null, "depth": 3 }` -> Res: `AdvisorSuggestion` |
| `GET` | `/api/replays` | 列出 `data/replays/` 历史录像清单 | `{ "replays": [ReplayListItem, ...] }` |
| `GET` | `/api/replays/{replay_id}` | 加载完整回放头与事件流 | `{ "header": ReplayHeader, "events": [GameEvent, ...], "pgn": "..." }` |
| `GET` | `/api/arena/summary` | 获取最新竞技场汇总榜单（Phase 6 填充，MVP 返回空结构不报错） | `{ "available": bool, "updated_at": str | null, "leaderboard": [...], "h2h_matrix": [...], "highlights": [...] }` |

> **Phase 3 预留 REST 扩展**：`/api/llm/profiles`（脱敏 CRUD）、`/api/llm/test`（一键测通）、`/api/sessions/{id}/review`（结算页「AI 复盘本局」）。

### 5.3 核心数据结构（前后端严格对齐）

#### `SeatConfig`
```json
{
  "side": "RED",
  "name": "master",
  "kind": "human",
  "strategy_id": null,
  "llm_profile": null,
  "prompt_mode": "none",
  "decision_preset_id": null,
  "decision_prompt_override": null,
  "chat_enabled": false,
  "persona_id": null,
  "chat_style_override": null,
  "move_time_budget_ms": 100
}
```
- `kind`: `"human" | "scripted_ai" | "realtime_llm"`
- **四层禁言门控**：当 `kind == "scripted_ai"` 时，若传入 `chat_enabled: true`，在 Pydantic 模型校验、API 创建接口、控制器初始化与事件总线写入四处全部拦截，返回 `CHAT_FORBIDDEN_FOR_SCRIPTED`。

#### `SessionSnapshot`（REST 返回 & WS `snapshot` 首包/重连包）
```json
{
  "schema_version": "1.0",
  "session_id": "sess_abc123",
  "status": "waiting | running | paused | finished",
  "mode": "human_vs_ai | ai_vs_ai",
  "rule_id": "standard_xiangqi",
  "resolved_options": { "natural_limit_plies": 120, "move_time_budget_ms": 100 },
  "allow_cheats": false,
  "cheated": false,
  "seq": 14,
  "ply": 14,
  "fen": "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1",
  "squares": [ -5, -4, -3, -2, -1, -2, -3, -4, -5, 0, "...90 ints..." ],
  "side_to_move": "RED",
  "in_check": false,
  "no_capture_plies": 0,
  "legal_moves_ucci": ["h2e2", "b0c2"],
  "last_move": { "ucci": "h2e2", "chinese": "炮二平五", "from_sq": 70, "to_sq": 67, "captured": 0 },
  "captured_by_red": [],
  "captured_by_black": [],
  "eval_cp": 25,
  "red": { "side": "RED", "name": "master", "kind": "human", "total_time_ms": 0, "avg_ms": 0, "timeouts": 0, "fallbacks": 0 },
  "black": { "side": "BLACK", "name": "AB-D3 标尺", "kind": "scripted_ai", "strategy_id": "baseline_ab_d3", "total_time_ms": 420, "avg_ms": 60, "timeouts": 0, "fallbacks": 0 },
  "pace": { "mode": "slow", "delay_ms": 600, "paused": false },
  "moves_history": [
    {
      "ply": 1,
      "side": "RED",
      "ucci": "h2e2",
      "chinese": "炮二平五",
      "from_sq": 70,
      "to_sq": 67,
      "captured": 0,
      "in_check": false,
      "elapsed_ms": 12.4,
      "eval_cp": 32,
      "fen_after": "...",
      "search_depth": 3,
      "nodes_searched": 2140,
      "pv": ["h2e2", "h9g7"]
    }
  ],
  "chat_messages": [],
  "settlement": null
}
```
- `settlement`（终局后非空）：
  ```json
  {
    "winner": "RED | BLACK | DRAW",
    "reason_code": "CHECKMATE",
    "reason_text": "红方将死黑方",
    "total_plies": 68,
    "cheated": false,
    "replay_id": "session_20261201_abc123",
    "red_stats": { "avg_ms": 48.2, "p99_ms": 94.1, "timeouts": 0, "fallbacks": 0, "prompt_tokens": 0, "completion_tokens": 0 },
    "black_stats": { "avg_ms": 51.0, "p99_ms": 98.5, "timeouts": 0, "fallbacks": 0, "prompt_tokens": 0, "completion_tokens": 0 }
  }
  ```

### 5.4 WebSocket 协议（`/ws/sessions/{session_id}`）
- **连接与断线恢复**：客户端连上 `/ws/sessions/{session_id}` 后，服务端立即推送一条 `type: "snapshot"` 完整状态包（携带当前 `seq`）；重连时自动全量对齐，绝不丢步。
- **服务端 → 客户端事件注册表（均含 `schema_version`, `seq`, `ts_ms`, `type`, `payload`）**：
  1. `snapshot`：`SessionSnapshot` 完整状态
  2. `move_applied`：单步走子结果（含 `move_record`、`fen`、`squares`、`side_to_move`、`in_check`、`legal_moves_ucci`、`eval_cp`、`captured_by_red`/`black`、`no_capture_plies`）
  3. `pace_updated`：`{ "paused": bool, "delay_ms": int, "mode": "slow" | "fast" }`
  4. `thinking_started`：`{ "side": "RED" | "BLACK", "name": str }`
  5. `chat_message`：`{ "side": "RED" | "BLACK", "name": str, "text": str, "ply": int }`（仅 `realtime_llm` 且 `chat_enabled=true`）
  6. `advisor_result`：`{ "request_id": str, "engine": str, "best_ucci": str, "best_chinese": str, "eval_cp": int, "pv": [...], "candidates": [...], "analysis_text": str | null }`
  7. `cheat_event`：`{ "action": str, "ply": int, "details": {} }`（审计事件）
  8. `game_finished`：`{ "settlement": Settlement }`
  9. `error`：`{ "code": str, "message": str, "client_action_id": str | null }`
- **客户端 → 服务端控制指令**：
  1. `{ "type": "start" }`
  2. `{ "type": "pause" }` / `{ "type": "resume" }` / `{ "type": "step_once" }`
  3. `{ "type": "set_pace", "delay_ms": 600 }`（范围 `100..3000`）
  4. `{ "type": "human_move", "ucci": "h2e2", "client_action_id": "uuid" }`
  5. `{ "type": "undo", "steps": 2, "client_action_id": "uuid" }`
  6. `{ "type": "resign", "side": "RED" }`
  7. `{ "type": "request_advisor", "request_id": "uuid", "engine": "local_algo", "candidate_ucci": null }`

---

## 6. 回放文件与日志安全规范

- **JSONL 回放文件**：写入 `data/replays/<replay_id>.jsonl`，第 1 行为 `ReplayHeader`：
  ```json
  {
    "type": "replay_header",
    "schema_version": "1.0",
    "replay_id": "session_...",
    "created_at": "2026-12-01T21:10:00Z",
    "seed": 42,
    "rule_id": "standard_xiangqi",
    "config_hash": "sha256:...",
    "resolved_options": {},
    "initial_fen": "...",
    "red": { "name": "...", "kind": "...", "strategy_id": "...", "strategy_sha256": "..." },
    "black": { "name": "...", "kind": "...", "strategy_id": "...", "strategy_sha256": "..." }
  }
  ```
  后续每行为单调递增 `seq` 的不可变 `GameEvent`；单文件体积上限 `10 MB`（批量模拟仅对精选/高光或显式开启 `--save-replays` 时写全量 JSONL，避免磁盘爆炸）。
- **密钥与日志脱敏**：任何 API Key 仅存 `configs/llm_secrets.local.yaml`（`0600` + `.gitignore`）或本机 `/home/master/data/api/*.env` 内存加载，严禁写入日志、快照、回放或前端明文响应。
