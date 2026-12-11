# Stage 2 · Phase S-PoC

日期：2026-12-09。Stage 2 实现及全部要求的无头验证完成。

## 交付

- `ninefold.sim/spire/` 集成 MIT HostSrc、15 个 DrawKnowledge hooks、最小 RunContext / EpisodeCounters / IntentTracker、PreviewCloneGuard 和窗口级 ActionMapper。参考本地 `spire-advisor` commit `66b1322b3075e1e424f16dd48362c735d384dc7e`，保留 MIT notice 与移植说明。
- 私有成员通过纯托管 .NET 9 构建工具生成 `obj/Release/spire-reference/sts2.dll`，仅作编译引用，配合 `IgnoresAccessChecksTo("sts2")`。已移除上游原生计时 profiler；无新增 P/Invoke。
- 原版 v0.114.0 的四份词表 JSON 原字节复制到 `data/spirenet/vocab/`，以 `vocab/*.json` 内嵌资源随 DLL 发布；英文基线从资源流加载。避免游戏将 loose JSON 误读为 mod manifest。
- `spire_bridge` 能力与每局启用独立：RunConfig、RPC start/reset、ProcessLauncher bootstrap 参数、单局与锦标赛配置均显式传递；默认关闭不安装 draw hooks、不创建 encoder、不编码帧。每局开始前创建追踪上下文，reset 清模板、本地化缓存和追踪器。
- `includeSpireFrame` 返回帧、兼容性元数据、legalCount、actionMap 与 unmapped 归因；补丁缺失明确报告 bit 11、签名与具体异常，拒绝开启。Python runner 在完整 observe/wait 后立即剥离帧，只保存私有侧信道；公开快照和普通 trace 无帧。
- 映射保留同一 ReadSnapshot 的模型与槽位，在 Decision.Seal 排序后产生行映射；覆盖战斗/目标、药水、结束回合、地图、奖励、商店、事件、休息、宝箱、跨幕与明确单选。复杂多选全部标记 unmapped；修正空候选截断边界和宝箱 Skip 语义。
- `backend/spire` 提供纯 Python / struct 帧解析，无 torch/numpy 依赖；未安装 PyTorch，未实现 SpireNetAgent、推理池或 Stage 3 虚拟选牌。

## 验证

所有 Godot、dotnet、make test、pytest 命令均以以下前缀清除显示及 GUI 测试变量：

```sh
env -u DISPLAY -u WAYLAND_DISPLAY -u NIRI_SOCKET -u SL2_NATIVE_HUD_GUI_TEST -u SL2_PERSISTENT_GUI_TEST
```

| 门禁 | 结果 |
| --- | --- |
| `NuGetAudit=false make -C ninefold sim` | 0 warnings、0 errors；CS8785 未被 NoWarn 屏蔽且设为 error。 |
| `make -C ninefold test` | 通过，战斗→奖励→地图→事件→退出完整流程。 |
| `arena_lobby.gd --headless --check-only --quit` | 退出码 0；引擎仍输出既有 Sentry SceneTree unavailable 诊断。 |
| `ruff check backend` / `ruff format --check backend` | 均通过，69 个 Python 文件格式符合要求。 |
| 全量 pytest（排除 Wayland strict replay） | 231 passed、3 skipped、2 deselected；退出码 0，耗时 711.95 秒。仅一条既有 Starlette/httpx 弃用警告。 |

Stage 2 专项 11 项在同一最终构建上全部通过，覆盖：15 个真实 Harmony 签名与 bit 11、关闭时零 hooks、相同行动序列开关 RNG/摘要一致、重复 observe、同进程 false→true→false 跨局重置、实际 Pandora's Box 惰性变换、未知 draw 顺序置换后帧逐字节稳定（去除协议指定易变头字段）、combat/reward/map/select/rest/shop/event/treasure 帧解析与映射、药水原生槽位 use/drop、复杂多选诊断、公开快照/public_view/trace 帧隔离。帧解析同时验证表校验和。

固定帧契约：`resetFlags=2843`（含 bit 11）、`tableCount=20`、`vocabHash=-2099757099`、`catalogHash=-1799481386`。

## 保护区与产物

- 工作区无 Git 元数据，已检查现有文件并保留有效未完成工作，无法生成 Git diff。
- Core 3,909 文件、userdata 模板 4 文件、`agents/base.py` 及两份原版 sts2.dll 共 3,916 项：续接前后清单一致；原始 Stage 2 基线 `/tmp/sl2-stage2.0ceNHJ/protected.sha256` 的 3,915 项也全部一致。发行 DLL 实际位于 `ninefold/dist/ninefold/data_sts2_linuxbsd_x86_64/sts2.dll`，项目不存在根层 `dist/ninefold/sts2.dll`。
- 原版 runtime/dist sts2.dll SHA-256：`3529ff1d3883f064c419047fac2439f13ea9e111fc6efec5a3808bafb49a94e6`。
- 最终 sim DLL SHA-256：`a6f342c223360b3f2318342feea9f7a0b857b74cb68a0e328ad5a31f90d123f2`；bin/dist 完全一致，manifest、场景、GDScript、notice 已同步。
- 最终保护清单 `/tmp/sl2-stage2-final-protected.json` 与续接清单的文件集合、逐文件 SHA-256 完全一致。测试退出后核查 `/proc`：无遗留 ninefold、ninefold.real、dotnet、pytest 进程；记录为 `/tmp/sl2-stage2-final-processes.json`。

证据：`/tmp/sl2-stage2-{build,make-test,check-only,full-pytest}.log`；续接保护清单 `/tmp/sl2-stage2-resumed-protected.json`。本阶段只完成可解析帧和可提交映射，不声明 checkpoint 推理已验收。
