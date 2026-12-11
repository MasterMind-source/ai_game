# 3. 前端可视化战场双模式（有道具 / 无道具）与算法池自动匹配优化方案

- **文档版本**：`v1.0-draft`
- **关联文档**：[powerup_catalog.md](powerup_catalog.md)、[engine_powerup_upgrade_plan.md](engine_powerup_upgrade_plan.md)
- **涉及模块**：[index.html](../scripts/web/index.html)、[style.css](../scripts/web/style.css)、[app.js](../scripts/web/app.js)、[sfx.js](../scripts/web/sfx.js)

---

## 一、核心目标与用户体验设计

升级后的前端战场需同时满足 **日常调试对照**、**批量/单场 1x 录屏** 与 **视频演示录制** 三类场景：
1. **一键切换赛制**：在设置区显著位置提供「⚔️ 无道具（Classic V1）」与「⚡ 道具战（PowerUp V2）」切换开关，并支持按需微调道具子集。
2. **自动匹配同模型对应算法**：切换赛制时，P1~P4 槽位自动将同一模型无缝映射到对应赛制的策略脚本（如 `gemini_4_neon_4p` ↔ `gemini_4_neon_4p_pu`），无需人工逐个重选。
3. **支持跨代混战彩蛋**：提供可选的「允许跨代混选（V1 vs V2）」开关，支持将 V1 纯枪法霸主与 V2 道具专家放进同一张图同台竞技。
4. **积分榜按赛制隔离**：`localStorage` 持久化账本自动区分 Classic 与 PowerUp 战绩，防止两种赛制的胜率与击杀统计相互污染。

---

## 二、双算法池注册表与智能匹配机制（`app.js`）

### 1. 目录与注册表结构升级
保持零构建原生 ES Module 架构，静态加载两个目录的内置策略：
- **Classic V1 策略池**：`research/scripts/ais/*.js`（现有 17 份冻结不变）
- **PowerUp V2 策略池**：`research/scripts/ais_powerup/*_pu.js`（新增，按需可选加载，尚未生成的脚本通过 `optional: true` 静默跳过不报错）

在 `app.js` 中为 `BUILTIN_AIS` 每条记录新增 `modelKey` 与 `ruleset` 字段：

```js
// 示例结构
const BUILTIN_AIS = [
  // === Classic V1 ===
  {
    id: 'claude_fable_5_2_4p',
    modelKey: 'claude_fable_5_2',
    name: 'claude_fable_5_2_4p',
    tier: 'top',
    ruleset: 'classic',
    url: '../ais/claude_fable_5_2_4p.js',
    optional: true,
  },
  // === PowerUp V2 ===
  {
    id: 'claude_fable_5_2_4p_pu',
    modelKey: 'claude_fable_5_2',
    name: 'claude_fable_5_2_4p_pu',
    tier: 'top',
    ruleset: 'powerup',
    url: '../ais_powerup/claude_fable_5_2_4p_pu.js',
    optional: true,
  },
  // === 通用基准 ===
  {
    id: 'baseline_chaser',
    modelKey: 'baseline_chaser',
    name: 'baseline_chaser',
    tier: 'baseline',
    ruleset: 'any',
    url: '../ais/baseline_chaser.js',
  },
  {
    id: 'baseline_pu_collector',
    modelKey: 'baseline_pu_collector',
    name: 'baseline_pu_collector',
    tier: 'baseline',
    ruleset: 'powerup',
    url: '../ais_powerup/baseline_pu_collector.js',
    optional: true,
  },
];
```

### 2. 模式切换时的槽位自动映射规则（`mapSlotToRuleset`）
当用户把赛制从 `classic` 切到 `powerup`（或反向切换）时，对 P1~P4 每个槽位按以下优先级自动映射：
1. **精准同名模型匹配**：查找 `entry.modelKey === currentEntry.modelKey && entry.ruleset === targetRuleset`；命中则无缝切换（保留该槽位的品牌色/自定义色）。
2. **通用基准匹配**：若当前是 `ruleset === 'any'` 的基准脚本（如 `baseline_chaser`），则原样保留（或优先切到 `baseline_pu_collector`）。
3. **未就绪平滑降级**：若某模型尚未生成 V2 道具脚本（例如 Pilot 阶段只有 4 个 V2），则：
   - 当「允许跨代混选」关闭时：优先回退到同梯队已就绪的 V2 模型，并在事件日志提示；若整个 V2 池均未加载，则暂时保留原 V1 脚本并在卡片右上角挂橙色 **`⚠ V1 兼容运行`** 徽标（提示该脚本不含道具逻辑）。
   - 当「允许跨代混选」开启时：保留原脚本不动，并清晰展示 `[V1]` / `[V2]` 版本角标。

### 3. 下拉框 `<optgroup>` 分组与快捷预设联动
- **常规模式（跨代混选关闭）**：`#sel-p1` ~ `#sel-p4` 仅渲染 `ruleset === activeRuleset || ruleset === 'any'` 的策略，按现有 5 大梯队（`👑 顶级模型 / ⭐ 旗舰模型 / 🔹 普通模型 / 🇨🇳 国产模型 / 🧪 基准测试 / 📂 自定义导入`）分组，保持下拉列表清爽不翻倍。
- **跨代混选模式（勾选 `允许混选 V1/V2`）**：下拉框按 `⚡ V2 · 顶级模型`、`⚔️ V1 · 顶级模型` 等分组同时呈现，选项文本附加 `[V2]` / `[V1]` 标识。
- **梯队快捷预设动态化**：现有的 `👑 顶级三强`、`⭐ 旗舰 4P`、`🔹 普通三车`、`🇨🇳 国模 4P` 四个预设按钮改为按 `modelKey` + 当前 `activeRuleset` 动态查表（`pickModelForRuleset('gemini_4_carbon', activeRuleset)`）：
  - 在无道具模式下点击「👑 顶级三强」→ 自动加载 3 个 V1 顶级脚本；
  - 在道具模式下点击「👑 顶级三强」→ 自动加载 3 个 V2 顶级道具脚本。
- **用户手动导入 `.js` 脚本**：导入后根据当前所在模式自动标记 `ruleset: activeRuleset`（并归入 `📂 自定义导入`），支持在任意模式即时测试自定义脚本。

---

## 三、UI 布局与交互控件改动（`index.html` + `style.css`）

### 1. 顶部栏（`.topbar`）
- 品牌徽标 `.badge` 动态展示当前模式：`60Hz · 15Hz AI · 经典无道具`（蓝灰底）或 `60Hz · 15Hz AI · ⚡道具战`（琥珀/紫高亮边框），一眼看清当前录像处于哪种赛制。

### 2. 设置面板（`.setup-panel`）
在 `.preset-row` 上方新增一行紧凑的 **「赛制与道具配置条（`.ruleset-row`）」**：
- **赛制分段开关（Segmented Control）**：
  - `⚔️ 经典无道具`（`data-ruleset="classic"`，默认选中，兼容现有习惯）
  - `⚡ 道具战`（`data-ruleset="powerup"`）
- **道具池快捷开关芯片（仅在 `powerup` 模式展开可见）**：
  - `[✓] 🔫 激光`（`laser`）
  - `[✓] 💣 破片`（`frag`）
  - `[✓] 🎯 追踪`（`homing`）
  - `[✓] 💥 散弹`（`shotgun`）
  - `[ ] 🛡️ 护盾`（`shield`，默认不勾选，点选即可即时生效并重开对局）
- **跨代对抗开关**：
  - `[ ] 允许混选 V1/V2`（checkbox，悬停提示“允许在当前模式下自由混选经典 V1 与道具 V2 算法”）

### 3. 右侧 AI 信息卡与全屏 HUD
- **AI 卡片头部**：在算法名称旁增加微小版本胶囊 `V1` 或 `V2`；道具模式下在卡片内新增当前持械状态条（例如 `武器：⚡ 激光 [1]`、`武器：💣 破片 [飞行中·待爆]`、`护盾：🛡️ 6.2s`）。
- **指标栏扩展**：道具模式下在 `metrics-grid` 中展示「拾取数 / 道具杀」（如 `道具 4 · 技杀 2`），经典模式下维持原样不增加视觉噪音。
- **全屏悬浮战绩栏（`#fs-stats-bar`）**：每辆车胶囊右侧紧凑追加当前持有武器小图标（无武器时不占位），方便全屏录屏时观众随时看懂谁拿了什么大杀器。

---

## 四、画布可视化渲染与音效升级（`app.js` + `sfx.js`）

### 1. 地面待拾取道具渲染（`drawPickups`）
- 圆形发光底盘（半径 `11px`）+ 缓慢呼吸外圈 + 剩余寿命弧形进度环（最后 3 秒轻微闪烁提示即将消失）：
  - `laser`：青红色底 + 闪电/折射光束矢量图标
  - `frag`：橙金色底 + 八角炸弹矢量图标
  - `homing`：绯红色底 + 准星导弹矢量图标
  - `shotgun`：琥珀黄底 + 三叉散射矢量图标
  - `shield`：天蓝色底 + 六边形盾牌矢量图标

### 2. 坦克持械与护盾外观（`drawTanks`）
- **炮管造型差异化**：持激光时炮口高亮青红并可选绘制 1~2 段极淡虚线预瞄线（由调试/预览开关或默认淡透显示）；持散弹时炮口变宽；持破片/追踪弹时炮口前端绘制高对比弹头标记。
- **车顶标签联动**：开启 `车顶标签` 时，在坦克简称右侧附带极小武器图标（`⚡/💣/🎯/💥`），在 4P 混战快节奏下极大提升观众可读性。
- **护盾光环**：`tank.shield > 0` 时围绕坦克绘制半透明天蓝能量罩；破盾瞬间触发环状碎裂粒子。

### 3. 特殊弹道与特效（`drawBullets` + `drawLaserBeams`）
- **激光光束**：读取 `match.laserBeams`，绘制外层半透明辉光 + 内层纯白细芯折线，按 `ttl / maxTtl` 线性衰减宽度与透明度，并在每个墙壁反射折点叠加电弧火花。
- **子母破片弹**：母弹比普通弹略大（4px），带橙色脉冲警示圈；引爆瞬间触发径向扩散冲击波圆环 + 8 发亮橙破片短尾迹。
- **追踪导弹**：绘制带尾翼的迷你导弹轮廓 + 淡烟尾迹；进入锁定状态（`age >= 36`）后弹头红光频闪，并在被锁定的目标坦克周围绘制极淡红色三角准星框（节目效果极佳，观众一眼看出导弹正在追谁！）。
- **散弹**：5 发亮金色高速弹丸 + 较短尾迹，开火瞬间绘制宽角扇形枪口火光。

### 4. 实时战况日志与击杀播报（`kill-toast` & `event-log`）
- 拾取事件写入简洁日志（`[F184] 紫方(Gemini Carbon) 拾取 ⚡反射激光`）；
- 特殊武器击杀/自杀弹出强化播报（如 `⚡ 反射激光瞬杀！Gemini Carbon → Claude Fable`、`🎯 追踪导弹回头咬死自己！`），供视频高光剪辑快速定位帧号。

### 5. Web Audio 实时音效与录屏日志（`sfx.js` + `audioLog`）
- `sfx.js` 同步实现 `playPickup()`、`playLaser()`、`playFragExplode()`、`playHomingLock()`、`playShotgun()`、`playShieldBlock()`；
- `app.js` 在触发对应音效时同步写入 `window.__tankAudioLog.events`（与 [audio_synth.mjs](../scripts/audio_synth.mjs) 事件类型 1:1 对齐），确保 Playwright 录制生成的 MP4 自动获得完整同步道具音效。

---

## 五、隐藏积分榜（Ledger）与 URL 参数兼容设计

### 1. 积分榜赛制分栏（`LEDGER_STORAGE_KEY` 平滑升级）
- `buildMatchSnapshot()` 新增字段：
  ```js
  ruleset: activeRuleset,          // 'classic' | 'powerup'
  powerupPool: activePowerupPool,  // e.g. ['laser', 'frag', 'homing', 'shotgun']
  crossGen: hasMixedGen,           // 是否包含 V1/V2 混战
  ```
- **历史数据零丢失兼容**：读取旧 `localStorage` 中缺少 `ruleset` 字段的记录时，自动视为 `ruleset: 'classic'`。
- **抽屉顶部新增筛选 Tab**：`全部` / `⚔️ 经典无道具` / `⚡ 道具战`（默认跟随当前界面所选赛制），累计胜场、场均击杀与道具击杀占比严格按所选 Tab 聚合。

### 2. URL 查询参数扩展（向后兼容 `record_match.mjs`）
| URL 参数 | 示例 | 行为 |
|---|---|---|
| `ruleset` / `powerups` | `?ruleset=powerup` 或 `?powerups=1` | 自动切到道具模式并加载对应 V2 算法（缺省为 `classic`） |
| `pool` | `?powerups=1&pool=laser,frag,homing,shotgun,shield` | 指定启用的道具子集 |
| `allowCrossGen` | `?powerups=1&allowCrossGen=1` | 开启 V1/V2 跨代混选 |
| `ais`（可选直达） | `?powerups=1&ais=claude_fable_5_2_4p_pu,gpt_6_2_astra_4p_pu,...` | 按顺序直接填充 P1~P4 槽位，便于自动化脚本一键拉起指定对阵 |
