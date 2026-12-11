# Balatro 1.0.1o-FULL — 纯源码层逆向产出

样本：`sample/Balatro.exe`（从 flatpak Steam 库原样复制，sha256 `0d75fe16…93f47`，56,381,239 字节）
原始安装位置：`~/.var/app/com.valvesoftware.Steam/.steam/steam/steamapps/common/Balatro/`（已确认还原为原始哈希）
版本基线：`1.0.1o-FULL`，`buildid 17459173`，Steam appid `2379780`，Windows x64 / LÖVE 11.x / LuaJIT 2.0.5，Proton 运行

## 结构事实

- `Balatro.exe` = 394752 字节 LÖVE 启动头 + 标准 ZIP。`sample/love_stub.bin` 就是这段前导，`sample/game.zip` 是切出来的归档。
- ZIP 有 304 条目（47 个 `.lua`，明文 Lua 共 3,928,518 字节；23 个 stored 资源，其余 deflate），解压后 292 文件 / 86MB 落在 `src/`。
- 无 SteamStub/`.bind` 段、无完整性自校验、无混淆、无字节码：`main.lua` 与 `conf.lua` 解压即源码。
- 明文清单见 `analysis/manifest.sha256`（292 条），`analysis/artifact.sha256` 记录 exe/stub/zip/清单自身哈希。

## 目录

```
sample/    Balatro.exe(原件) love_stub.bin(前置头) game.zip(切出归档)
src/       全部 292 个解包文件（未改动，与 manifest 全等）
patches/   01_proof_marker.patch + files/（验证用改动，src 保持基线）
tools/     rebuild.sh（改 src 后重建 exe） verify.sh（清单/结构校验）
build/     Balatro_patched.exe（基线重建） Balatro_proof.exe（带验证标记）
analysis/  本文件、哈希基线、logs/（运行证据、截图）
```

## 代码地图（真机命中，非推测）

| 功能 | 位置 |
| --- | --- |
| 启动/Bootstrap、全局 `love.*` 回调、自定义 errhand | `main.lua:1`（require 顺序 1-29）、`main.lua:86 love.load`、`main.lua:198 love.errhand` |
| 发行开关（关控制台/关调试） | `conf.lua:1 _RELEASE_MODE = true` |
| 牌型判定 `evaluate_poker_hand`（返回合法牌型集合 + `top`） | `functions/misc_functions.lua:376`；辅助 `get_X_same`/`get_flush`/`get_straight` 同文件 |
| 牌型取名（含 Royal Flush 判定）、Splash/石头牌并入计分 | `functions/state_events.lua:541 G.FUNCS.get_poker_hand_info` |
| **出牌结算主循环**（chips/mult 累加、joker 触发、红封重复、debuff 判定） | `functions/state_events.lua:571 G.FUNCS.evaluate_play` |
| 回合结算 | `functions/state_events.lua:1135 G.FUNCS.evaluate_round`、`game.lua:3302 Game:update_round_eval` |
| 牌面筹码/倍率贡献 | `card.lua:976 Card:get_chip_bonus`、`card.lua:984 Card:get_chip_mult` |
| Joker 效果分派（`context.joker_main` 等） | `card.lua:2291 Card:calculate_joker` |
| chips/mult 修正钩子 | `functions/misc_functions.lua:684 mod_chips`、`:691 mod_mult` |
| 牌型基础值表（chips/mult/每级成长） | `game.lua:2001 G.P_CENTER_POOLS … hands = {`（Flush Five 160×16 … High Card 5×1） |
| 盲注奖金/倍率（小盲 3/1、大盲 4/1.5、Boss 表） | `game.lua:264-266` `bl_*` 表；`Blind:modify_hand` `blind.lua:510` |
| 金钱增减 | `functions/common_events.lua:68 ease_dollars`、`G.GAME.dollars` |
| 利息 | `G.GAME.interest_amount` / `interest_cap`（`card.lua:614/671/1933`） |
| 重掷涨价 | `functions/common_events.lua:2263 calculate_reroll_cost` |
| 确定性 RNG（种子/pseudohash/pseudorandom*/伪随机元素） | `functions/misc_functions.lua:253/279/298/315` |
| 开局、种子注入、挑战/牌组 | `game.lua:2018 Game:start_run`、`game.lua:2163-2168`（`args.seed`） |
| 存档序列化/反序列化（`STR_PACK` + `love.data.compress deflate`） | `engine/string_packer.lua:55-74`（`:70` 压缩落盘） |
| 存档线程 | `game.lua:110`、`engine/save_manager.lua` |
| UI 全量定义（巨表） | `functions/UI_definitions.lua`（349KB） |
| 调试辅助（`aprint`、`graphics_stress` 等） | `functions/test_functions.lua` |

## 计分链路（改数值只需动这几个点）

1. `G.FUNCS.evaluate_play` → `get_poker_hand_info` → `evaluate_poker_hand` 得出牌型与 `scoring_hand`
2. `mult = mod_mult(G.GAME.hands[text].mult)`、`hand_chips = mod_chips(...)`（牌型基础值在这里取）
3. 逐张 `eval_card` + `Card:calculate_joker{individual=true}` 累加；红封/joker 的 `repetitions` 产生重复计分
4. `Blind:modify_hand` 让 Boss 改写 mult/chips → 最终 `hand_chips × mult` 对比 `G.GAME.blind.chips`

要“改数值”时最省事的三个入口：`game.lua:2001` 的 hands 表（全局牌型强度）、`card.lua:2291` 的 joker 分支（单个小丑）、`mod_mult/mod_chips`（全局乘区）。

## 存档

`%APPDATA%/Balatro/{settings,profile,save,meta}.jkr` = `STR_PACK` 后的纯 deflate 流（无魔数），`decompress(-15)` 直接得到 Lua 表文本（实测 `settings.jkr` → `{"version":"1.0.1o-FULL",…}`）。读写逻辑在 `engine/string_packer.lua`，回合内自动存盘由 `engine/save_manager.lua` 线程驱动。改档会撞 Steam 云同步（`steam_autocloud.vdf` 同目录）。

## 三种改法

1. **纯源码改（本文基线，推荐）**：改 `src/` → `bash tools/rebuild.sh` → 产物 `build/*.exe`。校验 `bash tools/verify.sh --exe build/x.exe`（条目 304 / lua 47 / stub 哈希不变 / 根有 main.lua）。
2. **不动本体**：装 Lovely 注入器（`version.dll` + `AppData/Roaming/Balatro/Mods/`）或 Steamodded，用官方 mod API 加载 `src` 风格代码；当前设备尚未安装，`Mods/` 不存在。
3. **运行时**：LuaJIT 2.0.5 + 明文 Lua，`debug.sethook` / `jit.util` / Frida 挂 `lua_*` 均可用；无 IL2CPP、无加密资源。

## 已验证（2026-12-10 16:26–16:41）

- 基线重建：`build/Balatro_patched.exe` sha256 `edf585e1…68ce82`，条目 304 / lua 47，stub 哈希与原件一致，ZIP `unzip -t` 通过。
- 改动重建：`build/Balatro_proof.exe`（`patches/01_proof_marker.patch`：`conf.lua` 改窗口标题、`main.lua` 在 `love.load` 写标记文件）。
- 装入 Steam 库启动（`flatpak run com.valvesoftware.Steam -applaunch 2379780`）：窗口标题变为 `Balatro-REA-PROOF`（niri 读取），菜单显示 `1.0.1o-FULL`（`analysis/logs/screen_proof_menu.png` OCR），进程存活无 minidump。
- 改动代码确实执行：`%APPDATA%/Balatro/REA_PROOF.txt` = `patched-source build executed; VERSION=1.0.1o-FULL; time=2026-12-10T08:40:19Z`。
- 收尾：安装目录 exe 已还原为原件哈希 `0d75fe16…93f47`；`bash tools/verify.sh` 对 `src/` 无差异、无新增文件。

## 坑

- 直接 `unzip -t <融合exe>` 会因 394752 字节前置数据报警并返回 1（原件同样如此），脚本已改为先切尾再测。
- Steam 运行中替换 exe，若触发“文件校验”会被重下覆盖；本目录留 `sample/` 原件可随时还原。
- 云同步会覆盖手工改的 `.jkr`：验证时先备份，必要时离线。
- `conf.lua` 无 `t.identity`，存档目录名跟随 exe 名；改名 exe 会导致存档目录变化。
- 换版本（`version.jkr` 校验、1.1.x 起结构差异）后行号会漂移，套用前先重跑 `analysis/manifest.sha256` 对齐。

## 未做

原生层未反汇编（`love.dll` / `luasteam.dll` / `steam_api64.dll`，可用 REA `open_binary` + ghidra 提供者按需补）；未改存档内容；未做 mod 装载器安装。
