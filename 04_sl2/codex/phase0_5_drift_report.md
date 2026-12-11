# Phase 0.5 · 基准存档与首战奖励漂移

## P0.5-2 · 只读基准存档

以下路径相对于 `data/userdata.template/SlayTheSpire2/default/1/`。模板目录权限为 `0555`，存档为 `0444`。

| 文件 | Schema | 游戏读回值 | SHA-256 |
| --- | ---: | --- | --- |
| `settings.save` | 8 | 窗口模式 1472×828，后台不限帧，已确认 EA，Mod 设置已初始化且启用 `ninefold.sim` | `cde909b3d6043cb8db85094d6f5eb287553652aef26eee7b146769f9c3742fef` |
| `modded/profile.save` | 2 | `last_profile_id = 1` | `2be07fd435c7ea2b9c12247cc180e39b60924f04a7e3671b15ecc944b3825ff4` |
| `modded/profile1/saves/prefs.save` | 2 | `fast_mode = "fast"`，`mute_in_background = false` | `52c06c5af4c75feca0f91cc93e421390df77fc457bfe53e787fe338ad1ca0b4b` |
| `modded/profile1/saves/progress.save` | 25 | `enable_ftues = false`，66/66 纪元 Revealed，6/6 角色 A10，图鉴可用 | `7fa7b0dd356ece0ba30eb8ee26b37a2919572c87b838eb7c5530e566d79686d6` |

核对了现有发行存档、账户和 Mod 档路径及序列化字段。模板只含表中四份存档。为了在发行版主菜单开放图鉴，给铁甲战士记入一场合成完赛（负场）。怪物胜场归一为 1，补入按遭遇单独显示的百足虫条目，并关闭模板的 `upload_data`。 [SettingsSave](../ninefold/src/Core/MegaCrit.Sts2.Core.Saves/SettingsSave.cs) · [PrefsSave](../ninefold/src/Core/MegaCrit.Sts2.Core.Saves/PrefsSave.cs) · [SerializableProgress](../ninefold/src/Core/MegaCrit.Sts2.Core.Saves/SerializableProgress.cs) · [ProfileSave](../ninefold/src/Core/MegaCrit.Sts2.Core.Saves/ProfileSave.cs) · [UserDataPathProvider](../ninefold/src/Core/MegaCrit.Sts2.Core.Saves/UserDataPathProvider.cs) · [图鉴门槛](../ninefold/src/Core/MegaCrit.Sts2.Core.Saves/SaveManager.cs#L2200)

Headless 和 Wayland 菜单分别读回 `NMainMenu`、`modal=null`、`hasRunSave=false`、`fastMode=Fast`、`ftues=false`。两端均由菜单进入首个可操作节点，无 EA、Mod 或 FTUE 阻塞。图鉴读回 718/718 卡、316/316 遗物、69/69 药水、62/62 事件、4/4 幕、107/107 怪物及百足虫遭遇。每个矩阵运行期间，模板树的 inotify 写入与元数据事件为零，文件清单和 SHA-256 前后一致。

## P0.5-1 · 复现与定位

每次直启发行目录的 `./ninefold --force-steam off --main-pack "$PWD/ninefold.npk"`，Headless 加 `--headless`，GUI 加 `--display-driver wayland`。每进程使用各自的 `XDG_DATA_HOME`、`XDG_CACHE_HOME`、`XDG_CONFIG_HOME`，将模板复制到数据目录并恢复副本写权限。四组使用 `FLOWTEST / IRONCLAD / act 0 / A0`、`NINEFOLD_UNLOCK_ALL=0` 和 `NINEFOLD_DETERMINISM_PROBE=1`。A/C 加 `--bootstrap`，B/D 等菜单就绪再发送一次 `start`。所有 `act` 的 `target=0`，按可决策快照执行首轮报告的 12 条指令。

```text
act(0), act(0), act(0), endturn
act(2), act(3), endturn
act(0), act(3), endturn
act(1), act(1)
```

### 修复前 · 固定模板，Monster

| 单元 | 启动 | 遭遇 | 金币 | 牌序 | Revealed | Rewards 末计数 |
| --- | --- | --- | ---: | --- | ---: | ---: |
| A | Headless · bootstrap | CUBEX_CONSTRUCT_NORMAL | 18 | BREAKTHROUGH, TREMBLE, SHRUG_IT_OFF | 66 | 11 |
| B | Headless · RPC | CUBEX_CONSTRUCT_NORMAL | 18 | BREAKTHROUGH, TREMBLE, SHRUG_IT_OFF | 66 | 11 |
| C | Wayland · bootstrap | CUBEX_CONSTRUCT_NORMAL | 18 | BREAKTHROUGH, TREMBLE, SHRUG_IT_OFF | 66 | 11 |
| D | Wayland · RPC | CUBEX_CONSTRUCT_NORMAL | 18 | BREAKTHROUGH, TREMBLE, SHRUG_IT_OFF | 66 | 11 |

固定模板的修复前四组已一致，12 步规则快照和 9 条探针记录逐字段相等。为单独复现历史条件，追加冷存档对照。每组从同样的模板副本删除 `progress.save`，将 `NINEFOLD_UNLOCK_ALL` 设为 `1`，其余配置与指令相同。

### 修复前 · 冷存档，Monster

| 单元 | 首局解锁快照 | 遭遇 | 金币 | 牌序 | Rewards 末计数 |
| --- | ---: | --- | ---: | --- | ---: |
| A | 0/66 | CUBEX_CONSTRUCT_NORMAL | 16 | SETUP_STRIKE, TREMBLE, BLOOD_WALL | 1 |
| B | 66/66 | CUBEX_CONSTRUCT_NORMAL | 18 | BREAKTHROUGH, TREMBLE, SHRUG_IT_OFF | 11 |
| C | 0/66 | CUBEX_CONSTRUCT_NORMAL | 16 | SETUP_STRIKE, TREMBLE, BLOOD_WALL | 1 |
| D | 66/66 | CUBEX_CONSTRUCT_NORMAL | 18 | BREAKTHROUGH, TREMBLE, SHRUG_IT_OFF | 11 |

冷存档探针日志摘录。两条路线的局种子为 `10353355419716595377`，玩家 `Rewards` 流种子为 `12727807220132551268`。

```text
A L33 run.created           epochs=0  runs=0  Rewards=0
A L78 progress unlocked     epochs=66
A L157 encounter.before     epochs=0  UpFront=114
A L187 rewards.room.after   pool=76  Rewards=0  cards=SETUP_STRIKE,TREMBLE,BLOOD_WALL
A L189 rewards.populate.after         Rewards=1  gold=16

D L85 progress unlocked     epochs=66
D L170 run.created          epochs=66 runs=0  Rewards=0
D L178 encounter.before    epochs=66 UpFront=113
D L211 rewards.room.after   pool=85  Rewards=1
D L216 rewards.populate.after        Rewards=11 gold=18 cards=BREAKTHROUGH,TREMBLE,SHRUG_IT_OFF
```

最早分歧是 `Bootstrapper.SetupRun` 调用 `GenerateUnlockStateFromProgress()` 创建玩家解锁快照。冷启动的 `--bootstrap` 等到引擎启动完成便同步进入这段代码，早于 sim 泵的第一帧。菜单 RPC 执行前，泵已经解锁当前档案。两个 `RunState` 刚创建时，各随机流的种子和计数相同，已揭示纪元数已分为 0/66。此后房间生成也受解锁快照影响，遭遇生成前的 `UpFront` 计数为 114/113。两边的 12 步可见战斗状态仍然一致。 [NSceneBootstrapper](../ninefold/src/Core/MegaCrit.Sts2.Core.Nodes.Debug/NSceneBootstrapper.cs#L108) · [Bootstrapper](../ninefold/src/Core/MegaCrit.Sts2.Core.Debug/Bootstrapper.cs#L490) · [UnlockState](../ninefold/src/Core/MegaCrit.Sts2.Core.Unlocks/UnlockState.cs#L157)

冷档在 0 完赛、0 揭示纪元时进入铁甲战士新手奖励分支，预置三张牌并从 10–20 金范围掷骰。常规分支先用同一 `Rewards` 流判定药水掉落，再填充金币和随机牌奖励，因此奖励填充前的计数为 0/1，填充后为 1/11。 [新手奖励条件](../ninefold/src/Core/MegaCrit.Sts2.Core.Rewards/RewardsSet.cs#L573) · [预置牌](../ninefold/src/Core/MegaCrit.Sts2.Core.Rewards/RewardsSet.cs#L658) · [药水判定](../ninefold/src/Core/MegaCrit.Sts2.Core.Odds/PotionRewardOdds.cs#L54) · [金币掷骰](../ninefold/src/Core/MegaCrit.Sts2.Core.Rewards/GoldReward.cs#L146)

### 修复

自动解锁改为在首次 `SaveManager.InitProgressData` 返回后同步执行，确保两个入口都先读到已解锁的档案。设置 `NINEFOLD_UNLOCK_ALL=0` 时跳过自动解锁补丁，显式 `unlock.all` 仍由原入口处理。 [SimEntry.cs](../ninefold/src/mods/ninefold.sim/SimEntry.cs#L40) · [首次载入处理](../ninefold/src/mods/ninefold.sim/SimEntry.cs#L155) · [RPC 泵](../ninefold/src/mods/ninefold.sim/SimRpc.cs#L687)

诊断由 `NINEFOLD_DETERMINISM_PROBE=1` 开启。日志在 RunState 建好后、遭遇构造前后、房间奖励创建和奖励填充前后记录 schema 1 JSON，包含各流的派生种子、计数及序列化状态，以及解锁、遭遇、按引擎顺序枚举的基础候选池和奖励。模板的读回用同一开关下的 `probe.startup`。普通请求仍使用 Protocol 0.3。 [SimDeterminismProbe.cs](../ninefold/src/mods/ninefold.sim/SimDeterminismProbe.cs#L29) · [RPC 路由](../ninefold/src/mods/ninefold.sim/SimRpc.cs#L258)

## 修复后 · 固定模板

以下各组的 9 条探针逐字段比较，覆盖 12 个 RunRngSet 流、4 个 PlayerRngSet 流及底层状态。计数列按奖励结算后 `UpFront / Shuffle / Niche / Rewards` 排列，其余流计数均为 0。

### Monster

| 单元 | 遭遇 | 金币 | 牌序 | 末计数 |
| --- | --- | ---: | --- | --- |
| A | CUBEX_CONSTRUCT_NORMAL | 18 | BREAKTHROUGH, TREMBLE, SHRUG_IT_OFF | 113 / 2 / 1 / 11 |
| B | CUBEX_CONSTRUCT_NORMAL | 18 | BREAKTHROUGH, TREMBLE, SHRUG_IT_OFF | 113 / 2 / 1 / 11 |
| C | CUBEX_CONSTRUCT_NORMAL | 18 | BREAKTHROUGH, TREMBLE, SHRUG_IT_OFF | 113 / 2 / 1 / 11 |
| D | CUBEX_CONSTRUCT_NORMAL | 18 | BREAKTHROUGH, TREMBLE, SHRUG_IT_OFF | 113 / 2 / 1 / 11 |

四组的 12 步规则快照与探针完全一致，也与固定模板的修复前样本一致。探针数组以 UTF-8 紧凑 JSON、对象键排序后计算的 SHA-256 为 `5326b6c0de82e80b410676e4b9d2164b6d43ceee2190ad080a82d3b6a64835b6`。

### Unassigned

四组以 `OVERGROWTH → HIVE → GLORY` 的幕序进入标准路线，初始位于第 1 层的涅奥 `(3,0)`。选择 `event.choose(0)`，用 `select.take(indices=[0])` 处理精准剪刀选牌，然后在地图上进入 `(2,1)`。完整地图含 54 个节点，节点类型和边逐项相同。首战回放按回合为 `act(1), act(1), act(1), endturn` → `act(1), act(2), endturn` → `act(1), act(1), act(1)`，目标均为 0。

| 单元 | 初始幕与地图 | 第 2 层首战 | 金币 | 牌序 | 末计数 |
| --- | --- | --- | ---: | --- | --- |
| A | OVERGROWTH · 54 节点 | FUZZY_WURM_CRAWLER_WEAK | 18 | BREAKTHROUGH, TREMBLE, SHRUG_IT_OFF | 113 / 3 / 1 / 11 |
| B | OVERGROWTH · 54 节点 | FUZZY_WURM_CRAWLER_WEAK | 18 | BREAKTHROUGH, TREMBLE, SHRUG_IT_OFF | 113 / 3 / 1 / 11 |
| C | OVERGROWTH · 54 节点 | FUZZY_WURM_CRAWLER_WEAK | 18 | BREAKTHROUGH, TREMBLE, SHRUG_IT_OFF | 113 / 3 / 1 / 11 |
| D | OVERGROWTH · 54 节点 | FUZZY_WURM_CRAWLER_WEAK | 18 | BREAKTHROUGH, TREMBLE, SHRUG_IT_OFF | 113 / 3 / 1 / 11 |

四组的完整地图 SHA-256 为 `b3d72b20a5dd38d3b35cad9d784729cb52e2c71c9f871b8c86dc7fd3ce465ff3`，完整探针 SHA-256 为 `fcad603084de9d2778ac4679453bc6bbc8c4cedc141df5877de6b3bf6ea96ad9`。两种固定模板矩阵的日志均无自动解锁记录。

### 冷存档回归

四组各执行一次自动解锁，完成后才出现 `run.created`，且均捕获 66/66 纪元。四组首战均为 `CUBEX_CONSTRUCT_NORMAL`，给出 18 金及 `BREAKTHROUGH, TREMBLE, SHRUG_IT_OFF`。完整探针 SHA-256 为 `08ea778b5c7010fd108dfe9b0107bb26acb49e0396c55607a52adf3f218bf8a0`，规则快照也逐字段相等。

## 构建与清理

- `NuGetAudit=false make sim` 成功，0 警告、0 错误。使用本地已缓存依赖。
- `make test` 成功。首战结算、领取 18 金、选取 `BREAKTHROUGH`、推进到第 2 层和正常退出均通过。该项使用 Makefile 自带的冒烟入口，矩阵均直启二进制。
- 修复前的冷存档 Wayland RPC 补采中，一次 libdecor 启动失败。另一次运行期间构建覆盖了 DLL，随后出现 Bad IL。用独立的修复前 DLL 重跑后采到了完整的首战和奖励记录，测试进程在退出等待超时后被回收。正式固定模板矩阵的 12 次启动均完成并正常退出。
- Core 全树 SHA-256 与 `PROJECT_PLAN.md` SHA-256 校验通过。进程检查无残留 `./ninefold`。





