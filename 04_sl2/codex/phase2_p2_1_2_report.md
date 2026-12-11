# Phase 2 · P2-1 / P2-2 验收

2026-12-06 在 Python 3.12.13、niri 25.11 和原生 Wayland 游戏进程上验收。通过 `python -m sl2_arena.server` 在 `127.0.0.1:8000` 启动，REST 支持 headless、live、严格 replay 和运行控制。`/ws/hud` 连接或重连时同步当前布局和活动局，随后推送决策、思考、调用记录、构筑差异和终局事件。

| 门禁 | 实测结果 |
| --- | --- |
| Python 回归 | 原有 16 项单元测试、新增 8 项后端测试、原有 6 项真实引擎集成测试通过。`ruff check backend` 通过。依赖从本机 uv 缓存离线安装。 |
| Windows 适配器 | Linux 可导入。模拟 Win32 调用覆盖 PID、不可见／工具／从属窗口过滤、DPI 与传统外框换算、负坐标显示器和尺寸读回。Windows 原生桌面实测待办。 |
| niri 分屏与全屏 | `FLOWTEST` 由 FastAPI 创建 live 局。游戏 PID `1283739` 匹配 niri 窗口 `64` 和 app ID `Slay the Spire 2`。分屏客户区为 `1472×828`，发送 `-x 0 -y 0` 后读回 `(0, 42)`，顶部面板保留 42 个逻辑像素。Godot 全屏与 HDMI 输出 `1920×1080` 一致。 |
| 暂停和 Mod 返回热键 | 暂停在首个决策，通过 REST 完成 `split → fullscreen → split → fullscreen`。在游戏窗口聚焦时发送返回热键，收到 `source=mod_hotkey` 的 `layout_changed`，分屏恢复且决策序号未变。WebSocket 收到布局版本 `1→2→3→4→5`，重连读回版本 5 和原决策状态。系统热键可调用 `ArenaService.system_hotkey()`，本机键位由桌面配置管理。 |
| 运行收尾 | REST 录制及严格重放同一单决策轨迹，终局哈希一致。live 局在暂停中弃局，Uvicorn 完成关闭，存活的 `ninefold` 和 Uvicorn 进程均为 0。启动器注入 `NINEFOLD_UNLOCK_ALL=0`，模板四个文件的清单与 SHA-256 前后一致。 |

实机验收以 `env -u DISPLAY taskset -c 0-7` 运行服务进程树。部分引擎启动在资源预加载时出现 `Invalid Task ID` 并超时，成功轮次完成了完整 REST、热键、重连及清理断言。API 倍速沿用 Protocol 0.4 已实现的 1.0×、1.5×、2.0×。
