# Stage 1 Pilot 体检

Prompt SHA-256: 993e9b034ff19de47fdbbe8f4e9b8531822fd02255998425640d4ab571d78dce

| 模型 | 状态 L1/L2 | 行数 | 均步/P99 ms | 技术标签（AST 启发式） | 尝试数 | 提示词歧义 |
|---|---|---|---|---|---|---|
| claude_fable_5_2 | PASS PASS/PASS | 531 | 1.983/4.166 | alpha_beta, qsearch, killer_heuristic, history_heuristic, pst, iddfs, transposition_table | 1 | No confirmed ambiguity; runtime failures are recorded without attributing cause. |
| gpt_6_2_astra | PASS PASS/PASS | 299 | 86.093/92.701 | alpha_beta, killer_heuristic, history_heuristic, pst, iddfs | 2 | No confirmed ambiguity; runtime failures are recorded without attributing cause. |
| gemini_4_carbon | FAIL NOT_RUN/NOT_RUN | None | None/None |  | 3 | No confirmed ambiguity; runtime failures are recorded without attributing cause. |
| ds_v4_pro | PASS PASS/PASS | 751 | 86.913/98.163 | alpha_beta, qsearch, killer_heuristic, history_heuristic, iddfs | 2 | No confirmed ambiguity; runtime failures are recorded without attributing cause. |
