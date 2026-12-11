#!/usr/bin/env node
/**
 * Tank Trouble AI Arena — Automated Highlight Miner (Phase 1.3)
 *
 * Scans headless simulation outputs under research/runs/mass_sim/ (and optionally
 * research/runs/tournament_sim/), scores matches and round-level events into 8 categories:
 *   1. bankshot         (几何神仙球: >=4 wall bounces kill)
 *   2. laser            (激光死神: multi-bounce laser kill / multi-kill / 0-suicide laser dominance)
 *   3. frag             (破片空爆清屏: frag/shrapnel multi-kill or clutch kill)
 *   4. homing           (追踪弹极限戏码: homing kill or boomerang self-kill)
 *   5. shotgun          (散弹近战爆发: shotgun kills / narrow-corridor blast)
 *   6. clutch_comeback  (极限翻盘与加赛: >=3 deficit comeback, overtime, sudden death, 1-pt thriller)
 *   7. crossgen_clash   (跨代反差名场面: V1 vs V2 epic or all-4-weapons kill)
 *   8. chaos_speed      (喜剧/速度反差: narrow-map chaos, multi-suicide, <0.35ms upset)
 *
 * Outputs:
 *   - research/runs/highlights/highlight_candidates.json
 *   - research/runs/highlights/highlight_candidates.md
 */

import fs from 'node:fs/promises';
import { existsSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const RESEARCH_ROOT = path.resolve(__dirname, '..');
const CLASSIC_AI_DIR = path.join(__dirname, 'ais');
const POWERUP_AI_DIR = path.join(__dirname, 'ais_powerup');

const CATEGORY_META = {
  bankshot: { title: '几何神仙球', desc: '单发子弹 >=4 次墙体反弹完成盲杀' },
  laser: { title: '激光死神', desc: '多重折射激光瞬杀 / 一穿多 / 零自杀高转化' },
  frag: { title: '破片空爆清屏', desc: '子母破片空爆双杀或残局绝杀' },
  homing: { title: '追踪弹极限戏码', desc: '迷宫追踪弹锁杀或 36 帧回头反噬自爆' },
  shotgun: { title: '散弹近战爆发', desc: '五连散弹扇形封路瞬杀与多杀' },
  clutch_comeback: { title: '极限翻盘与加赛', desc: '落后 >=3 分逆转、多局加赛、突然死亡或 1 分绝杀' },
  crossgen_clash: { title: '跨代与全武器史诗', desc: 'V1 纯枪法 vs V2 道具王反差局或四武器全击杀' },
  chaos_speed: { title: '喜剧与极速反差', desc: '窄图全员自爆团灭或 <0.35ms 国产黑马碾压高耗时旗舰' },
};

function parseArgs(argv) {
  const opts = {
    roots: [
      path.join(RESEARCH_ROOT, 'runs', 'mass_sim'),
      path.join(RESEARCH_ROOT, 'runs', 'tournament_sim'),
    ],
    outDir: path.join(RESEARCH_ROOT, 'runs', 'highlights'),
    perCategory: 5,
    maxRecordQueue: 28,
  };
  const customRoots = [];
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--in-dir') customRoots.push(path.resolve(argv[++i]));
    else if (a === '--out-dir') opts.outDir = path.resolve(argv[++i]);
    else if (a === '--per-category') opts.perCategory = Math.max(1, parseInt(argv[++i], 10) || 5);
    else if (a === '--top-k') opts.maxRecordQueue = Math.max(1, parseInt(argv[++i], 10) || 28);
  }
  if (customRoots.length > 0) opts.roots = customRoots;
  return opts;
}

function resolveAiScriptPath(player, matchRuleset) {
  const ruleset = player.ruleset || matchRuleset || 'classic';
  if (player.entryId) {
    const pPu = path.join(POWERUP_AI_DIR, `${player.entryId}.js`);
    const pCl = path.join(CLASSIC_AI_DIR, `${player.entryId}.js`);
    if (ruleset === 'powerup' && existsSync(pPu)) return pPu;
    if (existsSync(pCl)) return pCl;
    if (existsSync(pPu)) return pPu;
  }
  const mk = player.modelKey;
  if (ruleset === 'powerup') {
    const cand = path.join(POWERUP_AI_DIR, `${mk}_4p_pu.js`);
    if (existsSync(cand)) return cand;
  }
  const candCl = path.join(CLASSIC_AI_DIR, `${mk}_4p.js`);
  if (existsSync(candCl)) return candCl;
  const candDirect = path.join(CLASSIC_AI_DIR, `${mk}.js`);
  if (existsSync(candDirect)) return candDirect;
  return null;
}

function buildRecordCmd(cand) {
  const relAis = cand.aiPaths.map((p) => path.relative(RESEARCH_ROOT, p));
  const parts = [
    'node research/scripts/record_match.mjs',
    `--seed ${cand.seed}`,
    `--map ${cand.cell}`,
    `--ais ${relAis.join(',')}`,
    `--end-mode ${cand.endMode}`,
    `--first-to ${cand.targetValue}`,
    `--round-scoring ${cand.roundScoring}`,
  ];
  if (cand.ruleset === 'powerup') {
    parts.push('--powerups');
    if (Array.isArray(cand.powerupPool) && cand.powerupPool.length > 0) {
      parts.push(`--powerup-pool ${cand.powerupPool.join(',')}`);
    }
  }
  if (cand.allowCrossGen) parts.push('--allow-cross-gen');
  parts.push(`--out research/runs/highlights/recordings/${cand.id}.mp4`);
  parts.push(`--out-json research/runs/highlights/recordings/${cand.id}_meta.json`);
  return parts.join(' ');
}

function evaluateMatchCandidates(m, sourceMeta) {
  const out = [];
  const players = m.players || [];
  if (players.length < 2) return out;

  const aiPaths = players.map((p) => resolveAiScriptPath(p, m.ruleset));
  if (aiPaths.some((p) => !p)) return out;

  const rulesetsPresent = new Set(players.map((p) => p.ruleset || m.ruleset));
  const allowCrossGen = rulesetsPresent.size > 1 || sourceMeta.formatId === 'F4_cross_gen_clash';
  const baseInfo = {
    sourceSuite: sourceMeta.suiteId,
    formatId: sourceMeta.formatId || 'standalone',
    stageId: m.stageId || m.kind || 'match',
    seed: String(m.seed),
    cell: Number(m.cell || 80),
    ruleset: m.ruleset || 'classic',
    powerupPool: Array.isArray(m.powerupPool) ? m.powerupPool : null,
    endMode: m.endMode || 'first_to',
    targetValue: Number(m.targetValue || 5),
    roundScoring: m.roundScoring || 'survival',
    allowCrossGen,
    roundsPlayed: m.roundsPlayed || 0,
    est1xSec: m.est1xSec || 0,
    scoresStr:
      m.scoresStr ||
      players
        .slice()
        .sort((a, b) => b.score - a.score)
        .map((p) => `${p.label}:${p.score}`)
        .join(' | '),
    players: players.map((p) => ({
      modelKey: p.modelKey,
      entryId: p.entryId || null,
      label: p.label,
      ruleset: p.ruleset || m.ruleset,
      score: p.score,
      kills: p.kills,
      suicides: p.suicides,
      avgTimeMs: p.avgTimeMs || 0,
    })),
    aiPaths,
  };

  const hl = m.highlights || {};
  const roundEvents = Array.isArray(hl.topRoundHighlights) ? hl.topRoundHighlights : [];

  const pushCand = (category, score, reason, targetRound = null, targetEstSec = null, targetEvent = null) => {
    out.push({
      category,
      score: Math.round(score * 10) / 10,
      reason,
      targetRound,
      targetEstSec,
      targetEvent,
      ...baseInfo,
    });
  };

  // 1. Bankshot (>=4 bounces)
  const bankEvs = roundEvents.filter((e) => e.category === 'bankshot');
  if (bankEvs.length > 0) {
    const top = bankEvs[0];
    pushCand('bankshot', top.score, top.summary, top.round, top.estMatchSec, top);
  } else if (hl.maxBankBounceKill && hl.maxBankBounceKill.bounces >= 4) {
    const b = hl.maxBankBounceKill;
    pushCand(
      'bankshot',
      40 + b.bounces * 12,
      `${b.killerLabel} ${b.bounces}-bounce ${b.weaponKind} kill on ${b.victimLabel}`,
      b.round,
      b.estMatchSec,
      b
    );
  }

  // 2. Laser
  const laserEvs = roundEvents.filter((e) => e.category === 'laser');
  const laserKillsTotal = m.weaponKillsTotal?.laser ?? players.reduce((a, p) => a + (p.weaponKillsByType?.laser || 0), 0);
  const laserSuicidesTotal = players.reduce((a, p) => a + (p.weaponSuicidesByType?.laser || 0), 0);
  if (laserEvs.length > 0) {
    const top = laserEvs[0];
    const bonus = laserSuicidesTotal === 0 && laserKillsTotal >= 3 ? 22 : laserKillsTotal * 4;
    pushCand('laser', top.score + bonus, `${top.summary} (match laser ${laserKillsTotal}K/${laserSuicidesTotal}SU)`, top.round, top.estMatchSec, top);
  } else if (laserKillsTotal >= 3) {
    pushCand('laser', 50 + laserKillsTotal * 10 - laserSuicidesTotal * 8, `High laser dominance: ${laserKillsTotal} kills, ${laserSuicidesTotal} suicides`, null, null, null);
  }

  // 3. Frag
  const fragEvs = roundEvents.filter((e) => e.category === 'frag');
  const fragKillsTotal = m.weaponKillsTotal?.frag ?? players.reduce((a, p) => a + (p.weaponKillsByType?.frag || 0), 0);
  if (fragEvs.length > 0) {
    const top = fragEvs[0];
    pushCand('frag', top.score + fragKillsTotal * 4, `${top.summary} (match frag ${fragKillsTotal}K)`, top.round, top.estMatchSec, top);
  } else if (fragKillsTotal >= 3) {
    pushCand('frag', 48 + fragKillsTotal * 9, `Frag barrage: ${fragKillsTotal} kills`, null, null, null);
  }

  // 4. Homing
  const homingEvs = roundEvents.filter((e) => e.category === 'homing');
  const homingKillsTotal = m.weaponKillsTotal?.homing ?? players.reduce((a, p) => a + (p.weaponKillsByType?.homing || 0), 0);
  const homingSuicides = hl.homingSuicideCount || players.reduce((a, p) => a + (p.weaponSuicidesByType?.homing || 0), 0);
  if (homingEvs.length > 0) {
    const top = homingEvs[0];
    pushCand('homing', top.score + homingKillsTotal * 4 + homingSuicides * 6, `${top.summary} (homing ${homingKillsTotal}K/${homingSuicides}SU)`, top.round, top.estMatchSec, top);
  } else if (homingKillsTotal + homingSuicides >= 3) {
    pushCand('homing', 45 + homingKillsTotal * 8 + homingSuicides * 9, `Homing chaos: ${homingKillsTotal} kills, ${homingSuicides} boomerang suicides`, null, null, null);
  }

  // 5. Shotgun
  const sgEvs = roundEvents.filter((e) => e.category === 'shotgun');
  const sgKillsTotal = m.weaponKillsTotal?.shotgun ?? players.reduce((a, p) => a + (p.weaponKillsByType?.shotgun || 0), 0);
  if (sgEvs.length > 0) {
    const top = sgEvs[0];
    pushCand('shotgun', top.score + sgKillsTotal * 5, `${top.summary} (shotgun ${sgKillsTotal}K)`, top.round, top.estMatchSec, top);
  } else if (sgKillsTotal >= 3) {
    pushCand('shotgun', 46 + sgKillsTotal * 9, `Shotgun corridor dominance: ${sgKillsTotal} kills`, null, null, null);
  }

  // 6. Clutch / Comeback / Overtime / Sudden Death
  const ot = m.overtimeRounds || 0;
  const def = m.maxDeficitOvercome || 0;
  const sd = Boolean(m.isSuddenDeath);
  const gap = m.scoreGap ?? 99;
  if (ot > 0 || def >= 3 || sd || (gap <= 1 && (m.roundsPlayed || 0) >= 6)) {
    const sc =
      (ot > 0 ? 45 + ot * 18 : 0) +
      (def >= 3 ? 35 + def * 8 : def === 2 ? 15 : 0) +
      (sd ? 45 : 0) +
      (gap <= 1 ? 18 : 0) +
      (m.stageId === 'grand_final' || m.stageId === 'apex_challenge' ? 15 : 0);
    const parts = [];
    if (sd) parts.push('Sudden Death');
    if (ot > 0) parts.push(`${ot} OT rounds`);
    if (def >= 2) parts.push(`comeback from -${def}`);
    if (gap <= 1) parts.push(`gap=${gap}`);
    pushCand('clutch_comeback', sc, `${parts.join(', ')} (${baseInfo.scoresStr})`, m.roundsPlayed || null, Math.max(0, (m.est1xSec || 0) - 5), null);
  }

  // 7. Cross-Gen Clash & All-4-Weapons Spectacle
  const all4K = (m.distinctWeaponsKilled || 0) === 4;
  if (allowCrossGen || all4K) {
    const sc =
      (allowCrossGen ? 50 : 0) +
      (all4K ? 45 : 0) +
      (gap <= 1 ? 22 : 0) +
      Math.min(25, (m.totalWeaponKills || 0) * 2) +
      (ot > 0 ? 20 : 0);
    const lbl = [
      allowCrossGen ? 'Cross-Gen V1 vs V2' : null,
      all4K ? 'All-4-Weapons Kill' : null,
      `${m.totalWeaponKills || 0} weapon kills`,
    ]
      .filter(Boolean)
      .join(' · ');
    pushCand('crossgen_clash', sc, `${lbl} (${baseInfo.scoresStr})`, m.roundsPlayed || null, null, null);
  }

  // 8. Chaos & Speed Upset
  const chaosEvs = roundEvents.filter((e) => e.category === 'chaos_speed');
  const fastUpset = Boolean(hl.fastModelUpset);
  const narrowHell = (m.cell || 80) <= 44 && (m.totalSuicides || 0) >= 5;
  if (chaosEvs.length > 0 || fastUpset || narrowHell) {
    let sc = 0;
    const reasons = [];
    let tRound = null;
    let tSec = null;
    if (chaosEvs.length > 0) {
      sc += chaosEvs[0].score;
      reasons.push(chaosEvs[0].summary);
      tRound = chaosEvs[0].round;
      tSec = chaosEvs[0].estMatchSec;
    }
    if (narrowHell) {
      sc += 30 + Math.min(25, (m.totalSuicides || 0) * 2);
      reasons.push(`40px hell maze ${m.totalSuicides} suicides`);
    }
    if (fastUpset) {
      const w = players.find((p) => p.wonMatch);
      sc += 48;
      reasons.push(`Fast upset: ${w?.label || 'winner'} (${(w?.avgTimeMs || 0).toFixed(2)}ms) beats heavy flagship`);
    }
    pushCand('chaos_speed', sc, reasons.join(' | '), tRound, tSec, chaosEvs[0] || null);
  }

  return out;
}

async function scanRoot(rootDir) {
  const allCandidates = [];
  let matchesScanned = 0;
  let suitesScanned = 0;

  if (!existsSync(rootDir)) return { allCandidates, matchesScanned, suitesScanned };
  const entries = await fs.readdir(rootDir, { withFileTypes: true });

  for (const ent of entries) {
    if (!ent.isDirectory()) continue;
    const subDir = path.join(rootDir, ent.name);

    // Case 1: Tournament suite (editions.json + summary.json)
    const edPath = path.join(subDir, 'editions.json');
    const sumPath = path.join(subDir, 'summary.json');
    if (existsSync(edPath)) {
      suitesScanned += 1;
      let formatId = 'unknown';
      if (existsSync(sumPath)) {
        try {
          const sum = JSON.parse(await fs.readFile(sumPath, 'utf8'));
          formatId = sum?.config?.formatId || 'unknown';
        } catch {}
      }
      const editions = JSON.parse(await fs.readFile(edPath, 'utf8'));
      for (const ed of editions) {
        for (const m of ed.matches || []) {
          matchesScanned += 1;
          allCandidates.push(...evaluateMatchCandidates(m, { suiteId: ent.name, formatId }));
        }
      }
      continue;
    }

    // Case 2: M2 ELO Ladder (v1_matches.json / v2_matches.json)
    for (const mf of ['v2_matches.json', 'v1_matches.json']) {
      const mPath = path.join(subDir, mf);
      if (existsSync(mPath)) {
        suitesScanned += 1;
        const matches = JSON.parse(await fs.readFile(mPath, 'utf8'));
        for (const m of matches) {
          matchesScanned += 1;
          allCandidates.push(...evaluateMatchCandidates(m, { suiteId: `${ent.name}/${mf.replace('.json', '')}`, formatId: 'M2_elo_ladder' }));
        }
      }
    }
  }

  return { allCandidates, matchesScanned, suitesScanned };
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  let allCandidates = [];
  let totalMatches = 0;
  let totalSuites = 0;

  for (const r of opts.roots) {
    const res = await scanRoot(r);
    allCandidates.push(...res.allCandidates);
    totalMatches += res.matchesScanned;
    totalSuites += res.suitesScanned;
  }

  const byCategory = {};
  const globalSeenMatchKeys = new Set();
  const recordQueue = [];

  for (const cat of Object.keys(CATEGORY_META)) {
    const list = allCandidates
      .filter((c) => c.category === cat)
      .sort((a, b) => b.score - a.score || (a.est1xSec || 999) - (b.est1xSec || 999));

    const picked = [];
    const seenInCat = new Set();
    for (const c of list) {
      const mKey = `${c.seed}::${c.players.map((p) => p.modelKey).join(',')}`;
      if (seenInCat.has(mKey)) continue;
      seenInCat.add(mKey);
      const id = `hl_${cat}_${String(picked.length + 1).padStart(2, '0')}_s${c.seed}`;
      const enriched = { id, ...c };
      enriched.recordCmd = buildRecordCmd(enriched);
      picked.push(enriched);
      if (picked.length >= opts.perCategory) break;
    }
    byCategory[cat] = picked;
  }

  // Build balanced top-K recording queue (round-robin across all 8 categories)
  for (let rank = 0; rank < opts.perCategory; rank++) {
    for (const cat of Object.keys(CATEGORY_META)) {
      const item = byCategory[cat][rank];
      if (!item) continue;
      const mKey = `${item.seed}::${item.players.map((p) => p.modelKey).join(',')}`;
      if (globalSeenMatchKeys.has(mKey)) continue;
      globalSeenMatchKeys.add(mKey);
      recordQueue.push(item);
      if (recordQueue.length >= opts.maxRecordQueue) break;
    }
    if (recordQueue.length >= opts.maxRecordQueue) break;
  }

  await fs.mkdir(opts.outDir, { recursive: true });
  const payload = {
    generatedAt: new Date().toISOString(),
    scannedRoots: opts.roots,
    totalSuitesScanned: totalSuites,
    totalMatchesScanned: totalMatches,
    totalRawCandidates: allCandidates.length,
    categories: CATEGORY_META,
    byCategory,
    recordQueue,
  };

  const jsonPath = path.join(opts.outDir, 'highlight_candidates.json');
  await fs.writeFile(jsonPath, JSON.stringify(payload, null, 2), 'utf8');

  // Markdown summary report
  const md = [
    '# Tank Trouble 名场面自动挖矿候选表',
    '',
    `- **生成时间**：${payload.generatedAt}`,
    `- **扫描范围**：${totalSuites} 组实验、${totalMatches} 场对局、${allCandidates.length} 条原始候选事件`,
    `- **精选录屏队列**：${recordQueue.length} 场（覆盖全部 8 类镜头标签）`,
    '',
  ];
  for (const [cat, meta] of Object.entries(CATEGORY_META)) {
    const items = byCategory[cat] || [];
    md.push(`## ${meta.title}（\`${cat}\` — ${meta.desc}）`);
    md.push('');
    if (items.length === 0) {
      md.push('> 暂无候选命中。');
      md.push('');
      continue;
    }
    md.push('| ID | 评分 | 来源套件 | Seed | 模式 / 地图 | 目标小局 / 秒 | 阵容与高光说明 |');
    md.push('|---|---:|---|---|---|---:|---|');
    for (const it of items) {
      md.push(
        `| \`${it.id}\` | **${it.score}** | \`${it.sourceSuite}\` | \`${it.seed}\` | ${it.ruleset} / ${it.cell}px | R${it.targetRound ?? '-'} / ${it.targetEstSec ?? '-'}s | ${it.reason} |`
      );
    }
    md.push('');
  }
  const mdPath = path.join(opts.outDir, 'highlight_candidates.md');
  await fs.writeFile(mdPath, md.join('\n'), 'utf8');

  console.log(
    `[Highlight Miner] Scanned ${totalSuites} suites / ${totalMatches} matches -> ${recordQueue.length} top candidates across 8 categories.\n` +
    `  JSON: ${jsonPath}\n` +
    `  MD:   ${mdPath}`
  );
}

main().catch((err) => {
  console.error('[FATAL]', err);
  process.exitCode = 1;
});
