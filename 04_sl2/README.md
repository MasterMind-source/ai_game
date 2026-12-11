# SL2 卡牌竞技场

Python 后端通过 Ninefold 的本地协议驱动卡牌游戏，记录策略决策并运行锦标赛。原生桌面界面由宿主模组提供，另有独立的 Web 前端。

| 目录 | 内容 |
| --- | --- |
| [backend/sl2_arena](backend/sl2_arena/) | 策略、宿主通信、赛事调度、回放和 API |
| [ninefold/src/mods/ninefold.sim](ninefold/src/mods/ninefold.sim/) | C# 宿主模组与 Godot 界面 |
| [frontend](frontend/) | Web 前端，使用 pnpm 安装依赖 |
| [docs](docs/) | [通信协议](docs/PROTOCOL_0_4.md)、[策略模板](docs/ALGORITHM_TEMPLATE.py)和架构说明 |

## 运行

以下命令从本项目目录执行。桌面启动器使用 Python 3.12。

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e './backend[test]'
.venv/bin/python -m pytest backend/tests/test_pacing.py
```

要启动完整桌面对局，需要本地配套的 Ninefold 发行目录。默认位置为 `ninefold/dist/ninefold/`，其中应有宿主可执行文件、`ninefold.npk`、运行库和已编译的 `mods/ninefold.sim/`。准备好后运行 `bash run_arena.sh`。仓库保留模组源码、构建脚本和协议文档，游戏核心、资源包和二进制运行库需另备。

SpireNet 策略还需要安装后端的 `spirenet` 可选依赖，并将对应权重放到 `data/models/spirenet/`。常规策略和不依赖宿主的单元测试可以独立使用。
