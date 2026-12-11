# Phase A 算法注册表与对战观众 HUD

## 实施

- `AlgorithmRegistry` 自动发现 `agents/bots/` 中导出 `ALGORITHMS` 的模块。只读 `GET /api/algorithms` 提供名称、家族、阵营色、版本、类型、来源及默认参数。单局、锦标赛和大厅选择器共用注册信息，原 `heuristic`、`llm` 请求继续有效。
- 内置均衡启发式 `heuristic`（`#34d399`）、狂战速攻流 `aggro_rush`（`#f97316`）、铁壁防反流 `iron_guard`（`#38bdf8`）及确定性随机基线 `seeded_random`（`#94a3b8`）。随机基线用运行种子与决策序号选择合法动作。决策依据使用可选 JSONL 字段，候选以稳定句柄记录，Protocol 0.4 与 JSONL schema 版本沿用原值。
- 底栏显示中文决策日志、完整构筑统计及可滚动的中文胶囊列表，Token 列仅在 LLM 模式显示。右栏显示选手状态、快捷控制、同种子爬塔榜及最近一次 Top-3 评分或 LLM 思考。榜单复用赛事排序，合并历史单局与赛事成绩，随当前楼层、Boss 数和 HP 更新。回放以实时条目替代原选手的成绩，截取展示榜单时优先保留同场对手。
- HUD 使用 .NET 9 托管代码、包内三套 `zhs` 字体和深蓝灰圆角卡片。分屏游戏区 `(0, 0, 1472, 828)`、右栏 `(1472, 0, 448, 1080)`、底栏 `(0, 828, 1472, 252)` 通过原嵌入几何相接，底部保留 32 px 字幕安全区。F8 在同一次布局更新中切换到 `(0, 0, 1920, 1080)` 并隐藏侧栏和底栏。
- 中断续接保留已有实现，补正日志行留白与 Token 列宽。使用包内字体及相同容器结构进行 headless 尺寸测量，五行日志卡最小高度由 214 px 降至 202 px，容纳于扣除上下留白后的 210 px 内；LLM Token 表头与数据列统一为 55 px。

## HUD 载荷样例

下例为构造样例，展示算法选手的 `hud.push.payload`。

```json
{
  "runMeta": {
    "agent": "狂战速攻流", "color": "#f97316", "isLlm": false,
    "character": "IRONCLAD", "ascension": 0, "seed": "FLOWTEST",
    "paused": false, "speed": 1.0
  },
  "controlMode": "ai",
  "callLogs": [
    {"actionSeq": 6, "action": "打出【打击】→ 绿史莱姆", "latencyMs": 4, "status": "完成", "isLlm": false}
  ],
  "build": {
    "deckCount": 5, "attack": 4, "skill": 0, "power": 1, "status_curse": 0,
    "upgradedCount": 0, "relicCount": 1, "potionCount": 1, "potionSlots": 3, "gold": 44,
    "relics": ["燃烧之血"], "newRelicIndices": [0], "potions": ["火焰药水"],
    "deck": [
      {"name": "打击", "type": "attack", "count": 4, "upgraded": false},
      {"name": "黑暗之拥", "type": "power", "count": 1, "upgraded": false}
    ]
  },
  "leaderboard": [
    {"rank": 1, "agent": "铁壁防反流", "algorithmId": "iron_guard", "algorithmName": "铁壁防反流", "color": "#38bdf8", "floor": 3, "bosses": 0, "hp": 60, "status": "stopped", "isCurrent": false, "deltaFloor": 1, "statusLabel": "+1 层"},
    {"rank": 2, "agent": "狂战速攻流", "algorithmId": "aggro_rush", "algorithmName": "狂战速攻流", "color": "#f97316", "floor": 2, "bosses": 0, "hp": 76, "status": "running", "isCurrent": true, "deltaFloor": 0, "statusLabel": "当前"}
  ],
  "summary": {
    "floor": 2, "room": "战斗", "hp": 76, "maxHp": 80, "steps": 6,
    "decision": "评估 5 个动作",
    "topCandidates": [
      {"action": "打出【黑暗之拥】", "score": 18.4},
      {"action": "打出【防御】", "score": 11.2},
      {"action": "打出【打击】→ 绿史莱姆", "score": 6.5}
    ]
  }
}
```

## 验证

- `NuGetAudit=false make -C ninefold sim` 成功，0 警告、0 错误。生成的 DLL 与发行目录副本逐字节一致。
- `make -C ninefold test` 通过 headless 战斗、奖励、选牌、地图推进与退出回归。
- 最后一次日志卡样式修正后，重新执行上述构建与 `make test`，并运行算法注册表/HUD 载荷针对性回归：**10 passed**。最终 DLL SHA-256：`c9f14a187278e526f2edf349e1de00f09975239526d01de223f3a1f8b6d275a8`。发行 DLL、两份场景、大厅脚本及 mod 清单均与源产物一致。
- `ruff check backend`、`ruff format --check backend` 通过，43 个文件格式符合要求。
- 后端完整回归：**76 passed、3 skipped、2 deselected**，耗时 377.42 秒。使用 Python 3.12.13，命令为 `PYTHONPATH=backend .venv/bin/python -m pytest -vv -rfEs --durations=15 backend/tests -k 'not (test_strict_replay and wayland)'`；启动前清除 `SL2_NATIVE_HUD_GUI_TEST`、`SL2_PERSISTENT_GUI_TEST`、`DISPLAY`、`WAYLAND_DISPLAY`。两个真实 Wayland 回放用例被排除，三个依赖可见 GUI 的用例跳过；离线模拟窗口适配器的单测照常运行。唯一 Python 警告为 Starlette TestClient 对既有 httpx 依赖的弃用提示。
- 新增的自动发现、四算法确定性与合法动作、只读算法接口、中文日志、完整构筑和实时同种子榜单测试全部通过；真实 headless 宿主也接受包含 25 个牌组条目和 32 个榜单条目的 HUD 载荷，并验证展示字段不影响规则摘要。
- 大厅脚本使用发行二进制执行 `--headless --script res://mods/ninefold.sim/arena_lobby.gd --check-only --quit`，退出码为 0。该模式下 Sentry 输出 SceneTree 不可用日志。
- 前次留下的 headless 验收记录确认：旧版轨迹 `1c8480310f244f0986c8cd3355fb64b4.jsonl` 严格回放 12 步，终局 canonical SHA-256 为 `7aa2c642c2088ae43dc5847b3e781ba1064cb65980c1545839ecf56501773b9b`，与原记录一致。此次完整回归再次通过 headless 严格回放，以及无效展示候选不会放宽实际动作校验的离线测试。
- 实测平台为 Linux、Python 3.12.13 与 .NET 9。对战区几何、F8 和字体路径作了源码核对。屏幕呈现和 Windows 运行未实测。

### FLOWTEST 实跑对比

2026-12-07 续接时重新实跑，两局均使用铁甲战士、进阶 0、`FLOWTEST`、`start_room_mode="Monster"` 和 12 步停止条件，全程 `headless=True`。两局终态均为 `stopped / abandoned`。此前从默认起始房间运行的对比见 `/tmp/sl2-phase-a-flow.log`，本表为此次明确指定 Monster 的结果。

| 算法 | 第 1 步 | 决策数 | 楼层 | Boss | 停止时 HP |
| --- | --- | ---: | ---: | ---: | ---: |
| 狂战速攻流 | 打出【打击】→ 方柱构装体 | 12 | 1 | 0 | 66 |
| 铁壁防反流 | 打出【防御】 | 12 | 1 | 0 | 80 |

逐条比对了两局的实时决策回调和 JSONL 候选字段，动作句柄与评分一致，两种策略的动作序列及终态哈希不同。防反流新轨迹再严格回放 12 步，终态哈希保持 `c0cfa9d9e2576e653b172df47b32913a74677d99364d893f5e174f53d7c3c6dc`，各运行沙盒退出后均已回收。

完整回归日志：`/tmp/sl2-phase-a-recovery-pytest.log`；实跑与回放日志：`/tmp/sl2-phase-a-recovery-flow.log`，轨迹目录：`/tmp/sl2-phase-a-recovery-flow-64syldm5/`。

## 保护目录与进程收尾

续接开始和最终收尾均与前次开工基线 `/tmp/sl2-phase-a-sha256-19prcndv.json` 逐文件比对：**新增、删除、内容变动均为 0**。下面的聚合摘要采用相对路径到文件 SHA-256 的映射，按键排序并以紧凑 JSON 编码后再计算 SHA-256。

| 只读目录 | 文件数 | 开工与收尾一致的聚合 SHA-256 |
| --- | ---: | --- |
| `ninefold/src/Core/` | 3,909 | `e360623416a047e52704f23fb2fb5cd031cd8487de5c09a221f712343c7ba5ed` |
| `data/userdata.template/` | 4 | `bde51d457e3f105285eb19e8df3b7a871f78e1c3ef6f5a36caa45a91354c542d` |

本次续接启动的 pytest、FLOWTEST、make test、GDScript 检查及其引擎子进程均已退出，测试新增残留为 **0**。接手前已存在、始于 15:46 的桌面实例保留：Python PID `2450727`、引擎 PID `2450964`、其 crashpad helper PID `2451656`；因此不宣称系统范围进程总数为零，也没有为清理测试而关闭既有桌面。本轮未启动可见窗口、未操作桌面输入或切换工作区。

当前工作区及源码子目录不含 Git 元数据，无法取得历史 Git diff。续接先核查已有源文件与测试记录，保留前次完成的 Python、赛事和大厅实现；续接新增修改仅为日志卡样式修正、发行 DLL 同步及本报告。最终新增源码差异已与续接前副本核对。

最终构建日志：`/tmp/sl2-phase-a-recovery-final-build.log`；headless 流程回归日志：`/tmp/sl2-phase-a-recovery-final-make-test.log`；针对性回归日志：`/tmp/sl2-phase-a-recovery-final-targeted.log`。
