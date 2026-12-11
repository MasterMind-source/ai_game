# 坦克动荡 AI 算法分级与补全任务执行文档

- **创建时间**：2026-11-29
- **当前状态**：`已完成全部 10 个目标模型补全与 60 帧冒烟验收（10/10 PASS），前端四档分类与品牌配色已上线（豆包暂缓）`
- **适用范围**：`research/scripts/ais/` 策略库扩充 + `research/scripts/web/` 前端算法分级展示

---

## 一、`zc_china` 国模 API 连通性实测报告

凭据已安全保存至 `/home/master/data/api/zc_china.env`（`0600` 权限，文档与日志严禁出现明文密钥），端点 `https://api.zcapi.xyz/v1/chat/completions`。

实测 `/v1/models` 返回 **12 个模型**，全部以真实 `POST /v1/chat/completions` 探针验证，**12/12 全部返回 HTTP 200 可用**：

| 模型 ID | 实际响应模型 (`respModel`) | 状态 | 实测延迟 | 推理字段 | 工程接入注意事项 |
|---|---|---:|---:|:---:|---|
| `deepseek-flash` | `deepseek-v4.1-flash` | 200 PASS | 2.2s | 有 | 与 `deepseek-v4.1-flash` 同底层别名 |
| `deepseek-v4.1-flash` | `deepseek-v4.1-flash` | 200 PASS | 2.4s | 有 | 最新 4.1 Flash，可作为 DeepSeek Flash 主力 |
| `deepseek-v4.1-flash-1017` | `deepseek-v4.1-flash-1017` | 200 PASS | 2.6s | 有 | 定版快照，默认可跳过避免重复 |
| `deepseek-v4-pro` | `deepseek-v4-pro-0813` | 200 PASS | 2.5s | 有 | 与 `deepseek-v4-pro-0813` 同底层别名 |
| `deepseek-v4-pro-0813` | `deepseek-v4-pro-0813` | 200 PASS | 2.4s | 有 | 定版快照，默认跳过 |
| **`glm-5.3`** | `glm-5.3` | **200 PASS** | 2.0s | 有 | 智谱旗舰，推荐纳入国产模型池 |
| **`glm-5.3-flash`** | `glm-5.3-flash` | **200 PASS** | 2.0s | 有 | 智谱轻量版（可选） |
| `glm-5.2` | `glm-5.2` | 200 PASS | 2.2s | 有 | 上一代版本（可选） |
| **`kimi-k3`** | `kimi-k3` | **200 PASS** | 2.7s | 有 | 月之暗面主力，推荐纳入国产模型池 |
| **`minimax-m3`** | `MiniMax-M3` | **200 PASS** | 4.7s | 有（内联） | **注意**：把 `<think>...</think>` 直接写在 `content` 内，提取 JS 前必须先剥离 `<think>` 块 |
| **`minimax-m3.1-flash`** | `minimaxai/minimax-m3.1-flash` | **200 PASS** | 3.6s | 无 | 直接输出正文，速度快（可选） |
| **`qwen3.8-max`** | `qwen/qwen3.8-max` | **200 PASS** | 22.7s | 有 | 通义旗舰，响应偏慢；经 `zcapi.xyz` 必须走 `curl -N` SSE 流式防 Cloudflare 100s 524 超时 |

---

## 二、目标算法四档分类与渠道映射总表

已对所有非国模目标梯队同步完成真实探针验证（全部 `HTTP 200`）：

| 分类梯队 | 展示名称 | 精确 Model ID | 推荐 API 凭据 | 当前状态 | 目标脚本路径 (`research/scripts/ais/`) |
|---|---|---|---|---|---|
| **顶级模型** | `Claude Fable 5.2` | `claude-fable-5-2` | `zc_cc.env` (Anthropic) | 待补全 | `claude_fable_5_2_4p.js` |
| **顶级模型** | `GPT 6.2 Astra` | `gpt-6.2-astra` | `zc.env`（优先，prompt 干净且有推理） | 待补全 | `gpt_6_2_astra_4p.js` |
| **顶级模型** | `Gemini 4 Carbon` | `gemini-4-carbon` | `seven_gemini.env` | 待补全 | `gemini_4_carbon_4p.js` |
| **旗舰模型** | `Claude Opus 5.5` | `claude-opus-5-5` | `zc_cc.env` (Anthropic) | **已有** (`claude_opus_5_5_high_4p.js`) | `claude_opus_5_5_high_4p.js` |
| **旗舰模型** | `GPT 6.2 Sol` | `gpt-6.2-sol` | `ww.env` / `zc.env` | **已有** (`gpt_6_2_sol_4p.js`) | `gpt_6_2_sol_4p.js` |
| **旗舰模型** | `Gemini 4 Neon` | `gemini-4-neon` | `seven_gemini.env` | **已有** (`gemini_4_neon_4p.js`) | `gemini_4_neon_4p.js` |
| **普通模型** | `Claude Sonnet 5.5` | `claude-sonnet-5-5` | `zc_cc.env` (Anthropic) | 待补全 | `claude_sonnet_5_5_4p.js` |
| **普通模型** | `GPT 6.1 Terra` | `gpt-6.1-terra` | `ww.env` | 待补全 | `gpt_6_1_terra_4p.js` |
| **普通模型** | `Gemini 4 Hydrogen` | `gemini-4-hydrogen` | `seven_gemini.env` | 待补全 | `gemini_4_hydrogen_4p.js` |
| **国产模型** | `DeepSeek V4 Pro` | `deepseek-v4-pro` | `ds.env` / `zc_china.env` | **已有** (`ds_v4_pro_4p.js`) | `ds_v4_pro_4p.js` |
| **国产模型** | `DeepSeek Flash` | `deepseek-flash` | `ds.env` / `zc_china.env` | **已有** (`ds_flash_4p.js`) | `ds_flash_4p.js` |
| **国产模型** | `GLM 5.3` | `glm-5.3` | `zc_china.env` | 待补全 | `glm_5_3_4p.js` |
| **国产模型** | `Kimi K3` | `kimi-k3` | `zc_china.env` | 待补全 | `kimi_k3_4p.js` |
| **国产模型** | `Qwen 3.8 Max` | `qwen3.8-max` | `zc_china.env` | 待补全 | `qwen_3_8_max_4p.js` |
| **国产模型** | `MiniMax M3` | `minimax-m3` | `zc_china.env` | 待补全 | `minimax_m3_4p.js` |

> **关键通道实测确认**：
> - **`claude-fable` 全系流式 + `effort: high` 实测通过**（`zc_cc.env` 原生 `/v1/messages`）：`claude-fable-5-2`（2.46s，57 thinking tokens，`end_turn`）、`claude-fable-5-1`（2.47s，`end_turn`）、`claude-fable-5`（1.95s，41 thinking tokens，`end_turn`）均可正常流式返回合法 JS 代码，顶级梯队选用最新 **`claude-fable-5-2`**。
> - **`gpt-6.2-astra` 务必优先走 `zc.env`**：`ww.env` 被上游注入了约 4,390 prompt tokens 且未返回 reasoning 字段；`zc.env` 仅 14 prompt tokens 且完整开启推理。
> - **国模范围已锁定（不含可选轻量扩展）**：仅保留 6 席国产模型（已有 `DeepSeek V4 Pro` / `DeepSeek Flash` + 待补全 `GLM 5.3` / `Kimi K3` / `Qwen 3.8 Max` / `MiniMax M3`），本次合计待补全 **10 个模型**（顶级 3 + 普通 3 + 国产 4）。

---

## 三、补全条件与验收规范（执行前需确认）

在正式批量调用 API 生成代码前，建议先确认以下 **5 项统一口径**：

### 1. 提示词版本口径（二选一，建议选 A）
- **方案 A（推荐，统一且消除 `id` 类型歧义）**：全部待补全模型统一使用当前最新 [final_eval_prompt.txt](final_eval_prompt.txt)（含 `id/owner` 为字符串说明，`sha256: cf927d5f8da5f2fc`）。
  - *子选项 A1*：保留已有的 4 份旗舰/DS 满血脚本不重生成，仅对新增待补全模型使用新版提示词；
  - *子选项 A2*：要求绝对严格同起跑线时，把现有 4 份（`gemini_4_neon_4p`、`gpt_6_2_sol_4p`、`claude_opus_5_5_high_4p`、`ds_v4_pro_4p`）也按新版提示词再留存对照组（不覆盖原文件）。
- **方案 B**：去掉 `id` 为字符串那一行，保持与此前 4 份旗舰脚本 100% 字节一致（`sha256: 33edbf807faab383`）。

### 2. 各厂商生成参数与流式稳定性规范
- **所有 `zcapi.xyz`（`zc_cc` / `zc` / `zc_china`）请求**：一律通过 `curl -sS -N --http1.1 --max-time 720 -K -` 走 SSE 流式传输（Header 通过 stdin 传入，零命令行明文密钥），彻底规避 Cloudflare 100s 524 与 undici 断流。
- **Claude 系列**（`claude-fable-5-2`、`claude-sonnet-5-5`）：走 Anthropic 原生 `/v1/messages`，`thinking: { type: "adaptive" }`、`max_tokens: 64000`；顶级/旗舰用 `effort: "high"`（超时不静默降档，明确记录并重试或用户决定），普通模型 `sonnet` 可用 `effort: "high"` 或 `"medium"`（待确认）。
- **Gemini 系列**（`gemini-4-carbon`、`gemini-4-hydrogen`）：走 `seven_gemini.env`，强制显式传 `max_tokens: 32768`（防止默认 8192 截断）。
- **GPT 系列**（`gpt-6.2-astra` 走 `zc.env`、`gpt-6.1-terra` 走 `ww.env`）：走流式 `stream: true`，`max_tokens: 32768`。
- **国产模型**（`glm-5.3`、`kimi-k3`、`qwen3.8-max`、`minimax-m3` 等）：走 `zc_china.env` 流式 `stream: true`，`max_tokens: 32768`；提取脚本前强制先剥离 `<think>[\s\S]*?</think>`，再取含 `function ai` 的最大 JS 代码块。

### 3. 公平性与重试红线
- **严禁人工改写任何一行 AI 策略逻辑**；
- 仅在 **网络断流 / 响应截断 (`finish_reason=length|max_tokens`) / 沙盒语法编译失败 / 前 60 帧运行时抛错** 时允许整份重新生成（单模型最多 2 次，每次耗时、Token 用量与失败原因完整记录在 `tier_gen_meta.json`）。

### 4. 单脚本自动化验收门槛（补全阶段只做验收，不自动跑正式赛）
每份生成的 `.js` 脚本必须通过 3 项本地冒烟检查：
1. `createSandbox` VM 编译 `compileError === null`；
2. 放入宽迷宫 `cell=80` 跑 60 帧冒烟：`errorCount === 0`，`timeoutCount === 0`，返回合法动作对象；
3. 安全扫描：生成文件与元数据中零 `sk-` / `Bearer` / `API_KEY` 泄露。

### 5. 前端算法分级展示与配色规范
- **统一元数据注册表**（`research/scripts/web/app.js`）：为内置 AI 增加 `tier` 字段：
  - `top` → `🏆 顶级模型`（Claude Fable 5.2 / GPT 6.2 Astra / Gemini 4 Carbon）
  - `flagship` → `⭐ 旗舰模型`（Claude Opus 5.5 / GPT 6.2 Sol / Gemini 4 Neon）
  - `standard` → `🔹 普通模型`（Claude Sonnet 5.5 / GPT 6.1 Terra / Gemini 4 Hydrogen）
  - `china` → `🇨🇳 国产模型`（DeepSeek V4 Pro / DeepSeek Flash / GLM 5.3 / Kimi K3 / Qwen 3.8 Max / MiniMax M3 等）
  - `baseline` → `🧪 基准测试`（`baseline_chaser` / `baseline_patrol`）
- **前端下拉框 `<optgroup>` 分组展示**：`#sel-p1` ~ `#sel-p4` 自动按 5 个 `<optgroup>` 分组渲染（`<option>` 仍保留精确脚本文件名，保证 `record_match.mjs` 100% 兼容）；
- **品牌色扩展**（在 [physics.js](../scripts/engine/physics.js) 补充国模品牌默认色，冲突时自动去重）：
  - DeepSeek 蓝 `#2563eb` / Gemini 紫 `#9333ea` / Claude 橙 `#f97316` / GPT 绿 `#10b981`
  - GLM 靛青 `#06b6d4` / Kimi 玫红 `#ec4899` / Qwen 琥珀 `#eab308` / MiniMax 珊瑚红 `#ef4444`
- **新增梯队快捷预设**：支持一键切换「顶级三强 3P」「旗舰四强 4P」「普通三车 3P」「国模大乱斗 4P」等。

---

## 四、后续分阶段执行清单

- [x] **提示词版本已锁定**：后续补全全部统一使用含字符串 `id/owner` 说明的新版 [final_eval_prompt.txt](final_eval_prompt.txt)（`sha256: cf927d5f8da5f2fc`）。
- [ ] **Phase 0（豆包暂缓项）**：`doubao.env`（`ark.cn-beijing.volces.com`）待用户放行 `volces.com` 直连后再行探测与按需补全。
- [x] **Phase 1（编写统一批量生成 + 冒烟脚本）**：支持按梯队并发流式调用、`<think>` 清洗、断点续跑（跳过已 PASS 文件）、自动输出 `research/runs/tier_completion/tier_gen_meta.json`。
- [x] **Phase 2（完成 10 个模型补全生成与 60 帧零报错冒烟验收 — 10/10 PASS）**：
  - 顶级 3：`claude_fable_5_2_4p.js` (479L)、`gpt_6_2_astra_4p.js` (267L)、`gemini_4_carbon_4p.js` (1699L)；
  - 普通 3：`claude_sonnet_5_5_4p.js` (593L)、`gpt_6_1_terra_4p.js` (279L)、`gemini_4_hydrogen_4p.js` (700L)；
  - 国产 4：`glm_5_3_4p.js` (484L)、`kimi_k3_4p.js` (581L)、`qwen_3_8_max_4p.js` (1038L)、`minimax_m3_4p.js` (611L)。
- [x] **Phase 3（前端分级与配色升级）**：升级 `app.js`（5 组 `<optgroup>` 分类加载 + 梯队快捷预设）与 `physics.js`（新增国模品牌配色映射），已于 `http://localhost:8111/web/?mode=ffa` 通过 1280×800 Playwright 全量验收（17 个内置算法 0 报错 0 404）。
- [ ] **Phase 4（可选：分梯队实测与录屏）**：按用户需要开展同梯队内战或跨梯队升降级赛。
