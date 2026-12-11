#!/usr/bin/env node
/**
 * Unit Tests for Tank Trouble Multi-Format Tournament Engine (web/tournament.js)
 * Verifies F1-F6 orchestration, clockwise seat rotation, deterministic seed chain,
 * dual scoring (F1 rank / round+bonus), 5-level tie-breaker, multi-stage auto-advancement,
 * BO2 sudden death, KOTH streak, F4 faction scoring, and F5 halftime V1<->V2 switching.
 */

import assert from 'node:assert/strict';
import {
  deriveMatchSeed,
  rotateEntrants,
  resolveMatchMapCell,
  scoreSingleMatch,
  compareStandingsRows,
  buildFormatConfig,
  createTournamentState,
  getCurrentMatchPlan,
  recordTournamentMatchResult,
  advanceToNextMatch,
  rollbackLastMatchForRerun,
  getF4CrossGenSummary,
  getIronmanStandings,
  getOverallStandings,
  buildTournamentExportReport,
} from './web/tournament.js';

let passed = 0;
function test(name, fn) {
  try {
    fn();
    passed += 1;
    console.log(`  ✓ ${name}`);
  } catch (err) {
    console.error(`  ✗ ${name}`);
    console.error(err);
    process.exitCode = 1;
  }
}

/** Helper to fabricate a realistic TankTroubleMatch summary for a given match plan */
function mockMatchSummary(plan, scoreByModelKey, extraStatsByModelKey = {}) {
  const players = plan.entrants.map((ent, idx) => {
    const score = scoreByModelKey[ent.modelKey] ?? (idx === 0 ? plan.firstTo : Math.max(0, plan.firstTo - idx - 1));
    const ex = extraStatsByModelKey[ent.modelKey] || {};
    return {
      id: `p${idx + 1}`,
      name: `${ent.modelKey}_4p${ent.ruleset === 'powerup' ? '_pu' : ''}`,
      score,
      stats: {
        kills: ex.kills ?? score,
        deaths: ex.deaths ?? Math.max(1, plan.firstTo - score),
        suicides: ex.suicides ?? 0,
        weaponKillsByType: ex.weaponKillsByType || { laser: 0, frag: 0, homing: 0, shotgun: 0 },
      },
      sandbox: {
        calls: ex.calls ?? 100,
        avgTimeMs: ex.avgTimeMs ?? 0.4,
      },
    };
  });
  const top = players.slice().sort((a, b) => b.score - a.score)[0];
  const tieTop = players.filter((p) => p.score === top.score).length > 1;
  return {
    seed: plan.seed,
    env: { cell: plan.cell },
    firstTo: plan.firstTo,
    winnerId: tieTop ? null : top.id,
    players,
    rounds: Array.from({ length: Math.max(1, top.score) }, (_, i) => ({ round: i + 1 })),
  };
}

console.log('=== Tank Trouble Tournament Engine Unit Tests ===');

test('Clockwise seat rotation P1->P2->P3->P4->P1 for 2P/3P/4P', () => {
  const p4 = ['A', 'B', 'C', 'D'];
  assert.deepEqual(rotateEntrants(p4, 0), ['A', 'B', 'C', 'D']);
  assert.deepEqual(rotateEntrants(p4, 1), ['D', 'A', 'B', 'C']);
  assert.deepEqual(rotateEntrants(p4, 2), ['C', 'D', 'A', 'B']);
  assert.deepEqual(rotateEntrants(p4, 3), ['B', 'C', 'D', 'A']);
  assert.deepEqual(rotateEntrants(p4, 4), ['A', 'B', 'C', 'D']);

  const p3 = ['A', 'B', 'C'];
  assert.deepEqual(rotateEntrants(p3, 1), ['C', 'A', 'B']);
  assert.deepEqual(rotateEntrants(p3, 2), ['B', 'C', 'A']);

  const p2 = ['A', 'B'];
  assert.deepEqual(rotateEntrants(p2, 1), ['B', 'A']);
});

test('Deterministic seed chain & maze rotation modifiers', () => {
  assert.equal(deriveMatchSeed('20261130', 0), '20261130');
  assert.equal(deriveMatchSeed('20261130', 1), '20261131');
  assert.equal(deriveMatchSeed('20261130', 5), '20261135');
  assert.equal(deriveMatchSeed('custom_seed', 0), 'custom_seed');
  assert.equal(deriveMatchSeed('custom_seed', 2), 'custom_seed_3');

  assert.equal(resolveMatchMapCell({ mapMode: 'wide' }, 0, 0), 80);
  assert.equal(resolveMatchMapCell({ mapMode: 'narrow' }, 1, 1), 40);
  assert.equal(resolveMatchMapCell({ mapMode: 'alternate' }, 0, 0), 80);
  assert.equal(resolveMatchMapCell({ mapMode: 'alternate' }, 1, 1), 40);
  assert.equal(resolveMatchMapCell({ mapMode: 'alternate' }, 2, 2), 80);
  assert.equal(resolveMatchMapCell({ mapMode: 'alternate' }, 3, 3), 40);

  const poolCfg = { mapMode: 'random_pool', baseSeed: '20261130' };
  const c0 = resolveMatchMapCell(poolCfg, 0, 0, '20261130');
  const c0Again = resolveMatchMapCell(poolCfg, 0, 0, '20261130');
  assert.equal(c0, c0Again);
  assert.ok([48, 60, 80, 120].includes(c0));
});

test('Dual scoring: F1 rank points (4P/3P/1v1 + ties) & round_plus_bonus', () => {
  // 4P normal: 5 / 3 / 2 / 1
  const r4 = scoreSingleMatch(
    [
      { key: 'a', modelKey: 'a', score: 8, kills: 10, suicides: 0, isWinner: true },
      { key: 'b', modelKey: 'b', score: 6, kills: 7, suicides: 1 },
      { key: 'c', modelKey: 'c', score: 4, kills: 5, suicides: 1 },
      { key: 'd', modelKey: 'd', score: 2, kills: 3, suicides: 2 },
    ],
    'f1_rank',
    'a'
  );
  assert.deepEqual(r4.map((p) => p.points), [5, 3, 2, 1]);

  // 4P tie on 2nd & 3rd (same score, kills, suicides) -> (3+2)/2 = 2.5 each
  const r4Tie = scoreSingleMatch(
    [
      { key: 'a', modelKey: 'a', score: 8, kills: 10, suicides: 0, isWinner: true },
      { key: 'b', modelKey: 'b', score: 5, kills: 6, suicides: 1 },
      { key: 'c', modelKey: 'c', score: 5, kills: 6, suicides: 1 },
      { key: 'd', modelKey: 'd', score: 1, kills: 1, suicides: 3 },
    ],
    'f1_rank',
    'a'
  );
  assert.deepEqual(r4Tie.map((p) => p.points), [5, 2.5, 2.5, 1]);

  // 3P: 5 / 3 / 1
  const r3 = scoreSingleMatch(
    [
      { key: 'a', modelKey: 'a', score: 5, kills: 6, suicides: 0, isWinner: true },
      { key: 'b', modelKey: 'b', score: 3, kills: 4, suicides: 1 },
      { key: 'c', modelKey: 'c', score: 1, kills: 2, suicides: 1 },
    ],
    'f1_rank',
    'a'
  );
  assert.deepEqual(r3.map((p) => p.points), [5, 3, 1]);

  // 1v1 win/loss (3/0) and exact draw (1/1)
  const r2 = scoreSingleMatch(
    [
      { key: 'a', modelKey: 'a', score: 5, kills: 5, suicides: 0, isWinner: true },
      { key: 'b', modelKey: 'b', score: 3, kills: 3, suicides: 1 },
    ],
    'f1_rank',
    'a'
  );
  assert.deepEqual(r2.map((p) => p.points), [3, 0]);

  const r2Draw = scoreSingleMatch(
    [
      { key: 'a', modelKey: 'a', score: 3, kills: 3, suicides: 0 },
      { key: 'b', modelKey: 'b', score: 3, kills: 3, suicides: 0 },
    ],
    'f1_rank',
    null
  );
  assert.deepEqual(r2Draw.map((p) => p.points), [1, 1]);

  // round_plus_bonus: +1 per round + 2 for match winner
  const rBonus = scoreSingleMatch(
    [
      { key: 'a', modelKey: 'a', score: 5, kills: 6, suicides: 0, isWinner: true },
      { key: 'b', modelKey: 'b', score: 4, kills: 4, suicides: 0 },
    ],
    'round_plus_bonus',
    'a'
  );
  assert.deepEqual(rBonus.map((p) => p.points), [7, 4]);
});

test('5-level tie-breaker ordering', () => {
  // Level 1: matchWins breaks points tie
  assert.ok(
    compareStandingsRows(
      { key: 'a', points: 10, matchWins: 2, roundWins: 12, kills: 15, deaths: 10, suicides: 2, calls: 100, totalDecisionMs: 50 },
      { key: 'b', points: 10, matchWins: 1, roundWins: 18, kills: 20, deaths: 10, suicides: 0, calls: 100, totalDecisionMs: 10 }
    ) < 0
  );
  // Level 2: roundWins breaks matchWins tie
  assert.ok(
    compareStandingsRows(
      { key: 'a', points: 10, matchWins: 1, roundWins: 16, kills: 10, deaths: 10, suicides: 2, calls: 100, totalDecisionMs: 50 },
      { key: 'b', points: 10, matchWins: 1, roundWins: 14, kills: 20, deaths: 10, suicides: 0, calls: 100, totalDecisionMs: 10 }
    ) < 0
  );
  // Level 3: kills breaks roundWins tie
  assert.ok(
    compareStandingsRows(
      { key: 'a', points: 10, matchWins: 1, roundWins: 14, kills: 18, deaths: 10, suicides: 3, calls: 100, totalDecisionMs: 50 },
      { key: 'b', points: 10, matchWins: 1, roundWins: 14, kills: 15, deaths: 10, suicides: 0, calls: 100, totalDecisionMs: 10 }
    ) < 0
  );
  // Level 4: lower suicideRate breaks kills tie
  assert.ok(
    compareStandingsRows(
      { key: 'a', points: 10, matchWins: 1, roundWins: 14, kills: 18, deaths: 10, suicides: 1, calls: 100, totalDecisionMs: 80 },
      { key: 'b', points: 10, matchWins: 1, roundWins: 14, kills: 18, deaths: 10, suicides: 3, calls: 100, totalDecisionMs: 10 }
    ) < 0
  );
  // Level 5: lower avgDecisionMs breaks suicideRate tie
  assert.ok(
    compareStandingsRows(
      { key: 'a', points: 10, matchWins: 1, roundWins: 14, kills: 18, deaths: 10, suicides: 1, calls: 100, totalDecisionMs: 25 },
      { key: 'b', points: 10, matchWins: 1, roundWins: 14, kills: 18, deaths: 10, suicides: 1, calls: 100, totalDecisionMs: 60 }
    ) < 0
  );
});

test('F1 Tier Championship (Direct + deduplication & Wildcard play-in)', () => {
  // Direct with ds_v4_pro winning BOTH Group A and Group B -> Group B runner-up should auto-fill!
  const cfgDirect = buildFormatConfig('F1_tier_championship', {
    ruleset: 'powerup',
    f1Variant: 'direct',
    pace: '3',
    baseSeed: '1000',
  });
  const st = createTournamentState(cfgDirect);
  assert.equal(st.stages.length, 5);

  const preferredWinners = {
    group_top: { ds_v4_pro: 3, gpt_6_2_astra: 2, claude_fable_5_2: 1, gemini_4_carbon: 0 },
    group_flagship: { ds_v4_pro: 3, gpt_6_2_sol: 2, gemini_4_neon: 1, claude_opus_5_5_high: 0 },
    group_standard: { ds_flash: 3, gpt_6_1_terra: 2, claude_sonnet_5_5: 1, gemini_4_hydrogen: 0 },
    group_china: { kimi_k3: 3, glm_5_3: 2, ds_flash: 1, doubao_seed_2_1_pro: 0 },
    grand_final: { gpt_6_2_sol: 3, ds_v4_pro: 2, ds_flash: 1, kimi_k3: 0 },
  };

  let guard = 0;
  while (st.status !== 'completed' && guard++ < 50) {
    const plan = getCurrentMatchPlan(st);
    const res = recordTournamentMatchResult(st, mockMatchSummary(plan, preferredWinners[plan.stageId]));
    assert.ok(res.settled);
    if (st.status === 'between_matches') advanceToNextMatch(st);
  }
  assert.equal(st.status, 'completed');
  const finalEntrants = st.stages[4].entrants.map((e) => e.modelKey);
  assert.equal(new Set(finalEntrants).size, 4, 'Finalists must be deduplicated to 4 distinct models');
  assert.deepEqual(finalEntrants, ['ds_v4_pro', 'gpt_6_2_sol', 'ds_flash', 'kimi_k3']);

  // Wildcard variant has 6 stages including wildcard_playin
  const cfgWc = buildFormatConfig('F1_tier_championship', {
    ruleset: 'powerup',
    f1Variant: 'wildcard',
    pace: '3',
  });
  const stWc = createTournamentState(cfgWc);
  assert.equal(stWc.stages.length, 6);
  assert.equal(stWc.stages[4].stageId, 'wildcard_playin');
  let wcGuard = 0;
  while (stWc.status !== 'completed' && wcGuard++ < 60) {
    const plan = getCurrentMatchPlan(stWc);
    recordTournamentMatchResult(stWc, mockMatchSummary(plan, {}));
    if (stWc.status === 'between_matches') advanceToNextMatch(stWc);
  }
  assert.equal(stWc.status, 'completed');
  assert.equal(stWc.stages[5].entrants.length, 4);
  assert.equal(new Set(stWc.stages[5].entrants.map((e) => e.modelKey)).size, 4);
});

test('F2 Faction Masters full 5-stage auto-advancement (17 matches)', () => {
  const cfg = buildFormatConfig('F2_faction_masters', {
    ruleset: 'powerup',
    pace: '3',
    baseSeed: '20261130',
  });
  const st = createTournamentState(cfg);
  assert.equal(st.stages.length, 5);
  assert.deepEqual(st.stages.map((s) => s.matches), [3, 3, 3, 4, 4]);

  const scores = {
    group_gpt: { gpt_6_2_sol: 3, gpt_6_2_astra: 2, gpt_6_1_terra: 0 },
    group_gemini: { gemini_4_neon: 3, gemini_4_carbon: 1, gemini_4_hydrogen: 0 },
    group_claude: { claude_fable_5_2: 3, claude_opus_5_5_high: 2, claude_sonnet_5_5: 0 },
    group_china: { ds_flash: 3, doubao_seed_2_1_pro: 2, glm_5_3: 1, kimi_k3: 0 },
    grand_final: { gpt_6_2_sol: 3, ds_flash: 2, gemini_4_neon: 1, claude_fable_5_2: 0 },
  };

  let matchesRun = 0;
  while (st.status !== 'completed' && matchesRun < 30) {
    const plan = getCurrentMatchPlan(st);
    assert.equal(plan.seed, String(20261130 + matchesRun));
    recordTournamentMatchResult(st, mockMatchSummary(plan, scores[plan.stageId]));
    matchesRun += 1;
    if (st.status === 'between_matches') advanceToNextMatch(st);
  }

  assert.equal(matchesRun, 17);
  assert.equal(st.status, 'completed');
  assert.deepEqual(
    st.stages[4].entrants.map((e) => e.modelKey),
    ['gpt_6_2_sol', 'gemini_4_neon', 'claude_fable_5_2', 'ds_flash']
  );
  assert.equal(getOverallStandings(st, 4)[0].modelKey, 'gpt_6_2_sol');
});

test('F3-A 1v1 Knockout Cup BO2 swap first-seat + sudden death trigger', () => {
  const cfg = buildFormatConfig('F3_1v1_duels', {
    f3SubMode: 'cup',
    ruleset: 'classic',
    cupEntrants: ['claude_fable_5_2', 'ds_flash', 'gpt_6_2_sol', 'gemini_4_carbon'],
    pace: '5',
  });
  const st = createTournamentState(cfg);

  // Semi 1: Match 1 claude wins 5:3, Match 2 ds_flash wins 5:3 -> dead even (1:1, 8:8) -> triggers sudden death!
  const p1 = getCurrentMatchPlan(st);
  assert.deepEqual(p1.entrants.map((e) => e.modelKey), ['claude_fable_5_2', 'ds_flash']);
  recordTournamentMatchResult(st, mockMatchSummary(p1, { claude_fable_5_2: 5, ds_flash: 3 }));
  advanceToNextMatch(st);

  const p2 = getCurrentMatchPlan(st);
  assert.deepEqual(p2.entrants.map((e) => e.modelKey), ['ds_flash', 'claude_fable_5_2']);
  const res2 = recordTournamentMatchResult(st, mockMatchSummary(p2, { ds_flash: 5, claude_fable_5_2: 3 }));
  assert.equal(res2.suddenDeathTriggered, true);
  assert.equal(st.stages[0].matches, 3);
  advanceToNextMatch(st);

  const p3 = getCurrentMatchPlan(st);
  assert.equal(p3.isSuddenDeath, true);
  assert.equal(p3.firstTo, 3);
  recordTournamentMatchResult(st, mockMatchSummary(p3, { claude_fable_5_2: 3, ds_flash: 1 }));
  assert.equal(st.stages[0].status, 'completed');
  advanceToNextMatch(st);

  // Finish Semi 2, 3rd place, Final
  let safety = 0;
  while (st.status !== 'completed' && safety++ < 20) {
    const plan = getCurrentMatchPlan(st);
    const winner = plan.entrants[0].modelKey;
    const loser = plan.entrants[1].modelKey;
    recordTournamentMatchResult(st, mockMatchSummary(plan, { [winner]: plan.firstTo, [loser]: 1 }));
    if (st.status === 'between_matches') advanceToNextMatch(st);
  }
  assert.equal(st.status, 'completed');
  assert.equal(st.stages[2].entrants.length, 2); // 3rd place
  assert.equal(st.stages[3].entrants.length, 2); // Grand final
  assert.ok(st.stages[3].entrants.some((e) => e.modelKey === 'claude_fable_5_2'));
});

test('F3-B King of the Hill streak & dethrone carry-over', () => {
  const cfg = buildFormatConfig('F3_1v1_duels', {
    f3SubMode: 'koth',
    ruleset: 'powerup',
    kothDefender: 'gpt_6_2_sol',
    kothChallengers: ['claude_sonnet_5_5', 'ds_flash', 'gemini_4_carbon'],
    pace: '3',
  });
  const st = createTournamentState(cfg);
  assert.equal(st.stages.length, 3);

  // Bout 1: gpt_6_2_sol defends
  for (let m = 0; m < 2; m++) {
    const plan = getCurrentMatchPlan(st);
    recordTournamentMatchResult(st, mockMatchSummary(plan, { gpt_6_2_sol: 3, claude_sonnet_5_5: 1 }));
    advanceToNextMatch(st);
  }
  assert.equal(st.koth.currentKing, 'gpt_6_2_sol');
  assert.equal(st.koth.currentStreak, 1);
  assert.equal(st.koth.dethronedBy, null);

  // Bout 2: ds_flash dethrones gpt_6_2_sol!
  for (let m = 0; m < 2; m++) {
    const plan = getCurrentMatchPlan(st);
    assert.ok(plan.entrants.some((e) => e.modelKey === 'gpt_6_2_sol'));
    assert.ok(plan.entrants.some((e) => e.modelKey === 'ds_flash'));
    recordTournamentMatchResult(st, mockMatchSummary(plan, { ds_flash: 3, gpt_6_2_sol: 0 }));
    advanceToNextMatch(st);
  }
  assert.equal(st.koth.currentKing, 'ds_flash');
  assert.equal(st.koth.dethronedBy, 'ds_flash');
  assert.equal(st.koth.initialDefenderStreak, 1);

  // Bout 3: ds_flash faces gemini_4_carbon as new king!
  const bout3Plan = getCurrentMatchPlan(st);
  assert.deepEqual(bout3Plan.entrants.map((e) => e.modelKey), ['ds_flash', 'gemini_4_carbon']);
});

test('F4 Cross-Gen Clash (PowerUp + V1/V2 mixed + faction total & MVP)', () => {
  const cfg = buildFormatConfig('F4_cross_gen_clash', {
    pace: '5',
    scoring: 'f1_rank',
  });
  assert.equal(cfg.ruleset, 'powerup');
  assert.equal(cfg.allowCrossGen, true);
  const st = createTournamentState(cfg);

  for (let m = 0; m < 4; m++) {
    const plan = getCurrentMatchPlan(st);
    assert.equal(plan.ruleset, 'powerup');
    assert.equal(plan.allowCrossGen, true);
    assert.equal(plan.entrants.filter((e) => e.ruleset === 'classic' && e.team === 'V1').length, 2);
    assert.equal(plan.entrants.filter((e) => e.ruleset === 'powerup' && e.team === 'V2').length, 2);
    recordTournamentMatchResult(
      st,
      mockMatchSummary(
        plan,
        { gpt_6_2_sol: 5, gemini_4_carbon: 4, gpt_6_2_astra: 3, gemini_4_neon: 1 },
        { gpt_6_2_sol: { kills: 6, weaponKillsByType: { laser: 3, frag: 1, homing: 0, shotgun: 0 } } }
      )
    );
    if (st.status === 'between_matches') advanceToNextMatch(st);
  }

  assert.equal(st.status, 'completed');
  const f4 = getF4CrossGenSummary(st);
  assert.equal(f4.v2.points, 28); // (5 + 2) * 4 = 28
  assert.equal(f4.v1.points, 16); // (3 + 1) * 4 = 16
  assert.equal(f4.leader, 'V2');
  assert.equal(f4.mvp.modelKey, 'gpt_6_2_sol');
  assert.equal(f4.weaponKing.modelKey, 'gpt_6_2_sol');
});

test('F5 Dual-Mode Ironman halftime Classic V1 -> PowerUp V2 switch & full 4-seat cycle', () => {
  const cfg = buildFormatConfig('F5_dual_mode_ironman', {
    f5Models: ['gpt_6_2_sol', 'gpt_6_2_astra', 'gemini_4_neon', 'ds_flash'],
    pace: '5',
    scoring: 'f1_rank',
  });
  const st = createTournamentState(cfg);
  assert.equal(st.stages.length, 2);

  const p1OrderByMatch = [];
  for (let i = 0; i < 4; i++) {
    const plan = getCurrentMatchPlan(st);
    p1OrderByMatch.push(plan.entrants[0].modelKey);
    if (i < 2) {
      assert.equal(plan.ruleset, 'classic');
      assert.ok(plan.entrants.every((e) => e.ruleset === 'classic'));
      assert.equal(plan.halftimeSwitch, false);
    } else {
      assert.equal(plan.ruleset, 'powerup');
      assert.ok(plan.entrants.every((e) => e.ruleset === 'powerup'));
      assert.equal(plan.halftimeSwitch, i === 2);
    }
    // Upper half: gemini_4_neon dominates; lower half: gpt_6_2_sol dominates
    const scoreMap =
      i < 2
        ? { gemini_4_neon: 5, gpt_6_2_sol: 3, ds_flash: 2, gpt_6_2_astra: 1 }
        : { gpt_6_2_sol: 5, ds_flash: 4, gpt_6_2_astra: 2, gemini_4_neon: 1 };
    recordTournamentMatchResult(st, mockMatchSummary(plan, scoreMap));
    if (st.status === 'between_matches') advanceToNextMatch(st);
  }

  // Exact 4 distinct models took P1 across the 4 matches (full clockwise rotation)
  assert.equal(new Set(p1OrderByMatch).size, 4);
  assert.equal(st.status, 'completed');

  const ironman = getIronmanStandings(st);
  const sol = ironman.find((r) => r.modelKey === 'gpt_6_2_sol');
  const neon = ironman.find((r) => r.modelKey === 'gemini_4_neon');
  assert.equal(sol.classicPoints, 6); // 3 * 2
  assert.equal(sol.powerupPoints, 10); // 5 * 2
  assert.equal(sol.points, 16);
  assert.equal(neon.classicPoints, 10); // 5 * 2
  assert.equal(neon.powerupPoints, 2); // 1 * 2
  assert.equal(neon.points, 12);
  assert.equal(ironman[0].modelKey, 'gpt_6_2_sol');
});

test('F6 Quick Custom Series, rollback rerun & JSON report export', () => {
  const cfg = buildFormatConfig('F6_quick_custom', {
    ruleset: 'classic',
    customModels: ['ds_flash', 'kimi_k3'],
    customMatches: 3,
    customFirstTo: 3,
    rotateSeats: false,
    scoring: 'round_plus_bonus',
  });
  const st = createTournamentState(cfg);
  const p1 = getCurrentMatchPlan(st);
  assert.deepEqual(p1.entrants.map((e) => e.modelKey), ['ds_flash', 'kimi_k3']);

  recordTournamentMatchResult(st, mockMatchSummary(p1, { ds_flash: 3, kimi_k3: 1 }));
  assert.equal(st.stages[0].matchRecords.length, 1);

  // Rollback match 1 for rerun
  const rerunPlan = rollbackLastMatchForRerun(st);
  assert.equal(st.stages[0].matchRecords.length, 0);
  assert.equal(rerunPlan.seed, p1.seed);

  // Complete all 3 matches without rotating seats
  for (let m = 0; m < 3; m++) {
    const plan = getCurrentMatchPlan(st);
    assert.deepEqual(plan.entrants.map((e) => e.modelKey), ['ds_flash', 'kimi_k3']);
    recordTournamentMatchResult(st, mockMatchSummary(plan, { ds_flash: 3, kimi_k3: 2 }));
    if (st.status === 'between_matches') advanceToNextMatch(st);
  }
  assert.equal(st.status, 'completed');

  const report = buildTournamentExportReport(st);
  assert.equal(report.schemaVersion, 'tank_tournament_report_v1');
  assert.equal(report.summary.totalMatchesPlayed, 3);
  assert.equal(report.summary.champion.modelKey, 'ds_flash');
  assert.equal(report.summary.champion.points, 15); // (3 + 2) * 3
});

test('F7 Doubao Civil War (4P series, dual-mode ironman, 1v1 cup)', () => {
  // Series
  const stSeries = createTournamentState(
    buildFormatConfig('F7_doubao_civil_war', { f7SubMode: 'series', ruleset: 'powerup', roundsPerStage: 2, targetValue: 3 })
  );
  assert.equal(stSeries.stages.length, 1);
  assert.equal(stSeries.stages[0].entrants.length, 4);
  assert.deepEqual(
    stSeries.stages[0].entrants.map((e) => e.modelKey),
    ['doubao_seed_evolving', 'doubao_seed_2_1_pro', 'doubao_seed_2_1_turbo', 'doubao_seed_2_1_lite']
  );

  // Ironman V1 -> V2
  const stIron = createTournamentState(
    buildFormatConfig('F7_doubao_civil_war', { f7SubMode: 'ironman', roundsPerStage: 1, targetValue: 3 })
  );
  assert.equal(stIron.stages.length, 2);
  assert.equal(stIron.stages[0].ruleset, 'classic');
  assert.equal(stIron.stages[1].ruleset, 'powerup');
  assert.equal(stIron.config.sharedLeaderboard, true);
  for (let i = 0; i < 2; i++) {
    const plan = getCurrentMatchPlan(stIron);
    recordTournamentMatchResult(stIron, mockMatchSummary(plan, { doubao_seed_evolving: 3, doubao_seed_2_1_pro: 2, doubao_seed_2_1_turbo: 1, doubao_seed_2_1_lite: 0 }));
    if (stIron.status === 'between_matches') advanceToNextMatch(stIron);
  }
  assert.equal(stIron.status, 'completed');
  assert.equal(getOverallStandings(stIron)[0].modelKey, 'doubao_seed_evolving');

  // 1v1 Cup
  const stCup = createTournamentState(
    buildFormatConfig('F7_doubao_civil_war', { f7SubMode: 'cup', ruleset: 'powerup', roundsPerStage: 1, targetValue: 3 })
  );
  assert.equal(stCup.stages.length, 4);
  let g = 0;
  while (stCup.status !== 'completed' && g++ < 15) {
    const plan = getCurrentMatchPlan(stCup);
    recordTournamentMatchResult(stCup, mockMatchSummary(plan, { [plan.entrants[0].modelKey]: 3, [plan.entrants[1].modelKey]: 1 }));
    if (stCup.status === 'between_matches') advanceToNextMatch(stCup);
  }
  assert.equal(stCup.status, 'completed');
});

test('F8 Doubao Gauntlet 3-stage auto-advancement (Trial -> China Breakout -> Apex)', () => {
  const st = createTournamentState(
    buildFormatConfig('F8_doubao_gauntlet', {
      ruleset: 'powerup',
      roundsPerStage: 1,
      targetValue: 3,
      f8ChinaRivals: ['ds_flash', 'glm_5_3'],
      f8ApexRivals: ['gpt_6_2_sol', 'claude_fable_5_2'],
    })
  );
  assert.equal(st.stages.length, 3);
  const scores = {
    doubao_trial: { doubao_seed_evolving: 3, doubao_seed_2_1_pro: 2, doubao_seed_2_1_turbo: 1, doubao_seed_2_1_lite: 0 },
    china_breakout: { doubao_seed_evolving: 3, ds_flash: 2, doubao_seed_2_1_pro: 1, glm_5_3: 0 },
    apex_challenge: { doubao_seed_evolving: 3, gpt_6_2_sol: 2, claude_fable_5_2: 1, ds_flash: 0 },
  };
  let guard = 0;
  while (st.status !== 'completed' && guard++ < 10) {
    const plan = getCurrentMatchPlan(st);
    recordTournamentMatchResult(st, mockMatchSummary(plan, scores[plan.stageId]));
    if (st.status === 'between_matches') advanceToNextMatch(st);
  }
  assert.equal(st.status, 'completed');
  assert.deepEqual(st.stages[1].entrants.map((e) => e.modelKey), ['doubao_seed_evolving', 'doubao_seed_2_1_pro', 'ds_flash', 'glm_5_3']);
  assert.deepEqual(st.stages[2].entrants.map((e) => e.modelKey), ['doubao_seed_evolving', 'ds_flash', 'gpt_6_2_sol', 'claude_fable_5_2']);
  assert.equal(getOverallStandings(st, 2)[0].modelKey, 'doubao_seed_evolving');
});

if (!process.exitCode) {
  console.log(`\nALL ${passed} TOURNAMENT ENGINE UNIT TESTS PASSED!`);
}
