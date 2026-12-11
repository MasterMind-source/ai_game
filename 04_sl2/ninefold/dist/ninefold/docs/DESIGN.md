# 设计说明

发行包的资源文件为 `ninefold.npk`，核心程序集目录沿用早期代号 `sts2`（`data_sts2_linuxbsd_x86_64/`）。

## 目标

把本包做成算法可挂载的模拟器：实时看着跑，或大批量无人跑，且不动 Steam 本体。

## 三层结构

1. **包层**：改名后的入口、资源包、独立 `userdata/`、`--force-steam off`。平台实现落到 Null 分支，不初始化 Steam，不读写 Steam 目录。
2. **宿主层**（`mods/ninefold.sim`）：
   - 打开调试控制台（补丁抹掉零售版的开关判断）。
   - 提供 `IBootstrapSettings`：零售版该注册表为空且 `Count` 硬编码 0，`--bootstrap` 必然抛异常；以 `BootstrapSettingsUtil.Get` 的 postfix 直接给出实现类，参数从环境变量读。
   - 状态镜像 + 动作注入：回环 TCP，行分隔 JSON，出牌走 `PlayCardAction` 入队，回合结束走 `EndPlayerTurnAction`。
3. **驱动层**（`tools/`）：`simrun.py` 批量与复现校验，`watch.py` 实时观看，`rpc.py` 手动。

## 关键取舍

- **主线程**：引擎状态只在主线程读写。网络线程只做解析与队列，落点是一个挂在场景根的泵节点，逐帧清空队列。
- **模型惰性解析**：mod 初始化早于模型库填充，角色/幕只在真正读属性时解析，避免静态构造期 `KeyNotFoundException`。
- **进程即一局**：换种子、换角色直接重启进程，比局内重置状态机稳，批量脚本天然并行。
- **不写回本体**：包内全是硬链接与少量新增文件；存档落在 `userdata/`。

## 复现性

种子经 `Settings.Seed` 进入 `RunState`，怪物意图与洗牌都走该局的派生随机流。
`simrun.py --verify N` 对同种子各跑 N 次并比对摘要，摘要口径是决策序列 + 终局摘要。
实测同种子两次摘要一致（见 `docs/EVIDENCE.md`）；不同种子摘要必然不同。

## 状态镜像口径

只读：全部取自 `RunManager`、`CombatManager`、`Player`、`Creature`、`CardPile`，不改游戏内数据。
`playable` 是 `CardModel.CanPlay()`，`cost` 是 `CardEnergyCost.GetAmountToSpend()`，两者与出牌校验同源。

## 边界

- 奖励、地图、事件、药水尚未接管，战斗结束即停。
- 动画与音效仍在，实时模式按真实节奏推进；批量模式靠轮询等待相位，不做加速。
- `--quit-after` 与 Steam 关断路径在退出时有已知断言噪音，不影响产物。
