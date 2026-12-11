# Balatro 竞技场

Lua 模组把游戏状态和动作提供给 Python 策略，后端负责对局、赛事和回放。该项目以 Balatro `1.0.1o-FULL` 为基线。

- [mod/balatro_arena](mod/balatro_arena/) 包含游戏侧的状态采集、动作处理和界面。
- [backend/balatro_arena](backend/balatro_arena/) 包含策略、计分估算和桌面入口。
- [patches/arena_hooks.patch](patches/arena_hooks.patch) 和 [tools](tools/) 用于把模组接入本地游戏副本。
- [analysis/README.md](analysis/README.md) 记录样本版本、文件结构和校验方法。

## 独立测试

从本项目目录安装后端并测试牌型，无需启动游戏。

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e './backend[dev]'
.venv/bin/python -m pytest backend/tests/test_phase2_scoring.py -k test_hand_types
```

## 运行桌面对局

使用自己的匹配版本游戏副本，按分析文档准备原始解包目录 `src/` 和启动头 `sample/love_stub.bin`。这些文件、完整游戏和构建产物均不随仓库分发。Linux 下安装 LÖVE 11.5，并把 `BALATRO_LOVE_BIN` 指向本机的可执行文件。

```bash
export BALATRO_LOVE_BIN="$(command -v love)"
bash tools/build_arena.sh
bash run_arena.sh
```
