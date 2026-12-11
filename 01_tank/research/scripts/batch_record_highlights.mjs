#!/usr/bin/env node
/**
 * Tank Trouble AI Arena — Batch 1x Highlight Recorder & Determinism Verifier (Phase 1.4)
 *
 * Reads highlight_candidates.json (from mine_highlights.mjs), drives record_match.mjs
 * to record 1280x800 1x realtime MP4 + SFX + *_meta.json, automatically verifies whether
 * the target highlight event reproduced in the live browser run (handling non-deterministic
 * Math.random() / timing AIs gracefully), computes exact peak clip timestamps, and outputs:
 *   research/runs/highlights/highlight_catalog.json
 */

import fs from 'node:fs/promises';
import { existsSync } from 'node:fs';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const RESEARCH_ROOT = path.resolve(__dirname, '..');
const RECORDER_SCRIPT = path.join(__dirname, 'record_match.mjs');

function parseArgs(argv) {
  const opts = {
    candidatesPath: path.join(RESEARCH_ROOT, 'runs', 'highlights', 'highlight_candidates.json'),
    outDir: path.join(RESEARCH_ROOT, 'runs', 'highlights', 'recordings'),
    catalogPath: path.join(RESEARCH_ROOT, 'runs', 'highlights', 'highlight_catalog.json'),
    categories: null,
    ids: null,
    limit: 24,
    maxSec: 240,
    skipExisting: true,
    dryRun: false,
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--candidates') opts.candidatesPath = path.resolve(argv[++i]);
    else if (a === '--out-dir') opts.outDir = path.resolve(argv[++i]);
    else if (a === '--catalog') opts.catalogPath = path.resolve(argv[++i]);
    else if (a === '--categories') opts.categories = argv[++i].split(',').map((s) => s.trim()).filter(Boolean);
    else if (a === '--ids') opts.ids = argv[++i].split(',').map((s) => s.trim()).filter(Boolean);
    else if (a === '--limit') opts.limit = Math.max(1, parseInt(argv[++i], 10) || 24);
    else if (a === '--max-sec') opts.maxSec = Math.max(30, parseInt(argv[++i], 10) || 240);
    else if (a === '--force') opts.skipExisting = false;
    else if (a === '--dry-run') opts.dryRun = true;
  }
  return opts;
}

function runRecorder(args) {
  return new Promise((resolve, reject) => {
    const child = spawn(process.execPath, [RECORDER_SCRIPT, ...args], { stdio: 'inherit' });
    child.on('exit', (code) => {
      if (code === 0) resolve();
      else reject(new Error(`record_match.mjs exited with code ${code}`));
    });
    child.on('error', reject);
  });
}

/**
 * Inspect browser-recorded *_meta.json to verify whether the expected highlight
 * actually occurred and compute an exact clip window (start, duration, action_offset_s).
 */
function verifyAndLocatePeak(cand, meta) {
  const rounds = meta?.rounds || [];
  const timelineEvents = meta?.recording?.timelineEvents || [];
  const durationSec = meta?.recording?.durationSec || 0;

  // Map round_end wall timestamps to align round-local frames accurately to MP4 time
  const roundEndTimes = timelineEvents.filter((e) => e.type === 'round_end').map((e) => e.t);
  const estimateVideoTime = (roundNum, frameInRound, roundFrames) => {
    const idx = roundNum - 1;
    if (roundEndTimes[idx] != null && roundFrames > 0) {
      const endT = roundEndTimes[idx];
      const remSec = Math.max(0, (roundFrames - frameInRound) / 60);
      return Math.max(0.5, endT - remSec);
    }
    // Fallback cumulative frame sum + ~1.5s inter-round banner delay
    let accSec = 0.8;
    for (let i = 0; i < idx && i < rounds.length; i++) {
      accSec += (rounds[i].frames || 0) / 60 + 1.8;
    }
    return accSec + frameInRound / 60;
  };

  let bestPeak = null;
  const consider = (score, round, frame, roundFrames, label) => {
    if (!bestPeak || score > bestPeak.score) {
      const peakSec = estimateVideoTime(round, frame, roundFrames);
      bestPeak = { score, round, frame, peakSec, label };
    }
  };

  for (const r of rounds) {
    const evs = r.events || [];
    const killsByKiller = new Map();
    let rSuicides = 0;

    for (const ev of evs) {
      const wk = ev.weaponKind || 'normal';
      const bounces = Number(ev.bounces || 0);
      if (ev.type === 'kill') {
        if (!killsByKiller.has(ev.killerId)) killsByKiller.set(ev.killerId, []);
        killsByKiller.get(ev.killerId).push(ev);

        if (cand.category === 'bankshot' && bounces >= 3) {
          consider(40 + bounces * 15, r.round, ev.frame, r.frames, `${bounces}-bounce ${wk} kill (R${r.round})`);
        } else if (cand.category === 'laser' && wk === 'laser') {
          consider(55 + bounces * 15, r.round, ev.frame, r.frames, `${bounces}-bounce laser kill (R${r.round})`);
        } else if (cand.category === 'frag' && (wk === 'frag' || wk === 'shrapnel')) {
          consider(55, r.round, ev.frame, r.frames, `frag airburst kill (R${r.round})`);
        } else if (cand.category === 'homing' && wk === 'homing') {
          consider(55, r.round, ev.frame, r.frames, `homing missile kill (R${r.round})`);
        } else if (cand.category === 'shotgun' && wk === 'shotgun') {
          consider(55, r.round, ev.frame, r.frames, `shotgun blast kill (R${r.round})`);
        } else if (cand.category === 'crossgen_clash') {
          consider(45 + (wk !== 'normal' ? 18 : 0) + bounces * 5, r.round, ev.frame, r.frames, `${wk} kill in cross-gen clash (R${r.round})`);
        }
      } else if (ev.type === 'suicide') {
        rSuicides += 1;
        if (cand.category === 'homing' && wk === 'homing') {
          consider(62, r.round, ev.frame, r.frames, `homing boomerang self-kill (R${r.round})`);
        }
      }
    }

    for (const [, klist] of killsByKiller.entries()) {
      if (klist.length >= 2) {
        const last = klist[klist.length - 1];
        const wks = Array.from(new Set(klist.map((e) => e.weaponKind || 'normal')));
        if (
          cand.category === 'frag' && (wks.includes('frag') || wks.includes('shrapnel')) ||
          cand.category === 'laser' && wks.includes('laser') ||
          cand.category === 'shotgun' && wks.includes('shotgun') ||
          cand.category === 'clutch_comeback' ||
          cand.category === 'crossgen_clash'
        ) {
          consider(85 + klist.length * 10, r.round, last.frame, r.frames, `${klist.length}x multi-kill (${wks.join('+')}) R${r.round}`);
        }
      }
    }

    if (cand.category === 'chaos_speed' && (rSuicides >= 2 || r.reason === 'mutual_kill')) {
      const lastEv = evs[evs.length - 1];
      consider(60 + rSuicides * 15, r.round, lastEv?.frame || r.frames, r.frames, `R${r.round} chaos (${rSuicides} suicides, ${r.reason})`);
    }
  }

  if (cand.category === 'clutch_comeback' && rounds.length > 0) {
    const lastR = rounds[rounds.length - 1];
    const lastKill = (lastR.events || []).filter((e) => e.type === 'kill' || e.type === 'suicide').pop();
    if (lastKill) {
      consider(70 + (meta.overtimeRounds || 0) * 15, lastR.round, lastKill.frame, lastR.frames, `Match-deciding R${lastR.round} finish`);
    }
  }

  if (cand.category === 'chaos_speed' && !bestPeak && rounds.length > 0) {
    const lastR = rounds[rounds.length - 1];
    const lastKill = (lastR.events || []).filter((e) => e.type === 'kill').pop();
    if (lastKill) {
      consider(50, lastR.round, lastKill.frame, lastR.frames, `Fast-upset deciding kill R${lastR.round}`);
    }
  }

  if (!bestPeak) {
    return { verified: false, reason: 'Target highlight event not reproduced in browser recording' };
  }

  const preRoll = 1.15;
  const clipDur = 2.30;
  const start = Math.max(0.2, Math.round((bestPeak.peakSec - preRoll) * 100) / 100);
  const clampedDur = durationSec > 0 ? Math.min(clipDur, Math.max(1.2, durationSec - start - 0.1)) : clipDur;
  const actionOffset = Math.round(Math.max(0.2, bestPeak.peakSec - start) * 100) / 100;

  return {
    verified: true,
    verifiedRound: bestPeak.round,
    verifiedFrame: bestPeak.frame,
    verifiedLabel: bestPeak.label,
    start,
    duration: Math.round(clampedDur * 100) / 100,
    action_offset_s: actionOffset,
  };
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  const raw = JSON.parse(await fs.readFile(opts.candidatesPath, 'utf8'));
  let queue = raw.recordQueue || [];

  if (opts.ids) {
    const idSet = new Set(opts.ids);
    const all = Object.values(raw.byCategory || {}).flat();
    queue = all.filter((c) => idSet.has(c.id));
  } else if (opts.categories) {
    const catSet = new Set(opts.categories);
    queue = queue.filter((c) => catSet.has(c.category));
  }
  queue = queue.slice(0, opts.limit);

  await fs.mkdir(opts.outDir, { recursive: true });
  console.log(`=== Batch Highlight Recorder | candidates=${queue.length} | dryRun=${opts.dryRun} ===\n`);

  const catalogEntries = [];
  for (let i = 0; i < queue.length; i++) {
    const c = queue[i];
    const mp4Path = path.join(opts.outDir, `${c.id}.mp4`);
    const metaPath = path.join(opts.outDir, `${c.id}_meta.json`);
    const recArgs = [
      '--seed', String(c.seed),
      '--map', String(c.cell),
      '--ais', c.aiPaths.join(','),
      '--end-mode', c.endMode,
      '--first-to', String(c.targetValue),
      '--round-scoring', c.roundScoring,
      '--max-sec', String(opts.maxSec),
      '--out', mp4Path,
      '--out-json', metaPath,
    ];
    if (c.ruleset === 'powerup') {
      recArgs.push('--powerups');
      if (Array.isArray(c.powerupPool) && c.powerupPool.length > 0) {
        recArgs.push('--powerup-pool', c.powerupPool.join(','));
      }
    }
    if (c.allowCrossGen) recArgs.push('--allow-cross-gen');

    console.log(`[${i + 1}/${queue.length}] ${c.id} (${c.category}) | seed=${c.seed} | ${c.reason}`);
    if (opts.dryRun) {
      console.log(`  DRY-RUN: node record_match.mjs ${recArgs.join(' ')}`);
      continue;
    }

    if (opts.skipExisting && existsSync(mp4Path) && existsSync(metaPath)) {
      console.log(`  [SKIP] Existing recording found -> ${mp4Path}`);
    } else {
      await runRecorder(recArgs);
    }

    if (existsSync(metaPath)) {
      const meta = JSON.parse(await fs.readFile(metaPath, 'utf8'));
      const check = verifyAndLocatePeak(c, meta);
      const entry = {
        id: c.id,
        category: c.category,
        score: c.score,
        sourceSuite: c.sourceSuite,
        seed: c.seed,
        cell: c.cell,
        ruleset: c.ruleset,
        src: path.relative(path.resolve(RESEARCH_ROOT, '..'), mp4Path),
        metaJson: path.relative(path.resolve(RESEARCH_ROOT, '..'), metaPath),
        label: check.verifiedLabel || c.reason,
        verified: check.verified,
        start: check.start ?? 2.0,
        duration: check.duration ?? 2.2,
        action_offset_s: check.action_offset_s ?? 1.0,
        verifyDetails: check,
      };
      catalogEntries.push(entry);
      console.log(
        `  [${check.verified ? 'VERIFIED' : 'DRIFT'}] ${check.verifiedLabel || check.reason}` +
        (check.verified ? ` -> clip ${entry.start}s + ${entry.duration}s (peak @ +${entry.action_offset_s}s)` : '')
      );
    }
  }

  if (!opts.dryRun) {
    const catalog = {
      generatedAt: new Date().toISOString(),
      totalRecorded: catalogEntries.length,
      verifiedCount: catalogEntries.filter((e) => e.verified).length,
      clips: catalogEntries,
    };
    await fs.writeFile(opts.catalogPath, JSON.stringify(catalog, null, 2), 'utf8');
    console.log(`\nSaved highlight catalog (${catalog.verifiedCount}/${catalog.totalRecorded} verified) -> ${opts.catalogPath}`);
  }
}

main().catch((err) => {
  console.error('[FATAL]', err);
  process.exitCode = 1;
});
