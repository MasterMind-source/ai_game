# Batch 1 技术修复验收报告

日期为 2026 年 12 月 7 日。范围为 P1-01 至 P1-04、P2-01 至 P2-03。P2-04 算法博弈、P2-06 实时 LLM 和 P1-09 Windows 实机验收留在后续批次。

## 修改清单

| 编号 | 修改与行为 |
| --- | --- |
| P1-01 | `SimHost.cs` 用单调时钟限制回大厅过程为 15 秒，超时或回收异常进入 `reset_failed` 并在 `info` 暴露 `resetError`。`runner.py` 先写比赛终局、时间线和历史，再执行有界 reset。宿主通过独立回调更新健康状态。`server/manager.py` 在健康端点返回 `host_generation`、`foreground_state`、`foreground_error`，隔离故障代次并对新前台开局返回 409。`desktop.py` 检查进程退出和 RPC 响应，回收故障进程及沙箱，按 0.25 / 0.5 / 1 秒延迟最多重试 3 次。持续运行 60 秒后恢复重试额度。重启沿用同一 Arena 服务与持久化记录。 |
| P1-02 | `runner.py` 将取消检查接入前台、后台和赛事的启动、RPC 读等待、暂停、策略执行、动作轮询和结算。赛事共享取消事件，每个赛事槽位有单调截止时间。服务关闭时单局和赛事各用 5 秒作为一组线程的共享 `join` 预算，子进程在取消或截止后强制回收。阻塞策略调用由守护线程执行，运行线程可以及时退出。 |
| P1-03 | `SimRpc.cs` 为每个主线程队列项保存截止和取消标记，无截止字段的旧请求使用 30 秒默认值。新 Python 请求发送可选 `rpcDeadlineUnixMs`，主线程派发前丢弃超时或已取消请求，并检查带截止字段的请求是否已断开。传输字段在派发前剥离，保持 `submit` 载荷幂等。`run.reset`、`run.abandon`、`speed.set`、`action.status` 和 `ui.view` 可带 `runId`，旧局请求返回 `ERR_STALE_RUN`。`start` 可带 `info.startEpoch` 防止跨 reset 重试。 |
| P1-04 | `SimProtocol.cs` 等待动作关联过渡 Task 终结。`runner.py` 跟踪父动作，在子动作结算后查询父动作终态，将 `parent_settlement` 加到子动作的 settlement，主动停止仍待选的对局时记录到 terminal。父动作失败会进入运行结果。原有 decision/settlement 配对和轨迹版本保持兼容，`ReplayAgent` 在字段存在时核对父序号和终态。 |
| P2-01 | `rpc/launcher.py` 在 Linux 上为宿主创建独立进程组，按 TERM/KILL 回收组内宿主与辅助进程。READY 等待支持停止事件。`desktop.py` 在附接前验证 READY 与 RPC 的 PID、launchId、端口、Protocol 0.4，以及实际 `userDataDir` 与沙箱路径。首次只读 `info` 超时可重试一次，每次桌面探测最多 2 秒。 |
| P2-02 | `SimProtocol.cs` 在提交、取消、失败、丢局或终局清理时解绑执行闭包、GameAction、Task、关联过渡列表和选择令牌。账本继续保存用于幂等匹配及响应的请求数据和状态。 |
| P2-03 | `runner.py` 统一异常到运行状态的映射，超时在历史、轨迹和时间线均为 `timeout`。`rpc/config.py` 和 `trace/__init__.py` 复用启动用的资源包选择规则，轨迹头可选保存 `pack_name` 和 SHA-256 `pack_hash`。 |

本轮首次完整协议回归在原生败局复现 `RunManager.OnEnded_Patch1` 抛出 `BadImageFormatException`。修复将终局快照移到原生胜、负调用处收集，保留 `OnEnded` 的实际游戏结算逻辑。复现栈及修复后的原生败局验证分别记录于 `/tmp/sl2-batch1.ijipxz/old-host/defeat.log` 和 `/tmp/sl2-batch1.ijipxz/final-defeat.log`。A10 双 Boss 的胜、负路径也通过集成验证。

## 无头验证

本轮测试、构建和脚本校验均通过以下环境前缀执行。pytest 使用项目现有 `.venv/bin/pytest`。

```sh
env -u DISPLAY -u WAYLAND_DISPLAY -u NIRI_SOCKET \
    -u SL2_NATIVE_HUD_GUI_TEST -u SL2_PERSISTENT_GUI_TEST <command>
```

| 命令（省略共同前缀） | 结果 |
| --- | --- |
| `NuGetAudit=false make -C ninefold sim` | 成功，0 警告、0 错误。 |
| `make -C ninefold test` | 成功，完成原生战斗、奖励、地图与退出流程。 |
| `ruff check backend` | 通过。 |
| `ruff format --check backend` | 通过，49 个文件符合格式。 |
| 下方 pytest 完整门禁 | 70 通过，3 跳过，2 项按 `not wayland` 排除。另有 1 条 Starlette/httpx 弃用警告。 |

```sh
env -u DISPLAY -u WAYLAND_DISPLAY -u NIRI_SOCKET \
    -u SL2_NATIVE_HUD_GUI_TEST -u SL2_PERSISTENT_GUI_TEST \
.venv/bin/pytest -q -vv --tb=short \
    backend/tests/test_unit.py backend/tests/test_desktop.py \
    backend/tests/test_tournament.py backend/tests/test_batch1_lifecycle.py \
    backend/tests/test_integration.py backend/tests/test_ui_pivot.py -k 'not wayland'
```

实际验收另用 `/tmp/sl2-batch1.ijipxz/` 下的 `capture_ninefold_logs` pytest 插件在沙箱删除前保存宿主日志。第一次完整门禁中，倍速测试首次 READY 后的 `info` 发生超时，记录于 `pytest-acceptance.log`。给只读握手增加一次有界重试后，该用例定向复验及完整门禁均通过。

新增和补强的验证覆盖正常终局及原始异常与 reset 故障并存、故障代隔离、进程崩溃后的重新附接、READY 目录身份错误和重试上限、单局和赛事取消与进程回收、真实无头 RPC 队列超时、跨局校验与 15 秒宿主 reset 超时、真实父子选择终态和旧格式回放、父动作取消及注入失败、超时轨迹与包指纹。RPC 排队和 reset 的故障注入仅能在关闭严格协议且显式启用对应测试环境变量时调用。

## 只读目录与发行副本

从项目根对常规文件按路径字节序排序，为每个文件生成 SHA-256 记录，再对完整清单计算 SHA-256。开工清单和二进制备份位于 `/tmp/sl2-batch1.ijipxz/`。该工作区及两端项目目录没有 Git 元数据，本轮以该目录中的 `pre-change.tar` 作为生产代码和 Mod 发行副本的改前可恢复快照。可用 `tar -xOf /tmp/sl2-batch1.ijipxz/pre-change.tar <项目相对路径>` 提取单个文件的改前内容，按文件核对后恢复。

| 只读目录 | 文件数 | 开工摘要 | 收尾摘要 | 逐文件差异 |
| --- | ---: | --- | --- | ---: |
| `ninefold/src/Core/` | 3,909 | `5713fc19bef0b54deda75e958bf844c615f086a61d5b718348d2129c7dce4` | `5713fc19bef0b54deda75e958bf844c615f086a61d5b718348d2129c7dce4` | 0 |
| `data/userdata.template/` | 4 | `8954c7feaa679d43fdd17b4a77c60bd1c70e14939a4821942eddc8b53e97e5ab` | `8954c7feaa679d43fdd17b4a77c60bd1c70e14939a4821942eddc8b53e97e5ab` | 0 |

Release DLL、Mod 清单、两个场景及大厅脚本通过 `cmp` 与发行目录逐字节一致。两份 DLL 的 SHA-256 都是 `e598826e8be1f113d930501758df9bd7f6e09b2bef4588a27ee048efb1b5d459`。轨迹中的实际资源包为 `ninefold.npk`，SHA-256 为 `d55520ce9b854019bb77ba70536b9a883f9d17123ce79c1f3ee317dee67c9a34`。Mod 目标为 `net9.0`，静态检查未发现 P/Invoke 入口或 OS 字体路径。

## 进程残留与覆盖边界

测试结束后 `ps` 未发现 Ninefold 进程，`ss` 未发现 Ninefold 监听端口，也未发现测试端口 18775 仍在监听。READY 等待进程组取消测试确认辅助进程和宿主 PID 已退出，沙箱及 RPC 端口已回收。开工前已经存在的 `/tmp/sl2-arena-oiw6bhg_` 与 `/tmp/sl2-arena-zk43xes9` 仍存在，未清理。`make test` 本轮生成的 `/tmp/ninefold-test.47Go47`、`/tmp/ninefold-test.6LWLDt` 与 `/tmp/ninefold-test.pWDpyM` 也仍保留。清理这三个临时目录的操作被自动审批检查拒绝，因此未再尝试删除。另有更早时间创建的 `ninefold-test.*` 临时目录。

运行取消停止本局推进并释放其宿主。已进入不协作策略或已有模型请求的调用可以运行至自身返回或超时。真实 Wayland/GUI 与 Windows 实机未在本批运行，未做长局 RSS 采样。
