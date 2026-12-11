# 验证记录（包层 + 控制层）

环境：本机 Linux，`XDG_DATA_HOME=$PWD/userdata*`，`HOME` 指向 flatpak Steam 家目录仅为取得 `steamclient.so`；
包内一律 `--force-steam off`。日期 2026-12-04。

## 1. 不碰本体

| 证据 | 结果 |
| --- | --- |
| `stat -c '%i %h' ninefold.npk` 与安装目录 `SlayTheSpire2.pck` | inode 同为 `59377644`，链接数 2（硬链接，非复制） |
| `data_sts2_linuxbsd_x86_64/sts2.dll` 同法比对 | inode 同为 `59377646`，链接数 2 |
| 包体积 | 2.3 GB（若为复制需 4.6 GB） |
| 安装目录新增 | 仅 `mods/`、`steam_appid.txt`，以及此前 ELF 包装器与其 `.backup` |

## 2. 去 Steam 化

```
$ grep -c 'Steam initialization skipped' /tmp/sim19.log
1
```

全新用户目录（`userdata2`，仅含 `userdata.default` 播种的 settings）也能直接开局，说明包自洽。

## 3. 开局可控

```
$ python3 client.py 8795 state
char SILENT seed FINAL-0 hp 70 hand ['STRIKE_SILENT', ...] enemy [('方柱构装体', 65)]
```

角色、种子、幕、房间、灾祸全部来自 `NINEFOLD_*` 环境变量；零售版 `--bootstrap` 的
`InvalidOperationException: No type implementing IBootstrapSettings found` 已由补丁消除。

## 4. 状态镜像与动作

```
$ python3 client.py 8784 act '{"index":1,"target":0}'
{"played":"STRIKE_IRONCLAD","index":1,"cost":1,"ok":true}
→ energy 3→2，敌人 65→59
$ python3 client.py 8784 endturn
{"ended":true,"turn":1,"ok":true}
→ 敌方回合结算，回到我方回合，能量 3、手牌 5
```

能量、伤害、格挡、抽牌、弃牌、敌人意图、遗物、能力全部可从 `state` 读到；
出牌经 `PlayCardAction` 入队，与真人操作同一条管线。

## 5. 复现性

```
$ python3 tools/simrun.py --seeds 2 --verify 2 --turns 30 --policy attack-first --seed-base EV --out runs_ev2
[simrun] EV-000 deterministic=True  ['bc52d511...', 'bc52d511...']
[simrun] EV-001 deterministic=True  ['dc093c22...', 'dc093c22...']
```

同种子、同策略、同轮数，两次摘要完全一致；不同种子摘要不同。
摘要口径 = 决策序列 + 终局摘要（种子/楼层/回合/血量/敌人血量）。中途采样受动画节奏影响会有抖动，
所以正文只把决策与结局纳入摘要。

## 6. 产物

- `runs_ev2/summary.json` 及成对轨迹，供回归比对。
- 宿主 mod：`mods/ninefold.sim/ninefold.sim.dll`，sha256 前 32 位 `807cfb4386d5a9386d471669e2e750cf`，
  与构建产物同源。

## 7. 未覆盖

战斗胜利后的奖励三选一、地图选点、事件、药水、休息点尚未接管；见 `docs/PROTOCOL.md` 的 Roadmap。
