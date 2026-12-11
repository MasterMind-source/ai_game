# 源码

- `Core/` 玩法核心层。按命名空间分目录：`Combat` 回合与伤害、`Cards` 卡牌与牌堆、`Rooms` 房间、`Events` 事件、`Entities` 角色、`Saves` 存档与迁移、`Nodes/` 场景节点。
- `mods/` 进程外挂载层。`ninefold.sim` 是外部驱动宿主，`unlock-helper` 是进度辅助。

核心层不认识网络，宿主层不认识规则。改动方向只有一个：宿主调核心。

`Core/` 由原型工程迁移而来，命名空间前缀 `MegaCrit.Sts2` 保留，`Sts2` 是早期代号。
