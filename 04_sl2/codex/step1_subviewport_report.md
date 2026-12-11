# Step 1 · Godot SubViewport 分屏实施与验收

验收日期为 2026 年 12 月 6 日，环境为 Linux、niri/Wayland、1920×1080 逻辑输出、.NET 9 和 Python 3.12.13。测试从 `data/userdata.template/` 复制独立的运行目录。

## 实施

- 发行版以 `--main-pack ninefold.npk --scene <发行目录>/mods/ninefold.sim/arena_shell.tscn` 加载外壳。壳场景直接实例化 `res://scenes/game.tscn`，使 `NGame._EnterTree()` 时的实际父节点为 `GameViewport`。运行日志确认 `%RootSceneContainer` 的场景 owner 为 `Game`。采样期间游戏节点的实例 ID 恒定，`tree_exiting` 计数为零。
- `NINEFOLD_ARENA_EMBED=1` 启用 Harmony 补丁，处理根窗口显示设置、禁用游戏内窗口选项，并将三个背景重排入口和返回按钮尺寸来源切到游戏子视口。场景中已有的本地视口计算继续由原节点执行。定点调整 Sweeping Beam 子特效挂载、伤害数字回退视口和 Reaction Wheel 鼠标回跳坐标。
- 默认 `F8` 和面板收起按钮改变同一组 Godot 控件的矩形与可见性，支持 `NINEFOLD_HUD_TOGGLE_KEY`。子视口保持 `Stretch=true`、`StretchShrink=1`、`Size2DOverride=(1920,1080)`、`Size2DOverrideStretch=true` 和 `Always` 更新。面板来自既有 HUD 并使用三套包内简中字体、`hud.push` 和 `hud.control`。底栏留 32px 字幕安全区。
- 容器通过 Godot 原生路径传递游戏区鼠标事件，外栏截住点击和滚动。跨栏释放、失焦和 F8 均由外层先取消活动拖牌和选目标，清理鼠标状态并吞掉遗留释放。右键取消由游戏原生逻辑处理。
- Python 显式配置 `PlatformProfile(arena_embed=True)` 启用 GUI 壳，启动器固定入口路径。显式嵌入运行交由 Godot 持有布局，旧窗口控制器读取启动状态并避开 OS 布局指令。F8 运行中状态可通过加法诊断字段 `info.layoutState` 读取。Windows 有启动参数覆盖，实机验证在 Linux 完成。

## Wayland 帧与交互证据

| 状态 | GameContainer | RightPanel | BottomPanel | 游戏逻辑视口 |
| --- | --- | --- | --- | --- |
| 分屏 | (0, 0, 1472, 828) | (1472, 0, 448, 1080) | (0, 828, 1472, 252) | 1920×1080 |
| 全画布 | (0, 0, 1920, 1080) | 隐藏 | 隐藏 | 1920×1080 |

- 在 `FramePostDraw` 同步保存外窗和子视口纹理。四组切换首帧 `draw_02` 至 `draw_05` 均完成尺寸变更，外窗游戏区裁剪与相应纹理的像素误差计数为 **0**。分屏首帧的 x=1472 整列、y=828 的前 1472 像素均为栏底色 RGB (11, 17, 26)，采样边界达到 **0px 遮挡／串区**，四帧均有完整游戏画面。
- 四角分别悬停遗物、牌组、抽牌堆、弃牌堆，四张图均显示完整提示框且位于游戏矩形内。进入人工控制后依次执行跨栏释放、右键、F8 和失焦取消，四次规则审计均等于人工态基线。随后向敌人 Hitbox 正常释放，手牌从 5 张变为 4 张，并通过面板交还 AI。地图和选牌叠层均有分屏样本。
- 在已暂停的主菜单使用 `NINEFOLD_HUD_TOGGLE_KEY=A` 完成两档切换，确认原 F8 不再切换。两档 OS 窗口模式相同，嵌入模式的 `window.mode` 返回 `ERR_INVALID_ACTION`。
- FMOD 在实际 GUI 进程输出 PCM。回放中捕获 98,304 个样本，峰值 1,120，RMS 267.83。

截图目录为 [step1_screenshots](step1_screenshots/)。

- [切换首帧 · 全画布](step1_screenshots/draw_02_window.png) · [对应纹理](step1_screenshots/draw_02_texture.png) · [切换首帧 · 分屏](step1_screenshots/draw_03_window.png) · [对应纹理](step1_screenshots/draw_03_texture.png)
- [跨栏释放之前](step1_screenshots/05_drag_before_cancel.png) · [取消之后](step1_screenshots/06_drag_after_panel_release.png) · [命中敌人](step1_screenshots/07_aiming_at_enemy.png) · [交还 AI](step1_screenshots/08_handback.png)
- [左上 Tooltip](step1_screenshots/tooltip_upper_left.png) · [右上 Tooltip](step1_screenshots/tooltip_upper_right.png) · [左下 Tooltip](step1_screenshots/tooltip_lower_left.png) · [右下 Tooltip](step1_screenshots/tooltip_lower_right.png)
- [地图](step1_screenshots/map_split.png) · [选牌](step1_screenshots/select_split.png)

## 构建、回归与确定性

- `NuGetAudit=false make -C ninefold sim` 通过，0 警告、0 错误。`make -C ninefold test` 通过原生 Headless 流程。`ruff check backend`、`ruff format --check backend` 均通过。
- 同种子 `FLOWTEST` 使用相同模板和动作轨迹。Headless 与嵌入 Wayland 各生成 72 条轨迹记录，逐项比对 35 个决策的前后 `canonicalDigest`、动作、结算状态和全部 RNG 计数，35/35 一致。嵌入 GUI 同时完成 18 次实体 F8 切换，并接收 5,488 次 `hud.push`，调用失败 0 次。
- 两份完整终局快照相等，均为第 3 层战败、0/80 HP、117 金、0 Boss。终局摘要为 `ca969e6cc475ff1019b4a40a507a0c7cd8d3a8b65a7e0e075ac258284ef6827a`。终局非零 RNG 计数为 `run.UpFront=113`、`run.Shuffle=10`、`run.Niche=2`、`player0.Rewards=11`，其余 12 项均为 0。
- 较早一次受压回放在终局前发生 SIGSEGV。异常指令落在 `libcoreclr.so+0x3b7cac`，与本次改造前两份 Headless 转储同位置。上述成功回放为独立运行，CLR 异常的上层原因仍未知。
- 设置 `SL2_NATIVE_HUD_GUI_TEST=1` 执行全量 pytest，42 项通过，含旧 Wayland 与嵌入 Wayland 的严格重放和接管交互。唯一失败的进程清理用例遇到同机并行截图探针，当该探针和全量套件退出后，单项复跑通过。43 个用例均有通过记录。
- Windows 实机、多人 Reaction Wheel 和 Sweeping Beam 专项交互未纳入此次 Wayland 场景。Windows 启动参数由单测覆盖，两个补丁的挂载与坐标来源已核对。

## 保护目录

| 目录 | 开工文件数 | 收尾文件数 | 逐路径逐文件 SHA-256 |
| --- | --- | --- | --- |
| `ninefold/src/Core/` | 3,909 | 3,909 | 一致 |
| `data/userdata.template/` | 4 | 4 | 一致 |

开工基准为 `/tmp/sl2-step1-baseline-45_8s6m1.json`。按路径排序、紧凑 JSON 序列化后的 Core 清单 SHA-256 为 `e360623416a047e52704f23fb2fb5cd031cd8487de5c09a221f712343c7ba5ed`，模板清单为 `bde51d457e3f105285eb19e8df3b7a871f78e1c3ef6f5a36caa45a91354c542d`。

所有验收退出后，`ninefold` 和 `uvicorn` 的残留进程均为 0。
