#!/usr/bin/env node
/**
 * Tank Trouble AI Arena — Multi-Format Headless Tournament Simulator (ESM + worker_threads)
 *
 * Strictly reuses:
 *   - research/scripts/engine/physics.js   (TankTroubleMatch)
 *   - research/scripts/engine/sandbox.js   (createSandbox, useVm: true, timeoutMs: 50)
 *   - research/scripts/web/tournament.js   (F1–F6 pure ESM tournament state machine)
 *
 * Writes lightweight structured analytics (no verbose frame-by-frame dumps) to:
 *   research/runs/tournament_sim/<suite_id>/
 *     - summary.json
 *     - champions.csv
 *     - models_agg.csv
 *     - editions.json
 */

import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import { fileURLToPath } from 'node:url';
import { performance } from 'node:perf_hooks';
import { Worker, isMainThread, parentPort, workerData } from 'node:worker_threads';

import { TankTroubleMatch } from './engine/physics.js';
import { createSandbox } from './engine/sandbox.js';
import {
  buildFormatConfig,
  createTournamentState,
  getCurrentMatchPlan,
  recordTournamentMatchResult,
  advanceToNextMatch,
  getF4CrossGenSummary,
  getIronmanStandings,
  getOverallStandings,
  formatModelLabel,
} from './web/tournament.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const RESEARCH_ROOT = path.resolve(__dirname, '..');
const CLASSIC_AI_DIR = path.join(__dirname, 'ais');
const POWERUP_AI_DIR = path.join(__dirname, 'ais_powerup');
const DEFAULT_OUT_ROOT = path.join(RESEARCH_ROOT, 'runs', 'tournament_sim');

const FORMAT_ALIASES = Object.freeze({
  f1: 'F1_tier_championship',
  f1_tier_championship: 'F1_tier_championship',
  f2: 'F2_faction_masters',
  f2_faction_masters: 'F2_faction_masters',
  f3: 'F3_1v1_duels',
  f3_1v1_duels: 'F3_1v1_duels',
  f4: 'F4_cross_gen_clash',
  f4_cross_gen_clash: 'F4_cross_gen_clash',
  f5: 'F5_dual_mode_ironman',
  f5_dual_mode_ironman: 'F5_dual_mode_ironman',
  f6: 'F6_quick_custom',
  f6_quick_custom: 'F6_quick_custom',
  f7: 'F7_doubao_civil_war',
  f7_doubao_civil_war: 'F7_doubao_civil_war',
  f8: 'F8_doubao_gauntlet',
  f8_doubao_gauntlet: 'F8_doubao_gauntlet',
});

const MODEL_TIER_MAP = Object.freeze({
  claude_fable_5_2: 'top',
  gpt_6_2_astra: 'top',
  gemini_4_carbon: 'top',
  claude_opus_5_5_high: 'flagship',
  gpt_6_2_sol: 'flagship',
  gemini_4_neon: 'flagship',
  claude_sonnet_5_5: 'standard',
  gpt_6_1_terra: 'standard',
  gemini_4_hydrogen: 'standard',
  ds_v4_pro: 'china',
  ds_flash: 'china',
  glm_5_3: 'china',
  kimi_k3: 'china',
  qwen_3_8_max: 'china',
  minimax_m3: 'china',
  doubao_seed_evolving: 'china',
  doubao_seed_2_1_pro: 'china',
  doubao_seed_2_1_turbo: 'china',
  doubao_seed_2_1_lite: 'china',
});

const MODEL_FAMILY_MAP = Object.freeze({
  gpt_6_2_astra: 'GPT',
  gpt_6_2_sol: 'GPT',
  gpt_6_1_terra: 'GPT',
  gemini_4_carbon: 'Gemini',
  gemini_4_neon: 'Gemini',
  gemini_4_hydrogen: 'Gemini',
  claude_fable_5_2: 'Claude',
  claude_opus_5_5_high: 'Claude',
  claude_sonnet_5_5: 'Claude',
  ds_v4_pro: 'China',
  ds_flash: 'China',
  glm_5_3: 'China',
  kimi_k3: 'China',
  qwen_3_8_max: 'China',
  minimax_m3: 'China',
  doubao_seed_evolving: 'Doubao',
  doubao_seed_2_1_pro: 'Doubao',
  doubao_seed_2_1_turbo: 'Doubao',
  doubao_seed_2_1_lite: 'Doubao',
});

/* ==================== AI Registry Loader ==================== */

async function loadAiCatalog() {
  const entries = [];

  const scanDir = async (dirPath, defaultRuleset) => {
    let dirItems;
    try {
      dirItems = await fs.readdir(dirPath, { withFileTypes: true });
    } catch {
      return;
    }
    for (const item of dirItems) {
      if (!item.isFile() || !item.name.endsWith('.js')) continue;
      const fullPath = path.join(dirPath, item.name);
      const id = path.basename(item.name, '.js');
      const source = await fs.readFile(fullPath, 'utf8');
      let modelKey = id;
      let ruleset = defaultRuleset;
      if (id === 'baseline_chaser' || id === 'baseline_patrol') {
        modelKey = id;
        ruleset = 'any';
      } else if (id === 'baseline_pu_collector') {
        modelKey = id;
        ruleset = 'powerup';
      } else if (id.endsWith('_4p_pu')) {
        modelKey = id.slice(0, -'_4p_pu'.length);
        ruleset = 'powerup';
      } else if (id.endsWith('_4p')) {
        modelKey = id.slice(0, -'_4p'.length);
        ruleset = 'classic';
      }
      entries.push({ id, modelKey, name: id, ruleset, source });
    }
  };

  await scanDir(CLASSIC_AI_DIR, 'classic');
  await scanDir(POWERUP_AI_DIR, 'powerup');
  return entries;
}

function buildCatalogLookup(entries) {
  const byId = new Map();
  const byModelAndRuleset = new Map();
  for (const e of entries) {
    byId.set(e.id, e);
    const key = `${e.modelKey}::${e.ruleset}`;
    // Prefer standard *_4p / *_4p_pu names over legacy variants
    if (!byModelAndRuleset.has(key) || e.id.endsWith('_4p') || e.id.endsWith('_4p_pu')) {
      byModelAndRuleset.set(key, e);
    }
  }
  return { byId, byModelAndRuleset };
}

function resolveEntrantEntry(lookup, entrant, matchRuleset) {
  const targetRuleset = entrant.ruleset || matchRuleset || 'classic';
  if (entrant.id && lookup.byId.has(entrant.id)) {
    const exact = lookup.byId.get(entrant.id);
    if (exact.ruleset === 'any' || exact.ruleset === targetRuleset) {
      return exact;
    }
  }
  const exactPair = lookup.byModelAndRuleset.get(`${entrant.modelKey}::${targetRuleset}`);
  if (exactPair) return exactPair;

  const anyPair = lookup.byModelAndRuleset.get(`${entrant.modelKey}::any`);
  if (anyPair) return anyPair;

  const classicFallback = lookup.byModelAndRuleset.get(`${entrant.modelKey}::classic`);
  if (classicFallback) return classicFallback;

  throw new Error(
    `Cannot resolve AI script for modelKey="${entrant.modelKey}" ruleset="${targetRuleset}" (matchRuleset="${matchRuleset}")`
  );
}

/* ==================== Single Edition Execution ==================== */

function computeMaxDeficitOvercome(rounds, winnerId) {
  if (!winnerId || !Array.isArray(rounds) || rounds.length === 0) return 0;
  let maxDeficit = 0;
  for (const r of rounds) {
    if (!r || !r.scores) continue;
    const wScore = Number(r.scores[winnerId] ?? 0);
    let maxOther = 0;
    for (const [pid, sc] of Object.entries(r.scores)) {
      if (pid === winnerId) continue;
      if (Number(sc) > maxOther) maxOther = Number(sc);
    }
    const deficit = maxOther - wScore;
    if (deficit > maxDeficit) maxDeficit = deficit;
  }
  return maxDeficit;
}

/**
 * Extract compact round-level highlight telemetry from a completed TankTroubleMatch summary
 * so downstream highlight mining can directly identify exact rounds, frames, and categories
 * without dumping full frame-by-frame trajectories.
 */
function extractMatchHighlights(summary, plan, playerCompact) {
  const byPid = new Map();
  for (let i = 0; i < playerCompact.length; i++) {
    byPid.set(`p${i + 1}`, playerCompact[i]);
  }

  let maxBankBounceKill = null;
  const multiKillRounds = [];
  const topRoundHighlights = [];
  let doubleKillCount = 0;
  let tripleKillCount = 0;
  let homingSuicideCount = 0;
  let mutualKillRounds = 0;
  let cumFramesBefore = 0;

  for (const r of summary.rounds || []) {
    const evs = Array.isArray(r.events) ? r.events : [];
    const killsByKiller = new Map();
    let roundSuicides = 0;
    let roundLaserKills = 0;
    let roundFragKills = 0;
    let roundHomingKills = 0;
    let roundHomingSuicides = 0;
    let roundShotgunKills = 0;

    for (const ev of evs) {
      const estMatchSec = Math.round(((cumFramesBefore + (ev.frame || 0)) / 60) * 100) / 100;
      const wKind = ev.weaponKind || 'normal';

      if (ev.type === 'kill') {
        const killer = byPid.get(ev.killerId);
        const victim = byPid.get(ev.victimId);
        const bounces = Number(ev.bounces || 0);

        if (!killsByKiller.has(ev.killerId)) killsByKiller.set(ev.killerId, []);
        killsByKiller.get(ev.killerId).push({
          frame: ev.frame || 0,
          estMatchSec,
          victimId: ev.victimId,
          victimModelKey: victim?.modelKey || ev.victimId,
          victimLabel: victim?.label || ev.victimId,
          weaponKind: wKind,
          bounces,
        });

        if (wKind === 'normal' || wKind === 'shrapnel' || wKind === 'shotgun' || wKind === 'laser') {
          if (!maxBankBounceKill || bounces > maxBankBounceKill.bounces) {
            maxBankBounceKill = {
              round: r.round,
              frame: ev.frame || 0,
              estMatchSec,
              killerModelKey: killer?.modelKey || ev.killerId,
              killerLabel: killer?.label || ev.killerId,
              victimModelKey: victim?.modelKey || ev.victimId,
              victimLabel: victim?.label || ev.victimId,
              bounces,
              weaponKind: wKind,
            };
          }
        }

        if (bounces >= 4) {
          topRoundHighlights.push({
            category: 'bankshot',
            round: r.round,
            frame: ev.frame || 0,
            estMatchSec,
            score: 40 + bounces * 12 + (wKind === 'normal' ? 10 : 0),
            actor: killer?.label || ev.killerId,
            actorModelKey: killer?.modelKey || ev.killerId,
            victim: victim?.label || ev.victimId,
            weaponKind: wKind,
            bounces,
            summary: `${killer?.label || ev.killerId} ${bounces}-bounce ${wKind} kill on ${victim?.label || ev.victimId}`,
          });
        }

        if (wKind === 'laser') {
          roundLaserKills += 1;
          if (bounces >= 2) {
            topRoundHighlights.push({
              category: 'laser',
              round: r.round,
              frame: ev.frame || 0,
              estMatchSec,
              score: 50 + bounces * 15,
              actor: killer?.label || ev.killerId,
              actorModelKey: killer?.modelKey || ev.killerId,
              victim: victim?.label || ev.victimId,
              weaponKind: 'laser',
              bounces,
              summary: `${killer?.label || ev.killerId} ${bounces}-bounce laser kill on ${victim?.label || ev.victimId}`,
            });
          }
        } else if (wKind === 'frag' || wKind === 'shrapnel') {
          roundFragKills += 1;
        } else if (wKind === 'homing') {
          roundHomingKills += 1;
          topRoundHighlights.push({
            category: 'homing',
            round: r.round,
            frame: ev.frame || 0,
            estMatchSec,
            score: 45 + (r.winnerId === ev.killerId ? 15 : 0),
            actor: killer?.label || ev.killerId,
            actorModelKey: killer?.modelKey || ev.killerId,
            victim: victim?.label || ev.victimId,
            weaponKind: 'homing',
            bounces,
            summary: `${killer?.label || ev.killerId} homing kill on ${victim?.label || ev.victimId}`,
          });
        } else if (wKind === 'shotgun') {
          roundShotgunKills += 1;
        }
      } else if (ev.type === 'suicide') {
        roundSuicides += 1;
        if (wKind === 'homing') {
          homingSuicideCount += 1;
          roundHomingSuicides += 1;
          const victim = byPid.get(ev.victimId);
          topRoundHighlights.push({
            category: 'homing',
            round: r.round,
            frame: ev.frame || 0,
            estMatchSec,
            score: 55,
            actor: victim?.label || ev.victimId,
            actorModelKey: victim?.modelKey || ev.victimId,
            victim: victim?.label || ev.victimId,
            weaponKind: 'homing_boomerang_suicide',
            bounces: Number(ev.bounces || 0),
            summary: `${victim?.label || ev.victimId} homing boomerang self-kill`,
          });
        }
      }
    }

    for (const [kid, klist] of killsByKiller.entries()) {
      if (klist.length >= 2) {
        const killer = byPid.get(kid);
        if (klist.length >= 3) tripleKillCount += 1;
        else doubleKillCount += 1;
        const firstFrame = klist[0].frame;
        const lastFrame = klist[klist.length - 1].frame;
        const spanFrames = lastFrame - firstFrame;
        const sameFrame = spanFrames <= 2;
        const weaponKinds = Array.from(new Set(klist.map((k) => k.weaponKind)));
        multiKillRounds.push({
          round: r.round,
          killerModelKey: killer?.modelKey || kid,
          killerLabel: killer?.label || kid,
          killCount: klist.length,
          weaponKinds,
          firstFrame,
          lastFrame,
          estMatchSec: klist[0].estMatchSec,
          sameFrame,
        });

        const hasFrag = weaponKinds.includes('frag') || weaponKinds.includes('shrapnel');
        const hasLaser = weaponKinds.includes('laser');
        const hasShotgun = weaponKinds.includes('shotgun');
        const cat = hasFrag
          ? 'frag'
          : hasLaser
          ? 'laser'
          : hasShotgun
          ? 'shotgun'
          : 'clutch_comeback';
        topRoundHighlights.push({
          category: cat,
          round: r.round,
          frame: lastFrame,
          estMatchSec: klist[klist.length - 1].estMatchSec,
          score: 60 + klist.length * 18 + (sameFrame ? 20 : spanFrames <= 30 ? 10 : 0),
          actor: killer?.label || kid,
          actorModelKey: killer?.modelKey || kid,
          victim: klist.map((k) => k.victimLabel).join('+'),
          weaponKind: weaponKinds.join('+'),
          bounces: Math.max(...klist.map((k) => k.bounces)),
          summary: `${killer?.label || kid} ${klist.length}x multi-kill (${weaponKinds.join('+')}) in R${r.round}`,
        });
      }
    }

    if (roundFragKills >= 1 && r.winnerId && !multiKillRounds.some((m) => m.round === r.round && (m.weaponKinds.includes('frag') || m.weaponKinds.includes('shrapnel')))) {
      const fEv = evs.find((e) => e.type === 'kill' && (e.weaponKind === 'frag' || e.weaponKind === 'shrapnel'));
      if (fEv) {
        const killer = byPid.get(fEv.killerId);
        const victim = byPid.get(fEv.victimId);
        topRoundHighlights.push({
          category: 'frag',
          round: r.round,
          frame: fEv.frame || 0,
          estMatchSec: Math.round(((cumFramesBefore + (fEv.frame || 0)) / 60) * 100) / 100,
          score: 48,
          actor: killer?.label || fEv.killerId,
          actorModelKey: killer?.modelKey || fEv.killerId,
          victim: victim?.label || fEv.victimId,
          weaponKind: fEv.weaponKind,
          bounces: Number(fEv.bounces || 0),
          summary: `${killer?.label || fEv.killerId} frag airburst kill on ${victim?.label || fEv.victimId}`,
        });
      }
    }

    if (roundShotgunKills >= 1 && !multiKillRounds.some((m) => m.round === r.round && m.weaponKinds.includes('shotgun'))) {
      const sEv = evs.find((e) => e.type === 'kill' && e.weaponKind === 'shotgun');
      if (sEv) {
        const killer = byPid.get(sEv.killerId);
        const victim = byPid.get(sEv.victimId);
        topRoundHighlights.push({
          category: 'shotgun',
          round: r.round,
          frame: sEv.frame || 0,
          estMatchSec: Math.round(((cumFramesBefore + (sEv.frame || 0)) / 60) * 100) / 100,
          score: 46 + (roundShotgunKills >= 2 ? 20 : 0) + (plan.cell <= 44 ? 12 : 0),
          actor: killer?.label || sEv.killerId,
          actorModelKey: killer?.modelKey || sEv.killerId,
          victim: victim?.label || sEv.victimId,
          weaponKind: 'shotgun',
          bounces: Number(sEv.bounces || 0),
          summary: `${killer?.label || sEv.killerId} shotgun blast on ${victim?.label || sEv.victimId}`,
        });
      }
    }

    if (r.reason === 'mutual_kill') {
      mutualKillRounds += 1;
    }
    if (roundSuicides >= 2 || (r.reason === 'mutual_kill' && roundSuicides >= 1)) {
      const lastEv = evs[evs.length - 1];
      const f = lastEv?.frame || r.frames || 0;
      topRoundHighlights.push({
        category: 'chaos_speed',
        round: r.round,
        frame: f,
        estMatchSec: Math.round(((cumFramesBefore + f) / 60) * 100) / 100,
        score: 45 + roundSuicides * 15 + (plan.cell <= 44 ? 15 : 0) + (r.reason === 'mutual_kill' ? 15 : 0),
        actor: 'ALL',
        actorModelKey: 'chaos',
        victim: `${roundSuicides}_suicides`,
        weaponKind: r.reason,
        bounces: 0,
        summary: `R${r.round} chaos (${roundSuicides} suicides, reason=${r.reason}, cell=${plan.cell}px)`,
      });
    }

    cumFramesBefore += r.frames || 0;
  }

  // Keep only top 8 round highlights per match to keep editions.json lightweight
  topRoundHighlights.sort((a, b) => b.score - a.score);
  const prunedHighlights = topRoundHighlights.slice(0, 8);

  const winnerObj = playerCompact.find((p) => p.wonMatch) || null;
  const maxOppAvgMs = playerCompact
    .filter((p) => !p.wonMatch)
    .reduce((acc, p) => Math.max(acc, p.avgTimeMs || 0), 0);
  const fastModelUpset = Boolean(
    winnerObj && winnerObj.avgTimeMs > 0 && winnerObj.avgTimeMs <= 0.35 && maxOppAvgMs >= 2.5
  );

  return {
    maxBankBounceKill,
    maxBankBounces: maxBankBounceKill ? maxBankBounceKill.bounces : 0,
    doubleKillCount,
    tripleKillCount,
    homingSuicideCount,
    mutualKillRounds,
    fastModelUpset,
    multiKillRounds: multiKillRounds.slice(0, 6),
    topRoundHighlights: prunedHighlights,
  };
}

function runSingleEdition(editionIndex, baseSeed, opts, catalogLookup) {
  const t0 = performance.now();

  const buildOpts = {
    ruleset: opts.ruleset,
    f1Variant: opts.f1Variant,
    f2ChinaVariant: opts.f2ChinaVariant || undefined,
    f3SubMode: opts.f3SubMode,
    kothDefender: opts.kothDefender || undefined,
    kothCount: opts.kothCount || undefined,
    kothChallengers: opts.kothChallengers || undefined,
    cupEntrants: opts.cupEntrants || undefined,
    f4V1Pair: opts.f4V1 || undefined,
    f4V2Pair: opts.f4V2 || undefined,
    f5Models: opts.f5Models || undefined,
    f7SubMode: opts.f7SubMode || undefined,
    f8ChinaRivals: opts.f8ChinaRivals || undefined,
    f8ApexRivals: opts.f8ApexRivals || undefined,
    customModels: opts.customModels || undefined,
    customMatches: opts.roundsPerStage || undefined,
    customFirstTo: opts.target || undefined,
    roundsPerStage: opts.roundsPerStage || undefined,
    endMode: opts.endMode,
    targetValue: opts.target || undefined,
    roundScoring: opts.roundScoring,
    scoring: opts.scoring,
    mapMode: opts.mapMode,
    powerupPool: opts.powerupPool || undefined,
    baseSeed: String(baseSeed),
    rotateSeats: opts.rotateSeats,
    autoAdvance: true,
  };

  const config = buildFormatConfig(opts.formatId, buildOpts);
  const state = createTournamentState(config);

  const matchTelemetryList = [];
  let totalRounds = 0;
  let totalFrames = 0;
  let overtimeMatches = 0;
  let totalOvertimeRounds = 0;
  let suddenDeathCount = 0;
  let totalTimeouts = 0;
  let totalErrors = 0;
  let totalCircuitBreaks = 0;
  let compileErrors = 0;
  let wideMatches = 0;
  let wideDeaths = 0;
  let wideSuicides = 0;
  let wideRounds = 0;
  let wideFrames = 0;
  let narrowMatches = 0;
  let narrowDeaths = 0;
  let narrowSuicides = 0;
  let narrowRounds = 0;
  let narrowFrames = 0;

  let guard = 0;
  while (state.status !== 'completed' && state.status !== 'stopped' && guard < 200) {
    guard += 1;
    const plan = getCurrentMatchPlan(state);
    if (!plan) break;

    const matchPlayers = plan.entrants.map((ent, idx) => {
      const entry = resolveEntrantEntry(catalogLookup, ent, plan.ruleset);
      const sandbox = createSandbox({
        name: entry.name,
        source: entry.source,
        timeoutMs: opts.timeoutMs,
        useVm: opts.useVm,
      });
      return {
        id: `p${idx + 1}`,
        name: entry.name,
        sandbox,
        _entrant: ent,
        _entry: entry,
      };
    });

    const isPowerup = plan.ruleset === 'powerup';
    const match = new TankTroubleMatch({
      players: matchPlayers.map((p) => ({
        id: p.id,
        name: p.name,
        sandbox: p.sandbox,
      })),
      env: {
        cell: plan.cell,
        wide: plan.cell >= 60,
      },
      powerups: isPowerup
        ? { enabled: true, pool: plan.powerupPool }
        : { enabled: false },
      firstTo: plan.targetValue || plan.firstTo,
      endMode: plan.endMode,
      targetValue: plan.targetValue || plan.firstTo,
      roundScoring: plan.roundScoring,
      seed: plan.seed,
    });

    const summary = match.runToCompletion(100);
    const settleRes = recordTournamentMatchResult(state, summary);
    if (settleRes.suddenDeathTriggered) {
      suddenDeathCount += 1;
    }

    // Aggregate telemetry for this match
    const mRounds = summary.roundsPlayed || 0;
    const mFrames = summary.totalFrames || 0;
    const mOvertimeRounds = summary.overtimeRounds || 0;
    totalRounds += mRounds;
    totalFrames += mFrames;
    if (mOvertimeRounds > 0) {
      overtimeMatches += 1;
      totalOvertimeRounds += mOvertimeRounds;
    }

    const isNarrow = plan.cell <= 44;
    if (isNarrow) {
      narrowMatches += 1;
      narrowRounds += mRounds;
      narrowFrames += mFrames;
    } else {
      wideMatches += 1;
      wideRounds += mRounds;
      wideFrames += mFrames;
    }

    const weaponShotsTotal = { laser: 0, frag: 0, homing: 0, shotgun: 0 };
    const weaponKillsTotal = { laser: 0, frag: 0, homing: 0, shotgun: 0 };
    let mPickups = 0;
    let mKills = 0;
    let mBankKills = 0;
    let mDeaths = 0;
    let mSuicides = 0;
    let mWeaponKills = 0;

    const playerCompact = summary.players.map((p, idx) => {
      const ent = plan.entrants[idx];
      const st = p.stats || {};
      const sb = p.sandbox || {};
      const ws = st.weaponShotsByType || {};
      const wk = st.weaponKillsByType || {};
      const wsu = st.weaponSuicidesByType || {};
      const pb = st.pickupsByType || {};

      for (const w of ['laser', 'frag', 'homing', 'shotgun']) {
        weaponShotsTotal[w] += ws[w] || 0;
        weaponKillsTotal[w] += wk[w] || 0;
      }
      const pWk = (wk.laser || 0) + (wk.frag || 0) + (wk.homing || 0) + (wk.shotgun || 0);
      const pWsu = (wsu.laser || 0) + (wsu.frag || 0) + (wsu.homing || 0) + (wsu.shotgun || 0);

      mPickups += st.pickupsCollected || 0;
      mKills += st.kills || 0;
      mBankKills += st.bankShotKills || 0;
      mDeaths += st.deaths || 0;
      mSuicides += st.suicides || 0;
      mWeaponKills += pWk;

      if (isNarrow) {
        narrowDeaths += st.deaths || 0;
        narrowSuicides += st.suicides || 0;
      } else {
        wideDeaths += st.deaths || 0;
        wideSuicides += st.suicides || 0;
      }

      totalTimeouts += sb.timeoutCount || 0;
      totalErrors += sb.errorCount || 0;
      if (sb.tripped) totalCircuitBreaks += 1;
      if (sb.compileError) compileErrors += 1;

      return {
        key: ent.key,
        modelKey: ent.modelKey,
        entryId: matchPlayers[idx]?._entry?.id || null,
        label: ent.label,
        ruleset: ent.ruleset || plan.ruleset,
        team: ent.team || null,
        seat: idx + 1,
        score: p.score,
        wonMatch: p.wonMatch,
        roundsPlayed: st.roundsPlayed || 0,
        roundsWon: st.roundsWon || 0,
        roundsDrawn: st.roundsDrawn || 0,
        kills: st.kills || 0,
        bankShotKills: st.bankShotKills || 0,
        deaths: st.deaths || 0,
        suicides: st.suicides || 0,
        shotsFired: st.shotsFired || 0,
        hitsEnemy: st.hitsEnemy || 0,
        hitsSelf: st.hitsSelf || 0,
        pickupsCollected: st.pickupsCollected || 0,
        pickupsByType: {
          laser: pb.laser || 0,
          frag: pb.frag || 0,
          homing: pb.homing || 0,
          shotgun: pb.shotgun || 0,
          shield: pb.shield || 0,
        },
        weaponShotsByType: {
          laser: ws.laser || 0,
          frag: ws.frag || 0,
          homing: ws.homing || 0,
          shotgun: ws.shotgun || 0,
        },
        weaponKillsByType: {
          laser: wk.laser || 0,
          frag: wk.frag || 0,
          homing: wk.homing || 0,
          shotgun: wk.shotgun || 0,
        },
        weaponSuicidesByType: {
          laser: wsu.laser || 0,
          frag: wsu.frag || 0,
          homing: wsu.homing || 0,
          shotgun: wsu.shotgun || 0,
        },
        weaponKills: pWk,
        weaponSuicides: pWsu,
        shieldBlocks: st.shieldBlocks || 0,
        calls: sb.calls || 0,
        totalTimeMs: sb.totalTimeMs || 0,
        avgTimeMs: sb.avgTimeMs || 0,
        maxTimeMs: sb.maxTimeMs || 0,
        timeoutCount: sb.timeoutCount || 0,
        errorCount: sb.errorCount || 0,
        tripped: Boolean(sb.tripped),
        compileError: sb.compileError || null,
      };
    });

    const sortedByScore = playerCompact.slice().sort((a, b) => b.score - a.score || b.kills - a.kills);
    const scoreGap = sortedByScore.length >= 2 ? sortedByScore[0].score - sortedByScore[1].score : 0;
    const maxDeficitOvercome = computeMaxDeficitOvercome(summary.rounds, summary.winnerId);
    const distinctWeaponsFired = ['laser', 'frag', 'homing', 'shotgun'].filter(
      (w) => weaponShotsTotal[w] > 0
    ).length;
    const distinctWeaponsKilled = ['laser', 'frag', 'homing', 'shotgun'].filter(
      (w) => weaponKillsTotal[w] > 0
    ).length;

    const winnerObj = playerCompact.find((p) => p.wonMatch) || sortedByScore[0] || null;
    const matchHighlights = extractMatchHighlights(summary, plan, playerCompact);

    const tags = [];
    if (mOvertimeRounds > 0) tags.push(`overtime_${mOvertimeRounds}r`);
    if (plan.isSuddenDeath) tags.push('sudden_death');
    if (maxDeficitOvercome >= 2) tags.push(`comeback_def${maxDeficitOvercome}`);
    if (scoreGap <= 1 && mRounds >= 4) tags.push('nail_biter');
    if (distinctWeaponsKilled === 4) tags.push('all4_weapons_kill');
    else if (distinctWeaponsFired === 4) tags.push('all4_weapons_fired');
    if (matchHighlights.maxBankBounces >= 4) tags.push(`bank_${matchHighlights.maxBankBounces}b`);
    if (matchHighlights.tripleKillCount > 0) tags.push('triple_kill');
    else if (matchHighlights.doubleKillCount > 0) tags.push('double_kill');
    if (matchHighlights.homingSuicideCount > 0) tags.push('homing_boomerang');
    if (matchHighlights.fastModelUpset) tags.push('fast_upset');

    let matchDrama = 0;
    if (mOvertimeRounds > 0) matchDrama += 35 + mOvertimeRounds * 10;
    if (plan.isSuddenDeath) matchDrama += 40;
    if (maxDeficitOvercome >= 3) matchDrama += 30;
    else if (maxDeficitOvercome >= 2) matchDrama += 18;
    if (scoreGap <= 1) matchDrama += 15;
    if (distinctWeaponsKilled === 4) matchDrama += 25;
    else if (distinctWeaponsFired === 4) matchDrama += 10;
    if (matchHighlights.maxBankBounces >= 4) matchDrama += 10 + Math.min(20, (matchHighlights.maxBankBounces - 3) * 5);
    if (matchHighlights.doubleKillCount > 0 || matchHighlights.tripleKillCount > 0) matchDrama += 12;
    matchDrama += Math.min(15, mWeaponKills * 1.5);
    if (plan.stageId === 'grand_final' || plan.stageId === 'cross_gen_series' || plan.stageId === 'apex_challenge') {
      matchDrama += 12;
    }

    matchTelemetryList.push({
      globalMatchNumber: plan.globalMatchNumber,
      stageIndex: plan.stageIndex,
      stageId: plan.stageId,
      stageShortTitle: plan.stageShortTitle,
      matchIndexInStage: plan.matchIndexInStage,
      seed: String(plan.seed),
      cell: plan.cell,
      ruleset: plan.ruleset,
      powerupPool: isPowerup ? (plan.powerupPool || null) : null,
      endMode: plan.endMode,
      targetValue: plan.targetValue,
      roundScoring: plan.roundScoring,
      isSuddenDeath: plan.isSuddenDeath,
      roundsPlayed: mRounds,
      overtimeRounds: mOvertimeRounds,
      totalFrames: mFrames,
      est1xSec: Math.round((mFrames / 60) * 100) / 100,
      winnerKey: winnerObj?.key || null,
      winnerModelKey: winnerObj?.modelKey || null,
      winnerLabel: winnerObj?.label || null,
      scoresStr: sortedByScore.map((p) => `${p.label}:${p.score}`).join(' | '),
      scoreGap,
      maxDeficitOvercome,
      totalPickups: mPickups,
      totalKills: mKills,
      totalBankShotKills: mBankKills,
      totalDeaths: mDeaths,
      totalSuicides: mSuicides,
      totalWeaponKills: mWeaponKills,
      weaponShotsTotal,
      weaponKillsTotal,
      distinctWeaponsFired,
      distinctWeaponsKilled,
      highlights: matchHighlights,
      dramaScore: Math.round(matchDrama * 10) / 10,
      tags,
      players: playerCompact,
    });

    if (state.status === 'between_matches') {
      advanceToNextMatch(state);
    }
  }

  const overall = getOverallStandings(state, state.stages.length - 1);
  const champion = overall[0] || null;
  const runnerUp = overall[1] || null;
  const finalStage = state.stages[state.stages.length - 1];

  // F1-specific lineage tracking (which group did the champion / wildcard winner come from?)
  let f1Meta = null;
  if (opts.formatId === 'F1_tier_championship') {
    const groupStages = state.stages.filter((s) => s.stageId.startsWith('group_'));
    const groupWinners = {};
    const groupRunnersUp = {};
    for (const gs of groupStages) {
      groupWinners[gs.stageId] = gs.standings[0]?.modelKey || null;
      groupRunnersUp[gs.stageId] = gs.standings[1]?.modelKey || null;
    }
    const wildcardStage = state.stages.find((s) => s.stageId === 'wildcard_playin');
    const wildcardWinner = wildcardStage?.standings?.[0]?.modelKey || null;
    let wildcardOriginGroup = null;
    if (wildcardWinner) {
      for (const [gid, mk] of Object.entries(groupRunnersUp)) {
        if (mk === wildcardWinner) {
          wildcardOriginGroup = gid;
          break;
        }
      }
      if (!wildcardOriginGroup) {
        // Fallback: check advancementNotes
        const note = (wildcardStage?.advancementNotes || []).find((n) =>
          n.includes(formatModelLabel(wildcardWinner))
        );
        wildcardOriginGroup = note || 'dedup_fallback';
      }
    }
    const wildcardWonFinal = Boolean(wildcardWinner && champion && champion.modelKey === wildcardWinner);
    let championOriginGroup = null;
    if (champion) {
      if (wildcardWonFinal) {
        championOriginGroup = 'wildcard_playin';
      } else {
        for (const [gid, mk] of Object.entries(groupWinners)) {
          if (mk === champion.modelKey) {
            championOriginGroup = gid;
            break;
          }
        }
      }
    }
    f1Meta = {
      variant: opts.f1Variant,
      groupWinners,
      groupRunnersUp,
      wildcardWinner,
      wildcardOriginGroup,
      wildcardWonFinal,
      championOriginGroup,
      championTier: champion ? MODEL_TIER_MAP[champion.modelKey] || 'unknown' : null,
      finalEntrants: (finalStage?.entrants || []).map((e) => e.modelKey),
    };
  }

  // F2-specific lineage tracking
  let f2Meta = null;
  if (opts.formatId === 'F2_faction_masters') {
    const chiefs = {};
    for (const st of state.stages) {
      if (st.stageId.startsWith('group_')) {
        chiefs[st.stageId] = st.standings[0]?.modelKey || null;
      }
    }
    f2Meta = {
      chiefs,
      championFamily: champion ? MODEL_FAMILY_MAP[champion.modelKey] || 'unknown' : null,
    };
  }

  // F8-specific Doubao Gauntlet progression tracking
  let f8Meta = null;
  if (opts.formatId === 'F8_doubao_gauntlet') {
    const trial = state.stages.find((s) => s.stageId === 'doubao_trial');
    const breakout = state.stages.find((s) => s.stageId === 'china_breakout');
    const apex = state.stages.find((s) => s.stageId === 'apex_challenge');
    const isDoubao = (mk) => MODEL_FAMILY_MAP[mk] === 'Doubao';
    const trialAdv = (trial?.standings || []).slice(0, 2).map((r) => r.modelKey);
    const breakoutTop2 = (breakout?.standings || []).slice(0, 2).map((r) => r.modelKey);
    const doubaoReachedApex = breakoutTop2.filter(isDoubao);
    const doubaoWonApex = Boolean(champion && isDoubao(champion.modelKey));
    f8Meta = {
      trialAdvancers: trialAdv,
      breakoutAdvancers: breakoutTop2,
      doubaoReachedApex,
      doubaoReachedApexCount: doubaoReachedApex.length,
      doubaoWonApex,
      championFamily: champion ? MODEL_FAMILY_MAP[champion.modelKey] || 'unknown' : null,
    };
  }

  const f4CrossGen = getF4CrossGenSummary(state);
  const f5Ironman = state.config?.sharedLeaderboard ? getIronmanStandings(state) : null;
  const f3Koth = state.koth || null;

  // Edition-level drama score
  const finalGap =
    overall.length >= 2 ? Math.round((overall[0].points - overall[1].points) * 100) / 100 : 0;
  const editionTags = [];
  if (overtimeMatches > 0) editionTags.push(`ot_matches:${overtimeMatches}`);
  if (suddenDeathCount > 0) editionTags.push(`sd:${suddenDeathCount}`);
  if (f1Meta?.wildcardWonFinal) editionTags.push('wildcard_champion');
  if (finalGap <= 1) editionTags.push('close_final');
  const all4KilledMatches = matchTelemetryList.filter((m) => m.distinctWeaponsKilled === 4).length;
  const all4FiredMatches = matchTelemetryList.filter((m) => m.distinctWeaponsFired === 4).length;
  const comebackMatches = matchTelemetryList.filter((m) => m.maxDeficitOvercome >= 2).length;
  if (all4KilledMatches > 0) editionTags.push(`all4_kill:${all4KilledMatches}`);
  if (comebackMatches > 0) editionTags.push(`comebacks:${comebackMatches}`);
  if (f4CrossGen && f4CrossGen.leader === 'V2') editionTags.push('v2_faction_upset');
  if (f3Koth && f3Koth.dethronedBy) editionTags.push(`dethroned_by:${f3Koth.dethronedBy}`);

  const topMatchDrama = matchTelemetryList.reduce((acc, m) => Math.max(acc, m.dramaScore), 0);
  let editionDrama =
    topMatchDrama +
    overtimeMatches * 15 +
    suddenDeathCount * 25 +
    all4KilledMatches * 18 +
    comebackMatches * 10 +
    (finalGap <= 1 ? 15 : finalGap <= 2 ? 7 : 0) +
    (f1Meta?.wildcardWonFinal ? 35 : 0);

  const elapsedMs = performance.now() - t0;

  return {
    editionIndex,
    baseSeed: String(baseSeed),
    status: state.status,
    elapsedMs: Math.round(elapsedMs * 10) / 10,
    totalMatches: matchTelemetryList.length,
    totalRounds,
    totalFrames,
    est1xSec: Math.round((totalFrames / 60) * 100) / 100,
    overtimeMatches,
    totalOvertimeRounds,
    suddenDeathCount,
    all4FiredMatches,
    all4KilledMatches,
    comebackMatches,
    wideMatches,
    wideRounds,
    wideFrames,
    wideDeaths,
    wideSuicides,
    narrowMatches,
    narrowRounds,
    narrowFrames,
    narrowDeaths,
    narrowSuicides,
    totalTimeouts,
    totalErrors,
    totalCircuitBreaks,
    compileErrors,
    champion: champion
      ? {
          key: champion.key,
          modelKey: champion.modelKey,
          label: champion.label,
          team: champion.team || null,
          points: champion.points,
          matchWins: champion.matchWins,
          roundWins: champion.roundWins,
          kills: champion.kills,
          deaths: champion.deaths,
          suicides: champion.suicides,
          weaponKills: champion.weaponKills,
        }
      : null,
    runnerUp: runnerUp
      ? {
          key: runnerUp.key,
          modelKey: runnerUp.modelKey,
          label: runnerUp.label,
          team: runnerUp.team || null,
          points: runnerUp.points,
          matchWins: runnerUp.matchWins,
          roundWins: runnerUp.roundWins,
          kills: runnerUp.kills,
        }
      : null,
    finalGap,
    editionDrama: Math.round(editionDrama * 10) / 10,
    editionTags,
    f1Meta,
    f2Meta,
    f4CrossGen,
    f5Ironman,
    f3Koth,
    f8Meta,
    stages: state.stages.map((s) => ({
      stageId: s.stageId,
      shortTitle: s.shortTitle,
      ruleset: s.ruleset,
      matchesPlayed: s.matchRecords.length,
      suddenDeathAdded: s.suddenDeathAdded,
      advancementNotes: s.advancementNotes,
      standings: s.standings.map((r) => ({
        rank: r.rank,
        key: r.key,
        modelKey: r.modelKey,
        label: r.label,
        team: r.team || null,
        points: r.points,
        classicPoints: r.classicPoints,
        powerupPoints: r.powerupPoints,
        matchWins: r.matchWins,
        roundWins: r.roundWins,
        kills: r.kills,
        deaths: r.deaths,
        suicides: r.suicides,
        weaponKills: r.weaponKills,
      })),
    })),
    matches: matchTelemetryList,
  };
}

/* ==================== Worker Thread Entry ==================== */

if (!isMainThread) {
  const { catalogEntries, opts } = workerData;
  const lookup = buildCatalogLookup(catalogEntries);
  parentPort.on('message', (task) => {
    try {
      const result = runSingleEdition(task.editionIndex, task.baseSeed, opts, lookup);
      parentPort.postMessage({ ok: true, editionIndex: task.editionIndex, result });
    } catch (err) {
      parentPort.postMessage({
        ok: false,
        editionIndex: task.editionIndex,
        error: err && err.stack ? err.stack : String(err),
      });
    }
  });
}

/* ==================== Main Thread CLI & Aggregation ==================== */

function printHelp() {
  console.log(`
Tank Trouble AI Arena — Headless Multi-Format Tournament Simulator

Usage:
  node run_tournament_sim.mjs [options]

Options:
  --format <F1..F8|id>      Tournament format (default: F2)
  --ruleset <classic|powerup> Base ruleset (default: powerup)
  --f1-variant <direct|wildcard> F1 bracket variant (default: direct)
  --f2-china-variant <china_mix|doubao_family> F2 D-group lineup (default: china_mix)
  --f3-submode <cup|koth>   F3 1v1 sub-mode (default: cup)
  --koth-defender <key>     F3 KOTH initial defender modelKey
  --koth-count <N>          F3 KOTH challenger count (default: 5)
  --koth-challengers <csv>  Explicit F3 KOTH challenger modelKeys
  --cup-entrants <csv>      4 modelKeys for F3 cup
  --f4-v1 <csv>             2 modelKeys for F4 V1 pair
  --f4-v2 <csv>             2 modelKeys for F4 V2 pair
  --f5-models <csv>         4 modelKeys for F5 ironman
  --f7-submode <series|ironman|cup> F7 Doubao Civil War sub-mode (default: series)
  --f8-china-rivals <csv>   2 China rivals for F8 Stage 2 (default: ds_flash,glm_5_3)
  --f8-apex-rivals <csv>    2 Apex rivals for F8 Stage 3 (default: gpt_6_2_sol,claude_fable_5_2)
  --custom-models <csv>     ModelKeys for F6 custom
  --editions <N>            Number of deterministic editions (default: 10)
  --base-seed <N>           Starting base seed (default: 20261130)
  --seed-step <N>           Seed increment per edition (default: 1000)
  --rounds-per-stage <N>    Override rounds (matches) per stage
  --end-mode <first_to|fixed_rounds> Match end condition (default: first_to)
  --target <N>              Override target score or fixed rounds X
  --round-scoring <survival|combat> Per-round scoring strategy (default: survival)
  --scoring <cumulative|win_count|f1_rank|round_plus_bonus> Stage scoring (default: cumulative)
  --map-mode <wide|narrow|alternate|random_pool> Map mode (default: wide)
  --powerup-pool <preset|csv> Powerup pool preset or csv (default: standard)
  --no-rotate-seats         Disable clockwise seat rotation
  --concurrency <K>         Worker threads count (default: min(8, cpus-2))
  --timeout-ms <N>          Sandbox soft timeout budget ms (default: 50)
  --no-vm                   Disable node:vm isolation (default: true)
  --suite-id <id>           Output folder name under research/runs/tournament_sim/
  --out-dir <path>          Explicit output directory
  --quiet                   Minimal stdout logging
  -h, --help                Show help
`.trim());
}

function parseCsvArg(val) {
  if (!val) return null;
  const arr = String(val)
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
  return arr.length > 0 ? arr : null;
}

function parseArgs(argv) {
  const defaultConc = Math.min(8, Math.max(1, os.cpus().length - 2));
  const opts = {
    formatId: 'F2_faction_masters',
    ruleset: 'powerup',
    f1Variant: 'direct',
    f2ChinaVariant: 'china_mix',
    f3SubMode: 'cup',
    kothDefender: null,
    kothCount: 5,
    kothChallengers: null,
    cupEntrants: null,
    f4V1: null,
    f4V2: null,
    f5Models: null,
    f7SubMode: 'series',
    f8ChinaRivals: null,
    f8ApexRivals: null,
    customModels: null,
    editions: 10,
    baseSeed: 20261130,
    seedStep: 1000,
    roundsPerStage: null,
    endMode: 'first_to',
    target: null,
    roundScoring: 'survival',
    scoring: 'cumulative',
    mapMode: 'wide',
    powerupPool: 'standard',
    rotateSeats: true,
    concurrency: defaultConc,
    timeoutMs: 50,
    useVm: true,
    suiteId: null,
    outDir: null,
    quiet: false,
    help: false,
  };

  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '-h' || a === '--help') opts.help = true;
    else if (a === '--format') {
      const raw = String(argv[++i] || '').trim().toLowerCase();
      if (!FORMAT_ALIASES[raw]) {
        throw new Error(`Unsupported --format "${raw}"`);
      }
      opts.formatId = FORMAT_ALIASES[raw];
    } else if (a === '--ruleset') opts.ruleset = String(argv[++i] || 'powerup').toLowerCase();
    else if (a === '--f1-variant') opts.f1Variant = String(argv[++i] || 'direct').toLowerCase();
    else if (a === '--f2-china-variant') opts.f2ChinaVariant = String(argv[++i] || 'china_mix').toLowerCase();
    else if (a === '--f3-submode') opts.f3SubMode = String(argv[++i] || 'cup').toLowerCase();
    else if (a === '--koth-defender') opts.kothDefender = String(argv[++i] || '').trim();
    else if (a === '--koth-count') opts.kothCount = Math.max(2, parseInt(argv[++i], 10) || 5);
    else if (a === '--koth-challengers') opts.kothChallengers = parseCsvArg(argv[++i]);
    else if (a === '--cup-entrants') opts.cupEntrants = parseCsvArg(argv[++i]);
    else if (a === '--f4-v1') opts.f4V1 = parseCsvArg(argv[++i]);
    else if (a === '--f4-v2') opts.f4V2 = parseCsvArg(argv[++i]);
    else if (a === '--f5-models') opts.f5Models = parseCsvArg(argv[++i]);
    else if (a === '--f7-submode') opts.f7SubMode = String(argv[++i] || 'series').toLowerCase();
    else if (a === '--f8-china-rivals') opts.f8ChinaRivals = parseCsvArg(argv[++i]);
    else if (a === '--f8-apex-rivals') opts.f8ApexRivals = parseCsvArg(argv[++i]);
    else if (a === '--custom-models') opts.customModels = parseCsvArg(argv[++i]);
    else if (a === '--editions') opts.editions = Math.max(1, parseInt(argv[++i], 10) || 10);
    else if (a === '--base-seed') opts.baseSeed = parseInt(argv[++i], 10) || 20261130;
    else if (a === '--seed-step') opts.seedStep = parseInt(argv[++i], 10) || 1000;
    else if (a === '--rounds-per-stage') opts.roundsPerStage = Math.max(1, parseInt(argv[++i], 10));
    else if (a === '--end-mode') opts.endMode = String(argv[++i] || 'first_to').toLowerCase();
    else if (a === '--target') opts.target = Math.max(1, parseInt(argv[++i], 10));
    else if (a === '--round-scoring') opts.roundScoring = String(argv[++i] || 'survival').toLowerCase();
    else if (a === '--scoring') opts.scoring = String(argv[++i] || 'cumulative').toLowerCase();
    else if (a === '--map-mode') opts.mapMode = String(argv[++i] || 'wide').toLowerCase();
    else if (a === '--powerup-pool') {
      const raw = String(argv[++i] || 'standard').trim();
      opts.powerupPool = raw.includes(',') ? parseCsvArg(raw) : raw;
    } else if (a === '--no-rotate-seats') opts.rotateSeats = false;
    else if (a === '--concurrency') opts.concurrency = Math.max(1, parseInt(argv[++i], 10) || 1);
    else if (a === '--timeout-ms') opts.timeoutMs = Math.max(1, Number(argv[++i]) || 50);
    else if (a === '--no-vm') opts.useVm = false;
    else if (a === '--suite-id') opts.suiteId = String(argv[++i] || '').trim();
    else if (a === '--out-dir') opts.outDir = path.resolve(argv[++i]);
    else if (a === '--quiet') opts.quiet = true;
    else {
      throw new Error(`Unknown CLI argument: ${a}`);
    }
  }

  return opts;
}

function csvEscape(v) {
  const s =
    typeof v === 'number'
      ? Number.isInteger(v)
        ? String(v)
        : v.toFixed(4)
      : String(v ?? '');
  if (/[",\n]/.test(s)) return `"${s.replace(/"/g, '""')}"`;
  return s;
}

function mean(arr) {
  if (!arr.length) return 0;
  return arr.reduce((a, b) => a + b, 0) / arr.length;
}

function stdDev(arr) {
  if (arr.length <= 1) return 0;
  const m = mean(arr);
  const variance = arr.reduce((acc, v) => acc + (v - m) ** 2, 0) / arr.length;
  return Math.sqrt(variance);
}

function countMapToSortedList(mapObj, total) {
  return Object.entries(mapObj)
    .map(([key, count]) => ({
      key,
      label: formatModelLabel(key),
      count,
      rate: total > 0 ? Math.round((count / total) * 10000) / 10000 : 0,
    }))
    .sort((a, b) => b.count - a.count || a.key.localeCompare(b.key));
}

function shannonEntropy(countsMap) {
  const vals = Object.values(countsMap).filter((v) => v > 0);
  const sum = vals.reduce((a, b) => a + b, 0);
  if (sum <= 0) return 0;
  let h = 0;
  for (const v of vals) {
    const p = v / sum;
    h -= p * Math.log2(p);
  }
  return Math.round(h * 10000) / 10000;
}

async function runEditionsPool(tasks, catalogEntries, opts) {
  const workerCount = Math.min(opts.concurrency, tasks.length);

  if (workerCount <= 1) {
    const lookup = buildCatalogLookup(catalogEntries);
    const results = new Array(tasks.length);
    for (const task of tasks) {
      results[task.editionIndex] = runSingleEdition(task.editionIndex, task.baseSeed, opts, lookup);
      if (!opts.quiet) {
        const r = results[task.editionIndex];
        console.log(
          `  [Ed ${task.editionIndex + 1}/${tasks.length}] seed=${task.baseSeed} -> champ=${r.champion?.label || 'N/A'} | matches=${r.totalMatches} rounds=${r.totalRounds} 1x=${r.est1xSec}s ot=${r.overtimeMatches} sd=${r.suddenDeathCount} (${r.elapsedMs}ms)`
        );
      }
    }
    return results;
  }

  return new Promise((resolve, reject) => {
    const results = new Array(tasks.length);
    let nextIdx = 0;
    let completed = 0;
    let failed = false;
    const workers = [];

    const cleanup = async () => {
      await Promise.all(workers.map((w) => w.terminate().catch(() => {})));
    };

    const dispatch = (worker) => {
      if (failed) return;
      if (nextIdx >= tasks.length) return;
      const task = tasks[nextIdx++];
      worker.postMessage(task);
    };

    for (let i = 0; i < workerCount; i++) {
      const worker = new Worker(__filename, {
        workerData: { catalogEntries, opts },
      });
      workers.push(worker);

      worker.on('message', async (msg) => {
        if (failed) return;
        if (!msg.ok) {
          failed = true;
          await cleanup();
          reject(new Error(`Edition ${msg.editionIndex} failed:\n${msg.error}`));
          return;
        }
        results[msg.editionIndex] = msg.result;
        completed += 1;
        if (!opts.quiet) {
          const r = msg.result;
          console.log(
            `  [Ed ${msg.editionIndex + 1}/${tasks.length}] seed=${r.baseSeed} -> champ=${r.champion?.label || 'N/A'} | matches=${r.totalMatches} rounds=${r.totalRounds} 1x=${r.est1xSec}s ot=${r.overtimeMatches} sd=${r.suddenDeathCount} (${r.elapsedMs}ms)`
          );
        }
        if (completed >= tasks.length) {
          await cleanup();
          resolve(results);
        } else {
          dispatch(worker);
        }
      });

      worker.on('error', async (err) => {
        if (failed) return;
        failed = true;
        await cleanup();
        reject(err);
      });

      dispatch(worker);
    }
  });
}

function aggregateSuite(editions, opts, wallTimeMs) {
  const n = editions.length;
  const totalMatches = editions.reduce((a, e) => a + e.totalMatches, 0);
  const totalRounds = editions.reduce((a, e) => a + e.totalRounds, 0);
  const totalFrames = editions.reduce((a, e) => a + e.totalFrames, 0);
  const total1xSec = totalFrames / 60;

  const edition1xArr = editions.map((e) => e.est1xSec);
  const match1xArr = editions.flatMap((e) => e.matches.map((m) => m.est1xSec));
  const matchRoundsArr = editions.flatMap((e) => e.matches.map((m) => m.roundsPlayed));

  const overtimeMatches = editions.reduce((a, e) => a + e.overtimeMatches, 0);
  const totalOvertimeRounds = editions.reduce((a, e) => a + e.totalOvertimeRounds, 0);
  const editionsWithOvertime = editions.filter((e) => e.overtimeMatches > 0).length;
  const suddenDeathCount = editions.reduce((a, e) => a + e.suddenDeathCount, 0);
  const editionsWithSuddenDeath = editions.filter((e) => e.suddenDeathCount > 0).length;

  const allMatches = editions.flatMap((e) =>
    e.matches.map((m) => ({ ...m, editionIndex: e.editionIndex, editionBaseSeed: e.baseSeed }))
  );
  const closeMatches = allMatches.filter((m) => m.scoreGap <= 1).length;
  const comebackMatches = allMatches.filter((m) => m.maxDeficitOvercome >= 2).length;
  const all4FiredMatches = allMatches.filter((m) => m.distinctWeaponsFired === 4).length;
  const all4KilledMatches = allMatches.filter((m) => m.distinctWeaponsKilled === 4).length;

  const totalTimeouts = editions.reduce((a, e) => a + e.totalTimeouts, 0);
  const totalErrors = editions.reduce((a, e) => a + e.totalErrors, 0);
  const totalCircuitBreaks = editions.reduce((a, e) => a + e.totalCircuitBreaks, 0);
  const compileErrors = editions.reduce((a, e) => a + e.compileErrors, 0);

  // Map cell split (wide vs narrow)
  const wideStats = {
    matches: editions.reduce((a, e) => a + e.wideMatches, 0),
    rounds: editions.reduce((a, e) => a + e.wideRounds, 0),
    frames: editions.reduce((a, e) => a + e.wideFrames, 0),
    deaths: editions.reduce((a, e) => a + e.wideDeaths, 0),
    suicides: editions.reduce((a, e) => a + e.wideSuicides, 0),
  };
  wideStats.suicideRate = wideStats.deaths > 0 ? wideStats.suicides / wideStats.deaths : 0;
  wideStats.avgRoundSec = wideStats.rounds > 0 ? wideStats.frames / 60 / wideStats.rounds : 0;

  const narrowStats = {
    matches: editions.reduce((a, e) => a + e.narrowMatches, 0),
    rounds: editions.reduce((a, e) => a + e.narrowRounds, 0),
    frames: editions.reduce((a, e) => a + e.narrowFrames, 0),
    deaths: editions.reduce((a, e) => a + e.narrowDeaths, 0),
    suicides: editions.reduce((a, e) => a + e.narrowSuicides, 0),
  };
  narrowStats.suicideRate = narrowStats.deaths > 0 ? narrowStats.suicides / narrowStats.deaths : 0;
  narrowStats.avgRoundSec = narrowStats.rounds > 0 ? narrowStats.frames / 60 / narrowStats.rounds : 0;

  // Champion & Runner-Up counts
  const champCounts = {};
  const runnerUpCounts = {};
  for (const e of editions) {
    if (e.champion) {
      const ck = e.champion.key || e.champion.modelKey;
      champCounts[ck] = (champCounts[ck] || 0) + 1;
    }
    if (e.runnerUp) {
      const rk = e.runnerUp.key || e.runnerUp.modelKey;
      runnerUpCounts[rk] = (runnerUpCounts[rk] || 0) + 1;
    }
  }
  const championsRanked = countMapToSortedList(champCounts, n);

  // Stage-level winner / runner-up distributions
  const stageAggMap = new Map();
  for (const e of editions) {
    for (const s of e.stages) {
      if (!stageAggMap.has(s.stageId)) {
        stageAggMap.set(s.stageId, {
          stageId: s.stageId,
          shortTitle: s.shortTitle,
          ruleset: s.ruleset,
          editions: 0,
          matchesTotal: 0,
          suddenDeathTriggeredCount: 0,
          rank1Counts: {},
          rank2Counts: {},
          entrantCounts: {},
        });
      }
      const sa = stageAggMap.get(s.stageId);
      sa.editions += 1;
      sa.matchesTotal += s.matchesPlayed;
      if (s.suddenDeathAdded) sa.suddenDeathTriggeredCount += 1;
      for (const r of s.standings) {
        const rk = r.key || r.modelKey;
        sa.entrantCounts[rk] = (sa.entrantCounts[rk] || 0) + 1;
      }
      if (s.standings[0]) {
        const k1 = s.standings[0].key || s.standings[0].modelKey;
        sa.rank1Counts[k1] = (sa.rank1Counts[k1] || 0) + 1;
      }
      if (s.standings[1]) {
        const k2 = s.standings[1].key || s.standings[1].modelKey;
        sa.rank2Counts[k2] = (sa.rank2Counts[k2] || 0) + 1;
      }
    }
  }
  const stageBreakdown = Array.from(stageAggMap.values()).map((sa) => ({
    stageId: sa.stageId,
    shortTitle: sa.shortTitle,
    ruleset: sa.ruleset,
    editions: sa.editions,
    avgMatches: Math.round((sa.matchesTotal / sa.editions) * 100) / 100,
    suddenDeathTriggeredCount: sa.suddenDeathTriggeredCount,
    suddenDeathRate: Math.round((sa.suddenDeathTriggeredCount / sa.editions) * 10000) / 10000,
    winners: countMapToSortedList(sa.rank1Counts, sa.editions),
    runnersUp: countMapToSortedList(sa.rank2Counts, sa.editions),
    entrants: countMapToSortedList(sa.entrantCounts, sa.editions),
  }));

  // Per-model aggregation (keyed by entrant key, preserving @V1/@V2 if F4)
  const modelMap = new Map();
  const ensureModel = (key, modelKey, label, team, ruleset) => {
    if (!modelMap.has(key)) {
      modelMap.set(key, {
        key,
        modelKey,
        label: label || formatModelLabel(modelKey),
        tier: MODEL_TIER_MAP[modelKey] || 'other',
        family: MODEL_FAMILY_MAP[modelKey] || 'Other',
        team: team || null,
        rulesetSeen: new Set(),
        editionsParticipated: 0,
        championCount: 0,
        runnerUpCount: 0,
        finalAppearances: 0,
        stageWins: 0,
        matchesPlayed: 0,
        matchWins: 0,
        roundsPlayed: 0,
        roundsWon: 0,
        roundsDrawn: 0,
        totalMatchScore: 0,
        kills: 0,
        bankShotKills: 0,
        deaths: 0,
        suicides: 0,
        shotsFired: 0,
        hitsEnemy: 0,
        hitsSelf: 0,
        pickupsCollected: 0,
        laserShots: 0,
        fragShots: 0,
        homingShots: 0,
        shotgunShots: 0,
        laserKills: 0,
        fragKills: 0,
        homingKills: 0,
        shotgunKills: 0,
        laserSuicides: 0,
        fragSuicides: 0,
        homingSuicides: 0,
        shotgunSuicides: 0,
        weaponKills: 0,
        weaponSuicides: 0,
        shieldBlocks: 0,
        calls: 0,
        totalTimeMs: 0,
        maxTimeMs: 0,
        timeoutCount: 0,
        errorCount: 0,
        circuitBreaks: 0,
      });
    }
    const row = modelMap.get(key);
    if (ruleset) row.rulesetSeen.add(ruleset);
    if (team && !row.team) row.team = team;
    return row;
  };

  for (const e of editions) {
    const seenInEdition = new Set();
    const lastStage = e.stages[e.stages.length - 1];
    const finalKeys = new Set((lastStage?.standings || []).map((r) => r.key || r.modelKey));

    for (const st of e.stages) {
      if (st.standings[0]) {
        const s1 = st.standings[0];
        const row = ensureModel(s1.key || s1.modelKey, s1.modelKey, s1.label, s1.team, st.ruleset);
        row.stageWins += 1;
      }
      for (const r of st.standings) {
        const rk = r.key || r.modelKey;
        ensureModel(rk, r.modelKey, r.label, r.team, st.ruleset);
        seenInEdition.add(rk);
      }
    }

    for (const rk of seenInEdition) {
      const row = modelMap.get(rk);
      if (row) row.editionsParticipated += 1;
      if (finalKeys.has(rk) && row) row.finalAppearances += 1;
    }

    if (e.champion) {
      const ck = e.champion.key || e.champion.modelKey;
      const row = ensureModel(ck, e.champion.modelKey, e.champion.label, e.champion.team, null);
      row.championCount += 1;
    }
    if (e.runnerUp) {
      const rk = e.runnerUp.key || e.runnerUp.modelKey;
      const row = ensureModel(rk, e.runnerUp.modelKey, e.runnerUp.label, e.runnerUp.team, null);
      row.runnerUpCount += 1;
    }

    for (const m of e.matches) {
      for (const p of m.players) {
        const row = ensureModel(p.key, p.modelKey, p.label, p.team, p.ruleset);
        row.matchesPlayed += 1;
        if (p.wonMatch) row.matchWins += 1;
        row.roundsPlayed += p.roundsPlayed;
        row.roundsWon += p.roundsWon;
        row.roundsDrawn += p.roundsDrawn;
        row.totalMatchScore += p.score;
        row.kills += p.kills;
        row.bankShotKills += p.bankShotKills;
        row.deaths += p.deaths;
        row.suicides += p.suicides;
        row.shotsFired += p.shotsFired;
        row.hitsEnemy += p.hitsEnemy;
        row.hitsSelf += p.hitsSelf;
        row.pickupsCollected += p.pickupsCollected;
        row.laserShots += p.weaponShotsByType.laser;
        row.fragShots += p.weaponShotsByType.frag;
        row.homingShots += p.weaponShotsByType.homing;
        row.shotgunShots += p.weaponShotsByType.shotgun;
        row.laserKills += p.weaponKillsByType.laser;
        row.fragKills += p.weaponKillsByType.frag;
        row.homingKills += p.weaponKillsByType.homing;
        row.shotgunKills += p.weaponKillsByType.shotgun;
        row.laserSuicides += p.weaponSuicidesByType.laser;
        row.fragSuicides += p.weaponSuicidesByType.frag;
        row.homingSuicides += p.weaponSuicidesByType.homing;
        row.shotgunSuicides += p.weaponSuicidesByType.shotgun;
        row.weaponKills += p.weaponKills;
        row.weaponSuicides += p.weaponSuicides;
        row.shieldBlocks += p.shieldBlocks;
        row.calls += p.calls;
        row.totalTimeMs += p.totalTimeMs;
        if (p.maxTimeMs > row.maxTimeMs) row.maxTimeMs = p.maxTimeMs;
        row.timeoutCount += p.timeoutCount;
        row.errorCount += p.errorCount;
        if (p.tripped) row.circuitBreaks += 1;
      }
    }
  }

  const modelsAgg = Array.from(modelMap.values())
    .map((r) => ({
      ...r,
      rulesetSeen: Array.from(r.rulesetSeen).sort().join('+'),
      championRate: n > 0 ? Math.round((r.championCount / n) * 10000) / 10000 : 0,
      finalRate:
        r.editionsParticipated > 0
          ? Math.round((r.finalAppearances / r.editionsParticipated) * 10000) / 10000
          : 0,
      matchWinRate:
        r.matchesPlayed > 0 ? Math.round((r.matchWins / r.matchesPlayed) * 10000) / 10000 : 0,
      roundWinRate:
        r.roundsPlayed > 0 ? Math.round((r.roundsWon / r.roundsPlayed) * 10000) / 10000 : 0,
      killsPerRound:
        r.roundsPlayed > 0 ? Math.round((r.kills / r.roundsPlayed) * 10000) / 10000 : 0,
      suicideRate: r.deaths > 0 ? Math.round((r.suicides / r.deaths) * 10000) / 10000 : 0,
      hitRate: r.shotsFired > 0 ? Math.round((r.hitsEnemy / r.shotsFired) * 10000) / 10000 : 0,
      pickupsPerRound:
        r.roundsPlayed > 0
          ? Math.round((r.pickupsCollected / r.roundsPlayed) * 10000) / 10000
          : 0,
      avgDecisionMs: r.calls > 0 ? Math.round((r.totalTimeMs / r.calls) * 10000) / 10000 : 0,
      maxTimeMs: Math.round(r.maxTimeMs * 1000) / 1000,
    }))
    .sort(
      (a, b) =>
        b.championCount - a.championCount ||
        b.finalAppearances - a.finalAppearances ||
        b.matchWinRate - a.matchWinRate ||
        b.roundWinRate - a.roundWinRate ||
        b.kills - a.kills
    );

  // Format-specific deep summaries
  let f1Summary = null;
  if (opts.formatId === 'F1_tier_championship') {
    const tierChampCounts = {};
    const originChampCounts = {};
    const wildcardWinnerCounts = {};
    const wildcardOriginCounts = {};
    let wildcardChampCount = 0;

    for (const e of editions) {
      const m = e.f1Meta;
      if (!m) continue;
      if (m.championTier) {
        tierChampCounts[m.championTier] = (tierChampCounts[m.championTier] || 0) + 1;
      }
      if (m.championOriginGroup) {
        originChampCounts[m.championOriginGroup] =
          (originChampCounts[m.championOriginGroup] || 0) + 1;
      }
      if (m.wildcardWinner) {
        wildcardWinnerCounts[m.wildcardWinner] = (wildcardWinnerCounts[m.wildcardWinner] || 0) + 1;
      }
      if (m.wildcardOriginGroup) {
        wildcardOriginCounts[m.wildcardOriginGroup] =
          (wildcardOriginCounts[m.wildcardOriginGroup] || 0) + 1;
      }
      if (m.wildcardWonFinal) wildcardChampCount += 1;
    }

    f1Summary = {
      variant: opts.f1Variant,
      tierChampionDist: countMapToSortedList(tierChampCounts, n),
      originGroupChampionDist: countMapToSortedList(originChampCounts, n),
      wildcardWinnerDist: countMapToSortedList(wildcardWinnerCounts, n),
      wildcardOriginGroupDist: countMapToSortedList(wildcardOriginCounts, n),
      wildcardChampionCount: wildcardChampCount,
      wildcardChampionRate: Math.round((wildcardChampCount / n) * 10000) / 10000,
    };
  }

  let f2Summary = null;
  if (opts.formatId === 'F2_faction_masters') {
    const familyChampCounts = {};
    const chiefCountsByGroup = {};
    for (const e of editions) {
      const m = e.f2Meta;
      if (!m) continue;
      if (m.championFamily) {
        familyChampCounts[m.championFamily] = (familyChampCounts[m.championFamily] || 0) + 1;
      }
      for (const [gid, mk] of Object.entries(m.chiefs || {})) {
        if (!chiefCountsByGroup[gid]) chiefCountsByGroup[gid] = {};
        if (mk) chiefCountsByGroup[gid][mk] = (chiefCountsByGroup[gid][mk] || 0) + 1;
      }
    }
    const chiefStability = {};
    for (const [gid, cmap] of Object.entries(chiefCountsByGroup)) {
      const ranked = countMapToSortedList(cmap, n);
      chiefStability[gid] = {
        topChief: ranked[0] || null,
        entropy: shannonEntropy(cmap),
        distribution: ranked,
      };
    }
    f2Summary = {
      familyChampionDist: countMapToSortedList(familyChampCounts, n),
      familyChampionEntropy: shannonEntropy(familyChampCounts),
      chiefStability,
    };
  }

  let f3KothSummary = null;
  if (opts.formatId === 'F3_1v1_duels' && opts.f3SubMode === 'koth') {
    const initStreaks = [];
    const maxStreaks = [];
    const dethronedByCounts = {};
    let fullSweepCount = 0;
    const boutStatsMap = new Map();
    const initialDefender = editions[0]?.f3Koth?.initialDefender || opts.kothDefender;
    const totalBoutsPerEdition = editions[0]?.f3Koth?.bouts?.length || opts.kothCount;

    for (const e of editions) {
      const k = e.f3Koth;
      if (!k) continue;
      initStreaks.push(k.initialDefenderStreak);
      maxStreaks.push(k.maxStreak);
      if (k.initialDefenderStreak >= totalBoutsPerEdition) fullSweepCount += 1;
      if (k.dethronedBy) {
        dethronedByCounts[k.dethronedBy] = (dethronedByCounts[k.dethronedBy] || 0) + 1;
      }
      for (const b of k.bouts || []) {
        if (!boutStatsMap.has(b.boutIndex)) {
          boutStatsMap.set(b.boutIndex, {
            boutIndex: b.boutIndex,
            challenger: b.challenger,
            challengerLabel: formatModelLabel(b.challenger),
            total: 0,
            defended: 0,
            initDefenderStillAlive: 0,
            initDefenderWon: 0,
          });
        }
        const bs = boutStatsMap.get(b.boutIndex);
        bs.total += 1;
        if (b.defended) bs.defended += 1;
        if (b.defender === initialDefender) {
          bs.initDefenderStillAlive += 1;
          if (b.winner === initialDefender) bs.initDefenderWon += 1;
        }
      }
    }

    f3KothSummary = {
      initialDefender,
      initialDefenderLabel: formatModelLabel(initialDefender),
      totalBoutsPerEdition,
      fullSweepCount,
      fullSweepRate: Math.round((fullSweepCount / n) * 10000) / 10000,
      avgInitialDefenderStreak: Math.round(mean(initStreaks) * 100) / 100,
      maxInitialDefenderStreak: Math.max(0, ...initStreaks),
      avgMaxStreak: Math.round(mean(maxStreaks) * 100) / 100,
      dethronedCount: n - fullSweepCount,
      dethronedByDist: countMapToSortedList(dethronedByCounts, n),
      boutBreakdown: Array.from(boutStatsMap.values()).map((bs) => ({
        ...bs,
        defenseRate: bs.total > 0 ? Math.round((bs.defended / bs.total) * 10000) / 10000 : 0,
      })),
    };
  }

  let f4Summary = null;
  if (opts.formatId === 'F4_cross_gen_clash') {
    let v1Wins = 0;
    let v2Wins = 0;
    let ties = 0;
    let v1PtsSum = 0;
    let v2PtsSum = 0;
    let v1RoundWinsSum = 0;
    let v2RoundWinsSum = 0;
    let v1KillsSum = 0;
    let v2KillsSum = 0;
    let v1MatchWinsSum = 0;
    let v2MatchWinsSum = 0;
    const mvpCounts = {};
    const weaponKingCounts = {};

    for (const e of editions) {
      const f4 = e.f4CrossGen;
      if (!f4) continue;
      if (f4.leader === 'V1') v1Wins += 1;
      else if (f4.leader === 'V2') v2Wins += 1;
      else ties += 1;
      v1PtsSum += f4.v1.points;
      v2PtsSum += f4.v2.points;
      v1RoundWinsSum += f4.v1.roundWins;
      v2RoundWinsSum += f4.v2.roundWins;
      v1KillsSum += f4.v1.kills;
      v2KillsSum += f4.v2.kills;
      v1MatchWinsSum += f4.v1.matchWins;
      v2MatchWinsSum += f4.v2.matchWins;
      if (f4.mvp) {
        const k = f4.mvp.key || f4.mvp.modelKey;
        mvpCounts[k] = (mvpCounts[k] || 0) + 1;
      }
      if (f4.weaponKing) {
        const k = f4.weaponKing.key || f4.weaponKing.modelKey;
        weaponKingCounts[k] = (weaponKingCounts[k] || 0) + 1;
      }
    }

    f4Summary = {
      v1FactionWins: v1Wins,
      v2FactionWins: v2Wins,
      ties,
      v1FactionWinRate: Math.round((v1Wins / n) * 10000) / 10000,
      v2FactionWinRate: Math.round((v2Wins / n) * 10000) / 10000,
      avgV1Points: Math.round((v1PtsSum / n) * 100) / 100,
      avgV2Points: Math.round((v2PtsSum / n) * 100) / 100,
      avgV1RoundWins: Math.round((v1RoundWinsSum / n) * 100) / 100,
      avgV2RoundWins: Math.round((v2RoundWinsSum / n) * 100) / 100,
      avgV1Kills: Math.round((v1KillsSum / n) * 100) / 100,
      avgV2Kills: Math.round((v2KillsSum / n) * 100) / 100,
      totalV1MatchWins: v1MatchWinsSum,
      totalV2MatchWins: v2MatchWinsSum,
      mvpDist: countMapToSortedList(mvpCounts, n),
      weaponKingDist: countMapToSortedList(weaponKingCounts, n),
    };
  }

  let f5Summary = null;
  if (
    opts.formatId === 'F5_dual_mode_ironman' ||
    (opts.formatId === 'F7_doubao_civil_war' && opts.f7SubMode === 'ironman')
  ) {
    const modelSplit = new Map();
    for (const e of editions) {
      for (const r of e.f5Ironman || []) {
        if (!modelSplit.has(r.modelKey)) {
          modelSplit.set(r.modelKey, {
            modelKey: r.modelKey,
            label: r.label,
            classicPoints: 0,
            powerupPoints: 0,
            totalPoints: 0,
            matchWins: 0,
            kills: 0,
            editions: 0,
          });
        }
        const ms = modelSplit.get(r.modelKey);
        ms.classicPoints += r.classicPoints || 0;
        ms.powerupPoints += r.powerupPoints || 0;
        ms.totalPoints += r.points || 0;
        ms.matchWins += r.matchWins || 0;
        ms.kills += r.kills || 0;
        ms.editions += 1;
      }
    }
    f5Summary = {
      models: Array.from(modelSplit.values())
        .map((m) => ({
          ...m,
          avgClassicPoints: Math.round((m.classicPoints / m.editions) * 100) / 100,
          avgPowerupPoints: Math.round((m.powerupPoints / m.editions) * 100) / 100,
          avgTotalPoints: Math.round((m.totalPoints / m.editions) * 100) / 100,
        }))
        .sort((a, b) => b.totalPoints - a.totalPoints),
    };
  }

  let f8Summary = null;
  if (opts.formatId === 'F8_doubao_gauntlet') {
    let editionsWithDoubaoInApex = 0;
    let totalDoubaoApexSlots = 0;
    let doubaoApexChampionCount = 0;
    const trialAdvCounts = {};
    const apexDoubaoCounts = {};
    const familyChampCounts = {};
    for (const e of editions) {
      const m = e.f8Meta;
      if (!m) continue;
      if (m.doubaoReachedApexCount > 0) editionsWithDoubaoInApex += 1;
      totalDoubaoApexSlots += m.doubaoReachedApexCount;
      if (m.doubaoWonApex) doubaoApexChampionCount += 1;
      if (m.championFamily) {
        familyChampCounts[m.championFamily] = (familyChampCounts[m.championFamily] || 0) + 1;
      }
      for (const mk of m.trialAdvancers || []) {
        trialAdvCounts[mk] = (trialAdvCounts[mk] || 0) + 1;
      }
      for (const mk of m.doubaoReachedApex || []) {
        apexDoubaoCounts[mk] = (apexDoubaoCounts[mk] || 0) + 1;
      }
    }
    f8Summary = {
      editionsWithDoubaoInApex,
      doubaoApexAppearanceRate: Math.round((editionsWithDoubaoInApex / n) * 10000) / 10000,
      avgDoubaoInApex: Math.round((totalDoubaoApexSlots / n) * 100) / 100,
      doubaoApexChampionCount,
      doubaoApexChampionRate: Math.round((doubaoApexChampionCount / n) * 10000) / 10000,
      trialAdvancerDist: countMapToSortedList(trialAdvCounts, n),
      apexDoubaoDist: countMapToSortedList(apexDoubaoCounts, n),
      familyChampionDist: countMapToSortedList(familyChampCounts, n),
    };
  }

  // Highlight editions & highlight matches
  const topHighlightEditions = editions
    .slice()
    .sort((a, b) => b.editionDrama - a.editionDrama)
    .slice(0, 5)
    .map((e) => ({
      editionIndex: e.editionIndex,
      baseSeed: e.baseSeed,
      champion: e.champion?.label || null,
      runnerUp: e.runnerUp?.label || null,
      finalGap: e.finalGap,
      est1xSec: e.est1xSec,
      overtimeMatches: e.overtimeMatches,
      suddenDeathCount: e.suddenDeathCount,
      all4KilledMatches: e.all4KilledMatches,
      comebackMatches: e.comebackMatches,
      dramaScore: e.editionDrama,
      tags: e.editionTags,
    }));

  const topHighlightMatches = allMatches
    .slice()
    .sort((a, b) => b.dramaScore - a.dramaScore)
    .slice(0, 8)
    .map((m) => ({
      editionIndex: m.editionIndex,
      editionBaseSeed: m.editionBaseSeed,
      stageId: m.stageId,
      stageShortTitle: m.stageShortTitle,
      globalMatchNumber: m.globalMatchNumber,
      matchSeed: m.seed,
      cell: m.cell,
      ruleset: m.ruleset,
      roundsPlayed: m.roundsPlayed,
      overtimeRounds: m.overtimeRounds,
      isSuddenDeath: m.isSuddenDeath,
      est1xSec: m.est1xSec,
      winnerLabel: m.winnerLabel,
      scoresStr: m.scoresStr,
      scoreGap: m.scoreGap,
      maxDeficitOvercome: m.maxDeficitOvercome,
      totalPickups: m.totalPickups,
      totalWeaponKills: m.totalWeaponKills,
      weaponKillsTotal: m.weaponKillsTotal,
      distinctWeaponsFired: m.distinctWeaponsFired,
      distinctWeaponsKilled: m.distinctWeaponsKilled,
      dramaScore: m.dramaScore,
      tags: m.tags,
    }));

  return {
    schemaVersion: 'tank_tournament_sim_suite_v1',
    generatedAt: new Date().toISOString(),
    config: {
      suiteId: opts.suiteId,
      formatId: opts.formatId,
      ruleset: opts.ruleset,
      f1Variant: opts.f1Variant,
      f2ChinaVariant: opts.f2ChinaVariant,
      f3SubMode: opts.f3SubMode,
      f7SubMode: opts.f7SubMode,
      f8ChinaRivals: opts.f8ChinaRivals,
      f8ApexRivals: opts.f8ApexRivals,
      kothDefender: opts.kothDefender,
      kothCount: opts.kothCount,
      editions: n,
      baseSeed: opts.baseSeed,
      seedStep: opts.seedStep,
      roundsPerStage: opts.roundsPerStage,
      endMode: opts.endMode,
      target: opts.target,
      roundScoring: opts.roundScoring,
      scoring: opts.scoring,
      mapMode: opts.mapMode,
      powerupPool: opts.powerupPool,
      rotateSeats: opts.rotateSeats,
      timeoutMs: opts.timeoutMs,
      useVm: opts.useVm,
      concurrency: opts.concurrency,
    },
    overview: {
      editions: n,
      totalMatches,
      totalRounds,
      totalFrames,
      total1xSec: Math.round(total1xSec * 100) / 100,
      avgEditionMatches: Math.round((totalMatches / n) * 100) / 100,
      avgEditionRounds: Math.round((totalRounds / n) * 100) / 100,
      avgEdition1xSec: Math.round(mean(edition1xArr) * 100) / 100,
      stdEdition1xSec: Math.round(stdDev(edition1xArr) * 100) / 100,
      minEdition1xSec: Math.round(Math.min(...edition1xArr) * 100) / 100,
      maxEdition1xSec: Math.round(Math.max(...edition1xArr) * 100) / 100,
      avgMatch1xSec: Math.round(mean(match1xArr) * 100) / 100,
      avgMatchRounds: Math.round(mean(matchRoundsArr) * 100) / 100,
      avgRound1xSec: totalRounds > 0 ? Math.round((total1xSec / totalRounds) * 100) / 100 : 0,
      overtimeMatches,
      overtimeMatchRate:
        totalMatches > 0 ? Math.round((overtimeMatches / totalMatches) * 10000) / 10000 : 0,
      totalOvertimeRounds,
      editionsWithOvertime,
      suddenDeathCount,
      editionsWithSuddenDeath,
      closeMatches,
      closeMatchRate:
        totalMatches > 0 ? Math.round((closeMatches / totalMatches) * 10000) / 10000 : 0,
      comebackMatches,
      comebackMatchRate:
        totalMatches > 0 ? Math.round((comebackMatches / totalMatches) * 10000) / 10000 : 0,
      all4FiredMatches,
      all4KilledMatches,
      championEntropy: shannonEntropy(champCounts),
      distinctChampions: Object.keys(champCounts).length,
      topChampionRate: championsRanked[0]?.rate || 0,
      wallTimeMs: Math.round(wallTimeMs * 10) / 10,
      simSpeedX: wallTimeMs > 0 ? Math.round((total1xSec / (wallTimeMs / 1000)) * 10) / 10 : 0,
    },
    health: {
      totalTimeouts,
      totalErrors,
      totalCircuitBreaks,
      compileErrors,
      zeroCrashVerified: totalErrors === 0 && totalCircuitBreaks === 0 && compileErrors === 0,
    },
    mapSplit: {
      wide: wideStats,
      narrow: narrowStats,
    },
    champions: championsRanked,
    runnersUp: countMapToSortedList(runnerUpCounts, n),
    stageBreakdown,
    f1Summary,
    f2Summary,
    f3KothSummary,
    f4Summary,
    f5Summary,
    f8Summary,
    modelsAgg,
    topHighlightEditions,
    topHighlightMatches,
  };
}

function buildChampionsCsv(editions) {
  const headers = [
    'edition_index',
    'base_seed',
    'champion_key',
    'champion_label',
    'champion_points',
    'runner_up_label',
    'final_gap',
    'total_matches',
    'total_rounds',
    'total_frames',
    'est_1x_sec',
    'overtime_matches',
    'overtime_rounds',
    'sudden_death_count',
    'all4_killed_matches',
    'comeback_matches',
    'f1_wildcard_won',
    'f4_faction_leader',
    'f3_init_streak',
    'f3_dethroned_by',
    'drama_score',
    'tags',
  ];
  const lines = [headers.join(',')];
  for (const e of editions) {
    lines.push(
      [
        e.editionIndex,
        e.baseSeed,
        e.champion?.key || '',
        e.champion?.label || '',
        e.champion?.points ?? '',
        e.runnerUp?.label || '',
        e.finalGap,
        e.totalMatches,
        e.totalRounds,
        e.totalFrames,
        e.est1xSec,
        e.overtimeMatches,
        e.totalOvertimeRounds,
        e.suddenDeathCount,
        e.all4KilledMatches,
        e.comebackMatches,
        e.f1Meta ? (e.f1Meta.wildcardWonFinal ? '1' : '0') : '',
        e.f4CrossGen ? e.f4CrossGen.leader : '',
        e.f3Koth ? e.f3Koth.initialDefenderStreak : '',
        e.f3Koth ? e.f3Koth.dethronedBy || '' : '',
        e.editionDrama,
        (e.editionTags || []).join(';'),
      ]
        .map(csvEscape)
        .join(',')
    );
  }
  return lines.join('\n') + '\n';
}

function buildModelsAggCsv(modelsAgg) {
  const headers = [
    'key',
    'model_key',
    'label',
    'tier',
    'family',
    'team',
    'ruleset_seen',
    'editions_participated',
    'champion_count',
    'champion_rate',
    'runner_up_count',
    'final_appearances',
    'final_rate',
    'stage_wins',
    'matches_played',
    'match_wins',
    'match_win_rate',
    'rounds_played',
    'rounds_won',
    'round_win_rate',
    'total_match_score',
    'kills',
    'kills_per_round',
    'bank_shot_kills',
    'deaths',
    'suicides',
    'suicide_rate',
    'shots_fired',
    'hits_enemy',
    'hit_rate',
    'pickups_collected',
    'pickups_per_round',
    'laser_shots',
    'laser_kills',
    'laser_suicides',
    'frag_shots',
    'frag_kills',
    'frag_suicides',
    'homing_shots',
    'homing_kills',
    'homing_suicides',
    'shotgun_shots',
    'shotgun_kills',
    'shotgun_suicides',
    'weapon_kills',
    'weapon_suicides',
    'avg_decision_ms',
    'max_decision_ms',
    'timeouts',
    'errors',
    'circuit_breaks',
  ];
  const lines = [headers.join(',')];
  for (const m of modelsAgg) {
    lines.push(
      [
        m.key,
        m.modelKey,
        m.label,
        m.tier,
        m.family,
        m.team || '',
        m.rulesetSeen,
        m.editionsParticipated,
        m.championCount,
        m.championRate,
        m.runnerUpCount,
        m.finalAppearances,
        m.finalRate,
        m.stageWins,
        m.matchesPlayed,
        m.matchWins,
        m.matchWinRate,
        m.roundsPlayed,
        m.roundsWon,
        m.roundWinRate,
        m.totalMatchScore,
        m.kills,
        m.killsPerRound,
        m.bankShotKills,
        m.deaths,
        m.suicides,
        m.suicideRate,
        m.shotsFired,
        m.hitsEnemy,
        m.hitRate,
        m.pickupsCollected,
        m.pickupsPerRound,
        m.laserShots,
        m.laserKills,
        m.laserSuicides,
        m.fragShots,
        m.fragKills,
        m.fragSuicides,
        m.homingShots,
        m.homingKills,
        m.homingSuicides,
        m.shotgunShots,
        m.shotgunKills,
        m.shotgunSuicides,
        m.weaponKills,
        m.weaponSuicides,
        m.avgDecisionMs,
        m.maxTimeMs,
        m.timeoutCount,
        m.errorCount,
        m.circuitBreaks,
      ]
        .map(csvEscape)
        .join(',')
    );
  }
  return lines.join('\n') + '\n';
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  if (opts.help) {
    printHelp();
    return;
  }

  const defaultSuiteId = [
    opts.formatId.split('_')[0].toLowerCase(),
    opts.formatId === 'F1_tier_championship' ? opts.f1Variant : null,
    opts.formatId === 'F2_faction_masters' && opts.f2ChinaVariant === 'doubao_family' ? 'doubao' : null,
    opts.formatId === 'F3_1v1_duels' ? opts.f3SubMode : null,
    opts.formatId === 'F7_doubao_civil_war' ? opts.f7SubMode : null,
    opts.ruleset,
    opts.endMode === 'fixed_rounds' ? `fix${opts.target || 5}` : `ft${opts.target || 5}`,
    opts.roundScoring,
    opts.mapMode,
    `ed${opts.editions}`,
  ]
    .filter(Boolean)
    .join('_');

  opts.suiteId = opts.suiteId || defaultSuiteId;
  const outDir = opts.outDir || path.join(DEFAULT_OUT_ROOT, opts.suiteId);

  const catalogEntries = await loadAiCatalog();
  const tasks = Array.from({ length: opts.editions }, (_, i) => ({
    editionIndex: i,
    baseSeed: opts.baseSeed + i * opts.seedStep,
  }));

  if (!opts.quiet) {
    console.log(
      `=== Suite [${opts.suiteId}] | ${opts.formatId} | ruleset=${opts.ruleset} | editions=${opts.editions} | rps=${opts.roundsPerStage ?? 'default'} | ${opts.endMode}:${opts.target ?? 'default'} | ${opts.roundScoring} | map=${opts.mapMode} | workers=${Math.min(opts.concurrency, tasks.length)} ===`
    );
  }

  const wallT0 = performance.now();
  const editions = await runEditionsPool(tasks, catalogEntries, opts);
  const wallTimeMs = performance.now() - wallT0;

  const summary = aggregateSuite(editions, opts, wallTimeMs);

  await fs.mkdir(outDir, { recursive: true });
  await Promise.all([
    fs.writeFile(path.join(outDir, 'summary.json'), JSON.stringify(summary, null, 2), 'utf8'),
    fs.writeFile(path.join(outDir, 'champions.csv'), buildChampionsCsv(editions), 'utf8'),
    fs.writeFile(path.join(outDir, 'models_agg.csv'), buildModelsAggCsv(summary.modelsAgg), 'utf8'),
    fs.writeFile(path.join(outDir, 'editions.json'), JSON.stringify(editions, null, 2), 'utf8'),
  ]);

  const topChampsStr = summary.champions
    .slice(0, 4)
    .map((c) => `${c.label}:${c.count}/${opts.editions}`)
    .join(', ');
  console.log(
    `[DONE] ${opts.suiteId} | wall=${(wallTimeMs / 1000).toFixed(2)}s (${summary.overview.simSpeedX}x) | matches=${summary.overview.totalMatches} rounds=${summary.overview.totalRounds} avg1x=${summary.overview.avgEdition1xSec}s | err=${summary.health.totalErrors} to=${summary.health.totalTimeouts} cb=${summary.health.totalCircuitBreaks} | champs=[${topChampsStr}] -> ${outDir}`
  );
}

if (isMainThread) {
  main().catch((err) => {
    console.error('[FATAL]', err);
    process.exitCode = 1;
  });
}
