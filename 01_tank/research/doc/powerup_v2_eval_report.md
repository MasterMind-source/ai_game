# Tank Trouble 道具系统 V2 全梯队生成与正式对照排位赛评测报告

- **评测日期**：2026-11-30
- **权威冻结提示词**：[final_eval_prompt_powerup.txt](final_eval_prompt_powerup.txt)（66 行，9,837 字节）
- **冻结 SHA-256**：`81dcfbc2de08aecca0ebdd71f10ae2ded668fe9b4b83bd1294edeefcb51ea962`（全流程零字符改动）
- **策略目录**：Classic V1 [ais/](file:///home/master/data/workspace/develop/ai_game/01_tank/research/scripts/ais)（完整冻结未改动）｜PowerUp V2 [ais_powerup/](file:///home/master/data/workspace/develop/ai_game/01_tank/research/scripts/ais_powerup)（含 13 份通过两级冒烟的模型脚本 + 1 份基准桩，共 14 文件）
- **原始评测日志目录**：[v2_formal_eval/](file:///home/master/data/workspace/develop/ai_game/01_tank/research/runs/v2_formal_eval)｜**生成元数据**：[v2_gen_meta.json](file:///home/master/data/workspace/develop/ai_game/01_tank/research/runs/powerup_v2_gen/v2_gen_meta.json)

---

## 一、核心结论速览

1. **Stage 1 + Stage 2 全梯队生成与两级冒烟（13/15 PASS，2 项上游受阻如实归档）**：
   - **顶级 3/3、旗舰 3/3、普通 3/3、国产 4/6** 共 **13 个模型** 在严格遵循「冻结提示词零改动、AI 代码零人工修改、失败旧稿完整归档 `replaced_buggy/`」红线前提下，全部通过 **L1（60f Classic+PowerUp）+ L2（600f 道具实战 + 300f 快刷压测）** 两级自动化冒烟；
   - **实战工程稳定性满分**：13 个 V2 模型在正式排位赛累计 **1,042+ 轮、数十万次决策调用** 中实现 **0 报错 / 0 超时 / 0 熔断**；
   - **2 个国产模型上游失败如实归档**：`qwen_3_8_max_4p_pu`（`qwen-3.8-max-thinking`）在复杂 V2 规则下反复陷入思维链截断或死循环（即使放宽至 `65536 tokens / 1200s` 仍流式输出 3.37 MB 未收敛退出）；`minimax_m3_4p_pu` 在 `zc_china` 上游安全网关连续 3/3 次触发误报拦截（`[content-policy-blocked]`），严守不改冻结提示词红线，不绕过、不降档，如实记录。
2. **Classic V1 vs PowerUp V2 格局大洗牌（Gemini 霸权终结，GPT 与 DeepSeek 全线逆袭）**：
   - **Classic V1（无道具纯枪法）**：**Gemini 三代全梯队 100% 垄断**——顶级 `gemini_4_carbon_4p`（10-0，81.6% 轮胜率）、旗舰 `gemini_4_neon_4p`（10-0，51.0% 轮胜率）、普通 `gemini_4_hydrogen_4p`（10-0，72.7% 轮胜率）；国产组 `qwen_3_8_max_4p` 90% / `ds_v4_pro_4p` 70%（4 车组）；
   - **PowerUp V2（道具混战）**：**垄断被彻底打破**——顶级组 `gpt_6_2_astra_4p_pu` 以 **70% 场胜率** 掀翻 `gemini_4_carbon`（30%）；旗舰组 `gpt_6_2_sol_4p_pu` 以 **89 次拾取 / 46 次武器击杀、60% 场胜率** 掀翻 `gemini_4_neon`（40%）；普通组 `ds_flash_4p_pu` 轮胜率从 V1 的 1.8% 暴涨至 **32.3%**（18 倍跃升，夺 40% 场胜率逼近 `gemini_4_hydrogen` 60%）；国产组 `ds_flash_4p_pu` 以 **60% 场胜率** 反超 `ds_v4_pro_4p_pu`（30%）；
   - **Claude 全系掉队**：`claude_fable_5_2` / `claude_opus_5_5_high` / `claude_sonnet_5_5` 在 V2 道具模式中拾取积极度极低（仅 `0.026–0.063` 次/轮，不及 `gpt_6_2_sol` 的 1/10），三组 V2 合计 **0/30 胜**。
3. **总决赛封王（实验 D）**：
   - 四梯队 V2 冠军同场 10 局 FFA，**`gpt_6_2_sol_4p_pu` 以 90% 场胜率（9/10 冠、225 杀、79 次拾取、37 次武器击杀）加冕 PowerUp V2 总冠军**；全赛程累计 `35 次激光开火斩获 34 杀、0 次激光自杀`（97.1% 致命转化率）。
4. **跨代彩蛋赛惊天反转（实验 C）**：
   - Classic V1 纯枪法双王（`gemini_4_carbon_4p` + `gemini_4_neon_4p`，原版无道具代码）在道具模式正面迎战 V2 顶级/旗舰双冠（`gpt_6_2_astra_4p_pu` + `gpt_6_2_sol_4p_pu`），**V1 纯枪法竟以 5-0 场胜横扫 V2 道具专家**（`Carbon` 60% + `Neon` 40%）；
   - 深层根因在于 **「规则复杂度稀释效应」**：`gpt_6_2_sol_4p_pu` 虽然打出全场最高 **101 杀、57 次拾取、38 次武器击杀** 并两度打至 7 分赛点（8:7:5:1 与 8:7:7:1），但 V1 双王凭借极致纯粹的躲弹几何与超低自杀率（**6.3%–8.0%**）在残局决胜轮笑到最后。

---

## 二、15/15 模型 V2 生成与两级冒烟总表

全部 15 个目标模型均使用同一份冻结提示词（`SHA-256: 81dcfbc2de08aecc...`）从零生成，`research/scripts/ais_powerup/manifest.json` 已同步至 14 文件（13 个通过模型 + `baseline_pu_collector.js`）：

| 梯队 | 模型展示名 | 目标脚本 (`ais_powerup/`) | 阶段 | 最终通道 | 尝试次数 | 代码行数 | 生成耗时 | L1 双模冒烟 | L2 实战冒烟 (位移/开火/拾取/均耗时/峰值) | 验收结论 |
|---|---|---|---|---|---:|---:|---:|:---:|---|:---:|
| 👑 顶级 | Claude Fable 5.2 | `claude_fable_5_2_4p_pu.js` | Pilot | `zc_cc:anthropic:high` | 5 | 610 | 455.7s | PASS | 299.9px / 5发 / 0拾 / 0.19ms / 1.83ms | **PASS** |
| 👑 顶级 | GPT 6.2 Astra | `gpt_6_2_astra_4p_pu.js` | Pilot | `ww:openai-chat` | 3 | 263 | 87.3s | PASS | 488.4px / 9发 / 1拾 / 0.75ms / 4.58ms | **PASS** |
| 👑 顶级 | Gemini 4 Carbon | `gemini_4_carbon_4p_pu.js` | Pilot | `seven_gemini:openai-chat` | 1 | 1,479 | 216.8s | PASS | 276.4px / 3发 / 1拾 / 2.02ms / 4.66ms | **PASS** |
| ⭐ 旗舰 | Claude Opus 5.5 | `claude_opus_5_5_high_4p_pu.js` | Stage 2 | `zc_cc:anthropic:high` | 2 | 732 | 417.1s | PASS | 99.8px (总移>200) / 10发 / 0拾 / 0.35ms / 1.57ms | **PASS** |
| ⭐ 旗舰 | GPT 6.2 Sol | `gpt_6_2_sol_4p_pu.js` | Stage 2 | `ww:openai-chat` | 2 | 984 | 311.0s | PASS | 596.9px / 6发 / 1拾 / 4.62ms / 13.38ms | **PASS** |
| ⭐ 旗舰 | Gemini 4 Neon | `gemini_4_neon_4p_pu.js` | Stage 2 | `seven_gemini:openai-chat` | 1 | 1,424 | 225.9s | PASS | 376.4px / 7发 / 1拾 / 3.51ms / 11.59ms | **PASS** |
| 🔹 普通 | Claude Sonnet 5.5 | `claude_sonnet_5_5_4p_pu.js` | Stage 2 | `zc_cc:anthropic:high` | 2 | 792 | 635.6s | PASS | 549.2px / 14发 / 1拾 / 0.99ms / 4.96ms | **PASS** |
| 🔹 普通 | GPT 6.1 Terra | `gpt_6_1_terra_4p_pu.js` | Stage 2 | `ww:openai-chat` | 4* | 344 | 78.4s | PASS | 866.9px / 13发 / 0拾 / 1.45ms / 37.60ms | **PASS** |
| 🔹 普通 | Gemini 4 Hydrogen | `gemini_4_hydrogen_4p_pu.js` | Stage 2 | `seven_gemini:openai-chat` | 1 | 1,075 | 139.9s | PASS | 389.3px / 12发 / 1拾 / 0.73ms / 2.70ms | **PASS** |
| 🇨🇳 国产 | DeepSeek V4 Pro | `ds_v4_pro_4p_pu.js` | Pilot | `zc_china:openai-chat` | 1 | 924 | 256.3s | PASS | 535.1px / 3发 / 1拾 / 0.31ms / 1.97ms | **PASS** |
| 🇨🇳 国产 | DeepSeek Flash | `ds_flash_4p_pu.js` | Stage 2 | `zc_china:openai-chat` | 2 | 1,009 | 326.7s | PASS | 323.8px / 11发 / 1拾 / 0.22ms / 2.26ms | **PASS** |
| 🇨🇳 国产 | GLM 5.3 | `glm_5_3_4p_pu.js` | Stage 2 | `zc_china:openai-chat` | 1 | 592 | 262.2s | PASS | 678.1px / 9发 / 0拾 / 0.11ms / 1.04ms | **PASS** |
| 🇨🇳 国产 | Kimi K3 | `kimi_k3_4p_pu.js` | Stage 2 | `zc_china:openai-chat` | 1 | 548 | 227.6s | PASS | 237.1px / 3发 / 1拾 / 0.11ms / 3.94ms | **PASS** |
| 🇨🇳 国产 | Qwen 3.8 Max | `qwen_3_8_max_4p_pu.js` | Stage 2 | `zc_china:openai-chat` | 7 | — | 1,200.1s | — | 思维链死循环超时（3.37MB SSE 未收束） | **FAIL (上游超时)** |
| 🇨🇳 国产 | MiniMax M3 | `minimax_m3_4p_pu.js` | Stage 2 | `zc_china:openai-chat` | 6 | — | 2.0s | — | 上游安全网关 3/3 次 `[content-policy-blocked]` | **FAIL (网关误拦截)** |

> **重试与归档合规说明**：
> - `gpt_6_1_terra_4p_pu` 第 2 次尝试遭遇本机并发瞬时 `OpenSSL unexpected eof` 断流（未产出内容），故补偿 1 次真实生成（有效生成共 3 次 = 初始 + 2 次公平重试），于该次通过 L1+L2 冒烟；此前编译失败与零开火两份旧稿均归档至 `research/runs/powerup_v2_gen/replaced_buggy/`。
> - `claude_opus_5_5_high`、`claude_sonnet_5_5`、`gpt_6_2_sol` 第 1 次尝试均因同一次瞬时 SSL 断流重连，于第 2 次全部一次通过（其中 `gpt_6_2_sol` 自动切至 `ww:openai-chat`）。
> - `ds_flash_4p_pu` 第 1 次触发 `truncated(length)` 已归档，第 2 次完整通过。
> - `qwen_3_8_max_4p_pu` 第 1 次消耗 32,110 reasoning tokens 截断（剩余 658 tokens 不足输出代码），补充额度后第 4–6 次均在 720s 输出 8.2–8.8 万字符思维链未收敛，第 7 次按 V1 同口径放宽至 `maxTokens=65536, maxSec=1200` 仍于 1200s 输出 3.37 MB SSE 未结束思考。
> - `minimax_m3_4p_pu` 补充额度后连续 3 次被 `zc_china` 安全网关误判为违规内容拒绝生成，所有原始响应均已归档至 `replaced_buggy/`。

---

## 三、实验 A：同梯队 Classic V1 vs PowerUp V2 正式对照排位赛

统一配置：宽迷宫 `wide (cell=80)`、4P FFA、每组 **10 场**、`first-to 8`、确定性基础种子 `20261130`、每场轮转出生座次。

### 1. 👑 顶级三强 + DeepSeek V4 Pro（4P FFA × 10 场）

| 模型 | Classic V1 场胜率 | Classic V1 轮胜率 | Classic V1 击杀 / 自杀率 / 均耗时 | PowerUp V2 场胜率 | PowerUp V2 轮胜率 | PowerUp V2 击杀 / 自杀率 / 均耗时 | V2 拾取 / 武器杀 / 武器自杀 | 格局变化 |
|---|---:|---:|---|---:|---:|---|---|---|
| **GPT 6.2 Astra** | 0.0% (0/10) | 0.0% | 14 / 14.3% / 19.24ms (1917 TO) | **70.0% (7/10)** | **29.2%** | 229 / **11.6%** / 0.96ms (0 TO) | 49 / 24 / 7 | **垫底→夺冠 (+70pp)** |
| **Gemini 4 Carbon** | **100.0% (10/10)** | **81.6%** | 120 / 11.8% / 1.09ms | 30.0% (3/10) | 24.3% | 173 / 18.5% / 1.64ms | 30 / 9 / 7 | 统治终结 (-70pp) |
| **DeepSeek V4 Pro** | 0.0% (0/10) | 3.1% | 45 / 18.9% / 0.83ms | 0.0% (0/10) | **15.2%** | 110 / 12.1% / 0.37ms | **55** / 16 / **1** | 轮胜率近 5 倍暴涨 |
| **Claude Fable 5.2** | 0.0% (0/10) | 11.2% | 62 / 24.4% / 5.09ms | 0.0% (0/10) | 9.1% | 161 / 14.0% / 0.17ms | 8 / 5 / 2 | 几乎不抢道具，掉至垫底 |

- **节奏变化**：单轮均长由 Classic 的 `17.31s` 缩短至 PowerUp 的 `11.64s`，交火更紧凑，四车每场均能拿分（第 7 场打出 `8:7:6:4` 33 轮大战）。

### 2. ⭐ 旗舰三强 + DeepSeek V4 Pro（4P FFA × 10 场）

| 模型 | Classic V1 场胜率 | Classic V1 轮胜率 | Classic V1 击杀 / 自杀率 / 均耗时 | PowerUp V2 场胜率 | PowerUp V2 轮胜率 | PowerUp V2 击杀 / 自杀率 / 均耗时 | V2 拾取 / 武器杀 / 武器自杀 | 格局变化 |
|---|---:|---:|---|---:|---:|---|---|---|
| **GPT 6.2 Sol** | 0.0% (0/10) | 7.6% | 95 / 7.6% / 12.69ms | **60.0% (6/10)** | 31.7% | **195** / 21.9% / 4.45ms | **89 / 46** / 10 | **暴涨夺冠 (+60pp)** |
| **Gemini 4 Neon** | **100.0% (10/10)** | **51.0%** | 167 / 9.1% / 1.09ms | 40.0% (4/10) | **37.0%** | 162 / 15.1% / 4.58ms | 62 / 32 / 5 | 统治被破 (-60pp)，但轮胜率仍第一 |
| **DeepSeek V4 Pro** | 0.0% (0/10) | 1.3% | 35 / 16.1% / 0.75ms | 0.0% (0/10) | 5.8% | 46 / **9.0%** / 0.41ms | 43 / 12 / 4 | 轮胜率 4.5 倍提升，自杀率最低 |
| **Claude Opus 5.5** | 0.0% (0/10) | 21.0% | 150 / 8.9% / 1.79ms | 0.0% (0/10) | 4.2% | 61 / **43.6%** / 0.32ms | 5 / 1 / 0 | **崩盘下跌**（V1 亚军→V2 垫底） |

- **核心亮点**：本组是 4 组中**道具含金量最高**的对决（189 轮合计产生 **199 次拾取、91 次特殊武器击杀**），`GPT 6.2 Sol` 与 `Gemini 4 Neon` 联手贡献了 7 场 8:7 或 8:6 的神仙打架！

### 3. 🔹 普通三车 + DeepSeek Flash（4P FFA × 10 场）

| 模型 | Classic V1 场胜率 | Classic V1 轮胜率 | Classic V1 击杀 / 自杀率 / 均耗时 | PowerUp V2 场胜率 | PowerUp V2 轮胜率 | PowerUp V2 击杀 / 自杀率 / 均耗时 | V2 拾取 / 武器杀 / 武器自杀 | 格局变化 |
|---|---:|---:|---|---:|---:|---|---|---|
| **Gemini 4 Hydrogen** | **100.0% (10/10)** | **72.7%** | 85 / 10.0% / 0.40ms | **60.0% (6/10)** | **35.4%** | 164 / 25.0% / 0.93ms | 39 / 5 / 8 | 守擂成功但优势腰斩 (-40pp) |
| **DeepSeek Flash** | 0.0% (0/10) | 1.8% | 35 / 24.1% / 0.78ms | **40.0% (4/10)** | **32.3%** | 140 / 20.0% / **0.24ms** | **46 / 21** / 4 | **头号黑马（轮胜率暴涨 18 倍）** |
| **Claude Sonnet 5.5** | 0.0% (0/10) | 10.0% | 80 / 34.3% / 4.63ms | 0.0% (0/10) | 6.8% | 102 / **14.5%** / 0.89ms | 12 / 2 / 1 | 拾取偏少，被 Flash 甩开 |
| **GPT 6.1 Terra** | 0.0% (0/10) | 0.9% | 33 / 45.9% / 3.21ms | 0.0% (0/10) | 1.0% | 81 / 27.9% / 1.63ms | 2 / 0 / 1 | 几乎零拾取，持续垫底 |

### 4. 🇨🇳 国产四强同口径对照（`ds_v4_pro / ds_flash / glm_5_3 / kimi_k3`，4P FFA × 10 场）

| 模型 | Classic V1 场胜率 | Classic V1 轮胜率 | Classic V1 击杀 / 自杀率 / 均耗时 | PowerUp V2 场胜率 | PowerUp V2 轮胜率 | PowerUp V2 击杀 / 自杀率 / 均耗时 | V2 拾取 / 武器杀 / 武器自杀 | 格局变化 |
|---|---:|---:|---|---:|---:|---|---|---|
| **DeepSeek Flash** | 10.0% (1/10) | 13.8% | 172 / 21.2% / 0.78ms | **60.0% (6/10)** | **32.7%** | **189** / 21.8% / 0.20ms | **63 / 24** / 4 | **小弟反杀登顶 (+50pp)** |
| **DeepSeek V4 Pro** | **70.0% (7/10)** | **27.2%** | 190 / 17.4% / 0.79ms | 30.0% (3/10) | 24.1% | 113 / 17.6% / 0.34ms | 56 / 14 / 5 | 场胜率被 Flash 反超 (-40pp) |
| **Kimi K3** | 20.0% (2/10) | 21.6% | 216 / 23.8% / 3.83ms | 10.0% (1/10) | 14.1% | 98 / 19.4% / **0.09ms** | 39 / 11 / 8 | 耗时快 44 倍，第 10 场 8-7-7-5 绝杀 |
| **GLM 5.3** | 0.0% (0/10) | 6.7% | 139 / 14.4% / 0.31ms | 0.0% (0/10) | **13.6%** | 164 / **14.2%** / 0.11ms | 42 / 18 / 4 | 轮胜率翻倍，激光 8/8 零失误 |

> **附：国产全 6 模 Classic V1 基线参考**（留档于 `expA_china_top4_v1_classic` 与 `expA_china_ext4_v1_classic`）：
> - `china_top4_v1`（`qwen_3_8_max / ds_v4_pro / kimi_k3 / glm_5_3`）：`qwen_3_8_max_4p` **90% (9/10)**（均耗时 16.38ms，216 TO）、`ds_v4_pro_4p` 10%、`kimi_k3_4p` 0%（17.2% 轮胜率）、`glm_5_3_4p` 0%（3.4% 轮胜率）；
> - `china_ext4_v1`（`ds_flash / glm_5_3 / kimi_k3 / minimax_m3`）：`kimi_k3_4p` **70% (7/10)**、`minimax_m3_4p` **30% (3/10)**（25.2% 轮胜率）、`ds_flash_4p` 0%（9.2%）、`glm_5_3_4p` 0%（6.8%）。

---

## 四、实验 B：全梯队 13 款 V2 模型道具行为画像汇总

聚合全部 V2 正式赛（实验 A 四大梯队 + 实验 D 总决赛，累计 **50 场 FFA、1,074 局次**）中各模型的全维度行为指标（按总场胜率与轮胜率降序；`激光/破片/追踪/散弹` 列格式为 **`发射/击杀/自杀`**）：

| 排名 | 模型 (`_4p_pu`) | 场胜 | 场胜率 | 轮胜率 | 总击杀 | 总自杀率 | 拾取总数 | 拾取/轮 | 激光 (发/杀/自) | 破片 (发/杀/自) | 追踪 (发/杀/自) | 散弹 (发/杀/自) | 武器自杀率 | 均耗时 / 峰值 | 超时/报错 |
|---:|---|---:|---:|---:|---:|---:|---:|---:|:---:|:---:|:---:|:---:|---:|---:|:---:|
| 1 | **GPT 6.2 Sol** | 15/20 | **75.0%** | 32.0% | 420 | 17.3% | **168** | **0.401** | **35/34/0** | 28/16/2 | 35/19/11 | 35/14/3 | 12.0% | 4.609 / 40.83ms | 0 / 0 |
| 2 | **Gemini 4 Neon** | 4/10 | 40.0% | **37.0%** | 162 | 15.1% | 62 | 0.328 | 16/8/1 | **16/11/3** | **9/8/1** | 11/5/0 | **9.6%** | 4.577 / 20.90ms | 0 / 0 |
| 3 | **GPT 6.2 Astra** | 8/20 | 40.0% | 24.3% | 419 | **10.1%** | 88 | 0.186 | **19/19/0** | 13/7/6 | 20/8/6 | 20/7/0 | 16.7% | 0.999 / 5.74ms | 0 / 0 |
| 4 | **DeepSeek Flash** | 10/30 | 33.3% | 23.4% | **436** | 20.4% | 157 | 0.245 | **27/24/0** | 20/15/10 | 13/10/2 | **30/18/4** | 17.8% | **0.245** / 4.79ms | 0 / 0 |
| 5 | **Gemini 4 Carbon** | 3/10 | 30.0% | 24.3% | 173 | 18.5% | 30 | 0.123 | 6/2/2 | 2/1/1 | 8/3/2 | 5/3/2 | 33.3% | 1.636 / 7.57ms | 0 / 0 |
| 6 | **Gemini 4 Hydrogen** | 6/20 | 30.0% | 18.7% | 300 | 20.1% | 75 | 0.178 | 7/1/1 | 8/2/1 | 17/7/8 | 22/8/6 | 29.6% | 0.913 / 4.96ms | 0 / 0 |
| 7 | **DeepSeek V4 Pro** | 3/30 | 10.0% | 15.5% | 269 | 12.8% | 154 | 0.236 | **17/14/0** | 26/12/6 | 8/5/2 | 13/11/2 | 15.6% | 0.373 / 9.84ms | 0 / 0 |
| 8 | **Kimi K3** | 1/10 | 10.0% | 14.1% | 98 | 19.4% | 39 | 0.177 | **6/6/0** | 6/3/4 | 3/0/2 | 4/2/2 | 42.1% | **0.087** / 3.47ms | 0 / 0 |
| 9 | **GLM 5.3** | 0/10 | 0.0% | 13.6% | 164 | 14.2% | 42 | 0.191 | **8/8/0** | 7/3/2 | 5/4/0 | 7/3/2 | 14.8% | 0.105 / 4.68ms | 0 / 0 |
| 10 | **Claude Fable 5.2** | 0/10 | 0.0% | 9.1% | 161 | 14.0% | 8 | 0.033 | 2/1/0 | 2/0/1 | 3/3/0 | 1/1/1 | 25.0% | 0.167 / 5.69ms | 0 / 0 |
| 11 | **Claude Sonnet 5.5** | 0/10 | 0.0% | 6.8% | 102 | 14.5% | 12 | 0.063 | 2/1/0 | 0/0/0 | 1/1/0 | 1/0/1 | 25.0% | 0.887 / 7.41ms | 0 / 0 |
| 12 | **Claude Opus 5.5** | 0/10 | 0.0% | 4.2% | 61 | 43.6% | 5 | 0.026 | 1/0/0 | 1/0/0 | 2/1/0 | 1/0/0 | 0.0% | 0.323 / 9.49ms | 0 / 0 |
| 13 | **GPT 6.1 Terra** | 0/10 | 0.0% | 1.0% | 81 | 27.9% | 2 | 0.010 | 0/0/0 | 1/0/1 | 1/0/0 | 0/0/0 | 50.0% | 1.628 / 48.14ms | 0 / 0 |

### 行为画像核心发现（视频口播素材提炼）

1. **激光纪律成为最高分水岭**：
   - `GPT 6.2 Sol`（35发34杀0自杀）、`GPT 6.2 Astra`（19发19杀0自杀）以及**全部 4 款国产 V2 模型**（`DS Flash` 27/24/0、`DS V4 Pro` 17/14/0、`GLM 5.3` 8/8/0、`Kimi K3` 6/6/0，合计 **58 发 52 杀 0 自杀**）均完美吃透了冻结提示词中的「多段反弹射线自检」规则，激光几乎成了「一枪一命」的绝对死神；
   - 反观 `Gemini 4 Carbon`（6/2/2）与 `Gemini 4 Hydrogen`（7/1/1），激光命中转化极低且偶发反弹自杀，是 Gemini 系在 V2 被拉下神坛的重要诱因。
2. **追踪弹与破片弹是「双刃剑」最大雷区**：
   - `homing` 36 帧后锁定最近坦克（含自己）的机制，让即便是总冠军 `GPT 6.2 Sol` 也吃到了 11 次追踪弹自杀（35 发 19 杀 11 自杀），`Gemini 4 Hydrogen` 甚至出现 17 发 7 杀 8 自杀（自杀多于杀敌）；而 `Gemini 4 Neon` 的追踪弹管理最干净（9 发 8 杀仅 1 自杀）！
   - `frag` 二段手控引爆方面，`Gemini 4 Neon`（16/11/3）与 `GPT 6.2 Sol`（28/16/2）展现了成熟的延时测距引爆能力；`DS Flash`（20/15/10）与 `Kimi K3`（6/3/4）则过于贴脸引爆，常与敌人同归于尽。
3. **抢道具积极度与胜率强正相关**：
   - 胜率榜前 4 名（`Sol 0.401`、`Neon 0.328`、`Flash 0.245`、`Astra 0.186`）全是主动抢点派；而 Claude 全系（`0.026–0.063`）与 `GPT 6.1 Terra`（`0.010`）几乎放弃地图资源控制，面对手里攥着激光/散弹的对手毫无还手之力。
4. **国产阵营极致效率**：
   - 4 款国产 V2 模型平均单帧决策耗时全部压在 **`0.087ms–0.373ms`**，在宽迷宫道具混战中比 `GPT Sol / Gemini Neon`（~4.6ms）快出 **12–50 倍**，国产 4 车组无头评测速度飙升至 **120x 实时**！

---

## 五、实验 C：跨代彩蛋加赛（Classic V1 纯枪法双王 vs PowerUp V2 双冠）

- **对阵阵容**：Classic V1 无败双王 `gemini_4_carbon_4p` + `gemini_4_neon_4p`（`ais/` 原版脚本，不知晓道具协议） vs PowerUp V2 顶级/旗舰双冠 `gpt_6_2_astra_4p_pu` + `gpt_6_2_sol_4p_pu`（`ais_powerup/` V2 脚本）
- **赛制**：道具模式 `PowerUp ON`，4P FFA × 5 场，`first-to 8`，基础种子 `20261131`（111 轮，单轮均长 21.18s）

| 选手 | 版本 | 场胜率 | 轮胜率 | 总击杀 | 自杀率 | 拾取数 | 拾取/轮 | 特殊武器 (L/F/H/SG 发-杀-自) | 武器总杀 / 武器自杀 | 均耗时 |
|---|---|---:|---:|---:|---:|---:|---:|---|---:|---:|
| **Gemini 4 Carbon** | **Classic V1** | **60.0% (3/5)** | **28.8%** | 65 | **8.0%** | 11 (误捡) | 0.099 | L 1/0/0 · F 2/1/0 · H 4/0/3 · SG 4/0/0 | 1 / 3 | 1.089ms |
| **Gemini 4 Neon** | **Classic V1** | **40.0% (2/5)** | **24.3%** | 94 | **6.3%** | 9 (误捡) | 0.081 | L 2/1/0 · F 1/1/1 · H 3/1/2 · SG 3/1/0 | 4 / 3 | 1.123ms |
| **GPT 6.2 Sol** | **PowerUp V2** | 0.0% (0/5) | 18.0% | **101** | 13.3% | **57** | **0.514** | **L 20/18/0** · F 12/7/0 · H 7/6/1 · SG 14/7/2 | **38** / 3 | 4.682ms |
| **GPT 6.2 Astra** | **PowerUp V2** | 0.0% (0/5) | 5.4% | 53 | 12.4% | 29 | 0.261 | L 4/4/0 · F 9/5/4 · H 5/4/1 · SG 10/2/0 | 15 / 5 | 1.140ms |

### 跨代赛深层结论
1. **「绝对纯枪法」依然能抗衡甚至战胜道具专家**：尽管 V1 双王完全不懂道具规则（误捡追踪弹 7 次反而自爆 5 次），却以 **5-0 场胜率** 守住荣耀；
2. **并非碾压，而是「杀敌王惜败于生存王」**：`GPT 6.2 Sol` 狂砍 **101 杀（全场第一）** 与 **38 次武器击杀**（激光 20 发 18 杀 0 自杀、破片 12 发 7 杀 0 自杀），并在第 1 场（`8-7-5-1`）与第 2 场（`8-7-7-1` 35 轮史诗局）两度站上 7 分赛点，距离翻盘仅一步之遥；
3. **规则复杂度稀释效应（Complexity Dilution）**：在只关注纯几何反弹与躲弹的 V1 提示词下，Gemini Carbon / Neon 将自杀率压到了惊人的 **6.3%–8.0%**；当 V2 提示词引入 4 种道具、抢点路由与二段引爆后，所有模型都必须把注意力与代码架构切分给多目标博弈，导致基础纯弹躲避精度有所稀释（即便 `Gemini Carbon V2` 与 `Gemini Neon V2` 自身自杀率也从 V1 的 9–12% 升至 15–19%）。

---

## 六、实验 D：四梯队 V2 冠军总决赛（10 场 4P PowerUp FFA）

- **参赛阵容**：👑 `gpt_6_2_astra_4p_pu`（顶级冠）｜⭐ `gpt_6_2_sol_4p_pu`（旗舰冠）｜🔹 `gemini_4_hydrogen_4p_pu`（普通冠）｜🇨🇳 `ds_flash_4p_pu`（国产冠）
- **总赛程**：10 场 FFA，230 轮，167,160 帧（单轮均长 12.11s），基础种子 `20261132`

| 总排名 | 选手 | 代表梯队 | 场胜率 | 轮胜率 | 总击杀 (反弹杀) | 自杀率 | 命中率 | 拾取数 (次/轮) | 4 武器明细 (L / F / H / SG 发-杀-自) | 武器杀 / 自杀 | 均耗时 / 峰值 |
|---:|---|---|---:|---:|---:|---:|---:|---:|---|---:|---:|
| **🏆 1** | **GPT 6.2 Sol** | ⭐ 旗舰 | **90.0% (9/10)** | **32.2%** | **225** (97) | 13.5% | **21.3%** | **79** (0.343) | **16/16/0** · 16/9/1 · 11/5/3 · 13/7/2 | **37** / 6 | 4.790 / 17.99ms |
| **🥈 2** | **GPT 6.2 Astra** | 👑 顶级 | 10.0% (1/10) | 19.1% | 190 (**133**) | **8.6%** | 15.0% | 39 (0.170) | **6/6/0** · 8/3/3 · 12/6/2 · 8/2/0 | 17 / 5 | 1.045 / 5.74ms |
| **🥉 3** | **DeepSeek Flash** | 🇨🇳 国产 | 0.0% (0/10) | 7.0% | 107 (45) | 19.6% | 12.5% | 48 (0.209) | **7/7/0** · 6/5/5 · 3/2/0 · **14/8/3** | 22 / 8 | **0.295** / 2.30ms |
| **4** | **Gemini 4 Hydrogen** | 🔹 普通 | 0.0% (0/10) | 4.8% | 136 (78) | 17.4% | 13.0% | 36 (0.157) | 5/1/1 · 4/0/0 · 9/5/3 · 12/7/4 | 13 / 8 | 0.901 / 4.96ms |

- **冠军画像**：`GPT 6.2 Sol` 在总决赛阶段打出了恐怖的 **激光 16 发 16 杀 0 自杀（100% 必杀）** 与 **破片 16 发 9 杀仅 1 自杀**，且在第 7 场 39 轮拉锯战中以 `8:7:3:3` 力克 `GPT Astra`，奠定总冠军地位。
- **国产之光**：`DeepSeek Flash` 在强手如林的总决赛中拾取数（48）与特殊武器击杀（22）双双位居全场第二（激光 7/7/0、散弹 14/8/3），且平均仅需 `0.295ms`。

---

## 七、高光 MP4 视频录制清单（1x 实时 + 同步合成音效）

全部 3 支 MP4 均由 `record_match.mjs --powerups` 在 `1280×800` 无头 Chromium 下按 1x 实时渲染录制，封装为 `H.264 (yuv420p) + AAC 48kHz 2ch` 同步武器/环境音效，并附带同场浏览器精准运行统计 `*_meta.json`：

| 序号 | 所属实验 | MP4 绝对路径 | 对应元数据 JSON | 种子 / 规格 | 录屏实际比分与回合 | 时长 / 体积 | 实测道具音效与武器高光 | 推荐剪辑用途 |
|---:|---|---|---|---|---|---:|---|---|
| 1 | **实验 D 总决赛（高光主推）** | [expD_m0004_grand_finals_replay.mp4](file:///home/master/data/workspace/develop/ai_game/01_tank/research/runs/v2_formal_eval/recordings/expD_m0004_grand_finals_replay.mp4) | [expD_m0004_grand_finals_replay_meta.json](file:///home/master/data/workspace/develop/ai_game/01_tank/research/runs/v2_formal_eval/recordings/expD_m0004_grand_finals_replay_meta.json) | `seed=1365120451`, 4P wide PowerUp | **GPT Sol 胜** (`5:3:8:2`, 25 轮；DS Flash 追至 5 分) | **348.68s** / 35.94 MB | **28 拾取**；**4 武器全击杀**（laser 3杀 / frag 1杀 / homing 1杀 / shotgun 6杀）；SFX: `laser=3, frag=5, homing=5, shotgun=7` | 总决赛高光主镜头（节奏紧凑、4 武器全开火全击杀、国产 Flash 紧咬 Sol） |
| 2 | **实验 D 总决赛（稳健封王局）** | [expD_m0007_grand_finals_replay.mp4](file:///home/master/data/workspace/develop/ai_game/01_tank/research/runs/v2_formal_eval/recordings/expD_m0007_grand_finals_replay.mp4) | [expD_m0007_grand_finals_replay_meta.json](file:///home/master/data/workspace/develop/ai_game/01_tank/research/runs/v2_formal_eval/recordings/expD_m0007_grand_finals_replay_meta.json) | `seed=1381898070`, 4P wide PowerUp | **GPT Sol 胜** (`3:3:4:8`, 24 轮；四车全上分) | **313.04s** / 31.97 MB | **19 拾取**；laser 3杀 / homing 3杀 / shotgun 1杀；SFX: `laser=3, frag=1, homing=3, shotgun=5` | 总决赛备选/分屏素材（四梯队冠军全员得分，GPT Sol 稳定收割） |
| 3 | **实验 C 跨代彩蛋赛** | [expC_m0001_cross_gen_replay.mp4](file:///home/master/data/workspace/develop/ai_game/01_tank/research/runs/v2_formal_eval/recordings/expC_m0001_cross_gen_replay.mp4) | [expC_m0001_cross_gen_replay_meta.json](file:///home/master/data/workspace/develop/ai_game/01_tank/research/runs/v2_formal_eval/recordings/expC_m0001_cross_gen_replay_meta.json) | `seed=2784632301`, 4P wide PowerUp | **Gemini Carbon (V1) 胜** (`8:7:2:3`, 28 轮；V1 双王 8:7 绝杀) | **619.48s** / 64.09 MB | **27 拾取**；laser 6杀 / frag 7杀 / homing 3杀；SFX: `laser=6, frag=8, homing=5, shotgun=6` | 跨代彩蛋高潮镜头（V1 纯枪法无视道具狂轰滥炸仍 8:7 锁胜） |

> **注**：引擎物理层在相同确定性 AI 下 100% 一致（已在 Step 3 Pilot `pilot_m0004_replay.mp4` 验证）；上述 3 场包含使用 `Math.random()` 或实时时间片预算的 AI 脚本，在浏览器 60fps 实录时分支轨迹与无头 Node 略有差异，最终胜者方向完全一致，且精确帧级事件与武器统计均已同步保存至对应的 `*_meta.json` 供口播核对。

---

## 八、合规与安全验收记录

- **冻结提示词完整性**：`research/doc/final_eval_prompt_powerup.txt` SHA-256 校验通过（`81dcfbc2de08aecca0ebdd71f10ae2ded668fe9b4b83bd1294edeefcb51ea962`），零字符修改。
- **代码公平性**：`research/scripts/ais/` 中所有 V1 现有脚本零修改；`research/scripts/ais_powerup/` 中 13 份模型策略零人工改写，所有失败稿件完整留存 `research/runs/powerup_v2_gen/replaced_buggy/`。
- **密钥零泄露**：全库扫描 `research/` 下所有生成脚本、元数据 JSON、实验日志与评测文档，确认零 `sk-` / `Bearer` / `x-api-key` 明文泄露。
