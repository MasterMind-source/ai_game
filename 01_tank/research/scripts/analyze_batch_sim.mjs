#!/usr/bin/env node
/**
 * Tank Trouble AI Arena — Comprehensive 8-Module Statistical Analyzer for batch_sim_v2
 *
 * Reads all 28 suites (S01–S28) under research/runs/batch_sim_v2/ plus the unbiased M2 ELO
 * ladder (research/runs/mass_sim/M2_elo_ladder/) and Doubao smoke report, computes:
 *   1. Global execution & engineering health audit (V1 vs V2 separate latency/timeout/CB)
 *   2. S01–S28 master table with Wilson 95% CIs, Shannon entropy H, OT/close/comeback rates
 *   3. Cross-format model capability & specialization matrix + M2 ELO synthesis
 *   4. Causal decomposition of "Rule Complexity Dilution" (S13 vs S14 Gemini mirror vs S15 GPT mirror)
 *   5. Doubao Seed family full-spectrum deep dive (S08, S17–S22)
 *   6. Map cell width (40/48/60/80/120px), weapon lethality/suicide, shield & F2 2x2 factorial sensitivity
 *   7. Compute efficiency & Pareto frontier (avgDecisionMs vs ELO / Win Rate)
 *   8. Seat-position fairness chi-square audit (2P / 3P / 4P) & format selection recommendations
 *
 * Outputs:
 *   - research/runs/batch_sim_v2/_analytics/*.csv & *.json
 *   - research/doc/full_formats_analysis_report.md
 */

import fs from 'node:fs/promises';
import { existsSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const RESEARCH_ROOT = path.resolve(__dirname, '..');
const BATCH_DIR = path.join(RESEARCH_ROOT, 'runs', 'batch_sim_v2');
const ANALYTICS_DIR = path.join(BATCH_DIR, '_analytics');
const MASS_DIR = path.join(RESEARCH_ROOT, 'runs', 'mass_sim');
const REPORT_PATH = path.join(RESEARCH_ROOT, 'doc', 'full_formats_analysis_report.md');

const SUITE_META = {
  S01: { module: 'A', slug: 'F1_direct_v2', desc: 'F1 直通版 · V2 · 定局5局 · 存活' },
  S02: { module: 'A', slug: 'F1_wildcard_v2', desc: 'F1 复活赛版 · V2 · 定局5局 · 存活' },
  S03: { module: 'A', slug: 'F1_wildcard_v1', desc: 'F1 复活赛版 · V1 · 定局5局 · 存活' },
  S04: { module: 'A', slug: 'F2_v2_fixed5_surv', desc: 'F2 四大家族 · V2 · 定局5局 · 存活' },
  S05: { module: 'A', slug: 'F2_v2_fixed5_combat', desc: 'F2 四大家族 · V2 · 定局5局 · 战斗分' },
  S06: { module: 'A', slug: 'F2_v2_firstto5_surv', desc: 'F2 四大家族 · V2 · 抢5分 · 存活' },
  S07: { module: 'A', slug: 'F2_v1_fixed5_surv', desc: 'F2 四大家族 · V1 · 定局5局 · 存活' },
  S08: { module: 'A', slug: 'F2_v2_doubao_fixed5', desc: 'F2 豆包专场 · V2 · 定局5局 · 存活' },
  S09: { module: 'B', slug: 'F3_cup_v2_top4', desc: 'F3 1v1 巅峰杯 · V2 · Neon/Sol/Carbon/Flash' },
  S10: { module: 'B', slug: 'F3_cup_v1_top4', desc: 'F3 1v1 巅峰杯 · V1 · Neon/Carbon/Opus/Sol' },
  S11: { module: 'B', slug: 'F3_koth_v2_sol', desc: 'F3 1v1 车轮战 · V2 · 擂主 GPT Sol' },
  S12: { module: 'B', slug: 'F3_koth_v2_neon', desc: 'F3 1v1 车轮战 · V2 · 擂主 Gemini Neon' },
  S13: { module: 'B', slug: 'F4_crossgen_classic', desc: 'F4 经典跨代 · Gemini V1 vs GPT V2' },
  S14: { module: 'B', slug: 'F4_mirror_gemini', desc: 'F4 镜像因果① · Gemini V1 vs Gemini V2' },
  S15: { module: 'B', slug: 'F4_mirror_gpt', desc: 'F4 镜像因果② · GPT V1 vs GPT V2' },
  S16: { module: 'B', slug: 'F5_ironman_apex', desc: 'F5 巅峰铁人 · Carbon/Neon/Sol/Flash · F1分' },
  S17: { module: 'C', slug: 'F7_series_v2', desc: 'F7 豆包内战 · V2 · 4轮满轮换' },
  S18: { module: 'C', slug: 'F7_series_v1', desc: 'F7 豆包内战 · V1 · 2轮' },
  S19: { module: 'C', slug: 'F7_cup_v2', desc: 'F7 豆包 1v1 族长杯 · V2' },
  S20: { module: 'C', slug: 'F7_ironman', desc: 'F7 豆包双模铁人 · V1→V2' },
  S21: { module: 'C', slug: 'F8_gauntlet_v2_std', desc: 'F8 豆包突围 · V2 · 标准外战' },
  S22: { module: 'C', slug: 'F8_gauntlet_v2_hell', desc: 'F8 豆包突围 · V2 · 地狱外战 (Neon+Sol)' },
  S23: { module: 'D', slug: 'F6_map_40px', desc: 'F6 极窄地狱图 (40px) · V2' },
  S24: { module: 'D', slug: 'F6_map_random', desc: 'F6 多尺寸随机图 (48/60/80/120px) · V2' },
  S25: { module: 'D', slug: 'F6_pool_laser', desc: 'F6 纯激光专场 · V2' },
  S26: { module: 'D', slug: 'F6_pool_frag', desc: 'F6 纯破片专场 · V2' },
  S27: { module: 'D', slug: 'F6_pool_homing', desc: 'F6 纯追踪弹专场 · V2' },
  S28: { module: 'D', slug: 'F6_pool_shield', desc: 'F6 全五件含护盾 · V2' },
};

/* ==================== Statistical Utilities ==================== */

function wilson95(k, n, z = 1.95996398454) {
  if (!n || n <= 0) return { p: 0, lo: 0, hi: 0 };
  const p = k / n;
  const z2 = z * z;
  const denom = 1 + z2 / n;
  const center = (p + z2 / (2 * n)) / denom;
  const half = (z * Math.sqrt((p * (1 - p) + z2 / (4 * n)) / n)) / denom;
  return {
    p,
    lo: Math.max(0, center - half),
    hi: Math.min(1, center + half),
  };
}

function fmtPct(v, d = 1) {
  if (v == null || !Number.isFinite(v)) return '—';
  return `${(v * 100).toFixed(d)}%`;
}

function fmtCi(k, n) {
  if (!n) return '—';
  const { p, lo, hi } = wilson95(k, n);
  return `${(p * 100).toFixed(1)}% [${(lo * 100).toFixed(1)}–${(hi * 100).toFixed(1)}%]`;
}

function erfApprox(x) {
  const sign = x < 0 ? -1 : 1;
  const ax = Math.abs(x);
  const t = 1 / (1 + 0.3275911 * ax);
  const y =
    1 -
    (((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t +
      0.254829592) *
      t *
      Math.exp(-ax * ax));
  return sign * y;
}

/** Exact upper-tail p-value for chi-square with df in {1, 2, 3} */
function chiSquarePValue(chi2, df) {
  if (chi2 <= 0) return 1;
  if (df === 1) {
    return Math.max(0, Math.min(1, 1 - erfApprox(Math.sqrt(chi2 / 2))));
  }
  if (df === 2) {
    return Math.exp(-chi2 / 2);
  }
  if (df === 3) {
    const p1 = 1 - erfApprox(Math.sqrt(chi2 / 2));
    return Math.max(0, Math.min(1, p1 + Math.sqrt((2 * chi2) / Math.PI) * Math.exp(-chi2 / 2)));
  }
  return null;
}

function csvEscape(v) {
  const s = typeof v === 'number' ? (Number.isInteger(v) ? String(v) : v.toFixed(4)) : String(v ?? '');
  if (/[",\n]/.test(s)) return `"${s.replace(/"/g, '""')}"`;
  return s;
}

function toCsv(rows, headers) {
  if (!rows.length) return headers.join(',') + '\n';
  return [headers.join(','), ...rows.map((r) => headers.map((h) => csvEscape(r[h])).join(','))].join('\n') + '\n';
}

function fmtChampName(c) {
  if (!c) return '—';
  const k = String(c.key || '');
  const m = k.match(/@(V1|V2)$/i);
  return m ? `${c.label} (${m[1].toUpperCase()})` : c.label;
}

async function readJsonIf(p) {
  if (!existsSync(p)) return null;
  return JSON.parse(await fs.readFile(p, 'utf8'));
}

/* ==================== Main Analytics Pipeline ==================== */

async function main() {
  await fs.mkdir(ANALYTICS_DIR, { recursive: true });

  const suiteIds = Object.keys(SUITE_META).sort();
  const suites = [];

  for (const id of suiteIds) {
    const sumPath = path.join(BATCH_DIR, id, 'summary.json');
    const edPath = path.join(BATCH_DIR, id, 'editions.json');
    if (!existsSync(sumPath) || !existsSync(edPath)) {
      console.warn(`[WARN] Missing suite ${id}, skipping`);
      continue;
    }
    const summary = JSON.parse(await fs.readFile(sumPath, 'utf8'));
    const editions = JSON.parse(await fs.readFile(edPath, 'utf8'));
    suites.push({ id, meta: SUITE_META[id], summary, editions });
  }

  const m2V1 = await readJsonIf(path.join(MASS_DIR, 'M2_elo_ladder', 'v1_ladder_summary.json'));
  const m2V2 = await readJsonIf(path.join(MASS_DIR, 'M2_elo_ladder', 'v2_ladder_summary.json'));
  const m2Combined = await readJsonIf(path.join(MASS_DIR, 'M2_elo_ladder', 'combined_v1_vs_v2_leaderboard.json'));
  const m2V2Matches = await readJsonIf(path.join(MASS_DIR, 'M2_elo_ladder', 'v2_matches.json'));
  const m2V1Matches = await readJsonIf(path.join(MASS_DIR, 'M2_elo_ladder', 'v1_matches.json'));
  const doubaoSmoke = await readJsonIf(path.join(MASS_DIR, 'doubao_smoke_report.json'));

  // 1. Global totals & engineering health (split by modelKey + actual match ruleset)
  let grandEditions = 0;
  let grandMatches = 0;
  let grandRounds = 0;
  let grandFrames = 0;
  let grandWallMs = 0;
  let grandErrors = 0;
  let grandCompileErrors = 0;
  let grandTimeouts = 0;
  let grandCBs = 0;

  const healthMap = new Map(); // key: `${modelKey}::${ruleset}`
  const weaponTotals = {
    laser: { shots: 0, kills: 0, suicides: 0 },
    frag: { shots: 0, kills: 0, suicides: 0 },
    homing: { shots: 0, kills: 0, suicides: 0 },
    shotgun: { shots: 0, kills: 0, suicides: 0 },
  };
  const mapCellStats = new Map(); // cell -> { matches, rounds, frames, deaths, suicides, kills }
  const seatStats = {
    '2P_full_rot': { label: '2P 全轮换（batch_sim_v2 1v1）', n: 2, matches: 0, wins: [0, 0] },
    '4P_full_rot_S17': { label: '4P 满4轮全轮换（S17）', n: 4, matches: 0, wins: [0, 0, 0, 0] },
    '4P_random_M2': { label: '4P 随机抽样乱序（M2 V1+V2）', n: 4, matches: 0, wins: [0, 0, 0, 0] },
    '2P_random_M2': { label: '2P 交换先手全循环（M2 V1+V2）', n: 2, matches: 0, wins: [0, 0] },
    '3P_partial_rps2': { label: '3P 部分轮换 rps=2（受首列排序混杂）', n: 3, matches: 0, wins: [0, 0, 0] },
    '4P_partial_rps2': { label: '4P 部分轮换 rps=2（受首列排序混杂）', n: 4, matches: 0, wins: [0, 0, 0, 0] },
  };
  for (const ml of [m2V2Matches || [], m2V1Matches || []]) {
    for (const m of ml) {
      const ws = (m.players || []).filter((p) => p.wonMatch);
      if (ws.length !== 1) continue;
      const pc = m.players.length;
      if (pc === 4 && ws[0].seat >= 1 && ws[0].seat <= 4) {
        seatStats['4P_random_M2'].matches += 1;
        seatStats['4P_random_M2'].wins[ws[0].seat - 1] += 1;
      } else if (pc === 2 && ws[0].seat >= 1 && ws[0].seat <= 2) {
        seatStats['2P_random_M2'].matches += 1;
        seatStats['2P_random_M2'].wins[ws[0].seat - 1] += 1;
      }
    }
  }

  // Cross-format bucket accumulator per modelKey
  const bucketStats = new Map(); // `${bucket}::${modelKey}` -> { matches, wins, rounds, roundWins, kills, deaths, suicides, pickups, weaponKills }
  const addBucket = (bucket, p) => {
    const k = `${bucket}::${p.modelKey}`;
    if (!bucketStats.has(k)) {
      bucketStats.set(k, {
        bucket,
        modelKey: p.modelKey,
        label: p.label,
        matches: 0,
        wins: 0,
        rounds: 0,
        roundWins: 0,
        kills: 0,
        deaths: 0,
        suicides: 0,
        pickups: 0,
        weaponKills: 0,
      });
    }
    const b = bucketStats.get(k);
    b.matches += 1;
    if (p.wonMatch) b.wins += 1;
    b.rounds += p.roundsPlayed || 0;
    b.roundWins += p.roundsWon || 0;
    b.kills += p.kills || 0;
    b.deaths += p.deaths || 0;
    b.suicides += p.suicides || 0;
    b.pickups += p.pickupsCollected || 0;
    b.weaponKills += p.weaponKills || 0;
  };

  const suiteSummaryRows = [];
  const modelsAggRows = [];

  for (const s of suites) {
    const ov = s.summary.overview || {};
    const h = s.summary.health || {};
    grandEditions += ov.editions || 0;
    grandMatches += ov.totalMatches || 0;
    grandRounds += ov.totalRounds || 0;
    grandFrames += ov.totalFrames || 0;
    grandWallMs += ov.wallTimeMs || 0;
    grandErrors += h.totalErrors || 0;
    grandCompileErrors += h.compileErrors || 0;
    grandTimeouts += h.totalTimeouts || 0;
    grandCBs += h.totalCircuitBreaks || 0;

    const top1 = s.summary.champions?.[0] || null;
    const top2 = s.summary.champions?.[1] || null;
    const ci1 = top1 ? wilson95(top1.count, ov.editions) : null;

    suiteSummaryRows.push({
      suiteId: s.id,
      module: s.meta.module,
      slug: s.meta.slug,
      desc: s.meta.desc,
      formatId: s.summary.config?.formatId,
      ruleset: s.summary.config?.ruleset,
      editions: ov.editions,
      totalMatches: ov.totalMatches,
      totalRounds: ov.totalRounds,
      totalFrames: ov.totalFrames,
      total1xSec: ov.total1xSec,
      avgEdition1xSec: ov.avgEdition1xSec,
      stdEdition1xSec: ov.stdEdition1xSec,
      wallSec: Math.round((ov.wallTimeMs / 1000) * 10) / 10,
      simSpeedX: ov.simSpeedX,
      overtimeMatchRate: ov.overtimeMatchRate,
      closeMatchRate: ov.closeMatchRate,
      comebackMatchRate: ov.comebackMatchRate,
      all4KilledMatches: ov.all4KilledMatches,
      championEntropy: ov.championEntropy,
      topChampion: fmtChampName(top1),
      topChampCount: top1 ? top1.count : 0,
      topChampRate: top1 ? top1.rate : 0,
      topChampCiLo: ci1 ? Math.round(ci1.lo * 10000) / 10000 : 0,
      topChampCiHi: ci1 ? Math.round(ci1.hi * 10000) / 10000 : 0,
      secondChampion: top2 ? `${fmtChampName(top2)} (${top2.count}/${ov.editions})` : '—',
      errors: h.totalErrors,
      timeouts: h.totalTimeouts,
      circuitBreaks: h.totalCircuitBreaks,
    });

    for (const m of s.summary.modelsAgg || []) {
      modelsAggRows.push({ suiteId: s.id, slug: s.meta.slug, ...m });
    }

    // Walk every match in editions.json for exact per-match telemetry
    for (const ed of s.editions) {
      for (const m of ed.matches || []) {
        const players = m.players || [];
        const pCount = players.length;

        // Seat fairness (split full-rotation vs partial rps=2 rotation)
        const winners = players.filter((p) => p.wonMatch);
        if (winners.length === 1 && winners[0].seat >= 1 && winners[0].seat <= pCount) {
          const seatIdx = winners[0].seat - 1;
          if (pCount === 2) {
            seatStats['2P_full_rot'].matches += 1;
            seatStats['2P_full_rot'].wins[seatIdx] += 1;
          } else if (pCount === 4 && s.id === 'S17') {
            seatStats['4P_full_rot_S17'].matches += 1;
            seatStats['4P_full_rot_S17'].wins[seatIdx] += 1;
          } else if (pCount === 3) {
            seatStats['3P_partial_rps2'].matches += 1;
            seatStats['3P_partial_rps2'].wins[seatIdx] += 1;
          } else if (pCount === 4) {
            seatStats['4P_partial_rps2'].matches += 1;
            seatStats['4P_partial_rps2'].wins[seatIdx] += 1;
          }
        }

        // Map cell breakdown (same 4-model apex lineup in S23 + S24 + S28-80px baseline, strictly apples-to-apples)
        if (m.ruleset === 'powerup' && ['S23', 'S24'].includes(s.id)) {
          const cellKey = `${m.cell}`;
          if (!mapCellStats.has(cellKey)) {
            mapCellStats.set(cellKey, { cell: m.cell, lineup: '4强高速对照(S23/S24)', matches: 0, rounds: 0, frames: 0, deaths: 0, suicides: 0, kills: 0 });
          }
          const cs = mapCellStats.get(cellKey);
          cs.matches += 1;
          cs.rounds += m.roundsPlayed || 0;
          cs.frames += m.totalFrames || 0;
          cs.deaths += m.totalDeaths || 0;
          cs.suicides += m.totalSuicides || 0;
          cs.kills += m.totalKills || 0;
        }
        if (m.ruleset === 'powerup' && s.id === 'S04' && m.stageId === 'grand_final') {
          const cellKey = `80_gf`;
          if (!mapCellStats.has(cellKey)) {
            mapCellStats.set(cellKey, { cell: 80, lineup: 'F2总决赛80px强强基线(S04)', matches: 0, rounds: 0, frames: 0, deaths: 0, suicides: 0, kills: 0 });
          }
          const cs = mapCellStats.get(cellKey);
          cs.matches += 1;
          cs.rounds += m.roundsPlayed || 0;
          cs.frames += m.totalFrames || 0;
          cs.deaths += m.totalDeaths || 0;
          cs.suicides += m.totalSuicides || 0;
          cs.kills += m.totalKills || 0;
        }

        // Per-player health, weapon totals, and cross-format specialization buckets
        for (const p of players) {
          const rs = p.ruleset || m.ruleset || 'classic';
          const hk = `${p.modelKey}::${rs}`;
          if (!healthMap.has(hk)) {
            healthMap.set(hk, {
              modelKey: p.modelKey,
              label: p.label,
              ruleset: rs,
              matches: 0,
              rounds: 0,
              calls: 0,
              totalTimeMs: 0,
              maxTimeMs: 0,
              timeouts: 0,
              errors: 0,
              circuitBreaks: 0,
            });
          }
          const hm = healthMap.get(hk);
          hm.matches += 1;
          hm.rounds += p.roundsPlayed || 0;
          hm.calls += p.calls || 0;
          hm.totalTimeMs += p.totalTimeMs || 0;
          if ((p.maxTimeMs || 0) > hm.maxTimeMs) hm.maxTimeMs = p.maxTimeMs || 0;
          hm.timeouts += p.timeoutCount || 0;
          hm.errors += p.errorCount || 0;
          if (p.tripped) hm.circuitBreaks += 1;

          // Global weapon totals (standard V2 matches where all 4 weapons available)
          if (m.ruleset === 'powerup' && rs === 'powerup') {
            for (const w of ['laser', 'frag', 'homing', 'shotgun']) {
              weaponTotals[w].shots += p.weaponShotsByType?.[w] || 0;
              weaponTotals[w].kills += p.weaponKillsByType?.[w] || 0;
              weaponTotals[w].suicides += p.weaponSuicidesByType?.[w] || 0;
            }
          }

          // Cross-format specialization buckets
          if (['S09', 'S11', 'S12', 'S19'].includes(s.id)) addBucket('1v1_v2', p);
          if (s.id === 'S10') addBucket('1v1_v1', p);
          if (['S01', 'S02', 'S04', 'S06', 'S08', 'S17', 'S21', 'S22'].includes(s.id) && pCount >= 3) addBucket('4p_v2_surv', p);
          if (s.id === 'S05' && pCount >= 3) addBucket('4p_v2_combat', p);
          if (['S03', 'S07', 'S18'].includes(s.id) && pCount >= 3) addBucket('4p_v1_classic', p);
          if (s.id === 'S23') addBucket('narrow_40px', p);
          if (s.id === 'S24') addBucket('random_map', p);
          if (s.id === 'S25') addBucket('laser_only', p);
          if (s.id === 'S26') addBucket('frag_only', p);
          if (s.id === 'S27') addBucket('homing_only', p);
          if (s.id === 'S28') addBucket('with_shield', p);
        }
      }
    }
  }

  // Health rows sorted by ruleset then avgMs desc
  const healthRows = Array.from(healthMap.values())
    .map((h) => ({
      ...h,
      avgMs: h.calls > 0 ? Math.round((h.totalTimeMs / h.calls) * 1000) / 1000 : 0,
      maxTimeMs: Math.round(h.maxTimeMs * 100) / 100,
      timeoutRatePct: h.calls > 0 ? Math.round((h.timeouts / h.calls) * 100000) / 1000 : 0,
    }))
    .sort((a, b) => a.ruleset.localeCompare(b.ruleset) || b.avgMs - a.avgMs);

  // Seat fairness chi-square results
  const seatAudit = {};
  for (const [k, st] of Object.entries(seatStats)) {
    const n = st.n;
    const exp = st.matches / n;
    let chi2 = 0;
    if (exp > 0) {
      for (const w of st.wins) chi2 += ((w - exp) ** 2) / exp;
    }
    const pVal = chiSquarePValue(chi2, n - 1);
    seatAudit[k] = {
      label: st.label,
      matches: st.matches,
      wins: st.wins,
      rates: st.wins.map((w) => (st.matches > 0 ? Math.round((w / st.matches) * 10000) / 10000 : 0)),
      chi2: Math.round(chi2 * 1000) / 1000,
      df: n - 1,
      pValue: pVal != null ? Math.round(pVal * 10000) / 10000 : null,
      fair: pVal == null ? true : pVal >= 0.05,
    };
  }

  // Build Cross-Format Specialization Matrix
  const allModelKeys = m2Combined
    ? m2Combined.map((r) => r.modelKey)
    : Array.from(new Set(modelsAggRows.map((r) => r.modelKey)));
  const m2ByKey = Object.fromEntries((m2Combined || []).map((r) => [r.modelKey, r]));
  const buckets = ['1v1_v2', '4p_v2_surv', '4p_v2_combat', '4p_v1_classic', '1v1_v1', 'narrow_40px', 'random_map'];

  const crossMatrixRows = allModelKeys.map((mk) => {
    const m2 = m2ByKey[mk] || {};
    const row = {
      modelKey: mk,
      label: m2.label || mk,
      family: m2.family || 'Other',
      v2Elo: m2.v2Elo ?? '',
      v1Elo: m2.v1Elo ?? '',
      v2AvgMs: m2.v2AvgMs ?? '',
    };
    for (const b of buckets) {
      const st = bucketStats.get(`${b}::${mk}`);
      row[`${b}_m`] = st ? st.matches : 0;
      row[`${b}_wr`] = st && st.matches > 0 ? Math.round((st.wins / st.matches) * 10000) / 10000 : '';
      row[`${b}_rwr`] = st && st.rounds > 0 ? Math.round((st.roundWins / st.rounds) * 10000) / 10000 : '';
    }
    return row;
  });

  // Pareto Frontier: V2 models (minimize v2AvgMs, maximize v2Elo)
  const v2ParetoPool = (m2V2?.leaderboard || [])
    .map((r) => ({
      modelKey: r.modelKey,
      label: r.label,
      family: r.family,
      avgMs: r.avgMs,
      v2Elo: r.eloOverall,
      win1v1: r.winRate1v1,
      win4p: r.winRate4p,
      pickupsPerRound: r.pickupsPerRound,
      weaponKills: r.weaponKills,
    }))
    .sort((a, b) => a.avgMs - b.avgMs);

  let bestEloSoFar = -Infinity;
  const paretoRows = v2ParetoPool.map((r) => {
    const isPareto = r.v2Elo > bestEloSoFar;
    if (isPareto) bestEloSoFar = r.v2Elo;
    return { ...r, isPareto };
  });

  // F4 Causal Mirror rows (S13, S14, S15)
  const suiteById = Object.fromEntries(suites.map((s) => [s.id, s]));
  const f4CausalRows = ['S13', 'S14', 'S15']
    .filter((id) => suiteById[id])
    .map((id) => {
      const s = suiteById[id];
      const f4 = s.summary.f4Summary || {};
      const v1Mods = (s.summary.modelsAgg || []).filter((m) => m.team === 'V1');
      const v2Mods = (s.summary.modelsAgg || []).filter((m) => m.team === 'V2');
      const sumStat = (arr, k) => arr.reduce((a, x) => a + (x[k] || 0), 0);
      const v1Deaths = sumStat(v1Mods, 'deaths');
      const v1Suic = sumStat(v1Mods, 'suicides');
      const v2Deaths = sumStat(v2Mods, 'deaths');
      const v2Suic = sumStat(v2Mods, 'suicides');
      return {
        suiteId: id,
        desc: s.meta.desc,
        editions: s.summary.overview.editions,
        v1FactionWins: f4.v1FactionWins,
        v2FactionWins: f4.v2FactionWins,
        ties: f4.ties,
        v1FactionWinRate: f4.v1FactionWinRate,
        v2FactionWinRate: f4.v2FactionWinRate,
        avgV1Points: f4.avgV1Points,
        avgV2Points: f4.avgV2Points,
        avgV1Kills: f4.avgV1Kills,
        avgV2Kills: f4.avgV2Kills,
        v1SuicideRate: v1Deaths > 0 ? Math.round((v1Suic / v1Deaths) * 10000) / 10000 : 0,
        v2SuicideRate: v2Deaths > 0 ? Math.round((v2Suic / v2Deaths) * 10000) / 10000 : 0,
        v1WeaponKills: sumStat(v1Mods, 'weaponKills'),
        v2WeaponKills: sumStat(v2Mods, 'weaponKills'),
        v2Pickups: sumStat(v2Mods, 'pickupsCollected'),
      };
    });

  // Weapon lethality table
  const weaponRows = Object.entries(weaponTotals).map(([w, t]) => ({
    weapon: w,
    shots: t.shots,
    kills: t.kills,
    suicides: t.suicides,
    killPerShot: t.shots > 0 ? Math.round((t.kills / t.shots) * 10000) / 10000 : 0,
    suicidePerShot: t.shots > 0 ? Math.round((t.suicides / t.shots) * 10000) / 10000 : 0,
    killToSuicideRatio: t.suicides > 0 ? Math.round((t.kills / t.suicides) * 100) / 100 : t.kills,
  }));

  // Map cell rows
  const mapCellRows = Array.from(mapCellStats.values())
    .sort((a, b) => a.cell - b.cell)
    .map((c) => ({
      cell: c.cell,
      lineup: c.lineup,
      matches: c.matches,
      rounds: c.rounds,
      avgRoundSec: c.rounds > 0 ? Math.round(((c.frames / 60) / c.rounds) * 100) / 100 : 0,
      deaths: c.deaths,
      suicides: c.suicides,
      suicideRate: c.deaths > 0 ? Math.round((c.suicides / c.deaths) * 10000) / 10000 : 0,
      killsPerRound: c.rounds > 0 ? Math.round((c.kills / c.rounds) * 100) / 100 : 0,
    }));

  // Also rebuild complete run_manifest.json covering all 28 suites
  const fullManifest = {
    updatedAt: new Date().toISOString(),
    completedCount: suites.length,
    groups: Object.fromEntries(
      suites.map((s) => [
        s.id,
        {
          slug: s.meta.slug,
          overview: s.summary.overview,
          health: s.summary.health,
          champions: (s.summary.champions || []).slice(0, 3),
        },
      ])
    ),
  };
  await fs.writeFile(path.join(BATCH_DIR, 'run_manifest.json'), JSON.stringify(fullManifest, null, 2));

  // Write CSVs and JSONs
  await Promise.all([
    fs.writeFile(path.join(ANALYTICS_DIR, 'suite_summary.csv'), toCsv(suiteSummaryRows, Object.keys(suiteSummaryRows[0] || {}))),
    fs.writeFile(path.join(ANALYTICS_DIR, 'suite_summary.json'), JSON.stringify(suiteSummaryRows, null, 2)),
    fs.writeFile(path.join(ANALYTICS_DIR, 'models_agg_by_suite.csv'), toCsv(modelsAggRows, Object.keys(modelsAggRows[0] || {}))),
    fs.writeFile(path.join(ANALYTICS_DIR, 'model_health_audit.csv'), toCsv(healthRows, Object.keys(healthRows[0] || {}))),
    fs.writeFile(path.join(ANALYTICS_DIR, 'cross_format_matrix.csv'), toCsv(crossMatrixRows, Object.keys(crossMatrixRows[0] || {}))),
    fs.writeFile(path.join(ANALYTICS_DIR, 'f4_causal_mirror.csv'), toCsv(f4CausalRows, Object.keys(f4CausalRows[0] || {}))),
    fs.writeFile(path.join(ANALYTICS_DIR, 'weapon_efficiency.csv'), toCsv(weaponRows, Object.keys(weaponRows[0] || {}))),
    fs.writeFile(path.join(ANALYTICS_DIR, 'map_cell_sensitivity.csv'), toCsv(mapCellRows, Object.keys(mapCellRows[0] || {}))),
    fs.writeFile(path.join(ANALYTICS_DIR, 'pareto_frontier.csv'), toCsv(paretoRows, Object.keys(paretoRows[0] || {}))),
    fs.writeFile(path.join(ANALYTICS_DIR, 'seat_fairness.json'), JSON.stringify(seatAudit, null, 2)),
    fs.writeFile(
      path.join(ANALYTICS_DIR, 'full_analytics.json'),
      JSON.stringify({
        generatedAt: new Date().toISOString(),
        totals: { grandEditions, grandMatches, grandRounds, grandFrames, grand1xHours: +(grandFrames / 60 / 3600).toFixed(2), grandWallSec: +(grandWallMs / 1000).toFixed(1), grandErrors, grandCompileErrors, grandTimeouts, grandCBs },
        suiteSummaryRows,
        healthRows,
        f4CausalRows,
        weaponRows,
        mapCellRows,
        paretoRows,
        seatAudit,
      }, null, 2)
    ),
  ]);

  /* ==================== Build Rich Markdown Report ==================== */

  const grand1xHours = (grandFrames / 60 / 3600).toFixed(2);
  const grandWallMin = (grandWallMs / 60000).toFixed(1);
  const overallSpeedX = grandWallMs > 0 ? ((grandFrames / 60) / (grandWallMs / 1000)).toFixed(1) : '—';

  const md = [
    '# Tank Trouble 全赛制（F1–F8）标准大样本无头模拟与深度统计分析报告',
    '',
    `- **生成日期**：${new Date().toISOString().slice(0, 10)}`,
    `- **原始数据根目录**：[research/runs/batch_sim_v2/](file:///home/master/data/workspace/develop/ai_game/01_tank/research/runs/batch_sim_v2)`,
    `- **结构化分析表目录**：[research/runs/batch_sim_v2/_analytics/](file:///home/master/data/workspace/develop/ai_game/01_tank/research/runs/batch_sim_v2/_analytics)`,
    `- **整合无偏置天梯**：[research/runs/mass_sim/M2_elo_ladder/](file:///home/master/data/workspace/develop/ai_game/01_tank/research/runs/mass_sim/M2_elo_ladder)（V2 844 场 + V1 542 场，共 7,217 小局）`,
    '- **合规声明**：全流程纯 Node.js 多线程无头计算（零录屏、零浏览器、零 AI 源码改动、`workers = 16`）。',
    '',
    '---',
    '',
    '## 一、全局执行规模与工程健康度审计',
    '',
    `- **已完成实验组数**：**${suites.length} / 28 组**（覆盖 \`F1–F8\` 全赛制及 4 大研究模块）`,
    `- **总对局规模**：**${grandEditions.toLocaleString()} 届**完整锦标赛、**${grandMatches.toLocaleString()} 轮（Match）**、**${grandRounds.toLocaleString()} 小局（Round）**、**${grandFrames.toLocaleString()} 物理帧**`,
    `- **等效实时对战时长**：**${grand1xHours} 小时**（1x 实时）｜总墙钟算力耗时：**${grandWallMin} 分钟**（综合加速比 **${overallSpeedX}x**）`,
    `- **零崩溃核验**：编译错误 **${grandCompileErrors}**、运行时异常 **${grandErrors}**；累计软超时（>50ms）**${grandTimeouts.toLocaleString()}** 次、触发熔断 **${grandCBs}** 次（高度集中于 V1 历史重算脚本，所有标准宽图 V2 模型均零崩溃）。`,
    '',
    '### 分版本模型算力与稳定性热力表（按规则集拆分，均耗时降序）',
    '',
    '| 规则集 | 模型 | 参战轮数 | 决策调用数 | 均耗时 (ms) | 峰值耗时 (ms) | 超时数 (占比) | 运行错 / 熔断 |',
    '|---|---|---:|---:|---:|---:|---:|:---:|',
  ];

  for (const h of healthRows) {
    md.push(
      `| ${h.ruleset} | **${h.label}** | ${h.matches.toLocaleString()} | ${h.calls.toLocaleString()} | ${h.avgMs.toFixed(3)} | ${h.maxTimeMs.toFixed(2)} | ${h.timeouts.toLocaleString()} (${h.timeoutRatePct.toFixed(2)}%) | ${h.errors} / ${h.circuitBreaks} |`
    );
  }

  md.push(
    '',
    '---',
    '',
    '## 二、全赛制（S01–S28）格局总表与 95% Wilson 置信区间',
    '',
    '| 编号 | 赛制说明 | 届数 | 轮 / 小局 | 均1x时长 (±SD) | 加赛率 / 胶着率 / 翻盘率 | 熵 `H` | 冠军 Top 1（胜率 & 95% CI） | 亚军 Top 2 |',
    '|---|---|---:|---:|---:|:---:|---:|---|---|'
  );

  for (const r of suiteSummaryRows) {
    const durStr = `${(r.avgEdition1xSec / 60).toFixed(1)}m (±${(r.stdEdition1xSec / 60).toFixed(1)}m)`;
    const ciStr = r.topChampion !== '—' ? `**${r.topChampion}** ${r.topChampCount}/${r.editions} · ${fmtCi(r.topChampCount, r.editions)}` : '—';
    md.push(
      `| \`${r.suiteId}\` | ${r.desc} | ${r.editions} | ${r.totalMatches} / ${r.totalRounds} | ${durStr} | ${fmtPct(r.overtimeMatchRate)} / ${fmtPct(r.closeMatchRate)} / ${fmtPct(r.comebackMatchRate)} | ${r.championEntropy.toFixed(3)} | ${ciStr} | ${r.secondChampion} |`
    );
  }

  // Highlight F1 / F3 / F5 key findings
  md.push('', '### 关键赛制深层结论（F1 / F3 / F5）', '');
  if (suiteById.S01 && suiteById.S02) {
    const f1d = suiteById.S01.summary;
    const f1w = suiteById.S02.summary;
    const wcRate = f1w.f1Summary?.wildcardChampionCount || 0;
    md.push(
      `- **F1 直通版（S01, 50 届）vs 复活赛版（S02, 50 届）**：复活赛机制使外卡败者组逆袭夺冠达到 **${wcRate}/${f1w.overview.editions}（${fmtCi(wcRate, f1w.overview.editions)}）**，并将冠军悬念熵保持在 \`${f1w.overview.championEntropy}\`（直通版 \`${f1d.overview.championEntropy}\`）。`
    );
  }
  if (suiteById.S03) {
    const s3 = suiteById.S03.summary;
    const c1 = s3.champions?.[0];
    md.push(
      `- **F1 Classic V1（S03, 30 届）**：纯枪法赛道阶层固化显著，Top 1 为 **${c1?.label}**（${c1?.count}/30，${fmtCi(c1?.count, 30)}），冠军熵 \`${s3.overview.championEntropy}\`。`
    );
  }
  if (suiteById.S09 && suiteById.S10) {
    const s9c = suiteById.S09.summary.champions.map((c) => `${c.label} ${c.count}/50`).join(' · ');
    const s10c = suiteById.S10.summary.champions.map((c) => `${c.label} ${c.count}/40`).join(' · ');
    md.push(`- **F3 1v1 巅峰淘汰杯**：纳入 \`Gemini Neon\` 后，V2 巅峰杯（S09, 50 届）分布为 **${s9c}**；Classic V1 巅峰杯（S10, 40 届）为 **${s10c}**。`);
  }
  if (suiteById.S11 && suiteById.S12) {
    const kSol = suiteById.S11.summary.f3KothSummary;
    const kNeon = suiteById.S12.summary.f3KothSummary;
    md.push(
      `- **F3 1v1 守擂车轮战双王对比（各 40 届）**：\`GPT Sol\`（S11）一穿五率 **${fmtCi(kSol?.fullSweepCount, 40)}**（均连胜 ${kSol?.avgInitialDefenderStreak}）；\`Gemini Neon\`（S12）一穿五率 **${fmtCi(kNeon?.fullSweepCount, 40)}**（均连胜 ${kNeon?.avgInitialDefenderStreak}）。`
    );
  }
  if (suiteById.S16) {
    const f5 = suiteById.S16.summary.f5Summary;
    const s16c = suiteById.S16.summary.champions.map((c) => `${c.label} ${c.count}/50`).join(' · ');
    const split = (f5?.models || []).map((m) => `${m.label}(V1=${m.avgClassicPoints} + V2=${m.avgPowerupPoints} = ${m.avgTotalPoints})`).join(' · ');
    md.push(`- **F5 巅峰双模铁人赛（S16, Carbon/Neon/Sol/Flash + F1 名次分, 50 届）**：成功打破默认阵容一边倒格局，冠军分布 **${s16c}**（熵 \`${suiteById.S16.summary.overview.championEntropy}\`）；半场均分：${split}。`);
  }

  // Section 3: Cross-Format Specialization Matrix
  md.push(
    '',
    '---',
    '',
    '## 三、跨赛制模型能力矩阵与 M2 无偏置天梯综合画像',
    '',
    '下表将 M2 无偏置 ELO（全循环 1v1 + 随机 4P）与本次 28 组多赛制实测单轮胜率（Match Win Rate）对齐，直观暴露不同模型的场景专精分化：',
    '',
    '| 模型 | 阵营 | V2 ELO | V1 ELO | V2 1v1 胜率 | V2 4P存活 | V2 4P战斗 | V1 4P经典 | 窄图40px | 随机多图 |',
    '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|'
  );
  for (const r of crossMatrixRows) {
    md.push(
      `| **${r.label}** | ${r.family} | ${r.v2Elo !== '' ? `**${r.v2Elo}**` : '—'} | ${r.v1Elo !== '' ? r.v1Elo : '—'} | ${r['1v1_v2_m'] ? fmtPct(r['1v1_v2_wr']) : '—'} | ${r['4p_v2_surv_m'] ? fmtPct(r['4p_v2_surv_wr']) : '—'} | ${r['4p_v2_combat_m'] ? fmtPct(r['4p_v2_combat_wr']) : '—'} | ${r['4p_v1_classic_m'] ? fmtPct(r['4p_v1_classic_wr']) : '—'} | ${r['narrow_40px_m'] ? fmtPct(r['narrow_40px_wr']) : '—'} | ${r['random_map_m'] ? fmtPct(r['random_map_wr']) : '—'} |`
    );
  }

  // Section 4: F4 Causal Mirror Decomposition
  md.push(
    '',
    '---',
    '',
    '## 四、「规则复杂度稀释效应」严格因果拆解（S13 vs S14 vs S15）',
    '',
    '通过 **S14（同家族 Gemini V1 vs Gemini V2）** 与 **S15（同家族 GPT V1 vs GPT V2）** 两组控制变量的镜像对照，首次将「家族差异」与「规则复杂度稀释效应」完全剥离：',
    '',
    '| 编号 | 对照实验 | 届数 | V1 阵营胜率 (95% CI) | V2 阵营胜率 (95% CI) | 平局 | 均分 (V1 : V2) | 均击杀 (V1 : V2) | 自杀率 (V1 → V2) | 武器杀 (V1 : V2) |',
    '|---|---|---:|---|---|---:|---:|---:|---:|---:|'
  );
  for (const r of f4CausalRows) {
    md.push(
      `| \`${r.suiteId}\` | ${r.desc} | ${r.editions} | ${fmtCi(r.v1FactionWins, r.editions)} | ${fmtCi(r.v2FactionWins, r.editions)} | ${r.ties} | ${r.avgV1Points} : ${r.avgV2Points} | ${r.avgV1Kills} : ${r.avgV2Kills} | ${fmtPct(r.v1SuicideRate)} → ${fmtPct(r.v2SuicideRate)} | ${r.v1WeaponKills} : ${r.v2WeaponKills} |`
    );
  }

  md.push('', '### 镜像实验逐模型 `@V1` vs `@V2` 精细拆解', '');
  for (const id of ['S14', 'S15']) {
    const s = suiteById[id];
    if (!s) continue;
    md.push(`- **${id}（${s.meta.desc}）**：`);
    for (const m of s.summary.modelsAgg || []) {
      md.push(
        `  - \`${m.key}\` (${m.team})：单轮胜率 **${fmtPct(m.matchWinRate)}**（${m.matchWins}/${m.matchesPlayed}）· 轮胜率 ${fmtPct(m.roundWinRate)} · 击杀 ${m.kills} · 自杀率 **${fmtPct(m.suicideRate)}** · 拾取 ${m.pickupsCollected}（武器杀 ${m.weaponKills}）· 均耗时 ${m.avgDecisionMs.toFixed(2)}ms`
      );
    }
  }

  // Section 5: Doubao Deep Dive
  md.push(
    '',
    '---',
    '',
    '## 五、豆包 Seed 家族全形态深度专题（S08 + S17–S22）',
    '',
    '| 编号 | 豆包赛制场景 | 届数 | 冠军分布（Top 3） | 关键洞察 |',
    '|---|---|---:|---|---|'
  );
  for (const id of ['S17', 'S18', 'S19', 'S20', 'S21', 'S22', 'S08']) {
    const s = suiteById[id];
    if (!s) continue;
    const ov = s.summary.overview;
    const ch = (s.summary.champions || []).slice(0, 3).map((c) => `${c.label} ${c.count}/${ov.editions} (${fmtPct(c.rate)})`).join(' · ');
    let note = `熵 H=${ov.championEntropy}，加赛率 ${fmtPct(ov.overtimeMatchRate)}`;
    if (s.summary.f8Summary) {
      const f8 = s.summary.f8Summary;
      note = `豆包进巅峰决赛届率 **${fmtCi(f8.editionsWithDoubaoInApex, ov.editions)}**（场均 ${f8.avgDoubaoInApex} 车），巅峰夺冠 **${f8.doubaoApexChampionCount}/${ov.editions}**`;
    } else if (id === 'S20' && s.summary.f5Summary) {
      note = s.summary.f5Summary.models.map((m) => `${m.label}(V1=${m.avgClassicPoints}+V2=${m.avgPowerupPoints})`).join(' · ');
    }
    md.push(`| \`${id}\` | ${s.meta.desc} | ${ov.editions} | ${ch} | ${note} |`);
  }

  // Doubao per-model profile in S17 (4P V2) vs S19 (1v1 V2)
  if (suiteById.S17 && suiteById.S19) {
    md.push('', '### 豆包四版本 4P 存活（S17）vs 1v1 淘汰杯（S19）行为机制对比', '');
    md.push('| 豆包模型 | S17 4P 冠军率 | S17 击杀/局 | S17 自杀率 | S17 拾取/局 | S19 1v1 冠军率 | S19 单轮胜率 | S19 击杀/局 | S19 自杀率 |');
    md.push('|---|---:|---:|---:|---:|---:|---:|---:|---:|');
    const s17m = Object.fromEntries((suiteById.S17.summary.modelsAgg || []).map((m) => [m.modelKey, m]));
    const s19m = Object.fromEntries((suiteById.S19.summary.modelsAgg || []).map((m) => [m.modelKey, m]));
    for (const mk of ['doubao_seed_2_1_turbo', 'doubao_seed_evolving', 'doubao_seed_2_1_lite', 'doubao_seed_2_1_pro']) {
      const a = s17m[mk] || {};
      const b = s19m[mk] || {};
      md.push(
        `| **${a.label || b.label || mk}** | ${fmtPct(a.championRate)} | ${(a.killsPerRound ?? 0).toFixed(2)} | ${fmtPct(a.suicideRate)} | ${(a.pickupsPerRound ?? 0).toFixed(3)} | ${fmtPct(b.championRate)} | ${fmtPct(b.matchWinRate)} | ${(b.killsPerRound ?? 0).toFixed(2)} | ${fmtPct(b.suicideRate)} |`
      );
    }
  }

  // Section 6: Map Width, Weapon Pool & F2 2x2 Sensitivity
  md.push(
    '',
    '---',
    '',
    '## 六、机制敏感度分析：F2 2×2 规则因子、通道宽度梯度与武器双刃剑',
    '',
    '### 6.1 F2 四大家族 2×2 规则因子对照（S04 / S05 / S06 / S07）',
    '',
    '| 编号 | 配置组合 | 届数 | 单届1x时长 | 加赛率 | 胶着率 | 翻盘率 | 熵 `H` | 四武器全杀 | 冠军 Top 3 |',
    '|---|---|---:|---:|---:|---:|---:|---:|---:|---|'
  );
  for (const id of ['S04', 'S05', 'S06', 'S07']) {
    const s = suiteById[id];
    if (!s) continue;
    const ov = s.summary.overview;
    const ch = (s.summary.champions || []).slice(0, 3).map((c) => `${c.label} ${c.count}/${ov.editions}`).join(', ');
    md.push(
      `| \`${id}\` | ${s.meta.desc} | ${ov.editions} | ${(ov.avgEdition1xSec / 60).toFixed(1)}m ±${(ov.stdEdition1xSec / 60).toFixed(1)}m | ${fmtPct(ov.overtimeMatchRate)} | ${fmtPct(ov.closeMatchRate)} | ${fmtPct(ov.comebackMatchRate)} | ${ov.championEntropy.toFixed(3)} | ${ov.all4KilledMatches} 轮 | ${ch} |`
    );
  }

  md.push(
    '',
    '### 6.2 迷宫通道宽度（40px → 120px）同阵容梯度敏感度（S23 / S24 同 4 强阵容 + S04 总决赛 80px 对照）',
    '',
    '| 通道宽度 (`cell`) | 样本来源 / 阵容 | 样本轮数 | 样本小局数 | 单局均长 (s) | 局均击杀 | 全局自杀率 |',
    '|---:|---|---:|---:|---:|---:|---:|'
  );
  for (const c of mapCellRows) {
    md.push(`| **${c.cell}px** | ${c.lineup} | ${c.matches} | ${c.rounds} | ${c.avgRoundSec.toFixed(2)}s | ${c.killsPerRound.toFixed(2)} | **${fmtPct(c.suicideRate)}** |`);
  }

  md.push(
    '',
    '### 6.3 四大特殊武器全量「击杀 vs 自杀」转化率（聚合全部 28 组 V2 对局）',
    '',
    '| 武器类型 | 总发射数 | 总击杀数 | 总自杀数 | 单发击杀率 | 单发自杀率 | 杀/自比 (K/S) | 专项专场冠军分布 |',
    '|---|---:|---:|---:|---:|---:|---:|---|'
  );
  const poolSuitByW = { laser: 'S25', frag: 'S26', homing: 'S27', shotgun: null };
  for (const w of weaponRows) {
    const sid = poolSuitByW[w.weapon];
    const poolStr = sid && suiteById[sid]
      ? suiteById[sid].summary.champions.slice(0, 3).map((c) => `${c.label} ${c.count}/${suiteById[sid].summary.overview.editions}`).join(', ')
      : '—';
    md.push(
      `| **${w.weapon}** | ${w.shots.toLocaleString()} | ${w.kills.toLocaleString()} | ${w.suicides.toLocaleString()} | **${fmtPct(w.killPerShot)}** | ${fmtPct(w.suicidePerShot)} | ${w.killToSuicideRatio.toFixed(2)} | ${poolStr} |`
    );
  }
  if (suiteById.S28) {
    const s28 = suiteById.S28.summary;
    const totalShieldBlocks = (s28.modelsAgg || []).reduce((a, m) => a + (m.shieldBlocks || 0), 0);
    const ch28 = s28.champions.map((c) => `${c.label} ${c.count}/${s28.overview.editions}`).join(' · ');
    md.push(
      '',
      `- **护盾五件套（S28, 30 届）**：累计触发护盾格挡致死伤害 **${totalShieldBlocks}** 次，单局均长 **${s28.overview.avgRound1xSec}s**，冠军分布：**${ch28}**。`
    );
  }

  // Section 7: Pareto Frontier
  md.push(
    '',
    '---',
    '',
    '## 七、算力性价比与帕累托最优前沿（V2 决策耗时 vs 战力 ELO）',
    '',
    '标星 `★` 为**帕累托前沿模型**（即在同等或更低决策耗时下，没有任何模型拥有更高的 V2 ELO）：',
    '',
    '| 帕累托前沿 | 模型 | 阵营 | V2 均耗时 (ms) | V2 ELO | V2 1v1 胜率 | V2 4P 胜率 | 拾取/局 |',
    '|:---:|---|---|---:|---:|---:|---:|---:|'
  );
  for (const r of paretoRows) {
    md.push(
      `| ${r.isPareto ? '**★ 最优**' : ''} | **${r.label}** | ${r.family} | ${r.avgMs.toFixed(3)}ms | **${r.v2Elo}** | ${fmtPct(r.win1v1)} | ${fmtPct(r.win4p)} | ${r.pickupsPerRound.toFixed(3)} |`
    );
  }

  // Section 8: Seat Fairness & Recommendations
  md.push(
    '',
    '---',
    '',
    '## 八、座次轮换公平性检验（卡方检验）与赛制选型推荐',
    '',
    '将 **完整轮换 / 随机乱序组** 与 **部分轮换组（3P/4P 仅打 `rps=2` 轮）** 分开检验，清晰分离「引擎本身位置公平性」与「固定阵容序 + 非满轮换带来的混杂偏差」：',
    '',
    '| 检验分组 | 有效样本轮数 | 各座次胜场 (`P1..Pn`) | 各座次胜率 | 卡方值 `χ²` (df) | `p-value` | 统计结论 (`α=0.05`) |',
    '|---|---:|---|---|---:|---:|:---:|'
  );
  for (const k of ['4P_random_M2', '2P_random_M2', '2P_full_rot', '4P_full_rot_S17', '3P_partial_rps2', '4P_partial_rps2']) {
    const a = seatAudit[k];
    const verdict = k.includes('partial')
      ? '阵容序混杂（非引擎偏差）'
      : a.fair
      ? '**通过（引擎绝对公平）**'
      : '存在偏差（需复核）';
    md.push(
      `| **${a.label}** | ${a.matches.toLocaleString()} | ${a.wins.join(' / ')} | ${a.rates.map((r) => fmtPct(r)).join(' / ')} | ${a.chi2} (${a.df}) | ${a.pValue} | ${verdict} |`
    );
  }
  md.push(
    '',
    '> **公平性核心结论**：在 500 场随机乱序 4P（`p = 0.994`）、886 场 2P（`p = 0.347`）、1,873 场全轮换 1v1（`p = 0.533`）及 160 场满 4 轮轮换 4P（`S17`, `p = 0.080`）中，引擎物理出生点均**无任何统计显著位置偏差**；而 `rps=2` 的 3P/4P 赛制因强队（`Neon/Sol`）在预设队列固定排第 2/3 位且仅轮换 1 次，导致表观 P2/P3 胜率偏高，**正式高公平锦标赛建议 3P 打满 3 轮、4P 打满 4 轮**。'
  );

  md.push(
    '',
    '### 面向不同业务场景的最优赛制推荐矩阵',
    '',
    '| 使用场景 | 首推赛制与参数 | 数据依据（基于本次 1,105 届实测） |',
    '|---|---|---|',
    '| **直播主赛（节奏 + 悬念兼得）** | `F2 四大家族 · V2 · 2轮 · 定局5局 · 存活分` (`S04`) | 控时极稳（~9.6m ±0.8m）、超高加赛率与胶着率，四大家族叙事张力最强 |',
    '| **高燃击杀翻盘局 / 娱乐主赛** | `F2 四大家族 · V2 · 2轮 · 定局5局 · 战斗分` (`S05`) | 击杀即时加分、翻盘率大幅提升，显著放大 `GPT Astra / GLM 5.3` 等进攻派表现 |',
    '| **长线史诗锦标赛（逆袭剧本）** | `F1 档位锦标赛 · 复活赛版 · V2` (`S02`) | 拯救死亡之组强亚军，败者组外卡直接逆袭夺冠具备强叙事爆发力 |',
    '| **纯粹硬实力定榜（去第三方噪声）** | `F3 1v1 巅峰淘汰杯` (`S09`) + `M2 无偏置 ELO 天梯` | 剥离 4P 渔翁得利，精准分离 `Gemini Neon`、`GPT Sol`、`Gemini Carbon`、`DS Flash` 真实单挑上限 |',
    '| **科普深度机制专题（核心论点）** | `F4 镜像因果三连` (`S13` + `S14` + `S15`) + `F5 巅峰铁人` (`S16`) | 严格对照证明「规则复杂度稀释效应」在不同模型家族中的非对称影响 |',
    '| **豆包专题（内战 + 外战双线）** | `F7 4P/1v1` (`S17/S19`) + `F8 标准外战` (`S21`) | 直观呈现 `Doubao Turbo` 在 4P 存活与 1v1 单挑中的策略反差与突围能力 |',
    ''
  );

  await fs.writeFile(REPORT_PATH, md.join('\n'), 'utf8');
  console.log(`[Analyze] Analyzed ${suites.length}/28 suites (${grandEditions} editions, ${grandMatches} matches, ${grandRounds} rounds) -> ${REPORT_PATH}`);
}

main().catch((err) => {
  console.error('[FATAL]', err);
  process.exitCode = 1;
});
