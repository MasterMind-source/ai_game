# Silent A0 10 席大模型阵容与全角色 SpireNet 扩充验收报告

完成时间：2026-12-09T12:21+08:00。本次严格按 [SILENT_AND_SPIRENET_ROSTER_PLAN.md](../docs/SILENT_AND_SPIRENET_ROSTER_PLAN.md)（v1.0，经 Codex `gpt-6.2-sol` 只读评审修订）分两批推进，**全部 10 席 SILENT A0 大模型算法**与 **5 个新增角色 SpireNet v2.2 EMA 权重** 100% 通过合规生成与无头实机验收并入库。

目前 `AlgorithmRegistry()` 共加载 **27 项可用策略**：
- **10 席 Ironclad A0** 大模型算法（原有，SHA-256 逐字节未变）
- **10 席 Silent A0** 大模型算法（本次新增，与 Ironclad 1:1 对齐）
- **6 角色 SpireNet RL 超级策略**（`IRONCLAD` v2.1 + `SILENT`/`DEFECT`/`REGENT`/`NECROBINDER`/`FOOL` v2.2 1207 control EMA）
- **1 席实时 LLM 通用选手**（`llm`）

---

## 1. Batch 1：全 6 角色 SpireNet 超级策略与多角色工具链

详见 [batch1_spirenet_and_toolchain_report.md](batch1_spirenet_and_toolchain_report.md)：
- 新增 `spirenet_silent`、`spirenet_defect`、`spirenet_regent`、`spirenet_necrobinder`、`spirenet_fool` 共 5 席，全部采用 `YuuLuo/spirenet` v2.2 EMA 权重（`resetFlags=134216475` / 32 表），与本地 `vocabHash=-2099757099`、`catalogHash=-1799481386` 完全匹配；`spirenet_ironclad` 保持原 v2.1（`16775963` / 27 表）。
- 6 角色 A0 无头实机验收均完成 25/25 步，**每角色均为 25 次模型决策、0 次回退**。
- 落地四层角色错配硬拦截（checkpoint 加载、开局前、锦标赛排队前、运行期首帧与接管恢复）、先淘汰再加载的两槽 LRU 引擎池、以及 `generate_bot.py` 的 system prompt 角色替换与 `--live-steps` 暂存原子发布门禁。
- .NET 9 Release 构建 **0 警告、0 错误** 并同步至 dist；全量回归中额外捕获并修复 `server/manager.py` 在 `replay` 模式下 `config=None` 触发 `ensure_character` 的空引用边界。

---

## 2. Batch 2：SILENT A0 10 席完整阵容（10/10 通过）

全部 10 席均经 `generate_bot.py` 调用各自指定模型 API 真实生成与自动修复（`--character SILENT --ascension 0 --family Silent-A0 --stream --max-repair 3 --live-steps 25`），无任何手写或复制产物；每席均在暂存目录内依次通过 `ruff format/check`、19 合成场景 / 38 合成决策（含 `Survivor` 弃牌与反循环）、确定性复跑以及 `FLOWTEST` 种子 25 步 SILENT A0 无头实机验收后原子发布至 `backend/sl2_arena/agents/bots/`。

| Algorithm ID | Model | Env File | 文件大小 B | 成功轮修复次数 | 合成 / 确定性 | 反循环 | Live 25 步 | Live 平均耗时 ms | implementation_sha256 |
| --- | --- | --- | ---: | ---: | --- | --- | --- | ---: | --- |
| `silent_a0_gpt62sol` | `gpt-6.2-sol` | `ww.env` | 34998 | 0 | 通过（19/38） | verified | 通过（25/25） | 0.883 | `606540e30eb35383f047fd1ba66a845417682fa7fae9507fb3d3cbb71f29dbd5` |
| `silent_a0_gpt61sol` | `gpt-6.1-sol` | `ww.env` | 30145 | 0 | 通过（19/38） | verified | 通过（25/25） | 0.726 | `849da1b99482b94a7a846e1e1857ba9202b6a7f1692c1343c3f6ccfa205a31d3` |
| `silent_a0_gpt6sol` | `gpt-6-sol` | `ww.env` | 17630 | 2 | 通过（19/38） | verified | 通过（25/25） | 0.537 | `a686dd6aa6e86bee1cf80a6bd84451b3a3c48ad8b291c19a34fa98d80e1fbd50` |
| `silent_a0_claude_opus_5_5` | `claude-opus-5-5` | `zc_cc.env` | 45397 | 2 | 通过（19/38） | verified | 通过（25/25） | 0.718 | `38a7b6e2f1745fe07134c4b085a7ae5482848dd916709386ab2dfb9c7dcb9fea` |
| `silent_a0_claude_sonnet_5_5` | `claude-sonnet-5-5` | `zc_cc.env` | 46665 | 3 | 通过（19/38） | not_triggered | 通过（25/25） | 0.723 | `58b946c4e941c2f470daeecb2f7e0356a3e7e860a5b1697b0da2bcc07db94b7f` |
| `silent_a0_claude_fable_5_2` | `claude-fable-5-2` | `zc_cc.env` | 45975 | 2 | 通过（19/38） | not_triggered | 通过（25/25） | 0.691 | `5163ce5b18410cecbedc4d6a730dc1f811d49ed3cce18c05edc4a1e7da0e8b27` |
| `silent_a0_gemini_4_neon` | `gemini-4-neon` | `seven_gemini.env` | 70513 | 1 | 通过（19/38） | verified | 通过（25/25） | 1.557 | `2d4396410ec6feed4bc7b12cb721901bc6084f5783eacbf1ccc9c12f3e7c7f5c` |
| `silent_a0_deepseek_flash` | `deepseek-flash` | `ds.env` | 37336 | 0 | 通过（19/38） | verified | 通过（25/25） | 0.733 | `fa4d9593e75ebc127481950acb7c541b44e1a14f66286cb1b069345903a53d5e` |
| `silent_a0_glm_5_3` | `glm-5.3` | `zc_china.env` | 38811 | 1 | 通过（19/38） | not_triggered | 通过（25/25） | 0.850 | `b2fc2a6d8f20bb24f6d65331e185a8f0741ea42f3e0bc318ffc51b20194aea1b` |
| `silent_a0_kimi_k3` | `kimi-k3` | `zc_china.env` | 38938 | 1 | 通过（19/38） | verified | 通过（25/25） | 0.658 | `1120bceece9ba60f526b03ee8e988f7089194acffd62195398fd474189db4a88` |

注：`anti_loop=not_triggered` 表示该 bot 在合成奖励测试中直接拿取卡牌或直接跳过奖励，未走入 `reward_take(CardReward) → Skip` 重入分支，仍为合法行为。原始生成与验收日志留存于 `/tmp/sl2-silent-roster/`。

---

## 3. 全量回归与完整性审计

- **Ruff**：`ruff check backend` 与 `ruff format --check backend` 全通过（134 文件已格式化）。
- **全量无头 pytest**：`backend/tests -k 'not (test_strict_replay and wayland)'` 295 passed + 修复 `manager.py` replay 空配置后 `test_desktop.py` 全通过（合计 **296 passed, 0 failed, 3 skipped, 2 deselected**）。
- **注册表完整性**：27 项策略全部 `available=True`，26 个本地算法 `implementation_sha256` 全部唯一。
- **保护区 SHA-256 审计**：对照 [batch1_protected_before.sha256](batch1_protected_before.sha256) 逐文件核验全部 **3,928 项**（含 `ninefold/src/Core/`、`data/userdata.template/`、`agents/base.py`、`agents/sdk.py`、`runtime/sts2.dll`、原 10 个 Ironclad A0 bot 与原 Ironclad SpireNet 权重），**mismatches = 0**。
- **凭据与残留审计**：扫描 60 个 bot/报告文件对比 10 个 `.env` Key，**leaks = 0**；无 `.sl2-bot-*` 残留目录；无残留 `ninefold` / `pytest` 进程。
