# 控制协议 0.3

本机回环 TCP，行分隔 JSON（UTF-8）。一行一请求，一行一响应。端口取 `NINEFOLD_PORT`，默认 `8770`。
所有命令在主线程执行；客户端单连接串行发送，超时 30 秒。

**主线程不可阻塞**：命令一律入队后立刻返回，状态由下一次 `state` 轮询获取。任何命令都不要等待完成。

## 阶段判定：`state.awaiting`

`awaiting` 是唯一应当用来分支的字段，取值：

| 值 | 含义 | 该做什么 |
| --- | --- | --- |
| `none` | 战斗进行中 | 出牌或 `endturn`（先看 `canAct`） |
| `card` | 奖励屏的卡牌三选一（只有这一处） | `reward.list` 拿 `cardOptions` → `card.take` / `card.skip` |
| `reward` | 战利品屏还有未处理项 | `reward.list` → `reward.take` / `reward.skip` |
| `select` | 通用选牌屏（含战斗手牌选择、事件、锻造、变换、卡包选择、牌堆挑选、删牌） | `select.list` → `select.take` / `select.cancel` |
| `shop` | 商店还有货 | `shop.list` → `shop.buy` 或 `shop.leave`；买完自动变 `map` |
| `treasure` | 宝箱未开 | `treasure.open` |
| `map` | 停在地图 | `map.list` → `map.go` |
| `event` | 事件选项页 | `event.list` → `event.choose` |
| `rest` | 休息点 | `rest.list` → `rest.choose` |
| `act` | 幕 Boss 已击杀，等幕切换 | `act.proceed`，随后按 `map` 继续 |
| `booting` | 已创建局状态，正在初始化首个房间 | 继续轮询 `state` |
| `moving` | 换房间中 | 退避 300–500 ms 再轮询 |
| `gameover` | 局终 | 收尾，`state.runOver` 为真 |

`awaiting` 只看房间与屏，不看玩家意愿；`canAct` 才是"现在能发 `act`"。

## 命令

### `ping`
```json
{"cmd":"ping"}
{"ok":true,"pong":true,"version":"0.4.3","product":"Ninefold Echoes","protocol":"0.3"}
```

### `info`
返回产品名、宿主版本、协议版本、端口、进程号、角色与幕的合法取值。

### `state`
局内快照。无局时 `inRun=false`，其余字段可能缺省。

| 字段 | 含义 |
| --- | --- |
| `t` | 采样毫秒时间戳 |
| `inRun` `inCombat` `runOver` `changing` | 阶段标志；`changing` 为换房间中 |
| `seedInput` / `seed`（`start` 回显 `seedInput`，`seed` 为派生值） | 传入种子 / 派生出的数值种子 |
| `actIndex` `act` `floor` `mapX` `mapY` `roomType` `room` | 位置 |
| `awaiting` | 见上表 |
| `canAct` | `inCombat && playPhase && !busy`，即可以发 `act` |
| `playPhase` `playerActionsDisabled` `busy` | 引擎出牌门禁分量 |
| `potions` | 药水槽位，空格为 `null`，索引即 `potion.use` / `potion.drop` 的 `slot` |
| `player` | `name hp maxHp block powers gold energy maxEnergy character phase relics relicDetails masterDeck hand drawPile discardPile exhaustPile draw discard exhaust`，以及适用时的 `orbs` / `stars` |
| `enemies[]` | `name hp maxHp block dead powers intent intents[]`；攻击意图带 `damage` 与 `repeats` |
| `allies[]` | 战斗中的友方非玩家单位，如 Osty。条目含 `name hp maxHp block dead powers` |
| `hand[]` | `id upgrade cost costsX playable affliction type targetType`，有附魔时附带 `enchantment` |

手牌按当前顺序，索引即 `act` 的 `index`。`type` 取 `Attack` / `Skill` / `Power` / `Status` / `Curse`。
`masterDeck` 按 id 排序，`*Pile` 是完整明细，三者与 `draw` / `discard` / `exhaust` 的计数并存。
主牌组和各牌堆中的 `targetType` 是引擎目标类型的枚举名，如 `AnyEnemy` 或 `Self`。`enchantment` 为附魔 ID，未附魔时省略。
`relics` 仍为遗物 ID 字符串数组。`relicDetails` 按相同顺序提供 `id`、数字 `counter`、布尔值 `showCounter` 和字符串 `status`。
`player.orbs` 按队列顺序提供充能球的 `id`、数字 `passive` / `evoke`。`player.stars` 为当前星辉数。这些资源字段在适用且可读取时出现。

### `act`
```json
{"cmd":"act","index":2,"target":0}
{"ok":true,"played":"STRIKE_IRONCLAD","index":2,"cost":1}
```
`index` 是手牌下标。`target` 对敌方牌是 `state.enemies` 下标，对友方牌是 `state.player` 所在的存活友方序列下标；
自身与全体牌必须不带 `target`，否则 `PlayCardAction` 会静默 Cancel。`hand[].playable` 已折算费用与目标可用性。

### `endturn`
```json
{"cmd":"endturn"}
{"ok":true,"ended":true,"turn":3}
```
引擎在动作执行器忙时返回 `ok:false`；按 `state.busy` 重试即可。

### `reward.list` / `reward.take` / `reward.skip`
```json
{"cmd":"reward.list"}
{"ok":true,"rewards":[{"index":0,"type":"GoldReward","taken":false}],"cardOptions":["STRIKE_IRONCLAD","BASH"]}
{"ok":false,"error":"no reward screen"}
{"cmd":"reward.take","index":0}
{"cmd":"reward.skip"}
```
`cardOptions` 非空时可用 `card.take` 或 `card.skip`。`reward.skip` 会先跳过尚打开的卡牌奖励选择，再跳过剩余战利品。
没有奖励屏时 `ok:false`（不是空数组）。`rewards[]` 按奖励类型追加 `gold`、`relic` 或 `potion`；卡牌奖励保留 `cardOptions`，并追加 `cardDetails`（费用、X 费、类型、目标、升级与可选附魔）和 `extraOptions`（如 Skip）。

### `card.take` / `card.skip`
```json
{"cmd":"card.take","index":1}
{"cmd":"card.skip"}
{"ok":true,"skipped":true}
```
取战利品卡牌三选一里的第 `index` 张，或关闭允许跳过的卡牌奖励选择。跳过后仍可继续处理战利品。

### `map.list` / `map.go`
```json
{"cmd":"map.list"}
{"ok":true,"points":[{"col":0,"row":2,"type":"Monster"}]}
{"cmd":"map.list","full":true}
{"ok":true,"points":[{"col":0,"row":2,"type":"Monster"}],"allPoints":[{"col":0,"row":2,"type":"Monster","children":[{"col":1,"row":3}]},{"col":1,"row":3,"type":"Boss","children":[]}]}
{"cmd":"map.go","col":0,"row":2}
{"ok":true,"moving":"0,2","type":"Monster"}
```
`points` 只含当前坐标可直达的下一层节点。刚进新幕还没有坐标时给第一行。`full:true` 额外返回整幕的 `allPoints`，含起点、Boss 和适用时的第二个 Boss。每项含 `col`、`row`、`type` 与 `children`（相邻子节点坐标对象数组）。
`booting` 期间，`map.list` 和 `map.go` 均返回 `{"ok":false,"error":"run still booting"}`。

### `event.list` / `event.choose`
```json
{"cmd":"event.list"}
{"ok":true,"event":"EVENT.BYRDONIS_NEST","options":[{"index":0,"text":"…","key":"OPTION_0","locked":false,"proceed":false}]}
{"cmd":"event.choose","index":0}
```
`proceed` 为真的选项是"继续"页，走选项自身的 `Chosen()`；其余走事件同步器。
选项常附带选牌屏，`awaiting` 会先变 `select` 或 `card`。`event.list` 在可读取时追加事件正文 `description` 和每个选项的 `description`。`index` 越界或选项 `locked` 时 `ok:false`。

### `rest.list` / `rest.choose`
```json
{"cmd":"rest.list"}
{"ok":true,"options":[{"index":0,"id":"HEAL","enabled":true}]}
{"cmd":"rest.choose","index":0}
```
锻造类选项会接一个升级选牌屏，用 `select.take` 收尾；每项追加 `title` 和 `description`。`index` 越界或 `enabled=false` 时 `ok:false`。

### `potion.list` / `potion.use` / `potion.drop` / `potion.give`
```json
{"cmd":"potion.use","slot":0,"target":0}
{"cmd":"potion.drop","slot":1}
{"cmd":"potion.give","id":"POTION.FIRE_POTION"}
```
`slot` 是 `state.potions` 下标。需要敌方目标的药水必须带 `target`，缺参数报 `this potion needs a target`，
越界报 `target out of range`；需要友方目标的药水也使用 `target`，索引为存活友方列表顺序。其余药水吃空目标。

### `shop.list` / `shop.buy` / `shop.leave`
```json
{"cmd":"shop.list"}
{"ok":true,"gold":99,"entries":[{"index":0,"kind":"card","id":"POMMEL_STRIKE","cost":51,"stocked":true,"affordable":true}]}
{"cmd":"shop.buy","index":0}
{"ok":true,"buying":"POMMEL_STRIKE","index":0,"cost":51}
{"cmd":"shop.leave"}
{"ok":true,"left":true}
```
`kind` 取 `card` / `relic` / `potion` / `removal` / `other`。`removal` 是删牌服务，购买后接一个 `select` 屏，
用 `select.take` 收尾。卡牌条目追加 `upgrade`、`type` 与 `onSale`，有附魔时追加 `enchantment`。买不起、已售出、无货都会 `ok:false`。
`shop.leave` 将当前商店的 `awaiting` 切换为 `map`。接着用 `map.list` 取可达点，再用 `map.go` 前往下一间房。

### `treasure.open`
```json
{"cmd":"treasure.open"}
{"ok":true,"opened":true}
```
遗物经奖励通道直接入包；`awaiting` 随即回到 `map`。重复开箱报 `chest already open`。

### `select.list` / `select.take` / `select.cancel`
```json
{"cmd":"select.list"}
{"ok":true,"screen":"NDeckCardSelectScreen","prompt":"选择 1 张牌来移除","min":1,"max":1,"cancelable":true,
 "requireConfirm":false,"cards":[{"index":0,"id":"STRIKE_IRONCLAD","type":"Attack","cost":1}]}
{"cmd":"select.take","index":0}
{"cmd":"select.take","indices":[0,3]}
{"cmd":"select.take","indices":[]}
{"cmd":"select.cancel"}
{"ok":true,"canceled":true}
```
`cards` 是对象数组，`min`/`max` 是屏上的选择张数区间。`max>1` 时传 `indices`；张数不满足区间会报错。
当 `min=0` 时，显式传 `indices:[]` 可提交零选。`select.cancel` 仅在 `cancelable:true` 时关闭选牌屏。
覆盖战斗内手牌选择、选一张牌屏、卡包选择，以及事件、锻造、变换、牌堆挑选与删牌等选牌屏。卡包屏的 `select.list` 返回 `bundles`，`select.take.index` 选择一个卡包；可跳过时 `select.cancel` 返回空选择。`NPlayerHand` 选择返回 `cards`、`min`、`max`、`cancelable` 和 `prompt`。敌我牌堆类的屏候选实时取自牌堆，不在 `_cards` 快照里。

### `act.proceed`
```json
{"cmd":"act.proceed"}
{"ok":true,"proceeding":true}
```
仅在 `awaiting=act`（Boss 房已 `IsPreFinished`）时可用，走"已准备进入下一幕"握手。切换完成后 `actIndex` 递增、
`awaiting` 回 `map` 并给出新幕第一行。2 秒内重复调用报 `act transition already running`。

### `player.buff`
验收用调试口，不参与正式决策。
```json
{"cmd":"player.buff","hp":200,"maxHp":200,"energy":6,"enemyHp":20,"gold":500}
```
`enemyHp` 会把当前所有可命中敌人血量压到同一值；`gold` 是增量，负数扣钱。

### `room.enter`
```json
{"cmd":"room.enter","room":"Event"}
```
局内直跳房间类型（`Monster` `Elite` `Boss` `Event` `RestSite` `Shop` `Treasure`）。
`booting` 期间返回 `{"ok":false,"error":"run still booting"}`。

### `screen.probe`
返回当前叠加栈与屏类型，排障用。

### `start` / `run.abandon`
`start` 遇到已有局会先结束当前局再开新局，响应里 `restarted:true`。`force:false` 时改为报错。
```json
{"cmd":"run.abandon"}
{"ok":true,"abandoned":true}
```
单进程可以连开多局，不必重启进程。
```json
{"cmd":"start","seed":"S-1","character":"IRONCLAD","act":"0","room":"Monster","ascension":0}
```

### `unlock.all`

```json
{"cmd":"unlock.all"}
```

解锁全部时间线、角色、难度与图鉴，并写入当前档案的 `progress.save`。成功响应包含 `ok:true`、`maxAscension` 以及 `epochs`、`characters`、`cards`、`relics`、`potions`、`events`、`monsters`、`acts` 的总数。

宿主默认在首帧自动执行一次。启动时设置 `NINEFOLD_UNLOCK_ALL=0` 可跳过自动解锁，仍可手动发送 `unlock.all`。

### `quit`
```json
{"cmd":"quit"}
{"ok":true,"quitting":true}
```

## 客户端约定

1. 轮询 `state`，先看 `awaiting` 分支，再看 `canAct`。
2. 只对 `playable && cost<=energy && cost>=0` 的手牌发 `act`；`cost=-1` 表示 X 费。
3. 无可出牌或能量不足发 `endturn`；`playerActionsDisabled` 不参与判断，`busy` 只看动作执行器。
4. 冷启动、换房间和幕切换期间退避轮询。房间就绪后再发推进指令。
5. 决策要能复现：同一 `seedInput` + 同一决策序列必须得到同一 `seed` 与同一轨迹摘要。
6. **先看 `ok`**：失败响应带 `ok:false` 与 `error`，不要按字段存在与否猜成功。

## 未接管面

- 商店的"重掷库存"与 Blaise 事件商店未单独接线，仍按普通货架处理。
- 宝箱的稀有度提示与开启动画只走默认表现。
- 多人局的"等待其他玩家"面板未做进度反馈。
