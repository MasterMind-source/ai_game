# Batch 2 技术修复报告

日期为 2026 年 12 月 7 日。依据 `codex/full_project_review_report.md` 与 Batch 1 基线执行。范围覆盖 P1-05 至 P1-08、P2-05、P2-07 至 P2-16 中本批指定部分。未实施 P2-04 策略升级、P2-06 实时 LLM 修复或 P1-09 Windows 实机验收。

## 修改清单

| 编号 | 修改 |
| --- | --- |
| P1-05 | 新增 `backend/sl2_arena/results.py` 统一计算竞技样本、人工接管、回放和运营异常资格。`mode=replay`、非严格记录及 timeout/aborted/failed 不进入胜率及高光样本。显式 `replayable=false` 保持不可回放。允许接管只保留为能力字段，不代表已经接管。分析、历史 API、同种子汇总、回放来源和大厅按钮采用同一资格。 |
| P1-06 / P2-07 | `RunHistory`、种子池/预设目录和赛事索引按文件及记录隔离解析错误并记录警告。赛事报告和子时间线逐件验证，损坏或缺失的子时间线从匹配的完整 JSONL 重建，失败时保留可诊断终态。单局与赛事恢复优先采用已写入的终局状态。原子 JSON 替换后同步父目录。 |
| P2-09 | 取消先持久化 `cancelling` 意图，再置后台事件。持久化失败会恢复内存状态且不触发取消事件。赛事结束及恢复路径对报告、时间线输出路径执行保护目录检查。分析导出名增加 UUID 后缀。 |
| P1-07 / P2-11 | 赛事实时 WS 快照改发压缩后的参赛摘要，不传完整终局构筑；提供单场 REST 详情端点。比赛行和排序行均保留大厅所需字段。高频楼层快照取消重复全表 fsync，赛事摘要推送限频。新增最大 512 局矩阵消息预算测试。 |
| P1-08 / P2-05 | 算法插件在隔离命名空间中加载和验证，成功后整体替换注册表，失败保持原快照。注册时及实例创建时验证 `Agent` 返回契约、未知参数和已声明参数类型。对局和赛事固定启动时注册表快照。元数据保存算法版本、实现内容 SHA-256 和有效参数。 |
| P2-08 / P2-10 | 同种子观战榜过滤到相同 seed、character、ascension，并排除回放、接管及运营异常局。赛事进行中和结算均使用相同排名重算路径。保留既有 `sl2-same-seed-v1` 和矩阵 v2 报告复算。分析区分逐决策均耗时与整局墙钟均耗时，缺失值保持 null。 |
| P2-16 | 赛事角色、起始幕及房间参数按当前宿主能力规范化和前置拒绝未知值。分析 GET/POST 使用 Pydantic 类型模型，非法 ascension 和未知种子池返回 422。导出支持绑定统计快照，并从该快照生成 JSON/CSV。 |
| P2-12 | REST 快照、WebSocket 运行/赛事事件和单场详情携带单调 revision。大厅按 revision 拒绝陈旧覆盖，统计请求按代次丢弃过期响应，导出绑定当前统计快照。断线清除服务可达状态，`run_finished` 包含 seed。赛事大厅列表取摘要，选中比赛后按需请求详情。 |
| P2-13 | HUD 将动作记录区分已提交、待选、完成、取消和失败，步数依据实际提交序号。终局使用最后可靠构筑快照，长牌组优先裁剪详情并设置 `detailsTruncated`，核心状态、比分与控制字段保留在 63 KiB 预算内。 |
| P2-14 | 嵌入切换热键调用与常驻模式相同的 `HotkeyMatches` 冲突检查，并避开文本焦点。移除粘滞 `_panelFocused` 标志，面板焦点依据按钮状态和当前 GUI 焦点判断。 |
| P2-15 | 本地化逐张表加载和降级。优先使用宿主已渲染名称，为非 Skip 的 `card_alternative` 传递标题，大厅房间类型显示本地化名称。 |
| 发行同步 | 执行 `NuGetAudit=false make -C ninefold sim`，同步 Mod DLL、清单、大厅场景与脚本。 |

## 自动化覆盖

新增回归覆盖统计资格和人工接管识别、未知筛选与并发导出、同种子角色/进阶配对、算法隔离刷新失败回滚及运行中实例隔离、未知参数/工厂返回校验、长名称牌组下 HUD 保底帧、512 局 WS 大小预算、坏 JSON 和子时间线降级、JSONL 完整终局恢复、取消持久化失败，以及赛事宿主参数规范化。

512 局测试按测试生成的最大摘要矩阵断言单条 UTF-8 WS 消息小于 512 KiB，且不包含 `masterDeck`。单场详情端点仍返回完整终局构筑。原有报告和旧排名规则另由历史兼容测试复算。

## 验证结果

所有构建、Godot 检查和 pytest 均清除 `DISPLAY`、`WAYLAND_DISPLAY`、`NIRI_SOCKET`、`SL2_NATIVE_HUD_GUI_TEST`、`SL2_PERSISTENT_GUI_TEST`。未启动可见 GUI 窗口。

| 检查 | 结果 |
| --- | --- |
| `NuGetAudit=false make -C ninefold sim` | 通过，0 警告、0 错误。 |
| `make -C ninefold test` | 通过，完成原生 Headless 战斗、奖励、地图及退出流程。 |
| 发行版 Godot `--headless --script res://mods/ninefold.sim/arena_lobby.gd --check-only --quit` | 退出码 0。日志另有 Sentry 初始化诊断 `SceneTree is unavailable`，引擎随后正常释放。 |
| `ruff check backend` | 通过。 |
| `ruff format --check backend` | 通过，50 个文件符合格式。 |
| `pytest -q backend/tests -k 'not (test_strict_replay and wayland)'` | 105 通过、3 跳过、2 按表达式排除，耗时 512.67 秒。1 条既有 Starlette/httpx 弃用警告。 |
| 收尾针对性回归 | 最后 revision 变更后，赛事、算法、统计测试再次通过，37 通过。 |
| 发行副本一致性 | DLL、`ninefold.sim.json`、`arena_shell.tscn`、`arena_lobby.tscn`、`arena_lobby.gd` 均与源码逐字节一致。 |

回归日志位于 `/tmp/sl2-batch2-build.log`、`/tmp/sl2-batch2-make-test.log`、`/tmp/sl2-batch2-check-only.log`、`/tmp/sl2-batch2-pytest.log` 和 `/tmp/sl2-batch2-final-targeted.log`。

## 只读目录 SHA-256 核验

Batch 1 保存的逐文件清单位于 `/tmp/sl2-batch1.ijipxz/`。逐条路径及文件摘要清单与 Batch 1 收尾清单逐字节相同。下列聚合值由路径字节序排序后的逐文件 SHA-256 清单计算。

| 目录 | 文件数 | Batch 1 开工/收尾基线 | Batch 2 收尾 | 逐文件变化 |
| --- | ---: | --- | --- | ---: |
| `ninefold/src/Core/` | 3,909 | `5713fc19bef0b54deda75e958bf844c44c615f086a61d5b718348d2129c7dce4` | `5713fc19bef0b54deda75e958bf844c44c615f086a61d5b718348d2129c7dce4` | 0 |
| `data/userdata.template/` | 4 | `8954c7feaa679d43fdd17b4a77c60bd1c70e14939a4821942eddc8b53e97e5ab` | `8954c7feaa679d43fdd17b4a77c60bd1c70e14939a4821942eddc8b53e97e5ab` | 0 |

本轮最初使用的自定义聚合编码与 Batch 1 的清单算法不同，之后改用 Batch 1 保存的逐文件清单复核，开工与收尾摘要一致。

## 进程与范围说明

收尾进程检查未发现 `ninefold`、Godot、pytest、Uvicorn 或 `sl2_arena.desktop` 残留，测试端口 18775 未监听。Headless 检查使用临时 XDG 数据目录。

项目目录没有 Git 元数据，无法提供 Git diff 或 Git 工作树状态。本报告以 Batch 1 的 `/tmp/sl2-batch1.ijipxz/pre-change.tar` 和受保护目录逐文件清单为现场基线。纯托管 .NET 9 Mod 构建通过，改动范围未涉及 `ninefold/src/Core/` 与 `data/userdata.template/`。静态检索未发现 Mod 的 P/Invoke 或 OS 字体路径。
