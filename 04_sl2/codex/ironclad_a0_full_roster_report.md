# Ironclad A0 模型阵容与验收报告

完成时间：2026-12-08T19:56:34+08:00。14 个新增席位均已通过指定 API、指定模型实际发起生成；8 个新增 bot 通过完整验收，6 个席位失败且无入库文件。连同两份原有 bot，最终保留 10 个本地算法。

## 16 席完整阵容

所有新增席位的生成参数均为 `character=IRONCLAD`、`ascension=0`、`family=Ironclad-A0`，ID、显示名和颜色按任务表设置。文件位于 `backend/sl2_arena/agents/bots/<algorithm_id>.py`。大小以最终落盘文件的字节数计；失败项的 `—` 表示无文件。Provider 后列出 `/home/master/data/api/` 下的配置文件名。

修复轮次首先列成功调用内的自动修复次数（失败项列末次调用）；另列跨次累计值时包含此前失败调用，不包含首次生成和传输重试。Claude 成功调用原始记录均为 2，旧汇总 JSON 中的 5 为跨次累计，未重复相加。

| Algorithm ID | Model | Provider / env_file | 文件大小 B | 自动修复轮次 | 合成 / 反循环 / 确定性 | Live 25 步 | 平均决策 ms | 文件状态 |
| --- | --- | --- | ---: | --- | --- | --- | ---: | --- |
| `ironclad_a0_deepseek_flash` | `deepseek-v4-flash` | DeepSeek / `ds.env` | 54518 | 本轮 0；历史未记录 | 通过 / 通过 / 通过（18 场景、36 决策） | 通过（stopped，25/25） | 0.443 | 原有，未修改 |
| `ironclad_a0_gpt6sol` | `gpt-6-sol` | WW / `ww.env` | 29913 | 本轮 0；历史未记录 | 通过 / 通过 / 通过（18 场景、36 决策） | 通过（stopped，25/25） | 0.425 | 原有，未修改 |
| `ironclad_a0_gpt62sol` | `gpt-6.2-sol` | WW / `ww.env` | 49205 | 2 | 通过 / 通过 / 通过（18 场景、36 决策） | 通过（stopped，25/25） | 0.965 | 新增，保留 |
| `ironclad_a0_gpt61sol` | `gpt-6.1-sol` | WW / `ww.env` | 19402 | 0 | 通过 / 通过 / 通过（18 场景、36 决策） | 通过（stopped，25/25） | 0.755 | 新增，保留 |
| `ironclad_a0_claude_opus_5_5` | `claude-opus-5-5` | ZC / `zc_cc.env` | 47235 | 2；跨次累计 5 | 通过 / 通过 / 通过（18 场景、36 决策） | 通过（stopped，25/25） | 0.681 | 新增，保留 |
| `ironclad_a0_claude_sonnet_5_5` | `claude-sonnet-5-5` | ZC / `zc_cc.env` | 50313 | 2；跨次累计 5 | 通过 / 通过 / 通过（18 场景、36 决策） | 通过（stopped，25/25） | 0.834 | 新增，保留 |
| `ironclad_a0_claude_fable_5_2` | `claude-fable-5-2` | ZC / `zc_cc.env` | 37550 | 2；跨次累计 5 | 通过 / 通过 / 通过（18 场景、36 决策） | 通过（stopped，25/25） | 0.714 | 新增，保留 |
| `ironclad_a0_gemini_4_neon` | `gemini-4-neon` | Seven AI / `seven_gemini.env` | 59284 | 1；跨次累计 4 | 通过 / 通过 / 通过（18 场景、36 决策） | 通过（stopped，25/25） | 0.669 | 新增，保留 |
| `ironclad_a0_gemini_4_carbon` | `gemini-4-carbon` | Seven AI / `seven_gemini.env` | — | 末次 1；跨次累计 4 | 未到完整验证 | 未执行 | — | 失败，无文件 |
| `ironclad_a0_gemini_4_hydrogen` | `gemini-4-hydrogen` | Seven AI / `seven_gemini.env` | — | 末次 0；跨次累计 3 | 未到完整验证 | 未执行 | — | 失败，无文件 |
| `ironclad_a0_ds_v4_pro` | `deepseek-v4-pro` | ZC / `zc_china.env` | — | 末次 0；跨次累计 1 | 未到完整验证 | 未执行 | — | 失败，无文件 |
| `ironclad_a0_glm_5_3` | `glm-5.3` | ZC / `zc_china.env` | 37558 | 1 | 通过 / 通过 / 通过（18 场景、36 决策） | 通过（stopped，25/25） | 0.511 | 新增，保留 |
| `ironclad_a0_qwen_3_8_max` | `qwen3.8-max` | ZC / `zc_china.env` | — | 0；3 次网关失败 | 未到完整验证 | 未执行 | — | 失败，无文件 |
| `ironclad_a0_kimi_k3` | `kimi-k3` | ZC / `zc_china.env` | 32002 | 0 | 通过 / 通过 / 通过（18 场景、36 决策） | 通过（stopped，25/25） | 0.535 | 新增，保留 |
| `ironclad_a0_minimax_m3` | `minimax-m3` | ZC / `zc_china.env` | — | 0；3 次通道失败 | 未到完整验证 | 未执行 | — | 失败，无文件 |
| `ironclad_a0_doubao_seed_2_1_pro` | `doubao-seed-2-1-pro-260915` | Volcengine Ark / `doubao.env` | — | 末次 0；首轮中止，轮次未知 | 未到完整验证 | 未执行 | — | 失败，无文件 |

Live 均使用种子 `FLOWTEST`，运行 25 次真实决策后按步数上限停止，`outcome=abandoned`。该状态表示 25 步验收通过，不表示通关或完整对局胜率。平均耗时取各自 verifier 的 live 实测值。原有两份 bot 本轮只复验，没有调用 API 重新生成或改写。

## 生成器修复与生成来源

- `endpoint()` 根据 URL 路径匹配 `/v\d+$`：版本路径（含 Ark `/api/v3`）追加 `/chat/completions`，裸主机追加 `/v1/chat/completions`，查询参数保留。
- HTTP 400 且响应提到 `temperature` 时，同一请求删除该字段后仅重试一次；其他字段保持一致。
- 每个候选放在独立临时目录，注册表只导入该候选。依次通过 `ruff format`、`ruff check`、合成动作合法性、奖励反循环和确定性校验后，才使用原子替换发布到 `bots/`；失败自动清理临时目录。
- 14 个席位的代码生成及代码修复均由 `generate_bot.py` 调用各自指定模型完成，默认 SSE；没有手写、复制其他模型代码或手工修补模型产物。批处理按 Provider 分组，生成最多 4 个 worker，live 最多 2 个。
- 首轮采用 `--stream --max-repair 3 --timeout 300`。兼容复试仍使用原 API 与原模型，按需设置 `--max-tokens 32768`、缩减单次修复上限；每次调用的自动修复上限不超过 3。跨次累计可能大于 3，已在表中明确列出。
- 为解决 ZC 网关首轮 403，生成器增加明确的 User-Agent；为诊断模型修复保留脱敏 traceback。请求和流读取增加超时预算检查，HTTP、SSE、JSON 错误均脱敏。
- 接续会话先核对已有源码和证据；三款 Claude 的既有 live 原始 JSON 与源码哈希、实现指纹均一致，已整理为统一验收记录，其他已完成的生成和实机验收未重复调用。
- 清除了中断进程留下的唯一无效 Doubao 临时候选 `.sl2-bot-d0o8vdsk/ironclad_a0_doubao_seed_2_1_pro.py`。它未发布到 `bots/`，但会被全 backend Ruff 扫描；清理后检查通过，当前无 `.sl2-bot-*` 残留。

## 6 个失败席位及原始脱敏错误

以下错误来自实际生成调用与本地校验记录；保留了提供方 request ID 和临时候选路径以便核对。失败席位均未进入 live 验收，注册目录中没有对应 `.py` 文件。

### `ironclad_a0_gemini_4_carbon`

首轮及 3 次自动修复仍无法解析 Python；输出上限复试返回空代码；最后一次复试进入 1 次修复后流超时。

```text
Generated bot failed validation after 3 repair rounds: RuntimeError: ruff format failed:
error: Failed to parse backend/sl2_arena/agents/.sl2-bot-2r2l6yi8/ironclad_a0_gemini_4_carbon.py:1:1: Got unexpected token `
```

```text
Generated bot failed validation after 0 repair rounds: ValueError: Model returned no Python source
```

```text
API stream exceeded timeout of 300 seconds
Automated repair rounds started: 1
```

### `ironclad_a0_gemini_4_hydrogen`

首轮及 3 次自动修复仍未通过 Ruff 语法解析；设置输出上限再次生成，仍返回包含未闭合代码围栏的无效源码。

```text
Generated bot failed validation after 3 repair rounds: RuntimeError: ruff format failed:
error: Failed to parse backend/sl2_arena/agents/.sl2-bot-2izi3o5e/ironclad_a0_gemini_4_hydrogen.py:1:1: Got unexpected token `
```

```text
Generated bot failed validation after 0 repair rounds: RuntimeError: ruff format failed:
error: Failed to parse backend/sl2_arena/agents/.sl2-bot-loqagazj/ironclad_a0_gemini_4_hydrogen.py:1:1: Got unexpected token `
```

### `ironclad_a0_ds_v4_pro`

User-Agent 兼容后，生成调用进入 1 次自动修复但遇到 HTTP 502；最后复试返回非 SSE、非 JSON 响应。

```text
API HTTP 502: error code: 502

Automated repair rounds started: 1
```

```text
API response was neither valid SSE nor JSON
Automated repair rounds started: 0
```

### `ironclad_a0_qwen_3_8_max`

User-Agent 兼容后连续 3 次生成请求均返回 HTTP 502，未得到可校验源码。

```text
API HTTP 502: error code: 502

Automated repair rounds started: 0
```

### `ironclad_a0_minimax_m3`

User-Agent 兼容后连续 3 次返回 HTTP 503，提供方明确报告指定模型没有可用通道。

```text
API HTTP 503: {"error":{"code":"model_not_found","message":"No available channel for model minimax-m3 under group 国模-稳定 (distributor) (request id: 202612081124391476153838268d9d6kaW3bFrr)","type":"new_api_error"}}
Automated repair rounds started: 0
```

```text
API HTTP 503: {"error":{"code":"model_not_found","message":"No available channel for model minimax-m3 under group 国模-稳定 (distributor) (request id: 202612081124448670182788268d9d694orvvfi)","type":"new_api_error"}}
Automated repair rounds started: 0
```

```text
API HTTP 503: {"error":{"code":"model_not_found","message":"No available channel for model minimax-m3 under group 国模-稳定 (distributor) (request id: 202612081125005105425948268d9d68WRMzBWO)","type":"new_api_error"}}
Automated repair rounds started: 0
```

### `ironclad_a0_doubao_seed_2_1_pro`

首轮子进程在 2472.491 秒后被终止（退出码 -15），未留下已发布 bot；其临时候选未通过语法校验。修正流超时后复试，仍在 300 秒流时限耗尽后终止，未开始修复。

```text
API stream exceeded timeout of 300 seconds
Automated repair rounds started: 0
```

## 已恢复的兼容问题

八个 ZC 席位首轮均遇到以下网关错误；增加 User-Agent 后继续实际调用，Claude 三款、GLM、Kimi 最终通过，另三席位的后续错误见上文。

```text
API HTTP 403: error code: 1010

Automated repair rounds started: 0
```

Claude 三款先各完成一轮 3 次修复，但返回空源码；显式输出上限后的一次无修复复试仍为空。最终各自通过 2 次模型自动修复产出完整 bot。Gemini Neon 先在 3 次修复后仍无法解析，随后输出上限复试进入 Ruff，报告 `F401` 和 `F541`；最后一次生成及 1 次模型修复通过。以上过程均未手改模型源码。

## 回归与完整性

所有引擎、verifier、pytest 命令均使用以下前缀清除 GUI 变量，未启动可见 GUI：

```sh
env -u DISPLAY -u WAYLAND_DISPLAY -u NIRI_SOCKET -u SL2_NATIVE_HUD_GUI_TEST -u SL2_PERSISTENT_GUI_TEST
```

- `ruff check backend`：通过，`All checks passed!`。
- `ruff format --check backend`：通过，`63 files already formatted`。
- `.venv/bin/pytest -q backend/tests/test_algorithms.py backend/tests/test_sdk_and_verifier.py backend/tests/test_phase_b.py`：`68 passed, 1 warning in 21.49s`。唯一警告为现有 Starlette/httpx 弃用提示。覆盖当前所有 bot 的合成 verifier，并新增版本化端点、temperature 单次重试、隔离校验与失败清理回归。
- `AlgorithmRegistry()` 正常加载 10 个本地 bot，另有 `llm` 注册项；所有本地 bot 的 `implementation_sha256` 唯一。当前文件大小、文件 SHA-256、实现指纹与 live 记录一致，新增 bot 的实现指纹还与生成成功记录一致。
- `ninefold/src/Core/` 的 3,909 个文件和 `data/userdata.template/` 的 4 个文件：任务前与任务后完整 SHA-256 清单逐字节一致，含路径集合核对。接续会话开始时也核对过同一基线。
- `ironclad_a0_deepseek_flash.py` 与 `ironclad_a0_gpt6sol.py`：前后 SHA-256 清单逐字节一致。
- 最终 Ninefold / pytest 残留进程为 0；无失效候选或临时目录留在算法路径。
- 对本次交付源码、测试、报告及留存批处理证据执行所用 API Key 字面值检查，只输出通过状态，未写入或显示凭据值。
- 工作区没有 Git 元数据，`git status` / `git diff` 不可用；生成器改动通过任务前源码副本的 `diff -u` 核对，保护文件和原有 bot 通过任务前哈希清单核对。未提交、推送或部署。

### SHA-256 清单摘要

| 清单 | 任务前 SHA-256 | 任务后 SHA-256 |
| --- | --- | --- |
| Core + userdata.template（3,913 文件） | `e80c5d69273a505563f78d2478219663579a7edffddb4e68ab4a8c66af8ddddd` | `e80c5d69273a505563f78d2478219663579a7edffddb4e68ab4a8c66af8ddddd` |
| 两份原有 bot | `ca38e29f2e664b22c27a34ae0b7d8fff24b21fd306387daee6b5d90593282dfa` | `ca38e29f2e664b22c27a34ae0b7d8fff24b21fd306387daee6b5d90593282dfa` |

### 已加载 bot 的实现指纹

| Algorithm ID | implementation_sha256 |
| --- | --- |
| `ironclad_a0_claude_fable_5_2` | `fa5b27efecd24aaf0db08cff4fec7d682eba81c3a148a043b5f3920222c77192` |
| `ironclad_a0_claude_opus_5_5` | `997412b46e22c88c874210cbe6bfd3a7952b1db0c288ab5cc2df79a761cc390d` |
| `ironclad_a0_claude_sonnet_5_5` | `93e7aa66473ff4358a411c81366c18e0ef4a6469013e160a36f3f408f5f96a53` |
| `ironclad_a0_deepseek_flash` | `f63fe51ea52440eb422b0a423887cf813bf722e9b377ef7829f973fd0f823ffb` |
| `ironclad_a0_gemini_4_neon` | `4e340969e96960ea248a9e45e54051b3dc43c4c20976f6ef2e0235f5bc35da25` |
| `ironclad_a0_glm_5_3` | `2374139ada1bfd766d24aa77122b4591261ba3acd38f2b782ff4f8e938e9ff42` |
| `ironclad_a0_gpt61sol` | `80b13bcbab83276e40b5a8cdcf1019e1a5604775b34e6d4bf3806b932c8bfe66` |
| `ironclad_a0_gpt62sol` | `0ea2d5490a529f3287045118dcff55777a88783786032563d9ffb1879417385d` |
| `ironclad_a0_gpt6sol` | `c6cd81ec62c63daf237dd94f49cea8d099fad194f58554fa999968e49ed0c7c9` |
| `ironclad_a0_kimi_k3` | `aa97cc4b98b5b06e223e39d89809e181396b102da1f588f47a61f2b13ab9f09b` |

证据目录：`/tmp/sl2-ironclad-roster.vT3aFvgu/`。其中包含逐席生成与 live JSON、Claude 原始 `budget_retry.log` / `budget_live.log`、兼容复试日志、前后哈希清单和 Ruff / registry 检查结果；本报告完整列出最终验收数据与失败原因。
