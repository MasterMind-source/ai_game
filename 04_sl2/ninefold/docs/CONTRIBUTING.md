# 参与

## 开工前

1. 读 `docs/ARCHITECTURE.md` 与 `docs/CODING_STYLE.md`。
2. 跑一遍 `make deps core sim dist`，确认本地能装配。
3. 内容改动看 `docs/GAME_DESIGN.md`，先对口径再动手。

## 分支与提交

`main` 只收可运行的东西。改动走短分支，一次一件事，标题写做了什么、正文写为什么。

## 验收线

- `make test` 全绿。
- 同种子同策略重跑，摘要一致。
- 新增指令要同时更新 `docs/PROTOCOL.md` 与 `docs/CHANGELOG` 对应条目。

## 内容提交

卡牌、遗物、事件按 `assets/` 现有结构加，不改代码。数值先在小样本上跑 200 局看胜率与层数分布，再进版本。

## 报问题

带上种子、层数、`state` 快照、重启前的完整日志。能复现的种子比描述有用得多。
