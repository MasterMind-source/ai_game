# 验收工具

实际脚本随包放在 `dist/ninefold/tools/`，因为它们要在包目录内运行：

| 脚本 | 用途 |
| --- | --- |
| `runflow.py` | 一条龙推进，验收全流程 |
| `flowtest.py` | 单面探测（战斗/事件/休息/药水） |
| `longrun.sh` | 起包 + 长程推进 |
| `watch.py` | 起一局并实时观看 |
| `simrun.py` | 批量跑与确定性比对 |
| `rpc.py` | 手发单条命令 |
| `relink.sh` | 目录移动后重建硬链接 |

方法论见 `docs/notes/11_全流程接管与不变量.md`。
