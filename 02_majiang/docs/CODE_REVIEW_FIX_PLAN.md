# Code Review 分析与后续修复方案（Remediation Plan）

> 来源：Codex 只读深度 Code Review 报告（45/45 现有测试通过基础上发现的架构、安全隔离、规则边界、前端交互与工程健壮性问题）。  
> 目标：在执行修改前完成逐条核实与去伪存真，并制定分批次、可回归验证的完整修复路线。

---

## 一、审查结论复核与甄别说明

经逐条对照源码与真实麻将规则核验，报告中 **95% 以上的问题属于高价值实锤漏洞或真实瑕疵**，仅有一项需结合四川麻将规则准确界定：

- **关于 `[P0-2]` 七对校验的规则甄别**：
  - 报告举反例 `["1W"]*4 + ["2T"]*4 + ["3B"]*4 + ["EW"]*2`（4 种牌共 14 张）。在**四川血战到底**中，4 张相同牌合法构成 2 个对子，上述手牌属于高番牌型 **三龙七对**（4+4+4+2 = 7 对，在 108 张川麻中为纯序数牌三龙七对）。
  - 真正的问题在于两点：① 当前代码未区分 **支持龙七对** 与 **严格 7 种不同对子（不可四张拆两对）** 的可装配开关；② 结合 `[P1-4]`、`[P1-8]`，番型未显式区分为「暗七对 / 龙七对 / 双龙七对 / 三龙七对」，且严格七对模式下的向听数计算需按不同牌种数修正。
  - **结论**：将 `[P0-2]`、`[P1-4]`、`[P1-8]` 合并作为规则精细化项一并修复，增加 `allow_dragon_seven_pairs` 开关（川麻默认 `true`，允许装配关闭为严格 7 种对子）并补全多龙七对命名与向听公式。

其余 **7 项 P0、18 项 P1、5 项 P2 均为实锤真问题**，全部纳入本次修复计划。

---

## 二、分批次修复路线图（Batch A → Batch D）

为避免改动面过大引起回归混乱，按 **安全与架构阻断 → 麻将规则与装配正确性 → AI 与会话健壮性 → 前端交互与工程优化** 分为 4 个独立可验证的批次：

### Batch A：安全隔离、权限防绕过与循环导入修复（P0 核心阻断）

| 对应编号 | 问题摘要 | 涉及文件 | 具体修复方案 |
| :--- | :--- | :--- | :--- |
| **P0-1** | `core` ↔ `analytics` 循环导入 | `core/__init__.py`、`analytics/__init__.py`、`core/engine.py` | 将 `RoundSettlement` 独立为无循环依赖的数据模块（或放入 `core/settlement.py` 并由 `analytics/settlement.py` 重导出）；移除 `core/__init__.py` 与 `analytics/__init__.py` 的顶层循环 eager import。验证 `python -c "import majiang.core.state"` 零报错。 |
| **P0-3** | 暗杠 `gang_an` 牌面泄漏给 AI 与公平军师 | `core/state.py`、`cheat/advisor.py`、`players/realtime_llm/prompt_builder.py` | 在 `TableState` 新增 `project_melds_for_viewer(viewer_seat, omniscient=False)`：他家 `gang_an` 对非本人公平视角统一脱敏为 `["BACK"]*4`；`build_fair_observation` 对 `melds`、`win_records` 执行深拷贝；公平模式 `DecisionAdvisor` 只从脱敏后的公开副露统计可见牌。 |
| **P0-4** | REST/WS 视角越权读取他家手牌 | `api/app.py`、`api/session.py` | 收口单一权威授权方法 `resolve_authorized_perspective(requested)`：有 `human_seat` 且 `allow_cheats=False` 时，REST 与 WS 无论传 `god` 还是 `seat_N` 均强制锁定为 `f"seat_{human_seat}"`；REST `GET /api/sessions/{id}` 默认视角改为 `None`（走 `default_perspective()`）；有人机且 `allow_cheats=True` 时，切视角至他家/上帝视角同步校验权限并记录 `cheat_used=True`。 |
| **P0-5** | 事件流向公平客户端泄漏摸牌、暗杠、换三张牌面 | `api/session.py`、`api/app.py` | 区分**完整事件（仅落 JSONL 回放）**与**投影事件（发往客户端）**：实现 `project_event_for_perspective(evt, persp)`，对非本人且非上帝视角脱敏 `draw.tile`、`gang_an.tile` 及 `swap_three` 他家换牌明细；同时禁止在未完赛的公平人机局通过 `/api/replays/{filename}` 偷读当前局录像。 |
| **P0-7** | 军师接口绕过权限直接启用全知模式 | `api/app.py`、`api/session.py` | `refresh_advice()`、REST `/advice` 和 WS `request_advice` 严格校验 `allow_cheats and cheat_permissions.enabled and cheat_permissions.decision_advisor`；全知模式强制同时校验 `cheat_permissions.advisor_omniscient`，拒绝客户端参数私自提权。 |
| **P0-8** | 重复/缺失 seat ID 与多 human 席位 | `api/schemas.py` | 在 `CreateSessionRequest` 模型校验中强制要求 `{s.seat for s in seats} == {0, 1, 2, 3}` 且 `human` 席位数量 `<= 1`（否则返回 422）。 |
| **P1-17** | `rule_id` 规则路径穿越风险 | `rules/assembler.py`、`api/app.py` | 校验 `rule_id` 仅允许安全标识符 `^[a-z0-9_-]+$` 且解析后的 `yaml_path.resolve()` 必须位于 `rules_dir.resolve()` 目录内，严禁 `..` 或绝对路径。 |

---

### Batch B：麻将规则正确性与全项自由装配闭环（P0 + P1 规则核心）

| 对应编号 | 问题摘要 | 涉及文件 | 具体修复方案 |
| :--- | :--- | :--- | :--- |
| **P0-6** | 抢杠胡未正确回滚补杠牌、误写入弃牌河 | `core/engine.py`、`core/state.py` | 补杠发生抢杠胡时：**绝不追加到 `state.discards[seat]`**；取消补杠并将被抢的第 4 张牌明确归入 `state.rule_state["robbed_tiles"]`（或恢复归属模型并计入 `total_tile_count()` 保证 108/136 张守恒），单独发射 `rob_gang` 事件，保证弃牌河与回放真实无伪造弃牌。 |
| **P0-2 / P1-4 / P1-8** | 七对规则选项、多龙七对番型与向听公式 | `core/hand_eval.py`、`rules/options.py`、`rules/components/sichuan.py` | 1) 新增 `allow_dragon_seven_pairs` 选项（默认 `true`）；关闭时 `is_seven_pairs` 强制要求 7 种不同对子（`len(counts) == 7`）。<br>2) 显式区分并命名 **暗七对 / 龙七对 / 双龙七对 / 三龙七对**。<br>3) `estimate_shanten` 统计 `melds` 中的缺门牌（若副露含缺门则直接判不可胡高惩罚），并修正七对向听公式（含不同牌种约束）。 |
| **P1-1** | 同花色换三张空合法动作防御 | `rules/components/sichuan.py`、`players/scripted/*.py` | `_build_swap_actions` 若在极端自定义状态下无任一花色 `>= 3` 张，自动安全降级为任意 3 张组合并记录警告，永不 `IndexError`。 |
| **P1-2** | `assemble_from_dict` 动态装配触发不一致 | `rules/assembler.py` | 只要识别为 `sichuan_blood`（或 `sichuan_blood_scoring`），无条件统一执行 `SichuanRuleOptions` 规范化与动态装配（不再依赖 `overrides is not None` 或特定字段存在）。 |
| **P1-3** | `allow_chi` 死配置与前端番数缺口 | `rules/options.py`、`configs/rules/sichuan_blood.yaml` | 从 `SichuanRuleOptions` 中移除未生效的 `allow_chi` 死配置；在 `get_sichuan_option_schema()` 中补齐 `initial_points`、`flower_pig_multiplier` 以及核心番型自定义番数 `fan_rules.*.fan`，实现前后端 100% 对齐。 |
| **P1-5** | `gang_shang_hua_rule="as_dianpao"` 误叠加自摸奖励 | `rules/components/sichuan.py` | 分离「牌型来源」与「付款方式」：当点杠开花按点炮包赔结算时，不再向 `evaluate_hand_fan` 传入 `zimo=True`，不额外叠加自摸加番或自摸加底。 |
| **P1-6** | 海底炮被误记为「海底捞月」 | `core/engine.py`、`rules/components/sichuan.py` | 区分 `haidi_zimo`（海底捞月）与 `haidi_pao`（海底炮），评分项与事件明细分别准确命名。 |
| **P1-7** | `max_fan=0` 时查花猪硬编码 16 倍 | `rules/options.py`、`rules/components/sichuan.py` | 新增显式可装配选项 `flower_pig_multiplier`（默认 `0` 表示跟随 `max_fan`，当 `max_fan=0` 不封顶时使用显式配置值如 `16`），杜绝隐藏魔法数字。 |
| **P1-14** | 偷看牌山未区分杠后牌山尾补牌 | `cheat/vision.py`、`core/state.py`、`core/engine.py` | 在 `TableState.rule_state` 中记录 `next_draw_from_back`，`CheatVisionService` 同时返回 `next_wall_tiles`（山顶顺序）与 `back_wall_tiles`（山尾补杠牌序）及当前下次摸牌端标识。 |

---

### Batch C：AI 预设合并、去硬编码、LLM 重试与会话生命周期健壮性（P1 + P2 后端）

| 对应编号 | 问题摘要 | 涉及文件 | 具体修复方案 |
| :--- | :--- | :--- | :--- |
| **P1-9** | 外部 `preset_id` 未合并 `kind` 与 `chat_enabled` | `api/schemas.py`、`api/session.py` | 建立清晰的三层合并优先级：`席位显式传值 > preset 字段 > 全局默认`（通过 `model_fields_set` 区分显式传值与默认值），合并后二次校验发言门控。 |
| **P1-10** | 残留硬编码台词与默认名称 | `api/session.py`、`players/realtime_llm/config_loader.py`、`frontend/src/pages/LobbyPage.tsx` | 外部发言库缺失时返回空列表（不再偷偷注入硬编码台词）；前端初始化席位名称和默认配置改由 `/api/meta` 的 `ai_defaults` 驱动。 |
| **P1-11** | LLM 超时/网络抖动不按 `max_retries` 重试 | `players/realtime_llm/controller.py` | 区分可重试异常（`TimeoutError` / 瞬态连接错误），支持有限次重试 + 短暂指数退避 + 总时间预算上限（防止单个超时席位拖死 `asyncio.gather`），耗尽后平滑回退兜底策略。 |
| **P1-15** | 人类等待回调创建的后台 Task 未跟踪 | `api/session.py` | `GameSession` 维护 `_bg_tasks: set[asyncio.Task]` 与单飞 `_advice_task`（新等待到来先取消旧刷新任务），`stop()` 时统一取消并清理。 |
| **P1-16** | 僵尸会话不回收 | `api/session.py` | `SessionManager` 记录会话最后活跃时间，提供自动清理已结束且无 WS 订阅者的旧会话机制；前端离开或新建会话时主动清理旧会话。 |
| **P1-18** | 批量模拟阻塞与回放无大小限制 | `api/app.py`、`analytics/recorder.py` | 批量模拟通过 `asyncio.to_thread` 或受限并发信号量保护且设定单次上限；`ReplayRecorder.load()` 增加文件大小/行数上限与分页支持。 |
| **P2-1 / P2-2 / P2-4** | CORS 过宽、逐事件开关文件、暂停与人类等待语义 | `api/app.py`、`analytics/recorder.py`、`core/pace.py` | 收紧默认 CORS 为本机开发白名单（支持 `CORS_ORIGINS` 环境变量覆写）；`ReplayRecorder` 改为可控缓冲/连接管理；明确暂停期间禁用人类提交或自动提示已暂停。 |

---

### Batch D：前端四方交互 Bug 修复、分包优化与全量回归测试（P1 + P2 前端 & QA）

| 对应编号 | 问题摘要 | 涉及文件 | 具体修复方案 |
| :--- | :--- | :--- | :--- |
| **P1-12** | 人类席位非 Seat 0 时无法点击出牌 | `frontend/src/pages/TablePage.tsx`、`CenterBoard.tsx` | **动态视角旋转**：当存在 `human_seat`（无论 0/1/2/3）时，自动以 `baseSeat = human_seat` 旋转桌面四向映射：`下=baseSeat`、`右=(baseSeat+1)%4`、`上=(baseSeat+2)%4`、`左=(baseSeat+3)%4`，同步旋转牌河、罗盘高亮方向与风位标签，确保人类永远稳坐屏幕正下方顺手点牌！ |
| **P1-13** | `any_suit` 换三张前端仍强制同花色 | `frontend/src/pages/TablePage.tsx`、`HumanActionBar.tsx` | 读取 `snapshot.rule_options.swap_three_mode`：`same_suit` 时限定同花色，`any_suit` 时允许任意花色选 3 张，并同步更新操作条提示文案。 |
| **P1-16 (前端)** | WebSocket 断线无自动重连 | `frontend/src/stores/gameStore.ts` | 增加指数退避自动重连（最多 5 次）与断线重连后通过 `init` 快照全量同步状态；开启新会话前主动调用 `DELETE /api/sessions/{oldId}` 释放资源。 |
| **P2-3** | Vite 主 chunk 偏大（842 KB） | `frontend/src/App.tsx`、`vite.config.ts` | 对 `ReplayAndStatsPage`（含 Recharts）使用 `React.lazy` + `Suspense` 动态拆包，并配置 `manualChunks` 拆分 `recharts` / `framer-motion` 第三方库，将首屏主包压至 300KB 以内。 |
| **P2-5** | 补齐安全、规则边界与装配全量自动化测试 | `backend/tests/` | 新增专门测试套件覆盖：循环导入独立验证、暗杠脱敏、REST/WS 越权视角拦截、公平事件脱敏、军师权限校验、重复 seat/多 human 422 拦截、`rule_id` 路径穿越拦截、抢杠胡状态与弃牌河无脏牌、严七对/多龙七对/含缺门副露向听、点杠开花包赔不加自摸、海底炮命名、preset 完整合并与 LLM 超时重试。 |

---

## 三、验收标准（完成全部 Batch A~D 后）

1. `cd backend && uv run python -c "import majiang.core.state"` 独立导入零报错。
2. `cd backend && uv run ruff check src tests` 0 错误。
3. `cd backend && uv run pytest -v` 全部通过（覆盖原有 45 项 + 新增 ~20 项安全/规则/装配专项测试）。
4. `cd frontend && pnpm run build` 0 报错且主 JS chunk `< 500 KB`（无 Vite 大包告警）。
5. 规则装配核对表中所有暴露选项做到 **后端生效 + 前端可配 + 有测试覆盖** 三者 100% 一致。
