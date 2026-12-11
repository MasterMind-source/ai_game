#!/usr/bin/env node
/**
 * Headless Node.js Batch Tournament Runner for Tank Trouble AI Arena.
 * Runs deterministic round-robin matches at 100x+ realtime speed and writes:
 *   - runs/<run_id>/matches/<match_id>.json  (per-match detailed JSON logs)
 *   - runs/<run_id>/summary.csv              (behavioral profile CSV)
 *   - runs/<run_id>/summary.json             (full tournament summary + H2H matrix)
 */

import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { performance } from 'node:perf_hooks';

import { hashSeed } from './engine/prng.js';
import {
  TankTroubleMatch,
  PHYSICS_CONSTANTS,
  createPowerupConfig,
} from './engine/physics.js';
import { createSandbox } from './engine/sandbox.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const RESEARCH_ROOT = path.resolve(__dirname, '..');
const DEFAULT_AI_DIR = path.join(__dirname, 'ais');
const DEFAULT_RUNS_DIR = path.join(RESEARCH_ROOT, 'runs');

function printHelp() {
  console.log(`
Tank Trouble AI Arena — Headless Batch Runner

Usage:
  node batch_runner.mjs [options]

Options:
  --ais <list>           Comma-separated AI files (names in ais/ or full paths)
  --ai-dir <dir>         Directory to scan for *.js AIs (default: scripts/ais)
  --matches <N>          Matches per pairing per map mode (default: 10)
  --first-to <N>         Winning score threshold (default: 8)
  --seed <val>           Base deterministic seed (default: 20261129)
  --wide                 Use wide maze (cell=80, default)
  --narrow               Use narrow maze (cell=40, 18x12)
  --both-maps            Run both wide (cell=80) and narrow (cell=40) maps
  --ffa                  Free-For-All mode: all loaded AIs battle together in every match
  --powerups             Enable V2 powerup system (default: off)
  --powerup-pool <csv>   Comma-separated powerup pool (e.g. laser,frag,homing,shotgun,shield)
  --timeout-ms <N>       AI per-call soft timeout budget in ms (default: 50)
  --max-timeouts <N>     Timeouts before circuit breaker trips (default: 5)
  --no-vm                Use direct Function instead of node:vm (faster, less isolated)
  --tag <name>           Custom run folder name under research/runs/
  --out-dir <dir>        Explicit output directory path
  --quiet                Reduce console progress output
  -h, --help             Show this help message
`.trim());
}

function parseArgs(argv) {
  const opts = {
    ais: null,
    aiDir: DEFAULT_AI_DIR,
    matches: 10,
    firstTo: PHYSICS_CONSTANTS.FIRST_TO,
    seed: 20261129,
    wide: true,
    bothMaps: false,
    ffa: false,
    powerups: false,
    powerupPool: null,
    timeoutMs: 50,
    maxTimeouts: 5,
    useVm: true,
    tag: null,
    outDir: null,
    quiet: false,
    help: false,
  };

  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === '-h' || arg === '--help') opts.help = true;
    else if (arg === '--wide') opts.wide = true;
    else if (arg === '--narrow') opts.wide = false;
    else if (arg === '--both-maps') opts.bothMaps = true;
    else if (arg === '--ffa') opts.ffa = true;
    else if (arg === '--powerups') opts.powerups = true;
    else if (arg === '--powerup-pool') {
      const rawPool = argv[++i] || '';
      opts.powerupPool = rawPool
        .split(',')
        .map((s) => s.trim().toLowerCase())
        .filter(Boolean);
    }
    else if (arg === '--no-vm') opts.useVm = false;
    else if (arg === '--quiet') opts.quiet = true;
    else if (arg === '--ais') opts.ais = argv[++i];
    else if (arg === '--ai-dir') opts.aiDir = path.resolve(argv[++i]);
    else if (arg === '--matches') opts.matches = Math.max(1, parseInt(argv[++i], 10));
    else if (arg === '--first-to') opts.firstTo = Math.max(1, parseInt(argv[++i], 10));
    else if (arg === '--seed') {
      const rawSeed = argv[++i];
      opts.seed = /^\d+$/.test(rawSeed) ? Number(rawSeed) : rawSeed;
    }
    else if (arg === '--timeout-ms') opts.timeoutMs = Math.max(1, Number(argv[++i]));
    else if (arg === '--max-timeouts') opts.maxTimeouts = Math.max(1, parseInt(argv[++i], 10));
    else if (arg === '--tag') opts.tag = argv[++i];
    else if (arg === '--out-dir') opts.outDir = path.resolve(argv[++i]);
    else {
      throw new Error(`Unknown option: ${arg}`);
    }
  }
  return opts;
}

async function loadAIs(opts) {
  let filePaths = [];
  if (opts.ais) {
    const parts = opts.ais.split(',').map((s) => s.trim()).filter(Boolean);
    for (const p of parts) {
      const candidate = p.includes('/') || p.includes('\\')
        ? path.resolve(p)
        : path.join(opts.aiDir, p.endsWith('.js') ? p : `${p}.js`);
      filePaths.push(candidate);
    }
  } else {
    const entries = await fs.readdir(opts.aiDir, { withFileTypes: true });
    filePaths = entries
      .filter((e) => e.isFile() && e.name.endsWith('.js'))
      .map((e) => path.join(opts.aiDir, e.name))
      .sort();
  }

  if (filePaths.length < 2) {
    throw new Error(`Need at least 2 AI scripts to run a tournament, found ${filePaths.length}`);
  }

  const ais = [];
  for (const fp of filePaths) {
    const source = await fs.readFile(fp, 'utf8');
    const name = path.basename(fp, '.js');
    ais.push({ name, filePath: fp, source });
  }
  return ais;
}

function createAccumulator(name) {
  return {
    ai_name: name,
    matches_played: 0,
    matches_won: 0,
    matches_drawn: 0,
    rounds_played: 0,
    rounds_won: 0,
    rounds_drawn: 0,
    kills: 0,
    bank_shot_kills: 0,
    deaths: 0,
    suicides: 0,
    shots_fired: 0,
    hits_enemy: 0,
    hits_self: 0,
    shots_expired: 0,
    distance_moved: 0,
    alive_frames: 0,
    empty_ammo_frames: 0,
    pickups_collected: 0,
    laser_shots: 0,
    frag_shots: 0,
    homing_shots: 0,
    shotgun_shots: 0,
    laser_kills: 0,
    frag_kills: 0,
    homing_kills: 0,
    shotgun_kills: 0,
    laser_suicides: 0,
    frag_suicides: 0,
    homing_suicides: 0,
    shotgun_suicides: 0,
    weapon_suicides: 0,
    shield_blocks: 0,
    ai_calls: 0,
    total_decision_ms: 0,
    max_decision_ms: 0,
    timeout_count: 0,
    error_count: 0,
    circuit_breaks: 0,
  };
}

function finalizeProfile(acc) {
  const missedShots = Math.max(0, acc.shots_fired - acc.hits_enemy - acc.hits_self);
  return {
    ai_name: acc.ai_name,
    matches_played: acc.matches_played,
    matches_won: acc.matches_won,
    match_win_rate: acc.matches_played > 0 ? acc.matches_won / acc.matches_played : 0,
    rounds_played: acc.rounds_played,
    rounds_won: acc.rounds_won,
    rounds_drawn: acc.rounds_drawn,
    round_win_rate: acc.rounds_played > 0 ? acc.rounds_won / acc.rounds_played : 0,
    kills: acc.kills,
    bank_shot_kills: acc.bank_shot_kills,
    deaths: acc.deaths,
    suicides: acc.suicides,
    suicide_rate: acc.deaths > 0 ? acc.suicides / acc.deaths : 0,
    suicide_per_round: acc.rounds_played > 0 ? acc.suicides / acc.rounds_played : 0,
    shots_fired: acc.shots_fired,
    hits_enemy: acc.hits_enemy,
    hits_self: acc.hits_self,
    shots_expired: acc.shots_expired,
    hit_rate: acc.shots_fired > 0 ? acc.hits_enemy / acc.shots_fired : 0,
    empty_shot_ratio: acc.shots_fired > 0 ? missedShots / acc.shots_fired : 0,
    alive_frames: acc.alive_frames,
    empty_ammo_frames: acc.empty_ammo_frames,
    empty_ammo_frame_ratio:
      acc.alive_frames > 0 ? acc.empty_ammo_frames / acc.alive_frames : 0,
    pickups_collected: acc.pickups_collected,
    laser_shots: acc.laser_shots,
    frag_shots: acc.frag_shots,
    homing_shots: acc.homing_shots,
    shotgun_shots: acc.shotgun_shots,
    laser_kills: acc.laser_kills,
    frag_kills: acc.frag_kills,
    homing_kills: acc.homing_kills,
    shotgun_kills: acc.shotgun_kills,
    laser_suicides: acc.laser_suicides,
    frag_suicides: acc.frag_suicides,
    homing_suicides: acc.homing_suicides,
    shotgun_suicides: acc.shotgun_suicides,
    weapon_suicides: acc.weapon_suicides,
    shield_blocks: acc.shield_blocks,
    ai_calls: acc.ai_calls,
    avg_decision_ms: acc.ai_calls > 0 ? acc.total_decision_ms / acc.ai_calls : 0,
    max_decision_ms: acc.max_decision_ms,
    timeout_count: acc.timeout_count,
    error_count: acc.error_count,
    circuit_breaks: acc.circuit_breaks,
    avg_distance_per_round:
      acc.rounds_played > 0 ? acc.distance_moved / acc.rounds_played : 0,
  };
}

function csvEscape(v) {
  const s = typeof v === 'number'
    ? (Number.isInteger(v) ? String(v) : v.toFixed(6))
    : String(v ?? '');
  if (/[",\n]/.test(s)) return `"${s.replace(/"/g, '""')}"`;
  return s;
}

function toCSV(rows) {
  if (rows.length === 0) return '';
  const headers = Object.keys(rows[0]);
  const lines = [headers.join(',')];
  for (const row of rows) {
    lines.push(headers.map((h) => csvEscape(row[h])).join(','));
  }
  return lines.join('\n') + '\n';
}

function formatTimestampId() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, '0');
  return [
    d.getFullYear(),
    pad(d.getMonth() + 1),
    pad(d.getDate()),
    '_',
    pad(d.getHours()),
    pad(d.getMinutes()),
    pad(d.getSeconds()),
  ].join('');
}

function printSummaryTable(profiles, powerupsEnabled = false) {
  const cols = [
    'AI Name'.padEnd(20),
    'Match WR'.padStart(9),
    'Round WR'.padStart(9),
    'Kills'.padStart(6),
    'Suic%'.padStart(7),
    'Hit%'.padStart(7),
    'EmptyF%'.padStart(8),
  ];
  if (powerupsEnabled) {
    cols.push('Pickups'.padStart(7), 'WpnK'.padStart(6), 'WpnS'.padStart(5));
  }
  cols.push('Avg ms'.padStart(8), 'Max ms'.padStart(8), 'TO/Err'.padStart(7));
  const header = cols.join(' | ');
  const sep = '-'.repeat(header.length);
  console.log('\n' + sep);
  console.log(header);
  console.log(sep);
  for (const p of profiles) {
    const pct = (x) => `${(x * 100).toFixed(1)}%`;
    const rowCols = [
      p.ai_name.slice(0, 20).padEnd(20),
      pct(p.match_win_rate).padStart(9),
      pct(p.round_win_rate).padStart(9),
      String(p.kills).padStart(6),
      pct(p.suicide_rate).padStart(7),
      pct(p.hit_rate).padStart(7),
      pct(p.empty_ammo_frame_ratio).padStart(8),
    ];
    if (powerupsEnabled) {
      const wpnK = p.laser_kills + p.frag_kills + p.homing_kills + p.shotgun_kills;
      rowCols.push(
        String(p.pickups_collected).padStart(7),
        String(wpnK).padStart(6),
        String(p.weapon_suicides).padStart(5)
      );
    }
    rowCols.push(
      p.avg_decision_ms.toFixed(3).padStart(8),
      p.max_decision_ms.toFixed(2).padStart(8),
      `${p.timeout_count}/${p.error_count}`.padStart(7)
    );
    console.log(rowCols.join(' | '));
  }
  console.log(sep + '\n');
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  if (opts.help) {
    printHelp();
    return;
  }

  const powerupsCfg = createPowerupConfig({
    enabled: opts.powerups,
    ...(opts.powerupPool && opts.powerupPool.length > 0 ? { pool: opts.powerupPool } : {}),
  });
  const powerupsOption = {
    enabled: powerupsCfg.enabled,
    pool: powerupsCfg.pool,
  };

  const ais = await loadAIs(opts);
  const runId = opts.tag || `run_${formatTimestampId()}`;
  const outDir = opts.outDir || path.join(DEFAULT_RUNS_DIR, runId);
  const matchesDir = path.join(outDir, 'matches');
  await fs.mkdir(matchesDir, { recursive: true });

  const mapModes = opts.bothMaps
    ? [
        { label: 'narrow', wide: false },
        { label: 'wide', wide: true },
      ]
    : [{ label: opts.wide ? 'wide' : 'narrow', wide: opts.wide }];

  const pairs = [];
  for (let i = 0; i < ais.length; i++) {
    for (let j = i + 1; j < ais.length; j++) {
      pairs.push([ais[i], ais[j]]);
    }
  }

  const accMap = new Map(ais.map((a) => [a.name, createAccumulator(a.name)]));
  const h2h = {};
  for (const a of ais) {
    h2h[a.name] = {};
    for (const b of ais) {
      if (a.name !== b.name) {
        h2h[a.name][b.name] = { wins: 0, losses: 0, draws: 0, roundsWon: 0, roundsLost: 0 };
      }
    }
  }

  const totalMatchesPlanned = opts.ffa
    ? mapModes.length * opts.matches
    : pairs.length * mapModes.length * opts.matches;
  let matchIndex = 0;
  let totalSimulatedFrames = 0;
  let totalSimulatedRounds = 0;
  const wallStart = performance.now();

  if (!opts.quiet) {
    console.log(
      `[TankTrouble Batch] Mode: ${opts.ffa ? `FFA (${ais.length}P)` : '1v1'} | ` +
      `Powerups: ${powerupsCfg.enabled ? `ON (${powerupsCfg.pool.join(',')})` : 'OFF'} | ` +
      `AIs: ${ais.map((a) => a.name).join(', ')} | ` +
      `${opts.ffa ? '' : `Pairs: ${pairs.length} | `}Maps: ${mapModes.map((m) => m.label).join('+')} | ` +
      `Matches: ${totalMatchesPlanned} (first to ${opts.firstTo}) | Seed: ${opts.seed}`
    );
  }

  const matchIndexList = [];

  function accumulateMatchSummary(summary) {
    for (const p of summary.players) {
      const acc = accMap.get(p.name);
      acc.matches_played += 1;
      if (p.wonMatch) acc.matches_won += 1;
      else if (!summary.winnerId) acc.matches_drawn += 1;

      acc.rounds_played += p.stats.roundsPlayed;
      acc.rounds_won += p.stats.roundsWon;
      acc.rounds_drawn += p.stats.roundsDrawn;
      acc.kills += p.stats.kills;
      acc.bank_shot_kills += p.stats.bankShotKills;
      acc.deaths += p.stats.deaths;
      acc.suicides += p.stats.suicides;
      acc.shots_fired += p.stats.shotsFired;
      acc.hits_enemy += p.stats.hitsEnemy;
      acc.hits_self += p.stats.hitsSelf;
      acc.shots_expired += p.stats.shotsExpired;
      acc.distance_moved += p.stats.distanceMoved;
      acc.alive_frames += p.stats.aliveFrames;
      acc.empty_ammo_frames += p.stats.emptyAmmoFrames;

      const ws = p.stats.weaponShotsByType || {};
      const wk = p.stats.weaponKillsByType || {};
      const wsu = p.stats.weaponSuicidesByType || {};
      acc.pickups_collected += p.stats.pickupsCollected || 0;
      acc.laser_shots += ws.laser || 0;
      acc.frag_shots += ws.frag || 0;
      acc.homing_shots += ws.homing || 0;
      acc.shotgun_shots += ws.shotgun || 0;
      acc.laser_kills += wk.laser || 0;
      acc.frag_kills += wk.frag || 0;
      acc.homing_kills += wk.homing || 0;
      acc.shotgun_kills += wk.shotgun || 0;
      acc.laser_suicides += wsu.laser || 0;
      acc.frag_suicides += wsu.frag || 0;
      acc.homing_suicides += wsu.homing || 0;
      acc.shotgun_suicides += wsu.shotgun || 0;
      acc.weapon_suicides +=
        (wsu.laser || 0) + (wsu.frag || 0) + (wsu.homing || 0) + (wsu.shotgun || 0);
      acc.shield_blocks += p.stats.shieldBlocks || 0;

      acc.ai_calls += p.sandbox.calls;
      acc.total_decision_ms += p.sandbox.totalTimeMs;
      if (p.sandbox.maxTimeMs > acc.max_decision_ms) {
        acc.max_decision_ms = p.sandbox.maxTimeMs;
      }
      acc.timeout_count += p.sandbox.timeoutCount;
      acc.error_count += p.sandbox.errorCount;
      if (p.sandbox.tripped) acc.circuit_breaks += 1;
    }
  }

  for (const mode of mapModes) {
    if (opts.ffa) {
      for (let m = 0; m < opts.matches; m++) {
        matchIndex += 1;
        // Rotate seat/spawn order every match for spawn fairness
        const orderedSpecs = ais.map((_, idx) => ais[(idx + m) % ais.length]);
        const matchSeed = hashSeed(
          `${opts.seed}:${mode.label}:ffa_${ais.map((a) => a.name).join('_')}:m${m + 1}`
        );

        const matchPlayers = orderedSpecs.map((spec, idx) => ({
          id: `p${idx + 1}`,
          name: spec.name,
          sandbox: createSandbox({
            name: spec.name,
            source: spec.source,
            timeoutMs: opts.timeoutMs,
            maxTimeouts: opts.maxTimeouts,
            useVm: opts.useVm,
          }),
        }));

        const match = new TankTroubleMatch({
          players: matchPlayers,
          env: { wide: mode.wide },
          powerups: powerupsOption,
          firstTo: opts.firstTo,
          seed: matchSeed,
        });

        const t0 = performance.now();
        const summary = match.runToCompletion();
        const wallMs = performance.now() - t0;

        totalSimulatedFrames += summary.totalFrames;
        totalSimulatedRounds += summary.roundsPlayed;

        const matchId = `m${String(matchIndex).padStart(4, '0')}_${mode.label}_ffa_${orderedSpecs.length}p`;
        const matchRecord = {
          matchId,
          mode: 'ffa',
          mapMode: mode.label,
          wallMs: Number(wallMs.toFixed(3)),
          ...summary,
        };

        await fs.writeFile(
          path.join(matchesDir, `${matchId}.json`),
          JSON.stringify(matchRecord, null, 2),
          'utf8'
        );

        accumulateMatchSummary(summary);

        const scoreStr = summary.players.map((p) => `${p.name}:${p.score}`).join(' | ');
        matchIndexList.push({
          matchId,
          mode: 'ffa',
          mapMode: mode.label,
          seed: matchSeed,
          players: summary.players.map((p) => ({
            id: p.id,
            name: p.name,
            score: p.score,
            kills: p.stats.kills,
            bankShotKills: p.stats.bankShotKills,
            suicides: p.stats.suicides,
          })),
          score: summary.players.map((p) => p.score).join('-'),
          winner: summary.winnerName ?? 'DRAW',
          rounds: summary.roundsPlayed,
          frames: summary.totalFrames,
          wallMs: Number(wallMs.toFixed(2)),
        });

        if (!opts.quiet) {
          console.log(
            `  [${String(matchIndex).padStart(3)}/${totalMatchesPlanned}] ${mode.label.padEnd(6)} FFA ` +
            `[${scoreStr}] -> ${summary.winnerName ?? 'DRAW'} ` +
            `(${summary.roundsPlayed}r, ${summary.totalFrames}f, ${wallMs.toFixed(1)}ms)`
          );
        }
      }
      continue;
    }

    for (const [aiA, aiB] of pairs) {
      for (let m = 0; m < opts.matches; m++) {
        matchIndex += 1;
        // Alternate P1/P2 seat every match for spawn-order fairness
        const swapped = m % 2 === 1;
        const p1Spec = swapped ? aiB : aiA;
        const p2Spec = swapped ? aiA : aiB;

        const matchSeed = hashSeed(
          `${opts.seed}:${mode.label}:${aiA.name}_vs_${aiB.name}:m${m + 1}`
        );

        const sb1 = createSandbox({
          name: p1Spec.name,
          source: p1Spec.source,
          timeoutMs: opts.timeoutMs,
          maxTimeouts: opts.maxTimeouts,
          useVm: opts.useVm,
        });
        const sb2 = createSandbox({
          name: p2Spec.name,
          source: p2Spec.source,
          timeoutMs: opts.timeoutMs,
          maxTimeouts: opts.maxTimeouts,
          useVm: opts.useVm,
        });

        const match = new TankTroubleMatch({
          players: [
            { id: 'p1', name: p1Spec.name, sandbox: sb1 },
            { id: 'p2', name: p2Spec.name, sandbox: sb2 },
          ],
          env: { wide: mode.wide },
          powerups: powerupsOption,
          firstTo: opts.firstTo,
          seed: matchSeed,
        });

        const t0 = performance.now();
        const summary = match.runToCompletion();
        const wallMs = performance.now() - t0;

        totalSimulatedFrames += summary.totalFrames;
        totalSimulatedRounds += summary.roundsPlayed;

        const matchId = `m${String(matchIndex).padStart(4, '0')}_${mode.label}_${p1Spec.name}_vs_${p2Spec.name}`;
        const matchRecord = {
          matchId,
          mapMode: mode.label,
          wallMs: Number(wallMs.toFixed(3)),
          ...summary,
        };

        await fs.writeFile(
          path.join(matchesDir, `${matchId}.json`),
          JSON.stringify(matchRecord, null, 2),
          'utf8'
        );

        // Accumulate behavioral metrics
        const p1 = summary.players[0];
        const p2 = summary.players[1];

        accumulateMatchSummary(summary);

        // Update H2H
        if (p1.wonMatch) {
          h2h[p1.name][p2.name].wins += 1;
          h2h[p2.name][p1.name].losses += 1;
        } else if (p2.wonMatch) {
          h2h[p2.name][p1.name].wins += 1;
          h2h[p1.name][p2.name].losses += 1;
        } else {
          h2h[p1.name][p2.name].draws += 1;
          h2h[p2.name][p1.name].draws += 1;
        }
        h2h[p1.name][p2.name].roundsWon += p1.score;
        h2h[p1.name][p2.name].roundsLost += p2.score;
        h2h[p2.name][p1.name].roundsWon += p2.score;
        h2h[p2.name][p1.name].roundsLost += p1.score;

        matchIndexList.push({
          matchId,
          mapMode: mode.label,
          seed: matchSeed,
          p1: p1.name,
          p2: p2.name,
          score: `${p1.score}-${p2.score}`,
          winner: summary.winnerName ?? 'DRAW',
          rounds: summary.roundsPlayed,
          frames: summary.totalFrames,
          p1Kills: p1.stats.kills,
          p2Kills: p2.stats.kills,
          p1Suicides: p1.stats.suicides,
          p2Suicides: p2.stats.suicides,
          wallMs: Number(wallMs.toFixed(2)),
        });

        if (!opts.quiet) {
          console.log(
            `  [${String(matchIndex).padStart(3)}/${totalMatchesPlanned}] ${mode.label.padEnd(6)} ` +
            `${p1.name} (${p1.score}) vs ${p2.name} (${p2.score}) -> ` +
            `${summary.winnerName ?? 'DRAW'} (${summary.roundsPlayed}r, ${summary.totalFrames}f, ${wallMs.toFixed(1)}ms)`
          );
        }
      }
    }
  }

  const wallTotalMs = performance.now() - wallStart;
  const simSeconds = totalSimulatedFrames / PHYSICS_CONSTANTS.FPS;
  const realtimeMultiplier = wallTotalMs > 0 ? simSeconds / (wallTotalMs / 1000) : 0;

  const profiles = Array.from(accMap.values())
    .map(finalizeProfile)
    .sort((a, b) => b.match_win_rate - a.match_win_rate || b.round_win_rate - a.round_win_rate);

  const csvContent = toCSV(profiles);
  const summaryJson = {
    runId,
    generatedAt: new Date().toISOString(),
    config: {
      mode: opts.ffa ? 'ffa' : '1v1',
      seed: opts.seed,
      firstTo: opts.firstTo,
      matchesPerPairPerMap: opts.matches,
      mapModes: mapModes.map((m) => m.label),
      powerups: {
        enabled: powerupsCfg.enabled,
        pool: powerupsCfg.pool,
      },
      timeoutMs: opts.timeoutMs,
      maxTimeouts: opts.maxTimeouts,
      useVm: opts.useVm,
    },
    throughput: {
      totalMatches: totalMatchesPlanned,
      totalRounds: totalSimulatedRounds,
      totalFrames: totalSimulatedFrames,
      simulatedSeconds: Number(simSeconds.toFixed(2)),
      wallSeconds: Number((wallTotalMs / 1000).toFixed(3)),
      realtimeMultiplier: Number(realtimeMultiplier.toFixed(1)),
    },
    profiles,
    headToHead: h2h,
    matches: matchIndexList,
  };

  await fs.writeFile(path.join(outDir, 'summary.csv'), csvContent, 'utf8');
  await fs.writeFile(
    path.join(outDir, 'summary.json'),
    JSON.stringify(summaryJson, null, 2),
    'utf8'
  );

  printSummaryTable(profiles, powerupsCfg.enabled);
  console.log(
    `Completed ${totalMatchesPlanned} matches (${totalSimulatedRounds} rounds, ` +
    `${totalSimulatedFrames} frames = ${simSeconds.toFixed(1)}s game time) in ` +
    `${(wallTotalMs / 1000).toFixed(2)}s (${realtimeMultiplier.toFixed(1)}x realtime).`
  );
  console.log(`Outputs saved to: ${outDir}`);
}

main().catch((err) => {
  console.error('[Batch Runner Error]', err);
  process.exitCode = 1;
});
