# Phase 1 · P1-1 宿主 Protocol 0.4

`ninefold.sim` 已升级为 0.4.4，使用纯托管 .NET 9。宿主回报实际监听端口与启动身份，区分 bootstrap 与 RPC 开局，在主线程生成原子观测、原生中文描述及合法动作。提交使用局内版本和动作账本，跟踪原生异步结算及父子选牌。终局锁存于原生强制清理前，包含实际进阶和按地图坐标去重的 Boss 台账。

| 验证 | 结果 |
| --- | --- |
| `NuGetAudit=false make -C ninefold sim` | 通过，0 警告、0 错误 |
| `make -C ninefold test` | 通过，旧版首战、奖励、地图推进和退出 |
| `python3 ninefold/tools/qa/protocol_0_4.py` | 通过临时端口、READY/hello、开局所有权、参数校验、严格模式、中文与审计边界、旧版本拒绝、窗口竞争、重试与冲突、奖励选牌、手牌弃选确认、商店删牌取消、标准开局、宝箱奖励、弃局与普通战败 |
| 倍速轨迹 `FLOWTEST` | 1.0×、1.5×、2.0× 的 16 个决策摘要逐项一致。3.0× 被拒绝，选牌期间改速被拒绝 |
| `python3 ninefold/tools/qa/protocol_0_4.py --a10-only` | 通过，末幕第一 Boss `QUEEN_BOSS` 结算后只开放第二 Boss `TEST_SUBJECT_BOSS` 的地图动作。第二战战败锁存 3 次 Boss 击杀和 0 HP。真胜利锁存 4 次 Boss 击杀和强制击杀前的 500 HP。 |

A10 用非严格模式的调试命令加速前两幕和战斗。末幕两个 Boss 都由协议 `map_go` 进入，胜利经原生建筑师事件和 `OnEnded` 结算。生产开局由原生引擎将描述语言设为简体中文。返回热键可通过 `NINEFOLD_RETURN_HOTKEY` 配置，未设置时接受 F11 和 Ctrl+Shift+F。

Linux 测试直启发行目录的 `./ninefold --headless --force-steam off`，关闭自动解锁，复制基准存档到每进程独立的临时目录。原始模板的四个文件哈希一致。Windows DLL 载入、GUI 全屏往返及真实音频仍待实测。项目计划已勾选 P0.5-1 与 P0.5-2，P0.5-3 留待 Windows 验证。
