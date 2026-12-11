# Act 2 Ancient 与决策日志修复报告

日期：2026-12-08

## 实现

- Act 2/3 未访问起点时，将 `StartingMapPoint` 作为唯一可达点；选择起点走原生 `EnterMapCoord`，进入 Ancient Event 并保留原生回血、祝福选择和地图子节点。既有 `ObserveMap` 已包含起点与子节点，无需改动。
- 事件选项提交后不再等待事件内部任务结束。Ancient 选项可打开卡牌选择或奖励界面，RPC 现在能及时交还选择控制权，避免事件与选择动作互相等待。
- 决策日志保留最近 80 条，最新项显示在上方。日志行置于独立纵向滚动区，列标题固定。达到 63 KiB 附近时，推送历史依次缩减至 40、20、10、5 条，再按既有规则裁剪其余字段。

## 验证

- `NuGetAudit=false make -C ninefold sim` 构建成功，0 warnings、0 errors。源码与 dist 中的 DLL 及四个配套文件逐项字节一致。
- `make -C ninefold test` 通过。Godot headless `--check-only --quit` 返回 0。检查日志有 Sentry 的 SceneTree 生命周期诊断，但不影响退出状态。
- Act 2 Ancient 回归及 HUD 80 条与 63 KiB 裁剪的定向测试 **4 passed**；全量测试包含 Act 10 原生事件/选择流程，结果为 **173 passed、3 skipped、2 deselected**（506.17 秒）。Ruff 检查通过，55 个文件格式检查通过。Python 环境为 3.12.13；pytest 有一条既有 FastAPI/Starlette 依赖弃用警告。
- `ninefold/src/Core/` 的 3,909 个文件及 `data/userdata.template/` 的 4 个文件前后 SHA-256 清单一致。汇总 SHA-256 分别为 `5713fc19bef0b54deda75e958bf844c44c615f086a61d5b718348d2129c7dce4` 和 `8954c7feaa679d43fdd17b4a77c60bd1c70e14939a4821942eddc8b53e97e5ab`。
- 最终进程检查未发现残留的 ninefold、Godot 或 pytest 进程。所有构建、Godot 和 pytest 命令均清除了指定 GUI 环境变量。

续接复核：工作区没有 Git 元数据，无法提供 `git diff`；已保留并检查现有实现，没有重复修改业务代码。本轮重新运行上述全部验收，未启动可见 GUI；滚轮与滚动条交互按实现核对，未做可见窗口实测。全量日志：`/tmp/sl2-final-recovery-pytest.log`；保护目录的续接前后清单：`/tmp/sl2-final-recovery-{core,userdata}-{before,after}.sha256`，并与原始清单逐字节一致。
