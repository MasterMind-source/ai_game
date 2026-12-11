# Tank Trouble AI Arena

使用同一套 JavaScript 物理引擎运行浏览器对战和无界面模拟。策略位于 `research/scripts/ais/`（经典模式）和 `research/scripts/ais_powerup/`（道具模式）。

## 打开竞技场

在本项目目录运行以下命令，然后打开 <http://localhost:8765/web/>。

```bash
python3 -m http.server 8765 --bind 127.0.0.1 --directory research/scripts
```

使用 Node.js 运行赛制和道具引擎测试。

```bash
node research/scripts/test_tournament_engine.mjs
node research/scripts/test_powerups_engine.mjs
```

## 实验资料

- [引擎规格和批量模拟用法](research/doc/spec.md)
- [赛制定义](research/doc/tournament_formats_spec.md)
- [实验统计表](research/runs/batch_sim_v2/_analytics/)和[统计图](research/runs/batch_sim_v2/_charts/)
- [视频赛事脚本和比赛元数据](episodes/)

完整逐场记录和视频留在本地。批量模拟脚本会在 `research/runs/` 下生成新的结果。
