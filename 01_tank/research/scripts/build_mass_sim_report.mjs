#!/usr/bin/env node
/**
 * Generates research/doc/mass_sim_report.md directly from:
 *   - research/runs/mass_sim/doubao_smoke_report.json
 *   - research/runs/mass_sim/M1_*, M3_*, M4_* summary.json
 *   - research/runs/mass_sim/M2_elo_ladder/{v1,v2}_ladder_summary.json & combined_v1_vs_v2_leaderboard.json
 *   - research/runs/highlights/highlight_candidates.json (if present)
 */

import fs from 'node:fs/promises';
import { existsSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const RESEARCH_ROOT = path.resolve(__dirname, '..');
const MASS_DIR = path.join(RESEARCH_ROOT, 'runs', 'mass_sim');
const OUT_MD = path.join(RESEARCH_ROOT, 'doc', 'mass_sim_report.md');

const pct = (v) => (v == null ? '—' : `${(v * 100).toFixed(1)}%`);
const num = (v, d = 1) => (v == null ? '—' : Number(v).toFixed(d));

async function readJsonIf(p) {
  if (!existsSync(p)) return null;
  return JSON.parse(await fs.readFile(p, 'utf8'));
}

async function main() {
  const smoke = await readJsonIf(path.join(MASS_DIR, 'doubao_smoke_report.json'));
  const v1Ladder = await readJsonIf(path.join(MASS_DIR, 'M2_elo_ladder', 'v1_ladder_summary.json'));
  const v2Ladder = await readJsonIf(path.join(MASS_DIR, 'M2_elo_ladder', 'v2_ladder_summary.json'));
  const combined = await readJsonIf(path.join(MASS_DIR, 'M2_elo_ladder', 'combined_v1_vs_v2_leaderboard.json'));
  const hlCand = await readJsonIf(path.join(RESEARCH_ROOT, 'runs', 'highlights', 'highlight_candidates.json'));

  const entries = await fs.readdir(MASS_DIR, { withFileTypes: true });
  const suites = [];
  for (const e of entries) {
    if (!e.isDirectory() || e.name === 'M2_elo_ladder') continue;
    const sum = await readJsonIf(path.join(MASS_DIR, e.name, 'summary.json'));
    if (sum) suites.push({ id: e.name, sum });
  }
  suites.sort((a, b) => a.id.localeCompare(b.id));

  const totalEditions = suites.reduce((a, s) => a + (s.sum.overview?.editions || 0), 0);
  const totalTourneyMatches = suites.reduce((a, s) => a + (s.sum.overview?.totalMatches || 0), 0);
  const totalTourneyRounds = suites.reduce((a, s) => a + (s.sum.overview?.totalRounds || 0), 0);
  const totalTourneyFrames = suites.reduce((a, s) => a + (s.sum.overview?.totalFrames || 0), 0);

  const m2Matches = (v1Ladder?.overview?.totalMatches || 0) + (v2Ladder?.overview?.totalMatches || 0);
  const m2Rounds = (v1Ladder?.overview?.totalRounds || 0) + (v2Ladder?.overview?.totalRounds || 0);
  const m2Frames = (v1Ladder?.overview?.totalFrames || 0) + (v2Ladder?.overview?.totalFrames || 0);

  const grandMatches = totalTourneyMatches + m2Matches;
  const grandRounds = totalTourneyRounds + m2Rounds;
  const grandHours1x = ((totalTourneyFrames + m2Frames) / 60 / 3600).toFixed(2);

  const lines = [
    '# Tank Trouble 大规模无头模拟与全模型天梯总报告（含豆包 Seed 家族）',
    '',
    `- **生成日期**：${new Date().toISOString().slice(0, 10)}`,
    `- **数据根目录**：[research/runs/mass_sim/](file:///home/master/data/workspace/develop/ai_game/01_tank/research/runs/mass_sim)`,
    `- **累计规模**：**${totalEditions} 届**多赛制锦标赛 + **${m2Matches} 场**全模型无偏置天梯对局，总计 **${grandMatches.toLocaleString()} 轮（Match）**、**${grandRounds.toLocaleString()} 小局（Round）**（等效 **${grandHours1x} 小时** 1x 实时对局）。`,
    '',
    '---',
    '',
    '## 一、豆包 Seed 4 模（V1 + V2 共 8 脚本）冒烟验收',
    '',
  ];

  if (smoke) {
    lines.push('| 脚本 | 版本 | 行数 | 编译/运行错 | 超时 / 熔断 | 宽图均耗时 (峰值) | 窄图均耗时 (峰值) | 宽图净位移 / 开火 / 拾取 | 验收结论 |');
    lines.push('|---|---|---:|:---:|:---:|---:|---:|---|:---:|');
    for (const r of smoke.results || []) {
      const shots = (r.l2Wide?.shotsFired || 0) + (r.l2FastSpawn?.shotsFired || 0);
      const pickups = (r.l2Wide?.pickupsCollected || 0) + (r.l2FastSpawn?.pickupsCollected || 0);
      const status = r.ok ? '**PASS**' : (r.anyTripped ? 'WARN (窄图/重算熔断)' : (shots === 0 ? 'WARN (冒烟种子零开火)' : 'WARN (超时偏多)'));
      lines.push(
        `| \`${r.name}\` | ${r.version} | ${r.lines} | ${r.compileErrors}/${r.totalErrors} | ${r.totalTimeouts} / ${r.anyTripped ? 1 : 0} | ${r.wideAvgMs}ms (${r.wideMaxMs}ms) | ${r.narrowAvgMs}ms (${r.narrowMaxMs}ms) | ${r.l2Wide?.netDisp}px / ${shots}发 / ${pickups}拾 | ${status} |`
      );
    }
    lines.push('');
    lines.push('> 注：严守评测公平红线，所有 AI 脚本零人工改写；上述耗时与窄图熔断特征如实记录并纳入后续实验分析。');
    lines.push('');
  }

  lines.push('---', '', '## 二、M1 / M3 / M4 多赛制模拟矩阵总览', '');
  lines.push('| Suite ID | 赛制 / 模式 | 届数 | 轮数 | 小局数 | 墙钟耗时 (加速比) | 报错 / 超时 / 熔断 | 加赛率 / 胶着率 / 四武器杀 | 冠军分布（Top 3） |');
  lines.push('|---|---|---:|---:|---:|---:|:---:|---|---|');
  for (const { id, sum } of suites) {
    const ov = sum.overview || {};
    const h = sum.health || {};
    const champs = (sum.champions || [])
      .slice(0, 3)
      .map((c) => `${c.label} ${c.count}/${ov.editions}`)
      .join(', ');
    lines.push(
      `| \`${id}\` | ${sum.config?.formatId?.split('_')[0]} · ${sum.config?.ruleset} | ${ov.editions} | ${ov.totalMatches} | ${ov.totalRounds} | ${(ov.wallTimeMs / 1000).toFixed(1)}s (${ov.simSpeedX}x) | ${h.totalErrors}/${h.totalTimeouts}/${h.totalCircuitBreaks} | ${pct(ov.overtimeMatchRate)} / ${pct(ov.closeMatchRate)} / ${ov.all4KilledMatches}轮 | ${champs} |`
    );
  }
  lines.push('');

  // Highlight M1 Doubao findings
  const m1Suites = suites.filter((s) => s.id.startsWith('M1_'));
  if (m1Suites.length > 0) {
    lines.push('### M1 · 豆包家族专项解读', '');
    for (const { id, sum } of m1Suites) {
      const top = (sum.champions || []).slice(0, 4).map((c) => `${c.label} ${c.count}/${sum.overview.editions} (${pct(c.rate)})`).join(' · ');
      lines.push(`- **\`${id}\`**：${top}`);
      if (sum.f8Summary) {
        const f8 = sum.f8Summary;
        lines.push(`  - 豆包突围进入第 3 阶段（巅峰外战）的届次占比：**${pct(f8.doubaoApexAppearanceRate)}**（场均 ${f8.avgDoubaoInApex} 车入围），巅峰外战夺冠率：**${pct(f8.doubaoApexChampionRate)}**（${f8.doubaoApexChampionCount}/${sum.overview.editions}）。`);
      }
      if (sum.f5Summary?.models?.length) {
        const splitStr = sum.f5Summary.models.map((m) => `${m.label}(V1=${m.avgClassicPoints} + V2=${m.avgPowerupPoints} = ${m.avgTotalPoints})`).join(' · ');
        lines.push(`  - 双模铁人积分拆分：${splitStr}`);
      }
    }
    lines.push('');
  }

  // M2 Unbiased ELO Leaderboard
  if (combined && v1Ladder && v2Ladder) {
    lines.push('---', '', '## 三、M2 · 全模型无偏置天梯总榜（Classic V1 vs PowerUp V2）', '');
    lines.push(`- **PowerUp V2（17 模型）**：${v2Ladder.overview.matches1v1} 场 1v1 全循环 + ${v2Ladder.overview.matches4p} 场 4P 随机混编（共 **${v2Ladder.overview.totalRounds.toLocaleString()} 小局**，耗时 ${v2Ladder.overview.wallSec}s）。`);
    lines.push(`- **Classic V1（19 模型）**：${v1Ladder.overview.matches1v1} 场 1v1 全循环 + ${v1Ladder.overview.matches4p} 场 4P 随机混编（共 **${v1Ladder.overview.totalRounds.toLocaleString()} 小局**，耗时 ${v1Ladder.overview.wallSec}s）。`);
    lines.push('');
    lines.push('| V2 排名 | 模型 | 阵营 | V2 ELO (1v1 / 4P) | V2 1v1 胜率 | V2 4P 胜率 | V2 拾取/局 | V2 武器杀 | V2 均耗时 | V1 排名 (ELO) | 排名升降 |');
    lines.push('|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|');
    const v2Map = Object.fromEntries(v2Ladder.leaderboard.map((r) => [r.modelKey, r]));
    for (const c of combined) {
      const r2 = v2Map[c.modelKey];
      const deltaStr =
        c.rankDeltaV1ToV2 == null
          ? '—'
          : c.rankDeltaV1ToV2 > 0
          ? `+${c.rankDeltaV1ToV2} ▲`
          : c.rankDeltaV1ToV2 < 0
          ? `${c.rankDeltaV1ToV2} ▼`
          : '0';
      lines.push(
        `| ${c.v2Rank ?? '—'} | **${c.label}** | ${c.family} | ${r2 ? `**${r2.eloOverall}** (${r2.elo1v1}/${r2.elo4p})` : '—'} | ${pct(c.v2Win1v1)} | ${pct(c.v2Win4p)} | ${c.v2PickupsPerRound != null ? num(c.v2PickupsPerRound, 3) : '—'} | ${c.v2WeaponKills ?? '—'} | ${c.v2AvgMs != null ? `${c.v2AvgMs}ms` : '—'} | ${c.v1Rank != null ? `#${c.v1Rank} (${c.v1Elo})` : '—'} | ${deltaStr} |`
      );
    }
    lines.push('');
  }

  // M3 Highlights
  const m3Suites = suites.filter((s) => s.id.startsWith('M3_'));
  if (m3Suites.length > 0) {
    lines.push('---', '', '## 四、M3 · 主推赛制大样本定榜结论', '');
    for (const { id, sum } of m3Suites) {
      const ov = sum.overview;
      const top = (sum.champions || []).slice(0, 4).map((c) => `${c.label} ${c.count}/${ov.editions} (${pct(c.rate)})`).join(' · ');
      let extra = '';
      if (sum.f1Summary) {
        extra = ` ｜ 外卡复活夺冠率 **${pct(sum.f1Summary.wildcardChampionRate)}** (${sum.f1Summary.wildcardChampionCount}/${ov.editions})`;
      } else if (sum.f4Summary) {
        extra = ` ｜ V1 阵营胜率 **${pct(sum.f4Summary.v1FactionWinRate)}** vs V2 **${pct(sum.f4Summary.v2FactionWinRate)}** (均分 ${sum.f4Summary.avgV1Points} : ${sum.f4Summary.avgV2Points})`;
      } else if (sum.f3KothSummary) {
        extra = ` ｜ 擂主一穿五率 **${pct(sum.f3KothSummary.fullSweepRate)}** (均连胜 ${sum.f3KothSummary.avgInitialDefenderStreak})`;
      }
      lines.push(`- **\`${id}\`**（${ov.editions} 届 · 均 1x 时长 ${(ov.avgEdition1xSec / 60).toFixed(1)}m · 加赛率 ${pct(ov.overtimeMatchRate)} · 胶着率 ${pct(ov.closeMatchRate)}）：${top}${extra}`);
    }
    lines.push('');
  }

  // Highlight mining summary
  if (hlCand) {
    lines.push('---', '', '## 五、自动化名场面挖矿结果摘要', '');
    lines.push(`- 扫描 ${hlCand.totalSuitesScanned} 组实验、${hlCand.totalMatchesScanned} 场对局，沉淀 **${hlCand.recordQueue?.length || 0} 个精选录屏候选**（完整清单见 [highlight_candidates.md](file:///home/master/data/workspace/develop/ai_game/01_tank/research/runs/highlights/highlight_candidates.md)）。`);
    lines.push('');
    for (const [cat, meta] of Object.entries(hlCand.categories || {})) {
      const top = (hlCand.byCategory?.[cat] || [])[0];
      if (top) {
        lines.push(`- **${meta.title}（\`${cat}\`）**：Top1 \`${top.id}\`（评分 **${top.score}**）— ${top.reason}`);
      }
    }
    lines.push('');
  }

  await fs.writeFile(OUT_MD, lines.join('\n'), 'utf8');
  console.log(`[Report] Generated -> ${OUT_MD}`);
}

main().catch((err) => {
  console.error('[FATAL]', err);
  process.exitCode = 1;
});
