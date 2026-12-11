# AI Game

五个可以本地运行的游戏 AI 实验。从坦克迷宫、麻将牌桌到卡牌战斗，既可以观看策略出招，也可以用对局记录比较它们在同一套规则下的表现。

| 实机画面 · 点击放大 | 项目与结果 |
| --- | --- |
| [<img src="docs/screenshots/tank.webp" width="280" alt="坦克 AI 在迷宫中交战">](docs/screenshots/tank.webp) | **[坦克动荡](01_tank/README.md)** · 浏览器策略对战<br>28 组实验共打了 **48,515 小局**。Gemini Neon 编写的策略在经典赛和道具赛的 Elo 排名中均列第一。[实验报告与图表](01_tank/research/doc/tank_ai_arena_reader_report.md) |
| [<img src="docs/screenshots/mahjong.webp" width="280" alt="雀弈坊四家 AI 的手牌与牌河">](docs/screenshots/mahjong.webp) | **[雀弈坊 · 麻将](02_majiang/README.md)** · 四家 AI 观战与人机对局<br>四川血战到底的 7 种赛制共打了 **71,432 局**。Claude Sonnet 5.5 的策略夺得平衡联赛和四强总决赛冠军。[赛事战报](02_majiang/docs/TOURNAMENT_RESULTS_SUMMARY.md) |
| [<img src="docs/screenshots/xiangqi.webp" width="280" alt="象弈坊回放中的红黑双方与中盘棋局">](docs/screenshots/xiangqi.webp) | **[象弈坊 · 中国象棋](03_xiangq/README.md)** · 策略对弈与棋谱回放<br>在每步预算 100 毫秒的镜像赛中，Gemini 4 Neon 的策略取得 **47 胜、10 和、3 负**，得分率居首。[完整成绩表](03_xiangq/data/arena/xiangqi_v1/reports/full_roster_light_arena.md) |
| [<img src="docs/screenshots/sl2.webp" width="280" alt="SL2 战斗画面与侧边的策略观战面板">](docs/screenshots/sl2.webp) | **[SL2 卡牌竞技场](04_sl2/README.md)** · 在游戏中观看 AI 选牌与战斗<br>6 个角色各有 10 套模型生成的 A0 策略，另接入 6 个 SpireNet 策略。[角色阵容与实机验证](04_sl2/codex/all_characters_a0_roster_report.md) |
| [<img src="docs/screenshots/balatro.webp" width="280" alt="Balatro 的选牌界面与策略面板">](docs/screenshots/balatro.webp) | **[Balatro 竞技场](05_balatro/README.md)** · 自动出牌与计分估算<br>同一手对子，只交换两张小丑牌的顺序，测试中的最终倍率就从 **13.5 变为 22.5**。[计分用例](05_balatro/backend/tests/test_phase2_scoring.py#L72-L81) |

各项目的安装和启动方法见项目名称链接。麻将和象棋默认都使用 8000、5173 端口，适合分别启动。SL2 和 Balatro 的完整桌面对局需要自备配套游戏文件。模型权重和本机密钥不随仓库分发，第三方组件的授权说明见对应项目目录。
