# Kimi / Qwen 关闭思考重试收尾

- 已完成：生成脚本支持 channel / CLI extra_body，独立统计 reasoning_chars（流式与非流式、成功与失败），新增 64-token 顺序探测入口与参数保护，补齐单元测试。
- 探测：共 5 次。Kimi 四候选均有 49/55/66/85 思考字符，无法确认关闭；Qwen enable_thinking=false 首次探测即为零思考并有正文。
- 完整生成严格串行：Kimi 第 6 次为本轮唯一尝试，424.967 秒后 length，243982 思考字符、正文 0，PENDING，空正文已原样归档。Qwen 第 10 次 73.240 秒、正文 11657 字符、思考字符 0，368 行，L1/L2 PASS，未消耗第二次完整尝试额度。
- 公平性：冻结提示词逐字复用；既有 14 个 PASS 策略、Carbon 记录及其他模型 metadata 原样保留；历史 attempts 前缀逐条一致，无人工修改新策略。
- 镜像赛与杀法：仅增加 Qwen 60 盘及 10 题；旧 420 盘与 15 组杀法逐条一致。最终 480 盘、16 方。Qwen 第 12 名，17 胜 / 5 和 / 38 负，胜率 28.33%、得分率 32.50%、Elo 1349；杀法首着 1/6、实际一步取胜 1。所有赛场策略错误/硬超时/兜底均为零。
- 体检总表、完整赛果 JSON / Markdown 和 master_summary.json 已更新。当前 15 PASS、2 PENDING。
- 验证：Ruff PASS；pytest 60 passed、1 条 TestClient 依赖弃用警告；TestClient /api/arena/summary HTTP 200、字段与统计契约 PASS；10023 个受保护文件未变，15 个 PASS 策略哈希及冻结提示词通过，任务凭据扫描零命中。详见 thinking_disabled_validation.json。
- 完成，无待执行请求或评测。镜像赛第一次 stdin 启动在创建首个沙盒进程时失败，未产生赛果；改用脚本入口后完成，本次无重复对局。
- 原始副本和保护哈希位于 /tmp/xiangqi_thinking_3omijrrd；现场无 Git 元数据。
