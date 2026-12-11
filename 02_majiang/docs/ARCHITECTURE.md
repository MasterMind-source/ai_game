# 系统架构设计（Architecture）

## 0. 确定技术栈

### 后端（`backend/`）
- **语言与环境**：Python 3.11+（推荐 `uv` 管理虚拟环境与依赖）
- **服务与实时通信**：FastAPI + Uvicorn + 原生 WebSocket（推送对局事件流、AI 发言、慢模拟控制、人工交互与作弊浮层）
- **数据建模与配置**：Pydantic v2 + PyYAML（声明式玩法装配配置）
- **实时 LLM 接入**：OpenAI-compatible 异步客户端（`openai` + `httpx`，兼容 OpenAI / DeepSeek / Qwen / Gemini 兼容端点 / 本地 Ollama & vLLM）
- **存储与分析**：JSONL 事件溯源回放（`data/replays/`）+ JSON/Markdown 批量战报（`data/reports/`）
- **测试与规范**：`pytest` + `pytest-asyncio` + `ruff` + `mypy`

### 前端（`frontend/`）
- **核心框架**：React 19 + TypeScript + Vite 6（`pnpm` 管理）
- **样式与图标**：Tailwind CSS v4 + `lucide-react`
- **麻将牌渲染**：自研 **SVG + CSS 矢量麻将牌组件**（高清无损缩放，支持川麻万条筒与标准风箭、定缺灰显、透视半透明、听牌/军师推荐角标）
- **状态管理**：Zustand（低开销承接 WebSocket 高频牌局事件推送）
- **动效与图表**：Framer Motion（出牌/碰杠胡特效、换三张、AI 发言气泡）+ Recharts（批量模拟统计与结算可视化）

## 1. 总体分层架构

```text
+-------------------------------------------------------------------+
|                     Frontend Web UI (React/Vite)                  |
|  [开局与规则装配]  [实时牌桌/慢模拟观战]  [作弊工具箱]  [回放/战报]  |
+---------------------------------+---------------------------------+
                                  | REST + WebSocket (Events / Commands)
+---------------------------------v---------------------------------+
|                      API & Session Layer (FastAPI)                |
|  SessionManager | WS Broadcaster | Human Input Bridge | Cheat API |
+---------------------------------+---------------------------------+
                                  |
+---------------------------------v---------------------------------+
|                      Core Engine (backend/src/majiang)            |
|  +------------------+  +-------------------+  +----------------+  |
|  | GameEngine (FSM) |  | RuleAssembler     |  | PaceController |  |
|  | TableState       |  | RuleRegistry      |  | (Fast / Slow)  |  |
|  | Event Bus        |  | YAML Rule Recipes |  | Pause / Step   |  |
|  +--------+---------+  +-------------------+  +----------------+  |
|           |                                                       |
|  +--------v----------------------------------------------------+  |
|  | Unified PlayerController Interface (4 Seats)                |  |
|  |  - HumanController        (WebSocket 交互, 无发言门控限制)   |  |
|  |  - ScriptedAIController   (代码/启发式策略, 强制禁止发言)    |  |
|  |  - RealtimeLLMController  (LLM 实时决策, 可选开启 AI 发言)   |  |
|  +-------------------------------------------------------------+  |
|                                                                   |
|  +--------------------+  +-------------------------------------+  |
|  | Cheat & Assist     |  | Analytics & Storage                 |  |
|  |  - CheatVision     |  |  - ReplayRecorder (JSONL)           |  |
|  |  - DecisionAdvisor |  |  - SettlementEngine (自动算分/明细)  |  |
|  +--------------------+  |  - BatchSimulationRunner (统计报表) |  |
+--------------------------+----------------------------------------+
```

---

## 2. 七大核心需求的架构保障

### 2.1 对局模式统一：完全模拟（4 AI）与 人工 + 3 AI
- 引擎 `GameEngine` 不关心座位背后是谁，只面向 4 个 `PlayerController` 异步调用 `await controller.decide(observation)`。
- **完全模拟**：4 个座位全部装配为 `ScriptedAIController` 或 `RealtimeLLMController`（支持混排，如 2 个策略 AI vs 2 个实时 LLM AI）。
- **人工 + 3 AI**：通常 0 号位装配 `HumanController`，1~3 号位装配任意组合的 AI。

### 2.2 AI 决策双轨制：提前编写策略 vs 实时做决策
1. **提前编写策略（`players/scripted/`）**：
   - 实现 `BaseScriptedStrategy`，输入 `PlayerObservation`，毫秒级返回合法 `Action`。
   - 支持纯启发式算法、状态评估脚本，也支持由外部 AI 预先生成并注册进策略库的 Python 策略文件（便于做“让不同模型先写代码策略再跑 1000 局 PK”的实验）。
2. **实时决策（`players/realtime_llm/`）**：
   - 将 `PlayerObservation` 压缩成高信噪比结构化上下文 + 带编号的 `legal_actions` 列表，结合 `prompt/decision_system.md` 请求模型输出 JSON。
   - **三层防幻觉与防卡死防线**：
     1. 强制只允许选择 `action_index`（而非自由生成牌名）。
     2. 严格 Schema 与合法索引校验，非法时携带错误提示最多自动重试 1 次。
     3. 超时、接口异常或二次非法时，自动降级到配置的 `fallback_strategy`（并标记 `used_fallback=True` 记入日志）。

### 2.3 AI 发言模式门控（仅限实时决策模式）
- 在配置模型 `SeatConfig.__post_init__`、API 校验层和控制器初始化三处强制校验：
  - `chat_enabled=True` **仅允许** `kind == ControllerKind.REALTIME_LLM`。
  - 纯 AI 模式下（或 `ScriptedAIController`）`chat_enabled` 强制为 `False`，即使误传也会报错拦截。
- **低延迟发言机制**：
  - **伴生发言**：随决策 JSON 一并返回 `utterance`，不增加额外模型调用。
  - **事件插话**（可选）：遇到碰/杠/胡等高光事件时，通过 `ChatPolicy` 检查冷却时间 `cooldown_turns` 和发言概率决定是否插话。
  - 发言统一封装为 `ChatEvent` 广播到前端气泡，并注入其他开启“听发言”的实时 LLM 上下文中（最多保留最近 N 条，防止 token 膨胀）。

### 2.4 多玩法切换与自动装配（Rule Registry + Assembler）
将所有麻将玩法差异拆分为 6 类原子插件：
1. `tile_set`：牌库（136 张标准 / 108 张纯万条筒 / 144 张带花牌）。
2. `setup_phases`：开局阶段钩子管线（空 / 换三张 / 定缺 / 翻宝牌）。
3. `action_rules`：吃碰杠胡合法动作生成与多人抢动作优先级裁决（如胡 > 碰杠 > 吃，一炮多响 vs 截胡）。
4. `win_validator`：胡牌结构判定（3n+2、七对、缺门硬约束、起胡番数门槛）。
5. `scoring`：番型识别与分数转移计算（单局结算、杠钱即时结算、查花猪/查大叫）。
6. `round_flow`：对局结束与连庄策略（一胡即止 vs 血战到底直到剩一家或牌山摸完）。

`RuleAssembler` 读取 `configs/rules/*.yaml`（或前端用户自定义组合），先运行**兼容性规则校验**（例如选择“定缺”必须匹配 108 张纯序数牌、“允许一炮多响”与“截胡”互斥等），校验通过后自动实例化并组装成 `AssembledRuleSet` 注入 `GameEngine`。

### 2.5 对局记录与自动结算
- **事件溯源（Event Sourcing）**：引擎每一次发牌、摸牌、出牌、吃碰杠、胡牌、发言、使用作弊、流局都产出不可变 `GameEvent`，实时追加写入 `data/replays/<match_id>.jsonl`。
- **可复现性**：头部记录 `seed`、完整 `rule_spec` 快照与座位配置，纯策略局给定相同 seed 可 100% 复现。
- **自动结算与统计**：单局结束产出 `RoundSettlement`（各家得分变化、番型明细、点炮/自摸归因、是否作弊标记）；批量模拟后 `BatchSimulationRunner` 自动聚合胜率、场均分、点炮率、平均胡牌巡数、LLM 延迟/Fallback 率等指标。

### 2.6 慢模拟观战（PaceController + Live Stream）
- `PaceController` 解耦执行引擎与播放节奏：
  - `FAST`：零等待，单核可高速跑数千局策略模拟。
  - `SLOW`：每次引擎动作事件后执行 `await pace.wait_tick()`，支持前端动态调节步进间隔（0.2s ~ 5s）、**暂停 / 继续 / 单步推进（Step Once）**。
- 观战模式下，前端通过 WebSocket 实时订阅事件流，并可一键切换观战视角（**上帝全亮视角** / **追踪东/南/西/北任意一家公平视角**），同时可展开查看实时 LLM 的 `reasoning_summary` 思考摘要。

### 2.7 人工 + AI 时的作弊与辅助系统（严格视野隔离）
- **核心红线**：AI 控制器永远只能收到 `TableState.build_fair_observation(seat)`，绝对无法访问 `TableState` 的其他家手牌与牌山。
- **作弊权限隔离**：仅当会话 `allow_cheats=True` 且存在本地 `HumanController` 座位时，后端按 `CheatPermissions` 动态向前端人类通道下发附加字段 `cheat_overlay`：
  1. **透视功能**：实时显示他家手牌（可按座位单独开关）、预览牌山接下来 N 张待摸牌。
  2. **牌效与风险分析**：本地算法实时计算当前手牌向听数、打每张牌后的有效进张数（牌效最优解）、以及点炮危险度提示。
  3. **AI 军师推荐**：一键请求建议动作，可选“公平军师”（只用公开信息，适合学习麻将）或“上帝军师”（结合透视信息给出必胜/避炮路线）。
- 所有作弊开启事件记录为 `CheatUsedEvent`，并在最终战报中标注 `cheated: true`。
