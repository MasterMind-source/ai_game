# Phase B 实施与验收记录

日期：2026-12-07

## 实施状态

后端种子池、赛事预设 REST API、四种赛制请求与矩阵执行、冻结计分规则、实时进度、取消与超时回收、服务重启战报恢复和种子历史计数已落地。旧单种子 `POST /api/tournaments` 保持兼容。赛事预设会把种子池展开为固定种子列表，避免池更新改变已保存赛事规则。

新增种子池默认项 `classic_benchmark_5` 与 `sprint_3`，自定义池仅写入 `<trace_dir>/seed_pools.json`。赛事预设写入 `<trace_dir>/tournament_presets.json`。两个目录均使用同目录临时文件、fsync 和原子替换保存。

原生大厅已升级为四个页签：单局观战、锦标赛、数据统计、算法与种子池。新大厅包含算法说明与刷新、种子历史数量、历史筛选与同配置再战、种子池 CRUD、四赛制规则编辑、选手勾选与变体、赛事预设、总榜、进度及逐局回放。源资产与发行资产同步。

积分规则版本为 `sl2-tournament-v2`。`recompute_standings(report)` 仅读取报告中的赛制、冻结权重与单局结果，可离线复算名次与积分。旧报告仍由 `sl2-same-seed-v1` 分支计算。

## 真实多种子并发赛事样例

报告位于 `/tmp/pytest-of-master/pytest-42/test_real_headless_multi_seed_0/traces/tournaments/ac6741c8fb7941708887b1005ae5f930/tournament_report.json`。赛事 ID 为 `ac6741c8fb7941708887b1005ae5f930`，赛制为 `multi_seed`，并发度 2。两种算法分别运行 FLOWTEST 与 ANCHOR，共 4 局，4 局均由独立 headless Ninefold 子进程完成。服务首次启动时会把只读内置种子池写入种子池 JSON，修改自定义池后内置基准仍保留。

| 算法 | 种子 | 状态 | 楼层 | Boss | HP | 耗时 ms |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| heuristic | FLOWTEST | stopped | 1 | 0 | 80 | 9024 |
| aggro_rush | FLOWTEST | stopped | 1 | 0 | 80 | 9099 |
| heuristic | ANCHOR | stopped | 1 | 0 | 80 | 9204 |
| aggro_rush | ANCHOR | stopped | 1 | 0 | 80 | 9040 |

该样例使用 2 个决策的验收上限，所以 `stopped` 是预期终态。总榜为 heuristic 2 分、aggro_rush 2 分，平分按固定 entrant ID 稳定排序。每局均生成 JSONL 轨迹与回放时间线。测试另验证报告落盘后新建 TournamentService 可恢复完成状态和四条明细。

## 验证

- `NuGetAudit=false make -C ninefold sim` 通过，0 警告、0 错误，发行资产已复制。
- `make -C ninefold test` 通过，使用仓库 headless 启动器完成战斗、奖励、选牌、地图与退出检查。
- 发行 Godot 二进制 `--headless --script ... --check-only --quit` 退出码 0，显式传入发行目录中的 `ninefold.npk`。Godot 输出仅有发行版 Sentry 在 headless Script SceneTree 不可用的提示。
- `ruff check backend` 与 `ruff format --check backend` 均通过。
- 后端全量无头回归：80 passed、3 skipped、2 deselected，389.86 秒。清除了 DISPLAY、WAYLAND_DISPLAY、NIRI_SOCKET、SL2_NATIVE_HUD_GUI_TEST、SL2_PERSISTENT_GUI_TEST。两个 Wayland 回放变体按要求排除。3 个需要 niri/uinput 的用例由仓库条件跳过。
- 新增 Phase B 针对测试 4 passed，覆盖种子池和预设 CRUD、加权榜离线复算、进阶突破名次、真实 2×2 并发赛事和重启恢复。原赛事测试仍覆盖取消和超时回收。
- 发行大厅脚本与场景和源码逐字节一致。
- 保护目录开工与收尾清单均为 3913 个文件，其中 Core 3909 个、模板 4 个。新增、删除、哈希变化均为 0。
- 对比开工进程快照，测试新建的 Ninefold 与 crashpad 子进程残留为 0。原有可见桌面进程均保留，测试全程没有启动可见窗口。

完整后端回归命令：

```sh
env -u DISPLAY -u WAYLAND_DISPLAY -u NIRI_SOCKET -u SL2_NATIVE_HUD_GUI_TEST -u SL2_PERSISTENT_GUI_TEST PYTHONPATH=backend .venv/bin/python -m pytest -vv -rfEs --durations=15 backend/tests -k 'not (test_strict_replay and wayland)'
```
