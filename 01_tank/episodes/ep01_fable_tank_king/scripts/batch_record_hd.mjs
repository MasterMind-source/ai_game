#!/usr/bin/env node
/**
 * Batch 2x Fullscreen-Arena HD Recorder for 《真正的坦克之王，真的是 Fable 吗》
 * Reads research/montage_fable/selected_seeds.json and records 1800x1200 crisp arena MP4s
 * + coordinate-enriched *_meta.json at safe concurrency (3 workers on 32-thread host).
 */

import fs from 'node:fs/promises';
import { existsSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn } from 'node:child_process';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, '..', '..', '..');
const SEEDS_PATH = path.join(ROOT, 'research', 'montage_fable', 'selected_seeds.json');
const OUT_DIR = path.join(ROOT, 'research', 'montage_fable', 'recordings');
const RECORDER = path.join(ROOT, 'research', 'scripts', 'record_match.mjs');

const CONCURRENCY = Math.max(1, parseInt(process.argv[2] || '3', 10));

function runOne(item) {
  return new Promise((resolve) => {
    const outMp4 = path.join(OUT_DIR, `${item.slotId}.mp4`);
    const outJson = path.join(OUT_DIR, `${item.slotId}_meta.json`);
    if (existsSync(outMp4) && existsSync(outJson)) {
      console.log(`[SKIP] ${item.slotId} already recorded.`);
      return resolve({ slotId: item.slotId, ok: true, skipped: true });
    }
    const aiAbs = item.aiRelPaths.map((p) => path.join(ROOT, p));
    const args = [
      RECORDER,
      '--seed', String(item.seed),
      '--map', String(item.cell || 80),
      '--ais', aiAbs.join(','),
      '--end-mode', item.endMode || 'fixed_rounds',
      '--first-to', String(item.targetValue || 5),
      '--round-scoring', item.roundScoring || 'survival',
      '--fullscreen-arena',
      '--max-sec', '180',
      '--out', outMp4,
      '--out-json', outJson,
    ];
    if (item.ruleset === 'powerup') {
      args.push('--powerups');
      if (Array.isArray(item.powerupPool) && item.powerupPool.length > 0) {
        args.push('--powerup-pool', item.powerupPool.join(','));
      }
    }
    if (item.allowCrossGen) args.push('--allow-cross-gen');

    const t0 = Date.now();
    console.log(`[START] ${item.slotId} (${item.suiteId} seed=${item.seed} ${item.ruleset} ${item.roundsPlayed}R)`);
    const child = spawn(process.execPath, args, { cwd: ROOT, stdio: ['ignore', 'pipe', 'pipe'] });
    let lastOut = '';
    child.stdout.on('data', (d) => {
      const s = d.toString();
      lastOut += s;
      for (const line of s.split('\n')) {
        if (line.includes('Arena Rect') || line.includes('Match completed') || line.includes('Saved ') || line.includes('Video:')) {
          console.log(`  [${item.slotId}] ${line.trim()}`);
        }
      }
    });
    let errBuf = '';
    child.stderr.on('data', (d) => { errBuf += d.toString(); });
    child.on('close', (code) => {
      const sec = ((Date.now() - t0) / 1000).toFixed(1);
      if (code === 0 && existsSync(outMp4) && existsSync(outJson)) {
        console.log(`[DONE] ${item.slotId} in ${sec}s`);
        resolve({ slotId: item.slotId, ok: true, sec });
      } else {
        console.error(`[FAIL] ${item.slotId} code=${code} (${sec}s)\n${errBuf.slice(-500)}`);
        resolve({ slotId: item.slotId, ok: false, code, err: errBuf.slice(-400) });
      }
    });
  });
}

async function main() {
  await fs.mkdir(OUT_DIR, { recursive: true });
  const items = JSON.parse(await fs.readFile(SEEDS_PATH, 'utf8'));
  const results = [];
  let idx = 0;

  async function worker() {
    while (idx < items.length) {
      const cur = items[idx++];
      const res = await runOne(cur);
      results.push(res);
    }
  }

  await Promise.all(Array.from({ length: Math.min(CONCURRENCY, items.length) }, () => worker()));
  const okCount = results.filter((r) => r.ok).length;
  console.log(`\n[BATCH HD RECORD] Finished ${okCount}/${items.length} slots -> ${OUT_DIR}`);
  if (okCount < items.length) process.exitCode = 1;
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
