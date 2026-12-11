# 观赛节奏与交互升级

- 原生 HUD 支持单步、七类选择窗口默认停顿及首次战斗停顿。暂停时按决策序号、观察版本和所有权版本缓存 AI 预览，单步完成一次提交和结算。后台对局及锦标赛保持自动推进。
- 底栏可单击检查卡牌、遗物和药水。HUD 接近 63 KiB 时先缩减物品说明。地图展示推荐点、候选评分及沿有效边延伸的路线，叠加层随原生地图滚动。
- HUD 按钮在按下时触发。控制状态先在本地更新，再以宿主回执确认。REST 沿用 `/api/runs/{run_id}/control`，支持 `step` 和 `toggle_choice_pause`。

## 验证

- 2026-12-08 复核。全部构建、Godot 与 pytest 命令均清除 `DISPLAY`、`WAYLAND_DISPLAY`、`NIRI_SOCKET`、`SL2_NATIVE_HUD_GUI_TEST`、`SL2_PERSISTENT_GUI_TEST` 后执行。
- .NET 9 Release 构建通过，0 警告、0 错误。发行 DLL 与四个随附资源逐字节匹配。代码检查未发现 P/Invoke 或系统字体路径，中文使用包内 `zhs` 字体。
- `make -C ninefold test` 通过。真实无窗口宿主接受两个新控制事件和超过 16 个节点的地图路径。Godot 大厅脚本检查退出码为 0，并输出既有的 Sentry `SceneTree is unavailable` 日志。
- Python 3.12.13 全量 pytest 通过 167 项，跳过 3 项，按指定表达式排除 2 项（505.49 秒）。另补两项严格回放测试并定向通过：等待开始时预览后单步或继续，均仅调用一次 `decide()`、提交一次、结算一次，回放位置只推进一次。Ruff 检查和格式检查通过。
- `ninefold/src/Core/` 的 3,909 个文件与 `data/userdata.template/` 的 4 个文件，原始开工、续接前及最终 SHA-256 清单逐条一致。清单位于 `/tmp/04_sl2-protected-before.sha256`、`/tmp/04_sl2-protected-resumed-before.sha256` 与 `/tmp/04_sl2-protected-resumed-after.sha256`。
- 全程无可见窗口，未发现本任务启动的验证进程残留。实窗点击手感与叠加层视觉位置未进行人工验收。工作区无 Git 元数据，变更按文件核对。
