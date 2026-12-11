# Stage 2 全梯队 L1/L2 体检总表

冻结提示词 SHA-256 为 `993e9b034ff19de47fdbbe8f4e9b8531822fd02255998425640d4ab571d78dce`。

全梯队共 17 个槽位，15 PASS、2 PENDING。

## 连接诊断（2026-12-02）

真实探测仅发送 `Reply OK`、16 token；生成请求仅使用冻结提示词。共 5 次最小探测，覆盖 4 通道。DNS、TCP、TLS 全部成功；环境仅配置 no_proxy，无 http/https/all 代理生效；httpx trust_env=True、TLS 校验开启，每次使用独立连接池。小探测首字不是完整策略生成首字时间。

| Slot / 通道 | HTTP | DNS ms | TCP / TLS | 首事件 / 首字 ms | 正文字符 | 结束原因 | 结论 |
|---|---:|---:|---|---:|---:|---|---|
| claude_opus_5_5 / zc_cc | 200 | 4.8 | PASS / PASS | 33741.8 / 33742.0 | 2 | end_turn | 小请求完整返回 OK |
| gemini_4_carbon / seven_gemini | 200 | 1.5 | PASS / PASS | 38490.5 / 38490.6 | 2 | stop | 小请求完整返回 OK |
| kimi_k3 / zc_china | 200 | 1.1 | PASS / PASS | 24490.8 / 24587.3 | 2 | stop | 小请求完整返回 OK |
| qwen_3_8_max / zc_china | 200 | 1.2 | PASS / PASS | 30641.1 / 30906.9 | 2 | stop | 小请求完整返回 OK |
| doubao_seed_2_1_turbo / doubao | 200 | 8.6 | PASS / PASS | 25191.5 / None | 0 | length | 16 token 被推理耗尽；收到 length 终止，证明通道可达，未得到可见首字 |

历史根因：Opus 第3次已收到 6325 bytes / 255行后截断；Carbon 原协议空流、后续 chat 超时；Kimi/Qwen 历史均为空归档并触发300秒上限，旧记录缺 HTTP/TTFT，不能单凭空稿判定连接故障。Doubao 前两次完整生成（约131秒），L1通过但 L2 软超时率65.12%/43.64%失败；第3次才是偶发 ConnectTimeout。

## 放宽超时后的尝试

总请求超时 900 秒，连接超时 60 秒，SSE 块间读取超时 300 秒。Qwen 第 5 次在服务重启后标记为 INTERRUPTED。Qwen 与 Doubao 各有两条本地 SOCKS 导入失败记录，请求均在建连前终止。后续生成进程移除了本次 shell 的代理变量，恢复此前探测使用的直连设置。

| 槽位 | 尝试 | 状态 | HTTP | 总耗时 s | 首字 ms | 字符数 | 结束或失败原因 | L1/L2 |
|---|---:|---|---:|---:|---:|---:|---|---|
| claude_opus_5_5 | 4 | PASS | 200 | 329.637 | 290495.8 | 14256 | end_turn | PASS/PASS |
| gemini_4_carbon | 5 | FAIL | 200 | 405.896 | — | 0 | RemoteProtocolError | —/— |
| gemini_4_carbon | 6 | FAIL | 200 | 778.703 | — | 0 | ReadTimeout | —/— |
| kimi_k3 | 4 | FAIL | 200 | 442.059 | — | 0 | Incomplete output: finish_reason=length | —/— |
| kimi_k3 | 5 | FAIL | 200 | 402.729 | — | 0 | Incomplete output: finish_reason=length | —/— |
| qwen_3_8_max | 5 | INTERRUPTED | — | — | — | 0 | Request process ended before a response was recorded | —/— |
| qwen_3_8_max | 6 | FAIL | — | — | — | — | 本地 SOCKS 代理缺少 socksio，建连前终止（ImportError） | —/— |
| qwen_3_8_max | 7 | FAIL | — | — | — | — | 本地 SOCKS 代理缺少 socksio，建连前终止（ImportError） | —/— |
| qwen_3_8_max | 8 | FAIL | 200 | 57.728 | — | 0 | Incomplete output: finish_reason=None | —/— |
| qwen_3_8_max | 9 | FAIL | 200 | 900.022 | — | 0 | TotalTimeout(900s) | —/— |
| doubao_seed_2_1_turbo | 4 | FAIL | — | — | — | — | 本地 SOCKS 代理缺少 socksio，建连前终止（ImportError） | —/— |
| doubao_seed_2_1_turbo | 5 | FAIL | — | — | — | — | 本地 SOCKS 代理缺少 socksio，建连前终止（ImportError） | —/— |
| doubao_seed_2_1_turbo | 6 | PASS | 200 | 313.268 | 272727.5 | 11051 | completed | PASS/PASS |

## 关闭思考参数探测与重试（2026-12-02）

探测均走 zc_china，每次 max_tokens=64，提示词仅为 `Output one line: print(1)`。完整生成仍逐字使用冻结策略提示词，移除六种代理变量，超时为总计 600 / 连接 60 / 读取 180 秒。思考内容只计字符，不进入正文、代码或报告。

| 槽位 | 参数 | HTTP | 思考字符 | 正文字符 | 结束原因 |
|---|---|---:|---:|---:|---|
| kimi_k3 | `{"thinking": {"type": "disabled"}}` | 200 | 49 | 8 | stop |
| kimi_k3 | `{"enable_thinking": false}` | 200 | 55 | 8 | stop |
| kimi_k3 | `{"reasoning_effort": "none"}` | 200 | 66 | 8 | stop |
| kimi_k3 | `{"reasoning_effort": "low"}` | 200 | 85 | 8 | stop |
| qwen_3_8_max | `{"enable_thinking": false}` | 200 | 0 | 8 | stop |

Kimi 四种参数均未达到思考字符为零，选探测中思考字符最少的 thinking.type=disabled，仅执行 1 次完整生成（32768 token 上限）。Qwen 的 enable_thinking=false 探测成功，允许最多 2 次完整生成（65536 token 上限），通过即停止。极小任务产生少量思考不能证明复杂任务的思考已被压缩。

| 槽位 | 尝试 | 结果 | 思考模式 | HTTP | 思考字符 | 正文字符 | 耗时 s | 结束/失败 | L1/L2 |
|---|---:|---|---|---:|---:|---:|---:|---|---|
| kimi_k3 | 6 | FAIL | disabled_unverified | 200 | 243982 | 0 | 424.967 | Incomplete output: finish_reason=length | —/— |
| qwen_3_8_max | 10 | PASS | disabled_verified_by_probe | 200 | 0 | 11657 | 73.240 | stop | PASS/PASS |

参数、探测和费用护栏记录见 `thinking_disabled_probe.json`；本轮生成逐次记录 extra_body、thinking_mode、reasoning_chars，历史 attempts 保留。失败正文及可提取源码原样归档至 `replaced_buggy/`。

镜像赛逐条复用旧 420 盘及 15 组杀法，仅新增 60 盘和 10 道杀法实测，总计 480 盘、16 方（含 baseline_ab_d3）。排行榜与 Elo 从完整赛果重算，master_summary.json 已同步。

| 新模型 | 排名 | 胜/和/负 | 胜率 | 得分率 | Elo | 杀法首着命中 | 实际一步取胜 |
|---|---:|---|---:|---:|---:|---|---:|
| qwen_3_8_max | 12 | 17/5/38 | 28.33% | 32.50% | 1349 | 1/6 | 1 |

最终验证：Ruff 通过；pytest 60 passed（1 条已有 TestClient 依赖弃用警告）；FastAPI TestClient /api/arena/summary 返回 HTTP 200，并满足前端 ArenaSummary 字段及统计契约。冻结提示词、原有 14 个 PASS 策略和所有受保护文件哈希未变，全部 PASS 策略与 gen_meta.json 的 SHA-256 一致；本轮凭据扫描未发现明文 API Key 落盘。

## 最终 17 槽位

| 槽位 | 状态 | L1/L2 | 行数 | 均步/P99 ms | AST 技术标签 | SHA-256 或末次失败 |
|---|---|---|---:|---:|---|---|
| claude_fable_5_2 | PASS | PASS/PASS | 531 | 1.983/4.166 | alpha_beta, qsearch, killer_heuristic, history_heuristic, pst, iddfs, transposition_table | `9dc38bb35e2b7a0822476f81903aaf94b157bd1af558bd3094f04cd1648df0ed` |
| gpt_6_2_astra | PASS | PASS/PASS | 299 | 86.093/92.701 | alpha_beta, killer_heuristic, history_heuristic, pst, iddfs | `889da9c56d8eb957b551f24a7c23d1e8234b9461705de3ffb47f5562c1ffc7e0` |
| gemini_4_carbon | PENDING | —/— | — | — | — | ReadTimeout（`data/arena/xiangqi_v1/replaced_buggy/gemini_4_carbon_20261202T073759891058Z_attempt6.txt`） |
| ds_v4_pro | PASS | PASS/PASS | 751 | 86.913/98.163 | alpha_beta, qsearch, killer_heuristic, history_heuristic, iddfs | `74badc4be7f373325131a94a4c334f5834a3b26feeef7376650da465ab292ae8` |
| claude_opus_5_5 | PASS | PASS/PASS | 497 | 79.184/96.606 | alpha_beta, qsearch, killer_heuristic, pst, iddfs | `017b049253acd0d4a2e2c7d64066e4b9d9cca9f7d8f010092bc3d404df10d6aa` |
| claude_sonnet_5_5 | PASS | PASS/PASS | 541 | 3.600/7.040 | alpha_beta, qsearch, killer_heuristic, pst | `51a771147be255fa3c53f66085c44a81eb8efdf0838a57ec20bfb79a12ee5367` |
| gpt_6_2_sol | PASS | PASS/PASS | 655 | 86.021/92.730 | alpha_beta, killer_heuristic, history_heuristic, pst, iddfs, transposition_table | `e6a5ced9f301b7fa068b37b235373a60173fbbc928abc5ddd2bd8f9c576d63d7` |
| gpt_6_1_terra | PASS | PASS/PASS | 304 | 85.340/92.612 | alpha_beta, qsearch, iddfs, transposition_table | `8809858a359b9bb44171c3b071ea6987dc81b1ad994f35d59e08d30eb9883cea` |
| gemini_4_neon | PASS | PASS/PASS | 1141 | 79.675/99.055 | alpha_beta, qsearch, killer_heuristic, history_heuristic, pst, iddfs | `f498dac0d61c9d91eabd3ed1f71317e84555d93f0dff78ee8c84ee810855aa1d` |
| gemini_4_hydrogen | PASS | PASS/PASS | 816 | 84.845/98.710 | alpha_beta, qsearch, killer_heuristic, history_heuristic, pst, iddfs | `0d2ad854bd4b51781c6eae2ba11e2c8507c33ee4b798001c68de5f7e449a56f1` |
| ds_flash | PASS | PASS/PASS | 479 | 87.438/100.733 | alpha_beta, qsearch, killer_heuristic, history_heuristic, iddfs, transposition_table | `7ce38a175b41c6673edabcfae16f91a6ff603541c3442f45f8bc92280c7e43ac` |
| glm_5_3 | PASS | PASS/PASS | 521 | 89.316/97.373 | alpha_beta, qsearch, killer_heuristic, history_heuristic, iddfs, transposition_table | `8c4933a0c4d38ae833a0f522c6ac7c9d77815713d087a7dc52cf32ffe4570af1` |
| kimi_k3 | PENDING | —/— | — | — | — | Incomplete output: finish_reason=length（`data/arena/xiangqi_v1/replaced_buggy/kimi_k3_20261202T092322740660Z_attempt6.txt`） |
| qwen_3_8_max | PASS | PASS/PASS | 368 | 92.344/92.530 | alpha_beta, qsearch, killer_heuristic, history_heuristic, iddfs | `870554dd81a1092f6dae3bad461701779d783034e278c051b78963563c30838e` |
| minimax_m3 | PASS | PASS/PASS | 302 | 1.270/3.435 | alpha_beta, iddfs | `5df353c23da64170912ec36317275947df46dc9e3eefb55e90f9dfb46b5f44cf` |
| doubao_seed_2_1_pro | PASS | PASS/PASS | 499 | 19.054/34.678 | alpha_beta, qsearch, killer_heuristic, history_heuristic, iddfs, transposition_table | `543fa7d2a5b91e17e21f57f44f0b687f340e982b9d003e59992040c5e5fefff7` |
| doubao_seed_2_1_turbo | PASS | PASS/PASS | 384 | 88.402/105.904 | alpha_beta, qsearch, killer_heuristic, history_heuristic, iddfs, transposition_table | `cff098106bcfd650cbbabce2995a8043e1d43030e42bb6a6b1bbac36765634dc` |

完整连接探测见 `pending_connectivity.json`；本轮关闭思考探测见 `thinking_disabled_probe.json`，请求与 smoke 审计见 `gen_meta.json`。
