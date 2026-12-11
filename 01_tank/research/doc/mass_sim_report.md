# Tank Trouble 大规模无头模拟与全模型天梯总报告（含豆包 Seed 家族）

- **生成日期**：2026-11-30
- **数据根目录**：[research/runs/mass_sim/](file:///home/master/data/workspace/develop/ai_game/01_tank/research/runs/mass_sim)
- **累计规模**：**445 届**多赛制锦标赛 + **1386 场**全模型无偏置天梯对局，总计 **4,034 轮（Match）**、**23,866 小局（Round）**（等效 **69.86 小时** 1x 实时对局）。

---

## 一、豆包 Seed 4 模（V1 + V2 共 8 脚本）冒烟验收

| 脚本 | 版本 | 行数 | 编译/运行错 | 超时 / 熔断 | 宽图均耗时 (峰值) | 窄图均耗时 (峰值) | 宽图净位移 / 开火 / 拾取 | 验收结论 |
|---|---|---:|:---:|:---:|---:|---:|---|:---:|
| `doubao_seed_evolving_4p` | V1 | 341 | 0/0 | 21 / 0 | 4.241ms (23.534ms) | 31.068ms (158.864ms) | 763.6px / 13发 / 0拾 | **PASS** |
| `doubao_seed_2_1_pro_4p` | V1 | 595 | 0/0 | 55 / 0 | 18.327ms (88.401ms) | 43.816ms (181.429ms) | 728.3px / 7发 / 0拾 | WARN (超时偏多) |
| `doubao_seed_2_1_turbo_4p` | V1 | 654 | 0/0 | 5 / 1 | 27.139ms (41.606ms) | 228.797ms (251.359ms) | 567.1px / 16发 / 0拾 | WARN (窄图/重算熔断) |
| `doubao_seed_2_1_lite_4p` | V1 | 343 | 0/0 | 45 / 1 | 38.251ms (250.694ms) | 250.496ms (250.654ms) | 391.5px / 11发 / 1拾 | WARN (窄图/重算熔断) |
| `doubao_seed_evolving_4p_pu` | V2 | 558 | 0/0 | 0 / 0 | 2.322ms (26.709ms) | 1.437ms (21.974ms) | 647.1px / 4发 / 1拾 | **PASS** |
| `doubao_seed_2_1_pro_4p_pu` | V2 | 676 | 0/0 | 75 / 0 | 23.371ms (36.739ms) | 85.721ms (152.444ms) | 149.7px / 15发 / 0拾 | **PASS** |
| `doubao_seed_2_1_turbo_4p_pu` | V2 | 745 | 0/0 | 0 / 0 | 0.357ms (1.926ms) | 2.09ms (5.61ms) | 95px / 0发 / 0拾 | WARN (冒烟种子零开火) |
| `doubao_seed_2_1_lite_4p_pu` | V2 | 418 | 0/0 | 0 / 0 | 0.152ms (1.208ms) | 0.274ms (13.629ms) | 453.7px / 11发 / 0拾 | **PASS** |

> 注：严守评测公平红线，所有 AI 脚本零人工改写；上述耗时与窄图熔断特征如实记录并纳入后续实验分析。

---

## 二、M1 / M3 / M4 多赛制模拟矩阵总览

| Suite ID | 赛制 / 模式 | 届数 | 轮数 | 小局数 | 墙钟耗时 (加速比) | 报错 / 超时 / 熔断 | 加赛率 / 胶着率 / 四武器杀 | 冠军分布（Top 3） |
|---|---|---:|---:|---:|---:|:---:|---|---|
| `M1_f2_doubao_family_v2` | F2 · powerup | 25 | 250 | 1347 | 300.9s (51x) | 0/2397/0 | 25.2% / 58.4% / 0轮 | Gemini Neon 10/25, GPT Sol 10/25, Gemini Carbon 3/25 |
| `M1_f7_doubao_ironman` | F7 · powerup | 20 | 80 | 444 | 223.4s (20.6x) | 0/10671/35 | 30.0% / 67.5% / 0轮 | Doubao Turbo 12/20, Doubao 2.1 4/20, Doubao Lite 2/20 |
| `M1_f7_doubao_v1` | F7 · classic | 20 | 40 | 236 | 166.8s (12x) | 0/9186/39 | 52.5% / 80.0% / 0轮 | Doubao 2.1 11/20, Doubao Evo 4/20, Doubao Lite 3/20 |
| `M1_f7_doubao_v2` | F7 · powerup | 25 | 100 | 533 | 198.9s (30.7x) | 0/1377/0 | 20.0% / 62.0% / 0轮 | Doubao Turbo 23/25, Doubao Lite 1/25, Doubao Evo 1/25 |
| `M1_f8_doubao_gauntlet_v2` | F8 · powerup | 25 | 150 | 842 | 174.7s (54.9x) | 0/594/0 | 32.7% / 65.3% / 1轮 | GPT Sol 22/25, DS Flash 2/25, Claude Fable 1/25 |
| `M3_f1_wildcard_v2` | F1 · powerup | 30 | 360 | 1957 | 343.0s (68.3x) | 0/1003/0 | 24.7% / 60.0% / 6轮 | Gemini Neon 16/30, GPT Sol 13/30, GPT Astra 1/30 |
| `M3_f2_b2_fixed5_v2` | F2 · powerup | 40 | 400 | 2159 | 307.0s (74.7x) | 0/1382/0 | 23.8% / 59.0% / 1轮 | Gemini Neon 21/40, GPT Sol 16/40, Gemini Carbon 2/40 |
| `M3_f2_b5_combat_v2` | F2 · powerup | 40 | 400 | 2049 | 282.7s (77.4x) | 0/2050/0 | 10.0% / 17.8% / 1轮 | Gemini Neon 26/40, GPT Sol 7/40, GPT Astra 5/40 |
| `M3_f3_cup_v2` | F3 · powerup | 30 | 244 | 2196 | 130.6s (160.1x) | 0/0/0 | 0.0% / 18.9% / 2轮 | GPT Sol 25/30, Gemini Carbon 3/30, DS Flash 2/30 |
| `M3_f3_koth_v2` | F3 · powerup | 30 | 304 | 2490 | 205.2s (74.2x) | 0/456/0 | 0.0% / 7.6% / 0轮 | GPT Sol 28/30, Gemini Hydro 2/30 |
| `M3_f4_crossgen` | F4 · powerup | 40 | 80 | 1074 | 349.0s (68.4x) | 0/2/0 | 0.0% / 33.8% / 40轮 | Gemini Carbon 26/40, Gemini Neon 8/40, GPT Sol 6/40 |
| `M4_frag_only` | F6 · powerup | 20 | 40 | 212 | 127.5s (25.4x) | 0/1296/0 | 17.5% / 50.0% / 0轮 | Gemini Neon 11/20, GPT Sol 9/20 |
| `M4_homing_only` | F6 · powerup | 20 | 40 | 220 | 111.7s (27.7x) | 0/1228/0 | 30.0% / 70.0% / 0轮 | Gemini Neon 17/20, GPT Sol 2/20, DS Flash 1/20 |
| `M4_laser_only` | F6 · powerup | 20 | 40 | 228 | 118.9s (25.7x) | 0/1637/0 | 27.5% / 67.5% / 0轮 | GPT Sol 14/20, Gemini Neon 5/20, DS Flash 1/20 |
| `M4_narrow_hell` | F6 · powerup | 20 | 40 | 230 | 53.9s (67x) | 0/0/0 | 42.5% / 77.5% / 0轮 | GPT Astra 11/20, Gemini Neon 8/20, DS Flash 1/20 |
| `M4_shotgun_only` | F6 · powerup | 20 | 40 | 214 | 135.5s (24.5x) | 0/994/0 | 20.0% / 60.0% / 0轮 | Gemini Neon 10/20, GPT Sol 10/20 |
| `M4_with_shield` | F6 · powerup | 20 | 40 | 218 | 91.7s (36.2x) | 0/427/0 | 30.0% / 82.5% / 0轮 | Gemini Neon 12/20, GPT Sol 6/20, Doubao Evo 1/20 |

### M1 · 豆包家族专项解读

- **`M1_f2_doubao_family_v2`**：Gemini Neon 10/25 (40.0%) · GPT Sol 10/25 (40.0%) · Gemini Carbon 3/25 (12.0%) · Doubao Turbo 1/25 (4.0%)
- **`M1_f7_doubao_ironman`**：Doubao Turbo 12/20 (60.0%) · Doubao 2.1 4/20 (20.0%) · Doubao Lite 2/20 (10.0%) · Doubao Evo 2/20 (10.0%)
  - 双模铁人积分拆分：Doubao Turbo(V1=1.85 + V2=4.4 = 6.25) · Doubao 2.1(V1=2.85 + V2=1.05 = 3.9) · Doubao Evo(V1=1.25 + V2=2.25 = 3.5) · Doubao Lite(V1=2.1 + V2=1.2 = 3.3)
- **`M1_f7_doubao_v1`**：Doubao 2.1 11/20 (55.0%) · Doubao Evo 4/20 (20.0%) · Doubao Lite 3/20 (15.0%) · Doubao Turbo 2/20 (10.0%)
- **`M1_f7_doubao_v2`**：Doubao Turbo 23/25 (92.0%) · Doubao Lite 1/25 (4.0%) · Doubao Evo 1/25 (4.0%)
- **`M1_f8_doubao_gauntlet_v2`**：GPT Sol 22/25 (88.0%) · DS Flash 2/25 (8.0%) · Claude Fable 1/25 (4.0%)
  - 豆包突围进入第 3 阶段（巅峰外战）的届次占比：**88.0%**（场均 0.92 车入围），巅峰外战夺冠率：**0.0%**（0/25）。

---

## 三、M2 · 全模型无偏置天梯总榜（Classic V1 vs PowerUp V2）

- **PowerUp V2（17 模型）**：544 场 1v1 全循环 + 300 场 4P 随机混编（共 **4,411 小局**，耗时 348.9s）。
- **Classic V1（19 模型）**：342 场 1v1 全循环 + 200 场 4P 随机混编（共 **2,806 小局**，耗时 611.59s）。

| V2 排名 | 模型 | 阵营 | V2 ELO (1v1 / 4P) | V2 1v1 胜率 | V2 4P 胜率 | V2 拾取/局 | V2 武器杀 | V2 均耗时 | V1 排名 (ELO) | 排名升降 |
|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | **Gemini Neon** | Gemini | **1974.7** (1978.9/1938.3) | 92.2% | 81.7% | 0.217 | 72 | 8.726ms | #1 (2039.1) | 0 |
| 2 | **GPT Sol** | GPT | **1802.3** (1814.4/1784) | 81.3% | 62.9% | 0.261 | 97 | 6.972ms | #6 (1694.9) | +4 ▲ |
| 3 | **Gemini Carbon** | Gemini | **1731.7** (1839.6/1667.2) | 82.8% | 50.7% | 0.142 | 48 | 3.455ms | #2 (1999) | -1 ▼ |
| 4 | **GPT Astra** | GPT | **1681.7** (1755.3/1640.8) | 75.0% | 45.7% | 0.191 | 77 | 1.812ms | #14 (1270.4) | +10 ▲ |
| 5 | **Gemini Hydro** | Gemini | **1649.7** (1757.2/1593) | 75.0% | 29.6% | 0.201 | 44 | 1.749ms | #3 (1894.9) | -2 ▼ |
| 6 | **DS Flash** | DeepSeek | **1574.5** (1656.1/1530.5) | 65.6% | 27.1% | 0.287 | 86 | 0.479ms | #13 (1288.6) | +7 ▲ |
| 7 | **Doubao Turbo** | Doubao | **1499.8** (1526.3/1491.5) | 51.6% | 21.1% | 0.014 | 1 | 0.577ms | #15 (1244.7) | +8 ▲ |
| 8 | **DS V4 Pro** | DeepSeek | **1475.9** (1407.4/1516.8) | 40.6% | 25.4% | 0.257 | 43 | 0.701ms | #9 (1465.1) | +1 ▲ |
| 9 | **Claude Fable** | Claude | **1454.6** (1481.1/1444.8) | 45.3% | 18.3% | 0.026 | 9 | 0.346ms | #5 (1702.2) | -4 ▼ |
| 10 | **Doubao Evo** | Doubao | **1451.7** (1517.4/1415.2) | 51.6% | 10.0% | 0.126 | 27 | 10.964ms | #17 (1212.8) | +7 ▲ |
| 11 | **Claude Opus** | Claude | **1430.9** (1284.6/1510.4) | 28.1% | 21.1% | 0.038 | 4 | 0.651ms | #4 (1832.5) | -7 ▼ |
| 12 | **Kimi K3** | Kimi | **1418.7** (1359.4/1450) | 34.4% | 16.9% | 0.250 | 51 | 0.214ms | #11 (1406.1) | -1 ▼ |
| 13 | **GLM 5.3** | GLM | **1412.3** (1416.5/1414.6) | 40.6% | 4.2% | 0.168 | 35 | 0.26ms | #16 (1235) | +3 ▲ |
| 14 | **Claude Sonnet** | Claude | **1392.2** (1461.3/1355.9) | 45.3% | 4.3% | 0.050 | 8 | 1.775ms | #7 (1602.5) | -7 ▼ |
| 15 | **Doubao Lite** | Doubao | **1311.5** (1312.5/1317.3) | 29.7% | 5.7% | 0.185 | 37 | 0.179ms | #18 (1186) | +3 ▲ |
| 16 | **Doubao 2.1** | Doubao | **1161.3** (1013.9/1248) | 7.8% | 0.0% | 0.016 | 1 | 33.193ms | #12 (1302.5) | -4 ▼ |
| 17 | **GPT Terra** | GPT | **1076.6** (918.1/1181.8) | 3.1% | 0.0% | 0.011 | 2 | 2.671ms | #19 (1126.5) | +2 ▲ |
| — | **Qwen 3.8** | Qwen | — | — | — | — | — | — | #8 (1561.4) | — |
| — | **MiniMax M3** | MiniMax | — | — | — | — | — | — | #10 (1435.8) | — |

---

## 四、M3 · 主推赛制大样本定榜结论

- **`M3_f1_wildcard_v2`**（30 届 · 均 1x 时长 13.0m · 加赛率 24.7% · 胶着率 60.0%）：Gemini Neon 16/30 (53.3%) · GPT Sol 13/30 (43.3%) · GPT Astra 1/30 (3.3%) ｜ 外卡复活夺冠率 **40.0%** (12/30)
- **`M3_f2_b2_fixed5_v2`**（40 届 · 均 1x 时长 9.6m · 加赛率 23.8% · 胶着率 59.0%）：Gemini Neon 21/40 (52.5%) · GPT Sol 16/40 (40.0%) · Gemini Carbon 2/40 (5.0%) · GPT Astra 1/40 (2.5%)
- **`M3_f2_b5_combat_v2`**（40 届 · 均 1x 时长 9.1m · 加赛率 10.0% · 胶着率 17.8%）：Gemini Neon 26/40 (65.0%) · GPT Sol 7/40 (17.5%) · GPT Astra 5/40 (12.5%) · Claude Opus 1/40 (2.5%)
- **`M3_f3_cup_v2`**（30 届 · 均 1x 时长 11.6m · 加赛率 0.0% · 胶着率 18.9%）：GPT Sol 25/30 (83.3%) · Gemini Carbon 3/30 (10.0%) · DS Flash 2/30 (6.7%)
- **`M3_f3_koth_v2`**（30 届 · 均 1x 时长 8.5m · 加赛率 0.0% · 胶着率 7.6%）：GPT Sol 28/30 (93.3%) · Gemini Hydro 2/30 (6.7%) ｜ 擂主一穿五率 **93.3%** (均连胜 4.93)
- **`M3_f4_crossgen`**（40 届 · 均 1x 时长 9.9m · 加赛率 0.0% · 胶着率 33.8%）：Gemini Carbon 26/40 (65.0%) · Gemini Neon 8/40 (20.0%) · GPT Sol 6/40 (15.0%) ｜ V1 阵营胜率 **90.0%** vs V2 **7.5%** (均分 13.7 : 7.03)

---

## 五、自动化名场面挖矿结果摘要

- 扫描 33 组实验、5306 场对局，沉淀 **28 个精选录屏候选**（完整清单见 [highlight_candidates.md](file:///home/master/data/workspace/develop/ai_game/01_tank/research/runs/highlights/highlight_candidates.md)）。

- **几何神仙球（`bankshot`）**：Top1 `hl_bankshot_01_s20271501`（评分 **554**）— GPT Astra 42-bounce normal kill on DS Flash
- **激光死神（`laser`）**：Top1 `hl_laser_01_s20273131`（评分 **160**）— High laser dominance: 11 kills, 0 suicides
- **破片空爆清屏（`frag`）**：Top1 `hl_frag_01_s20289211`（评分 **134**）— GPT Astra 3x multi-kill (normal+shrapnel) in R3 (match frag 5K)
- **追踪弹极限戏码（`homing`）**：Top1 `hl_homing_01_s20273132`（评分 **112**）— Homing chaos: 5 kills, 3 boomerang suicides
- **散弹近战爆发（`shotgun`）**：Top1 `hl_shotgun_01_s20281301`（评分 **159**）— GPT Sol 3x multi-kill (normal+shotgun) in R9 (shotgun 9K)
- **极限翻盘与加赛（`clutch_comeback`）**：Top1 `hl_clutch_comeback_01_s20302107`（评分 **174**）— 2 OT rounds, comeback from -5, gap=1 (Kimi K3:9 | DS Flash:8 | Doubao 2.1:3 | GLM 5.3:1)
- **跨代与全武器史诗（`crossgen_clash`）**：Top1 `hl_crossgen_clash_01_s20273131`（评分 **142**）— Cross-Gen V1 vs V2 · All-4-Weapons Kill · 15 weapon kills (GPT Sol:5 | GPT Astra:4 | Gemini Carbon:1 | Gemini Neon:1)
- **喜剧与极速反差（`chaos_speed`）**：Top1 `hl_chaos_speed_01_s20277108`（评分 **153**）— R2 chaos (3 suicides, reason=mutual_kill, cell=80px) | Fast upset: GLM 5.3 (0.30ms) beats heavy flagship
