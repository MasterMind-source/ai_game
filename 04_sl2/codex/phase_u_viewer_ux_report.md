# Stage 1 · Phase U 无头验收

2026-12-09 续接审计完成，Stage 1 全部门禁重新通过。保留上一轮有效实现；WebSocket 额外事件和引擎流程测试问题已修复在盘，本轮未新增业务代码改动，未进入 Stage 2 / HostSrc / PyTorch。

- 预演高亮挂在游戏的 `GameViewport` 中，按协议卡牌实例、药水槽位、目标实例及选牌作用域定位，并逐帧核验节点及其模型。F8 纯净模式隐藏动作和地图标记。宿主在接受提交、切布局、切换所有权、回大厅及重置时使预演失效，省略预演字段的 HUD 帧也会清除旧内容。
- 前台观战默认 `human`，可从 HUD 或 REST 切换 `slow / human / brisk / instant`，后台保持 `instant`。可控时钟测试覆盖到期时的暂停、单步、接管、中止、换档，以及手动暂停与选择停顿的区别。提交在控制锁外执行，结算期间收到的单步交给下一窗口。严格重放等待时只调用一次 `decide()`，继续或单步后各提交、结算一次。REST 测试核对了 `set_pacing` 的 WebSocket 广播。
- Tooltip 清理只在前台 AI 自动推进且原生手势和模态空闲时按 owner 执行。右栏估值行按数据折叠，战后 HP 仅在战斗内按 `round(ratio * maxHp)` 计算。思考流支持显式来源。

## 验证

构建、Godot 和 pytest 命令统一使用 `env -u DISPLAY -u WAYLAND_DISPLAY -u NIRI_SOCKET -u SL2_NATIVE_HUD_GUI_TEST -u SL2_PERSISTENT_GUI_TEST`。Wayland 实窗效果留待人工验收。

| 门禁 | 结果 |
| --- | --- |
| `NuGetAudit=false make -C ninefold sim` | 通过。Makefile 默认指向本机现有的 .NET 9 SDK，仍可覆盖。取消 `CS8785` 抑制后 Release 构建为 0 警告、0 错误。Release DLL 与发行 DLL、清单、两个场景及大厅脚本的对应 SHA-256 均匹配。DLL SHA-256 为 `16627b2da2e9f73407ff5c4a2152c1473c23e2211e14d0052e815c967c3e472e`。静态检查确认托管 mod 使用包内 `zhs` 字体。 |
| `make -C ninefold test` | 通过。战斗、奖励、选牌和地图流转完成，宿主正常退出。 |
| Godot `--headless --check-only --quit` | `arena_lobby.gd` 检查退出码 0。引擎输出既有 Sentry `SceneTree is unavailable` 诊断。 |
| Godot 无头场景与真实 RPC | 实例化 `SimActionOverlay`，核对两种容器尺寸下的 Canvas 四角、跨视口/隐藏/待删除节点过滤、清除与退出树，以及 owner 超时仅移除对应 Tooltip。真实宿主验证 `set_pacing` 排队和 ACK、`indices` 16 项接受及 17 项拒绝，HUD 操作前后审计和合法动作一致。Python 按 UTF-8 字节验证裁剪后的 63 KiB 载荷和 64 KiB 完整 RPC。 |
| Ruff | `ruff check backend` 和 `ruff format --check backend` 通过。 |
| 完整 pytest | `PYTHONPATH=backend .venv/bin/pytest backend/tests -k 'not (test_strict_replay and wayland)'` 通过。Python 3.12.13，220 passed、3 skipped、2 deselected，用时 532.32 秒。1 条 Starlette/httpx 弃用警告。日志为 `/tmp/sl2-phase-u-resume-pytest.log`。 |

工作区无 Git 元数据，最终改动按定向文件检查复核。`ninefold/src/Core/` 的 3,909 项、`data/userdata.template/` 的 4 项、`backend/sl2_arena/agents/base.py` 和发行版 `sts2.dll` 的文件集合及 SHA-256 均与 Stage 1 开工清单 `/tmp/sl2-phase-u-protected.sha256` 一致。验证后进程表中无残留 `pytest`、`ninefold` 或 `ninefold.real` 进程。

本轮构建、引擎流程和脚本检查日志依次为 `/tmp/sl2-phase-u-resume-build.log`、`/tmp/sl2-phase-u-resume-make-test.log`、`/tmp/sl2-phase-u-resume-check-only.log`。Ruff 两项均退出 0，65 个文件格式符合要求。
