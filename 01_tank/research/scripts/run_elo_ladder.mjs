#!/usr/bin/env node
/**
 * Tank Trouble AI Arena — Unbiased All-Model ELO Ladder Runner (M2)
 *
 * Uses Node.js worker_threads to run:
 *   1. Full 1v1 round-robin (every pair plays N matches swapping seats)
 *   2. Balanced randomized 4P FFA sampling (every model appears equally often)
 * for both Classic V1 (19 models) and PowerUp V2 (17 models).
 *
 * Outputs to research/runs/mass_sim/M2_elo_ladder/:
 *   - v1_ladder_summary.json, v1_ladder.csv, v1_matches.json
 *   - v2_ladder_summary.json, v2_ladder.csv, v2_matches.json
 *   - combined_v1_vs_v2_leaderboard.json, combined_v1_vs_v2_leaderboard.csv
 */

import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import { fileURLToPath } from 'node:url';
import { performance } from 'node:perf_hooks';
import { Worker, isMainThread, parentPort, workerData } from 'node:worker_threads';

import { TankTroubleMatch } from './engine/physics.js';
import { createSandbox } from './engine/sandbox.js';
import { createPRNG } from './engine/prng.js';
import { formatModelLabel } from './web/tournament.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const RESEARCH_ROOT = path.resolve(__dirname, '..');
const CLASSIC_AI_DIR = path.join(__dirname, 'ais');
const POWERUP_AI_DIR = path.join(__dirname, 'ais_powerup');
const DEFAULT_OUT_DIR = path.join(RESEARCH_ROOT, 'runs', 'mass_sim', 'M2_elo_ladder');

const V1_MODELS = [
  'claude_fable_5_2',
  'gpt_6_2_astra',
  'gemini_4_carbon',
  'claude_opus_5_5_high',
  'gpt_6_2_sol',
  'gemini_4_neon',
  'claude_sonnet_5_5',
  'gpt_6_1_terra',
  'gemini_4_hydrogen',
  'ds_v4_pro',
  'ds_flash',
  'glm_5_3',
  'kimi_k3',
  'qwen_3_8_max',
  'minimax_m3',
  'doubao_seed_evolving',
  'doubao_seed_2_1_pro',
  'doubao_seed_2_1_turbo',
  'doubao_seed_2_1_lite',
];

const V2_MODELS = [
  'claude_fable_5_2',
  'gpt_6_2_astra',
  'gemini_4_carbon',
  'claude_opus_5_5_high',
  'gpt_6_2_sol',
  'gemini_4_neon',
  'claude_sonnet_5_5',
  'gpt_6_1_terra',
  'gemini_4_hydrogen',
  'ds_v4_pro',
  'ds_flash',
  'glm_5_3',
  'kimi_k3',
  'doubao_seed_evolving',
  'doubao_seed_2_1_pro',
  'doubao_seed_2_1_turbo',
  'doubao_seed_2_1_lite',
];

const FAMILY_MAP = {
  gpt_6_2_astra: 'GPT',
  gpt_6_2_sol: 'GPT',
  gpt_6_1_terra: 'GPT',
  gemini_4_carbon: 'Gemini',
  gemini_4_neon: 'Gemini',
  gemini_4_hydrogen: 'Gemini',
  claude_fable_5_2: 'Claude',
  claude_opus_5_5_high: 'Claude',
  claude_sonnet_5_5: 'Claude',
  ds_v4_pro: 'DeepSeek',
  ds_flash: 'DeepSeek',
  glm_5_3: 'GLM',
  kimi_k3: 'Kimi',
  qwen_3_8_max: 'Qwen',
  minimax_m3: 'MiniMax',
  doubao_seed_evolving: 'Doubao',
  doubao_seed_2_1_pro: 'Doubao',
  doubao_seed_2_1_turbo: 'Doubao',
  doubao_seed_2_1_lite: 'Doubao',
};

function runLadderMatch(task, sourcesMap) {
  const players = task.models.map((mk, idx) => {
    const entry = sourcesMap[mk];
    const sb = createSandbox({
      name: entry.entryId,
      source: entry.source,
      timeoutMs: 50,
      useVm: true,
    });
    return { id: `p${idx + 1}`, name: entry.entryId, modelKey: mk, sandbox: sb };
  });

  const isPu = task.ruleset === 'powerup';
  const match = new TankTroubleMatch({
    players: players.map((p) => ({ id: p.id, name: p.name, sandbox: p.sandbox })),
    env: { cell: 80, wide: true },
    powerups: isPu ? { enabled: true } : { enabled: false },
    firstTo: task.targetValue,
    endMode: task.endMode,
    targetValue: task.targetValue,
    roundScoring: 'survival',
    seed: task.seed,
  });

  const summary = match.runToCompletion(60);

  let maxBankBounceKill = null;
  const topHighlights = [];
  let cumFrames = 0;
  for (const r of summary.rounds || []) {
    const killsByKiller = new Map();
    for (const ev of r.events || []) {
      const estSec = Math.round(((cumFrames + (ev.frame || 0)) / 60) * 100) / 100;
      if (ev.type === 'kill') {
        const ki = parseInt(ev.killerId.slice(1), 10) - 1;
        const vi = parseInt(ev.victimId.slice(1), 10) - 1;
        const kmk = task.models[ki] || ev.killerId;
        const vmk = task.models[vi] || ev.victimId;
        const b = Number(ev.bounces || 0);
        const wk = ev.weaponKind || 'normal';
        if (!killsByKiller.has(ev.killerId)) killsByKiller.set(ev.killerId, []);
        killsByKiller.get(ev.killerId).push({ frame: ev.frame || 0, estSec, wk, b, vmk });
        if (!maxBankBounceKill || b > maxBankBounceKill.bounces) {
          maxBankBounceKill = {
            round: r.round,
            frame: ev.frame || 0,
            estMatchSec: estSec,
            killerModelKey: kmk,
            killerLabel: formatModelLabel(kmk),
            victimModelKey: vmk,
            victimLabel: formatModelLabel(vmk),
            bounces: b,
            weaponKind: wk,
          };
        }
        if (b >= 4) {
          topHighlights.push({
            category: 'bankshot',
            round: r.round,
            frame: ev.frame || 0,
            estMatchSec: estSec,
            score: 40 + b * 12,
            actor: formatModelLabel(kmk),
            actorModelKey: kmk,
            victim: formatModelLabel(vmk),
            weaponKind: wk,
            bounces: b,
            summary: `${formatModelLabel(kmk)} ${b}-bounce ${wk} kill on ${formatModelLabel(vmk)}`,
          });
        }
        if (wk === 'laser' && b >= 2) {
          topHighlights.push({
            category: 'laser',
            round: r.round,
            frame: ev.frame || 0,
            estMatchSec: estSec,
            score: 50 + b * 15,
            actor: formatModelLabel(kmk),
            actorModelKey: kmk,
            victim: formatModelLabel(vmk),
            weaponKind: 'laser',
            bounces: b,
            summary: `${formatModelLabel(kmk)} ${b}-bounce laser kill on ${formatModelLabel(vmk)}`,
          });
        }
      }
    }
    for (const [kid, klist] of killsByKiller.entries()) {
      if (klist.length >= 2) {
        const ki = parseInt(kid.slice(1), 10) - 1;
        const kmk = task.models[ki] || kid;
        const wks = Array.from(new Set(klist.map((k) => k.wk)));
        const cat = wks.includes('frag') || wks.includes('shrapnel') ? 'frag' : wks.includes('laser') ? 'laser' : wks.includes('shotgun') ? 'shotgun' : 'clutch_comeback';
        topHighlights.push({
          category: cat,
          round: r.round,
          frame: klist[klist.length - 1].frame,
          estMatchSec: klist[klist.length - 1].estSec,
          score: 62 + klist.length * 16,
          actor: formatModelLabel(kmk),
          actorModelKey: kmk,
          victim: klist.map((k) => formatModelLabel(k.vmk)).join('+'),
          weaponKind: wks.join('+'),
          bounces: Math.max(...klist.map((k) => k.b)),
          summary: `${formatModelLabel(kmk)} ${klist.length}x multi-kill (${wks.join('+')}) in R${r.round}`,
        });
      }
    }
    cumFrames += r.frames || 0;
  }
  topHighlights.sort((a, b) => b.score - a.score);

  const playerRes = summary.players.map((p, idx) => {
    const mk = task.models[idx];
    const st = p.stats || {};
    const sb = p.sandbox || {};
    const ws = st.weaponShotsByType || {};
    const wk = st.weaponKillsByType || {};
    const wsu = st.weaponSuicidesByType || {};
    return {
      modelKey: mk,
      entryId: sourcesMap[mk].entryId,
      label: formatModelLabel(mk),
      seat: idx + 1,
      score: p.score,
      wonMatch: p.wonMatch,
      roundsPlayed: st.roundsPlayed || 0,
      roundsWon: st.roundsWon || 0,
      kills: st.kills || 0,
      bankShotKills: st.bankShotKills || 0,
      deaths: st.deaths || 0,
      suicides: st.suicides || 0,
      shotsFired: st.shotsFired || 0,
      hitsEnemy: st.hitsEnemy || 0,
      pickupsCollected: st.pickupsCollected || 0,
      weaponShotsByType: { laser: ws.laser || 0, frag: ws.frag || 0, homing: ws.homing || 0, shotgun: ws.shotgun || 0 },
      weaponKillsByType: { laser: wk.laser || 0, frag: wk.frag || 0, homing: wk.homing || 0, shotgun: wk.shotgun || 0 },
      weaponSuicidesByType: { laser: wsu.laser || 0, frag: wsu.frag || 0, homing: wsu.homing || 0, shotgun: wsu.shotgun || 0 },
      calls: sb.calls || 0,
      totalTimeMs: sb.totalTimeMs || 0,
      maxTimeMs: sb.maxTimeMs || 0,
      timeoutCount: sb.timeoutCount || 0,
      errorCount: sb.errorCount || 0,
      tripped: Boolean(sb.tripped),
    };
  });

  return {
    matchId: task.matchId,
    kind: task.kind,
    ruleset: task.ruleset,
    seed: String(task.seed),
    cell: 80,
    endMode: task.endMode,
    targetValue: task.targetValue,
    roundScoring: 'survival',
    roundsPlayed: summary.roundsPlayed || 0,
    overtimeRounds: summary.overtimeRounds || 0,
    totalFrames: summary.totalFrames || 0,
    est1xSec: Math.round(((summary.totalFrames || 0) / 60) * 100) / 100,
    winnerModelKey: summary.winnerId ? task.models[parseInt(summary.winnerId.slice(1), 10) - 1] : null,
    highlights: {
      maxBankBounceKill,
      maxBankBounces: maxBankBounceKill ? maxBankBounceKill.bounces : 0,
      topRoundHighlights: topHighlights.slice(0, 4),
    },
    players: playerRes,
  };
}

if (!isMainThread) {
  const { sourcesMap } = workerData;
  parentPort.on('message', (task) => {
    try {
      const res = runLadderMatch(task, sourcesMap);
      parentPort.postMessage({ ok: true, idx: task.idx, res });
    } catch (err) {
      parentPort.postMessage({ ok: false, idx: task.idx, error: err?.stack || String(err) });
    }
  });
}

async function loadSources(models, ruleset) {
  const dir = ruleset === 'powerup' ? POWERUP_AI_DIR : CLASSIC_AI_DIR;
  const suffix = ruleset === 'powerup' ? '_4p_pu' : '_4p';
  const map = {};
  for (const mk of models) {
    const entryId = `${mk}${suffix}`;
    const source = await fs.readFile(path.join(dir, `${entryId}.js`), 'utf8');
    map[mk] = { modelKey: mk, entryId, source };
  }
  return map;
}

function buildTasks(models, ruleset, { rrMatchesPerPair, ffaMatches, baseSeed }) {
  const tasks = [];
  let idx = 0;

  // 1. 1v1 Full Round-Robin (swapping seats)
  for (let i = 0; i < models.length; i++) {
    for (let j = i + 1; j < models.length; j++) {
      for (let m = 0; m < rrMatchesPerPair; m++) {
        const pair = m % 2 === 0 ? [models[i], models[j]] : [models[j], models[i]];
        tasks.push({
          idx: idx++,
          matchId: `${ruleset}_1v1_${idx}`,
          kind: '1v1_rr',
          ruleset,
          models: pair,
          endMode: 'fixed_rounds',
          targetValue: 5,
          seed: baseSeed + idx * 17,
        });
      }
    }
  }

  // 2. Balanced randomized 4P FFA sampling
  const rng = createPRNG(baseSeed + 99991);
  const counts = Object.fromEntries(models.map((m) => [m, 0]));
  for (let f = 0; f < ffaMatches; f++) {
    // Pick 4 distinct models prioritizing lowest appearance count with tie-break shuffle
    const sorted = models
      .map((m) => ({ m, c: counts[m], r: rng.next() }))
      .sort((a, b) => a.c - b.c || a.r - b.r);
    const chosen = sorted.slice(0, 4).map((x) => x.m);
    // Shuffle seat order
    for (let s = chosen.length - 1; s > 0; s--) {
      const k = Math.floor(rng.next() * (s + 1));
      [chosen[s], chosen[k]] = [chosen[k], chosen[s]];
    }
    for (const m of chosen) counts[m] += 1;
    tasks.push({
      idx: idx++,
      matchId: `${ruleset}_4p_${f + 1}`,
      kind: '4p_random',
      ruleset,
      models: chosen,
      endMode: 'fixed_rounds',
      targetValue: 5,
      seed: baseSeed + 500000 + f * 31,
    });
  }

  return tasks;
}

async function runPool(tasks, sourcesMap, concurrency) {
  const workers = [];
  const results = new Array(tasks.length);
  let nextIdx = 0;
  let done = 0;

  return new Promise((resolve, reject) => {
    let failed = false;
    const cleanup = async () => {
      await Promise.all(workers.map((w) => w.terminate().catch(() => {})));
    };
    const dispatch = (w) => {
      if (failed || nextIdx >= tasks.length) return;
      w.postMessage(tasks[nextIdx++]);
    };

    const wCount = Math.min(concurrency, tasks.length);
    for (let i = 0; i < wCount; i++) {
      const w = new Worker(__filename, { workerData: { sourcesMap } });
      workers.push(w);
      w.on('message', async (msg) => {
        if (failed) return;
        if (!msg.ok) {
          failed = true;
          await cleanup();
          reject(new Error(`Task ${msg.idx} failed: ${msg.error}`));
          return;
        }
        results[msg.idx] = msg.res;
        done += 1;
        if (done % 100 === 0 || done === tasks.length) {
          process.stdout.write(`  [M2] progress ${done}/${tasks.length}\n`);
        }
        if (done >= tasks.length) {
          await cleanup();
          resolve(results);
        } else {
          dispatch(w);
        }
      });
      w.on('error', async (err) => {
        if (failed) return;
        failed = true;
        await cleanup();
        reject(err);
      });
      dispatch(w);
    }
  });
}

function computeBradleyTerryElo(models, matches, { K = 24, passes = 5 } = {}) {
  const elo = Object.fromEntries(models.map((m) => [m, 1500]));
  // Multiple passes with decaying K stabilize order-independent ELO
  for (let pass = 0; pass < passes; pass++) {
    const kEff = K / (1 + pass * 0.5);
    for (const m of matches) {
      const ps = m.players;
      const n = ps.length;
      const deltas = Object.fromEntries(ps.map((p) => [p.modelKey, 0]));
      const scale = n === 2 ? 1 : 1 / (n - 1);
      for (let i = 0; i < n; i++) {
        for (let j = i + 1; j < n; j++) {
          const a = ps[i];
          const b = ps[j];
          const ea = 1 / (1 + Math.pow(10, (elo[b.modelKey] - elo[a.modelKey]) / 400));
          let sa = 0.5;
          if (a.score > b.score) sa = 1;
          else if (a.score < b.score) sa = 0;
          else if (a.kills > b.kills) sa = 0.65;
          else if (a.kills < b.kills) sa = 0.35;
          const diff = kEff * scale * (sa - ea);
          deltas[a.modelKey] += diff;
          deltas[b.modelKey] -= diff;
        }
      }
      for (const [mk, d] of Object.entries(deltas)) {
        elo[mk] += d;
      }
    }
  }
  // Re-center mean to 1500
  const meanElo = Object.values(elo).reduce((a, b) => a + b, 0) / models.length;
  for (const mk of models) {
    elo[mk] = Math.round((elo[mk] - meanElo + 1500) * 10) / 10;
  }
  return elo;
}

function aggregateLadder(models, matches, ruleset, wallMs) {
  const m1v1 = matches.filter((m) => m.kind === '1v1_rr');
  const m4p = matches.filter((m) => m.kind === '4p_random');
  const elo1v1 = computeBradleyTerryElo(models, m1v1, { K: 24, passes: 8 });
  const elo4p = computeBradleyTerryElo(models, m4p, { K: 24, passes: 8 });
  const eloOverall = computeBradleyTerryElo(models, matches, { K: 20, passes: 8 });

  const stats = Object.fromEntries(
    models.map((mk) => [
      mk,
      {
        modelKey: mk,
        label: formatModelLabel(mk),
        family: FAMILY_MAP[mk] || 'Other',
        ruleset,
        eloOverall: eloOverall[mk],
        elo1v1: elo1v1[mk],
        elo4p: elo4p[mk],
        m1v1Played: 0,
        m1v1Wins: 0,
        m4pPlayed: 0,
        m4pWins: 0,
        roundsPlayed: 0,
        roundsWon: 0,
        kills: 0,
        bankShotKills: 0,
        deaths: 0,
        suicides: 0,
        pickups: 0,
        laserShots: 0,
        laserKills: 0,
        laserSuicides: 0,
        fragShots: 0,
        fragKills: 0,
        fragSuicides: 0,
        homingShots: 0,
        homingKills: 0,
        homingSuicides: 0,
        shotgunShots: 0,
        shotgunKills: 0,
        shotgunSuicides: 0,
        calls: 0,
        totalTimeMs: 0,
        maxTimeMs: 0,
        timeouts: 0,
        errors: 0,
        circuitBreaks: 0,
      },
    ])
  );

  for (const m of matches) {
    for (const p of m.players) {
      const s = stats[p.modelKey];
      if (!s) continue;
      if (m.kind === '1v1_rr') {
        s.m1v1Played += 1;
        if (p.wonMatch) s.m1v1Wins += 1;
      } else {
        s.m4pPlayed += 1;
        if (p.wonMatch) s.m4pWins += 1;
      }
      s.roundsPlayed += p.roundsPlayed;
      s.roundsWon += p.roundsWon;
      s.kills += p.kills;
      s.bankShotKills += p.bankShotKills;
      s.deaths += p.deaths;
      s.suicides += p.suicides;
      s.pickups += p.pickupsCollected;
      s.laserShots += p.weaponShotsByType.laser;
      s.laserKills += p.weaponKillsByType.laser;
      s.laserSuicides += p.weaponSuicidesByType.laser;
      s.fragShots += p.weaponShotsByType.frag;
      s.fragKills += p.weaponKillsByType.frag;
      s.fragSuicides += p.weaponSuicidesByType.frag;
      s.homingShots += p.weaponShotsByType.homing;
      s.homingKills += p.weaponKillsByType.homing;
      s.homingSuicides += p.weaponSuicidesByType.homing;
      s.shotgunShots += p.weaponShotsByType.shotgun;
      s.shotgunKills += p.weaponKillsByType.shotgun;
      s.shotgunSuicides += p.weaponSuicidesByType.shotgun;
      s.calls += p.calls;
      s.totalTimeMs += p.totalTimeMs;
      if (p.maxTimeMs > s.maxTimeMs) s.maxTimeMs = p.maxTimeMs;
      s.timeouts += p.timeoutCount;
      s.errors += p.errorCount;
      if (p.tripped) s.circuitBreaks += 1;
    }
  }

  const rows = Object.values(stats)
    .map((s) => ({
      ...s,
      winRate1v1: s.m1v1Played > 0 ? Math.round((s.m1v1Wins / s.m1v1Played) * 10000) / 10000 : 0,
      winRate4p: s.m4pPlayed > 0 ? Math.round((s.m4pWins / s.m4pPlayed) * 10000) / 10000 : 0,
      roundWinRate: s.roundsPlayed > 0 ? Math.round((s.roundsWon / s.roundsPlayed) * 10000) / 10000 : 0,
      killsPerRound: s.roundsPlayed > 0 ? Math.round((s.kills / s.roundsPlayed) * 10000) / 10000 : 0,
      suicideRate: s.deaths > 0 ? Math.round((s.suicides / s.deaths) * 10000) / 10000 : 0,
      pickupsPerRound: s.roundsPlayed > 0 ? Math.round((s.pickups / s.roundsPlayed) * 10000) / 10000 : 0,
      weaponKills: s.laserKills + s.fragKills + s.homingKills + s.shotgunKills,
      avgMs: s.calls > 0 ? Math.round((s.totalTimeMs / s.calls) * 1000) / 1000 : 0,
      maxTimeMs: Math.round(s.maxTimeMs * 100) / 100,
    }))
    .sort((a, b) => b.eloOverall - a.eloOverall)
    .map((r, i) => ({ rank: i + 1, ...r }));

  const totalRounds = matches.reduce((a, m) => a + m.roundsPlayed, 0);
  const totalFrames = matches.reduce((a, m) => a + m.totalFrames, 0);

  return {
    ruleset,
    generatedAt: new Date().toISOString(),
    overview: {
      modelCount: models.length,
      totalMatches: matches.length,
      matches1v1: m1v1.length,
      matches4p: m4p.length,
      totalRounds,
      totalFrames,
      total1xSec: Math.round((totalFrames / 60) * 100) / 100,
      wallSec: Math.round((wallMs / 1000) * 100) / 100,
    },
    leaderboard: rows,
  };
}

function toCsv(rows, headers) {
  const lines = [headers.join(',')];
  for (const r of rows) {
    lines.push(headers.map((h) => JSON.stringify(r[h] ?? '')).join(','));
  }
  return lines.join('\n') + '\n';
}

async function main() {
  const conc = Math.min(16, Math.max(4, Math.floor(os.cpus().length / 2)));
  await fs.mkdir(DEFAULT_OUT_DIR, { recursive: true });

  console.log(`=== M2 Unbiased ELO Ladder (workers=${conc}) ===`);

  // V2 PowerUp (17 models): 1v1 RR (4 matches/pair = 544) + 4P random (300) = 844 matches
  const tV2 = performance.now();
  const v2Sources = await loadSources(V2_MODELS, 'powerup');
  const v2Tasks = buildTasks(V2_MODELS, 'powerup', { rrMatchesPerPair: 4, ffaMatches: 300, baseSeed: 20261201 });
  console.log(`\n[M2-V2] Running ${v2Tasks.length} PowerUp V2 matches across ${V2_MODELS.length} models...`);
  const v2Matches = await runPool(v2Tasks, v2Sources, conc);
  const v2Summary = aggregateLadder(V2_MODELS, v2Matches, 'powerup', performance.now() - tV2);
  console.log(`[M2-V2] Done in ${v2Summary.overview.wallSec}s (${v2Summary.overview.totalRounds} rounds). Top 5: ${v2Summary.leaderboard.slice(0, 5).map((r) => `${r.rank}.${r.label}(${r.eloOverall})`).join(', ')}`);

  // V1 Classic (19 models): 1v1 RR (2 matches/pair = 342) + 4P random (200) = 542 matches
  const tV1 = performance.now();
  const v1Sources = await loadSources(V1_MODELS, 'classic');
  const v1Tasks = buildTasks(V1_MODELS, 'classic', { rrMatchesPerPair: 2, ffaMatches: 200, baseSeed: 20261301 });
  console.log(`\n[M2-V1] Running ${v1Tasks.length} Classic V1 matches across ${V1_MODELS.length} models...`);
  const v1Matches = await runPool(v1Tasks, v1Sources, conc);
  const v1Summary = aggregateLadder(V1_MODELS, v1Matches, 'classic', performance.now() - tV1);
  console.log(`[M2-V1] Done in ${v1Summary.overview.wallSec}s (${v1Summary.overview.totalRounds} rounds). Top 5: ${v1Summary.leaderboard.slice(0, 5).map((r) => `${r.rank}.${r.label}(${r.eloOverall})`).join(', ')}`);

  // Combined V1 vs V2 comparison table
  const v1ByKey = Object.fromEntries(v1Summary.leaderboard.map((r) => [r.modelKey, r]));
  const v2ByKey = Object.fromEntries(v2Summary.leaderboard.map((r) => [r.modelKey, r]));
  const combined = V1_MODELS.map((mk) => {
    const r1 = v1ByKey[mk] || null;
    const r2 = v2ByKey[mk] || null;
    return {
      modelKey: mk,
      label: formatModelLabel(mk),
      family: FAMILY_MAP[mk] || 'Other',
      v1Rank: r1?.rank ?? null,
      v1Elo: r1?.eloOverall ?? null,
      v1Win1v1: r1?.winRate1v1 ?? null,
      v1Win4p: r1?.winRate4p ?? null,
      v1SuicideRate: r1?.suicideRate ?? null,
      v1AvgMs: r1?.avgMs ?? null,
      v2Rank: r2?.rank ?? null,
      v2Elo: r2?.eloOverall ?? null,
      v2Win1v1: r2?.winRate1v1 ?? null,
      v2Win4p: r2?.winRate4p ?? null,
      v2SuicideRate: r2?.suicideRate ?? null,
      v2PickupsPerRound: r2?.pickupsPerRound ?? null,
      v2WeaponKills: r2?.weaponKills ?? null,
      v2AvgMs: r2?.avgMs ?? null,
      rankDeltaV1ToV2: r1 && r2 ? r1.rank - r2.rank : null,
      eloDeltaV1ToV2: r1 && r2 ? Math.round((r2.eloOverall - r1.eloOverall) * 10) / 10 : null,
    };
  }).sort((a, b) => (a.v2Rank ?? 99) - (b.v2Rank ?? 99) || (a.v1Rank ?? 99) - (b.v1Rank ?? 99));

  const csvCols = [
    'rank', 'modelKey', 'label', 'family', 'eloOverall', 'elo1v1', 'elo4p',
    'winRate1v1', 'winRate4p', 'roundWinRate', 'killsPerRound', 'suicideRate',
    'pickupsPerRound', 'weaponKills', 'avgMs', 'maxTimeMs', 'timeouts', 'errors', 'circuitBreaks',
  ];
  const combCols = [
    'modelKey', 'label', 'family', 'v1Rank', 'v1Elo', 'v1Win1v1', 'v1Win4p', 'v1SuicideRate', 'v1AvgMs',
    'v2Rank', 'v2Elo', 'v2Win1v1', 'v2Win4p', 'v2SuicideRate', 'v2PickupsPerRound', 'v2WeaponKills', 'v2AvgMs',
    'rankDeltaV1ToV2', 'eloDeltaV1ToV2',
  ];

  await Promise.all([
    fs.writeFile(path.join(DEFAULT_OUT_DIR, 'v1_ladder_summary.json'), JSON.stringify(v1Summary, null, 2)),
    fs.writeFile(path.join(DEFAULT_OUT_DIR, 'v1_ladder.csv'), toCsv(v1Summary.leaderboard, csvCols)),
    fs.writeFile(path.join(DEFAULT_OUT_DIR, 'v1_matches.json'), JSON.stringify(v1Matches)),
    fs.writeFile(path.join(DEFAULT_OUT_DIR, 'v2_ladder_summary.json'), JSON.stringify(v2Summary, null, 2)),
    fs.writeFile(path.join(DEFAULT_OUT_DIR, 'v2_ladder.csv'), toCsv(v2Summary.leaderboard, csvCols)),
    fs.writeFile(path.join(DEFAULT_OUT_DIR, 'v2_matches.json'), JSON.stringify(v2Matches)),
    fs.writeFile(path.join(DEFAULT_OUT_DIR, 'combined_v1_vs_v2_leaderboard.json'), JSON.stringify(combined, null, 2)),
    fs.writeFile(path.join(DEFAULT_OUT_DIR, 'combined_v1_vs_v2_leaderboard.csv'), toCsv(combined, combCols)),
  ]);

  console.log(`\n[DONE] M2 ELO Ladder saved -> ${DEFAULT_OUT_DIR}`);
}

if (isMainThread) {
  main().catch((err) => {
    console.error('[FATAL]', err);
    process.exitCode = 1;
  });
}
