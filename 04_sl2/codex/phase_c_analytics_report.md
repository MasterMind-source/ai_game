# Phase C 验收记录

## 实施摘要

- 新增本地历史与锦标赛战报聚合服务，按 `run_id` 合并结果，并用算法注册表补充名称、家族与阵营色。
- 提供角色、进阶、种子池、来源和人工接管筛选，生成总览、算法天梯、种子难度榜及去重高光。
- 增加 JSON/CSV 直接响应与原子落盘导出，接口返回路径、记录数和字节数。
- 原生大厅统计页签加入筛选、KPI、榜单、高光详情、回放和导出入口。
- 单局记录会在实际执行 `takeover.enter` 时持久化 `takeover_used`。旧记录无法证明人工是否接管，因此保留其“允许接管”信息，但不把它误算为已发生接管。

## 口径

- 有效局指已结束且记录了正楼层的局，包括 completed、stopped、failed、aborted 等已终局状态。排除仍在运行或排队的记录。
- 胜利按终局 `outcome == victory` 计算。
- 第一幕推进率按到达楼层 18 或击败至少 1 个 Boss 计算；第二幕按楼层 34 或至少 2 个 Boss；第三幕按楼层 51、至少 3 个 Boss 或通关计算。
- 平均决策耗时使用 `elapsed_ms / decisions`。单局记录没有这些字段时不纳入平均值。
- 种子榜按楼层跨度降序，跨度为同一种子最高楼层减最低楼层。
- 残血险胜阈值为通关时剩余 HP 不超过 5。

## 统计与高光样例

以下为自动化测试构造的示例数据，不代表用户本机的实际对局档案。

```json
{
  "overview": {
    "total_runs": 3,
    "algorithms": 1,
    "seeds": 2,
    "wins": 1,
    "max_floor": 42
  },
  "algorithm_ladder": [
    {
      "algorithm_id": "heuristic",
      "display_name": "均衡启发式",
      "runs": 3,
      "win_rate": 0.3333,
      "avg_floor": 24.33,
      "max_floor": 42
    }
  ],
  "seed_difficulty": [
    {
      "seed": "FLOWTEST",
      "runs": 2,
      "floor_spread": 30,
      "best_algorithm": "均衡启发式"
    }
  ],
  "highlights": [
    {
      "tag": "victory",
      "title": "通关胜利",
      "seed": "FLOWTEST",
      "floor": 42
    },
    {
      "tag": "max_seed_spread",
      "title": "种子分差冠军",
      "reason": "同种子最高与最低楼层相差 30 层"
    }
  ]
}
```

## 验收结果

- `NuGetAudit=false make -C ninefold sim`：通过，0 警告、0 错误。
- 发行目录 `arena_lobby.gd` 与源文件 SHA-256 一致：`6d653cce8c452cd1aefc670ce6432bbc9823a0594dc26af99704cebc661cb54f`。
- Godot `--headless --check-only`：退出码 0。最终大厅调整后重新构建并检查通过。引擎输出 Sentry 生命周期跟踪初始化提示，因为脚本检查时没有 SceneTree。
- 新增 analytics 测试：2 项通过，最后一次后端元数据与大厅反馈调整后重跑仍通过。
- `ruff check backend`：通过。`ruff format --check backend`：48 个文件均已格式化。
- 完整后端无头回归：82 passed、3 skipped、2 deselected，1 条 Starlette/httpx 弃用提示，耗时 398.84 秒。Wayland GUI 用例由清除的 GUI 测试变量自动跳过，另用 `-k not wayland` 排除需真实 Wayland 的参数化用例。
- `ninefold/src/Core/` 与 `data/userdata.template/` 全部 3,913 个文件 SHA-256 与开工基线一致。
- 测试完成后未发现本轮 pytest 或 Ninefold 子进程残留。系统中有一个运行约 3 小时的可见 Ninefold 桌面进程，确认与本轮测试无关并保持运行。

## 运行纪律

所有本轮运行均清除了 `DISPLAY`、`WAYLAND_DISPLAY`、`NIRI_SOCKET`、`SL2_NATIVE_HUD_GUI_TEST` 和 `SL2_PERSISTENT_GUI_TEST`。构建、语法检查和测试引擎使用无头模式。没有调用桌面控制命令，也没有关闭既有桌面进程。
