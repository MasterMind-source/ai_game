# master_雀弈坊 · 四川血战到底多模型算法竞技场方案（Sichuan V1）

本文档参照 `11_tank` 的严谨双轨评测范式，定义 **master_雀弈坊**「大模型离线编写麻将策略算法 + 沙箱门禁 + 复式千局 PK」的完整架构、模型梯队与公平铁律。

---

## 一、核心架构与目录布局

```text
prompt/
└── scripted_eval_sichuan_v1.txt           # 权威评测提示词（Pilot 验收后冻结 SHA-256）

strategies/
└── sichuan_v1/                            # 模型生成的单文件策略插件目录（StrategyRegistry 自动发现）
    ├── README.md
    └── <model_slot>.py                    # 统一导出 class Strategy(BaseScriptedStrategy)

backend/src/majiang/players/scripted/
├── toolkit.py                             # 开放给策略的纯客观数学与精确算分工具
├── sandbox.py                             # AST 静态安检 + 运行时隔离 + 耗时/异常熔断包装器
└── registry.py                            # 支持内置策略 + strategies/sichuan_v1/*.py 自动发现与中文/模型标签

scripts/
├── gen_sichuan_strategies.py              # 批量模型调用 + 两级自动化冒烟门禁（复用 /home/master/data/api/*.env）
└── run_sichuan_arena.py                   # 复式麻将（同牌山 4 轮换位）批量 PK 统计与榜单导出

data/arena/sichuan_v1/                     # 运行期生成元数据、失败归档与榜单报告（.gitignore 忽略大产物）
├── gen_meta.json
├── replaced_buggy/
└── reports/
```

---

## 二、全梯队模型清单（沿用本机 `.env` 映射）

> 所有调用统一从 `/home/master/data/api/<env>.env` 仅在内存中读取，**零明文密钥入命令行、日志或元数据 JSON**。

| 梯队 | 展示名 | `slot` | 目标 Model ID | 通道 `.env` | 阶段 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **👑 顶级** | `Claude Fable 5.2` | `claude_fable_5_2` | `claude-fable-5-2` | `zc_cc` | Stage 1 Pilot |
| **👑 顶级** | `GPT 6.1 Sol` | `gpt_6_1_sol` | `gpt-6.1-sol` | `ww` / `zc` | Stage 1 Pilot |
| **👑 顶级** | `Gemini 4 Carbon` | `gemini_4_carbon` | `gemini-4-carbon` | `seven_gemini` | Stage 1 Pilot |
| **🇨🇳 国产** | `DeepSeek V4 Pro` | `ds_v4_pro` | `deepseek-v4-pro` | `zc_china` | Stage 1 Pilot |
| **⭐ 旗舰** | `Claude Opus 5.5` | `claude_opus_5_5` | `claude-opus-5-5` | `zc_cc` | Stage 2 |
| **⭐ 旗舰** | `Gemini 4 Neon` | `gemini_4_neon` | `gemini-4-neon` | `seven_gemini` | Stage 2 |
| **🔹 普通** | `Claude Sonnet 5.5` | `claude_sonnet_5_5` | `claude-sonnet-5-5` | `zc_cc` | Stage 2 |
| **🔹 普通** | `Gemini 4 Hydrogen` | `gemini_4_hydrogen` | `gemini-4-hydrogen` | `seven_gemini` | Stage 2 |
| **🇨🇳 国产** | `DeepSeek Flash` | `ds_flash` | `deepseek-flash` | `ds` / `zc_china` | Stage 2 |
| **🇨🇳 国产** | `GLM 5.3` | `glm_5_3` | `glm-5.3` | `zc_china` | Stage 2 |
| **🇨🇳 国产** | `Kimi K3` | `kimi_k3` | `kimi-k3` | `zc_china` | Stage 2 |
| **🇨🇳 国产** | `Qwen 3.8 Max` | `qwen_3_8_max` | `qwen3.8-max` | `zc_china` | Stage 2 |
| **🇨🇳 国产** | `MiniMax M3` | `minimax_m3` | `minimax-m3` | `zc_china` | Stage 2 |
| **🧪 基准** | `牌效贪心 / 攻守平衡 / 随机合法` | 内置基线 | 本地手写 | 无 | Stage 0 |

---

## 三、三阶段流程与两级冒烟门禁

### Stage 0：基础设施与基线验收（零 API 消耗）
- 用内置 `greedy_shanten`、`balanced_defensive`、`random_valid` 跑通沙箱、工具包、两级冒烟与复式 4 轮换位 PK 脚本。

### Stage 1：单模型验证 → 4 模型 Pilot 体检
1. 先用单个模型（如 `ww` / `gpt-6.1-sol`）端到端打通「调用 API → 代码提取 → AST 安检 → 两级冒烟 → 引擎真机决策 → 注册入策略库」闭环。
2. 抽齐 4 个 Pilot 模型体检提示词健康度后，**冻结 `prompt/scripted_eval_sichuan_v1.txt` 的 SHA-256**。

### 两级自动化冒烟门禁（`gen_sichuan_strategies.py`）
- **Level 1 基础冒烟（全阶段契约检查）**：
  1. AST 静态安检通过（零禁导模块、零危险内置函数、零 `heuristics` 抄袭）。
  2. 成功加载 `class Strategy(BaseScriptedStrategy)`，与 3 家 `greedy_shanten` 跑满 4 局覆盖换三张、定缺、出牌、碰/杠/胡、流局。
  3. 要求：`errors == 0`、`timeouts == 0`、`tripped == False`、所有返回动作 100% 属于 `legal_actions`、`utterance is None`。
- **Level 2 实战性能冒烟（20 局复式 4 轮换位 vs `greedy_shanten` / `balanced_defensive`）**：
  1. 预热 `estimate_shanten` 缓存后，测得 `errors == 0`、`tripped == False`。
  2. 性能硬指标：`avg_ms <= 5.0 ms` 且 `p99_ms <= 25.0 ms`（保障千局模拟高效稳定）。
  3. 基本牌理体检：查花猪率 `< 10%`（确认正常处理定缺清缺）。

---

## 四、公平红线与复式麻将评测协议

1. **严禁人工改写任何一行 AI 策略代码**：仅允许在网络断流/输出截断、AST 违规或 Level 1/2 冒烟失败时整份重抽（每模型最多重试 2 次，失败稿归档至 `data/arena/sichuan_v1/replaced_buggy/` 备查）。
2. **严禁择优刷榜**：通过两级冒烟的首次合法样本即为该模型定稿，绝不因战绩不佳反复重抽。
3. **复式麻将（Duplicate 4-Rotation）**：每个 `seed` 固定同一副牌山与庄家，将 4 个参赛策略循环轮换 4 个座位连打 4 局（例如 `250 seeds × 4 = 1000` 局），抵消发牌运气方差并输出 **场均净分 ± 95% 置信区间** 及完整行为雷达（胡牌率、自摸率、点炮率、平均番数、杠钱净值、查花猪/查大叫/退税率、单步平均/P99 耗时）。
