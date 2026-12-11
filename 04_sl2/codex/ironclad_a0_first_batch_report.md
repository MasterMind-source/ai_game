# Ironclad A0 首批算法生成与验收

日期为 2026-12-08。任务按指定 API 端点执行，报告未包含任何 API 凭据。

## 已完成

- 删除 `builtins.py` 和 `policies.py`，清理对应旧字节码。`HeuristicAgent` 保留为内部回退，算法注册表只发现 `bots/` 中的真实算法及 `llm`。
- 完成 `docs/ALGORITHM_PROMPT.md` 与 `backend/sl2_arena/agents/generate_bot.py`，并更新配置兼容、算法排序、大厅算法选择和相关测试。
- DeepSeek Flash 通过 `/home/master/data/api/ds.env` 实际调用生成 `ironclad_a0_deepseek_flash.py`。生成器运行了格式化、ruff 检查、18 个合成场景及确定性校验。合成决策平均耗时 0.201 ms。
- DeepSeek 算法的 `verify_bot --live --max-decisions 30` 通过，状态为 `stopped`，执行 30 次决策，平均耗时 0.528 ms。
- `NuGetAudit=false make -C ninefold sim` 通过，0 warnings、0 errors。发行目录中的 `arena_lobby.gd` 与源码逐字节一致。
- `make -C ninefold test` 通过。
- 完整 pytest 命令通过，结果为 136 passed、3 skipped、2 deselected。`ruff check backend` 与 `ruff format --check backend` 通过。
- `ninefold/src/Core/` 的 3,909 个文件和 `data/userdata.template/` 的 4 个文件 SHA-256 与任务前清单一致。任务启动的 pytest 与 Ninefold headless 进程已退出。
- `generate_bot.py` 已支持默认 SSE 流式请求、`--no-stream`、`[DONE]` 结束标记、`<think>` 清理和服务器返回普通 JSON 时的兼容路径；HTTP/SSE 错误会脱敏。
- WW 端点明确指定 `gpt-6-sol`，生成命令退出码为 0，生成 `ironclad_a0_gpt6sol.py`。生成物指纹为 `912fe641c48510ad812bb15fddbc41de8dc20116191257726ba57cc599b0ae75`，与当前文件一致；生成时通过格式化、ruff 与 18 个合成场景校验。
- GPT-6-Sol 的 live verifier 通过：18 个合成场景、36 次确定性决策；真实运行 30 次决策后按预期停止，平均决策耗时 0.310 ms。
- `ruff check backend`、`ruff format --check backend` 通过。指定 pytest 集合通过：40 passed，1 条 Starlette/httpx 弃用警告。
- 保护目录 SHA-256 复核通过：`ninefold/src/Core/` 3,909 个文件与 `data/userdata.template/` 4 个文件均未变化。

## Ironclad A0 head-to-head

以 `IRONCLAD`、A0、相同 seed 分别运行两种算法；每场使用独立临时 trace 目录和 180 秒 deadline。表中耗时为实测墙钟秒数，超时/异常时的 floor、决策数和平均延迟取自该次运行最后一份 timeline 状态。

| 算法 | Seed | Status | Outcome | Total floor | Bosses defeated | Decisions | Avg decision ms | Elapsed sec | Error |
|---|---|---|---:|---:|---:|---:|---:|---:|---|
| DeepSeek Flash | SL2-IRON-001 | completed | defeat | 11 | 0 | 89 | 1.101 | 75.898 | — |
| DeepSeek Flash | SL2-IRON-002 | error | — | 12 | — | 123 | 1.163 | 116.867 | 游戏端 `ArgumentOutOfRangeException: Index was out of range`；协议状态 failed（actionSeq 123） |
| GPT-6-Sol | SL2-IRON-001 | timeout | — | 2 | — | 1,354 | 0.665 | 181.171 | `TimeoutError: Run exceeded its deadline`（180 秒 deadline） |
| GPT-6-Sol | SL2-IRON-002 | timeout | — | 2 | — | 1,141 | 1.209 | 181.180 | `TimeoutError: Run exceeded its deadline`（180 秒 deadline） |

首轮运行中 DeepSeek 的第二种子和 GPT 两种子分别出现同样错误/超时；对这三个失败项进行了复测以读取异常时的最后指标，错误类型和对应结果一致。按 bot 聚合，DeepSeek 完成 1/2 场，GPT-6-Sol 完成 0/2 场；当前样本不足以比较完整通关表现。

## 其他已知检查结果

- Godot headless 脚本检查未通过。发行目录缺少三个字体 preload 资源，并报告 `arena_lobby.gd:1267` 的 `baseline` 类型无法推断。`make sim` 和 Ninefold headless 测试均已通过。
- 本次四场对局中，DeepSeek 第二种子出现游戏端索引越界，GPT 两场达到运行时限；对局基准因此没有完整的胜负样本。

## 工作区限制

目标目录没有 Git 元数据，无法核验 Git 状态或创建提交备份。受保护目录的 SHA-256 清单保存于 `/tmp/sl2-protected-before.sha256`。
