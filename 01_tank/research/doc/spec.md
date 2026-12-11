# Tank Trouble AI 评测场 — 引擎规格、协议与指标说明

本文档定义 `/home/master/data/workspace/develop/ai_game/01_tank/research/` 目录下 1:1 复刻《坦克动荡 (Tank Trouble) AI 评测场》的核心物理规则、AI 沙箱接口协议、评测指标口径与运行方法。

---

## 1. 目录结构

```text
research/
├── doc/
│   ├── spec.md                  # 本文件：物理规则、接口协议与评测指标
│   └── ai_prompt_template.md    # 可动态注入参数的 AI 出战提示词模板
├── scripts/
│   ├── package.json             # 声明 "type": "module" 以支持双端 ESM
│   ├── engine/                  # 纯 ES Module，物理与渲染完全解耦，Browser / Node.js 1:1 同源
│   │   ├── prng.js              # Mulberry32 确定性伪随机数生成器（固定种子复现地图）
│   │   ├── maze.js              # DFS 连通迷宫生成器（窄/宽迷宫，打通约 12% 内部墙体）
│   │   ├── physics.js           # 60Hz 物理引擎、子弹 3 子步镜面反弹、赛制与胜负判定
│   │   └── sandbox.js           # AI 编译、深拷贝隔离、50ms 超时计数熔断、异常与耗时统计
│   ├── web/                     # 零构建本地可视化对战页面
│   │   ├── index.html
│   │   ├── style.css
│   │   └── app.js
│   ├── ais/                     # 各模型策略脚本（提供同步 function ai(state)）
│   │   ├── baseline_patrol.js   # 烟测基准 AI #1：触须避墙巡逻 + 直视射击
│   │   └── baseline_chaser.js   # 烟测基准 AI #2：BFS 追击 + 躲弹 + 反弹预演
│   └── batch_runner.mjs         # Node.js 无头批量循环赛脚本（百倍速跑测 + 导出日志与 CSV）
└── runs/                        # 批量对战输出目录（单场 JSON 日志、summary.csv、summary.json）
```

---

## 2. 核心物理规则（1:1 严格还原）

### 2.1 时钟与调度
- **物理与渲染频率**：`60 Hz`（每帧 `16.67 ms`）。
- **AI 决策频率**：`15 Hz`（`env.aiEvery = 4`）。
- **帧编号与调用时机**：每轮 `frame` 从 `1` 开始递增；满足 `(frame - 1) % env.aiEvery === 0` 时（即第 `1, 5, 9, 13, ...` 帧）调用各存活坦克的 `ai(state)`，返回的动作对象将在接下来连续 `4` 个物理帧内持续执行。

### 2.2 战场尺寸与默认 `env` 参数
- 画布尺寸：`width = 720`, `height = 480`，墙厚 `4 px`。
- 迷宫规格：
  - **窄迷宫（默认）**：`wide = false`, `cell = 40`（`18 × 12` 格）。
  - **宽迷宫**：`wide = true`, `cell = 80`（`9 × 6` 格）。
- 迷宫生成算法（`engine/maze.js`）：
  1. 使用确定性 PRNG（Mulberry32）执行迭代式随机 DFS，生成 100% 连通的生成树。
  2. 将剩余内部墙体随机打通约 **12%**（`openRatio = 0.12`），制造多路径战术环路。
  3. 相邻共线墙段自动合并为无接缝矩形 `{ x, y, w, h }`，彻底避免墙缝卡弹与角落穿透。

默认 `env` 对象：

```json
{
  "cell": 40,
  "baseCell": 40,
  "wide": false,
  "tankR": 9,
  "bspd": 3.4,
  "vmax": 2.4,
  "acc": 0.22,
  "fric": 0.9,
  "turn": 0.055,
  "bmax": 5,
  "fcool": 10,
  "blife": 600,
  "selfSafe": 20,
  "aiEvery": 4
}
```

### 2.3 坦克动力学与碰撞
- **几何尺寸**：物理碰撞半径 `tankR = 9 px`；视觉车体 `22 × 16 px`，炮管长 `12 px`。
- **运动方程（每物理帧）**：
  1. 转向：`left` 使 `angle -= 0.055`，`right` 使 `angle += 0.055`（单位 `rad/帧`，归一化至 `(-π, π]`；滑行或静止时均可原地转向）。
  2. 加速：沿车头方向施加推力 `thrust = (forward ? 1 : 0) - (backward ? 1 : 0)`，速度增量 `(cos(angle), sin(angle)) * 0.22 * thrust`。
  3. 摩擦：每帧 `vx *= 0.9`, `vy *= 0.9`。
  4. 限速：若 `hypot(vx, vy) > 2.4`，按比例缩放至 `vmax = 2.4`。
  5. 积分：`x += vx`, `y += vy`。
- **坦克 vs 墙体**：将每个墙体矩形向外扩展 `9 px`（AABB 近似），按最小穿透轴推出；法向速度轻微反弹（乘 `-0.2`），切向速度完全保留（支持贴墙顺滑滑行）。
- **坦克 vs 坦克**：检测两存活坦克圆心距 `< 18 px`（`2 * tankR`），按重叠量沿连心线各推开一半，并阻尼相互接近的法向相对速度，随后再次执行墙体约束检查。

### 2.4 子弹物理与开火规则
- **开火条件**：`action.fire === true` 且 `cooldown <= 0` 且己方当前在场子弹数 `< bmax (5)`。
- **开火冷却**：每次发射后冷却 `fcool = 10` 个物理帧。
- **贴墙防穿模回缩**：从坦克中心向炮口（`12 px`）做针对「扩展 `2.5 px` 墙体」的射线检测；若命中墙体，炮口自动回缩至墙前安全位置（最极端时退至车体中心），杜绝隔墙生成子弹。
- **初速度**：`vx = cos(angle) * 3.4 + tank.vx * 0.35`，`vy = sin(angle) * 3.4 + tank.vy * 0.35`。
- **3 子步镜面反弹**：每物理帧内部将位移均分为 **3 个子步** 推进；撞墙半径 `2.5 px`，采用连续射线-AABB（Slab）求交进行精确镜面反射（撞竖墙翻转 `vx`，撞横墙翻转 `vy`，正撞角点双轴翻转）。
- **命中与寿命**：
  - 视觉/命中半径 `3 px`，与任意存活坦克圆心距 `< 12 px`（`tankR 9 + 3`）判定命中，立即击毁该坦克并移除子弹。
  - 寿命 `blife = 600` 帧（10 秒），超时自然消失。
  - 发射者安全期 `selfSafe = 20` 帧（出膛前 20 帧不误伤自己，第 21 帧起可反弹自杀）。

### 2.5 赛制与胜负判定
- **单回合**：每回合基于 `hash(baseSeed + ":round:" + round)` 生成全新迷宫与安全出生点（初始间距保证安全）。
- **计分规则**：
  - 唯一存活者 `+1` 分。
  - 若击杀发生时场上仍有飞行中的子弹，引擎进入最多 `90` 帧（1.5 秒）的流弹结算期（场上子弹清空则立即结束）；若唯一存活者在结算期内被流弹击毁，则判 **同归于尽（不计分）**。
  - 同帧双杀判 **同归于尽（不计分）**。
  - 单轮上限 `2700` 帧（45 秒），超时仍有多人存活判 **平局（不计分）**。
- **整场胜利**：先达到 `firstTo = 8` 分者赢得本场比赛。

---

## 3. AI 沙箱与 `state` 接口协议

### 3.1 脚本格式
每个 AI 为单个纯 JavaScript 文件，必须定义同步函数 `function ai(state)`，允许在顶层使用 `let` / `const` 维护跨帧记忆（如缓存迷宫拓扑、敌方轨迹预测等）：

```js
let memory = null;

function ai(state) {
  return {
    forward: false,
    backward: false,
    left: false,
    right: false,
    fire: false,
  };
}
```

### 3.2 `state` 深拷贝数据结构
每次调用均传入完整深拷贝的 `state`，修改其中任何字段均不会影响引擎或其他 AI：

```js
{
  frame: 1,         // 当前回合帧号（从 1 开始：1, 5, 9...）
  round: 1,         // 当前回合号（从 1 开始）
  firstTo: 8,       // 获胜目标分数
  arena: {
    width: 720,
    height: 480,
    cell: 40,       // 40（窄）或 80（宽）
    walls: [        // 外框与合并后的内部墙体矩形
      { x: 0, y: 0, w: 720, h: 4 }
    ]
  },
  env: {
    cell: 40, baseCell: 40, wide: false,
    tankR: 9, bspd: 3.4, vmax: 2.4, acc: 0.22, fric: 0.9,
    turn: 0.055, bmax: 5, fcool: 10, blife: 600, selfSafe: 20, aiEvery: 4
  },
  you: {
    id: "p1",
    x: 100, y: 140,   // 精确到 2 位小数
    angle: 0.5,     // 弧度 (-PI, PI]，精确到 4 位小数
    vx: 0, vy: 0,   // 仅己方可见速度分量
    alive: true,
    bullets: 0      // 己方当前在场活跃子弹数 (0..5)
  },
  tanks: [          // 所有坦克（x/y 精确到 2 位小数，angle 精确到 4 位小数；严格不包含 vx / vy）
    { id: "p1", name: "ai_a", x: 100, y: 140, angle: 0.5, alive: true, isYou: true },
    { id: "p2", name: "ai_b", x: 580, y: 340, angle: -2.1, alive: true, isYou: false }
  ],
  bullets: [        // 场上全部活跃子弹（x/y 精确到 2 位小数）
    { owner: "p1", x: 120, y: 145, vx: 3.1, vy: 1.4 }
  ]
}
```

### 3.3 沙箱安全、超时与熔断机制（`engine/sandbox.js`）
- **决策预算**：单次 `ai(state)` 耗时超过 `50 ms` 计为一次超时，当帧返回空动作（停止操作）。
- **硬超时保护（Node.js 批量模式）**：借助 `node:vm` 对单次调用设置与决策预算一致的 `50 ms` 硬超时（随 `--timeout-ms` 动态同步），防止模型生成死循环卡死批量评测。
- **非法返回校验**：返回 `null`、`undefined`、非对象、数组或 `Promise`（含 `async function ai`）均自动捕获计入 `error_count`，安全退化为空动作，并自动吸收异步拒绝防止进程崩溃。
- **超时/异常熔断**：
  - 累计超时达到 `maxTimeouts = 5` 次，或运行时异常/非法返回达到 `maxErrors = 10` 次，或编译失败时，触发 **熔断（`tripped = true`）**。
  - 熔断后本场剩余决策直接跳过并返回空动作，记录 `circuit_breaks` 与 `tripReason`。

---

## 4. 评测指标口径（`runs/<run_id>/summary.csv`）

| 字段名 | 含义与计算公式 |
|---|---|
| `match_win_rate` | 场胜率 = `matches_won / matches_played` |
| `round_win_rate` | 局胜率 = `rounds_won / rounds_played` |
| `kills` / `bank_shot_kills` | 击杀对手总次数 / 经至少 1 次墙体反弹完成的击杀次数 |
| `suicides` | 己方子弹击毁自己的次数 |
| `suicide_rate` | 自杀率（占死亡比例）= `suicides / deaths` |
| `suicide_per_round` | 场均自杀次数 = `suicides / rounds_played` |
| `shots_fired` | 总开火发数 |
| `hit_rate` | 有效命中率 = `hits_enemy / shots_fired` |
| `empty_shot_ratio` | 未命中弹占比 = `(shots_fired - hits_enemy - hits_self) / shots_fired` |
| `empty_ammo_frame_ratio` | 空弹帧占比 = `empty_ammo_frames / alive_frames`（存活期间因在场子弹达 `bmax` 上限而无弹可发的帧数占比） |
| `shots_expired` | 满 600 帧自然过期消失的子弹数 |
| `avg_decision_ms` / `max_decision_ms` | 单次 `ai(state)` 平均耗时 / 峰值耗时（ms） |
| `timeout_count` / `error_count` | 超时（>50ms）次数 / 运行时异常次数 |
| `circuit_breaks` | 触发熔断的场次数 |
| `avg_distance_per_round` | 平均每回合移动总距离（px），用于识别“原地挂机/卡墙”策略 |

---

## 5. 快速启动指南

### 5.1 运行本地可视化对战页面
在 `research/scripts/` 目录启动任意静态文件服务：

```bash
cd /home/master/data/workspace/develop/ai_game/01_tank/research/scripts
python3 -m http.server 8765
```

浏览器打开：`http://localhost:8765/web/`

支持功能：
- 切换内置 AI、本地导入 `.js` 脚本、在线查看/编辑并热编译代码，或选「人类玩家」手操测试；
- `0.5x ~ MAX` 变速、单帧步进（`+1 帧`）与单 AI 周期步进（`+4 帧`）；
- 窄/宽迷宫切换、自定义固定 Seed 复现地图、开启物理调试层（9px 碰撞圆/速度向量/安全期圆环）；
- 一键导出本场对战 JSON 日志。

### 5.2 运行 Node.js 百倍速无头批量循环赛

```bash
cd /home/master/data/workspace/develop/ai_game/01_tank/research/scripts

# 使用 scripts/ais/ 下全部 AI 跑 10 场窄迷宫（自动交替先后手）
node batch_runner.mjs --matches 10 --tag smoke_narrow

# 同时测试窄迷宫 + 宽迷宫，各跑 20 场
node batch_runner.mjs --matches 20 --both-maps --seed 20261129 --tag benchmark_v1

# 指定特定 AI 文件对战
node batch_runner.mjs --ais baseline_chaser.js,baseline_patrol.js --matches 5 --wide
```

运行完成后，单场 JSON 日志、行为画像 `summary.csv` 与对阵矩阵 `summary.json` 将自动写入 `/home/master/data/workspace/develop/ai_game/01_tank/research/runs/<tag>/`。
