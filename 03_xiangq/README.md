# master_象弈坊（03_xiangq）

中国象棋 AI 策略竞技场、慢模拟观战与人机对弈系统（对标 `02_majiang / master_雀弈坊` 架构）。

## 核心文档
- 完整开发与评测计划：[PROJECT_PLAN.md](PROJECT_PLAN.md)
- Phase 0 冻结架构与接口契约：[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- Codex 技术审查报告：[codex/plan_review_report.md](codex/plan_review_report.md)

## 本地启动

在本项目目录打开两个终端。后端需要 Python 3.11 或以上版本和 uv，前端使用 Node.js 和 pnpm。

终端一启动后端。

```bash
cd backend
uv sync --locked --extra dev
uv run uvicorn xiangqi.api.app:app --host 127.0.0.1 --port 8000
```

终端二启动前端，然后打开 <http://localhost:5173>。

```bash
cd frontend
pnpm install --frozen-lockfile
pnpm dev
```
