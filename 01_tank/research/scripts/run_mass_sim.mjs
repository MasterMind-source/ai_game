#!/usr/bin/env node
/**
 * Master Orchestrator for Phase 1 Mass Simulation Matrix (M1, M3, M4).
 * (M2 ELO Ladder is executed via run_elo_ladder.mjs)
 *
 * Writes all suites under research/runs/mass_sim/<suite_id>/.
 */

import { spawn } from 'node:child_process';
import path from 'node:path';
import os from 'node:os';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const RESEARCH_ROOT = path.resolve(__dirname, '..');
const SIM_SCRIPT = path.join(__dirname, 'run_tournament_sim.mjs');
const MASS_OUT_ROOT = path.join(RESEARCH_ROOT, 'runs', 'mass_sim');
const WORKERS = Math.min(16, Math.max(4, Math.floor(os.cpus().length / 2)));

const SUITES = [
  // === M1: Doubao Family Debut & Evaluation ===
  {
    id: 'M1_f7_doubao_v1',
    args: ['--format', 'f7', '--f7-submode', 'series', '--ruleset', 'classic', '--editions', '20', '--rounds-per-stage', '2', '--end-mode', 'fixed_rounds', '--target', '5', '--base-seed', '20262001', '--quiet'],
  },
  {
    id: 'M1_f7_doubao_v2',
    args: ['--format', 'f7', '--f7-submode', 'series', '--ruleset', 'powerup', '--editions', '25', '--rounds-per-stage', '4', '--end-mode', 'fixed_rounds', '--target', '5', '--base-seed', '20262101', '--quiet'],
  },
  {
    id: 'M1_f7_doubao_ironman',
    args: ['--format', 'f7', '--f7-submode', 'ironman', '--editions', '20', '--rounds-per-stage', '2', '--end-mode', 'fixed_rounds', '--target', '5', '--base-seed', '20262201', '--quiet'],
  },
  {
    id: 'M1_f8_doubao_gauntlet_v2',
    args: ['--format', 'f8', '--ruleset', 'powerup', '--editions', '25', '--rounds-per-stage', '2', '--end-mode', 'fixed_rounds', '--target', '5', '--base-seed', '20262301', '--quiet'],
  },
  {
    id: 'M1_f2_doubao_family_v2',
    args: ['--format', 'f2', '--f2-china-variant', 'doubao_family', '--ruleset', 'powerup', '--editions', '25', '--rounds-per-stage', '2', '--end-mode', 'fixed_rounds', '--target', '5', '--base-seed', '20262401', '--quiet'],
  },

  // === M3: Primary Formats Large-Sample Calibration ===
  {
    id: 'M3_f2_b2_fixed5_v2',
    args: ['--format', 'f2', '--ruleset', 'powerup', '--editions', '40', '--rounds-per-stage', '2', '--end-mode', 'fixed_rounds', '--target', '5', '--round-scoring', 'survival', '--base-seed', '20263001', '--quiet'],
  },
  {
    id: 'M3_f2_b5_combat_v2',
    args: ['--format', 'f2', '--ruleset', 'powerup', '--editions', '40', '--rounds-per-stage', '2', '--end-mode', 'fixed_rounds', '--target', '5', '--round-scoring', 'combat', '--base-seed', '20263101', '--quiet'],
  },
  {
    id: 'M3_f1_wildcard_v2',
    args: ['--format', 'f1', '--f1-variant', 'wildcard', '--ruleset', 'powerup', '--editions', '30', '--rounds-per-stage', '2', '--end-mode', 'fixed_rounds', '--target', '5', '--base-seed', '20263201', '--quiet'],
  },
  {
    id: 'M3_f4_crossgen',
    args: ['--format', 'f4', '--editions', '40', '--rounds-per-stage', '2', '--end-mode', 'first_to', '--target', '5', '--base-seed', '20263301', '--quiet'],
  },
  {
    id: 'M3_f3_cup_v2',
    args: ['--format', 'f3', '--f3-submode', 'cup', '--ruleset', 'powerup', '--editions', '30', '--rounds-per-stage', '2', '--end-mode', 'first_to', '--target', '5', '--base-seed', '20263401', '--quiet'],
  },
  {
    id: 'M3_f3_koth_v2',
    args: ['--format', 'f3', '--f3-submode', 'koth', '--ruleset', 'powerup', '--koth-defender', 'gpt_6_2_sol', '--koth-count', '5', '--editions', '30', '--rounds-per-stage', '2', '--end-mode', 'first_to', '--target', '5', '--base-seed', '20263501', '--quiet'],
  },

  // === M4: Spectacle & Visual Chaos Specials ===
  {
    id: 'M4_laser_only',
    args: ['--format', 'f6', '--ruleset', 'powerup', '--custom-models', 'gpt_6_2_sol,gemini_4_neon,ds_flash,doubao_seed_evolving', '--powerup-pool', 'laser_only', '--editions', '20', '--rounds-per-stage', '2', '--end-mode', 'fixed_rounds', '--target', '5', '--base-seed', '20264001', '--quiet'],
  },
  {
    id: 'M4_homing_only',
    args: ['--format', 'f6', '--ruleset', 'powerup', '--custom-models', 'gpt_6_2_sol,gemini_4_neon,ds_flash,doubao_seed_evolving', '--powerup-pool', 'homing_only', '--editions', '20', '--rounds-per-stage', '2', '--end-mode', 'fixed_rounds', '--target', '5', '--base-seed', '20264101', '--quiet'],
  },
  {
    id: 'M4_frag_only',
    args: ['--format', 'f6', '--ruleset', 'powerup', '--custom-models', 'gpt_6_2_sol,gemini_4_neon,ds_flash,doubao_seed_evolving', '--powerup-pool', 'frag_only', '--editions', '20', '--rounds-per-stage', '2', '--end-mode', 'fixed_rounds', '--target', '5', '--base-seed', '20264201', '--quiet'],
  },
  {
    id: 'M4_shotgun_only',
    args: ['--format', 'f6', '--ruleset', 'powerup', '--custom-models', 'gpt_6_2_sol,gemini_4_neon,ds_flash,doubao_seed_evolving', '--powerup-pool', 'shotgun_only', '--editions', '20', '--rounds-per-stage', '2', '--end-mode', 'fixed_rounds', '--target', '5', '--base-seed', '20264301', '--quiet'],
  },
  {
    id: 'M4_with_shield',
    args: ['--format', 'f6', '--ruleset', 'powerup', '--custom-models', 'gpt_6_2_sol,gemini_4_neon,ds_flash,doubao_seed_evolving', '--powerup-pool', 'with_shield', '--editions', '20', '--rounds-per-stage', '2', '--end-mode', 'fixed_rounds', '--target', '5', '--base-seed', '20264401', '--quiet'],
  },
  {
    id: 'M4_narrow_hell',
    args: ['--format', 'f6', '--ruleset', 'powerup', '--custom-models', 'ds_flash,glm_5_3,gemini_4_neon,gpt_6_2_astra', '--map-mode', 'narrow', '--editions', '20', '--rounds-per-stage', '2', '--end-mode', 'fixed_rounds', '--target', '5', '--base-seed', '20264501', '--quiet'],
  },
];

function runSuite(suite) {
  return new Promise((resolve, reject) => {
    const outDir = path.join(MASS_OUT_ROOT, suite.id);
    const fullArgs = [
      SIM_SCRIPT,
      ...suite.args,
      '--concurrency',
      String(WORKERS),
      '--suite-id',
      suite.id,
      '--out-dir',
      outDir,
    ];
    const child = spawn(process.execPath, fullArgs, { stdio: 'inherit' });
    child.on('exit', (code) => {
      if (code === 0) resolve();
      else reject(new Error(`Suite ${suite.id} exited with code ${code}`));
    });
    child.on('error', reject);
  });
}

async function main() {
  const filterArg = process.argv[2] || null;
  const targets = filterArg
    ? SUITES.filter((s) => s.id.toLowerCase().includes(filterArg.toLowerCase()))
    : SUITES;

  console.log(`=== Mass Simulation Orchestrator | suites=${targets.length} | workers=${WORKERS} ===\n`);
  const t0 = Date.now();
  for (let i = 0; i < targets.length; i++) {
    const s = targets[i];
    console.log(`\n[${i + 1}/${targets.length}] Starting ${s.id}...`);
    await runSuite(s);
  }
  console.log(`\n=== ALL ${targets.length} MASS SIM SUITES COMPLETED in ${((Date.now() - t0) / 1000).toFixed(1)}s ===`);
}

main().catch((err) => {
  console.error('[FATAL]', err);
  process.exitCode = 1;
});
