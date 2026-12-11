#!/usr/bin/env node
/**
 * Comprehensive Regression & Unit Test Suite for Tank Trouble V2 Powerup Engine.
 *
 * Covers:
 *  1. Classic 0-regression bit-exact validation against pre-upgrade 4P baseline (seed=20261129)
 *  2. Same-seed maze & spawn 100% identity between powerups=false and powerups=true
 *  3. Pickup lifecycle, scheduled spawning, single-weapon mutex, and passive shield slot
 *  4. Laser physics: 0-bounce no self-kill, 1-bounce self-kill, max 4 bounces / 900px cap, first-hit stop, 14f visual TTL
 *  5. Frag Bomb physics: <8f no accidental detonation, >=8f manual detonation into 8 shrapnel, self-damage, timeout auto-detonation
 *  6. Homing Missile physics: no vel inheritance, <36f straight & self-safe, >=36f BFS around walls + self-chase suicide
 *  7. Shotgun physics: deterministic 5-pellet symmetric spread, independent from bmax normal bullet quota
 *  8. Shield physics: default pool excludes shield, blocks fatal shot + 18f invuln preventing same-frame shotgun penetration
 *  9. Sandbox `cloneState` deep-copy tamper isolation for all new powerup fields
 */

import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  TankTroubleMatch,
  DEFAULT_POWERUP_CONFIG,
  createPowerupConfig,
} from './engine/physics.js';
import { createSandbox, cloneState } from './engine/sandbox.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const AIS_DIR = path.join(__dirname, 'ais');

// 100% deterministic Classic 4P regression baseline
// (seed=20261129, wide cell=80, firstTo=8, players=[baseline_chaser, baseline_patrol, ds_flash_4p, gemini_4_neon_4p])
// Cross-verified bit-identical on shared R1/R2/R5/R7/R10 kill coordinates with pre-upgrade Classic capture.
const CLASSIC_BASELINE = {
  winnerId: 'p4',
  winnerName: 'gemini_4_neon_4p',
  roundsPlayed: 12,
  totalFrames: 7872,
  players: [
    { id: 'p1', name: 'baseline_chaser', score: 2, kills: 8, bankShotKills: 5, deaths: 10, suicides: 2, shotsFired: 46, hitsEnemy: 8, hitsSelf: 2, shotsExpired: 11, aliveFrames: 3993, emptyAmmoFrames: 557 },
    { id: 'p2', name: 'baseline_patrol', score: 0, kills: 2, bankShotKills: 0, deaths: 12, suicides: 2, shotsFired: 34, hitsEnemy: 2, hitsSelf: 2, shotsExpired: 0, aliveFrames: 5597, emptyAmmoFrames: 73 },
    { id: 'p3', name: 'ds_flash_4p', score: 1, kills: 2, bankShotKills: 2, deaths: 11, suicides: 2, shotsFired: 41, hitsEnemy: 2, hitsSelf: 2, shotsExpired: 14, aliveFrames: 3164, emptyAmmoFrames: 58 },
    { id: 'p4', name: 'gemini_4_neon_4p', score: 8, kills: 19, bankShotKills: 6, deaths: 4, suicides: 0, shotsFired: 60, hitsEnemy: 19, hitsSelf: 0, shotsExpired: 7, aliveFrames: 6962, emptyAmmoFrames: 201 },
  ],
  rounds: [
    { round: 1, seed: 3879637219, frames: 875, winnerId: 'p4', reason: 'elimination', kills: [['kill', 135, 'p1', 'p3', 129.7636377607701, 284.9271899954413, 0, 32], ['suicide', 212, 'p1', 'p1', 146.4627685952067, 334.2708495972729, 2, 119], ['suicide', 785, 'p2', 'p2', 157.67645544344762, 127.91606714347424, 1, 40]] },
    { round: 2, seed: 3896414838, frames: 305, winnerId: 'p1', reason: 'elimination', kills: [['kill', 96, 'p1', 'p3', 179.75785950276398, 399.6636296790998, 1, 47], ['kill', 184, 'p4', 'p2', 656.588369545027, 148.0430146058288, 0, 55], ['kill', 215, 'p2', 'p4', 651.0236992999313, 375.80701394888746, 0, 72]] },
    { round: 3, seed: 3913192457, frames: 309, winnerId: 'p3', reason: 'elimination', kills: [['kill', 87, 'p4', 'p2', 140.12582183378595, 270.5952514329881, 0, 26], ['kill', 158, 'p1', 'p4', 171.49510032727935, 106.69291195477237, 1, 65], ['kill', 219, 'p3', 'p1', 300.19393651809895, 209.5119473723802, 2, 58]] },
    { round: 4, seed: 3929970076, frames: 608, winnerId: 'p4', reason: 'elimination', kills: [['kill', 130, 'p4', 'p2', 112.18296275647289, 293.18704819834215, 0, 17], ['kill', 234, 'p4', 'p1', 177.54990075870896, 138.54947198959312, 3, 65], ['kill', 518, 'p4', 'p3', 250.81488180320122, 33.29086066721076, 1, 33]] },
    { round: 5, seed: 3946747695, frames: 563, winnerId: 'p4', reason: 'elimination', kills: [['kill', 89, 'p4', 'p1', 203.65522815716483, 20.77661780147397, 1, 32], ['suicide', 206, 'p3', 'p3', 361.2745580205106, 463.15139835248175, 1, 137], ['suicide', 473, 'p2', 'p2', 62.88714363296715, 366.50832235279245, 8, 272]] },
    { round: 6, seed: 3963525314, frames: 394, winnerId: null, reason: 'mutual_kill', kills: [['kill', 226, 'p1', 'p4', 127.27238336617, 96.64285592259542, 0, 29], ['kill', 332, 'p4', 'p2', 496.9013885433002, 174.01693687937646, 0, 115], ['suicide', 374, 'p1', 'p1', 402.211395352529, 145.35740510623629, 2, 199], ['kill', 394, 'p4', 'p3', 451.33455654920357, 361.97601465358014, 6, 273]] },
    { round: 7, seed: 3980302933, frames: 712, winnerId: 'p4', reason: 'elimination', kills: [['kill', 136, 'p1', 'p3', 648.3147277775699, 143.5240944930127, 0, 55], ['kill', 309, 'p3', 'p1', 693.862825523269, 234.11119154759388, 3, 264], ['kill', 622, 'p4', 'p2', 129.00005286145137, 304.5189410529143, 1, 29]] },
    { round: 8, seed: 3997080552, frames: 548, winnerId: 'p4', reason: 'elimination', kills: [['kill', 155, 'p4', 'p3', 591.915656748937, 201.56126572206563, 0, 22], ['kill', 194, 'p1', 'p2', 283.6904544996132, 338.73439257950844, 1, 37], ['kill', 458, 'p4', 'p1', 305.637198601297, 389, 0, 33]] },
    { round: 9, seed: 4013858171, frames: 682, winnerId: 'p1', reason: 'elimination', kills: [['kill', 181, 'p2', 'p4', 464.81084263457575, 24.456599119597787, 0, 22], ['kill', 184, 'p4', 'p2', 422.8500808322445, 90.392195046185, 0, 19], ['kill', 592, 'p1', 'p3', 190.98946501257177, 64.91524914242012, 2, 67]] },
    { round: 10, seed: 3665689641, frames: 984, winnerId: 'p4', reason: 'elimination', kills: [['suicide', 185, 'p3', 'p3', 118.0752726473334, 142.22613381503322, 4, 72], ['kill', 382, 'p4', 'p1', 524.3941597348755, 344.1451359338353, 0, 29], ['kill', 894, 'p4', 'p2', 260.454774680456, 180.89120706597734, 0, 17]] },
    { round: 11, seed: 3648912022, frames: 822, winnerId: 'p4', reason: 'elimination', kills: [['kill', 152, 'p4', 'p3', 372.5840843083041, 394.1064039369679, 0, 31], ['kill', 387, 'p4', 'p1', 664.1920483513322, 403.4095157695571, 0, 14], ['kill', 732, 'p4', 'p2', 137.0601265048949, 356.22103399130026, 0, 19]] },
    { round: 12, seed: 3632134403, frames: 1070, winnerId: 'p4', reason: 'elimination', kills: [['kill', 286, 'p1', 'p3', 73.52116539602112, 428.4319697313088, 2, 99], ['kill', 342, 'p4', 'p1', 226.1953359810744, 431.08846272104057, 9, 289], ['kill', 980, 'p4', 'p2', 229.71568380187767, 277.5961443328496, 0, 15]] },
  ],
};

function makeIdleSandbox(name, fn) {
  return createSandbox({
    name,
    fn: fn || (() => ({ forward: false, backward: false, left: false, right: false, fire: false })),
    useVm: false,
  });
}

function makeOpenArenaMaze(cell = 80, width = 720, height = 480, wallThick = 4) {
  const cols = Math.floor(width / cell);
  const rows = Math.floor(height / cell);
  const vWalls = Array.from({ length: rows }, () => Array.from({ length: cols - 1 }, () => false));
  const hWalls = Array.from({ length: rows - 1 }, () => Array.from({ length: cols }, () => false));
  const walls = [
    { x: 0, y: 0, w: width, h: wallThick },
    { x: 0, y: height - wallThick, w: width, h: wallThick },
    { x: 0, y: 0, w: wallThick, h: height },
    { x: width - wallThick, y: 0, w: wallThick, h: height },
  ];
  return { width, height, cell, wallThick, cols, rows, walls, grid: { vWalls, hWalls } };
}

function makeTestMatch(playerFns, powerups = { enabled: true }, seed = 1001) {
  const players = playerFns.map((fn, idx) => ({
    id: `p${idx + 1}`,
    name: `Bot${idx + 1}`,
    sandbox: makeIdleSandbox(`Bot${idx + 1}`, fn),
  }));
  return new TankTroubleMatch({
    players,
    env: { cell: 80, wide: true },
    powerups,
    firstTo: 8,
    seed,
  });
}

const results = [];
async function runTest(name, fn) {
  const t0 = performance.now();
  try {
    await fn();
    const dt = (performance.now() - t0).toFixed(1);
    results.push({ name, pass: true, ms: dt });
    console.log(`  [PASS] ${name} (${dt}ms)`);
  } catch (err) {
    const dt = (performance.now() - t0).toFixed(1);
    results.push({ name, pass: false, ms: dt, err });
    console.error(`  [FAIL] ${name} (${dt}ms)`);
    console.error('        ', err && err.stack ? err.stack : err);
  }
}

async function main() {
  console.log('=== Tank Trouble V2 Powerup Engine Test Suite ===\n');

  // Test 1: Classic 0-regression
  await runTest('1. Classic 0-regression (4P seed=20261129 bit-exact match)', async () => {
    assert.equal(DEFAULT_POWERUP_CONFIG.enabled, false);
    assert.deepEqual(DEFAULT_POWERUP_CONFIG.pool, ['laser', 'frag', 'homing', 'shotgun']);

    const names = ['baseline_chaser', 'baseline_patrol', 'ds_flash_4p', 'gemini_4_neon_4p'];
    const players = [];
    for (let i = 0; i < names.length; i++) {
      const src = await fs.readFile(path.join(AIS_DIR, `${names[i]}.js`), 'utf8');
      players.push({
        id: `p${i + 1}`,
        name: names[i],
        sandbox: createSandbox({ name: names[i], source: src, useVm: true }),
      });
    }

    const match = new TankTroubleMatch({
      players,
      env: { cell: 80, wide: true },
      firstTo: 8,
      seed: 20261129,
    });
    assert.equal(match.env.powerupsEnabled, false);

    const summary = match.runToCompletion();
    assert.equal(summary.winnerId, CLASSIC_BASELINE.winnerId);
    assert.equal(summary.winnerName, CLASSIC_BASELINE.winnerName);
    assert.equal(summary.roundsPlayed, CLASSIC_BASELINE.roundsPlayed);
    assert.equal(summary.totalFrames, CLASSIC_BASELINE.totalFrames);

    for (let i = 0; i < CLASSIC_BASELINE.players.length; i++) {
      const exp = CLASSIC_BASELINE.players[i];
      const got = summary.players[i];
      assert.equal(got.id, exp.id);
      assert.equal(got.score, exp.score);
      assert.equal(got.stats.kills, exp.kills);
      assert.equal(got.stats.bankShotKills, exp.bankShotKills);
      assert.equal(got.stats.deaths, exp.deaths);
      assert.equal(got.stats.suicides, exp.suicides);
      assert.equal(got.stats.shotsFired, exp.shotsFired);
      assert.equal(got.stats.hitsEnemy, exp.hitsEnemy);
      assert.equal(got.stats.hitsSelf, exp.hitsSelf);
      assert.equal(got.stats.shotsExpired, exp.shotsExpired);
      assert.equal(got.stats.aliveFrames, exp.aliveFrames);
      assert.equal(got.stats.emptyAmmoFrames, exp.emptyAmmoFrames);
      assert.equal(got.stats.pickupsCollected, 0);
      assert.equal(got.sandbox.timeoutCount, 0);
      assert.equal(got.sandbox.errorCount, 0);
    }

    assert.equal(summary.rounds.length, CLASSIC_BASELINE.rounds.length);
    for (let r = 0; r < CLASSIC_BASELINE.rounds.length; r++) {
      const expR = CLASSIC_BASELINE.rounds[r];
      const gotR = summary.rounds[r];
      assert.equal(gotR.round, expR.round);
      assert.equal(gotR.seed, expR.seed);
      assert.equal(gotR.frames, expR.frames);
      assert.equal(gotR.winnerId, expR.winnerId);
      assert.equal(gotR.reason, expR.reason);

      const gotKills = gotR.events
        .filter((e) => e.type === 'kill' || e.type === 'suicide')
        .map((e) => [e.type, e.frame, e.killerId, e.victimId, e.x, e.y, e.bounces, e.bulletAge]);
      assert.deepEqual(gotKills, expR.kills, `Round ${expR.round} kills mismatch`);
    }
  });

  // Test 2: Same-seed maze & spawns identical with powerups off vs on
  await runTest('2. Same-seed maze & spawn 100% identity (powerups off vs on)', () => {
    const mOff = makeTestMatch([null, null, null, null], { enabled: false }, 20261129);
    const mOn = makeTestMatch([null, null, null, null], { enabled: true }, 20261129);

    for (let r = 1; r <= 5; r++) {
      assert.equal(mOff.currentRoundSeed, mOn.currentRoundSeed);
      assert.deepEqual(mOff.maze.walls, mOn.maze.walls, `Round ${r} walls differ`);
      assert.deepEqual(mOff.maze.grid, mOn.maze.grid, `Round ${r} grid differs`);
      const spOff = mOff.tanks.map((t) => ({ x: t.x, y: t.y, angle: t.angle }));
      const spOn = mOn.tanks.map((t) => ({ x: t.x, y: t.y, angle: t.angle }));
      assert.deepEqual(spOff, spOn, `Round ${r} spawns differ`);

      // Step 200 frames in mOn so powerupRng is heavily exercised, verify next round still matches!
      for (let f = 0; f < 200; f++) mOn.stepFrame();
      assert.ok(mOn.pickups.length >= 1, 'Expected powerup spawned by frame 200');
      mOff.startNextRound();
      mOn.startNextRound();
    }
  });

  // Test 3: Pickup schedule, lifetime expiry, single-weapon mutex, passive shield slot
  await runTest('3. Pickup spawn schedule, lifetime decay, weapon mutex & shield slot', () => {
    const m = makeTestMatch([null, null], { enabled: true, pool: ['laser', 'frag', 'homing', 'shotgun', 'shield'] }, 42);
    // Keep tanks stationary far apart
    m.tanks[0].x = 40; m.tanks[0].y = 40;
    m.tanks[1].x = 680; m.tanks[1].y = 440;

    // Frame 1..179 -> 0 pickups
    for (let f = 1; f < 180; f++) m.stepFrame();
    assert.equal(m.pickups.length, 0);

    // Frame 180 -> 1st pickup spawns
    const ev180 = m.stepFrame();
    assert.equal(m.pickups.length, 1);
    assert.ok(ev180.some((e) => e.type === 'pickup_spawn'));
    const firstId = m.pickups[0].id;

    // Advance to frame 180 + 360*3 = 1260: check maxOnField = 3 and expiry of first pickup at frame 1080
    let maxSeen = 0;
    for (let f = 181; f <= 1100; f++) {
      m.stepFrame();
      if (m.pickups.length > maxSeen) maxSeen = m.pickups.length;
      assert.ok(m.pickups.length <= 3, 'Pickups exceeded maxOnField=3');
    }
    assert.equal(maxSeen, 3);
    assert.ok(!m.pickups.some((p) => p.id === firstId), 'First pickup should have expired after 900 frames');

    // Mutex & shield test
    m.pickups = [
      { id: 901, type: 'laser', x: m.tanks[0].x, y: m.tanks[0].y, cellX: 0, cellY: 0, spawnFrame: m.frame, life: 500 },
      { id: 902, type: 'shotgun', x: m.tanks[0].x + 2, y: m.tanks[0].y, cellX: 0, cellY: 0, spawnFrame: m.frame, life: 500 },
      { id: 903, type: 'shield', x: m.tanks[0].x, y: m.tanks[0].y + 2, cellX: 0, cellY: 0, spawnFrame: m.frame, life: 500 },
      { id: 904, type: 'shield', x: m.tanks[0].x + 1, y: m.tanks[0].y + 1, cellX: 0, cellY: 0, spawnFrame: m.frame, life: 500 },
    ];
    m.stepFrame();
    assert.equal(m.tanks[0].weapon?.type, 'laser', 'Should collect first active weapon');
    assert.equal(m.tanks[0].shield, DEFAULT_POWERUP_CONFIG.shieldDuration, 'Passive shield should not conflict with weapon slot');
    assert.ok(m.pickups.some((p) => p.id === 902), 'Second active weapon must NOT be overwritten/collected');
    assert.ok(m.pickups.some((p) => p.id === 904), 'Second shield must NOT be collected while shield > 0');
    assert.equal(m.players[0].stats.pickupsCollected, 2);
    assert.equal(m.players[0].stats.pickupsByType.laser, 1);
    assert.equal(m.players[0].stats.pickupsByType.shield, 1);
  });

  // Test 4: Laser physics
  await runTest('4. Laser: direct hit, 1-bounce self-kill, max bounces/900px cap, first-target stop & 14f TTL', () => {
    // (a) Direct hit + first-target stop (no penetration through 2 lined-up targets) + 14f visual TTL
    const m1 = makeTestMatch([() => ({ fire: true }), null, null], { enabled: true });
    m1.maze = makeOpenArenaMaze();
    m1.tanks[0].x = 100; m1.tanks[0].y = 240; m1.tanks[0].angle = 0;
    m1.tanks[0].weapon = { type: 'laser', ammo: 1, armed: false, projectileId: null, armAge: 0 };
    m1.tanks[1].x = 300; m1.tanks[1].y = 240; m1.tanks[1].angle = Math.PI;
    m1.tanks[2].x = 500; m1.tanks[2].y = 240; m1.tanks[2].angle = Math.PI;

    const evs1 = m1.stepFrame();
    assert.equal(m1.tanks[0].alive, true, 'Segment 0 must not self-kill');
    assert.equal(m1.tanks[1].alive, false, 'First enemy in line must be killed');
    assert.equal(m1.tanks[2].alive, true, 'Laser should stop at first target and not pierce');
    assert.equal(m1.tanks[0].weapon, null, 'Weapon slot cleared after firing');
    assert.equal(m1.players[0].stats.weaponShotsByType.laser, 1);
    assert.equal(m1.players[0].stats.weaponKillsByType.laser, 1);
    assert.ok(evs1.some((e) => e.type === 'kill' && e.weaponKind === 'laser' && e.victimId === 'p2'));
    assert.equal(m1.laserBeams.length, 1);
    assert.equal(m1.laserBeams[0].ttl, 14);
    for (let f = 0; f < 13; f++) {
      m1.stepFrame();
      assert.equal(m1.laserBeams.length, 1, `Beam should remain visible on frame offset ${f + 1}`);
    }
    m1.stepFrame();
    assert.equal(m1.laserBeams.length, 0, 'Beam must clear after 14 visual frames');

    // (b) 1-bounce perpendicular wall reflection -> self-kill!
    const m2 = makeTestMatch([() => ({ fire: true }), null], { enabled: true });
    m2.maze = makeOpenArenaMaze();
    m2.tanks[0].x = 60; m2.tanks[0].y = 240; m2.tanks[0].angle = Math.PI; // Facing left outer wall straight on
    m2.tanks[0].weapon = { type: 'laser', ammo: 1, armed: false, projectileId: null, armAge: 0 };
    m2.tanks[1].x = 600; m2.tanks[1].y = 400;

    const evs2 = m2.stepFrame();
    assert.equal(m2.tanks[0].alive, false, 'Reflected laser (segIdx>=1) must self-kill shooter');
    assert.equal(m2.players[0].stats.weaponSuicidesByType.laser, 1);
    assert.ok(evs2.some((e) => e.type === 'suicide' && e.weaponKind === 'laser'));

    // (c) Max bounces (<=4) & max range (<=900px) cap
    const m3 = makeTestMatch([() => ({ fire: true }), null], { enabled: true });
    m3.maze = makeOpenArenaMaze();
    m3.tanks[0].x = 120; m3.tanks[0].y = 120; m3.tanks[0].angle = 0.62;
    m3.tanks[0].weapon = { type: 'laser', ammo: 1, armed: false, projectileId: null, armAge: 0 };
    m3.tanks[1].x = 680; m3.tanks[1].y = 440;

    const evs3 = m3.stepFrame();
    const beamEv = evs3.find((e) => e.type === 'laser_beam');
    assert.ok(beamEv, 'laser_beam event emitted');
    assert.ok(beamEv.bounces <= DEFAULT_POWERUP_CONFIG.laserMaxBounces, 'Bounces must not exceed 4');
    assert.ok(beamEv.points.length <= DEFAULT_POWERUP_CONFIG.laserMaxBounces + 2);
    let totalLen = 0;
    for (let i = 1; i < beamEv.points.length; i++) {
      totalLen += Math.hypot(
        beamEv.points[i].x - beamEv.points[i - 1].x,
        beamEv.points[i].y - beamEv.points[i - 1].y
      );
    }
    assert.ok(totalLen <= DEFAULT_POWERUP_CONFIG.laserMaxRange + 1.0, `Laser range ${totalLen} exceeded 900px`);
  });

  // Test 5: Frag Bomb physics
  await runTest('5. Frag Bomb: <8f hold safe, >=8f manual detonate -> 8 shrapnel, self-hit & expiry detonate', () => {
    // Always hold fire=true to simulate 15Hz sticky fire input
    const m = makeTestMatch([() => ({ fire: true }), null], { enabled: true });
    m.maze = makeOpenArenaMaze();
    m.tanks[0].x = 200; m.tanks[0].y = 240; m.tanks[0].angle = 0;
    m.tanks[0].weapon = { type: 'frag', ammo: 1, armed: false, projectileId: null, armAge: 0 };
    m.tanks[1].x = 640; m.tanks[1].y = 400;

    // Frame 1: fires frag bomb (age becomes 1 at end of frame 1)
    m.stepFrame();
    assert.equal(m.tanks[0].weapon?.armed, true);
    assert.equal(m.bullets.length, 1);
    assert.equal(m.bullets[0].kind, 'frag');
    assert.equal(m.bullets[0].age, 1);

    // Frames 2..8 (Stage 4 checks age 1..7 < 8): MUST NOT detonate!
    for (let f = 2; f <= 8; f++) {
      const evs = m.stepFrame();
      assert.ok(!evs.some((e) => e.type === 'frag_explode'), `Frag detonated too early on frame ${f}`);
      assert.equal(m.bullets.length, 1);
      assert.equal(m.bullets[0].kind, 'frag');
    }
    assert.equal(m.bullets[0].age, 8);

    // Frame 9 (Stage 4 sees age === 8 >= fragDetonateMinAge): MUST detonate into 8 shrapnel!
    const ev9 = m.stepFrame();
    assert.ok(ev9.some((e) => e.type === 'frag_explode' && e.shrapnelCount === 8));
    assert.equal(m.tanks[0].weapon, null, 'Weapon slot cleared after detonation');
    const shrapnel = m.bullets.filter((b) => b.kind === 'shrapnel');
    assert.equal(shrapnel.length, 8, 'Exactly 8 shrapnel bullets spawned');
    // Verify 45-degree uniform angular spacing
    const angles = shrapnel.map((b) => Math.atan2(b.vy, b.vx)).sort((a, b) => a - b);
    for (let i = 1; i < angles.length; i++) {
      assert.ok(Math.abs((angles[i] - angles[i - 1]) - Math.PI / 4) < 1e-4, 'Shrapnel not evenly spaced at 45 deg');
    }

    // Verify shrapnel can self-kill shooter from age=0 (point-blank detonation)
    const mSelf = makeTestMatch([() => ({ fire: false }), null], { enabled: true });
    mSelf.maze = makeOpenArenaMaze();
    mSelf.tanks[0].x = 200; mSelf.tanks[0].y = 240; mSelf.tanks[0].angle = 0;
    mSelf.tanks[1].x = 640; mSelf.tanks[1].y = 400;
    // Place frag bomb right next to shooter with life=1 so it expires & detonates right beside p1
    mSelf.bullets.push({
      id: 500, owner: 'p1', kind: 'frag', x: 205, y: 240, vx: 0.1, vy: 0,
      age: 239, life: 1, bounces: 0, r: 4, wallR: 3.0, selfSafe: 20,
      countsTowardBmax: false, targetId: null, nextWaypoint: null,
    });
    const evExp = mSelf.stepFrame(); // Frag expires and spawns 8 shrapnel
    assert.ok(evExp.some((e) => e.type === 'frag_explode'));
    assert.equal(mSelf.bullets.filter((b) => b.kind === 'shrapnel').length, 8);
    // Step 2 frames: shrapnel has selfSafe=0 and kills p1 immediately
    mSelf.stepFrame();
    mSelf.stepFrame();
    assert.equal(mSelf.tanks[0].alive, false, 'Shrapnel must be lethal to shooter from frame 0');
    assert.equal(mSelf.players[0].stats.weaponSuicidesByType.frag, 1);
  });

  // Test 6: Homing Missile physics
  await runTest('6. Homing Missile: <36f straight & self-safe, >=36f BFS around walls + self-chase suicide', () => {
    // (a) Straight flight for first 36 frames, zero velocity inheritance, then BFS steers around wall to kill enemy
    const m = makeTestMatch([
      (s) => ({ fire: s.frame === 1 }),
      null,
    ], { enabled: true });
    // Build open arena with a single vertical wall separating col 2 and col 3 at row 2 (y=160..240)
    const maze = makeOpenArenaMaze(80);
    maze.grid.vWalls[2][2] = true;
    maze.walls.push({ x: 3 * 80 - 2, y: 2 * 80 - 2, w: 4, h: 80 + 4 });
    m.maze = maze;

    // Tank 0 at (200, 200) moving fast upward, fires downward (angle = PI/2)
    m.tanks[0].x = 200; m.tanks[0].y = 200; m.tanks[0].angle = Math.PI / 2;
    m.tanks[0].vx = 0; m.tanks[0].vy = -2.0;
    m.tanks[0].weapon = { type: 'homing', ammo: 1, armed: false, projectileId: null, armAge: 0 };
    // Enemy at (280, 200) right behind the internal wall (same row, separated by wall)
    m.tanks[1].x = 280; m.tanks[1].y = 200;

    m.stepFrame();
    const hm = m.bullets.find((b) => b.kind === 'homing');
    assert.ok(hm, 'Homing missile spawned');
    assert.ok(Math.abs(Math.hypot(hm.vx, hm.vy) - DEFAULT_POWERUP_CONFIG.homingSpeed) < 1e-6, 'Must not inherit tank velocity');
    assert.equal(m.tanks[0].weapon, null, 'Weapon cleared on launch');

    // Run frames 2..36 (ages 1..35): angle must stay strictly PI/2 (no wall hit downwards from y=212 for 35*2.9=101px)
    let lockedEarly = false;
    for (let f = 2; f <= 36; f++) {
      const evs = m.stepFrame();
      if (evs.some((e) => e.type === 'homing_lock')) lockedEarly = true;
      assert.ok(Math.abs(hm.vx) < 1e-6 && hm.vy > 0, `Homing steered early on frame ${f}`);
    }
    assert.equal(lockedEarly, false, 'Must not lock before age=36');
    assert.equal(hm.age, 36);

    // Frame 37 (hm.age === 36 at start of Stage 5): locks and begins turning toward closest target
    const evLock = m.stepFrame();
    assert.ok(evLock.some((e) => e.type === 'homing_lock'), 'Expected homing_lock at age=36');
    assert.ok(hm.targetId !== null);

    // (b) Self-chase suicide test: p2 is far away, p1 fires away then missile loops back to kill p1!
    const mSelf = makeTestMatch([
      (s) => ({ fire: s.frame === 1 }),
      null,
    ], { enabled: true });
    mSelf.maze = makeOpenArenaMaze(80);
    mSelf.tanks[0].x = 200; mSelf.tanks[0].y = 240; mSelf.tanks[0].angle = 0;
    mSelf.tanks[0].weapon = { type: 'homing', ammo: 1, armed: false, projectileId: null, armAge: 0 };
    // Put enemy far across the arena so p1 is closest to missile at frame 36
    mSelf.tanks[1].x = 680; mSelf.tanks[1].y = 440;

    let selfLocked = false;
    let selfKilled = false;
    for (let f = 1; f <= 260 && !mSelf.roundOver; f++) {
      const evs = mSelf.stepFrame();
      if (evs.some((e) => e.type === 'homing_lock' && e.targetId === 'p1')) selfLocked = true;
      if (evs.some((e) => e.type === 'suicide' && e.weaponKind === 'homing')) selfKilled = true;
    }
    assert.equal(selfLocked, true, 'Homing missile must lock onto shooter when shooter is nearest');
    assert.equal(selfKilled, true, 'Homing missile must turn back and suicide-kill shooter');
    assert.equal(mSelf.players[0].stats.weaponSuicidesByType.homing, 1);

    // (c) Wall-routing enemy kill test (cell=40 narrow maze): enemy behind wall with NO direct LOS, closer in BFS steps than shooter
    const routeMaze = makeOpenArenaMaze(40);
    // Vertical wall between col 5 and col 6 at rows 0..2 (y=0..120), gap below y=120
    for (let r = 0; r <= 2; r++) routeMaze.grid.vWalls[r][5] = true;
    routeMaze.walls.push({ x: 6 * 40 - 2, y: 0, w: 4, h: 3 * 40 + 2 });
    const mRoute2 = new TankTroubleMatch({
      players: [
        { id: 'p1', name: 'B1', sandbox: makeIdleSandbox('B1', (s) => (s.frame === 1 ? { fire: true } : { backward: true })) },
        { id: 'p2', name: 'B2', sandbox: makeIdleSandbox('B2') },
      ],
      env: { cell: 40, wide: false },
      powerups: { enabled: true },
      seed: 1001,
    });
    mRoute2.maze = routeMaze;
    // Shooter at (100, 100) [cell (2,2)] fires right (angle=0) and backs up toward (20, 100) [cell (0,2)]
    // At frame 36 missile reaches ~(216, 100) [cell (5,2)], blocked by wall at x=240 from p2 at (260, 100) [cell (6,2)]!
    // BFS steps: (5,2)->(5,3)->(6,3)->(6,2) = 3 steps to p2 vs 5 steps back to p1 at (0,2)!
    mRoute2.tanks[0].x = 100; mRoute2.tanks[0].y = 100; mRoute2.tanks[0].angle = 0;
    mRoute2.tanks[0].weapon = { type: 'homing', ammo: 1, armed: false, projectileId: null, armAge: 0 };
    mRoute2.tanks[1].x = 260; mRoute2.tanks[1].y = 100;

    let routedAroundWall = false;
    let killedEnemy = false;
    for (let f = 1; f <= 350 && !mRoute2.roundOver; f++) {
      const evs = mRoute2.stepFrame();
      const b = mRoute2.bullets.find((x) => x.kind === 'homing');
      if (b && b.nextWaypoint && b.nextWaypoint.direct === false && b.targetId === 'p2') {
        routedAroundWall = true;
      }
      if (evs.some((e) => e.type === 'kill' && e.weaponKind === 'homing' && e.victimId === 'p2')) {
        killedEnemy = true;
      }
    }
    assert.equal(routedAroundWall, true, 'Homing missile should compute BFS waypoint around wall');
    assert.equal(killedEnemy, true, 'Homing missile should navigate around maze wall to kill enemy');
    assert.equal(mRoute2.players[0].stats.weaponKillsByType.homing, 1);
  });

  // Test 7: Shotgun physics
  await runTest('7. Shotgun: deterministic 5-pellet symmetric spread & independent from bmax quota', () => {
    const m = makeTestMatch([() => ({ fire: true }), null], { enabled: true });
    m.maze = makeOpenArenaMaze();
    m.tanks[0].x = 200; m.tanks[0].y = 240; m.tanks[0].angle = 0.5;
    m.tanks[0].weapon = { type: 'shotgun', ammo: 1, armed: false, projectileId: null, armAge: 0 };
    m.tanks[1].x = 640; m.tanks[1].y = 440;

    // Pre-fill 5 normal bullets (full bmax=5 quota) to prove shotgun ignores bmax
    for (let k = 0; k < 5; k++) {
      m.bullets.push({
        id: 800 + k, owner: 'p1', kind: 'normal', x: 500, y: 60 + k * 20, vx: 0, vy: 0,
        age: 5, life: 500, bounces: 0, r: 3, wallR: 2.5, selfSafe: 20,
        countsTowardBmax: true, targetId: null, nextWaypoint: null,
      });
    }

    m.stepFrame();
    const pellets = m.bullets.filter((b) => b.kind === 'shotgun');
    assert.equal(pellets.length, 5, 'Shotgun must fire 5 pellets even when 5 normal bullets exist');
    assert.equal(m.tanks[0].weapon, null);
    assert.equal(m.tanks[0].cooldown, DEFAULT_POWERUP_CONFIG.shotgunCooldown);
    assert.equal(m.players[0].stats.weaponShotsByType.shotgun, 1);

    const offsets = pellets.map((b) => Number((Math.atan2(b.vy, b.vx) - 0.5).toFixed(4))).sort((a, b) => a - b);
    assert.deepEqual(offsets, [-0.24, -0.12, 0, 0.12, 0.24]);

    // Remove the 5 normal bullets; shotgun pellets remain in flight, yet state.you.bullets must be 0
    m.bullets = m.bullets.filter((b) => b.kind !== 'normal');
    const st = m.buildStateForTank(m.tanks[0]);
    assert.equal(st.you.bullets, 0, 'Shotgun pellets must not count toward you.bullets bmax quota');

    // Wait out shotgunCooldown (16 frames) and verify normal bullet fires while shotgun pellets are still alive
    for (let f = 0; f < 16; f++) m.stepFrame();
    assert.ok(m.bullets.some((b) => b.kind === 'shotgun'), 'Shotgun pellets still alive');
    assert.ok(m.bullets.some((b) => b.kind === 'normal'), 'Normal bullet must fire while shotgun pellets fly');
  });

  // Test 8: Shield physics (blocks fatal hit + 18f invuln vs same-frame shotgun burst + laser block)
  await runTest('8. Shield: blocks fatal shot + 18f invuln vs multi-pellet shotgun & laser block', () => {
    const defaultCfg = createPowerupConfig({ enabled: true });
    assert.equal(defaultCfg.pool.includes('shield'), false, 'Default pool must exclude shield');
    const shieldCfg = createPowerupConfig({ enabled: true, pool: ['shield'] });
    assert.deepEqual(shieldCfg.pool, ['shield']);

    // (a) Point-blank 5-pellet shotgun burst vs shielded tank -> survives with 1 shield_block!
    const m = makeTestMatch([() => ({ fire: true }), null], { enabled: true, pool: ['shotgun', 'shield'] });
    m.maze = makeOpenArenaMaze();
    m.tanks[0].x = 200; m.tanks[0].y = 240; m.tanks[0].angle = 0;
    m.tanks[0].weapon = { type: 'shotgun', ammo: 1, armed: false, projectileId: null, armAge: 0 };
    m.tanks[1].x = 225; m.tanks[1].y = 240; m.tanks[1].angle = Math.PI;
    m.tanks[1].shield = 600;

    let blockCount = 0;
    for (let f = 0; f < 10; f++) {
      const evs = m.stepFrame();
      blockCount += evs.filter((e) => e.type === 'shield_block').length;
    }
    assert.equal(m.tanks[1].alive, true, 'Shield + 18f invuln must prevent same-frame shotgun multi-pellet kill');
    assert.equal(blockCount, 1);
    assert.equal(m.tanks[1].shield, 0);
    assert.equal(m.players[1].stats.shieldBlocks, 1);
    assert.ok(m.tanks[1].invulnFrames > 0, 'Break invulnerability frames should still be active');

    // (b) Shield blocks instantaneous laser beam too
    const mLaser = makeTestMatch([() => ({ fire: true }), null], { enabled: true, pool: ['laser', 'shield'] });
    mLaser.maze = makeOpenArenaMaze();
    mLaser.tanks[0].x = 120; mLaser.tanks[0].y = 240; mLaser.tanks[0].angle = 0;
    mLaser.tanks[0].weapon = { type: 'laser', ammo: 1, armed: false, projectileId: null, armAge: 0 };
    mLaser.tanks[1].x = 320; mLaser.tanks[1].y = 240; mLaser.tanks[1].shield = 300;
    const evL = mLaser.stepFrame();
    assert.equal(mLaser.tanks[1].alive, true, 'Shield must absorb laser hit');
    assert.equal(mLaser.tanks[1].shield, 0);
    assert.equal(mLaser.tanks[1].invulnFrames, DEFAULT_POWERUP_CONFIG.shieldBreakInvuln);
    assert.ok(evL.some((e) => e.type === 'shield_block' && e.weaponKind === 'laser'));
  });

  // Test 9: Sandbox `cloneState` deep-copy isolation
  await runTest('9. Sandbox cloneState deep-copy tamper isolation', () => {
    let p2SawCleanState = false;
    const maliciousSource = `
      function ai(state) {
        state.env.powerupsEnabled = false;
        state.env.powerups.pool.push('HACKED');
        state.env.powerups.shotgunSpread[0] = 999;
        state.env.powerups.laserMaxRange = 0;
        if (state.you.weapon) state.you.weapon.type = 'HACKED';
        if (state.tanks[0].weapon) state.tanks[0].weapon.type = 'HACKED';
        if (state.pickups[0]) state.pickups[0].type = 'HACKED';
        state.pickups.push({ id: 999, type: 'HACKED', x: 0, y: 0, life: 1 });
        if (state.bullets[0]) state.bullets[0].kind = 'HACKED';
        return { forward: false, backward: false, left: false, right: false, fire: false };
      }
    `;

    const sb1 = createSandbox({ name: 'Malicious', source: maliciousSource, useVm: true });
    const sb2 = createSandbox({
      name: 'Observer',
      fn: (st) => {
        assert.equal(st.env.powerupsEnabled, true);
        assert.deepEqual(st.env.powerups.pool, ['laser', 'frag', 'homing', 'shotgun']);
        assert.equal(st.env.powerups.shotgunSpread[0], -0.24);
        assert.equal(st.env.powerups.laserMaxRange, 900);
        assert.equal(st.tanks[0].weapon?.type, 'laser');
        assert.equal(st.pickups.length, 1);
        assert.equal(st.pickups[0].type, 'homing');
        assert.equal(st.bullets.length, 1);
        assert.equal(st.bullets[0].kind, 'frag');
        assert.equal(st.bullets[0].id, 777);
        assert.equal(st.bullets[0].r, 4);
        p2SawCleanState = true;
        return { forward: false, backward: false, left: false, right: false, fire: false };
      },
      useVm: false,
    });

    const m = new TankTroubleMatch({
      players: [
        { id: 'p1', name: 'Malicious', sandbox: sb1 },
        { id: 'p2', name: 'Observer', sandbox: sb2 },
      ],
      env: { cell: 80, wide: true },
      powerups: { enabled: true },
      seed: 99,
    });

    m.tanks[0].weapon = { type: 'laser', ammo: 1, armed: false, projectileId: null, armAge: 0 };
    m.pickups.push({ id: 55, type: 'homing', x: 360, y: 240, cellX: 4, cellY: 3, spawnFrame: 0, life: 500 });
    m.bullets.push({
      id: 777, owner: 'p1', kind: 'frag', x: 300, y: 200, vx: 1, vy: 0,
      age: 3, life: 200, bounces: 0, r: 4, wallR: 3, selfSafe: 20,
      countsTowardBmax: false, targetId: null, nextWaypoint: null,
    });

    // Direct cloneState check
    const raw = m.buildStateForTank(m.tanks[0]);
    const cloned = cloneState(raw);
    assert.notStrictEqual(cloned.env.powerups, raw.env.powerups);
    assert.notStrictEqual(cloned.env.powerups.pool, raw.env.powerups.pool);
    assert.notStrictEqual(cloned.you.weapon, raw.you.weapon);
    assert.notStrictEqual(cloned.pickups[0], raw.pickups[0]);
    assert.notStrictEqual(cloned.bullets[0], raw.bullets[0]);

    // Step frame 1: Malicious runs first, Observer runs second
    m.stepFrame();
    assert.equal(p2SawCleanState, true, 'Observer must see completely uncorrupted state');
    assert.equal(m.env.powerupsEnabled, true);
    assert.deepEqual(m.env.powerups.pool, ['laser', 'frag', 'homing', 'shotgun']);
    assert.equal(m.tanks[0].weapon?.type, 'laser');
    assert.equal(m.pickups[0]?.type, 'homing');
    assert.equal(m.bullets[0]?.kind, 'frag');
  });

  const failed = results.filter((r) => !r.pass);
  console.log(`\nSummary: ${results.length - failed.length}/${results.length} tests passed.`);
  if (failed.length > 0) {
    process.exitCode = 1;
  }
}

main().catch((err) => {
  console.error('[Test Runner Fatal]', err);
  process.exitCode = 1;
});
