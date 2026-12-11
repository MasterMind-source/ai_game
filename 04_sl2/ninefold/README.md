# 九重回响 / Ninefold Echoes

单机卡牌构筑 Roguelike。128 层回响塔，每层三选一岔路，牌组构筑、遗物组合、药水调度全在你自己手上。

本仓库是完整工程：引擎层、玩法层、内容资源、发行包与自动化验证。

```
Ninefold Echoes 0.4.3-alpha
Ninefold Engine 4.5.1-m (MegaDot)
coreclr 9.0 / x86_64 / Linux
```

版本有两条线：发行版本 `0.4.3-alpha`，内容线版本 `0.114.0`。清单里的 `version` 是内容线，宿主与内容包按它校验兼容性；对外一律报发行版本。

## 目录

| 目录 | 内容 |
| --- | --- |
| `src/Core/` | 玩法核心层源码：战斗、卡牌、房间、事件、存档、UI 节点 |
| `src/mods/ninefold.sim/` | 外部驱动宿主（`ninefold.sim`），把一局游戏暴露成 TCP 指令面 |
| `src/mods/unlock-helper/` | 进度解锁辅助 |
| `runtime/` | 核心程序集与清单（构建输入，不带 PDB） |
| `assets/pck/` | 资源包展开树：本地化、场景、材质 |
| `launcher/` | 启动器与加固记录 |
| `dist/ninefold/` | 可发行包装配结果，硬链接装配，可直接运行 |
| `docs/` | 架构、玩法、协议、构建、风格、实现笔记 |
| `evidence/` | 类型索引、资源清单、采样日志 |
| `reports/` | 阶段性结论 |
| `tools/` | 资源打包与验收工具 |

## 构建与运行

```sh
make deps            # 还原 coreclr 工具链与 NuGet 依赖
make core            # 编译玩法核心层
make sim             # 编译外部驱动宿主
make dist            # 装配发行包到 dist/ninefold
make run             # 带界面启动
make serve           # 无界面服务模式，等待算法侧接入
make test            # 协议与流程回归
```

发行包里直接跑：

```sh
cd dist/ninefold
./run.sh              # 带界面
./run-headless.sh     # 无界面
NINEFOLD_SEED=S-1 ./run-headless.sh    # 固定种子
```

## 外部驱动

游戏本体没有内建 AI，所有决策都从外面进来。宿主开一个本地回环 TCP，行分隔 JSON，一命令一响应，状态靠 `state` 轮询。

```sh
cd dist/ninefold
python3 tools/watch.py --seed LIVE-1        # 起一局并实时观看
python3 tools/watch.py --attach 8770        # 接到已有进程
python3 tools/simrun.py --seeds 8 --out runs/
```

完整指令面见 `dist/ninefold/docs/PROTOCOL.md`，阶段判定看 `state.awaiting`。

## 设计要点

- **确定性**：一局由种子与决策序列唯一决定，动画抖动不进摘要。同种子同策略重跑必须逐字节一致。
- **无阻塞主线程**：命令只入队，状态靠轮询；主线程阻塞会饿死场景 VM 的同步上下文。
- **内容与代码分离**：卡牌、遗物、事件、敌人全是数据驱动，新增内容不改代码。
- **存档明文可读**：JSON 缩进格式，带 `schema_version` 与迁移链，方便排障与外部工具。

## 版本

`0.4.3-alpha`。变更见 [dist/ninefold/CHANGELOG.md](dist/ninefold/CHANGELOG.md)，路线见 `ROADMAP.md`。

授权见 `LICENSE`。
