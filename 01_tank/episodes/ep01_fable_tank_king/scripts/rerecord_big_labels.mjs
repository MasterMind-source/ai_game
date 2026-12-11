#!/usr/bin/env node
/**
 * Re-record all 10 source HD masters used by Episode 1 with --fullscreen-arena --big-labels.
 */
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn } from 'node:child_process';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const EP_DIR = path.resolve(__dirname, '..');
const ROOT = path.resolve(EP_DIR, '..', '..');
const OUT_DIR = path.join(EP_DIR, 'assets', 'recordings');
const REC = path.join(ROOT, 'research', 'scripts', 'record_match.mjs');
const CL = path.join(ROOT, 'research', 'scripts', 'ais');
const PU = path.join(ROOT, 'research', 'scripts', 'ais_powerup');

const JOBS = [
  { id: 'R1_classic_fable', seed: '20293010', rs: 'classic', em: 'fixed_rounds', t: 5, ais: ['ds_flash_4p', 'claude_fable_5_2_4p', 'claude_opus_5_5_high_4p', 'claude_sonnet_5_5_4p'] },
  { id: 'R2_classic_neon', seed: '20290012', rs: 'classic', em: 'fixed_rounds', t: 5, ais: ['claude_opus_5_5_high_4p', 'gemini_4_carbon_4p', 'gemini_4_hydrogen_4p', 'gemini_4_neon_4p'] },
  { id: 'R4a_laser_god', seed: '20324001', rs: 'powerup', pool: 'laser', em: 'fixed_rounds', t: 5, ais: ['gemini_4_neon_4p_pu', 'gpt_6_2_sol_4p_pu', 'gpt_6_2_astra_4p_pu', 'ds_flash_4p_pu'] },
  { id: 'R4b_shotgun_sol', seed: '20268301', rs: 'powerup', pool: 'shotgun', em: 'fixed_rounds', t: 5, ais: ['gpt_6_2_sol_4p_pu', 'gemini_4_neon_4p_pu', 'ds_flash_4p_pu', 'doubao_seed_evolving_4p_pu'] },
  { id: 'R5_homing_suicide', seed: '20335001', rs: 'powerup', pool: 'homing', em: 'fixed_rounds', t: 5, ais: ['gemini_4_neon_4p_pu', 'gpt_6_2_sol_4p_pu', 'gpt_6_2_astra_4p_pu', 'ds_flash_4p_pu'] },
  { id: 'R6_mirror_s14_gemini', seed: '20295001', rs: 'powerup', cross: true, em: 'first_to', t: 5, ais: ['CL:gemini_4_carbon_4p', 'PU:gemini_4_carbon_4p_pu', 'CL:gemini_4_neon_4p', 'PU:gemini_4_neon_4p_pu'] },
  { id: 'R7_mirror_s15_gpt', seed: '20296002', rs: 'powerup', cross: true, em: 'first_to', t: 5, ais: ['PU:gpt_6_2_astra_4p_pu', 'CL:gpt_6_2_sol_4p', 'PU:gpt_6_2_sol_4p_pu', 'CL:gpt_6_2_astra_4p'] },
  { id: 'R9_fable_lasered', seed: '20300009', rs: 'powerup', em: 'fixed_rounds', t: 5, ais: ['gpt_6_2_sol_4p_pu', 'gemini_4_neon_4p_pu', 'claude_fable_5_2_4p_pu', 'kimi_k3_4p_pu'] },
  { id: 'R9b_fable_shotgun', seed: '20300010', rs: 'powerup', em: 'fixed_rounds', t: 5, ais: ['kimi_k3_4p_pu', 'gpt_6_2_sol_4p_pu', 'gemini_4_neon_4p_pu', 'claude_fable_5_2_4p_pu'] },
  { id: 'R10_neon_showcase', seed: '20328003', rs: 'powerup', em: 'fixed_rounds', t: 5, ais: ['gpt_6_2_sol_4p_pu', 'ds_flash_4p_pu', 'gemini_4_carbon_4p_pu', 'gemini_4_neon_4p_pu'] },
];

function resolveAi(spec, defaultRs) {
  if (spec.startsWith('CL:')) return path.join(CL, `${spec.slice(3)}.js`);
  if (spec.startsWith('PU:')) return path.join(PU, `${spec.slice(3)}.js`);
  return path.join(defaultRs === 'powerup' ? PU : CL, `${spec}.js`);
}

function runOne(j) {
  return new Promise((resolve) => {
    const outMp4 = path.join(OUT_DIR, `${j.id}.mp4`);
    const outJson = path.join(OUT_DIR, `${j.id}_meta.json`);
    const ais = j.ais.map((a) => resolveAi(a, j.rs));
    const args = [
      REC, '--seed', j.seed, '--map', '80', '--ais', ais.join(','),
      '--end-mode', j.em, '--first-to', String(j.t), '--round-scoring', 'survival',
      '--fullscreen-arena', '--big-labels', '--max-sec', '185',
      '--out', outMp4, '--out-json', outJson,
    ];
    if (j.rs === 'powerup') {
      args.push('--powerups');
      if (j.pool) args.push('--powerup-pool', j.pool);
    }
    if (j.cross) args.push('--allow-cross-gen');

    const t0 = Date.now();
    console.log(`[START] ${j.id} (seed=${j.seed}, bigLabels=1)`);
    const c = spawn(process.execPath, args, { cwd: ROOT, stdio: ['ignore', 'pipe', 'pipe'] });
    c.stdout.on('data', (d) => {
      for (const l of d.toString().split('\n')) {
        if (l.includes('Match completed') || l.includes('Video:')) console.log(`  [${j.id}] ${l.trim()}`);
      }
    });
    let err = '';
    c.stderr.on('data', (d) => { err += d.toString(); });
    c.on('close', (code) => {
      const sec = ((Date.now() - t0) / 1000).toFixed(1);
      if (code === 0) console.log(`[DONE] ${j.id} (${sec}s)`);
      else console.error(`[FAIL] ${j.id} code=${code} (${sec}s)\n${err.slice(-400)}`);
      resolve(code === 0);
    });
  });
}

async function main() {
  await fs.mkdir(OUT_DIR, { recursive: true });
  let idx = 0;
  const results = [];
  async function worker() {
    while (idx < JOBS.length) {
      results.push(await runOne(JOBS[idx++]));
    }
  }
  await Promise.all(Array.from({ length: 4 }, () => worker()));
  const ok = results.filter(Boolean).length;
  console.log(`\n[BIG-LABELS RECORD] Finished ${ok}/${JOBS.length} masters.`);
  if (ok < JOBS.length) process.exit(1);
}

main();
