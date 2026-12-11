# PENDING 连接诊断与补试收尾记录

- 17 个槽位最终为 14 PASS、3 PENDING。Opus 与 Doubao Seed 2.1 Turbo 通过。Carbon 因两次零字符传输错误待定，Kimi 因两次 finish_reason=length 耗尽 token 预算待定，Qwen 两次真实请求分别以无终止内容和 900 秒总超时结束。
- Qwen 第 5 次残留请求已记为 INTERRUPTED。Qwen 与 Doubao 各两条本地 SOCKS 配置导入失败均未发出 API 请求。诊断期间确认无代理生效，后续请求恢复直连。完整 attempts 与脱敏诊断在 gen_meta.json。
- 轻量赛沿用两套开局、红黑互换、100 ms、120 plies。13 个旧阵容成员的 312 盘及其 13 组杀法答案逐条复用，仅给 Opus 和 Doubao Turbo 补跑 108 盘及 20 道杀法题。最终共 420 盘、15 方（含 baseline_ab_d3）。
- 四项赛果和前端天梯产物已更新。FastAPI TestClient 的 /api/arena/summary 返回 200，严格契约校验通过。
- Ruff 通过，pytest 49 passed。14 个 PASS 策略 SHA-256 均与 metadata 一致，保护文件哈希一致，赛果及策略目录 66 个文件凭据扫描无命中。
