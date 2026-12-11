# 实现报告 — 九重回响 0.4.3-alpha

内容线 v0.114.0。对照目标为同名商业作品的公开发行版，本工程在其上重建并扩展了玩法层与外部驱动层。

工程根：`/home/master/data/workspace/projects/haha_safe/game/ninefold`
目标：`/home/master/.var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/common/Slay the Spire 2`
方法：静态优先（REA/ilspycmd/Ghidra 侧只读 + 自写 GDPC 解包器），关键结论用一次真实运行做实证。

## 0. 结论摘要

| 问题 | 结论 |
|---|---|
| 能不能逆向 | 能，且全程无对抗。托管层 `il-only`、未混淆、无强名、无 PDB 但随包带 6.1 MB XML 文档 |
| 逻辑在哪 | 100% 在 `data_sts2_linuxbsd_x86_64/sts2.dll`（10 736 类型 / 56 515 方法），pck 内没有任何 `.cs` |
| 资源能否解包 | 能，GDPC 目录未加密、13 600 条目全部 `flags=0`，已还原 787 个 JSON 与 2 361 个 `.tres` |
| 有没有作弊后门 | 有，随包 43 条开发者控制台命令，正式分支只是被开关挡住 |
| 存档能不能改 | 能，明文 JSON、无签名无校验和、带 `.backup` |
| 改动落点 | 官方 mod 通道（`mods/` + 清单 JSON + Harmony）零侵入，已实跑验证 |
| 反调试/加壳 | 无 anti-debug、无 anti-VM、无完整性自校验、无 DRM 依赖 |

## 1. 目标画像

- Godot 4.5.1 + .NET 9（`sts2.runtimeconfig.json` 指向 `Microsoft.NETCore.App 9.0`），x86_64 Linux 构建。
- 程序集清单 `runtime/`：`sts2.dll`（sha256 `3529ff1d…94e6`，MVID `b9a86e8e…6d6e`）、`GodotSharp.dll`、`0Harmony.dll`、`sts2.deps.json`。
- 启动器 `ET_EXEC`、无 PIE、NX 开、部分 RELRO、无 BIND_NOW、无 RPATH、已 strip；`SlayTheSpire2` 是重链接版，比 `.real` 多一条 `NEEDED libgcc_s.so.1`（94% 字节不同，不是补丁式改动）。
- 资源 `SlayTheSpire2.pck` 2.15 GB，`GDPC` v3、`flags=2`（REL_FILEBASE）、目录未加密、13 600 条目。

## 2. 反编译

`ilspycmd 8.2.0.7535` 工程模式全量输出到 `src/Core/`：3 898 个 `.cs`、43 MB、7 265 个类，日志 `evidence/ilspy_full.log` 干净。`sts2.xml` 提供全部参数与语义注释，反编译结果可读性接近源码。

规模画像：卡牌 718 类、遗物 317 类、能力 307 类、怪物 123 类、命令 20+、伤害/格挡结果类型齐全，另有 `AutoSlay`（自动对局机器人）与 `TestSupport`。

## 3. 作弊控制台（最直接的收益）

- 43 条命令：`godmode`、`kill`、`win`、`gold`、`energy`、`heal`、`damage`、`block`、`card`、`relic`、`potion`、`power`、`upgrade`、`enchant`、`fight`、`room`、`act`、`travel`、`unlock`、`achievement`、`instant`、`draw`、`dump`、`screenshot`…
- 热键 `` ` `` / `'` / `^` / `*` / `Shift+8`（`NDevConsole.cs:387-418`）。
- 只有 4 条非调试命令（`cloud`/`getlogs`/`log`/`open`），其余 39 条 `DebugOnly`，被 `NDevConsole.cs:368` 的白名单挡住：editor、TestMode、**RunningModded**、私有分支、`SettingsSave.FullConsole`。
- `FullConsole` 带 `[JsonIgnore]`，手改 `settings.save` 无效——所以正确解锁路径就是装任意 mod。

细节见 `00_notes/01_作弊控制台.md`。

## 4. 存档

明文 JSON、缩进、无校验，每份带 `.backup`，解析失败改名为 `.corrupt`。`progress.save` 有 26 个键（`epochs`、`discovered_*`、`wongo_points`、`current_score`、`total_unlocks`…），`schema_version: 21`，迁移链 27 条会按版本升级。注意 `total_unlocks` 由 `epochs` 反算，改计数无效。

细节与字段表见 `00_notes/02_存档格式与可改字段.md`，样本在 `evidence/saves/`。

## 5. 战斗、难度、随机

- 伤害类型是 `[Flags] ValueProp`（Unblockable/Unpowered/Move/SkipHurtAnim/FromArrow），`IsPoweredAttack()` = 含 Move 且不含 Unpowered。
- 修改链在 `Hook.ModifyDamageInternal`：Additive → Multiplicative → MultiplicativeLate → Cap，全部 `decimal`，监听者是全体模型。
- 难度 11 级枚举 + 灾祸（Dread）Boss 强化集，数值全是 `GetValueIfAscension(level, 高难值, 普通值)` 成对常量，419 处引用。
- 随机是 Xoshiro256\*\*，按「run 种子 + 槽位 + 内容 ID 哈希」派生四类独立流（奖励/商店/变形/非战斗）。

见 `00_notes/03_战斗与伤害管线.md`、`04_难度等级与灾祸.md`、`05_随机数与种子.md`。

## 6. Mod 通道（推荐改动方式，已实证）

加载路径 `<游戏根>/mods/**` 与 `mods_STEAMTEST/**` 加创意工坊，清单 JSON（`id`/`version`/`has_dll`/`min_game_version`/`dependencies`），DLL 必须是 `{id}.dll`，有 `ModInitializer` 调初始化、否则 `Harmony.PatchAll`。`0Harmony.dll` 随包发布，`ReflectionHelper.GetSubtypesInMods<T>()` 允许 mod 注册子类型。

本机本来就装有 9 个工坊 mod（RitsuLib/BaseLib/MintySpire2 等），加载链是热路径。

见 `00_notes/06_Mod加载机制.md`。

## 7. 本地验证（真实跑通）

`src/mods/Sts2Unlock/` 编出 6.6 KB 补丁：后置 `NDevConsole._Ready` 把 `_devConsole` 换成 `new DevConsole(true)`，另加一个 `ModifyDamageAdditive` 后置探针。headless 运行日志实证：

```
182 Calling initializer method of type Sts2Unlock.Entry for Sts2Unlock
183 [Sts2Unlock] init done.
203 --- RUNNING MODDED! --- Loaded 9 mods (15 total)
205 [Sts2Unlock] DevConsole rebuilt with debug commands.
```

关键坑：`net8.0` 编不过（`CS1705`，需 .NET 9）、清单键是 snake_case、DLL 名必须小写 `{id}.dll`、无 Steam 时启动停在平台初始化到不了 mod 扫描。全部细节见 `00_notes/09_验证记录.md`，日志 `evidence/mod_load_proof.log`。

## 8. 资源与文本

`pcktool.py` 已修 `REL_FILEBASE` 偏移并在读取时校验 MD5。还原内容：787 个 JSON（含 17 语言本地化，中文 1 501 条卡牌 key）、2 361 个 `.tres`。卡牌数值不在 `.tres` 里，`.tres` 只是图集/骨骼/材质。见 `00_notes/07_pck格式与解包.md`。

## 9. 加固与启动器

两份启动器差异是重链接（`NEEDED libgcc_s.so.1`），证据 `ev_d7a7e33…b693e3`。加固：无 PIE、NX 开、部分 RELRO、无 BIND_NOW、无 RPATH、已 strip。无 PIE 意味着 `0x400000` 基址稳定，原生 hook 好写。见 `00_notes/08_启动器与加固.md`。

## 10. 对安装目录的增量

新增 `mods/sts2unlock/{sts2unlock.dll, Sts2Unlock.json}` 与 `steam_appid.txt`；安装目录原本的二进制/pck/存档未动。删 `mods/sts2unlock/` 即还原。

## 11. 未完成

- 战斗内伤害探针日志（需进战斗）。
- 窗口模式下逐条核对命令效果与热键。
- `AutoSlay` 配置面、成就/时间线解锁逻辑、联机同步包结构仍只有目录级测绘。
- 若要做内存级修改（金币/血量实时改），下一步应基于 `SaveManager` 单例与控制台 `DevConsole.ProcessCommand` 写内存读改写，而不是走存档。

## 12. 模拟宿主与独立包（ninefold）

交付物在 `dist/ninefold/`：改名入口 `ninefold`、资源包 `ninefold.pck`、独立 `userdata/`、启动脚本、驱动工具、
宿主 mod `mods/ninefold.sim`、文档 `README.md` / `docs/{PROTOCOL,DESIGN,EVIDENCE}.md`、`LICENSE`、`ninefold.json`。
细节见 `00_notes/10_模拟宿主与独立包.md`。

- 去 Steam：`--force-steam off` 走跳过分支，平台退化为 Null，包内用户目录自洽；`--main-pack` 解耦包名。
- 不碰本体：pck 与托管 DLL 为硬链接（同 inode，链接数 2），2.3 GB 不翻倍；安装目录仅多 `mods/`、`steam_appid.txt` 与此前包装器备份。
- 可编程开局：`IBootstrapSettings` 以 postfix 注入（零售版注册表为空、`Count => 0`，`--bootstrap` 必崩）；
  种子/角色/幕/房间/灾祸经环境变量与 JSON 命令两条入口。
- 实时与批量：`tools/watch.py` 逐帧面板 + 手牌键位，`tools/simrun.py` 多进程批量、随机空闲端口、轨迹与摘要落盘，
  `tools/rpc.py` 手动单发。出牌走 `PlayCardAction` 队列，能量/遗物/钩子照常结算。
- 复现性：同种子同策略两次摘要一致（`dist/ninefold/docs/EVIDENCE.md` 第 5 节）。
- 未接管：商店买卖、宝箱箱体；进程内一局，换种子重启。

## 13. 全流程接管（第二轮）

第一轮只到"能出牌、能结束回合"，房间之间靠重启进程绕过。第二轮把非战斗面全部接入，一局可由外部驱动连续推进。

### 13.1 结果

命令面扩到 29 条：`reward.list/take/skip`、`card.take`、`select.list/take`、`map.list/go`、`event.list/choose`、`rest.list/choose`、`potion.list/use/drop/give`、`act.proceed`、`player.buff`、`room.enter`、`screen.probe`。
`state` 增 `awaiting` 作为唯一分支依据，取值含 `none/card/reward/select/map/event/rest/act/moving/gameover`。

实测：单进程连续推进到 floor 15，覆盖 Monster / Elite / Event / Shop / RestSite / Treasure 六类房间，无人工干预；死亡后干净进入 `gameover` 收尾。第二幕（`HIVE`）可正常开局、列图、战斗。

### 13.2 四个必须记住的不变量

1. 出牌门禁是 `ActionQueueSynchronizer.CombatState == PlayPhase` 加动作执行器忙信号，与 UI `Phase` 无关；缺门禁时动作静默挂起并 `Canceled`。
2. `PlayCardAction` 校验 `IsValidTarget`；自身/全体牌必须传空目标。
3. 换房间必须走 `EnterMapCoordDebug`（含 `ClearScreens` 与 `ExitCurrentRooms`），裸投票会在下一个房间的 modal push 上 segfault。
4. `NModalContainer.Add` 遇占用直接 return，必须补丁成先清后加；同时把 14 个教程标记已看（且只能在首帧做，初始化期 `SaveManager` 未就绪）。

### 13.3 剩余

- 商店买卡/买遗物/删牌；宝箱箱体交互。
- `act.proceed` 之后立刻操作仍偶发崩溃，需要继续收敛触发时机。

细节见 `docs/notes/11_全流程接管与不变量.md`，协议见 `dist/ninefold/docs/PROTOCOL.md`。

## 14. 覆盖面补齐与缺陷清理（第三轮）

第三轮针对"接了一半"和"接了但判错"两类问题。

### 14.1 补上的面

商店（`shop.list` / `shop.buy`，含删牌接选牌屏）、宝箱（`treasure.open`，按箱体按钮状态判已开）、选牌屏多选（`indices` 加 `min`/`max`/`prompt`）、主牌组与三堆明细、单进程多局（`start` 收局重开 + `run.abandon`）。

### 14.2 修掉的判错

- `Ok()` 无条件写 `ok:true`，把所有处理器的 `ok:false` 抹平 —— 改为 `??=`。这条最要命，客户端此前把全部失败当成功。
- 友方目标牌从敌人池取目标；需要敌方目标的药水缺参数静默传空；事件与休息点选项没有越界校验。
- 奖励屏被误当选牌屏缓存，`select.list` 对奖励阶段整体抛字段异常。
- Boss 点不在 `ActMap` 网格里，选点扫描取不到，打到 Boss 会反复重进同一格。
- `busy` 被动作队列残留卡死，战斗一步不动。
- `act.proceed` 调的是 `ProceedFromTerminalRewardsScreen()`，对幕切换无效 —— 改走 `ActChangeSynchronizer.SetLocalPlayerReady()`。
- 驱动节点重复入树；`SweepModals` 定义后从未调用。

### 14.3 验证

商店实测买卡扣金 99→48、删牌屏 `min=1 max=1` 带提示、`select.take` 后牌组 10→9；宝箱开箱遗物 +1 且 `awaiting` 回 `map`；直跳 Boss 击杀 → `act` → `act.proceed` → `actIndex` 0→1、转 `Map`、新幕首行 3 点、8 秒后仍在并进入第 2 层战斗、`[ERROR]` 0；`start`/`run.abandon` 连开两局通；越界、无屏、缺目标、错房间一律 `ok:false` 带 `error`。

## 附：文件索引

`docs/notes/00_工程说明.md` 起为全部笔记；证据在 `evidence/`；构建日志 `evidence/headless_*.log`。
