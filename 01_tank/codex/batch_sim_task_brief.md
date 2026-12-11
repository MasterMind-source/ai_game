# Codex 执行任务书：Tank Trouble 全赛制（F1–F8）标准大样本无头模拟与深度统计分析

- **工作根目录**：`/home/master/data/workspace/develop/ai_game/01_tank`
- **执行模式**：纯 Node.js 多线程无头模拟 + 自动化统计分析（**严禁录屏、严禁启动浏览器、严禁音频合成**）
- **隔离与公平红线**：
  1. **严禁修改** `research/scripts/ais/`、`research/scripts/ais_powerup/` 下任何 AI 策略脚本及冻结提示词；
  2. **严禁覆盖** 已有实验数据 `research/runs/tournament_sim/` 与 `research/runs/mass_sim/`；
  3. 本次全部模拟产物统一写入 `research/runs/batch_sim_v2/`；
  4. 严格限定并发工作线程数 `workers = 16`（本机 32 线程，保留一半空闲以避免 CPU 抢占制造虚假 `50ms` 沙箱超时）。

---

## 一、必须构建与运行的交付物

1. **批量调度与断点续跑脚本**：`research/scripts/run_batch_sim_plan.mjs`
   - 调用现有 `research/scripts/run_tournament_sim.mjs`；
   - 支持 `--resume`（若目标目录已存在有效 `summary.json` 则自动跳过）、`--groups A,B,C,D`、`--suites S01,S02`、`--workers 16`；
   - 每组完成后即时更新 `research/runs/batch_sim_v2/run_manifest.json`（记录起止时间、墙钟耗时、届数、轮数、小局数、报错/超时/熔断数、冠军 Top3）。
2. **完成以下全部 28 组标准大样本档模拟（共 1,105 届，输出至 `research/runs/batch_sim_v2/<suite_id>/`）**。
3. **深度统计分析脚本**：`research/scripts/analyze_batch_sim.mjs`
   - 读取 `research/runs/batch_sim_v2/` 下全部 28 组的 `summary.json`、`editions.json`、`models_agg.csv`；
   - 同时整合已有无偏置 ELO 天梯 `research/runs/mass_sim/M2_elo_ladder/{v1,v2}_ladder_summary.json`、`combined_v1_vs_v2_leaderboard.json` 与 `research/runs/mass_sim/doubao_smoke_report.json`；
   - 输出结构化分析表至 `research/runs/batch_sim_v2/_analytics/`（CSV + JSON）；
   - 生成完整的统计学分析总报告：`research/doc/full_formats_analysis_report.md`。

---

## 二、28 组标准大样本模拟精确参数表

所有 `baseSeed` 相互隔离（`seedStep = 1000`），全部加 `--quiet` 减少刷屏，`--concurrency 16`：

### 模块 A：主赛制全景大样本（F1 & F2，8 组）
- **S01 `F1_direct_v2`**：`--format f1 --f1-variant direct --ruleset powerup --editions 50 --rounds-per-stage 2 --end-mode fixed_rounds --target 5 --round-scoring survival --base-seed 20271001`
- **S02 `F1_wildcard_v2`**：`--format f1 --f1-variant wildcard --ruleset powerup --editions 50 --rounds-per-stage 2 --end-mode fixed_rounds --target 5 --round-scoring survival --base-seed 20272001`
- **S03 `F1_wildcard_v1`**：`--format f1 --f1-variant wildcard --ruleset classic --editions 30 --rounds-per-stage 2 --end-mode fixed_rounds --target 5 --round-scoring survival --base-seed 20273001`
- **S04 `F2_v2_fixed5_surv`**：`--format f2 --f2-china-variant china_mix --ruleset powerup --editions 60 --rounds-per-stage 2 --end-mode fixed_rounds --target 5 --round-scoring survival --base-seed 20274001`
- **S05 `F2_v2_fixed5_combat`**：`--format f2 --f2-china-variant china_mix --ruleset powerup --editions 60 --rounds-per-stage 2 --end-mode fixed_rounds --target 5 --round-scoring combat --base-seed 20275001`
- **S06 `F2_v2_firstto5_surv`**：`--format f2 --f2-china-variant china_mix --ruleset powerup --editions 40 --rounds-per-stage 2 --end-mode first_to --target 5 --round-scoring survival --base-seed 20276001`
- **S07 `F2_v1_fixed5_surv`**：`--format f2 --f2-china-variant china_mix --ruleset classic --editions 30 --rounds-per-stage 2 --end-mode fixed_rounds --target 5 --round-scoring survival --base-seed 20277001`
- **S08 `F2_v2_doubao_fixed5`**：`--format f2 --f2-china-variant doubao_family --ruleset powerup --editions 40 --rounds-per-stage 2 --end-mode fixed_rounds --target 5 --round-scoring survival --base-seed 20278001`

### 模块 B：单挑、跨代因果拆解与铁人赛（F3 / F4 / F5，8 组）
- **S09 `F3_cup_v2_top4`**：`--format f3 --f3-submode cup --ruleset powerup --cup-entrants gemini_4_neon,gpt_6_2_sol,gemini_4_carbon,ds_flash --editions 50 --rounds-per-stage 2 --end-mode first_to --target 5 --base-seed 20279001`
- **S10 `F3_cup_v1_top4`**：`--format f3 --f3-submode cup --ruleset classic --cup-entrants gemini_4_neon,gemini_4_carbon,claude_opus_5_5_high,gpt_6_2_sol --editions 40 --rounds-per-stage 2 --end-mode first_to --target 5 --base-seed 20280001`
- **S11 `F3_koth_v2_sol`**：`--format f3 --f3-submode koth --ruleset powerup --koth-defender gpt_6_2_sol --koth-count 5 --editions 40 --rounds-per-stage 2 --end-mode first_to --target 5 --base-seed 20281001`
- **S12 `F3_koth_v2_neon`**：`--format f3 --f3-submode koth --ruleset powerup --koth-defender gemini_4_neon --koth-count 5 --editions 40 --rounds-per-stage 2 --end-mode first_to --target 5 --base-seed 20282001`
- **S13 `F4_crossgen_classic`**：`--format f4 --f4-v1 gemini_4_carbon,gemini_4_neon --f4-v2 gpt_6_2_sol,gpt_6_2_astra --editions 50 --rounds-per-stage 2 --end-mode first_to --target 5 --base-seed 20283001`
- **S14 `F4_mirror_gemini`**：`--format f4 --f4-v1 gemini_4_carbon,gemini_4_neon --f4-v2 gemini_4_carbon,gemini_4_neon --editions 40 --rounds-per-stage 2 --end-mode first_to --target 5 --base-seed 20284001`
- **S15 `F4_mirror_gpt`**：`--format f4 --f4-v1 gpt_6_2_sol,gpt_6_2_astra --f4-v2 gpt_6_2_sol,gpt_6_2_astra --editions 40 --rounds-per-stage 2 --end-mode first_to --target 5 --base-seed 20285001`
- **S16 `F5_ironman_apex`**：`--format f5 --f5-models gemini_4_carbon,gemini_4_neon,gpt_6_2_sol,ds_flash --scoring f1_rank --editions 50 --rounds-per-stage 2 --end-mode fixed_rounds --target 5 --base-seed 20286001`

### 模块 C：豆包 Seed 家族全形态深度评测（F7 & F8，6 组）
- **S17 `F7_series_v2`**：`--format f7 --f7-submode series --ruleset powerup --editions 40 --rounds-per-stage 4 --end-mode fixed_rounds --target 5 --base-seed 20287001`
- **S18 `F7_series_v1`**：`--format f7 --f7-submode series --ruleset classic --editions 20 --rounds-per-stage 2 --end-mode fixed_rounds --target 5 --base-seed 20288001`
- **S19 `F7_cup_v2`**：`--format f7 --f7-submode cup --ruleset powerup --editions 40 --rounds-per-stage 2 --end-mode first_to --target 5 --base-seed 20289001`
- **S20 `F7_ironman`**：`--format f7 --f7-submode ironman --editions 25 --rounds-per-stage 2 --end-mode fixed_rounds --target 5 --base-seed 20290001`
- **S21 `F8_gauntlet_v2_std`**：`--format f8 --ruleset powerup --f8-china-rivals ds_flash,glm_5_3 --f8-apex-rivals gpt_6_2_sol,claude_fable_5_2 --editions 40 --rounds-per-stage 2 --end-mode fixed_rounds --target 5 --base-seed 20291001`
- **S22 `F8_gauntlet_v2_hell`**：`--format f8 --ruleset powerup --f8-china-rivals ds_flash,ds_v4_pro --f8-apex-rivals gemini_4_neon,gpt_6_2_sol --editions 40 --rounds-per-stage 2 --end-mode fixed_rounds --target 5 --base-seed 20292001`

### 模块 D：F6 地图与武器机制灵敏度扫描（6 组）
统一使用 4 强高速阵容 `gemini_4_neon,gpt_6_2_sol,gpt_6_2_astra,ds_flash`：
- **S23 `F6_map_40px`**：`--format f6 --ruleset powerup --custom-models gemini_4_neon,gpt_6_2_sol,gpt_6_2_astra,ds_flash --map-mode narrow --editions 40 --rounds-per-stage 2 --end-mode fixed_rounds --target 5 --base-seed 20293001`
- **S24 `F6_map_random`**：`--format f6 --ruleset powerup --custom-models gemini_4_neon,gpt_6_2_sol,gpt_6_2_astra,ds_flash --map-mode random_pool --editions 40 --rounds-per-stage 2 --end-mode fixed_rounds --target 5 --base-seed 20294001`
- **S25 `F6_pool_laser`**：`--format f6 --ruleset powerup --custom-models gemini_4_neon,gpt_6_2_sol,gpt_6_2_astra,ds_flash --powerup-pool laser_only --editions 30 --rounds-per-stage 2 --end-mode fixed_rounds --target 5 --base-seed 20295001`
- **S26 `F6_pool_frag`**：`--format f6 --ruleset powerup --custom-models gemini_4_neon,gpt_6_2_sol,gpt_6_2_astra,ds_flash --powerup-pool frag_only --editions 30 --rounds-per-stage 2 --end-mode fixed_rounds --target 5 --base-seed 20296001`
- **S27 `F6_pool_homing`**：`--format f6 --ruleset powerup --custom-models gemini_4_neon,gpt_6_2_sol,gpt_6_2_astra,ds_flash --powerup-pool homing_only --editions 30 --rounds-per-stage 2 --end-mode fixed_rounds --target 5 --base-seed 20297001`
- **S28 `F6_pool_shield`**：`--format f6 --ruleset powerup --custom-models gemini_4_neon,gpt_6_2_sol,gpt_6_2_astra,ds_flash --powerup-pool with_shield --editions 30 --rounds-per-stage 2 --end-mode fixed_rounds --target 5 --base-seed 20298001`

> **特别注意**：`S14 F4_mirror_gemini` 与 `S15 F4_mirror_gpt` 中同一模型同时作为 V1 和 V2 参赛，请先用 1 届冒烟确认 `run_tournament_sim.mjs` 与 `web/tournament.js` 对同 `modelKey` 不同 `ruleset`（`@V1` / `@V2`）的去重 key 与统计归属完全正确，如有边界 bug 可修复模拟器（严禁改 AI 代码）。

---

## 三、最终分析报告必备 8 大模块（`research/doc/full_formats_analysis_report.md`）

请通过 `research/scripts/analyze_batch_sim.mjs` 基于精确统计计算自动生成（严禁手写编造数字）：

1. **全局执行与工程健康度审计**：总届数、总轮数、总小局数、总物理帧、等效 1x 时长、总墙钟耗时、各模型编译错/运行错/超时/熔断及均耗时/峰值耗时分布。
2. **全赛制（S01–S28）格局总表与 95% Wilson 置信区间**：每组冠军分布（含 `count/N`、胜率、Wilson 95% CI）、香农熵 `H`、加赛率、胶着率、翻盘率、单届 1x 时长均值±标准差。
3. **跨赛制模型能力矩阵与专精画像**：按「1v1 单挑 / 4P 混战 / V1 纯枪法 / V2 道具 / 存活分 / 战斗分 / 窄图 / 四武器」汇总各模型表现并结合 M2 ELO 总榜归纳风格定位。
4. **「规则复杂度稀释效应」因果拆解（S13 vs S14 vs S15）**：对比 `Gemini V1 vs Gemini V2` 与 `GPT V1 vs GPT V2` 同模型镜像结果，定量区分「道具正向增益」与「基础躲弹精度退化」。
5. **豆包 Seed 家族全维度专题（S08 + S17–S22）**：拆解 `Doubao Turbo` 4P 存活流统治 vs 1v1 淘汰杯 vs 外战突围率，并与国产其他模型及海外双王对比。
6. **地图通道宽度与武器池机制敏感度（S23–S28 + S04/S05/S06）**：通道宽度与自杀率/单局时长变化、四武器击杀/自杀转化率、护盾净效应，以及 F2 2×2 规则因子（抢分/定局 × 存活/战斗）对比。
7. **算力性价比（帕累托前沿）**：导出 `avgDecisionMs` vs `ELO / 胜率` 帕累托前沿表，量化低耗时国产模型的效率优势。
8. **公平性校验与赛制选型推荐**：
   - 基于 `editions.json` 中全部轮次的 `seat (1..4)` 统计各座次胜率及卡方检验（验证顺时针轮换公平性）；
   - 输出面向直播主赛、长视频评测、纯实力天梯的最优赛制与参数推荐表。

完成全部运行与核验后，在最终回复中给出简明摘要（总规模、耗时、核心发现与所有产物绝对路径）。
