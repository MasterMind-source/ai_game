# master_雀弈坊 · 四川血战到底多赛制标准大样本模拟总规范（Sichuan V1）

> 本文档在 [SIMULATION_TOURNAMENT_RULES.md](SIMULATION_TOURNAMENT_RULES.md) 基础上，正式扩展为 **7 大模块（涵盖全部 6 类赛制 + 四强巅峰总决赛）** 的**标准大样本**批量模拟规范，作为统一锦标赛引擎 `scripts/run_sichuan_tournament.py` 的实现与执行唯一权威依据。

---

## 一、全局铁律与通用公平底座

### 1.1 参赛选手冻结清单（13 大模型策略 + 3 内置基准）
- 13 份模型策略位于 `strategies/sichuan_v1/*.py`，按字母序固定编号 `00 ~ 12`：
  - `00` `claude_fable_5_2`（海外）
  - `01` `claude_opus_5_5`（海外）
  - `02` `claude_sonnet_5_5`（海外）
  - `03` `ds_flash`（国产）
  - `04` `ds_v4_pro`（国产）
  - `05` `gemini_4_carbon`（海外）
  - `06` `gemini_4_hydrogen`（海外）
  - `07` `gemini_4_neon`（海外）
  - `08` `glm_5_3`（国产）
  - `09` `gpt_6_1_sol`（海外）
  - `10` `kimi_k3`（国产）
  - `11` `minimax_m3`（国产）
  - `12` `qwen_3_8_max`（国产）
- 阵营划分：
  - **海外阵营（7）**：`claude_fable_5_2`, `claude_opus_5_5`, `claude_sonnet_5_5`, `gemini_4_carbon`, `gemini_4_hydrogen`, `gemini_4_neon`, `gpt_6_1_sol`
  - **国产阵营（6）**：`ds_flash`, `ds_v4_pro`, `glm_5_3`, `kimi_k3`, `minimax_m3`, `qwen_3_8_max`
- 内置基线池：`balanced_defensive`、`greedy_shanten`、`random_valid`。
- **代码冻结红线**：严禁修改 `strategies/sichuan_v1/` 中任意一行代码或默认规则文件 `configs/rules/sichuan_blood.yaml`；启动时自动计算 13 份策略 `.py` 的 SHA-256 并落盘存证。

### 1.2 双重复式方差消除协议（Duplicate 4-Rotation × 6-Order Balance）
除镜像赛（4 个相同副本无需换位）与半庄生存赛（按复式半庄 4 轮换位）外，所有标准复式牌桌严格执行：
- 每个 `seed` 固定同一副牌山与庄家（`dealer_seat = seed_offset % 4`）；
- 按 `order = PERMS_6[seed_offset % 6]` 选定 4 人的相对环状座次排列：
  - `P0=(0,1,2,3)`, `P1=(0,1,3,2)`, `P2=(0,2,1,3)`, `P3=(0,2,3,1)`, `P4=(0,3,1,2)`, `P5=(0,3,2,1)`；
- 在该相对座次下执行 **4 轮循环换位**（`rot in 0..3`，`seat = (pos + rot) % 4`）；
- 所有复式桌的 `num_seeds` 均为 **6 的整数倍**，保证任意两家互为上家、下家、对家的次数严格相等；
- 控制器随机种子统一为 `seed * 31 + seat`。

### 1.3 沙箱、并发与断点续跑约束
- 外部策略强制经 `default_strategy_registry.create(..., sandboxed=True)` 包装在 `SandboxedStrategyWrapper` 内（默认 `single_timeout_ms=50.0`, `max_timeouts_per_round=3`, `max_errors_per_round=3`）。
- 并行度硬约束：`ProcessPoolExecutor(max_workers=10)`（默认 `10`，CLI 支持 `--workers` 且上限锁死 `<= 10`，防止 CPU 争抢导致假性超时）；每个 worker 启动时先预热 `estimate_shanten`。
- **断点续跑与原子落盘**：每张桌 / 每个子项完成后立即写盘 JSON（先写 `.tmp` 再 `os.replace`），重跑时自动跳过已完成的合法产物（`--force` 可强制重跑）。
- **统一输出根目录**：`data/arena/sichuan_v1/multi_format_standard/`

---

## 二、七大模拟模块与标准大样本规模（合计约 70,000 局）

> 所有模块种子段严格隔离、零重叠：
> - 模块 1：`100000 ~ 109999`
> - 模块 2：`200000 ~ 219999`
> - 模块 3：`300000 ~ 309999`
> - 模块 4：`400000 ~ 409999`
> - 模块 5：`500000 ~ 509999`
> - 模块 6：`600000 ~ 619999`
> - 模块 7：`700000 ~ 719999`

### 模块 1（`baseline`）：同标尺基准定级赛（1v3 固定陪练）
- **编排**：13 模型各自匹配 `[Model, greedy_shanten, balanced_defensive, greedy_shanten]` + 1 组纯手写对照组 `[greedy_shanten, balanced_defensive, greedy_shanten, balanced_defensive]`，共 **14 组**。
- **样本量**：每组 `300 seeds × 4 换位 = 1,200 局`（共享同批种子 `100000 ~ 100299`），合计 **16,800 局**。
- **核心产出**：每个模型相对内置手写启发式的绝对超额分（`avg_score ± ci95`）及完整 8 维雷达。

### 模块 2（`pg23`）：13 强完美平衡循环联赛（PG(2,3)）+ 四强巅峰总决赛
- **2A · PG(2,3) 13 桌主联赛（核心权威总榜）**：
  - 按 `L00 ~ L12` 固定差集 `(t, t+1, t+3, t+9) mod 13` 排桌（同 [SIMULATION_TOURNAMENT_RULES.md](SIMULATION_TOURNAMENT_RULES.md) 第 3 节）。
  - 每桌 `240 seeds × 4 换位 = 960 局`（各桌独立种子段：`L{t}` 使用 `200000 + t*240` 起 240 个种子，范围 `200000 ~ 203119`）。
  - 合计 **12,480 局**，每模型打满 **3,840 局**（960 独立配对 seeds，95% CI 约 `±0.18`）。
  - 排名优先级：① `avg_score` → ② 桌内名次积分（`1st=4, 2nd=2, 3rd=1, 4th=0` 平分均摊）→ ③ 同桌 H2H 净胜差 → ④ 正分 seed 率 → ⑤ 更低点炮率。
  - 同时输出 **13×13 同桌直接交锋配对 t 检验矩阵** 与 **1% 截尾均值（Trimmed Mean）**。
- **2B · 四强巅峰总决赛（Grand Finals）**：
  - 阵容：PG(2,3) 官方总榜 **Top 4**。
  - 规模：`600 seeds × 4 换位 = 2,400 局`（种子 `210000 ~ 210599`）。
  - **焦灼加赛条款**：若 2,400 局后第 1 与第 2 场均分差 `< 0.15` 且两强配对差值双侧 t 检验 $p \ge 0.05$，自动追加 `300 seeds = 1,200 局`（种子 `211000 ~ 211299`）。
  - **高光对局打捞**：按戏剧张力分（清一色/龙七对/将对/带幺九/天地胡等大番、一炮多响、呼叫转移大额赔付、单局净胜 `≥ 24` 分、三家连胡、流局查大叫大额逆转）自动筛选总决赛 **Top 10 高光局**，重放并用 `ReplayRecorder` 导出完整标准 JSONL 至 `data/replays/arena_finals_highlights/`（含 `index.json`），可直接被前端回放页加载。

### 模块 3（`ladder`）：16 席 6 轮天梯升降级联赛（Tier Ladder）
- **参赛池（16 席）**：13 模型 + 3 内置基线（`balanced_defensive`, `greedy_shanten`, `random_valid`），固定按 PG(2,3) 排名 1~13 + 3 基线（14~16）初始定序。
- **首轮蛇形分桌（消除初始段位先发优势）**：
  - `S 桌`: 排位 `(1, 8, 9, 16)`
  - `A 桌`: 排位 `(2, 7, 10, 15)`
  - `B 桌`: 排位 `(3, 6, 11, 14)`
  - `C 桌`: 排位 `(4, 5, 12, 13)`
- **升降级规则（连打 6 轮）**：
  - 每轮每桌打 `72 seeds × 4 换位 = 288 局`（6 轮 × 4 桌 = 24 桌次，种子段 `300000 ~ 301727`，总计 **6,912 局**）。
  - 每轮结束，单桌按本轮 `avg_score`（平分依次比 `positive_seed_rate`、更低 `dianpao_rate`、`slot` 字典序）排 1~4 名：
    - `S 桌` 前 2 保级留 S，后 2 降至 A；
    - `A 桌` 前 2 升入 S，后 2 降至 B；
    - `B 桌` 前 2 升入 A，后 2 降至 C；
    - `C 桌` 前 2 升入 B，后 2 留在 C。
- **核心产出**：每轮 4 桌段位升降轨迹、**S 桌驻留轮数**、**S 桌高压局场均分**、最终第 6 轮终盘段位排名。

### 模块 4（`survival`）：13 强末位淘汰大逃杀（Survival Battle Royale）
- 纯 13 模型无基线，共 4 轮逐级提纯，合计 **5,040 局**（种子段 `400000 ~ 401259`）：
  1. **第 1 轮（13 → 10）**：$\text{PG}(2,3)$ 13 桌各打 `24 seeds × 4 = 96 局`（每模型 384 局，合计 `1,248 局`，种子 `400000 ~ 400311`）→ 淘汰总场均分垫底 3 名。
  2. **第 2 轮（10 → 8）**：10 名幸存者按上轮名次编号 `0..9`，采用循环 10 桌 `(k, k+1, k+3, k+6) mod 10`（每人恰好打 4 桌），每桌 `36 seeds × 4 = 144 局`（每人 576 局，合计 `1,440 局`，种子 `400312 ~ 400671`）→ 淘汰垫底 2 名。
  3. **第 3 轮（8 → 4）**：8 名幸存者按上轮名次编号 `0..7`，打 2 轮交叉 4 桌：`T0=(0,3,4,7)`, `T1=(1,2,5,6)`, `T2=(0,2,5,7)`, `T3=(1,3,4,6)`（每人打 2 桌），每桌 `72 seeds × 4 = 288 局`（每人 576 局，合计 `1,152 局`，种子 `400672 ~ 400959`）→ 淘汰垫底 4 名。
  4. **第 4 轮（4 强生存决赛）**：4 名最终幸存者打 `300 seeds × 4 = 1,200 局`（种子 `400960 ~ 401259`）→ 决出大逃杀总冠军。

### 模块 5（`derby`）：阵营对抗与同门德比专题杯
全部采用独立种子段 `500000 ~ 501679`，共 6 桌 **6,720 局**：
1. **5A · 海外四强内战**：PG(2,3) 排名前 4 的海外模型，`300 seeds × 4 = 1,200 局`（`500000 ~ 500299`）。
2. **5B · 国产四强内战**：PG(2,3) 排名前 4 的国产模型，`300 seeds × 4 = 1,200 局`（`500300 ~ 500599`）。
3. **5C · 中外 2v2 混桌巅峰对抗（一队）**：`[海外#1, 海外#2, 国产#1, 国产#2]`，`300 seeds × 4 = 1,200 局`（`500600 ~ 500899`）。
4. **5D · 中外 2v2 混桌次强对抗（二队）**：`[海外#3, 海外#4, 国产#3, 国产#4]`，`300 seeds × 4 = 1,200 局`（`500900 ~ 501199`）；合并统计 **海外阵营 vs 国产阵营总净胜分**。
5. **5E · Claude 同门内战**：`[claude_fable_5_2, claude_opus_5_5, claude_sonnet_5_5, balanced_defensive]`，`240 seeds × 4 = 960 局`（`501200 ~ 501439`）。
6. **5F · Gemini 同门内战**：`[gemini_4_carbon, gemini_4_neon, gemini_4_hydrogen, balanced_defensive]`，`240 seeds × 4 = 960 局`（`501440 ~ 501679`）。

### 模块 6（`stress`）：1v3 魔王围剿战 + 4 副本镜像基因解剖
共 **9,800 局**：
1. **6A · 1v3 魔王围剿战（Boss Gauntlet）**：
   - 取 PG(2,3) 联赛第 1 名为大魔王 `BOSS`。
   - 其余 12 个模型逐一进入 `[Model, BOSS, BOSS, BOSS]`，每组 `150 seeds × 4 = 600 局`（共享同批种子 `600000 ~ 600149`），共 **7,200 局**。
   - 产出“屠龙榜”：各模型单挑 3 个总冠军克隆体时的场均净分与避炮表现。
2. **6B · 4 副本镜像生态解剖（4-Copy Mirror）**：
   - 全部 13 个模型各自打 `[M, M, M, M]`，每模型 `200 局`（共享同批 `200` 副牌山 `610000 ~ 610199`，`dealer_seat = idx % 4`），共 **2,600 局**。
   - 产出每个模型纯粹的内生牌风基因（胡牌率、均胡牌巡数、点炮率、自摸占比、均番、大番率≥3番、流局率、查大叫率、单步耗时）。

### 模块 7（`variants`）：规则突变泛化赛 + 筹码半庄生存赛
检验策略在非默认规则与真实筹码风险下的适应能力（使用 `RuleAssembler.assemble_by_id("sichuan_blood", overrides=...)`）：
1. **7A · 无封顶豪赌局（Uncapped High-Roller）**：
   - `overrides = {"max_fan": 0, "dian_gang_points": 4, "gua_feng_points": 2, "xia_yu_points": 4}`
   - **Top 4 桌**：PG(2,3) Top 4，`300 seeds × 4 = 1,200 局`（`700000 ~ 700299`）。
   - **大番挑战桌**：若 `gemini_4_carbon` 不在 Top 4，则加跑 `[PG#1, PG#2, PG#3, gemini_4_carbon]`，`300 seeds × 4 = 1,200 局`（`700300 ~ 700599`）；若已在 Top 4 则换 PG#5 补位。
2. **7B · 一胡即止速决局（Single-Win Sprint）**：
   - `overrides = {"blood_battle_mode": "single_win"}`
   - **Top 4 桌**：PG(2,3) Top 4，`300 seeds × 4 = 1,200 局`（`700600 ~ 700899`）。
3. **7C · 筹码半庄击飞生存赛（Bankroll Hanchan Survival）**：
   - 规则：标准 `sichuan_blood`，4 人初始本金 `initial_points = 100`。
   - 单个半庄：连续打最多 **16 局**（第 `k` 局 `dealer_seat = k % 4`），每局将 `settlement.score_deltas` 累加至 4 人筹码；一旦任意 1 家筹码 `<= 0`（触发击飞/破产），记录破产者与击飞局数后**立即结束该半庄**。
   - 复式半庄配对：PG(2,3) Top 4 跑 **`120` 组复式半庄 × 4 轮循环换位 = `480` 个半庄**（每组半庄 `h` 使用连续 16 个牌山种子 `710000 + h*16 .. +15`，4 轮换位共享同 16 副牌山且采用 `h % 6` 相对座次排列；最多 `7,680` 局）。
   - 统计指标：**一位率（1st Rate）、连对率（Top 2 Rate）、吃四率（4th Rate）、击飞破产率（Bust Rate）、场均终盘筹码、平均最大回撤（Max Drawdown）**。

---

## 三、统一统计指标与交付产物

所有产物统一输出到 `data/arena/sichuan_v1/multi_format_standard/`：

1. `manifest.json`：执行时间、CLI 参数、硬件/进程配置、13 份策略文件 SHA-256 哈希清单、种子区间总览与全局报错/熔断汇总。
2. 各模块结构化 JSON + Markdown 独立报告：
   - `01_baseline/`（含 `summary.json`, `summary.md` 及每组明细）
   - `02_pg23_and_finals/`（含 `league_summary.json`, `league_summary.md`, `h2h_matrix.json`, `finals.json`, `finals.md`, `radar_8d.csv`）
   - `03_tier_ladder/`（含 `ladder_summary.json`, `ladder_summary.md` 及每轮 4 桌明细）
   - `04_survival_royale/`（含 `survival_summary.json`, `survival_summary.md` 及 4 轮明细）
   - `05_faction_derby/`（含 `derby_summary.json`, `derby_summary.md` 及 6 桌明细）
   - `06_stress_and_mirror/`（含 `boss_gauntlet.json`, `mirror_dna.json`, `stress_summary.md`）
   - `07_variants_and_bankroll/`（含 `uncapped.json`, `single_win.json`, `bankroll_hanchan.json`, `variants_summary.md`）
3. `MASTER_REPORT.md` & `master_summary.json`：跨 7 大模块的全景总战报（含综合榜单对照、8 维牌风画像、Meta Shift 诊断、各赛制冠军汇总、统计显著性标注与工程健康度红线检查）。
4. `data/replays/arena_finals_highlights/`：总决赛 Top 10 高光局标准 JSONL 回放文件 + `index.json`。

### 8 维牌风指标口径（每张标准桌均需采集）
1. **盈利与稳定性**：`avg_score`、`ci95`、`trimmed_mean_1pct`、`positive_seed_rate`、`total_score`
2. **进攻速度**：`win_rate`、`avg_win_turn`
3. **自摸能力**：`zimo_rate`、`zimo_share`（`zimos / wins`）
4. **防守能力**：`dianpao_rate`、`avg_dianpao_loss`
5. **做番爆发**：`avg_win_fan`、`big_fan_rate`（胡牌中 `total_fan >= 3` 的占比）
6. **刮风下雨**：`avg_net_gang`、`tui_shui_rate`、`call_transfer_net`
7. **流局纪律**：`cha_hua_zhu_rate`、`cha_da_jiao_rate`
8. **工程效率**：`avg_ms`、`p99_ms`、`errors`、`timeouts`、`tripped_rounds`
