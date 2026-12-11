#!/usr/bin/env node
/**
 * Precision Seed Selector for 《真正的坦克之王，真的是 Fable 吗》 (2-min Montage).
 * Scans batch_sim_v2/ and mass_sim/ to pick the best short, high-drama deterministic seeds
 * for all 8 recording slots (R1-R8).
 */

import fs from 'node:fs/promises';
import { existsSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, '..', '..', '..');
const BATCH_V2 = path.join(ROOT, 'research', 'runs', 'batch_sim_v2');
const MASS_SIM = path.join(ROOT, 'research', 'runs', 'mass_sim');
const CLASSIC_AI_DIR = path.join(ROOT, 'research', 'scripts', 'ais');
const POWERUP_AI_DIR = path.join(ROOT, 'research', 'scripts', 'ais_powerup');
const OUT_PATH = path.join(ROOT, 'research', 'montage_fable', 'selected_seeds.json');

function resolveAiPath(player, matchRuleset) {
  const rs = player.ruleset || matchRuleset || 'classic';
  if (player.entryId) {
    const pPu = path.join(POWERUP_AI_DIR, `${player.entryId}.js`);
    const pCl = path.join(CLASSIC_AI_DIR, `${player.entryId}.js`);
    if (rs === 'powerup' && existsSync(pPu)) return pPu;
    if (existsSync(pCl)) return pCl;
    if (existsSync(pPu)) return pPu;
  }
  const mk = player.modelKey;
  if (rs === 'powerup') {
    const p = path.join(POWERUP_AI_DIR, `${mk}_4p_pu.js`);
    if (existsSync(p)) return p;
  }
  const p2 = path.join(CLASSIC_AI_DIR, `${mk}_4p.js`);
  if (existsSync(p2)) return p2;
  return null;
}

async function loadSuiteMatches(baseDir, suiteId) {
  const edPath = path.join(baseDir, suiteId, 'editions.json');
  const sumPath = path.join(baseDir, suiteId, 'summary.json');
  if (!existsSync(edPath)) return [];
  const editions = JSON.parse(await fs.readFile(edPath, 'utf8'));
  const sum = existsSync(sumPath) ? JSON.parse(await fs.readFile(sumPath, 'utf8')) : {};
  const cfg = sum.config || {};
  const out = [];
  for (const ed of editions) {
    for (const m of ed.matches || []) {
      const players = m.players || [];
      const aiPaths = players.map((p) => resolveAiPath(p, m.ruleset));
      if (aiPaths.some((x) => !x)) continue;
      out.push({
        suiteId,
        seed: String(m.seed),
        cell: m.cell || 80,
        ruleset: m.ruleset || cfg.ruleset || 'powerup',
        endMode: m.endMode || cfg.endMode || 'fixed_rounds',
        targetValue: m.targetValue || cfg.target || 5,
        roundScoring: m.roundScoring || cfg.roundScoring || 'survival',
        powerupPool: m.powerupPool || null,
        allowCrossGen: new Set(players.map((p) => p.ruleset || m.ruleset)).size > 1 || cfg.formatId === 'F4_cross_gen_clash',
        players,
        aiPaths,
        highlights: m.highlights || {},
        roundsPlayed: Math.max(...players.map((p) => p.roundsPlayed || 0), 1),
      });
    }
  }
  return out;
}

function packRecord(slotId, title, m, extra = {}) {
  return {
    slotId,
    title,
    suiteId: m.suiteId,
    seed: m.seed,
    cell: m.cell,
    ruleset: m.ruleset,
    endMode: m.endMode,
    targetValue: m.targetValue,
    roundScoring: m.roundScoring,
    powerupPool: m.powerupPool,
    allowCrossGen: m.allowCrossGen,
    roundsPlayed: m.roundsPlayed,
    players: m.players.map((p) => ({
      seat: p.seat,
      label: p.label,
      modelKey: p.modelKey,
      ruleset: p.ruleset || m.ruleset,
      score: p.score,
      kills: p.kills,
      suicides: p.suicides,
      pickups: p.pickupsCollected || 0,
      weaponKills: p.weaponKills || 0,
      weaponSuicides: p.weaponSuicides || 0,
      bankShotKills: p.bankShotKills || 0,
    })),
    aiRelPaths: m.aiPaths.map((p) => path.relative(ROOT, p)),
    ...extra,
  };
}

async function main() {
  const s03 = await loadSuiteMatches(BATCH_V2, 'S03'); // F1 V1
  const s04 = await loadSuiteMatches(BATCH_V2, 'S04'); // F2 V2 surv
  const s05 = await loadSuiteMatches(BATCH_V2, 'S05'); // F2 V2 combat
  const s07 = await loadSuiteMatches(BATCH_V2, 'S07'); // F2 V1 surv
  const s09 = await loadSuiteMatches(BATCH_V2, 'S09'); // F3 1v1 V2
  const s12 = await loadSuiteMatches(BATCH_V2, 'S12'); // F3 KOTH Neon V2
  const s14 = await loadSuiteMatches(BATCH_V2, 'S14'); // F4 Gemini V1 vs V2
  const s15 = await loadSuiteMatches(BATCH_V2, 'S15'); // F4 GPT V1 vs V2
  const s21 = await loadSuiteMatches(BATCH_V2, 'S21'); // F8 std (contains Sol + Fable)
  const s25 = await loadSuiteMatches(BATCH_V2, 'S25'); // F6 laser only
  const s27 = await loadSuiteMatches(BATCH_V2, 'S27'); // F6 homing only
  const m4Shot = await loadSuiteMatches(MASS_SIM, 'M4_shotgun_only');

  const selected = [];

  // R1: Classic V1 — Claude Fable strong win with crisp kills & 0 suicides
  const r1Cands = [...s03, ...s07]
    .filter((m) => {
      const f = m.players.find((p) => p.modelKey === 'claude_fable_5_2');
      return f && f.wonMatch && f.kills >= 4 && f.suicides <= 1 && m.roundsPlayed <= 6;
    })
    .sort((a, b) => {
      const fa = a.players.find((p) => p.modelKey === 'claude_fable_5_2');
      const fb = b.players.find((p) => p.modelKey === 'claude_fable_5_2');
      return (fb.kills * 10 + fb.bankShotKills * 8 - fb.suicides * 15) - (fa.kills * 10 + fa.bankShotKills * 8 - fa.suicides * 15);
    });
  if (r1Cands[0]) {
    const hl = (r1Cands[0].highlights.topRoundHighlights || []).filter((h) => h.actorModelKey === 'claude_fable_5_2');
    selected.push(packRecord('R1_classic_fable', '经典战 V1：Claude Fable 灵巧走位与击杀', r1Cands[0], { targetHighlights: hl.slice(0, 3) }));
  }

  // R2: Classic V1 — Gemini Neon dominant win + high bounce bankshot
  const r2Cands = [...s03, ...s07]
    .filter((m) => {
      const n = m.players.find((p) => p.modelKey === 'gemini_4_neon');
      const hasBank = (m.highlights.topRoundHighlights || []).some((h) => h.category === 'bankshot' && h.bounces >= 4);
      return n && n.wonMatch && n.kills >= 5 && n.suicides === 0 && hasBank && m.roundsPlayed <= 6;
    })
    .sort((a, b) => {
      const ba = Math.max(...(a.highlights.topRoundHighlights || []).map((h) => h.bounces || 0), 0);
      const bb = Math.max(...(b.highlights.topRoundHighlights || []).map((h) => h.bounces || 0), 0);
      return bb - ba;
    });
  if (r2Cands[0]) {
    selected.push(packRecord('R2_classic_neon', '经典战 V1：Gemini Neon 躲弹反杀与多折盲杀', r2Cands[0], {
      targetHighlights: (r2Cands[0].highlights.topRoundHighlights || []).slice(0, 4),
    }));
  }

  // R3: PowerUp V2 — Claude Fable 0 pickups & killed while opponent dominates with weapons
  const r3Cands = [...s04, ...s05, ...s21]
    .filter((m) => {
      const f = m.players.find((p) => p.modelKey === 'claude_fable_5_2');
      const wKills = m.players.reduce((s, p) => s + (p.weaponKills || 0), 0);
      const fKilledByWeapon = (m.highlights.topRoundHighlights || []).some(
        (h) => (h.victim || '').includes('Fable') && h.weaponKind !== 'normal'
      );
      return f && (f.pickupsCollected || 0) === 0 && !f.wonMatch && f.score <= 1 && wKills >= 4 && m.roundsPlayed <= 6 && (fKilledByWeapon || wKills >= 6);
    })
    .sort((a, b) => {
      const af = (a.highlights.topRoundHighlights || []).filter((h) => (h.victim || '').includes('Fable') && h.weaponKind !== 'normal').length;
      const bf = (b.highlights.topRoundHighlights || []).filter((h) => (h.victim || '').includes('Fable') && h.weaponKind !== 'normal').length;
      const aw = a.players.reduce((s, p) => s + (p.weaponKills || 0), 0);
      const bw = b.players.reduce((s, p) => s + (p.weaponKills || 0), 0);
      return (bf * 50 + bw * 5) - (af * 50 + aw * 5);
    });
  if (r3Cands[0]) {
    selected.push(packRecord('R3_powerup_fable_nopick', '道具赛 V2：Fable 零拾取被武器反杀', r3Cands[0], {
      targetHighlights: (r3Cands[0].highlights.topRoundHighlights || []).slice(0, 4),
    }));
  }

  // R4a: PowerUp V2 — Laser Death God (multi-bounce laser kills, 0 laser suicides, fast match)
  const r4aCands = [...s25, ...s04]
    .filter((m) => {
      const lKills = m.players.reduce((s, p) => s + ((p.weaponKillsByType || {}).laser || 0), 0);
      const lSuic = m.players.reduce((s, p) => s + ((p.weaponSuicidesByType || {}).laser || 0), 0);
      return lKills >= 5 && lSuic === 0 && m.roundsPlayed <= 6;
    })
    .sort((a, b) => {
      const al = a.players.reduce((s, p) => s + ((p.weaponKillsByType || {}).laser || 0), 0);
      const bl = b.players.reduce((s, p) => s + ((p.weaponKillsByType || {}).laser || 0), 0);
      return bl - al;
    });
  if (r4aCands[0]) {
    selected.push(packRecord('R4a_laser_god', '道具赛 V2：反射激光多段折射瞬杀（0自杀）', r4aCands[0], {
      targetHighlights: (r4aCands[0].highlights.topRoundHighlights || []).slice(0, 4),
    }));
  }

  // R4b: PowerUp V2 — Shotgun / GPT Sol close-range blast
  const r4bCands = [...m4Shot, ...s05, ...s04]
    .filter((m) => {
      const sol = m.players.find((p) => p.modelKey === 'gpt_6_2_sol');
      const sKills = m.players.reduce((s, p) => s + ((p.weaponKillsByType || {}).shotgun || 0), 0);
      return sol && sKills >= 4 && m.roundsPlayed <= 6;
    })
    .sort((a, b) => {
      const as = a.players.reduce((s, p) => s + ((p.weaponKillsByType || {}).shotgun || 0), 0);
      const bs = b.players.reduce((s, p) => s + ((p.weaponKillsByType || {}).shotgun || 0), 0);
      return bs - as;
    });
  if (r4bCands[0]) {
    selected.push(packRecord('R4b_shotgun_sol', '道具赛 V2：GPT Sol 五连散弹贴脸清屏', r4bCands[0], {
      targetHighlights: (r4bCands[0].highlights.topRoundHighlights || []).slice(0, 4),
    }));
  }

  // R5: Comedy — Homing missile boomerang suicide (>=3 homing suicides in short 5-round match!)
  const r5Cands = [...s27]
    .filter((m) => {
      const hSuic = m.players.reduce((s, p) => s + ((p.weaponSuicidesByType || {}).homing || 0), 0);
      return hSuic >= 3 && m.roundsPlayed <= 6;
    })
    .sort((a, b) => {
      const ah = a.players.reduce((s, p) => s + ((p.weaponSuicidesByType || {}).homing || 0), 0);
      const bh = b.players.reduce((s, p) => s + ((p.weaponSuicidesByType || {}).homing || 0), 0);
      return bh - ah;
    });
  if (r5Cands[0]) {
    selected.push(packRecord('R5_homing_suicide', '道具赛 V2 喜剧：追踪弹 36 帧回头咬死自己', r5Cands[0], {
      targetHighlights: (r5Cands[0].highlights.topRoundHighlights || []).slice(0, 4),
    }));
  }

  // R6: Mirror S14 — Gemini V1 crushes Gemini V2 (fast match <= 8 rounds, V1 wins, V2 has suicides)
  const r6Cands = [...s14]
    .filter((m) => {
      const v1Win = m.players.some((p) => p.ruleset === 'classic' && p.wonMatch);
      const v2Suic = m.players.filter((p) => p.ruleset === 'powerup').reduce((s, p) => s + p.suicides, 0);
      const v1Kills = m.players.filter((p) => p.ruleset === 'classic').reduce((s, p) => s + p.kills, 0);
      return v1Win && v2Suic >= 3 && v1Kills >= 8 && m.roundsPlayed <= 9;
    })
    .sort((a, b) => a.roundsPlayed - b.roundsPlayed);
  if (r6Cands[0]) {
    selected.push(packRecord('R6_mirror_s14_gemini', '同门镜像 S14：Gemini V1 躲道具反杀 V2', r6Cands[0], {
      targetHighlights: (r6Cands[0].highlights.topRoundHighlights || []).slice(0, 4),
    }));
  }

  // R7: Mirror S15 — GPT V2 crushes GPT V1 with massive weapon kills (short match <= 8 rounds)
  const r7Cands = [...s15]
    .filter((m) => {
      const v2Win = m.players.some((p) => p.ruleset === 'powerup' && p.wonMatch);
      const v2Wk = m.players.filter((p) => p.ruleset === 'powerup').reduce((s, p) => s + (p.weaponKills || 0), 0);
      return v2Win && v2Wk >= 4 && m.roundsPlayed <= 8;
    })
    .sort((a, b) => {
      const aw = a.players.filter((p) => p.ruleset === 'powerup').reduce((s, p) => s + (p.weaponKills || 0), 0);
      const bw = b.players.filter((p) => p.ruleset === 'powerup').reduce((s, p) => s + (p.weaponKills || 0), 0);
      return (bw * 10 - b.roundsPlayed * 3) - (aw * 10 - a.roundsPlayed * 3);
    });
  if (r7Cands[0]) {
    selected.push(packRecord('R7_mirror_s15_gpt', '同门镜像 S15：GPT V2 满屏武器清屏 V1', r7Cands[0], {
      targetHighlights: (r7Cands[0].highlights.topRoundHighlights || []).slice(0, 4),
    }));
  }

  // R8: Finale — Gemini Neon clean PowerUp V2 1v1 or 4P dominance
  const r8Cands = [...s04, ...s12]
    .filter((m) => {
      const n = m.players.find((p) => p.modelKey === 'gemini_4_neon');
      return n && n.wonMatch && n.kills >= 5 && n.suicides === 0 && (n.weaponKills || 0) >= 2 && m.roundsPlayed <= 6;
    })
    .sort((a, b) => {
      const na = a.players.find((p) => p.modelKey === 'gemini_4_neon');
      const nb = b.players.find((p) => p.modelKey === 'gemini_4_neon');
      return (nb.kills + (nb.weaponKills || 0) * 2) - (na.kills + (na.weaponKills || 0) * 2);
    });
  if (r8Cands[0]) {
    selected.push(packRecord('R8_neon_finale', '终章压轴：Gemini Neon 干净绝杀加冕', r8Cands[0], {
      targetHighlights: (r8Cands[0].highlights.topRoundHighlights || []).slice(0, 4),
    }));
  }

  await fs.writeFile(OUT_PATH, JSON.stringify(selected, null, 2), 'utf8');
  console.log(`\n[SELECT] Picked ${selected.length} golden seeds -> ${OUT_PATH}\n`);
  for (const s of selected) {
    const pStr = s.players.map((p) => `${p.label}(${p.score}pt/${p.kills}K/${p.suicides}SU/${p.pickups}PK/${p.weaponKills}WK)`).join(' | ');
    console.log(`- ${s.slotId} [${s.suiteId} seed=${s.seed} ${s.ruleset} ${s.endMode}=${s.targetValue} ${s.roundsPlayed}R]:`);
    console.log(`    ${pStr}`);
    if (s.targetHighlights?.length) {
      console.log(`    Top HL: ${s.targetHighlights[0].summary} (R${s.targetHighlights[0].round} @ ${s.targetHighlights[0].estMatchSec}s)`);
    }
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
