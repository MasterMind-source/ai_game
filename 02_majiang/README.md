# Majiang AI Simulation & Interactive Play System

一个支持 **全 AI 自动模拟** 与 **本地单人 + 3 AI 实战** 的模块化麻将系统，具备插件化多玩法自动装配、双轨 AI（策略脚本 / 实时 LLM 决策）、实时 AI 牌桌发言、慢模拟观战、人工作弊/辅助决策以及完整对局记录与自动结算能力。

## 本地启动

在本项目目录打开两个终端。后端需要 Python 3.11 或以上版本和 uv，前端使用 Node.js 和 pnpm。

终端一启动后端。

```bash
cd backend
uv sync --locked --extra dev
uv run uvicorn majiang.api.app:app --host 127.0.0.1 --port 8000
```

终端二启动前端，然后打开 <http://localhost:5173>。

```bash
cd frontend
pnpm install --frozen-lockfile
pnpm dev
```

默认的模拟配置可以离线使用。接入真实模型时，密钥只保存在本地配置中。

## 核心能力规划

1. **双对局模式**：全模拟（4 AI 自由混排） & 本地单人 + 3 AI 实时对局。
2. **双轨 AI 决策**：
   - 提前编写的策略脚本 / 启发式算法（`backend/src/majiang/players/scripted/`）。
   - 实时大模型 API 决策（`backend/src/majiang/players/realtime_llm/`），内置合法性校验与兜底策略。
3. **可控 AI 发言**：支持纯 AI 模式与 AI 发言模式；**发言模式架构级限定仅对实时 LLM 决策模式开放**。
4. **多玩法切换与自动装配**：通过声明式配置（`configs/rules/*.yaml`）与组件注册中心自动校验并装配玩法（**默认玩法为四川血战到底 `sichuan_blood`**，并支持切换大众推倒胡及扩展日麻/地方麻将）。
5. **对局记录与自动结算**：基于事件溯源持久化为 JSONL 回放文件，自动计算单局番型/得分与批量模拟统计指标。
6. **慢模拟观战**：支持全速批量模拟与慢模拟实时观战（可调倍速、暂停、单步推进、上帝/单家视角切换）。
7. **人工作弊与军师辅助**：在人工 + AI 模式下可选开启透视对手手牌、牌山预览、向听/听牌提示与 AI 军师推荐（严格与 AI 公平视野隔离）。

## 技术栈

- **后端**：Python 3.11+（`uv`）+ FastAPI + Uvicorn + WebSocket + Pydantic v2 + PyYAML + OpenAI 兼容异步 SDK + JSONL 回放存储
- **前端**：React 19 + TypeScript + Vite 6（`pnpm`）+ Tailwind CSS v4 + Zustand + Framer Motion + Recharts + 自研 SVG 矢量麻将牌组件

## 目录结构

```text
02_majiang/
├── docs/                  # 架构设计与完整分阶段开发路线图
│   ├── ARCHITECTURE.md
│   └── DEVELOPMENT_PLAN.md
├── prompt/                # LLM 实时决策、AI 发言人格与人工军师提示词模板
├── configs/               # 玩法自动装配 YAML、AI 配置与应用配置模板
├── backend/               # Python 后端（引擎、规则装配、AI、作弊、统计、FastAPI/WS、CLI）
├── frontend/              # React + TypeScript + Vite 前端（牌桌、观战、作弊工具箱、回放）
├── scripts/               # 辅助运维与批量实验脚本
└── data/                  # 运行时对局录像（replays/）与战报（reports/）
```

## 文档导航

- 详细架构设计：[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- 完整开发策略与里程碑：[docs/DEVELOPMENT_PLAN.md](docs/DEVELOPMENT_PLAN.md)
- Prompt 模板说明：[prompt/README.md](prompt/README.md)
