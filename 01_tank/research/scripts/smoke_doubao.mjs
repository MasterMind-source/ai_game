#!/usr/bin/env node
/**
 * L1 + L2 + Narrow-Map Smoke Verification for Doubao Seed 4-Model Family (V1 + V2, 8 scripts).
 *
 * Strictly checks:
 *   - Compile check (useVm: true)
 *   - L1: 60 frames Classic + 60 frames PowerUp (wide 80px) -> 0 errors, 0 timeouts, 0 circuit breaks
 *   - L2: 600 frames wide (80px) combat + 300 frames fast-spawn powerup stress + 300 frames narrow (40px) stress
 *   - Outputs structured JSON to research/runs/mass_sim/doubao_smoke_report.json
 */

import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { TankTroubleMatch } from './engine/physics.js';
import { createSandbox } from './engine/sandbox.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const RESEARCH_ROOT = path.resolve(__dirname, '..');

const TARGETS = [
  { modelKey: 'doubao_seed_evolving', version: 'V1', file: path.join(__dirname, 'ais', 'doubao_seed_evolving_4p.js') },
  { modelKey: 'doubao_seed_2_1_pro', version: 'V1', file: path.join(__dirname, 'ais', 'doubao_seed_2_1_pro_4p.js') },
  { modelKey: 'doubao_seed_2_1_turbo', version: 'V1', file: path.join(__dirname, 'ais', 'doubao_seed_2_1_turbo_4p.js') },
  { modelKey: 'doubao_seed_2_1_lite', version: 'V1', file: path.join(__dirname, 'ais', 'doubao_seed_2_1_lite_4p.js') },
  { modelKey: 'doubao_seed_evolving', version: 'V2', file: path.join(__dirname, 'ais_powerup', 'doubao_seed_evolving_4p_pu.js') },
  { modelKey: 'doubao_seed_2_1_pro', version: 'V2', file: path.join(__dirname, 'ais_powerup', 'doubao_seed_2_1_pro_4p_pu.js') },
  { modelKey: 'doubao_seed_2_1_turbo', version: 'V2', file: path.join(__dirname, 'ais_powerup', 'doubao_seed_2_1_turbo_4p_pu.js') },
  { modelKey: 'doubao_seed_2_1_lite', version: 'V2', file: path.join(__dirname, 'ais_powerup', 'doubao_seed_2_1_lite_4p_pu.js') },
];

function runSim(name, source, opponentSource, { seed, cell, powerups, targetCandidateFrames, maxTotalFrames }) {
  const candBox = createSandbox({ name, source, timeoutMs: 50, useVm: true });
  const oppBox = createSandbox({ name: 'baseline_opp', source: opponentSource, timeoutMs: 50, useVm: true });

  const match = new TankTroubleMatch({
    players: [
      { id: 'p1', name, sandbox: candBox },
      { id: 'p2', name: 'baseline_opp', sandbox: oppBox },
    ],
    env: { cell, wide: cell >= 60 },
    powerups,
    firstTo: 99,
    seed,
  });

  let totalFrames = 0;
  let candAliveFrames = 0;
  let spawnX = match.tanks[0].x;
  let spawnY = match.tanks[0].y;
  let curRoundMaxDisp = 0;
  let sumRoundNetDisp = 0;

  while (candAliveFrames < targetCandidateFrames && totalFrames < maxTotalFrames && !match.matchOver) {
    match.stepFrame();
    totalFrames += 1;
    const t0 = match.tanks[0];
    if (t0.alive) {
      candAliveFrames += 1;
      const d = Math.hypot(t0.x - spawnX, t0.y - spawnY);
      if (d > curRoundMaxDisp) curRoundMaxDisp = d;
    }
    if (match.roundOver && !match.matchOver) {
      sumRoundNetDisp += curRoundMaxDisp;
      match.startNextRound();
      spawnX = match.tanks[0].x;
      spawnY = match.tanks[0].y;
      curRoundMaxDisp = 0;
    }
  }
  sumRoundNetDisp += curRoundMaxDisp;

  const sb = candBox.getStats();
  const ps = match.players[0].stats;
  const wShots =
    (ps.weaponShotsByType.laser || 0) +
    (ps.weaponShotsByType.frag || 0) +
    (ps.weaponShotsByType.homing || 0) +
    (ps.weaponShotsByType.shotgun || 0);

  return {
    compileError: sb.compileError,
    calls: sb.calls,
    avgMs: Number(sb.avgTimeMs.toFixed(3)),
    maxMs: Number(sb.maxTimeMs.toFixed(3)),
    errors: sb.errorCount,
    lastError: sb.lastError,
    timeouts: sb.timeoutCount,
    tripped: sb.tripped,
    tripReason: sb.tripReason,
    distanceMoved: Number(ps.distanceMoved.toFixed(1)),
    netDisp: Number(sumRoundNetDisp.toFixed(1)),
    shotsFired: ps.shotsFired,
    kills: ps.kills,
    suicides: ps.suicides,
    pickupsCollected: ps.pickupsCollected,
    weaponShots: wShots,
  };
}

async function main() {
  const baselineClassic = await fs.readFile(path.join(__dirname, 'ais', 'baseline_chaser.js'), 'utf8');
  const baselinePu = await fs.readFile(path.join(__dirname, 'ais_powerup', 'baseline_pu_collector.js'), 'utf8');

  const results = [];
  let allPass = true;

  console.log('=== Doubao Seed 4-Model Family (V1 + V2) L1+L2+Narrow Smoke Verification ===\n');
  for (const t of TARGETS) {
    const src = await fs.readFile(t.file, 'utf8');
    const name = path.basename(t.file, '.js');
    const lines = src.split(/\r?\n/).length;
    const opp = t.version === 'V2' ? baselinePu : baselineClassic;

    const l1Classic = runSim(name, src, baselineClassic, {
      seed: 910101,
      cell: 80,
      powerups: { enabled: false },
      targetCandidateFrames: 60,
      maxTotalFrames: 80,
    });
    const l1Powerup = runSim(name, src, baselinePu, {
      seed: 910102,
      cell: 80,
      powerups: { enabled: true },
      targetCandidateFrames: 60,
      maxTotalFrames: 80,
    });
    const l2Wide = runSim(name, src, opp, {
      seed: 920201,
      cell: 80,
      powerups: { enabled: t.version === 'V2' },
      targetCandidateFrames: 600,
      maxTotalFrames: 1200,
    });
    const l2FastSpawn = runSim(name, src, baselinePu, {
      seed: 920202,
      cell: 80,
      powerups: { enabled: true, firstSpawnFrame: 20, spawnInterval: 60, maxOnField: 3 },
      targetCandidateFrames: 300,
      maxTotalFrames: 600,
    });
    const l2Narrow = runSim(name, src, opp, {
      seed: 920203,
      cell: 40,
      powerups: { enabled: t.version === 'V2' },
      targetCandidateFrames: 300,
      maxTotalFrames: 600,
    });

    const stages = [l1Classic, l1Powerup, l2Wide, l2FastSpawn, l2Narrow];
    const compileErrors = stages.filter((s) => s.compileError).length;
    const totalErrors = stages.reduce((a, s) => a + s.errors, 0);
    const totalTimeouts = stages.reduce((a, s) => a + s.timeouts, 0);
    const anyTripped = stages.some((s) => s.tripped);
    const totalShots = l2Wide.shotsFired + l2FastSpawn.shotsFired;
    const totalPickups = l2Wide.pickupsCollected + l2FastSpawn.pickupsCollected;
    const ok =
      compileErrors === 0 &&
      totalErrors === 0 &&
      !anyTripped &&
      l1Classic.timeouts === 0 &&
      l1Powerup.timeouts === 0 &&
      (l2Wide.netDisp > 200 || l2Wide.distanceMoved > 200) &&
      totalShots > 0;

    if (!ok) allPass = false;

    const row = {
      name,
      modelKey: t.modelKey,
      version: t.version,
      lines,
      ok,
      compileErrors,
      totalErrors,
      totalTimeouts,
      anyTripped,
      wideAvgMs: l2Wide.avgMs,
      wideMaxMs: l2Wide.maxMs,
      narrowAvgMs: l2Narrow.avgMs,
      narrowMaxMs: l2Narrow.maxMs,
      l2Wide,
      l2FastSpawn,
      l2Narrow,
    };
    results.push(row);

    console.log(
      `  [${ok ? 'PASS' : 'FAIL'}] ${name.padEnd(32)} (${String(lines).padStart(4)}L) | ` +
      `err=${totalErrors} to=${totalTimeouts} cb=${anyTripped ? 1 : 0} | ` +
      `wide=${l2Wide.avgMs}ms(max ${l2Wide.maxMs}ms) narrow=${l2Narrow.avgMs}ms(max ${l2Narrow.maxMs}ms) | ` +
      `disp=${l2Wide.netDisp}px shots=${totalShots} pickups=${totalPickups}`
    );
  }

  const outDir = path.join(RESEARCH_ROOT, 'runs', 'mass_sim');
  await fs.mkdir(outDir, { recursive: true });
  const outPath = path.join(outDir, 'doubao_smoke_report.json');
  await fs.writeFile(
    outPath,
    JSON.stringify({ generatedAt: new Date().toISOString(), allPass, results }, null, 2),
    'utf8'
  );
  console.log(`\nSaved Doubao smoke report -> ${outPath}`);
  if (!allPass) process.exitCode = 1;
}

main().catch((err) => {
  console.error('[FATAL]', err);
  process.exitCode = 1;
});
