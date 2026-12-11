# 03_xiangq（master_象弈坊）· AI 策略中国象棋系统与多模型竞技场完整计划（v2.0 审查修订版）

- **工作根目录**：`/home/master/data/workspace/develop/ai_game/03_xiangq`
- **版本与修订日期**：`v2.0` · 2026-12-01（已完整吸纳 Codex CLI 独立技术审查 [plan_review_report.md](codex/plan_review_report.md) 的全部 **8 项 P0 阻塞修正**、**15 项 P1 改进**与 **MVP 分步收敛策略**）
- **对标基线**：对标 `02_majiang`（`master_雀弈坊`）的产品形态、双轨 AI、插件化规则装配、多赛制评测与中式实景 UI，同时严格适配中国象棋同步高频搜索与双人完全信息博弈特性。

---

## 一、协作分工与工程治理红线（主控 Agent vs Codex CLI）

| 协作角色 | 明确负责范围 | 交付门禁 |
| :--- | :--- | :--- |
| **主控 Agent（亲自负责）** | 1. **Phase 0 全链路契约冻结**：定稿 [ARCHITECTURE.md](docs/ARCHITECTURE.md)（棋盘/走法编码、同步策略接口、裁决 `reason_code`、独立进程沙箱契约、完整 OpenAPI + WS Event Registry + 错误码 + 权限矩阵）。<br>2. **全部前端任务（100% 亲自手写）**：`frontend/` 下 React 19 + TypeScript + Vite 6 + Tailwind v4 全套界面（中式实体棋馆美学、自研 SVG 矢量棋盘与立体木质棋子、慢模拟观战、人工对弈与残局摆盘、录制工作室/1080p 纯净模式、LLM 接入中心、军师与作弊抽屉、结算复盘、回放与天梯看板）。<br>3. **权威评测提示词与代码规则**：编写、Pilot 4 模体检并 SHA-256 冻结 `prompt/scripted_eval_xiangqi_v1.txt`。<br>4. **审查、联调与视频编排**：审阅 Codex CLI 每次交付物与测试报告，执行前后端真机联调、高光复核与后续视频制作。 | 前端每次交付必须通过 `pnpm run build`（`tsc -b && vite build`）及浏览器端到端联调验真。 |
| **Codex CLI（经 `codex-dispatcher` MCP 派发）** | 1. **MVP 后端引擎与规则底座（Phase 1）**：`core/` 高性能棋盘、`Move` 纯整数编码、`pseudo-legal` + 合法过滤、`make/undo`、Zobrist、行为证据重复/长将裁决、FEN/UCCI/中文消歧记谱、`perft` 版本化 fixture 验证与 NPS 基准测试、`rules/` 自动装配与 `standard_xiangqi.yaml`、3 档标尺、独立进程级硬超时沙箱与 AST 资源限额审计、JSONL/PGN 回放、完整 FastAPI + WS 服务。<br>2. **二期能力扩展（Phase 2–3）**：多厂商实时 LLM 客户端（`structured_context` 紧凑 JSON + 服务端重验 `move_index`）、四层发言门控、`always_on`/`on_demand` 线程/进程池隔离军师与作弊审计、揭棋（`jieqi`）独立外层插件。<br>3. **多模型策略生成与大样本模拟（Phase 5–6）**：`gen_xiangqi_strategies.py`（复用本机 `/home/master/data/api/*.env` + 两级组合门禁）、`run_xiangqi_tournament.py`（manifest 先行 + 实测并发 + 断点续跑）、`verify_xiangqi_tournament.py` 独立审计与离线静态语音包脚本。 | 每次派发须通过 `ruff` + `pytest` + 专项契约/基准测试，严禁改动冻结提示词与 AI 策略源码。 |

---

## 二、审查 P0 阻塞项修订闭环总表

以下 8 项在原方案中存在高危隐患，本版全部修订为硬性架构规范并在 Phase 0 契约冻结：

| 编号 | 审查定位的问题 | v2.0 修订落地方案 |
| :--- | :--- | :--- |
| **P0-1** | `perft(1..4)` 数值未绑定初始 FEN、规则口径与权威参考来源 | 冻结初始 FEN `rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1`、飞将+送将均排除的合法着定义，输出根节点合法着分解与版本化 `perft` fixture（经独立参考程序/强引擎交叉复核后才作为锁定 Gate，不预设未核实数字）。 |
| **P0-2** | 长将/长捉延迟到三次重复回溯会漏判/误判 | 状态历史升级为逐回合记录 `(zobrist_hash, side, is_check, chased_targets_evidence)`；优先实现 100% 精确的单方连续长将判负（`PERPETUAL_CHECK_LOSS`），长捉通过规则表 + 黄金棋例库（≥ 30 例）驱动，未知复杂棋例返回 `REPETITION_DRAW`（绝不静默误判负）。 |
| **P0-3** | 自然限着（120 半回合）与无进攻子力边界未闭合 | 明确 `no_capture_plies` 仅由吃子重置（可选配置将军/过河兵是否计入）；建立完整材料表（双将帅仕相、或仅剩不可前进/无攻击力子力判定）与严格终局 `reason_code` 裁决优先级（将死 > 困毙 > 违规/超时 > 单方长将 > 长捉 > 自然限着 > 死和 > 重复和 > 硬步限和）。 |
| **P0-4** | Python 100ms 预算缺乏 NPS 基线，同步/异步混用 | **策略入口统一为同步函数** `choose_move(observation: FairObservation, deadline_monotonic: float) -> DecisionResult`（服务层异步边界统一由线程池/进程池适配器包装）；引擎暴露纯整数 `Move`、`generate_pseudo_legal_moves()` + `is_legal_move()` 与增量 `make/undo`；Phase 1 先跑单核/多核 NPS 基准再锁定最终默认步时。 |
| **P0-5** | `signal.setitimer` 不能用于 FastAPI/线程池硬超时 | **全面弃用 `signal.setitimer`**。所有外部/不可信策略统一运行在 **独立短生命周期 worker 进程**，父进程以 `time.monotonic()` watchdog 监控，硬超时直接 `terminate()/kill()` 销毁并丢弃污染状态；批量赛与人机局共用同一 `ProcessSandboxSupervisor` 协议。 |
| **P0-6** | AST 白名单防不住内存/常量炸弹与对象图泄露 | 静态审计增加：源码字节数上限（256KB）、AST 节点数上限（15,000）、单常量/集合字面量长度上限、最大嵌套深度；运行期设置 `RLIMIT_AS` / `RLIMIT_CPU` / `RLIMIT_NOFILE`；禁止暴露引擎内部 `Board` 引用，仅传不可变纯数据快照 + 沙箱内独立拷贝棋盘，父进程严格重验返回的纯整数 `Move`。 |
| **P0-7** | 揭棋规则未冻结且有热路径污染风险 | **MVP 阶段后置揭棋至 Phase 3**。标准象棋 `StandardBoard` 保持零玩法分支热路径；二期引入揭棋前先冻结独立规范（暗子翻开时机、被吃亮明、仕象过河、飞将、随机映射、仅内置/实时 LLM 支持），通过独立外层 `JieqiAdapter` 实现零侵入隔离。 |
| **P0-8** | Phase 0 前后端契约未细化到字段/事件/错误码级 | Phase 0 一次性在 [ARCHITECTURE.md](docs/ARCHITECTURE.md) 冻结：坐标系/UCCI/中文消歧规则、JSON Schema（`BoardState`/`FairObservation`/`DecisionResult`/`GameEvent`/`ReplayHeader`）、OpenAPI 路由、WS 事件注册表、错误码、幂等键、断线重连快照与权限矩阵。 |

---

## 三、MVP 分步收敛路线图（Phase 0 ~ Phase 7）

遵循评审 P2 建议：**先交付高确定性、零返工的 MVP 全栈闭环（Phase 0 + Phase 1 后端 + Phase 1 前端），再按模块增量叠加双轨 LLM、军师、揭棋与 7 大赛制大样本竞技场**。

```mermaid
flowchart LR
    P0["Phase 0 [主控]<br/>ARCHITECTURE.md 全契约冻结"] --> P1B["Phase 1 后端 [Codex]<br/>标准象棋引擎 + 进程沙箱 + 3标尺 + FastAPI/WS"]
    P0 --> P1F["Phase 1 前端 [主控自写]<br/>React 中式弈棋馆全套界面"]
    P1B --> P1I["Phase 1 联调 [主控]<br/>全栈端到端验收 + NPS基准定档"]
    P1F --> P1I
    P1I --> P2["Phase 2–3 [Codex + 主控前端接入]<br/>实时LLM/四层发言门控 + 线程隔离军师 + 揭棋插件 + 语音包"]
    P2 --> P5["Phase 5 [主控提示词 + Codex跑批]<br/>提示词SHA-256冻结 + 全梯队策略生成 + 组合冒烟门禁"]
    P5 --> P6["Phase 6 [Codex跑批 + 主控审校]<br/>Manifest驱动多赛制大样本 + 独立审计 + 总战报"]
    P6 --> P7["Phase 7 [主控]<br/>纯净录屏 + 可选高燃混剪/复盘成片"]
```

### Phase 0：全链路契约冻结（主控，立即执行）
- 交付 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)、[README.md](README.md)、`.gitignore`。
- 完整覆盖审查报告第 5 节的 12 项契约检查点，作为后端 Codex CLI 与前端主控自研的唯一事实源。

### Phase 1（MVP 全栈闭环）：标准象棋引擎 + 进程沙箱 + FastAPI/WS（Codex）‖ 中式弈棋馆前端（主控自写）

#### 1A · MVP 后端（派发 Codex CLI）
1. **核心引擎（`backend/src/xiangqi/core/`）**：
   - 90 格一维整数数组棋盘（`row 0..9` 黑上红下，`col 0..8`）、纯整数编码 `Move`（`from_sq | (to_sq << 7) | (captured << 14)`）；
   - `generate_pseudo_legal_moves()` + `is_legal_move()` + `generate_legal_moves()` + `generate_capture_moves()` + 增量 Zobrist `make_move / undo_move`；
   - 严格裁判状态机与 `ReasonCode` 枚举：将死（`CHECKMATE`）、困毙判负（`STALEMATE_LOSS`）、单方长将判负（`PERPETUAL_CHECK_LOSS`）、规则表长捉判负（`PERPETUAL_CHASE_LOSS`）、自然限着 120 半回合无吃子（`NATURAL_LIMIT_DRAW`）、双方无进攻子力材料表死和（`INSUFFICIENT_MATERIAL_DRAW`）、三次重复和棋（`REPETITION_DRAW`）、硬步限和（`MAX_PLIES_DRAW`）、违规/超时判负（`ILLEGAL_MOVE_LOSS` / `TIMEOUT_LOSS` / `STRATEGY_ERROR_LOSS`）；
   - 标准 FEN 解析/导出、UCCI 坐标互转、**完整中文纵线记谱引擎**（覆盖红一~九 / 黑 1~9、进退平及同线 2/3/4/5 子前中后消歧）。
2. **规则自动装配（`backend/src/xiangqi/rules/`）**：
   - `RuleRegistry` + `RuleAssembler` + `XiangqiRuleOptions`（18+ 原子开关，支持 `rule_overrides` 与 `/api/meta` 自描述 Schema）；
   - 首发 `configs/rules/standard_xiangqi.yaml`、`configs/rules/endgame_tactics.yaml`、`configs/rules/handicap_xiangqi.yaml`。
3. **同步策略基类、三档标尺与独立进程硬超时沙箱（`backend/src/xiangqi/players/`）**：
   - 同步 `BaseXiangqiStrategy.choose_move(observation, deadline_monotonic) -> DecisionResult`（服务层异步边界适配器包装）；
   - AST 静态安检（模块白名单 + dunder 链拦截 + 源码大小/AST 节点数/常量长度/嵌套深度上限）+ **`ProcessSandboxSupervisor`**（独立 worker 进程、父进程 monotonic watchdog、硬超时 `terminate/kill`、`RLIMIT_AS/CPU/NOFILE`、父进程重验返回纯数据 `Move`）；
   - 3 档内置标尺：`baseline_random`、`baseline_greedy`、`baseline_ab_d3`（含迭代加深与时间截止保护），自动发现 `strategies/xiangqi_v1/*.py`。
4. **初始开局库与残局题库（MVP 先做 20 套平衡开局 + 10 道经典杀法，附引擎多档评估证据 JSON）**：
   - `configs/openings/openings_balanced_v1.json`（每套附 `baseline_ab_d3` 对称评估分与去重哈希）；
   - `configs/openings/tactics_endgame_v1.json`（10 道经校验的 1–3 步杀法与经典残局）。
5. **事件溯源回放与 FastAPI/WebSocket 服务（`analytics/` & `api/`）**：
   - `ReplayRecorder`（JSONL 带 `schema_version`、`seed`、规则配置 hash、策略 hash、单调 `seq`、大小上限与可选 gzip；支持最小 PGN 导出）；
   - 完整实现 `docs/ARCHITECTURE.md` 冻结的 REST + WS 接口、`PaceController`（暂停/继续/单步/调速）、断线重连完整快照、幂等 `client_action_id`、人机落子/悔棋/自定义 FEN、本地轻量算法军师提示端点。
6. **硬性验证与基准测试（`tests/`）**：
   - `perft(1..4)` 根节点分支分解与校验测试；
   - 飞将、蹩马腿、塞象眼、困毙、单方长将、黄金长捉棋例、材料死和、自然限着、中文同线消歧单测；
   - AST 恶意脚本（内存炸弹/dunder 越权/死循环）在进程沙箱中 100% 拦截与超时强杀测试；
   - **Python 3.14 NPS 性能基准脚本**（实测 pseudo-legal / make-undo / legal filter / AB-D3 真实速度，为后续步时预算提供硬件依据）；
   - `ruff check` + `pytest` 全绿。

#### 1B · MVP 中式弈棋馆前端（主控 Agent 100% 亲自手写，与 1A 并行）
- 严格对齐 `docs/ARCHITECTURE.md` 冻结的 REST/WS 契约，完全去“AI 后台味”，回归实体中式弈棋馆质感（深胡桃木/墨漆背景 `#140f0b`、宣纸暖木 & 玄铁暗金双棋盘主题、朱砂印章红 `#b91c1c`、鎏金细线 `#d4a853`、`2px–4px` 硬朗微圆角）：
  - **自研 SVG 矢量棋盘与立体棋子组件**（10×9 精准交叉点、九宫斜线、楚河汉界、炮兵星位、自动随红黑翻转的纵线坐标、选中光环、合法落点提示、上一步高亮与走法箭头、将军红脉与绝杀印章、Web Audio 木质落子/吃子/将军/绝杀合成音效）；
  - **一屏主大厅（`LobbyPage`）**：人机实战 / 双 AI 观战切换、玩法与开局/残局/自定义 FEN 选择、红黑两席紧凑名牌条 + 滑出式席位精调抽屉、按 `/api/meta` 自动渲染的「规则细项装配」抽屉、「我的对局预设存档」（localStorage）；
  - **全屏沉浸式棋桌（`BoardPage`）**：44px 极简顶栏（慢模拟暂停/继续/单步/步速/翻转）、全屏高清棋盘 + 立式双色局势条 + 双方吃子盘/计时器、右侧可折叠抽屉（可点击回溯的中文棋谱、事件日志、本地算法军师/作弊开关与审计标识）、**1080p 纯净播控/录制模式**、结算明细弹窗；
  - **录像与天梯看板（`ReplayAndStatsPage`）**：加载后端 JSONL 录像按步复盘、Recharts 局势折线图、预留多模型天梯榜与交手矩阵视图。

---

### Phase 2–3：实时 LLM、四层发言门控、双引擎军师、揭棋二期插件（派发 Codex CLI + 主控前端增量接入）
1. **统一多厂商 LLM 接入中心**：复用 `/home/master/data/api/*.env` 与 `configs/llm_secrets.local.yaml`（`0600` + `.gitignore`），URL 兼容、`<think>` 剥离、`response_format` 降级、脱敏 CRUD 与一键测通。
2. **实时 LLM 对弈与四层发言门控**：
   - `structured_context` 采用**版本化紧凑 JSON**（固定 token 预算 + 编号合法着 + 当前方视角 + 截断近 16 步中文棋谱），服务端强制重验 `move_index`，1 次纠错重试 + 本地兜底；
   - `scripted_ai` 禁言在配置解析、控制器、服务端、事件写入**四层强校验**；外置 `prompt/personas/` 与 `prompt/speech_banks/default.yaml` 零硬编码。
3. **三引擎 AI 军师与严格作弊隔离**：
   - `always_on` / `on_demand` 军师全部放入独立线程/进程池（以 `request_id + deadline` 取消，绝不阻塞 FastAPI loop）；军师默认仅读公平观察，`CheatVision` 独立授权并写入不可变 `CheatUsedEvent`。
   - 结算弹窗接入按需触发的「AI 复盘本局」。
4. **揭棋（`jieqi`）二期独立插件**：先冻结揭棋变体规范（暗子翻开、被吃亮明、仕象过河、飞将、随机种子、仅支持内置/实时 LLM），通过外层 `JieqiAdapter` 接入，零侵入标准象棋热路径；同步解锁揭棋透视作弊。
5. **离线静态中文语音包**：`scripts/gen_xiangqi_voices.py` 生成静态播报语音（将军/吃子/绝杀等）供前端按需加载。

---

### Phase 4–5：权威提示词冻结与全梯队多模型策略生成（主控写提示词 + Codex 写生成器与跑批）
1. **提示词与代码规则（`prompt/scripted_eval_xiangqi_v1.txt`）**：
   - 包含清晰 ASCII 坐标示意图（`row=0` 黑底线、`row=9` 红底线）、纯整数 `Move` 与 `pseudo-legal` / `make_move/undo_move` 精确签名、困毙判负/长将判负防坑提示、不可变历史摘要 `position_counts` 用法、同步 `choose_move(obs, deadline)` 时间管理规范；
   - 4 个 Pilot 模型（`claude_fable_5_2` / `gpt_6_2_astra` / `gemini_4_carbon` / `ds_v4_pro`）体检确认零接口歧义后，**冻结 SHA-256**。
2. **全梯队生成与组合冒烟门禁（`scripts/gen_xiangqi_strategies.py`）**：
   - 覆盖 15–19 款模型（海外 Claude/GPT/Gemini 家族 + 国产 DeepSeek/GLM/Kimi/Qwen/MiniMax + 可选豆包 Seed 2.1）；
   - **严格零人工修改 AI 代码**，仅在网络截断/AST 违规/冒烟失败时整份重抽（最多 2 次，失败稿归档至 `replaced_buggy/`）；
   - **组合冒烟门禁（采纳 P1-11 修正）**：
     - **L1 契约冒烟**：AST + 资源上限审计通过 + 边界单测（将军应着/防困毙/过河兵/零棋盘污染）+ 红黑各 2 盘 `0 errors / 0 hard_timeouts / 100% legal`；
     - **L2 守时与实战冒烟**：用**超时率 `<= 2%` + 硬超时 `0` + 合法着率 `100%` + 分位数耗时区间**替代一刀切 `p99` 误杀，对 `baseline_random` 胜率作为诊断与明显损坏告警指标；同步生成离线 AST 技术栈画像标签（仅作分析，不作晋级门槛）。

---

### Phase 6–7：Manifest 驱动的多赛制大样本模拟、独立审计与视频闭环
1. **开局库与残局库扩容（采纳 P1-10 / P1-15）**：扩充至 60 套均势开局与 30 道杀法题，全部经固定版本强搜索/外部参考棋谱交叉校验评估区间、去重并保存证据 JSON。
2. **Manifest 先行 + 实测并发调度（采纳 P1-12 / P1-13 / P1-14）**：
   - 调度器先生成完整 `tournament_manifest.json`（固化 Python 版本、依赖锁、策略 SHA-256、CPU 亲和性、种子区间、开局分布与期望盘数），并发 worker 数先从 `4` 压测 RSS/CPU/I/O 后定最优值，不把 `<= 10` 当预设结论；
   - **主联赛样本量升级（采纳 P1-9）**：M2 全循环按实测单盘耗时分档——标准档建议 **每对 16–20 盘镜像**（若选 8 盘轻档则在报告中明确标注“粗排”并附 Bootstrap / Bradley-Terry 后验 95% CI 与最小可检测 Elo 差）；
   - 其余 M1（标尺+杀法）、M3（天梯升降级）、M4（淘汰杯）、M5（中外与同厂德比）、M6（魔王挑战+镜像基因）、M7（时间灵敏度 `50/150/400ms` + 让子赛）按需分模块断点续跑；
   - 独立审计脚本 `scripts/verify_xiangqi_tournament.py` 复核全部 manifest 预期盘数、SHA-256、红黑镜像对称与统计指标零偏差，自动导出 Top 10 名场面 JSONL。
3. **人机互动与可选视频剪辑（Phase 7）**：通过前端内置的 **1080p 纯净播控模式** + Playwright 实录高光素材，按需接入 Remotion/FFmpeg 输出高燃混剪或深度复盘片。

---

## 四、关键技术参数与口径速查表（v2.0 锁定）

| 项目 | v2.0 修订后锁定口径 |
| :--- | :--- |
| **策略核心接口** | 同步 `choose_move(observation: FairObservation, deadline_monotonic: float) -> DecisionResult`；异步仅在 API/Session 边界适配 |
| **Move 与搜索原语** | 纯整数编码 `Move`；引擎暴露 `generate_pseudo_legal_moves()` + `is_legal_move()` + `generate_legal_moves()` + `generate_capture_moves()` + 增量 `make_move/undo_move` |
| **硬超时与沙箱** | 独立短生命周期 worker 进程 + 父进程 `monotonic` watchdog + 超时 `terminate/kill` + `RLIMIT_AS/CPU/NOFILE` + AST 资源限额；批量赛与人机局共用同一 supervisor |
| **`perft` 门禁** | 冻结标准初始 FEN 与飞将/送将合法着定义，输出经参考程序复核后的版本化 1–4 层 fixture 与分支分解 |
| **重复 / 长将 / 长捉** | 逐回合记录 `hash + side + 行为证据`；单方长将 100% 判负；长捉由规则表 + 黄金棋例库驱动，未知棋例返回和棋候选 |
| **自然限着与死和** | 默认 120 半回合无吃子重置，完整材料表 + 明确 `ReasonCode` 裁决优先级，全部可经 `XiangqiRuleOptions` 配置 |
| **揭棋（第二玩法）** | MVP 后置至 Phase 3；先冻结变体规范，外层 `JieqiAdapter` 隔离，标准象棋热路径零分支损耗 |
| **LLM 上下文与军师** | 版本化紧凑 JSON + 编号 `move_index` 服务端重验；军师进线程/进程池并用 `request_id + deadline` 取消；`scripted_ai` 四层禁言强校验 |
| **并发与赛制统计** | 从 `workers=4` 实测压测后定并发；Manifest 先行再跑批；M2 推荐 16–20 盘/对并报告 Bootstrap/后验 95% CI |
