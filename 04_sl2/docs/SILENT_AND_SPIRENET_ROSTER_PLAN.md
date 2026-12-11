# 04_sl2 · 全角色 SpireNet 超级策略与 SILENT A0 10 席大模型算法扩充方案（v1.0 · 已吸收 Codex 评审）

> **修订说明（v0.1 → v1.0）**：完整吸收 Codex（`gpt-6.2-sol`，只读评审零改文件）全部 2 项 P0、4 项 P1 与 2 项 P2 建议：新增 SpireNet 角色错配全链路硬拦截、修正 `generate_bot.py` 先实机验收再原子发布、明确 v2.2（32 表 / `134216475`）与 v2.1（27 表 / `16775963`）显式 profile 与 `fullSelection` 声明、强化 `verify_live` 报告模型决策数/回退数与 32 表 `VirtualSelection` 回归、按角色元数据驱动参数化测试、以及先淘汰再加载的 LRU 内存控制。

---

## 1. 红线与不变约束

1. **保护区零修改（任务前后逐文件 SHA-256 核验）**：
   - `ninefold/src/Core/`（3,909 文件）
   - `data/userdata.template/`（4 文件）
   - `backend/sl2_arena/agents/base.py` 与 `backend/sl2_arena/agents/sdk.py`（**不改动**，确保既有 10 个 Ironclad A0 bot 的 `implementation_sha256` 逐字节不变）
   - `ninefold/runtime/sts2.dll` 与 `ninefold/dist/ninefold/sts2.dll`
   - 既有 10 个 `backend/sl2_arena/agents/bots/ironclad_a0_*.py`
   - 注：`spirenet_ironclad` 保持既有权重 `IRONCLAD-S49-v41954-ema.pt`（SHA-256 不变），但因 `spirenet/` 共享推理代码改造，其 `implementation_sha256` 属预期更新。
2. **算法合规性**：
   - 所有 SILENT A0 大模型算法必须由 `generate_bot.py` 调用各自指定模型 API 真实生成与自动修复（`--max-repair 3`），严禁手写、拼装或复制其他模型代码；失败席位如实记录，不入库。
   - 严禁在代码、日志、报告中泄露任何 API Key 明文。
3. **全程 Headless 纪律**：
   - 所有 Godot / dotnet / pytest / `verify_bot` 命令统一前缀：
     `env -u DISPLAY -u WAYLAND_DISPLAY -u NIRI_SOCKET -u SL2_NATIVE_HUD_GUI_TEST -u SL2_PERSISTENT_GUI_TEST`
   - 禁止弹出可见窗口；结束后确认残留 `ninefold` / `pytest` 进程数为 0。

---

## 2. Track A：全 6 角色 SpireNet RL 超级策略接入

### 2.1 权重版本与显式合约 Profile（吸收 P1-1）
- 本地 `vocab.json` / `catalog.json`（v0.114.0）已含全部 6 角色（含 `FOOL`），哈希固定为 `vocabHash=-2099757099`、`catalogHash=-1799481386`。
- 两套已验证与宿主表数公式匹配的显式 profile（两者均含 bit 11，均强制要求 15 个 draw patches 全部绑定）：
  - **v2.1 Profile**：`resetFlags=16775963`、`tableCount=27`、`fullSelection=true`（供既有 `spirenet_ironclad` 使用 `IRONCLAD-S49-v41954-ema.pt`，保持既有基线）
  - **v2.2 Profile（1207 control EMA，91.83% A10）**：`resetFlags=134216475`、`tableCount=32`、`fullSelection=true`（优先供新增 5 角色使用）：
    - `SILENT-s59r4-h18-v244774-ema.pt`
    - `DEFECT-s48d12-h15-v104813-ema.pt`
    - `REGENT-s58r4-h15-v64618-ema.pt`
    - `NECROBINDER-s50r4-h12-v107696-ema.pt`
    - `FOOL-s44fr4-h15-v255133-ema.pt`
- **Fail-closed 校验**：下载后逐一校验严格 EMA 加载、checkpoint 角色元数据、`model.reset_flags`、`expected_n_tables`、`vocab.hash`、`catalog.hash` 并固化实测 SHA-256。若某个 v2.2 权重与本地词表/目录哈希不匹配，则显式回退至对应 v2.1 权重并独立验收；若仍不兼容则标记该席不可用，绝不静默推理。

### 2.2 角色错配全链路硬拦截（吸收 P0-1）
1. **权重加载时**：核对 checkpoint 元数据角色与 `SpireNetSpec.character` 一致。
2. **开局前 / 锦标赛排队前**：
   - `RunOrchestrator` / `ArenaService` 启动前校验：若策略声明了限定角色（如 `SpireNetAgent.character`）且与 `RunConfig.character` 不一致，立即拒绝启动并给出清晰中文错误；
   - `tournament/__init__.py` 排队前过滤/拒绝不兼容的 `(spirenet_<char>, other_char)` 笛卡尔积组合。
3. **运行期首帧与接管复核**：`SpireNetAgent.decide_spire()` 在推理前复核公开观测与私有帧的实际角色，并在 `AdvisorEngine` 报告 `character_mismatch` 时直接报错拒绝，绝不静默输出跨角色动作。

### 2.3 宿主与 Python 侧改造（吸收 P1-1 / P1-2 / P2）
1. **宿主 `ninefold/src/mods/ninefold.sim/`**：
   - `spire/SpireBridge.cs` & `SimProtocol.cs`：用显式 profile 表声明受支持的 `(resetFlags, fullSelection)`（`ResetFlags`、`16775963`、`134216475`），不再用 `== IroncladResetFlags` 硬编码；`NuGetAudit=false make -C ninefold sim` Release 编译 0 警告 0 错误，同步至 `ninefold/dist/ninefold/mods/ninefold.sim/`。
2. **Python `backend/sl2_arena/agents/spirenet/` 与 `registry.py`**：
   - `__init__.py`：引入按角色索引的 `SpireNetSpec` 表，保留 `ALGORITHM_ID` / `CHECKPOINT` / `CHECKPOINT_SHA256` / `CONTRACT` 向后兼容别名（`_file_sha256` LRU `maxsize` 扩至 16 避免 6 文件反复读盘）；`SpireNetAgent(character="IRONCLAD", ux_guard=True)` 实例级暴露 `character` 与 `spire_frame_contract`。
   - `engine.py`：
     - `SpireInferencePool` 缓存键包含 `(ckpt_sha256, device, num_threads, reset_flags, table_count, vocab_hash, catalog_hash)`；
     - 最多常驻 2 个引擎，**先淘汰最旧引擎释放引用后再加载新引擎**，避免瞬时 3 引擎内存峰值；
     - `TrackerState` / `TrackerCommit` 兼容 `make_trackers()` 返回 `cycle=None` 的模型配置；
     - 补充模型决策计数与回退统计，供 `verify_live` 上报。
   - `registry.py`：泛化 `spirenet_ironclad` 特判为按 `spirenet` 规格表动态计算 `implementation_digest(character)` 与 `unavailable_reason(character)`，单角色缺权重仅影响该角色可用性。
   - `bots/`：新增 5 个轻量注册模块：

| Algorithm ID | Character | Display Name | Color | Family |
| --- | --- | --- | --- | --- |
| `spirenet_ironclad` | `IRONCLAD` | `SpireNet · 铁甲战士` | `#e07a48` | `SpireNet-RL`（已有） |
| `spirenet_silent` | `SILENT` | `SpireNet · 静默猎手` | `#2ebd5e` | `SpireNet-RL` |
| `spirenet_defect` | `DEFECT` | `SpireNet · 故障机器人` | `#38bdf8` | `SpireNet-RL` |
| `spirenet_regent` | `REGENT` | `SpireNet · 储君` | `#eab308` | `SpireNet-RL` |
| `spirenet_necrobinder` | `NECROBINDER` | `SpireNet · 亡灵契约师` | `#a855f7` | `SpireNet-RL` |
| `spirenet_fool` | `FOOL` | `SpireNet · 愚者` | `#ec4899` | `SpireNet-RL` |

### 2.4 Track A 专项回归门禁（吸收 P1-2 / P2）
- `verify_live()` 报告模型实际决策数、回退数与原因，5 个新增 SpireNet 角色逐一通过对应角色 `--live --max-decisions 25`（且模型实际决策数 > 0、无异常全回退）；
- 32 表帧的 `VirtualSelection` 回归（SILENT `Survivor` 弃牌、重复牌、多选确认、取消）+ SILENT `UXGuard` 中毒斩杀（允许结束回合 vs 保护阻止结束回合）；
- 角色错配拦截单测（开局、首帧、锦标赛排队）+ 迁移 `test_spirenet.py` 缺权重测试 + 无 `torch` 环境回归。

---

## 3. Track B：工具链多角色适配 + SILENT A0 10 席大模型算法

### 3.1 工具链改造（吸收 P0-2 / P1-3 / P1-4）
1. **`backend/sl2_arena/agents/verify_bot.py`**：
   - `synthetic_observations(character="IRONCLAD", ascension=0)` 与 `_reward_loop_observation(..., character="IRONCLAD", ascension=0)`：按角色同步基础牌 ID、实例 ID、遗物、`player.character`、`effectiveConfig`，清理不适用的星辉/充能球/休息项，并为 `SILENT` 补真实形态的 `Survivor` 弃牌选择场景；默认保持 `IRONCLAD` / `0` 兼容既有单测。
   - 反循环校验区分“已触发验证”与“未触发”，增加 SILENT 跳过卡牌奖励后领取其他奖励、再回到同楼层奖励页的序列校验，并用两个新实例以同 seed、不同 `runId` 重放验证状态确定性。
   - `verify_live()` 新增 `character="IRONCLAD"`、`ascension=0`、`registry: AlgorithmRegistry | None = None` 参数，支持对暂存目录候选直接做实机验收，并在报告中记录 `character`、`ascension`、`seed` 以及 SpireNet 的模型决策/回退统计。
   - CLI 新增 `--character`（校验属于 6 合法角色）与 `--ascension`（校验 `0–10`）。
2. **`backend/sl2_arena/agents/generate_bot.py`**：
   - 发起 API 请求前先校验 `--character`（6 合法角色）与 `--ascension`（`0–10`）。
   - 组装 **system prompt** 时，保留 `ALGORITHM_PROMPT.md` 通用契约并按 `--character` 替换末尾 Ironclad 专属段为对应角色特化段（`SILENT` A0 依据 `Silent.cs` 明确：70 HP、无战后回血、`RING_OF_THE_SNAKE` 首回合+2 抽、`Neutralize` 0 费虚弱、`Survivor` 触发 `NPlayerHand` 弃牌选择、中毒/小刀/弃牌/虚弱与敏捷防守协同）。
   - **修正发布门禁顺序（P0-2）**：新增 `--live-steps`（如 `25`，默认 `0` 保持快速单测兼容），在暂存目录 `staging` 内使用隔离 `AlgorithmRegistry` 依次完成 `ruff format/check` → 合成/反循环/确定性 → 实机验收（当 `--live-steps > 0`），**全部通过后再原子替换发布到 `bots/`**；失败则将脱敏错误反馈给模型进入自动修复（覆盖新生成与 `--repair-existing` 两条路径）。
3. **测试同步（P1-3）**：
   - `test_algorithms.py` 按算法声明角色提供对应 combat fixture；
   - `test_sdk_and_verifier.py` 区分通用生成 bot 与依赖私有帧的 SpireNet，更新 `check_candidate` mock 签名与新增测试。

### 3.2 SILENT A0 10 席完整阵容（与 Ironclad A0 1:1 对齐）
统一参数：`--character SILENT --ascension 0 --family Silent-A0 --stream --max-repair 3 --timeout 300 --live-steps 25`。

| Algorithm ID | Model | Env File | Display Name | Color |
| --- | --- | --- | --- | --- |
| `silent_a0_gpt62sol` | `gpt-6.2-sol` | `/home/master/data/api/ww.env` | `猎手A0 · GPT-6.2-Sol` | `#fb923c` |
| `silent_a0_gpt61sol` | `gpt-6.1-sol` | `/home/master/data/api/ww.env` | `猎手A0 · GPT-6.1-Sol` | `#f59e0b` |
| `silent_a0_gpt6sol` | `gpt-6-sol` | `/home/master/data/api/ww.env` | `猎手A0 · GPT-6-Sol` | `#f97316` |
| `silent_a0_claude_opus_5_5` | `claude-opus-5-5` | `/home/master/data/api/zc_cc.env` | `猎手A0 · Claude-Opus-5.5` | `#a78bfa` |
| `silent_a0_claude_sonnet_5_5` | `claude-sonnet-5-5` | `/home/master/data/api/zc_cc.env` | `猎手A0 · Claude-Sonnet-5.5` | `#c084fc` |
| `silent_a0_claude_fable_5_2` | `claude-fable-5-2` | `/home/master/data/api/zc_cc.env` | `猎手A0 · Claude-Fable-5.2` | `#e879f9` |
| `silent_a0_gemini_4_neon` | `gemini-4-neon` | `/home/master/data/api/seven_gemini.env` | `猎手A0 · Gemini-4-Neon` | `#22d3ee` |
| `silent_a0_deepseek_flash` | `deepseek-flash` | `/home/master/data/api/ds.env` | `猎手A0 · DeepSeek-Flash` | `#38bdf8` |
| `silent_a0_glm_5_3` | `glm-5.3` | `/home/master/data/api/zc_china.env` | `猎手A0 · GLM-5.3` | `#34d399` |
| `silent_a0_kimi_k3` | `kimi-k3` | `/home/master/data/api/zc_china.env` | `猎手A0 · Kimi-K3` | `#f472b6` |

---

## 4. 分批派发执行顺序与总收口门禁

1. **Batch 1（Track A：全 6 角色 SpireNet + 工具链基建）**：
   - 下载并实测校验 5 角色 SpireNet 权重，完成宿主 + Python 改造、角色错配拦截、`verify_bot.py` / `generate_bot.py` 多角色升级、单测与 6 角色 SpireNet 25 步无头实机验收。
2. **Batch 2（Track B：SILENT A0 10 席真实生成与验收）**：
   - 按 Provider 分组并发执行（生成 ≤ 4 worker，live ≤ 2 worker），每席暂存目录内通过 Ruff + 合成 + 实机 25 步后再原子发布。
3. **总收口门禁**：
   - .NET 9 Release 构建 0 警告 0 错误；
   - `ruff check backend` & `ruff format --check backend` 全通过；
   - 无头全量 `pytest -q backend/tests -k 'not (test_strict_replay and wayland)'` 100% 通过；
   - 保护区 + 既有 10 个 Ironclad A0 bot 前后 SHA-256 逐字节一致；API Key 零泄露；残留 `ninefold`/`pytest` 进程数为 0；输出完整验收报告。
