# 04_sl2（九重回响 / 杀戮尖塔 2 AI 爬塔竞技场）· 项目实施计划

> 本项目位于 `/home/master/data/workspace/develop/ai_game/04_sl2`，目标是基于本地独立的杀戮尖塔 2 发行包 `ninefold/`，构建支持**算法快速模拟**与**实时大模型调用**、**Linux + Windows 双平台兼容**、**支持倍速与一键全屏切换**的 AI 爬塔竞技场。

---

## 1. 当前进度与资产清单（截至 2026-12-07）

### 已完成
- **游戏工程克隆与修复**（`04_sl2/ninefold/`）：
  - 已独立克隆自原工程（写时复制，互不干扰），`make sim` 0 警告 0 错误，`make test` 全流程通过；
  - 已修复 `SimFlows.cs` 缺失的三类选牌屏（战斗手牌 `NPlayerHand`、单卡 `NChooseACardSelectionScreen`、卡包 `NChooseABundleSelectionScreen`）、药水忙状态与友方目标、地图可达性校验与 `?` 未知房概率抽取、决策信息补齐、`watch.py` 日志目录与 `Makefile` 清单同步；
  - 已实现并验证**全量解锁**：66/66 时间线 `Revealed`、6 个角色 A10 全解锁、图鉴全解锁（718 卡牌 / 316 遗物 / 69 药水 / 62 事件 / 4 幕 / 107 怪物），默认存档位于 `ninefold/dist/ninefold/userdata/SlayTheSpire2/default/1/modded/profile1/saves/progress.save`。
- **架构设计与两轮代码级技术评审**：
  - 冻结基准技术方案：[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)（v1.0）
  - 宿主协议 0.4 规范：[docs/PROTOCOL_0_4.md](docs/PROTOCOL_0_4.md)
  - 首轮与二轮 Codex 评审报告：[codex/plan_review_report.md](codex/plan_review_report.md)、[codex/plan_review_report_v2.md](codex/plan_review_report_v2.md)

- **当前里程碑（Phase 3）**：游戏通过纯 Godot `SubViewport` 真嵌入非重叠分屏。原生大厅直连本机服务，使用单一入口 `python -m sl2_arena.desktop` 启动，全程无需浏览器。Linux 的 `./run_arena.sh` 和 Windows 的 `run_arena.bat` 调用同一入口。大厅支持同种子双并发锦标赛、可离线复算战报与轻量时间线，历史和榜单可在重启后恢复，嵌入右栏显示同种子成绩。见 [Step 1 分屏验收](codex/step1_subviewport_report.md)、[Step 2 原生大厅验收](codex/step2_native_lobby_report.md)、[Step 3 锦标赛验收](codex/step3_tournament_report.md)。

---

## 2. 分阶段任务清单

### Phase 0.5 · 前置止血与基准模板
- [x] **P0.5-1：2×2 奖励漂移根因排查实验**
  - 用同一预解锁只读模板运行 `{Headless, GUI} × {bootstrap, rpc}` 4 组对照（先复现 `Monster` 调试首房，再测 `Unassigned` 标准进幕）；
  - 在 `RunState` 创建后、首战生成前后、奖励生成前后采集 RNG 各流 `(seed, counter)` 与 `UnlockState` 摘要，定位最早分歧点并修复。
- [x] **P0.5-2：制作三件套只读基准存档模板（`data/userdata.template/`）**
  - `settings.save`：`fullscreen=false`, `window_size=1472x828`, `limit_fps_in_background=false`, `seen_ea_disclaimer=true`（含已初始化 `ModSettings`）；
  - `prefs.save`：`fast_mode="fast"`, `mute_in_background=false`；
  - `progress.save`：全量解锁、无旧局、`enable_ftues=false`。
- [ ] **P0.5-3（部署到 Windows 机器时补验）**：验证同一 `ninefold.sim.dll` 在 Windows 载入、子进程 `APPDATA` 隔离双开、`--force-steam off` 关闭 Steam 云存档。

### Phase 1 · 宿主 Protocol 0.4 + Python 引擎桥接与统一 Agent
- [x] **P1-1：升级 `ninefold.sim` 至 Protocol 0.4**（严格按 `docs/PROTOCOL_0_4.md`）
  - 唯一开局所有者与 `hostPhase`、`bind(0)` 端口回报；
  - 原子 `observe`（引擎合法动作、原生中文描述 `GetDescriptionForPile`、选牌 `selectionScope`、公开视界 vs `includeAudit`）；
  - 版本化幂等 `submit` + 内存动作账本 + `action.status` + 线程安全超时修复；
  - `OnEnded` 终局锁存（`victory`/`defeat`/`abandoned`）+ `AscensionLevel` + Boss 去重计数 + **A10 双 Boss 推进修复**；
  - 受控 `speed.set`（`1.0 / 1.5 / 2.0`）+ `window.mode` + `SimNode` 全屏返回热键事件。
- [x] **P1-2：搭建跨平台 `backend/sl2_arena/`**
  - `rpc/`（TCP 客户端、跨平台进程启动器、`SandboxDirManager`）；
  - `l10n/`（`localization/zhs/*.json` 字典与嵌套模板安全降级）；
  - `agents/`（`HeuristicAgent`、`LLMAgent`、`ReplayAgent`）；
  - 通过 `docs/PROTOCOL_0_4.md` §7 的 6 项强制回归测试（含 `1.0x/1.5x/2.0x` 倍速与 Headless↔GUI 确定性重放）。

### Phase 2 · 可折叠 Web HUD 与一键全屏联动
- [x] **P2-1**：FastAPI REST + `/ws/hud` 服务与单一布局控制器；
- [x] **P2-2**：跨平台 `WindowController`（Linux `NiriWindowAdapter` + Windows `Win32WindowAdapter`）；
- [x] **P2-3**：React 前端 `/hud`（右侧：选手名牌/倍速暂停/全屏按钮/同种子爬塔榜/实时思考流；底部：模型调用记录/构筑变动条/字幕预留区）与 `/lobby`；
- [x] **P2-4**：单屏实测分屏 ↔ 全屏往返切换（含游戏焦点下通过热键可靠恢复分屏）。

### Phase 3 · 同种子锦标赛与轻量时间线
- [x] **P3-1**：多进程并发同种子锦标赛调度器（默认并发 2，Linux 真机验证取消、超时、进程回收及重启恢复）。
- [x] **P3-2**：输出可离线复算的 `tournament_report.json` 与轻量 `recording_timeline.json`，最终发行版双并发约 20.44 秒，排名 2/2、轨迹锚点及终局校验通过；同种子持久化榜单已在嵌入右栏实拍。全量后端回归 63 通过、2 项显式交互测试跳过，构建 0 警告 0 错误。见 [Step 3 验收](codex/step3_tournament_report.md)。
