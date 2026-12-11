# 第二轮评审技术收口报告

## 收口范围

本轮按 V2-P1-02、V2-P2-02、V2-P2-03、V2-P2-04、V2-P2-06、V2-P3-01 收口。未实施算法制作、实时 LLM 功能及 Windows 实机 P1-09 验收。

当前目录不是 Git 工作树，无法取得 `git status` / `git diff`；本报告按现场源码、测试、运行结果和发行文件比对记录。本轮保留已有实现，只补上 QA 客户端因宿主强制代次校验而漏传 `runId` 的调用。

## 修改与核对

### V2-P1-02：局级 RPC 强制 runId

- 宿主 `SimHost.MatchesRun` 要求活动局存在且请求中的 `runId` 完全匹配；`run.reset`、`ui.view` 在活动局期间按 runId 校验，空局菜单操作按 `startEpoch` 校验。`speed.set`、`action.status`、`run.abandon` 使用局级匹配检查。
- `backend/sl2_arena/rpc/client.py` 中合法调用携带 runId，菜单级 reset/view 携带 startEpoch。
- 修复 `ninefold/tools/qa/protocol_0_4.py`：保存当前局 ID，并在 `action.status`、速度探针及 `run.abandon` 合法调用中传递它。
- `backend/tests/test_integration.py` 覆盖活动局中四条局级命令省略、null、空串、旧 runId 均返回 `ERR_STALE_RUN`，同时覆盖菜单 startEpoch reset 和合法 speed/reset。

### V2-P2-02：同数据目录单写者锁

- `backend/sl2_arena/server/writer_lock.py` 提供规范化 trace_dir 的跨进程锁：Linux 使用 `flock`，Windows 使用 `msvcrt.locking`。
- 桌面入口与独立 `server/__main__.py` 都在启动可写服务前获取该目录锁；不同临时目录仍可并行。
- `backend/tests/test_analytics.py` 使用独立进程验证同目录（含规范化后的别名路径）互斥、不同目录可同时获取。

### V2-P2-03：v3 决策速度评分

- `backend/sl2_arena/tournament/ranking.py` 为 v3 使用 `DECISION_SPEED_REFERENCE_MS = 1000.0`，与 `avg_decision_ms` 的单步口径一致。
- 30 ms 与 100 ms 在 100 点速度权重下相差 7 分；`sl2-tournament-v2` 仍按旧整局 `elapsed_ms` 与原超时分母复算，`sl2-same-seed-v1` 路径保持原规则。
- `backend/tests/test_tournament.py` 覆盖典型延迟分差和旧 v2 报告得分兼容。

### V2-P2-04：分析统计按实现与参数分层

- `backend/sl2_arena/analytics/__init__.py` 的 `_effective` 提取持久化 `algorithm_version`、实现指纹、有效参数和历史算法名；缺失身份信息的历史记录使用 `legacy`。
- `algorithm_ladder` 按 `(algorithm_id, algorithm_version, algorithm_fingerprint, effective_params)` 分桶，历史展示名优先于当前注册表名称。
- `backend/tests/test_analytics.py` 覆盖同 ID 的不同指纹及不同参数分成独立行，并保留历史名称。

### V2-P2-06：轨迹存在性和边缘完整性

- `backend/sl2_arena/results.py` 检查轨迹为非空普通文件，首条记录是可校验的 `trace_header`，末条记录是状态有效的 `terminal`。
- 头尾检查缓存按 `(path, mtime_ns, size)` 失效；历史 API 和赛事摘要通过共同资格函数获得 `replayable` 状态。
- `backend/tests/test_analytics.py` 覆盖有效轨迹、头部损坏、删除轨迹后 `replayable=False`。

### V2-P3-01：大厅 foreground_ready 门禁

- `ninefold/src/mods/ninefold.sim/arena_lobby.gd` 轮询 `/api/health` 并记录 `foreground_ready`、`foreground_state`、`foreground_error`；未 ready 或仍在结算时禁用前台开局/回放按钮，并显示重置、故障或不可用原因。
- 即使对局记录已经 `completed`，在宿主返回 ready 前 `_settling` 门禁仍保持；ready 后清除门禁及提示。
- `backend/tests/fixtures/arena_lobby_foreground.gd` 与 `backend/tests/test_desktop.py` 覆盖 ready、resetting、faulted 和恢复 ready 的按钮与原因显示。

## 验证结果

所有构建、Godot 检查、pytest 与发行宿主测试调用前均清除了 `DISPLAY`、`WAYLAND_DISPLAY`、`NIRI_SOCKET`、`SL2_NATIVE_HUD_GUI_TEST`、`SL2_PERSISTENT_GUI_TEST`。

- `NuGetAudit=false make -C ninefold sim`：成功；.NET 9 Release 构建 0 warnings、0 errors。构建后同步 DLL、JSON、场景与大厅脚本到 `ninefold/dist/ninefold/mods/ninefold.sim/`。
- `make -C ninefold test`：成功；发行目录 headless 宿主流程通过。
- 发行 Godot 脚本检查：`./ninefold --headless --main-pack "$PWD/ninefold.npk" --script res://mods/ninefold.sim/arena_lobby.gd --check-only --quit`，退出码 0。Godot 输出 Sentry engine lifecycle 初始化诊断，但不影响退出结果。
- `ruff check backend`：通过。
- `ruff format --check backend`：通过，51 files already formatted。
- 完整无头 pytest：`backend/tests -k 'not (test_strict_replay and wayland)'`，118 passed、3 skipped、2 deselected。测试中出现一条 Starlette/httpx 弃用警告。
- `test_remaining_host_contract_gates` 与清理后 settlement 单项均在修正合法 QA 请求后通过；收口后的完整 pytest 再次通过。
- 发行副本逐字节比对通过：`ninefold.sim.dll`、`ninefold.sim.json`、`arena_shell.tscn`、`arena_lobby.tscn`、`arena_lobby.gd` 均与源文件一致。DLL SHA-256：`d00fbc8a0cf7905de16f4c93e24bbe94a28af12fb49a03d2fc475abc494f75ad`。
- 保持纯托管 .NET 9 C# 构建；现有 `ninefold.npk` 与资源目录中的 `zhs` 本地化及字体资源未改动。

## 只读目录 SHA-256 核验

开工前和收尾后分别对 `ninefold/src/Core/` 与 `data/userdata.template/` 的全部文件计算 SHA-256，并逐项比较完整清单：

- `ninefold/src/Core/`：3909 个文件，前后无差异。
- `data/userdata.template/`：4 个文件，前后无差异。
- 合并清单共 3913 项；开工与收尾清单完全相同，清单 SHA-256 均为 `e80c5d69273a505563f78d2478219663579a7edffddb4e68ab4a8c66af8ddddd`。

## 留待后续

本轮未做算法制作、实时 LLM 功能和 Windows 实机 P1-09 验收。该平台验收应继续覆盖 Windows 子进程树回收与锁实现行为。
