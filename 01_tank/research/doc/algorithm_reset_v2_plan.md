# 4. 全梯队 AI 算法重置与双轨（Classic V1 / PowerUp V2）生成评测方案

- **文档版本**：`v1.0-draft`
- **关联文档**：[final_eval_prompt.txt](final_eval_prompt.txt)、[model_tier_completion_plan.md](model_tier_completion_plan.md)、[powerup_catalog.md](powerup_catalog.md)

---

## 一、核心结论：双轨保留（非破坏性重置）

增加道具系统后，**必须基于全新道具版提示词让模型从零生成 V2 策略，同时完整冻结并保留现有 17 个 V1 经典策略，形成「两套独立算法、两条正式赛道」**：

| 维度 | 赛道 A：Classic V1（无道具纯净赛） | 赛道 B：PowerUp V2（道具混战赛） |
|---|---|---|
| **策略目录** | `research/scripts/ais/`（**冻结不动**） | `research/scripts/ais_powerup/`（**全新生成**） |
| **权威提示词** | `research/doc/final_eval_prompt.txt` (`cf927d5f8da5f2fc`) | `research/doc/final_eval_prompt_powerup.txt`（**已冻结** `81dcfbc2de08aecc`） |
| **考察核心能力** | 纯粹几何反弹、A* 寻路、15Hz 惯性控制与躲弹硬实力 | 复杂规则建模、抢点/击杀/保命多目标博弈、两段式时序操作、50ms 算力预算分配 |
| **为什么不能用 V1 直接跑道具赛** | V1 不知晓 `pickups` / `weapon` / `bullet.kind`，不会抢点；误捡激光/破片弹时会按普通弹逻辑乱射自杀，遇到追踪导弹无法正确避险 | V2 从零针对完整协议编写，可真实衡量模型面对复杂规则时的架构鲁棒性与战术上限 |
| **视频叙事价值** | **上半场**：纯枪法定座次（高确定性基准） | **下半场**：道具入局看格局洗牌 + 彩蛋加赛「V1 纯枪法霸主 vs V2 道具专家」 |

---

## 二、新版权威提示词设计方案（`final_eval_prompt_powerup.txt`）

为保证公平性与控制模型代码膨胀，新版提示词严格以现有 [final_eval_prompt.txt](final_eval_prompt.txt)（49 行）为基底，**增量扩充约 28~35 行**（总长控制在 ~80 行内），绝不堆砌冗长散文。

### 1. 增量补充的 3 个核心区块
1. **更新 `state` 协议定义**：补充 `env.powerupsEnabled`、`env.powerups`、`pickups`、`you.weapon` / `you.shield`、`tanks[i].weapon` / `shield`、`bullets[i].{id, kind, age, life, r, targetId}`。
2. **精炼 4+1 道具规则表**：逐条写明 `laser`、`frag`、`homing`、`shotgun`（及条件生效的 `shield`）的精确数值、触发方式、自伤规则与单武器槽互斥规则。
3. **新增「道具模式专属防坑指南」（6 条实战级约束）**：
   - **坑 1（`frag` 15Hz 误自爆）**：每次决策动作持续 4 物理帧；发射 `frag` 母弹后，`weapon.armed === true` 且 `armAge >= 8` 时再返回 `fire: true` 才会手动引爆。未确认母弹靠近敌人且远离自己前，**必须把 `fire` 置 `false`**，避免持续按住 `fire` 在第 8 帧贴脸自爆。
   - **坑 2（`laser` 瞬发反弹自杀）**：激光开火当帧即时结算，第 0 段不伤己，但经过任意墙面反射（`>= 1` 次）扫回自己立刻自杀。开火前必须做完整多段射线自检，确认先命中敌人且不先扫回自己。
   - **坑 3（`homing` 回头反杀与诱敌）**：追踪导弹前 36 帧直行安全，第 36 帧起沿迷宫最短路追踪**最近存活坦克（含发射者自己）**！发射后务必拉开与导弹的迷宫距离或将敌车置于导弹更近侧；躲避追踪弹不能按直线弹道预测，应结合迷宫距离逃离或借第三方转移锁定。
   - **坑 4（`shotgun` 节奏与弹容）**：散弹 5 发不占普通 5 发弹容，适合中近距离压制封路，但在窄通道贴墙发射极易被 5 发反弹流弹围死，开火前需评估反弹密度。
   - **坑 5（躲弹模拟区分 `bullet.kind`）**：场上同时存在普通弹、慢速母弹（3.0）、高速破片（4.6）、散弹（4.2）和自导追踪弹（2.9），不可全部写死 `bspd = 3.4` 预测，应直接用 `b.vx / b.vy / b.r / b.kind / b.life`。
   - **坑 6（抢道具的 50ms 算力与风险控制）**：切忌对场上每个道具每帧重算一次全图 A*，可将敌人与道具共享同一份单源 BFS 距离场；**保命优先级始终高于抢道具**，手握主动武器时不要再盲目去撞地上的其他主动道具。

---

## 三、全梯队 15 模型重置清单与通道映射

复用 [model_tier_completion_plan.md](model_tier_completion_plan.md) 已实测跑通的 API 通道与流式参数规范（全部遵循 **零明文密钥入命令行/日志** 红线）：

| 梯队 | 展示名称 | `modelKey` | 目标 Model ID | 推荐通道 | V2 目标脚本 (`research/scripts/ais_powerup/`) | 阶段 |
|---|---|---|---|---|---|---|
| **👑 顶级** | `Claude Fable 5.2` | `claude_fable_5_2` | `claude-fable-5-2` | `zc_cc.env` (`effort: high`, 64k) | `claude_fable_5_2_4p_pu.js` | **Stage 1 Pilot** |
| **👑 顶级** | `GPT 6.2 Astra` | `gpt_6_2_astra` | `gpt-6.2-astra` | `zc.env`（或 Codex App 隔离单轮） | `gpt_6_2_astra_4p_pu.js` | **Stage 1 Pilot** |
| **👑 顶级** | `Gemini 4 Carbon` | `gemini_4_carbon` | `gemini-4-carbon` | `seven_gemini.env` (65k) | `gemini_4_carbon_4p_pu.js` | **Stage 1 Pilot** |
| **⭐ 旗舰** | `Claude Opus 5.5` | `claude_opus_5_5_high` | `claude-opus-5-5` | `zc_cc.env` (`effort: high`, 64k) | `claude_opus_5_5_high_4p_pu.js` | Stage 2 |
| **⭐ 旗舰** | `GPT 6.2 Sol` | `gpt_6_2_sol` | `gpt-6.2-sol` | `zc.env` / `ww.env` (32k) | `gpt_6_2_sol_4p_pu.js` | Stage 2 |
| **⭐ 旗舰** | `Gemini 4 Neon` | `gemini_4_neon` | `gemini-4-neon` | `seven_gemini.env` (32k) | `gemini_4_neon_4p_pu.js` | Stage 2 |
| **🔹 普通** | `Claude Sonnet 5.5` | `claude_sonnet_5_5` | `claude-sonnet-5-5` | `zc_cc.env` (64k) | `claude_sonnet_5_5_4p_pu.js` | Stage 2 |
| **🔹 普通** | `GPT 6.1 Terra` | `gpt_6_1_terra` | `gpt-6.1-terra` | `ww.env` (32k) | `gpt_6_1_terra_4p_pu.js` | Stage 2 |
| **🔹 普通** | `Gemini 4 Hydrogen` | `gemini_4_hydrogen` | `gemini-4-hydrogen` | `seven_gemini.env` (32k) | `gemini_4_hydrogen_4p_pu.js` | Stage 2 |
| **🇨🇳 国产** | `DeepSeek V4 Pro` | `ds_v4_pro` | `deepseek-v4-pro` | `ds.env` / `zc_china.env` (32k) | `ds_v4_pro_4p_pu.js` | **Stage 1 Pilot** |
| **🇨🇳 国产** | `DeepSeek Flash` | `ds_flash` | `deepseek-flash` | `ds.env` / `zc_china.env` (32k) | `ds_flash_4p_pu.js` | Stage 2 |
| **🇨🇳 国产** | `GLM 5.3` | `glm_5_3` | `glm-5.3` | `zc_china.env` (32k) | `glm_5_3_4p_pu.js` | Stage 2 |
| **🇨🇳 国产** | `Kimi K3` | `kimi_k3` | `kimi-k3` | `zc_china.env` (32k) | `kimi_k3_4p_pu.js` | Stage 2 |
| **🇨🇳 国产** | `Qwen 3.8 Max` | `qwen_3_8_max` | `qwen3.8-max` | `zc_china.env` (SSE, 32k) | `qwen_3_8_max_4p_pu.js` | Stage 2 |
| **🇨🇳 国产** | `MiniMax M3` | `minimax_m3` | `minimax-m3` | `zc_china.env` (剥离 `<think>`) | `minimax_m3_4p_pu.js` | Stage 2 |
| **🧪 基准** | `道具收集基准` | `baseline_pu_collector` | 人工编写基准桩 | 本地手写 | `baseline_pu_collector.js` | **Stage 0** |

> 注：`doubao` 仍沿用现有约定，待本机代理 TLS 边界放行后再视需要追加。

---

## 四、三阶段落地流程与质量门禁（防一次性重抽踩坑）

### Stage 0：基准桩与引擎验收（零 API 消耗）
- 手写 1 份轻量规则基准脚本 `baseline_pu_collector.js`（会自动寻路捡最近道具并依次演示激光/破片/追踪/散弹的使用），跑通 4 车自博弈 300 帧验证引擎与前端渲染/音效全链路无 Bug。

### Stage 1：4 模型 Pilot 试跑与提示词体检（关键闸门）
- **先只抽 4 个代表模型**：`Claude Fable 5.2`、`GPT 6.2 Astra`、`Gemini 4 Carbon`、`DeepSeek V4 Pro`。
- 在道具模式跑 5 场 4P 混战，重点检查 **3 项提示词健康度指标**（不是看谁赢，而是看规则是否写清楚、是否失衡）：
  1. **可用性**：`compileError === 0`、`errorCount === 0`、单帧超时率 `< 1%`、零持续熔断。
  2. **道具参与度**：4 车是否真的会主动去抢道具（非零拾取），且 4 种武器均能正常发射/二段引爆（避免普遍出现「捡了破片弹一辈子不引爆」或「捡了激光每次必自杀」）。
  3. **节奏平衡**：单轮平均时长处于 `10~25s` 合理区间；若单轮普遍 `< 6s`（太秒杀），再微调 `spawnInterval` 或启用 `shield` 后重新锁定提示词。
- **Pilot 通过后立即冻结 `final_eval_prompt_powerup.txt` 及其 SHA-256**，此后全梯队统一使用同一冻结哈希。

### Stage 2：全梯队 15 模型批量重抽与两级自动化验收
每份生成的 `*_pu.js` 必须自动通过两级冒烟门槛，完整元数据记录到 `research/runs/powerup_v2_gen/v2_gen_meta.json`：

1. **Level 1 基础冒烟（60 帧，Classic + PowerUp 双模式）**：
   - VM 沙箱编译 `compileError === null`；
   - 60 帧内 `errorCount === 0`、`timeoutCount === 0`、动作格式合法；
   - 确认即使在无道具环境运行（`powerupsEnabled: false`、`pickups: []`）也不抛空指针异常。
2. **Level 2 道具实战冒烟（600 帧 / 10 秒，道具开启 + 对阵 `baseline_pu_collector`）**：
   - 验证超过首次刷新帧（180f）后，面对真实地面道具与 4 种特殊弹道时：`errorCount === 0`、`tripped === false`、有效净位移 `> 200px`、正常开火且无持续冻僵。
3. **安全合规扫描**：
   - 扫描生成目录与元数据 JSON，确保零 `sk-` / `Bearer` / 环境变量明文泄露。

---

## 五、评测公平与重试红线（严格继承 V1 铁律）

1. **严禁人工改写任何一行 AI 策略代码**：发现逻辑 Bug（如漏算破片二段引爆、激光反弹写反、追踪弹空指针等），只能如实归档分析，或按原冻结提示词**整份重新生成**。
2. **明确允许整份重抽的边界**（单模型最多重试 2 次，旧版本完整归档至 `research/runs/powerup_v2_gen/replaced_buggy/` 备查）：
   - 网络断流 / SSE 截断（`finish_reason === 'length' | 'max_tokens'`）；
   - JS 语法/沙箱编译失败；
   - Level 1 / Level 2 冒烟阶段发生运行时抛错、熔断冻僵或彻底瘫痪不动。
3. **严禁择优刷榜**：凡通过两级冒烟的首次合法样本即作为该模型 V2 定稿，不得因为打输了某场对局而反复重抽。

---

## 六、后续建议的对照评测矩阵（服务视频脚本）

V2 策略库就绪后，可直接按以下 4 组实验产出结构化榜单与高光 MP4 素材：
1. **同梯队内战（Classic V1 vs PowerUp V2 对比）**：顶级三强 / 旗舰四强 / 国产四强分别在无道具与道具模式各跑 10 场，观察「加入道具后，谁排名暴涨、谁跌落神坛」。
2. **行为画像对比**：输出各模型在道具模式下的 **抢道具积极度（拾取数/轮）**、**激光狙杀率**、**破片空爆精准度**、**特殊武器自杀率** 雷达图数据。
3. **跨代彩蛋对决**：选取 Classic V1 总冠军（如 `Gemini Neon V1` / `Gemini Carbon V1`）以无道具算法硬刚 V2 道具专家，测试「极致纯枪法能否战胜会用道具的对手」。
4. **全梯队总决赛**：从各梯队出线模型组成 4P 道具总决赛，使用 `record_match.mjs --powerups` 录制 1x 同步音效高光视频素材。
