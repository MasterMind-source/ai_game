# Phase 2 · P2-3 / P2-4 验收报告

2026-12-06 在 Linux、niri 和真实 Ninefold Wayland 窗口上完成验收。交付 React 19.2.7、Vite 6.4.4、TypeScript 和 Tailwind CSS 4.3.1 的观战 HUD 与控制大厅。FastAPI 检测到 `frontend/dist/index.html` 后同时提供页面、静态资源和后端接口。

| 门禁 | 实测结果 |
| --- | --- |
| 前端与静态服务 | 锁文件干净安装通过。两项 HUD 状态测试、`tsc --noEmit`、生产构建通过。真实服务的 `/`、`/hud`、`/lobby`、`/api/health` 与构建资源均返回 200。Vite 的 REST 和 WebSocket 代理通过。 |
| 单屏布局 | HDMI-A-1 单屏 1920×1080。浏览器实测游戏视口 1472×828、侧栏 448×1080、底栏 1472×252，字幕区 32 px。niri 实测原生分屏 1472×828，全屏 1920×1080 并取得游戏焦点。本机顶栏将分屏窗口限制在 `(0, 42)`，HUD 为这段偏移留出空间。 |
| 布局往返 | 网页按钮、浏览器 `F`、游戏内 Mod `F11` 均完成切换，布局版本依次为 1 至 7。游戏聚焦且暂停时按 `F11`，收到 `source=mod_hotkey` 并恢复面板，决策序号保持为 3。重连收到最新布局、暂停状态和快照。 |
| 实况与重放 | 大厅创建 `FLOWTEST` 实况。WebSocket 收到 `run_meta`、`state_snapshot`、`decision_committed`、`call_log_append`、`deck_relic_diff` 和 `layout_changed`，HUD 显示新增遗物 `PRECISE_SCISSORS`。用同种子录制 12 个决策后从大厅启动严格回放，终局与录制一致，哈希为 `7aa2c642c2088ae43dc5847b3e781ba1064cb65980c1545839ecf56501773b9b`。 |
| 后端回归 | `test_unit.py` 与 `test_server_and_layout.py` 共 25 项通过，`ruff check backend` 通过。全量首轮 29 项通过，两项在等待引擎首个决策时超时，随后定向复跑均通过。 |
| 清理与保护目录 | 恢复副屏。`ninefold`、Uvicorn、Node 和 Vite 的残留进程均为 0。`data/userdata.template/` 四个文件及 `ninefold/src/Core/` 文件清单和 SHA-256 前后一致。 |

在 `frontend/` 执行 `pnpm install --frozen-lockfile`、`npm test` 与 `npm run build`。从项目根目录以 `PYTHONPATH=backend python -m sl2_arena.server` 启动已安装后端依赖的 Python 环境，服务监听 `127.0.0.1:8000`。
