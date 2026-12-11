# 2. 坦克动荡 60Hz / 15Hz 游戏引擎道具化改进方案

- **文档版本**：`v1.0-draft`
- **关联名录**：[powerup_catalog.md](powerup_catalog.md)
- **涉及模块**：
  - 核心引擎：[physics.js](../scripts/engine/physics.js)
  - 执行沙箱：[sandbox.js](../scripts/engine/sandbox.js)
  - 迷宫工具：[maze.js](../scripts/engine/maze.js)（复用 `maze.grid`，可选抽出公共 BFS 辅助函数）
  - 离线跑批与录屏：[batch_runner.mjs](../scripts/batch_runner.mjs)、[record_match.mjs](../scripts/record_match.mjs)、[audio_synth.mjs](../scripts/audio_synth.mjs)

---

## 一、架构红线：100% 向下兼容 Classic 无道具模式

本次引擎升级必须保证以下两条硬不变量：
1. **比特级回归一致**：当 `powerups.enabled === false`（默认值）时，同一 `seed`、同一组 V1 脚本跑出的每一帧坐标、击杀与胜负结果必须与升级前 **100% 一致**。
2. **独立随机数流隔离**：在 `startNextRound()` 中为道具生成单独创建 `this.powerupRng = createPRNG(hashSeed(\`\${this.currentRoundSeed}:powerups\`))`，**严禁消费 `roundRng`**。这样同一种子开启/关闭道具时，迷宫墙体与四车出生点完全一致，可直接做控制变量对比。

---

## 二、数据结构扩展设计

### 1. 配置层（`physics.js`）
- 新增 `DEFAULT_POWERUP_CONFIG` 与 `createPowerupConfig(overrides)`，挂载至 `this.powerupsCfg`（并把精简只读副本挂到 `this.env.powerupsEnabled` 与 `this.env.powerups`）。
- 构造函数 `new TankTroubleMatch(config)` 支持：
  ```js
  new TankTroubleMatch({
    players,
    env: { cell: 80, wide: true },
    powerups: { enabled: true, pool: ['laser', 'frag', 'homing', 'shotgun'] },
    firstTo: 8,
    seed: 20261129,
  })
  ```

### 2. 回合实体状态（`physics.js`）
- **地面道具列表 `this.pickups`**：
  ```js
  {
    id: number,        // 自增唯一 ID
    type: string,      // 'laser' | 'frag' | 'homing' | 'shotgun' | 'shield'
    x: number,
    y: number,
    cellX: number,
    cellY: number,
    spawnFrame: number,
    life: number,      // 剩余存在帧数，归零自动消失
  }
  ```
- **坦克新增字段（`this.tanks[i]`）**：
  ```js
  weapon: null,        // null 或 { type, ammo, armed, projectileId, armAge }
  shield: 0,           // 护盾剩余帧数（0 = 无护盾）
  invulnFrames: 0,     // 破盾短暂无敌帧数
  ```
- **投射物扩展（`this.bullets[i]`）**：
  在现有 `{ id, owner, x, y, vx, vy, age, life, bounces }` 基础上补充：
  ```js
  kind: 'normal',      // 'normal' | 'frag' | 'shrapnel' | 'homing' | 'shotgun'
  r: 3,                // 命中半径（命中阈值 = tankR + r）
  wallR: 2.5,          // 撞墙半径
  selfSafe: 20,        // 对发射者自身保护帧数
  countsTowardBmax: true, // 普通弹为 true；特殊武器投射物为 false
  targetId: null,      // 仅 homing 锁定后记录目标坦克 id
  nextWaypoint: null,  // 仅 homing 内部缓存下一路径格中心
  ```
- **激光残影列表 `this.laserBeams`**（仅用于前端/录屏视觉渲染，不参与后续帧碰撞）：
  ```js
  {
    id: number,
    owner: string,
    color: string,
    points: Array<{ x: number, y: number }>, // 折线顶点（含各次反射点）
    ttl: number,        // 初始 14 帧，每帧递减
    maxTtl: 14,
  }
  ```

### 3. 统计指标扩展（`player.stats`）
在 `_createEmptyPlayerStats()` 中新增道具维度统计，用于赛后量化分析模型「抢道具意识」与「武器驾驭力」：
- `pickupsCollected`（按道具类型细分 `pickupsByType: { laser, frag, homing, shotgun, shield }`）
- `weaponShotsByType`（各特殊武器使用次数）
- `weaponKillsByType`（各特殊武器击杀次数）
- `weaponSuicidesByType`（各特殊武器自杀次数，例如激光反弹自杀、破片炸死自己、追踪弹回头咬死自己）
- `shieldBlocks`（护盾成功挡弹次数）

---

## 三、`stepFrame()` 60Hz 仿真管线改造

保持现有 6 阶段主顺序不变，在关键节点平滑插入道具逻辑：

```text
Stage 1: AI 15Hz 决策（frame 1, 5, 9, ...）
Stage 2: 坦克运动学 + 圆-墙碰撞 + 递减 shield / invulnFrames
Stage 3: 坦克-坦克推开 + 墙体复检
Stage 3.5 [NEW]: 道具生命周期更新 + 定时刷新 + 坦克拾取判定
Stage 4: 开火分发（普通弹 / 激光瞬发 / 破片一段发射与二段引爆 / 追踪弹 / 散弹）
Stage 5: 投射物推进（3 子步反弹 + 追踪导弹 BFS 转向 + 命中与护盾抵挡 + 破片到期/命中爆裂）
Stage 5.5 [NEW]: 激光残影 ttl 递减
Stage 6: 胜负、同归于尽与 settleFrames 结算
```

### 关键物理子算法设计

#### 1. 反射激光（`resolveLaserShot`）
- 起点 `ox, oy` 取 `computeSafeMuzzle(tank, walls, BARREL_LEN, 1.5)`，方向 `(cos(angle), sin(angle))`。
- 循环最多 `laserMaxBounces + 1` 段，维护剩余射程 `remDist = laserMaxRange`：
  1. 用现有 `rayVsExpandedWall(ox, oy, dx, dy, wall, 1.0)` 求当前段到最近墙面的交点 `tWall`（`dx = dirX * remDist, dy = dirY * remDist`）。
  2. 对当前线段 `P0 -> P1`（`P1 = P0 + tWall * dir`），计算到所有存活坦克圆心的**点到线段最短距离**与沿线参数 `s`：
     - `segIdx === 0` 时跳过发射者自身；`segIdx >= 1` 时发射者纳入检测（可反射自杀）。
     - 找到满足 `dist < laserHitDist` 且 `s` 最小的最近命中目标（处理护盾抵挡或击杀），在此截断光束并结束循环。
  3. 若未命中坦克且击中墙壁，则记录折点、翻转对应分量（`hitX -> dirX = -dirX`、`hitY -> dirY = -dirY`）、沿法向微推 `0.2px` 避免二次卡墙、扣减已走距离进入下一反射段。
- 将折点数组写入 `this.laserBeams` 并抛出 `laser_beam` 事件。

#### 2. 子母破片弹（`detonateFrag`）
- **一段发射**：`tank.weapon.type === 'frag' && !tank.weapon.armed && tank.lastAction.fire && tank.cooldown <= 0`：
  - 生成 `kind: 'frag'` 母弹，将 `tank.weapon.armed = true`、`tank.weapon.projectileId = b.id`、`tank.weapon.armAge = 0`。
- **二段引爆触发条件**（满足任一即调用 `detonateFrag(fragBullet)`）：
  1. 发射者仍存活且 `fragBullet.age >= fragDetonateMinAge (8)` 且 `tank.lastAction.fire === true`；
  2. 母弹在 Stage 5 中直接命中任意坦克；
  3. 母弹 `life <= 0` 到期自然爆裂。
- **爆裂行为**：
  - 移除母弹，将发射者 `tank.weapon` 重置为 `null`（即使发射者已死亡也正常爆裂）；
  - 以 `baseAngle = Math.atan2(fragBullet.vy, fragBullet.vx)` 为基准，按 `i * (2π / 8)` 生成 `8` 颗 `kind: 'shrapnel'` 子弹（`selfSafe: 0`，对所有人致命）；
  - 抛出 `frag_explode` 事件。

#### 3. 迷宫追踪导弹（`updateHomingMissile`）
- `b.age < homingArmAge (36)`：不转向，按普通 3 子步直线反弹前进，对发射者安全。
- `b.age >= homingArmAge`：
  - 每 `homingRepathEvery (4)` 帧调用 `computeHomingTarget(b, this.tanks, this.maze)`：
    - 从导弹所在格 `(mc, mr)` 在 `this.maze.grid`（`vWalls / hWalls`）上做一次单源 BFS（`cols × rows = 54` 格，耗时 `< 0.02ms`！），记录每格的步数与父节点；
    - 遍历全部 `alive` 坦克（**含发射者**），选取迷宫步数最少者（平手比欧氏距离），回溯出从导弹格出发的下一邻格中心作为 `nextWaypoint`；若与目标同格或直线无墙，则直接瞄准目标坐标。
  - 每物理帧将导弹速度方向角向目标方向旋转，单帧最大偏转 `homingTurn = 0.085 rad`，保持标量速率 `homingSpeed = 2.9` 不变。

#### 4. 命中与护盾统一结算（`applyProjectileHit`）
- 若 `tank.invulnFrames > 0`：免疫本次命中，弹丸继续或消失（直接穿过或消耗弹丸，推荐消耗弹丸防滞留）。
- 若 `tank.shield > 0`：
  - `tank.shield = 0`、`tank.invulnFrames = shieldBreakInvuln (18)`；
  - 弹丸消失，记录 `shieldBlocks += 1`，抛出 `shield_block` 事件，坦克存活。
- 否则：执行原死亡击杀流程，并在 `kill / suicide` 事件中补充 `weaponKind: b.kind` 字段（激光为 `'laser'`）。

#### 5. 残局 `settleFrames` 兼容性
- 保持 `aliveTanks.length === 1` 时若 `this.bullets.length > 0` 等待最多 `90` 帧的机制：这天然兼容散弹、破片和追踪导弹的「死后反杀 / 同归于尽」名场面。

---

## 四、`state` 协议与沙箱（`sandbox.js`）同步改造

### 1. `buildStateForTank(tank)` 新增字段
- 当 `powerups.enabled === false` 时：可保持旧结构（或返回 `env.powerupsEnabled: false`、`pickups: []`、`weapon: null`、`shield: 0`——经核查全部 17 个现有 V1 脚本均只读取已知字段，新增只读字段不影响 V1 运行；为追求极致回归稳妥，亦可在 `enabled === false` 时仅追加无副作用元数据或由配置控制）。
- 当 `powerups.enabled === true` 时，完整输出：
  ```js
  {
    frame, round, firstTo, arena,
    env: {
      ...baseEnv,
      powerupsEnabled: true,
      powerups: { ...publicPowerupParams },
    },
    you: {
      id, x, y, angle, vx, vy, alive, bullets,
      weapon: tank.weapon
        ? { type: tank.weapon.type, ammo: tank.weapon.ammo, armed: tank.weapon.armed,
            projectileId: tank.weapon.projectileId, armAge: tank.weapon.armAge }
        : null,
      shield: tank.shield,
    },
    tanks: this.tanks.map((t) => ({
      id, name, x, y, angle, alive, isYou,
      weapon: t.weapon ? { type: t.weapon.type, ammo: t.weapon.ammo, armed: t.weapon.armed } : null,
      shield: t.shield,
    })),
    bullets: this.bullets.map((b) => ({
      id: b.id,
      owner: b.owner,
      kind: b.kind,
      x: round2(b.x),
      y: round2(b.y),
      vx: b.vx,
      vy: b.vy,
      age: b.age,
      life: b.life,
      r: b.r,
      targetId: b.targetId,
    })),
    pickups: this.pickups.map((p) => ({
      id: p.id,
      type: p.type,
      x: round2(p.x),
      y: round2(p.y),
      life: p.life,
    })),
  }
  ```

### 2. `sandbox.js` 关键同步点（防静默丢字段！）
当前 [sandbox.js](../scripts/engine/sandbox.js#L48-L88) 的 `cloneState(state)` 是**显式字段白名单手写拷贝**，必须同步扩展以下 4 处：
1. `env`: 浅拷贝时需深拷贝 `state.env.powerups` 子对象（防止 AI 修改 `state.env.powerups` 污染引擎）。
2. `you` 与 `tanks[i]`: 深拷贝 `weapon` 对象与 `shield` 数值。
3. `bullets[i]`: 补齐 `id, kind, age, life, r, targetId`。
4. 顶层新增 `pickups`: 深拷贝 `state.pickups.map(...)`。

---

## 五、离线跑批、录屏与音效管线配套改动

| 脚本 | 需新增能力 |
|---|---|
| [batch_runner.mjs](../scripts/batch_runner.mjs) | 新增 `--powerups`（开关）、`--powerup-pool <csv>`（可选自定义道具子集）；`summary.csv` / `summary.json` 增列 `pickups_collected`、`laser_kills`、`frag_kills`、`homing_kills`、`shotgun_kills`、`weapon_suicides` 等指标。 |
| [record_match.mjs](../scripts/record_match.mjs) | 新增 `--powerups` 与 `--powerup-pool` 参数，并透传到前端 URL（`?powerups=1&pool=...`）。 |
| [audio_synth.mjs](../scripts/audio_synth.mjs) & [sfx.js](../scripts/web/sfx.js) | 镜像新增 6 种程序化复古街机音效：`pickup_collect`（上行双音符拾取提示）、`laser_fire`（高频脉冲激光扫频）、`frag_explode`（深沉双层裂爆）、`homing_lock`（短促雷达滴声）、`shotgun_fire`（宽频重炮轰鸣）、`shield_block`（晶体护盾碎裂音）。 |

---

## 六、引擎单元测试与回归验收清单

实现完成后，编写独立校验脚本 `research/scripts/test_powerups_engine.mjs`，必须全部通过：
1. **Classic 零回归校验**：`powerups.enabled = false` 下，对比升级前后的同一 `seed` 4P 完整对局 JSON，帧数、每轮胜者、击杀坐标 100% 比特一致。
2. **同种子地图一致性**：同一 `seed` 分别跑 `enabled = false` 与 `enabled = true`，验证 `maze.walls` 与初始 `spawns` 100% 相同。
3. **4 种核心道具物理单测**：
   - `laser`：验证 0 次反射不自伤、1 次反射打回自己触发自杀、最大 4 次反射/900px 截断正确；
   - `frag`：验证前 7 帧按 `fire` 不会误引爆、第 8 帧起按 `fire` 稳定炸出 8 颗破片且可伤及发射者；
   - `homing`：验证前 35 帧直行不拐弯、第 36 帧起沿迷宫绕墙追踪最近目标（含回头追自己场景）；
   - `shotgun`：验证齐射 5 颗角度严格对称、不占 `bmax` 普通弹额度；
   - `shield`（开启时）：验证抵挡 1 发致命弹并触发 18 帧无敌、同帧多发散弹不穿透。
4. **深拷贝隔离校验**：AI 在函数内恶意篡改 `state.pickups`、`state.you.weapon`、`state.env.powerups`，验证不影响引擎内部状态与其他坦克视图。
