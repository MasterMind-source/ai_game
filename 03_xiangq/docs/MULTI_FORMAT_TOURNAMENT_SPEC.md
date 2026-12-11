# master_象弈坊 · 中国象棋多赛制标准大样本模拟总规范（Xiangqi V1）

> 本文档对标 `02_majiang/majiang_workspace/docs/MULTI_FORMAT_TOURNAMENT_SPEC.md` 与 `03_xiangq/PROJECT_PLAN.md`（v2.0），作为统一锦标赛引擎 `scripts/run_xiangqi_tournament.py` 与独立审计脚本 `scripts/verify_xiangqi_tournament.py` 的唯一权威依据。

---

## 一、全局铁律与公平底座

### 1.1 参赛选手冻结清单（15 大模型策略 + 2 内置标尺）
- 15 份通过 L1/L2 冒烟的冻结策略位于 `strategies/xiangqi_v1/*.py`，按固定阵营划分：
  - **海外阵营（8）**：`gemini_4_neon`, `gemini_4_hydrogen`, `gpt_6_2_astra`, `gpt_6_2_sol`, `gpt_6_1_terra`, `claude_opus_5_5`, `claude_fable_5_2`, `claude_sonnet_5_5`
  - **国产阵营（7）**：`glm_5_3`, `ds_flash`, `ds_v4_pro`, `doubao_seed_2_1_turbo`, `doubao_seed_2_1_pro`, `qwen_3_8_max`, `minimax_m3`
- **内置标尺池（2）**：`baseline_ab_d3`、`baseline_greedy`。
- **代码冻结红线**：严禁修改 `strategies/xiangqi_v1/*.py` 中任意一行代码；启动时自动计算 15 份策略的 SHA-256 并写入 `tournament_manifest.json` 存证。

### 1.2 红黑双镜像配对协议（Paired-Color Opening Mirror）
- 所有双人对阵均基于严格校验的 `configs/openings/openings_balanced_v2.json`（60 套平衡开局，去重 Zobrist + `|eval_cp| <= 120`）。
- 每一对选手 `(A, B)` 在每个开局 `op_k` 上均打满 **红黑互换 2 盘**（`A执红 vs B执黑` + `B执红 vs A执黑`，共享同一 `seed` 与初始 FEN），彻底消除先手红棋红利与开局偏好。
- 杀法考场统一采用 `configs/openings/tactics_endgame_v2.json`（30 道零告警精确证明杀法题：15 道一步杀 + 15 道两步连杀）。

### 1.3 沙箱、并发与断点续跑
- 外部策略强制在独立短生命周期子进程沙箱（`ProcessSandboxSupervisor`）中运行，默认步时预算 `100 ms`（总决赛 `200 ms`，M7 梯度 `50 / 150 / 400 ms`），硬超时 `max(500ms, budget_ms * 3)`。
- **Manifest 先行**：开跑前先生成 `tournament_manifest.json`（固化 Python 版本、CPU 核数、策略 SHA-256、种子段、模块配置与期望总盘数）。
- **并发度**：默认 `--workers 4`，支持 `--benchmark-workers` 实测吞吐后调整，上限不超过 `min(8, os.cpu_count())` 以防 CPU 争抢造成假性超时。
- **原子断点续跑**：每个子项/对阵组落盘至独立 JSON（先写 `.tmp` 再 `os.replace`），重跑自动跳过已完成且校验通过的产物（`--force` 可强制重跑）。
- **统一输出根目录**：`data/arena/xiangqi_v1/multi_format_standard/`（轻档/烟测按 `--out-dir` 隔离，互不污染）。

---

## 二、七大模拟模块与三档预设规模

> 所有模块种子段严格隔离、零重叠：
> - M1：`100000 ~ 199999`
> - M2：`200000 ~ 299999`
> - M3：`300000 ~ 399999`
> - M4：`400000 ~ 499999`
> - M5：`500000 ~ 599999`
> - M6：`600000 ~ 699999`
> - M7：`700000 ~ 799999`

| 模块 | 名称 | `smoke`（全链路验通） | `light`（轻量摸底） | `standard`（正式大样本） |
|---|---|---|---|---|
| **M1** | `baseline_and_tactics`（标尺定级 + 30 题杀法） | 1 开局×2色/标尺 + 6 题 | 2 开局×2色/标尺 + 30 题 | 6 开局×2色/标尺 + 30 题 |
| **M2** | `round_robin_and_finals`（15 强主循环 + 四强巅峰赛） | 4 强抽样×1 开局×2色 + Top4 决赛 1 开局 | 15 强×2 开局×2色（420 盘）+ Top4 决赛 4 开局 | 15 强×8 开局×2色（1,680 盘）+ Top4 决赛 10 开局（200ms） |
| **M3** | `tier_ladder`（16 席 S/A/B/C 天梯升降级） | 2 轮×1 开局 | 4 轮×1 开局 | 6 轮×2 开局 |
| **M4** | `knockout_cup`（16 席单败淘汰杯） | 1 开局×2色/轮 | 2 开局×2色/轮 | 4 开局×2色/轮 |
| **M5** | `faction_derby`（中外对抗 + 同门德比） | 1 开局×2色 | 2 开局×2色 | 4 开局×2色 |
| **M6** | `boss_and_mirror`（魔王挑战 + 自博弈基因） | 1 开局×2色 + 2 盘镜像 | 2 开局×2色 + 4 盘镜像 | 4 开局×2色 + 10 盘镜像 |
| **M7** | `time_and_handicap`（时间灵敏度 + 让子赛） | 50/150ms×1 开局 + 让单马 1 盘 | 50/150/400ms×1 开局 + 让单马 2 盘 | 50/150/400ms×3 开局 + 让单马/双兵 4 盘 |

---

## 三、核心统计指标与交付产物

1. **核心统计**：
   - **Bradley-Terry / Elo 评分** + **Bootstrap 95% 置信区间（1,000 次重采样）**
   - **15×15 H2H 直接交锋胜率/净胜矩阵**
   - **8 维棋风画像**：① 综合战力（Elo / 得分率）② 先手压制（红棋胜率）③ 后手韧性（黑棋得分率）④ 进攻锋利度（胜局均步短 + 将军密度）⑤ 残局精准度（30 题杀法命中率）⑥ 兑子激进度（均步吃子率）⑦ 稳健纪律（和棋率 + 长将/违规率）⑧ 工程算力利用（预算利用率 + P99 耗时）。
2. **高光名局自动打捞（M2 四强总决赛 + 主循环）**：
   - 按戏剧张力评分（绝杀而非限着判和、短步速杀或百步翻盘、将军频次、高子力交换强度）筛选 **Top 10 名局**，以标准 JSONL 导出至 `data/replays/arena_finals_highlights/`（附 `index.json`），可直接供前端回放页和 Playwright 1080p 自动录屏脚本消费。
3. **统一产物目录**：
   - `tournament_manifest.json`
   - `01_baseline_and_tactics/` .. `07_time_and_handicap/`
   - `MASTER_REPORT.md` & `master_summary.json`（同步至 `data/arena/xiangqi_v1/master_summary.json` 供前端 `/api/arena/summary` 直接读取）
   - `charts/`（由 `scripts/plot_tournament_charts.py` 产出的 1080p 中文统计图表）
