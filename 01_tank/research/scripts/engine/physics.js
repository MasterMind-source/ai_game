/**
 * 1:1 Tank Trouble 60Hz Physics Engine, Round & Match Controller.
 * Pure ES Module — completely decoupled from rendering; Browser & Node.js identical.
 */

import { createPRNG, hashSeed } from './prng.js';
import {
  generateMaze,
  generateSpawnPoints,
  bfsMazeGrid,
  getMazeNextStepCell,
  DEFAULT_ARENA,
} from './maze.js';
import { normalizeAction } from './sandbox.js';

export const DEFAULT_ENV = Object.freeze({
  cell: 80,
  baseCell: 40,
  wide: true,
  tankR: 9,
  bspd: 3.4,
  vmax: 2.4,
  acc: 0.22,
  fric: 0.9,
  turn: 0.055,
  bmax: 5,
  fcool: 10,
  blife: 600,
  selfSafe: 20,
  aiEvery: 4,
});

export const VALID_POWERUP_TYPES = Object.freeze([
  'laser',
  'frag',
  'homing',
  'shotgun',
  'shield',
]);

export const DEFAULT_POWERUP_CONFIG = Object.freeze({
  enabled: false,                       // Default off: 100% Classic compatibility
  pool: Object.freeze(['laser', 'frag', 'homing', 'shotgun']), // Optionally add 'shield'
  pickupR: 11,                          // Pickup radius (tankR 9 + pickupR 11 = 20px)
  firstSpawnFrame: 180,                 // First spawn frame (3.0s)
  spawnInterval: 360,                   // Subsequent spawn interval (6.0s)
  maxOnField: 3,                        // Max simultaneous uncollected pickups
  pickupLife: 900,                      // Pickup ground lifetime (15.0s)
  // 1. Laser
  laserMaxBounces: 4,
  laserMaxRange: 900,
  laserHitDist: 11,                     // tankR(9) + 2
  laserVisualFrames: 14,
  // 2. Frag Bomb
  fragSpeed: 3.0,
  fragLife: 240,
  fragR: 4,
  fragDetonateMinAge: 8,                // Prevent 15Hz 4-frame hold from instant self-detonation
  shrapnelCount: 8,
  shrapnelSpeed: 4.6,
  shrapnelLife: 90,
  shrapnelR: 2.5,
  // 3. Homing Missile
  homingSpeed: 2.9,
  homingLife: 480,
  homingR: 3.5,
  homingArmAge: 36,                     // 0.6s straight flight before BFS homing & self-hit arm
  homingTurn: 0.085,                    // rad / physics frame
  homingRepathEvery: 4,                 // Re-run BFS every 4 physics frames
  // 4. Shotgun
  shotgunCount: 5,
  shotgunSpread: Object.freeze([-0.24, -0.12, 0, 0.12, 0.24]),
  shotgunSpeed: 4.2,
  shotgunInheritVel: 0.25,
  shotgunLife: 135,
  shotgunR: 2.5,
  shotgunSelfSafe: 16,
  shotgunCooldown: 16,
  // 5. Shield (optional)
  shieldDuration: 600,
  shieldBreakInvuln: 18,
});

export function createPowerupConfig(overrides = {}) {
  const src =
    typeof overrides === 'boolean'
      ? { enabled: overrides }
      : overrides && typeof overrides === 'object'
        ? overrides
        : {};

  let pool = DEFAULT_POWERUP_CONFIG.pool.slice();
  if (Array.isArray(src.pool)) {
    const filtered = [];
    for (const item of src.pool) {
      const key = String(item || '').trim().toLowerCase();
      if (VALID_POWERUP_TYPES.includes(key) && !filtered.includes(key)) {
        filtered.push(key);
      }
    }
    if (filtered.length > 0) {
      pool = filtered;
    }
  }

  const spread = Array.isArray(src.shotgunSpread) && src.shotgunSpread.length > 0
    ? src.shotgunSpread.map(Number)
    : DEFAULT_POWERUP_CONFIG.shotgunSpread.slice();

  return {
    ...DEFAULT_POWERUP_CONFIG,
    ...src,
    enabled: Boolean(src.enabled ?? DEFAULT_POWERUP_CONFIG.enabled),
    pool,
    shotgunSpread: spread,
    shotgunCount: spread.length,
  };
}

export const PHYSICS_CONSTANTS = Object.freeze({
  FPS: 60,
  WIDTH: DEFAULT_ARENA.width,      // 720
  HEIGHT: DEFAULT_ARENA.height,    // 480
  WALL_THICK: DEFAULT_ARENA.wallThick, // 4
  TANK_VISUAL_W: 22,
  TANK_VISUAL_H: 16,
  BARREL_LEN: 12,
  WALL_BOUNCE_RESTITUTION: -0.2,
  BULLET_INHERIT_VEL: 0.35,
  BULLET_SUBSTEPS: 3,
  BULLET_HIT_R: 3,                 // Visual & hit radius (tankR 9 + 3 = 12px hit threshold)
  BULLET_WALL_R: 2.5,              // Wall collision radius
  BULLET_HIT_DIST: 12,             // < 12px center-to-center counts as hit
  MAX_ROUND_FRAMES: 2700,          // 45 seconds @ 60Hz
  FIRST_TO: 8,
  SETTLE_FRAMES: 90,               // Brief post-kill window while bullets remain in flight
});

export const TANK_PALETTE = Object.freeze([
  '#2563eb', // Blue   (DeepSeek)
  '#9333ea', // Purple (Gemini)
  '#f97316', // Orange (Claude)
  '#10b981', // Green  (GPT)
  '#06b6d4', // Cyan   (GLM)
  '#ec4899', // Pink   (Kimi)
  '#eab308', // Amber  (Qwen)
  '#ef4444', // Red    (MiniMax)
  '#6366f1', // Indigo (Doubao 2.1 Pro)
  '#8b5cf6', // Violet (Doubao Evolving)
  '#0ea5e9', // Sky    (Doubao 2.1 Turbo)
  '#14b8a6', // Teal   (Doubao 2.1 Lite)
]);

export const BRAND_COLOR_RULES = Object.freeze([
  { id: 'deepseek', label: '蓝方', color: '#2563eb', tagColor: '#93c5fd', pattern: /deepseek|(?:^|[_\-\s])ds(?:$|[_\-\s\d])/i },
  { id: 'gemini',   label: '紫方', color: '#9333ea', tagColor: '#d8b4fe', pattern: /gemini/i },
  { id: 'claude',   label: '橙方', color: '#f97316', tagColor: '#fdba74', pattern: /claude/i },
  { id: 'gpt',      label: '绿方', color: '#10b981', tagColor: '#6ee7b7', pattern: /gpt|openai/i },
  { id: 'glm',      label: '青方', color: '#06b6d4', tagColor: '#67e8f9', pattern: /glm/i },
  { id: 'kimi',     label: '玫方', color: '#ec4899', tagColor: '#f9a8d4', pattern: /kimi/i },
  { id: 'qwen',     label: '金方', color: '#eab308', tagColor: '#fde047', pattern: /qwen/i },
  { id: 'minimax',  label: '红方', color: '#ef4444', tagColor: '#fca5a5', pattern: /minimax/i },
  { id: 'doubao_evo',   label: '紫靛', color: '#8b5cf6', tagColor: '#c4b5fd', pattern: /doubao_seed_evolving/i },
  { id: 'doubao_turbo', label: '天蓝', color: '#0ea5e9', tagColor: '#7dd3fc', pattern: /doubao_seed_2_1_turbo/i },
  { id: 'doubao_lite',  label: '碧方', color: '#14b8a6', tagColor: '#5eead4', pattern: /doubao_seed_2_1_lite/i },
  { id: 'doubao',       label: '靛方', color: '#6366f1', tagColor: '#a5b4fc', pattern: /doubao/i },
]);

export const COLOR_META = Object.freeze({
  '#2563eb': { label: '蓝方', tagColor: '#93c5fd' },
  '#9333ea': { label: '紫方', tagColor: '#d8b4fe' },
  '#f97316': { label: '橙方', tagColor: '#fdba74' },
  '#10b981': { label: '绿方', tagColor: '#6ee7b7' },
  '#06b6d4': { label: '青方', tagColor: '#67e8f9' },
  '#ec4899': { label: '玫方', tagColor: '#f9a8d4' },
  '#eab308': { label: '金方', tagColor: '#fde047' },
  '#ef4444': { label: '红方', tagColor: '#fca5a5' },
  '#e63946': { label: '红方', tagColor: '#fca5a5' },
  '#6366f1': { label: '靛方', tagColor: '#a5b4fc' },
  '#8b5cf6': { label: '紫靛', tagColor: '#c4b5fd' },
  '#0ea5e9': { label: '天蓝', tagColor: '#7dd3fc' },
  '#14b8a6': { label: '碧方', tagColor: '#5eead4' },
});

export function matchBrandColor(name) {
  const s = String(name || '');
  for (const rule of BRAND_COLOR_RULES) {
    if (rule.pattern.test(s)) return rule.color;
  }
  return null;
}

export function assignPlayerColors(players) {
  const used = new Set();
  const colors = new Array(players.length).fill(null);

  // Pass 1: explicit colors and matched brand colors (deduped for mirror matches)
  for (let i = 0; i < players.length; i++) {
    const explicit = players[i]?.color;
    if (explicit) {
      colors[i] = explicit;
      used.add(explicit.toLowerCase());
      continue;
    }
    const brand = matchBrandColor(players[i]?.name);
    if (brand && !used.has(brand.toLowerCase())) {
      colors[i] = brand;
      used.add(brand.toLowerCase());
    }
  }

  // Pass 2: assign remaining slots from palette without collisions
  for (let i = 0; i < players.length; i++) {
    if (colors[i]) continue;
    const preferred = TANK_PALETTE[i % TANK_PALETTE.length];
    if (!used.has(preferred.toLowerCase())) {
      colors[i] = preferred;
      used.add(preferred.toLowerCase());
    } else {
      const next = TANK_PALETTE.find((c) => !used.has(c.toLowerCase())) || preferred;
      colors[i] = next;
      used.add(next.toLowerCase());
    }
  }
  return colors;
}

export function createEnv(overrides = {}) {
  const baseCell = overrides.baseCell ?? DEFAULT_ENV.baseCell;
  const wide = Boolean(overrides.wide ?? DEFAULT_ENV.wide);
  const cell = overrides.cell ?? (wide ? baseCell * 2 : baseCell);
  return {
    ...DEFAULT_ENV,
    ...overrides,
    baseCell,
    wide,
    cell,
  };
}

export function wrapAngle(a) {
  let r = a;
  while (r > Math.PI) r -= Math.PI * 2;
  while (r <= -Math.PI) r += Math.PI * 2;
  return r;
}

function round2(v) {
  const r = Math.round(v * 100) / 100;
  return r === 0 ? 0 : r;
}

function round4(v) {
  const r = Math.round(v * 10000) / 10000;
  return r === 0 ? 0 : r;
}

/**
 * Ray vs expanded AABB slab intersection for t in [0, 1].
 * Returns { t, hitX, hitY } or null if no hit.
 */
function rayVsExpandedWall(ox, oy, dx, dy, wall, expand) {
  const minX = wall.x - expand;
  const maxX = wall.x + wall.w + expand;
  const minY = wall.y - expand;
  const maxY = wall.y + wall.h + expand;

  let txMin, txMax;
  if (Math.abs(dx) < 1e-12) {
    if (ox <= minX || ox >= maxX) return null;
    txMin = -Infinity;
    txMax = Infinity;
  } else {
    const t1 = (minX - ox) / dx;
    const t2 = (maxX - ox) / dx;
    txMin = t1 < t2 ? t1 : t2;
    txMax = t1 < t2 ? t2 : t1;
  }

  let tyMin, tyMax;
  if (Math.abs(dy) < 1e-12) {
    if (oy <= minY || oy >= maxY) return null;
    tyMin = -Infinity;
    tyMax = Infinity;
  } else {
    const t1 = (minY - oy) / dy;
    const t2 = (maxY - oy) / dy;
    tyMin = t1 < t2 ? t1 : t2;
    tyMax = t1 < t2 ? t2 : t1;
  }

  const tEnter = txMin > tyMin ? txMin : tyMin;
  const tExit = txMax < tyMax ? txMax : tyMax;

  if (tEnter > tExit || tExit <= 0 || tEnter < 0 || tEnter > 1) {
    return null;
  }

  const eps = 1e-7;
  const hitX = txMin >= tyMin - eps;
  const hitY = tyMin >= txMin - eps;
  return { t: tEnter, hitX, hitY };
}

function pointInsideExpandedWall(x, y, wall, expand) {
  return (
    x > wall.x - expand &&
    x < wall.x + wall.w + expand &&
    y > wall.y - expand &&
    y < wall.y + wall.h + expand
  );
}

function segmentClearOfWalls(x1, y1, x2, y2, walls, expand) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  for (let i = 0; i < walls.length; i++) {
    if (rayVsExpandedWall(x1, y1, dx, dy, walls[i], expand)) {
      return false;
    }
  }
  return true;
}

function clonePowerupPublicConfig(cfg) {
  return {
    enabled: cfg.enabled,
    pool: cfg.pool.slice(),
    pickupR: cfg.pickupR,
    firstSpawnFrame: cfg.firstSpawnFrame,
    spawnInterval: cfg.spawnInterval,
    maxOnField: cfg.maxOnField,
    pickupLife: cfg.pickupLife,
    laserMaxBounces: cfg.laserMaxBounces,
    laserMaxRange: cfg.laserMaxRange,
    laserHitDist: cfg.laserHitDist,
    laserVisualFrames: cfg.laserVisualFrames,
    fragSpeed: cfg.fragSpeed,
    fragLife: cfg.fragLife,
    fragR: cfg.fragR,
    fragDetonateMinAge: cfg.fragDetonateMinAge,
    shrapnelCount: cfg.shrapnelCount,
    shrapnelSpeed: cfg.shrapnelSpeed,
    shrapnelLife: cfg.shrapnelLife,
    shrapnelR: cfg.shrapnelR,
    homingSpeed: cfg.homingSpeed,
    homingLife: cfg.homingLife,
    homingR: cfg.homingR,
    homingArmAge: cfg.homingArmAge,
    homingTurn: cfg.homingTurn,
    homingRepathEvery: cfg.homingRepathEvery,
    shotgunCount: cfg.shotgunCount,
    shotgunSpread: cfg.shotgunSpread.slice(),
    shotgunSpeed: cfg.shotgunSpeed,
    shotgunInheritVel: cfg.shotgunInheritVel,
    shotgunLife: cfg.shotgunLife,
    shotgunR: cfg.shotgunR,
    shotgunSelfSafe: cfg.shotgunSelfSafe,
    shotgunCooldown: cfg.shotgunCooldown,
    shieldDuration: cfg.shieldDuration,
    shieldBreakInvuln: cfg.shieldBreakInvuln,
  };
}

/**
 * Compute safe bullet spawn position so hugging a wall retracts the muzzle cleanly.
 */
function computeSafeMuzzle(tank, walls, barrelLen, bulletWallR) {
  const dx = Math.cos(tank.angle) * barrelLen;
  const dy = Math.sin(tank.angle) * barrelLen;

  let bestT = 1;
  for (let i = 0; i < walls.length; i++) {
    const hit = rayVsExpandedWall(tank.x, tank.y, dx, dy, walls[i], bulletWallR);
    if (hit && hit.t < bestT) {
      bestT = hit.t;
    }
  }

  let mx, my;
  if (bestT < 1) {
    const safeDist = Math.max(0, bestT * barrelLen - 0.5);
    mx = tank.x + Math.cos(tank.angle) * safeDist;
    my = tank.y + Math.sin(tank.angle) * safeDist;
  } else {
    mx = tank.x + dx;
    my = tank.y + dy;
  }

  // Final safety check against corner overlap
  for (let i = 0; i < walls.length; i++) {
    if (pointInsideExpandedWall(mx, my, walls[i], bulletWallR)) {
      return { x: tank.x, y: tank.y };
    }
  }
  return { x: mx, y: my };
}

/**
 * Resolve tank vs walls using true Circle-vs-AABB closest-point collision (tankR = 9px).
 * Corners resolve smoothly along the radial normal instead of snagging on square AABB corners;
 * normal velocity rebounds lightly (* -0.2) while tangential velocity is preserved for wall sliding.
 */
function resolveTankWalls(tank, walls, width, height, wallThick, tankR) {
  const bounce = PHYSICS_CONSTANTS.WALL_BOUNCE_RESTITUTION;
  const rSq = tankR * tankR;

  for (let pass = 0; pass < 3; pass++) {
    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      const wx2 = w.x + w.w;
      const wy2 = w.y + w.h;

      // Closest point on wall AABB to tank center
      const cx = tank.x < w.x ? w.x : tank.x > wx2 ? wx2 : tank.x;
      const cy = tank.y < w.y ? w.y : tank.y > wy2 ? wy2 : tank.y;
      const dx = tank.x - cx;
      const dy = tank.y - cy;
      const distSq = dx * dx + dy * dy;

      if (distSq >= rSq) continue;

      let nx, ny, pen;
      if (distSq > 1e-10) {
        const dist = Math.sqrt(distSq);
        nx = dx / dist;
        ny = dy / dist;
        pen = tankR - dist;
      } else {
        // Fallback if tank center penetrated inside the wall rectangle
        const penL = tank.x - (w.x - tankR);
        const penR = wx2 + tankR - tank.x;
        const penT = tank.y - (w.y - tankR);
        const penB = wy2 + tankR - tank.y;
        const minPen = Math.min(penL, penR, penT, penB);
        if (minPen === penL) {
          nx = -1; ny = 0; pen = penL;
        } else if (minPen === penR) {
          nx = 1; ny = 0; pen = penR;
        } else if (minPen === penT) {
          nx = 0; ny = -1; pen = penT;
        } else {
          nx = 0; ny = 1; pen = penB;
        }
      }

      tank.x += nx * pen;
      tank.y += ny * pen;

      // Reflect only inward normal velocity component; keep tangential sliding intact
      const vn = tank.vx * nx + tank.vy * ny;
      if (vn < 0) {
        const impulse = (1 - bounce) * vn;
        tank.vx -= impulse * nx;
        tank.vy -= impulse * ny;
      }
    }
  }

  // Hard outer arena invariant
  const minX = wallThick + tankR;
  const maxX = width - wallThick - tankR;
  const minY = wallThick + tankR;
  const maxY = height - wallThick - tankR;
  if (tank.x < minX) {
    tank.x = minX;
    if (tank.vx < 0) tank.vx *= bounce;
  } else if (tank.x > maxX) {
    tank.x = maxX;
    if (tank.vx > 0) tank.vx *= bounce;
  }
  if (tank.y < minY) {
    tank.y = minY;
    if (tank.vy < 0) tank.vy *= bounce;
  } else if (tank.y > maxY) {
    tank.y = maxY;
    if (tank.vy > 0) tank.vy *= bounce;
  }
}

/**
 * Resolve pairwise circle overlap between alive tanks.
 */
function resolveTankTank(tanks, tankR) {
  const minDist = tankR * 2;
  for (let i = 0; i < tanks.length; i++) {
    const a = tanks[i];
    if (!a.alive) continue;
    for (let j = i + 1; j < tanks.length; j++) {
      const b = tanks[j];
      if (!b.alive) continue;
      let dx = b.x - a.x;
      let dy = b.y - a.y;
      let dist = Math.hypot(dx, dy);
      if (dist < minDist) {
        if (dist < 1e-6) {
          dx = 1;
          dy = 0;
          dist = 1;
        }
        const nx = dx / dist;
        const ny = dy / dist;
        const push = (minDist - dist) * 0.5;
        a.x -= nx * push;
        a.y -= ny * push;
        b.x += nx * push;
        b.y += ny * push;

        // Damp relative approaching normal velocity so tanks don't jitter
        const rvx = b.vx - a.vx;
        const rvy = b.vy - a.vy;
        const relNorm = rvx * nx + rvy * ny;
        if (relNorm < 0) {
          const impulse = relNorm * 0.5;
          a.vx += nx * impulse;
          a.vy += ny * impulse;
          b.vx -= nx * impulse;
          b.vy -= ny * impulse;
        }
      }
    }
  }
}

/**
 * Advance a bullet by one substep with specular wall reflection.
 */
function stepBulletSubstep(bullet, stepFrac, walls, bulletWallR) {
  let rem = stepFrac;

  for (let bounceIter = 0; bounceIter < 3 && rem > 1e-6; bounceIter++) {
    // Recovery if floating-point rounding left bullet marginally inside an expanded wall
    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      if (pointInsideExpandedWall(bullet.x, bullet.y, w, bulletWallR)) {
        const left = w.x - bulletWallR;
        const right = w.x + w.w + bulletWallR;
        const top = w.y - bulletWallR;
        const bottom = w.y + w.h + bulletWallR;
        const penL = bullet.x - left;
        const penR = right - bullet.x;
        const penT = bullet.y - top;
        const penB = bottom - bullet.y;
        const m = Math.min(penL, penR, penT, penB);
        if (m === penL) {
          bullet.x = left - 1e-4;
          if (bullet.vx > 0) bullet.vx = -bullet.vx;
        } else if (m === penR) {
          bullet.x = right + 1e-4;
          if (bullet.vx < 0) bullet.vx = -bullet.vx;
        } else if (m === penT) {
          bullet.y = top - 1e-4;
          if (bullet.vy > 0) bullet.vy = -bullet.vy;
        } else {
          bullet.y = bottom + 1e-4;
          if (bullet.vy < 0) bullet.vy = -bullet.vy;
        }
        bullet.bounces += 1;
      }
    }

    const dx = bullet.vx * rem;
    const dy = bullet.vy * rem;

    let earliest = null;
    for (let i = 0; i < walls.length; i++) {
      const hit = rayVsExpandedWall(bullet.x, bullet.y, dx, dy, walls[i], bulletWallR);
      if (hit && (!earliest || hit.t < earliest.t)) {
        earliest = hit;
      }
    }

    if (!earliest) {
      bullet.x += dx;
      bullet.y += dy;
      break;
    }

    const tMove = Math.max(0, earliest.t - 1e-4);
    bullet.x += dx * tMove;
    bullet.y += dy * tMove;

    if (earliest.hitX) bullet.vx = -bullet.vx;
    if (earliest.hitY) bullet.vy = -bullet.vy;
    bullet.bounces += 1;

    rem *= Math.max(0, 1 - earliest.t);
  }
}

/**
 * Core Tank Trouble Match & Round Engine.
 */
export class TankTroubleMatch {
  /**
   * @param {object} config
   * @param {Array<{id?:string, name:string, color?:string, sandbox:import('./sandbox.js').AISandbox}>} config.players
   * @param {object} [config.env]
   * @param {object|boolean} [config.powerups]
   * @param {number} [config.firstTo=8]
   * @param {number} [config.maxRoundFrames=2700]
   * @param {number} [config.settleFrames=90]
   * @param {number|string} [config.seed=1]
   * @param {number} [config.width=720]
   * @param {number} [config.height=480]
   */
  constructor(config) {
    if (!config || !Array.isArray(config.players) || config.players.length < 1) {
      throw new Error('TankTroubleMatch requires at least 1 player');
    }

    this.width = config.width ?? PHYSICS_CONSTANTS.WIDTH;
    this.height = config.height ?? PHYSICS_CONSTANTS.HEIGHT;
    this.wallThick = config.wallThick ?? PHYSICS_CONSTANTS.WALL_THICK;
    this.powerupsCfg = createPowerupConfig(config.powerups);
    this.env = createEnv(config.env);
    this.env.powerupsEnabled = Boolean(this.powerupsCfg.enabled);
    this.env.powerups = clonePowerupPublicConfig(this.powerupsCfg);

    this.endMode = config.endMode === 'fixed_rounds' ? 'fixed_rounds' : 'first_to';
    this.targetValue = Math.max(
      1,
      parseInt(config.targetValue ?? config.firstTo ?? PHYSICS_CONSTANTS.FIRST_TO, 10) ||
        PHYSICS_CONSTANTS.FIRST_TO
    );
    this.firstTo = this.targetValue;
    this.roundScoring = config.roundScoring === 'combat' ? 'combat' : 'survival';
    this.maxOvertimeRounds = Math.max(1, parseInt(config.maxOvertimeRounds ?? 5, 10) || 5);
    this.overtimeRounds = 0;
    this.isOvertime = false;
    this.maxRoundFrames = config.maxRoundFrames ?? PHYSICS_CONSTANTS.MAX_ROUND_FRAMES;
    this.settleFrames = config.settleFrames ?? PHYSICS_CONSTANTS.SETTLE_FRAMES;
    this.baseSeed = hashSeed(config.seed ?? 1);

    const resolvedColors = assignPlayerColors(config.players);
    this.players = config.players.map((p, idx) => ({
      id: p.id ?? `p${idx + 1}`,
      name: p.name ?? `Tank ${idx + 1}`,
      color: resolvedColors[idx],
      sandbox: p.sandbox,
      score: 0,
      stats: this._createEmptyPlayerStats(),
    }));

    this.round = 0;
    this.frame = 0;
    this.matchOver = false;
    this.matchWinnerId = null;
    this.roundOver = false;
    this.roundWinnerId = null;
    this.roundEndReason = null;
    this.settleCountdown = null;

    this.maze = null;
    this.tanks = [];
    this.bullets = [];
    this.nextBulletId = 1;
    this.pickups = [];
    this.nextPickupId = 1;
    this.laserBeams = [];
    this.nextLaserBeamId = 1;
    this.nextPickupSpawnFrame = this.powerupsCfg.firstSpawnFrame;
    this.powerupRng = null;

    this.roundEvents = [];
    this.roundHistory = [];
    this.currentRoundSeed = null;

    this.startNextRound();
  }

  _createEmptyPlayerStats() {
    return {
      roundsPlayed: 0,
      roundsWon: 0,
      roundsDrawn: 0,
      kills: 0,
      bankShotKills: 0,
      deaths: 0,
      suicides: 0,
      shotsFired: 0,
      hitsEnemy: 0,
      hitsSelf: 0,
      shotsExpired: 0,
      distanceMoved: 0,
      aliveFrames: 0,
      emptyAmmoFrames: 0,
      // Powerup telemetry
      pickupsCollected: 0,
      pickupsByType: { laser: 0, frag: 0, homing: 0, shotgun: 0, shield: 0 },
      weaponShotsByType: { laser: 0, frag: 0, homing: 0, shotgun: 0 },
      weaponKillsByType: { laser: 0, frag: 0, homing: 0, shotgun: 0 },
      weaponSuicidesByType: { laser: 0, frag: 0, homing: 0, shotgun: 0 },
      shieldBlocks: 0,
    };
  }

  /** Start a new round with a deterministic per-round maze and safe spawns */
  startNextRound() {
    if (this.matchOver) return;

    if (this.isOvertime) {
      this.overtimeRounds += 1;
    }
    this.round += 1;
    this.frame = 0;
    this.roundOver = false;
    this.roundWinnerId = null;
    this.roundEndReason = null;
    this.settleCountdown = null;
    this.bullets = [];
    this.nextBulletId = 1;
    this.pickups = [];
    this.nextPickupId = 1;
    this.laserBeams = [];
    this.nextLaserBeamId = 1;
    this.nextPickupSpawnFrame = this.powerupsCfg.firstSpawnFrame;
    this.roundEvents = [];

    this.currentRoundSeed = hashSeed(`${this.baseSeed}:round:${this.round}`);
    const roundRng = createPRNG(this.currentRoundSeed);

    this.maze = generateMaze({
      width: this.width,
      height: this.height,
      cell: this.env.cell,
      wallThick: this.wallThick,
      prng: roundRng,
    });

    const spawns = generateSpawnPoints(this.maze, this.players.length, roundRng);

    // Independent PRNG stream for powerups — never consumes roundRng
    this.powerupRng = createPRNG(hashSeed(`${this.currentRoundSeed}:powerups`));

    this.tanks = this.players.map((p, idx) => ({
      id: p.id,
      name: p.name,
      color: p.color,
      x: spawns[idx].x,
      y: spawns[idx].y,
      angle: spawns[idx].angle,
      vx: 0,
      vy: 0,
      alive: true,
      cooldown: 0,
      weapon: null,
      shield: 0,
      invulnFrames: 0,
      lastAction: normalizeAction(null),
      roundShots: 0,
      roundHitsEnemy: 0,
      roundSuicides: 0,
      roundDistance: 0,
    }));

    for (const p of this.players) {
      p.stats.roundsPlayed += 1;
      if (p.sandbox && typeof p.sandbox.onRoundStart === 'function') {
        p.sandbox.onRoundStart();
      }
    }

    this.roundEvents.push({
      type: 'round_start',
      round: this.round,
      frame: 0,
      seed: this.currentRoundSeed,
    });
  }

  /** Build raw state for a given tank (will be deep-cloned by sandbox) */
  buildStateForTank(tank) {
    let ownBulletCount = 0;
    const bulletsView = new Array(this.bullets.length);
    for (let i = 0; i < this.bullets.length; i++) {
      const b = this.bullets[i];
      if (b.owner === tank.id && b.countsTowardBmax) ownBulletCount += 1;
      bulletsView[i] = {
        id: b.id,
        owner: b.owner,
        kind: b.kind,
        x: round2(b.x),
        y: round2(b.y),
        vx: b.vx,
        vy: b.vy,
        age: b.age,
        life: b.life,
        r: b.r,
        targetId: b.targetId,
      };
    }

    return {
      frame: this.frame,
      round: this.round,
      firstTo: this.firstTo,
      arena: {
        width: this.width,
        height: this.height,
        cell: this.env.baseCell,
        walls: this.maze.walls,
      },
      env: this.env,
      you: {
        id: tank.id,
        x: round2(tank.x),
        y: round2(tank.y),
        angle: round4(tank.angle),
        vx: tank.vx,
        vy: tank.vy,
        alive: tank.alive,
        bullets: ownBulletCount,
        weapon: tank.weapon
          ? {
              type: tank.weapon.type,
              ammo: tank.weapon.ammo,
              armed: tank.weapon.armed,
              projectileId: tank.weapon.projectileId,
              armAge: tank.weapon.armAge,
            }
          : null,
        shield: tank.shield,
      },
      tanks: this.tanks.map((t) => ({
        id: t.id,
        name: t.name,
        x: round2(t.x),
        y: round2(t.y),
        angle: round4(t.angle),
        alive: t.alive,
        isYou: t.id === tank.id,
        weapon: t.weapon
          ? {
              type: t.weapon.type,
              ammo: t.weapon.ammo,
              armed: t.weapon.armed,
            }
          : null,
        shield: t.shield,
      })),
      bullets: bulletsView,
      pickups: this.pickups.map((p) => ({
        id: p.id,
        type: p.type,
        x: round2(p.x),
        y: round2(p.y),
        life: p.life,
      })),
    };
  }

  _getPlayerById(id) {
    return this.players.find((p) => p.id === id);
  }

  _getTankById(id) {
    return this.tanks.find((t) => t.id === id);
  }

  /** Stage 3.5: Update pickups lifetime, deterministic spawn, and tank collection */
  _updatePickups(frameEvents) {
    const cfg = this.powerupsCfg;

    // 1. Decay existing pickups
    if (this.pickups.length > 0) {
      const kept = [];
      for (let i = 0; i < this.pickups.length; i++) {
        const p = this.pickups[i];
        p.life -= 1;
        if (p.life > 0) kept.push(p);
      }
      this.pickups = kept;
    }

    // 2. Scheduled spawn
    if (this.frame >= this.nextPickupSpawnFrame) {
      this.nextPickupSpawnFrame += cfg.spawnInterval;
      if (this.pickups.length < cfg.maxOnField && cfg.pool.length > 0) {
        this._spawnPickup(frameEvents);
      }
    }

    // 3. Collection check
    if (this.pickups.length === 0) return;
    const pickupDist = this.env.tankR + cfg.pickupR;
    const pickupDistSq = pickupDist * pickupDist;
    const collectedIds = new Set();

    for (let t = 0; t < this.tanks.length; t++) {
      const tank = this.tanks[t];
      if (!tank.alive) continue;
      const player = this.players[t];

      for (let i = 0; i < this.pickups.length; i++) {
        const p = this.pickups[i];
        if (collectedIds.has(p.id)) continue;

        const dx = p.x - tank.x;
        const dy = p.y - tank.y;
        if (dx * dx + dy * dy >= pickupDistSq) continue;

        if (p.type === 'shield') {
          if (tank.shield > 0) continue; // Already shielded
          tank.shield = cfg.shieldDuration;
        } else {
          if (tank.weapon !== null) continue; // Single active weapon slot mutex
          tank.weapon = {
            type: p.type,
            ammo: 1,
            armed: false,
            projectileId: null,
            armAge: 0,
          };
        }

        collectedIds.add(p.id);
        player.stats.pickupsCollected += 1;
        if (player.stats.pickupsByType[p.type] !== undefined) {
          player.stats.pickupsByType[p.type] += 1;
        }

        const ev = {
          type: 'pickup_collect',
          frame: this.frame,
          playerId: tank.id,
          playerName: tank.name,
          pickupId: p.id,
          pickupType: p.type,
          x: p.x,
          y: p.y,
        };
        frameEvents.push(ev);
        this.roundEvents.push(ev);
      }
    }

    if (collectedIds.size > 0) {
      this.pickups = this.pickups.filter((p) => !collectedIds.has(p.id));
    }
  }

  _spawnPickup(frameEvents) {
    const cfg = this.powerupsCfg;
    const { cols, rows, cell } = this.maze;
    const minTankDist = 1.2 * this.env.cell;
    const minPickupDist = 1.0 * this.env.cell;
    const aliveTanks = this.tanks.filter((t) => t.alive);

    const strictCandidates = [];
    const fallbackCandidates = [];

    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        const x = (c + 0.5) * cell;
        const y = (r + 0.5) * cell;

        let samePickupCell = false;
        let farFromPickups = true;
        for (let i = 0; i < this.pickups.length; i++) {
          const pk = this.pickups[i];
          if (pk.cellX === c && pk.cellY === r) samePickupCell = true;
          if (Math.hypot(x - pk.x, y - pk.y) < minPickupDist) {
            farFromPickups = false;
          }
        }
        if (samePickupCell) continue;

        let minD = Infinity;
        for (let i = 0; i < aliveTanks.length; i++) {
          const d = Math.hypot(x - aliveTanks[i].x, y - aliveTanks[i].y);
          if (d < minD) minD = d;
        }

        const cand = { cellX: c, cellY: r, x, y, minTankDist: minD };
        fallbackCandidates.push(cand);
        if (farFromPickups && minD >= minTankDist) {
          strictCandidates.push(cand);
        }
      }
    }

    let chosen = null;
    if (strictCandidates.length > 0) {
      chosen = this.powerupRng.pick(strictCandidates);
    } else if (fallbackCandidates.length > 0) {
      fallbackCandidates.sort((a, b) => b.minTankDist - a.minTankDist);
      const topK = fallbackCandidates.slice(0, Math.min(4, fallbackCandidates.length));
      chosen = this.powerupRng.pick(topK);
    }

    if (!chosen) return null;

    const type = this.powerupRng.pick(cfg.pool);
    const pickup = {
      id: this.nextPickupId++,
      type,
      x: chosen.x,
      y: chosen.y,
      cellX: chosen.cellX,
      cellY: chosen.cellY,
      spawnFrame: this.frame,
      life: cfg.pickupLife,
    };
    this.pickups.push(pickup);

    const ev = {
      type: 'pickup_spawn',
      frame: this.frame,
      pickupId: pickup.id,
      pickupType: pickup.type,
      x: pickup.x,
      y: pickup.y,
      cellX: pickup.cellX,
      cellY: pickup.cellY,
    };
    frameEvents.push(ev);
    this.roundEvents.push(ev);
    return pickup;
  }

  /** Unified hit resolution supporting shield & break invulnerability */
  _applyHit(tank, tankIdx, hitInfo, frameEvents) {
    if (!tank.alive) {
      return { killed: false, blocked: false, invuln: false };
    }

    if (tank.invulnFrames > 0) {
      return { killed: false, blocked: true, invuln: true };
    }

    if (tank.shield > 0) {
      tank.shield = 0;
      tank.invulnFrames = this.powerupsCfg.shieldBreakInvuln;
      this.players[tankIdx].stats.shieldBlocks += 1;
      const blockEv = {
        type: 'shield_block',
        frame: this.frame,
        victimId: tank.id,
        victimName: tank.name,
        attackerId: hitInfo.owner,
        weaponKind: hitInfo.kind,
        x: tank.x,
        y: tank.y,
      };
      frameEvents.push(blockEv);
      this.roundEvents.push(blockEv);
      return { killed: false, blocked: true, invuln: false };
    }

    tank.alive = false;

    const isSuicide = hitInfo.owner === tank.id;
    const victimPlayer = this.players[tankIdx];
    const killerPlayer = this._getPlayerById(hitInfo.owner);
    victimPlayer.stats.deaths += 1;

    const statWeaponKey = hitInfo.kind === 'shrapnel' ? 'frag' : hitInfo.kind;
    const isSpecialWeapon =
      statWeaponKey === 'laser' ||
      statWeaponKey === 'frag' ||
      statWeaponKey === 'homing' ||
      statWeaponKey === 'shotgun';

    if (isSuicide) {
      victimPlayer.stats.suicides += 1;
      victimPlayer.stats.hitsSelf += 1;
      tank.roundSuicides += 1;
      if (isSpecialWeapon) {
        victimPlayer.stats.weaponSuicidesByType[statWeaponKey] += 1;
      }
      if (this.roundScoring === 'combat') {
        victimPlayer.score = Math.max(0, victimPlayer.score - 1);
      }
    } else if (killerPlayer) {
      killerPlayer.stats.kills += 1;
      killerPlayer.stats.hitsEnemy += 1;
      if (hitInfo.bounces > 0) killerPlayer.stats.bankShotKills += 1;
      if (isSpecialWeapon) {
        killerPlayer.stats.weaponKillsByType[statWeaponKey] += 1;
      }
      if (this.roundScoring === 'combat') {
        killerPlayer.score += 1;
      }
      const killerTank = this._getTankById(hitInfo.owner);
      if (killerTank) killerTank.roundHitsEnemy += 1;
    }

    const killEv = {
      type: isSuicide ? 'suicide' : 'kill',
      frame: this.frame,
      killerId: hitInfo.owner,
      killerName: killerPlayer ? killerPlayer.name : hitInfo.owner,
      victimId: tank.id,
      victimName: tank.name,
      x: tank.x,
      y: tank.y,
      bounces: hitInfo.bounces,
      bulletAge: hitInfo.age,
      weaponKind: hitInfo.kind,
      isSuicide,
    };
    frameEvents.push(killEv);
    this.roundEvents.push(killEv);

    return { killed: true, blocked: false, invuln: false };
  }

  /** Stage 4: Special weapon dispatch */
  _fireSpecialWeapon(tank, playerIdx, frameEvents) {
    const cfg = this.powerupsCfg;
    const type = tank.weapon.type;
    const player = this.players[playerIdx];

    if (type === 'laser') {
      this._resolveLaserShot(tank, playerIdx, frameEvents);
      return;
    }

    if (type === 'frag') {
      const wallR = 3.0;
      const muzzle = computeSafeMuzzle(
        tank,
        this.maze.walls,
        PHYSICS_CONSTANTS.BARREL_LEN,
        wallR
      );
      const bvx =
        Math.cos(tank.angle) * cfg.fragSpeed +
        tank.vx * PHYSICS_CONSTANTS.BULLET_INHERIT_VEL;
      const bvy =
        Math.sin(tank.angle) * cfg.fragSpeed +
        tank.vy * PHYSICS_CONSTANTS.BULLET_INHERIT_VEL;

      const fragBullet = {
        id: this.nextBulletId++,
        owner: tank.id,
        kind: 'frag',
        x: muzzle.x,
        y: muzzle.y,
        vx: bvx,
        vy: bvy,
        age: 0,
        life: cfg.fragLife,
        bounces: 0,
        r: cfg.fragR,
        wallR,
        selfSafe: this.env.selfSafe,
        countsTowardBmax: false,
        targetId: null,
        nextWaypoint: null,
      };
      this.bullets.push(fragBullet);

      tank.weapon.armed = true;
      tank.weapon.projectileId = fragBullet.id;
      tank.weapon.armAge = 0;
      tank.cooldown = this.env.fcool;
      tank.roundShots += 1;
      player.stats.shotsFired += 1;
      player.stats.weaponShotsByType.frag += 1;

      frameEvents.push({
        type: 'fire',
        frame: this.frame,
        ownerId: tank.id,
        weaponKind: 'frag',
        x: muzzle.x,
        y: muzzle.y,
      });
      return;
    }

    if (type === 'homing') {
      const wallR = PHYSICS_CONSTANTS.BULLET_WALL_R;
      const muzzle = computeSafeMuzzle(
        tank,
        this.maze.walls,
        PHYSICS_CONSTANTS.BARREL_LEN,
        wallR
      );
      // Homing missile does NOT inherit tank velocity
      const bvx = Math.cos(tank.angle) * cfg.homingSpeed;
      const bvy = Math.sin(tank.angle) * cfg.homingSpeed;

      this.bullets.push({
        id: this.nextBulletId++,
        owner: tank.id,
        kind: 'homing',
        x: muzzle.x,
        y: muzzle.y,
        vx: bvx,
        vy: bvy,
        age: 0,
        life: cfg.homingLife,
        bounces: 0,
        r: cfg.homingR,
        wallR,
        selfSafe: cfg.homingArmAge,
        countsTowardBmax: false,
        targetId: null,
        nextWaypoint: null,
        _wasLocked: false,
      });

      tank.weapon = null;
      tank.cooldown = this.env.fcool;
      tank.roundShots += 1;
      player.stats.shotsFired += 1;
      player.stats.weaponShotsByType.homing += 1;

      frameEvents.push({
        type: 'fire',
        frame: this.frame,
        ownerId: tank.id,
        weaponKind: 'homing',
        x: muzzle.x,
        y: muzzle.y,
      });
      return;
    }

    if (type === 'shotgun') {
      const wallR = 2.0;
      const muzzle = computeSafeMuzzle(
        tank,
        this.maze.walls,
        PHYSICS_CONSTANTS.BARREL_LEN,
        wallR
      );

      for (let k = 0; k < cfg.shotgunSpread.length; k++) {
        const ang = tank.angle + cfg.shotgunSpread[k];
        const bvx =
          Math.cos(ang) * cfg.shotgunSpeed +
          tank.vx * cfg.shotgunInheritVel;
        const bvy =
          Math.sin(ang) * cfg.shotgunSpeed +
          tank.vy * cfg.shotgunInheritVel;

        this.bullets.push({
          id: this.nextBulletId++,
          owner: tank.id,
          kind: 'shotgun',
          x: muzzle.x,
          y: muzzle.y,
          vx: bvx,
          vy: bvy,
          age: 0,
          life: cfg.shotgunLife,
          bounces: 0,
          r: cfg.shotgunR,
          wallR,
          selfSafe: cfg.shotgunSelfSafe,
          countsTowardBmax: false,
          targetId: null,
          nextWaypoint: null,
        });
      }

      tank.weapon = null;
      tank.cooldown = cfg.shotgunCooldown;
      tank.roundShots += 1;
      player.stats.shotsFired += 1;
      player.stats.weaponShotsByType.shotgun += 1;

      frameEvents.push({
        type: 'fire',
        frame: this.frame,
        ownerId: tank.id,
        weaponKind: 'shotgun',
        pellets: cfg.shotgunSpread.length,
        x: muzzle.x,
        y: muzzle.y,
      });
    }
  }

  /** Instantaneous reflected laser beam resolution */
  _resolveLaserShot(tank, playerIdx, frameEvents) {
    const cfg = this.powerupsCfg;
    const player = this.players[playerIdx];
    const muzzle = computeSafeMuzzle(
      tank,
      this.maze.walls,
      PHYSICS_CONSTANTS.BARREL_LEN,
      1.5
    );

    let ox = muzzle.x;
    let oy = muzzle.y;
    let dirX = Math.cos(tank.angle);
    let dirY = Math.sin(tank.angle);
    let remDist = cfg.laserMaxRange;
    let bounces = 0;

    const points = [{ x: ox, y: oy }];
    const walls = this.maze.walls;
    const hitDistSq = cfg.laserHitDist * cfg.laserHitDist;

    for (let segIdx = 0; segIdx <= cfg.laserMaxBounces && remDist > 1e-3; segIdx++) {
      const dx = dirX * remDist;
      const dy = dirY * remDist;

      let wallHit = null;
      for (let i = 0; i < walls.length; i++) {
        const hit = rayVsExpandedWall(ox, oy, dx, dy, walls[i], 1.0);
        if (hit && (!wallHit || hit.t < wallHit.t)) {
          wallHit = hit;
        }
      }

      const tWall = wallHit ? wallHit.t : 1;
      const segLen = remDist * tWall;
      const ex = ox + dx * tWall;
      const ey = oy + dy * tWall;

      // Closest-point-on-segment check against all alive tanks
      const svx = ex - ox;
      const svy = ey - oy;
      const segLenSq = svx * svx + svy * svy;

      let minHitS = Infinity;
      const hitCandidates = [];

      for (let t = 0; t < this.tanks.length; t++) {
        const target = this.tanks[t];
        if (!target.alive) continue;
        // Segment 0 ignores shooter; reflected segments (segIdx >= 1) can self-kill
        if (segIdx === 0 && target.id === tank.id) continue;

        let u = 0;
        if (segLenSq > 1e-12) {
          u = ((target.x - ox) * svx + (target.y - oy) * svy) / segLenSq;
          if (u < 0) u = 0;
          else if (u > 1) u = 1;
        }
        const cx = ox + u * svx;
        const cy = oy + u * svy;
        const ddx = target.x - cx;
        const ddy = target.y - cy;

        if (ddx * ddx + ddy * ddy < hitDistSq) {
          const hitS = u * segLen;
          hitCandidates.push({ tank: target, tankIdx: t, hitS, cx, cy });
          if (hitS < minHitS) minHitS = hitS;
        }
      }

      if (hitCandidates.length > 0) {
        const stopX = ox + dirX * minHitS;
        const stopY = oy + dirY * minHitS;
        points.push({ x: stopX, y: stopY });

        // Terminate beam at the nearest hit target (allow simultaneous hits at identical distance)
        for (let k = 0; k < hitCandidates.length; k++) {
          const hc = hitCandidates[k];
          if (hc.hitS <= minHitS + 1e-3) {
            this._applyHit(
              hc.tank,
              hc.tankIdx,
              {
                owner: tank.id,
                kind: 'laser',
                bounces: segIdx,
                age: 0,
              },
              frameEvents
            );
          }
        }
        break;
      }

      points.push({ x: ex, y: ey });
      remDist -= segLen;

      if (!wallHit || segIdx === cfg.laserMaxBounces) {
        break;
      }

      let nx = 0;
      let ny = 0;
      if (wallHit.hitX) {
        nx = dirX > 0 ? -1 : 1;
        dirX = -dirX;
      }
      if (wallHit.hitY) {
        ny = dirY > 0 ? -1 : 1;
        dirY = -dirY;
      }
      bounces += 1;

      const tBack = Math.max(0, tWall - 1e-4);
      ox = ox + dx * tBack + nx * 0.2;
      oy = oy + dy * tBack + ny * 0.2;

      // Safety guard against degenerate corner entrapment
      let trapped = false;
      for (let i = 0; i < walls.length; i++) {
        if (pointInsideExpandedWall(ox, oy, walls[i], 1.0)) {
          trapped = true;
          break;
        }
      }
      if (trapped) break;
    }

    const beam = {
      id: this.nextLaserBeamId++,
      owner: tank.id,
      color: tank.color,
      points,
      ttl: cfg.laserVisualFrames,
      maxTtl: cfg.laserVisualFrames,
    };
    this.laserBeams.push(beam);

    const beamEv = {
      type: 'laser_beam',
      frame: this.frame,
      beamId: beam.id,
      ownerId: tank.id,
      color: tank.color,
      bounces,
      points: points.map((pt) => ({ x: pt.x, y: pt.y })),
    };
    frameEvents.push(beamEv);
    this.roundEvents.push(beamEv);

    tank.weapon = null;
    tank.cooldown = this.env.fcool;
    tank.roundShots += 1;
    player.stats.shotsFired += 1;
    player.stats.weaponShotsByType.laser += 1;
  }

  /** Detonate a Frag Bomb into radial shrapnel and clear owner's armed slot */
  _detonateFrag(fragBullet, frameEvents, targetList = this.bullets) {
    if (fragBullet._detonated) return;
    fragBullet._detonated = true;

    const cfg = this.powerupsCfg;

    // Clear owner's weapon slot regardless of alive state
    const ownerTank = this._getTankById(fragBullet.owner);
    if (ownerTank && ownerTank.weapon && ownerTank.weapon.projectileId === fragBullet.id) {
      ownerTank.weapon = null;
    }

    const baseAngle = Math.atan2(fragBullet.vy, fragBullet.vx);
    const count = cfg.shrapnelCount;
    const stepAngle = (Math.PI * 2) / count;

    for (let i = 0; i < count; i++) {
      const ang = baseAngle + i * stepAngle;
      targetList.push({
        id: this.nextBulletId++,
        owner: fragBullet.owner,
        kind: 'shrapnel',
        x: fragBullet.x,
        y: fragBullet.y,
        vx: Math.cos(ang) * cfg.shrapnelSpeed,
        vy: Math.sin(ang) * cfg.shrapnelSpeed,
        age: 0,
        life: cfg.shrapnelLife,
        bounces: 0,
        r: cfg.shrapnelR,
        wallR: 2.0,
        selfSafe: 0, // Shrapnel is lethal to everyone including shooter from frame 0
        countsTowardBmax: false,
        targetId: null,
        nextWaypoint: null,
      });
    }

    const expEv = {
      type: 'frag_explode',
      frame: this.frame,
      ownerId: fragBullet.owner,
      bulletId: fragBullet.id,
      x: fragBullet.x,
      y: fragBullet.y,
      shrapnelCount: count,
    };
    frameEvents.push(expEv);
    this.roundEvents.push(expEv);
  }

  /** Update homing missile BFS target selection and smooth steering */
  _updateHomingMissile(b, frameEvents) {
    const cfg = this.powerupsCfg;
    if (b.age < cfg.homingArmAge) return;

    const currentTarget = b.targetId ? this._getTankById(b.targetId) : null;
    const needRepath =
      b.age === cfg.homingArmAge ||
      (b.age - cfg.homingArmAge) % cfg.homingRepathEvery === 0 ||
      !currentTarget ||
      !currentTarget.alive;

    if (needRepath) {
      const { cols, rows, cell } = this.maze;
      const mc = Math.max(0, Math.min(cols - 1, Math.floor(b.x / cell)));
      const mr = Math.max(0, Math.min(rows - 1, Math.floor(b.y / cell)));
      const bfs = bfsMazeGrid(this.maze, mc, mr);

      let bestTank = null;
      let bestSteps = Infinity;
      let bestEuclid = Infinity;
      let bestTc = mc;
      let bestTr = mr;

      // Candidate pool includes ALL alive tanks (including shooter!)
      for (let t = 0; t < this.tanks.length; t++) {
        const tank = this.tanks[t];
        if (!tank.alive) continue;
        const tc = Math.max(0, Math.min(cols - 1, Math.floor(tank.x / cell)));
        const tr = Math.max(0, Math.min(rows - 1, Math.floor(tank.y / cell)));
        const steps = bfs.dist[tr * cols + tc];
        if (steps < 0) continue;
        const euclid = Math.hypot(tank.x - b.x, tank.y - b.y);
        if (
          steps < bestSteps ||
          (steps === bestSteps && euclid < bestEuclid)
        ) {
          bestSteps = steps;
          bestEuclid = euclid;
          bestTank = tank;
          bestTc = tc;
          bestTr = tr;
        }
      }

      if (bestTank) {
        b.targetId = bestTank.id;
        if (!b._wasLocked) {
          b._wasLocked = true;
          const lockEv = {
            type: 'homing_lock',
            frame: this.frame,
            bulletId: b.id,
            ownerId: b.owner,
            targetId: bestTank.id,
            x: b.x,
            y: b.y,
          };
          frameEvents.push(lockEv);
          this.roundEvents.push(lockEv);
        }

        if (
          (bestTc === mc && bestTr === mr) ||
          segmentClearOfWalls(b.x, b.y, bestTank.x, bestTank.y, this.maze.walls, b.wallR)
        ) {
          b.nextWaypoint = { x: bestTank.x, y: bestTank.y, direct: true };
        } else {
          const nextCell = getMazeNextStepCell(bfs, bestTc, bestTr);
          if (nextCell) {
            b.nextWaypoint = {
              x: (nextCell.col + 0.5) * cell,
              y: (nextCell.row + 0.5) * cell,
              direct: false,
            };
          } else {
            b.nextWaypoint = { x: bestTank.x, y: bestTank.y, direct: true };
          }
        }
      } else {
        b.targetId = null;
        b.nextWaypoint = null;
      }
    } else if (b.nextWaypoint && b.nextWaypoint.direct && currentTarget && currentTarget.alive) {
      b.nextWaypoint.x = currentTarget.x;
      b.nextWaypoint.y = currentTarget.y;
    }

    if (b.nextWaypoint) {
      const desired = Math.atan2(b.nextWaypoint.y - b.y, b.nextWaypoint.x - b.x);
      const cur = Math.atan2(b.vy, b.vx);
      const diff = wrapAngle(desired - cur);
      const step = Math.max(-cfg.homingTurn, Math.min(cfg.homingTurn, diff));
      const newAng = cur + step;
      b.vx = Math.cos(newAng) * cfg.homingSpeed;
      b.vy = Math.sin(newAng) * cfg.homingSpeed;
    }
  }

  /**
   * Advance the simulation by exactly ONE 60Hz physics frame.
   * Returns newly emitted events during this frame.
   */
  stepFrame() {
    if (this.matchOver || this.roundOver) {
      return [];
    }

    const frameEvents = [];
    this.frame += 1;

    // 1. AI Decisions at 15Hz: frames 1, 5, 9, ... -> (frame - 1) % aiEvery === 0
    if ((this.frame - 1) % this.env.aiEvery === 0) {
      for (let i = 0; i < this.tanks.length; i++) {
        const tank = this.tanks[i];
        if (!tank.alive) continue;
        if (tank.weapon && tank.weapon.type === 'frag' && tank.weapon.armed) {
          const fb = this.bullets.find((b) => b.id === tank.weapon.projectileId);
          if (fb) tank.weapon.armAge = fb.age;
          else tank.weapon = null;
        }
        const player = this.players[i];
        const rawState = this.buildStateForTank(tank);
        const decision = player.sandbox.decide(rawState);
        tank.lastAction = decision.action;

        if (decision.timedOut || decision.errored) {
          const ev = {
            type: decision.timedOut ? 'ai_timeout' : 'ai_error',
            frame: this.frame,
            playerId: player.id,
            playerName: player.name,
            elapsedMs: decision.elapsedMs,
            error: decision.error,
            tripped: decision.tripped,
          };
          frameEvents.push(ev);
          this.roundEvents.push(ev);
        }
      }
    }

    // 2. Tank Kinematics (turn, accelerate along heading, friction, vmax clamp, integrate)
    const { acc, fric, vmax, turn, tankR } = this.env;
    for (let i = 0; i < this.tanks.length; i++) {
      const tank = this.tanks[i];
      if (!tank.alive) continue;

      if (tank.shield > 0) tank.shield -= 1;
      if (tank.invulnFrames > 0) tank.invulnFrames -= 1;

      const act = tank.lastAction;
      if (act.left) tank.angle = wrapAngle(tank.angle - turn);
      if (act.right) tank.angle = wrapAngle(tank.angle + turn);

      const thrust = (act.forward ? 1 : 0) - (act.backward ? 1 : 0);
      if (thrust !== 0) {
        tank.vx += Math.cos(tank.angle) * acc * thrust;
        tank.vy += Math.sin(tank.angle) * acc * thrust;
      }

      tank.vx *= fric;
      tank.vy *= fric;

      const spd = Math.hypot(tank.vx, tank.vy);
      if (spd > vmax) {
        const s = vmax / spd;
        tank.vx *= s;
        tank.vy *= s;
      }

      const prevX = tank.x;
      const prevY = tank.y;
      tank.x += tank.vx;
      tank.y += tank.vy;

      resolveTankWalls(
        tank,
        this.maze.walls,
        this.width,
        this.height,
        this.wallThick,
        tankR
      );

      const moved = Math.hypot(tank.x - prevX, tank.y - prevY);
      tank.roundDistance += moved;
      this.players[i].stats.distanceMoved += moved;
    }

    // 3. Tank-Tank separation + wall safety re-check
    resolveTankTank(this.tanks, tankR);
    for (let i = 0; i < this.tanks.length; i++) {
      if (this.tanks[i].alive) {
        resolveTankWalls(
          this.tanks[i],
          this.maze.walls,
          this.width,
          this.height,
          this.wallThick,
          tankR
        );
      }
    }

    // 3.5 Powerups lifecycle, scheduled spawn, pickup collection & prior laser beam decay
    if (this.laserBeams.length > 0) {
      const keptBeams = [];
      for (let i = 0; i < this.laserBeams.length; i++) {
        const beam = this.laserBeams[i];
        beam.ttl -= 1;
        if (beam.ttl > 0) keptBeams.push(beam);
      }
      this.laserBeams = keptBeams;
    }
    if (this.powerupsCfg.enabled) {
      this._updatePickups(frameEvents);
    }

    // 4. Firing & Cooldowns + Special Weapon Dispatch + Empty-Ammo Frame Telemetry
    for (let i = 0; i < this.tanks.length; i++) {
      const tank = this.tanks[i];
      if (tank.cooldown > 0) tank.cooldown -= 1;
      if (!tank.alive) continue;

      let activeCount = 0;
      for (let b = 0; b < this.bullets.length; b++) {
        const bullet = this.bullets[b];
        if (bullet.owner === tank.id && bullet.countsTowardBmax) activeCount += 1;
      }

      this.players[i].stats.aliveFrames += 1;

      // Special weapon handling
      if (tank.weapon) {
        if (tank.weapon.type === 'frag' && tank.weapon.armed) {
          const fragIdx = this.bullets.findIndex((b) => b.id === tank.weapon.projectileId);
          if (fragIdx === -1) {
            tank.weapon = null;
          } else {
            const fragBullet = this.bullets[fragIdx];
            tank.weapon.armAge = fragBullet.age;
            if (
              tank.lastAction.fire &&
              fragBullet.age >= this.powerupsCfg.fragDetonateMinAge
            ) {
              this.bullets.splice(fragIdx, 1);
              this._detonateFrag(fragBullet, frameEvents, this.bullets);
            }
            continue; // Armed frag suppresses normal firing
          }
        }

        if (tank.weapon) {
          if (!tank.lastAction.fire || tank.cooldown > 0) continue;
          this._fireSpecialWeapon(tank, i, frameEvents);
          continue;
        }
      }

      if (activeCount >= this.env.bmax) {
        this.players[i].stats.emptyAmmoFrames += 1;
        continue;
      }

      if (!tank.lastAction.fire || tank.cooldown > 0) continue;

      const muzzle = computeSafeMuzzle(
        tank,
        this.maze.walls,
        PHYSICS_CONSTANTS.BARREL_LEN,
        PHYSICS_CONSTANTS.BULLET_WALL_R
      );

      const bvx =
        Math.cos(tank.angle) * this.env.bspd +
        tank.vx * PHYSICS_CONSTANTS.BULLET_INHERIT_VEL;
      const bvy =
        Math.sin(tank.angle) * this.env.bspd +
        tank.vy * PHYSICS_CONSTANTS.BULLET_INHERIT_VEL;

      this.bullets.push({
        id: this.nextBulletId++,
        owner: tank.id,
        kind: 'normal',
        x: muzzle.x,
        y: muzzle.y,
        vx: bvx,
        vy: bvy,
        age: 0,
        life: this.env.blife,
        bounces: 0,
        r: PHYSICS_CONSTANTS.BULLET_HIT_R,
        wallR: PHYSICS_CONSTANTS.BULLET_WALL_R,
        selfSafe: this.env.selfSafe,
        countsTowardBmax: true,
        targetId: null,
        nextWaypoint: null,
      });

      tank.cooldown = this.env.fcool;
      tank.roundShots += 1;
      this.players[i].stats.shotsFired += 1;
      frameEvents.push({
        type: 'fire',
        frame: this.frame,
        ownerId: tank.id,
        weaponKind: 'normal',
        x: muzzle.x,
        y: muzzle.y,
      });
    }

    // 5. Bullet Advancement (homing steer + 3 substeps + wall reflection + hit/shield/frag)
    const substeps = PHYSICS_CONSTANTS.BULLET_SUBSTEPS;
    const stepFrac = 1 / substeps;

    const survivingBullets = [];
    const spawnedBullets = [];

    for (let i = 0; i < this.bullets.length; i++) {
      const b = this.bullets[i];
      if (b.kind === 'homing') {
        this._updateHomingMissile(b, frameEvents);
      }

      let removed = false;
      const bouncesBefore = b.bounces;
      const hitDist = this.env.tankR + b.r;
      const hitDistSq = hitDist * hitDist;

      for (let s = 0; s < substeps; s++) {
        stepBulletSubstep(b, stepFrac, this.maze.walls, b.wallR);

        // Hit detection against all alive tanks
        for (let t = 0; t < this.tanks.length; t++) {
          const tank = this.tanks[t];
          if (!tank.alive) continue;
          if (tank.id === b.owner && b.age < b.selfSafe) continue;

          const dx = b.x - tank.x;
          const dy = b.y - tank.y;
          if (dx * dx + dy * dy < hitDistSq) {
            this._applyHit(tank, t, b, frameEvents);
            removed = true;
            if (b.kind === 'frag') {
              this._detonateFrag(b, frameEvents, spawnedBullets);
            }
            break;
          }
        }
        if (removed) break;
      }

      if (b.bounces > bouncesBefore) {
        frameEvents.push({
          type: 'bounce',
          frame: this.frame,
          ownerId: b.owner,
          bulletId: b.id,
          weaponKind: b.kind,
          x: b.x,
          y: b.y,
          bounces: b.bounces,
        });
      }

      if (!removed) {
        b.age += 1;
        b.life -= 1;
        if (b.life <= 0) {
          if (b.kind === 'frag') {
            this._detonateFrag(b, frameEvents, spawnedBullets);
          } else if (b.kind === 'normal') {
            const ownerPlayer = this._getPlayerById(b.owner);
            if (ownerPlayer) ownerPlayer.stats.shotsExpired += 1;
          }
        } else {
          survivingBullets.push(b);
        }
      }
    }

    for (let i = 0; i < spawnedBullets.length; i++) {
      survivingBullets.push(spawnedBullets[i]);
    }
    this.bullets = survivingBullets;

    // Sync armed frag age for external observers/renderers
    for (let i = 0; i < this.tanks.length; i++) {
      const tank = this.tanks[i];
      if (tank.weapon && tank.weapon.type === 'frag' && tank.weapon.armed) {
        const fb = this.bullets.find((b) => b.id === tank.weapon.projectileId);
        if (fb) tank.weapon.armAge = fb.age;
        else tank.weapon = null;
      }
    }

    // 6. Round Victory / Mutual Kill / Timeout Check
    const aliveTanks = this.tanks.filter((t) => t.alive);

    if (aliveTanks.length === 0) {
      this._finishRound(null, 'mutual_kill', frameEvents);
    } else if (this.players.length > 1 && aliveTanks.length === 1) {
      if (this.bullets.length === 0 || this.settleFrames <= 0) {
        this._finishRound(aliveTanks[0].id, 'elimination', frameEvents);
      } else {
        if (this.settleCountdown === null) {
          this.settleCountdown = this.settleFrames;
        } else {
          this.settleCountdown -= 1;
        }
        if (this.settleCountdown <= 0 || this.frame >= this.maxRoundFrames) {
          this._finishRound(aliveTanks[0].id, 'elimination', frameEvents);
        }
      }
    } else if (this.frame >= this.maxRoundFrames) {
      this._finishRound(null, 'timeout', frameEvents);
    }

    return frameEvents;
  }

  _finishRound(winnerId, reason, frameEvents) {
    this.roundOver = true;
    this.roundWinnerId = winnerId;
    this.roundEndReason = reason;

    if (winnerId) {
      const winner = this._getPlayerById(winnerId);
      if (winner) {
        winner.score += this.roundScoring === 'combat' ? 2 : 1;
        winner.stats.roundsWon += 1;
      }
    } else {
      for (const p of this.players) {
        p.stats.roundsDrawn += 1;
      }
    }

    // Evaluate match end condition: first_to X points OR fixed_rounds X rounds (+ overtime tie-break)
    const sortedByScore = this.players.slice().sort((a, b) => b.score - a.score);
    const topScore = sortedByScore[0]?.score ?? 0;
    const tiedAtTop = sortedByScore.filter((p) => p.score === topScore);

    const reachedEnd =
      this.endMode === 'fixed_rounds'
        ? this.round >= this.targetValue
        : topScore >= this.targetValue;

    if (reachedEnd) {
      if (tiedAtTop.length === 1) {
        this.matchOver = true;
        this.matchWinnerId = tiedAtTop[0].id;
      } else if (this.overtimeRounds >= this.maxOvertimeRounds) {
        const tb = tiedAtTop
          .slice()
          .sort((a, b) => b.stats.kills - a.stats.kills || a.stats.suicides - b.stats.suicides);
        this.matchOver = true;
        this.matchWinnerId = tb[0].id;
      } else {
        this.isOvertime = true;
      }
    }

    const roundEndEv = {
      type: 'round_end',
      round: this.round,
      frame: this.frame,
      winnerId,
      winnerName: winnerId ? this._getPlayerById(winnerId)?.name ?? winnerId : null,
      reason,
      isOvertime: this.isOvertime,
      overtimeRounds: this.overtimeRounds,
      scores: Object.fromEntries(this.players.map((p) => [p.id, p.score])),
    };
    frameEvents.push(roundEndEv);
    this.roundEvents.push(roundEndEv);

    this.roundHistory.push({
      round: this.round,
      seed: this.currentRoundSeed,
      frames: this.frame,
      winnerId,
      winnerName: roundEndEv.winnerName,
      reason,
      scores: { ...roundEndEv.scores },
      events: this.roundEvents.filter(
        (e) =>
          e.type === 'kill' ||
          e.type === 'suicide' ||
          e.type === 'ai_timeout' ||
          e.type === 'ai_error' ||
          e.type === 'pickup_collect' ||
          e.type === 'laser_beam' ||
          e.type === 'frag_explode' ||
          e.type === 'homing_lock' ||
          e.type === 'shield_block'
      ),
    });

    if (this.matchOver) {
      const matchEndEv = {
        type: 'match_end',
        round: this.round,
        winnerId: this.matchWinnerId,
        winnerName: this._getPlayerById(this.matchWinnerId)?.name ?? this.matchWinnerId,
        scores: { ...roundEndEv.scores },
      };
      frameEvents.push(matchEndEv);
      this.roundEvents.push(matchEndEv);
    }
  }

  /** Run an entire match synchronously (for headless batch evaluation) */
  runToCompletion(maxRounds = 100) {
    let safetyRounds = 0;
    while (!this.matchOver && safetyRounds < maxRounds) {
      while (!this.roundOver && !this.matchOver) {
        this.stepFrame();
      }
      safetyRounds += 1;
      if (!this.matchOver && safetyRounds < maxRounds) {
        this.startNextRound();
      }
    }
    if (!this.matchOver) {
      // Tie-break by score if maxRounds reached due to consecutive draws
      const sorted = this.players.slice().sort((a, b) => b.score - a.score);
      this.matchOver = true;
      this.matchWinnerId =
        sorted[0].score > sorted[1].score ? sorted[0].id : null;
    }
    return this.getMatchSummary();
  }

  /** Export complete structured summary for logging and CSV aggregation */
  getMatchSummary() {
    const totalFrames = this.roundHistory.reduce((acc, r) => acc + r.frames, 0);
    const powerupsSnapshot = clonePowerupPublicConfig(this.powerupsCfg);
    return {
      seed: this.baseSeed,
      env: {
        ...this.env,
        powerups: clonePowerupPublicConfig(this.powerupsCfg),
      },
      powerups: powerupsSnapshot,
      arena: {
        width: this.width,
        height: this.height,
        wallThick: this.wallThick,
      },
      firstTo: this.firstTo,
      endMode: this.endMode,
      targetValue: this.targetValue,
      roundScoring: this.roundScoring,
      overtimeRounds: this.overtimeRounds,
      isOvertime: this.isOvertime,
      maxRoundFrames: this.maxRoundFrames,
      roundsPlayed: this.roundHistory.length,
      totalFrames,
      matchOver: this.matchOver,
      winnerId: this.matchWinnerId,
      winnerName: this.matchWinnerId
        ? this._getPlayerById(this.matchWinnerId)?.name ?? this.matchWinnerId
        : null,
      players: this.players.map((p) => {
        const sb = p.sandbox.getStats();
        const shots = p.stats.shotsFired;
        const missed = Math.max(0, shots - p.stats.hitsEnemy - p.stats.hitsSelf);
        return {
          id: p.id,
          name: p.name,
          color: p.color,
          score: p.score,
          wonMatch: this.matchWinnerId === p.id,
          stats: {
            ...p.stats,
            pickupsByType: { ...p.stats.pickupsByType },
            weaponShotsByType: { ...p.stats.weaponShotsByType },
            weaponKillsByType: { ...p.stats.weaponKillsByType },
            weaponSuicidesByType: { ...p.stats.weaponSuicidesByType },
            hitRate: shots > 0 ? p.stats.hitsEnemy / shots : 0,
            emptyShotRatio: shots > 0 ? missed / shots : 0,
            emptyAmmoFrameRatio:
              p.stats.aliveFrames > 0 ? p.stats.emptyAmmoFrames / p.stats.aliveFrames : 0,
            suicideRate: p.stats.deaths > 0 ? p.stats.suicides / p.stats.deaths : 0,
          },
          sandbox: sb,
        };
      }),
      rounds: this.roundHistory,
    };
  }
}
