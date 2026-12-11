const _MEM = {
  round: -1,
  cols: 9,
  rows: 6,
  cell: 80,
  walls: [],
  dist: null,
  nextCell: null,
  enemyPrev: null,
  evx: 0,
  evy: 0,
  lastFireFrame: -100,
  trackedBullets: [],
  stuckFrames: 0,
  lastPos: null,
  wanderDir: 1
};

function _normAngle(a) {
  while (a > Math.PI) a -= Math.PI * 2;
  while (a < -Math.PI) a += Math.PI * 2;
  return a;
}

function _clamp(v, lo, hi) {
  return v < lo ? lo : (v > hi ? hi : v);
}

function _segHitsWall(x1, y1, x2, y2, w, pad) {
  const minX = w.x - pad;
  const maxX = w.x + w.w + pad;
  const minY = w.y - pad;
  const maxY = w.y + w.h + pad;
  let t0 = 0;
  let t1 = 1;
  const dx = x2 - x1;
  const dy = y2 - y1;
  const p = [-dx, dx, -dy, dy];
  const q = [x1 - minX, maxX - x1, y1 - minY, maxY - y1];
  for (let i = 0; i < 4; i++) {
    if (Math.abs(p[i]) < 1e-9) {
      if (q[i] < 0) return false;
    } else {
      const t = q[i] / p[i];
      if (p[i] < 0) {
        if (t > t1) return false;
        if (t > t0) t0 = t;
      } else {
        if (t < t0) return false;
        if (t < t1) t1 = t;
      }
    }
  }
  return t0 <= t1;
}

function _hasLOS(x1, y1, x2, y2, walls, pad) {
  for (let i = 0; i < walls.length; i++) {
    if (_segHitsWall(x1, y1, x2, y2, walls[i], pad)) return false;
  }
  return true;
}

function _initRound(state) {
  const arena = state.arena;
  const cell = arena.cell || 80;
  const cols = Math.round(arena.width / cell);
  const rows = Math.round(arena.height / cell);
  const n = cols * rows;
  const walls = arena.walls || [];

  _MEM.round = state.round;
  _MEM.cols = cols;
  _MEM.rows = rows;
  _MEM.cell = cell;
  _MEM.walls = walls;
  _MEM.enemyPrev = null;
  _MEM.evx = 0;
  _MEM.evy = 0;
  _MEM.lastFireFrame = -100;
  _MEM.trackedBullets = [];
  _MEM.stuckFrames = 0;
  _MEM.lastPos = null;
  _MEM.wanderDir = (state.round % 2 === 0) ? 1 : -1;

  // Build cell adjacency graph
  const adj = new Array(n);
  for (let i = 0; i < n; i++) adj[i] = [];

  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const idx = r * cols + c;
      const cx = (c + 0.5) * cell;
      const cy = (r + 0.5) * cell;
      if (c + 1 < cols) {
        const nx = (c + 1.5) * cell;
        if (_hasLOS(cx, cy, nx, cy, walls, 6)) {
          const nidx = r * cols + (c + 1);
          adj[idx].push(nidx);
          adj[nidx].push(idx);
        }
      }
      if (r + 1 < rows) {
        const ny = (r + 1.5) * cell;
        if (_hasLOS(cx, cy, cx, ny, walls, 6)) {
          const nidx = (r + 1) * cols + c;
          adj[idx].push(nidx);
          adj[nidx].push(idx);
        }
      }
    }
  }

  // All-pairs BFS
  const dist = new Int16Array(n * n);
  const nextCell = new Int16Array(n * n);
  dist.fill(9999);
  nextCell.fill(-1);
  const queue = new Int16Array(n);

  for (let s = 0; s < n; s++) {
    let head = 0;
    let tail = 0;
    dist[s * n + s] = 0;
    nextCell[s * n + s] = s;
    queue[tail++] = s;

    while (head < tail) {
      const u = queue[head++];
      const du = dist[s * n + u];
      const neighbors = adj[u];
      for (let i = 0; i < neighbors.length; i++) {
        const v = neighbors[i];
        if (dist[s * n + v] === 9999) {
          dist[s * n + v] = du + 1;
          nextCell[s * n + v] = (u === s) ? v : nextCell[s * n + u];
          queue[tail++] = v;
        }
      }
    }
  }

  _MEM.dist = dist;
  _MEM.nextCell = nextCell;
}

function _cellOf(x, y) {
  const c = _clamp(Math.floor(x / _MEM.cell), 0, _MEM.cols - 1);
  const r = _clamp(Math.floor(y / _MEM.cell), 0, _MEM.rows - 1);
  return r * _MEM.cols + c;
}

function _resolveTankWalls(t, walls, r) {
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    const cx = _clamp(t.x, w.x, w.x + w.w);
    const cy = _clamp(t.y, w.y, w.y + w.h);
    const dx = t.x - cx;
    const dy = t.y - cy;
    const d2 = dx * dx + dy * dy;
    if (d2 < r * r) {
      if (d2 > 1e-8) {
        const d = Math.sqrt(d2);
        const nx = dx / d;
        const ny = dy / d;
        const pen = r - d;
        t.x += nx * pen;
        t.y += ny * pen;
        const vn = t.vx * nx + t.vy * ny;
        if (vn < 0) {
          t.vx -= 1.2 * vn * nx;
          t.vy -= 1.2 * vn * ny;
        }
      } else {
        const left = t.x - w.x;
        const right = w.x + w.w - t.x;
        const top = t.y - w.y;
        const bottom = w.y + w.h - t.y;
        const m = Math.min(left, right, top, bottom);
        if (m === left) { t.x = w.x - r; t.vx = -Math.abs(t.vx) * 0.2; }
        else if (m === right) { t.x = w.x + w.w + r; t.vx = Math.abs(t.vx) * 0.2; }
        else if (m === top) { t.y = w.y - r; t.vy = -Math.abs(t.vy) * 0.2; }
        else { t.y = w.y + w.h + r; t.vy = Math.abs(t.vy) * 0.2; }
      }
    }
  }
}

function _stepTank(t, throttle, steer, env, walls) {
  t.angle = _normAngle(t.angle + steer * env.turn);
  if (throttle !== 0) {
    t.vx += Math.cos(t.angle) * env.acc * throttle;
    t.vy += Math.sin(t.angle) * env.acc * throttle;
  }
  t.vx *= env.fric;
  t.vy *= env.fric;
  const spd = Math.hypot(t.vx, t.vy);
  if (spd > env.vmax) {
    const s = env.vmax / spd;
    t.vx *= s;
    t.vy *= s;
  }
  t.x += t.vx;
  t.y += t.vy;
  _resolveTankWalls(t, walls, env.tankR);
}

function _stepBulletSub(b, walls, br) {
  const sub = 3;
  const dvx = b.vx / sub;
  const dvy = b.vy / sub;
  let bounced = false;
  for (let s = 0; s < sub; s++) {
    b.x += dvx;
    b.y += dvy;
    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      if (b.x + br < w.x || b.x - br > w.x + w.w || b.y + br < w.y || b.y - br > w.y + w.h) {
        continue;
      }
      const cx = _clamp(b.x, w.x, w.x + w.w);
      const cy = _clamp(b.y, w.y, w.y + w.h);
      const dx = b.x - cx;
      const dy = b.y - cy;
      const d2 = dx * dx + dy * dy;
      if (d2 < br * br) {
        if (Math.abs(dx) >= Math.abs(dy)) {
          b.vx = -b.vx;
          b.x = dx >= 0 ? (w.x + w.w + br) : (w.x - br);
        } else {
          b.vy = -b.vy;
          b.y = dy >= 0 ? (w.y + w.h + br) : (w.y - br);
        }
        bounced = true;
        break;
      }
    }
    if (bounced) {
      // Finish remaining substeps with updated velocity
      const rem = sub - 1 - s;
      if (rem > 0) {
        b.x += (b.vx / sub) * rem;
        b.y += (b.vy / sub) * rem;
      }
      break;
    }
  }
  return bounced;
}

function _updateTrackedBullets(state, walls) {
  const dt = state.env.aiEvery || 4;
  const prev = _MEM.trackedBullets;
  const pred = [];
  for (let i = 0; i < prev.length; i++) {
    const p = { x: prev[i].x, y: prev[i].y, vx: prev[i].vx, vy: prev[i].vy, owner: prev[i].owner, age: prev[i].age + dt };
    for (let f = 0; f < dt; f++) _stepBulletSub(p, walls, 2.5);
    pred.push(p);
  }

  const used = new Uint8Array(pred.length);
  const next = [];
  const bullets = state.bullets || [];
  for (let i = 0; i < bullets.length; i++) {
    const b = bullets[i];
    let bestIdx = -1;
    let bestD2 = 100; // within 10px
    for (let j = 0; j < pred.length; j++) {
      if (used[j] || pred[j].owner !== b.owner) continue;
      const dx = pred[j].x - b.x;
      const dy = pred[j].y - b.y;
      const d2 = dx * dx + dy * dy;
      if (d2 < bestD2) {
        bestD2 = d2;
        bestIdx = j;
      }
    }
    let age = 25;
    if (bestIdx !== -1) {
      used[bestIdx] = 1;
      age = pred[bestIdx].age;
    } else {
      // Newly spawned bullet: check if close to its owner
      const ownerTank = state.tanks.find(t => t.id === b.owner);
      if (ownerTank && Math.hypot(b.x - ownerTank.x, b.y - ownerTank.y) < 32) {
        age = 2;
      }
    }
    next.push({ x: b.x, y: b.y, vx: b.vx, vy: b.vy, owner: b.owner, age });
  }
  _MEM.trackedBullets = next;
  return next;
}

function _spawnBulletPos(tank, angle, walls) {
  const cos = Math.cos(angle);
  const sin = Math.sin(angle);
  let sx = tank.x + cos * 12;
  let sy = tank.y + sin * 12;
  // Retract if barrel tip is inside a wall
  for (let step = 12; step >= 0; step -= 2) {
    const tx = tank.x + cos * step;
    const ty = tank.y + sin * step;
    let hit = false;
    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      if (tx + 2.5 > w.x && tx - 2.5 < w.x + w.w && ty + 2.5 > w.y && ty - 2.5 < w.y + w.h) {
        hit = true;
        break;
      }
    }
    if (!hit) {
      sx = tx;
      sy = ty;
      break;
    }
  }
  return { x: sx, y: sy };
}

function _evaluateShot(you, enemy, angle, env, walls, maxFrames, selfCheckFrames) {
  const pos = _spawnBulletPos(you, angle, walls);
  const b = {
    x: pos.x,
    y: pos.y,
    vx: Math.cos(angle) * env.bspd + you.vx * 0.35,
    vy: Math.sin(angle) * env.bspd + you.vy * 0.35
  };

  let hitFrame = -1;
  let bouncesAtHit = 0;
  let bounces = 0;
  let selfDanger = false;

  // Predict enemy linear damped motion
  let ex = enemy.x;
  let ey = enemy.y;
  let evx = _MEM.evx;
  let evy = _MEM.evy;

  // Predict our own damped coasting motion
  let mx = you.x;
  let my = you.y;
  let mvx = you.vx;
  let mvy = you.vy;

  const totalFrames = Math.max(maxFrames, selfCheckFrames);
  for (let f = 1; f <= totalFrames; f++) {
    if (_stepBulletSub(b, walls, 2.5)) bounces++;

    // Advance enemy estimate
    ex += evx;
    ey += evy;
    evx *= 0.96;
    evy *= 0.96;

    // Advance self coast estimate
    mx += mvx;
    my += mvy;
    mvx *= env.fric;
    mvy *= env.fric;

    if (f >= env.selfSafe && f <= selfCheckFrames) {
      const dSelf2 = (b.x - mx) * (b.x - mx) + (b.y - my) * (b.y - my);
      if (dSelf2 < 17 * 17) {
        selfDanger = true;
        break;
      }
    }

    if (hitFrame === -1 && f <= maxFrames) {
      const hitR = f < 30 ? 11.2 : 10.5;
      const dEn2 = (b.x - ex) * (b.x - ex) + (b.y - ey) * (b.y - ey);
      // Also check against stationary enemy position to punish campers
      const dEnStatic2 = (b.x - enemy.x) * (b.x - enemy.x) + (b.y - enemy.y) * (b.y - enemy.y);
      if (dEn2 < hitR * hitR || (f < 25 && dEnStatic2 < 10.5 * 10.5)) {
        hitFrame = f;
        bouncesAtHit = bounces;
      }
    }
  }

  return { hit: hitFrame !== -1 && !selfDanger, hitFrame, bounces: bouncesAtHit, selfDanger };
}

function _findBestAimAngle(you, enemy, env, walls) {
  const dx = enemy.x - you.x;
  const dy = enemy.y - you.y;
  const dist = Math.hypot(dx, dy);

  // 1. Direct lead shot candidate
  const tFlight = dist / env.bspd;
  const leadX = enemy.x + _MEM.evx * Math.min(tFlight, 28);
  const leadY = enemy.y + _MEM.evy * Math.min(tFlight, 28);
  const directAngle = Math.atan2(leadY - you.y, leadX - you.x);

  let bestAngle = null;
  let bestScore = Infinity;

  // Test direct & slight offsets first
  const directOffsets = [0, -0.05, 0.05, -0.11, 0.11];
  for (let i = 0; i < directOffsets.length; i++) {
    const a = _normAngle(directAngle + directOffsets[i]);
    const res = _evaluateShot(you, enemy, a, env, walls, 85, 110);
    if (res.hit) {
      const turnCost = Math.abs(_normAngle(a - you.angle)) / env.turn;
      const score = res.hitFrame + turnCost * 1.2 + res.bounces * 10;
      if (score < bestScore) {
        bestScore = score;
        bestAngle = a;
      }
    }
  }
  if (bestAngle !== null) return bestAngle;

  // 2. Scan 24 bank-shot angles around the circle
  const samples = 24;
  for (let i = 0; i < samples; i++) {
    const a = -Math.PI + (i * Math.PI * 2) / samples;
    const res = _evaluateShot(you, enemy, a, env, walls, 90, 115);
    if (res.hit) {
      const turnCost = Math.abs(_normAngle(a - you.angle)) / env.turn;
      const score = res.hitFrame + turnCost * 1.4 + res.bounces * 12;
      if (score < bestScore) {
        bestScore = score;
        bestAngle = a;
      }
    }
  }

  return bestAngle;
}

function ai(state) {
  if (!state || !state.you || !state.you.alive) {
    return { forward: false, backward: false, left: false, right: false, fire: false };
  }

  if (state.round !== _MEM.round) {
    _initRound(state);
  }

  const you = state.you;
  const env = state.env;
  const walls = _MEM.walls;
  const enemy = (state.tanks || []).find(t => !t.isYou && t.alive);

  if (!enemy) {
    return { forward: false, backward: false, left: false, right: false, fire: false };
  }

  // Estimate enemy velocity via cross-frame differentiation
  if (_MEM.enemyPrev && state.frame > _MEM.enemyPrev.frame) {
    const df = state.frame - _MEM.enemyPrev.frame;
    const rvx = (enemy.x - _MEM.enemyPrev.x) / df;
    const rvy = (enemy.y - _MEM.enemyPrev.y) / df;
    if (Math.hypot(rvx, rvy) < env.vmax * 1.5) {
      _MEM.evx = _MEM.evx * 0.45 + rvx * 0.55;
      _MEM.evy = _MEM.evy * 0.45 + rvy * 0.55;
    }
  }
  _MEM.enemyPrev = { x: enemy.x, y: enemy.y, frame: state.frame };

  // Stuck detection
  if (_MEM.lastPos && Math.hypot(you.x - _MEM.lastPos.x, you.y - _MEM.lastPos.y) < 1.2) {
    _MEM.stuckFrames += env.aiEvery;
  } else {
    _MEM.stuckFrames = 0;
  }
  _MEM.lastPos = { x: you.x, y: you.y };

  // Track bullet ages and precompute bullet trajectories for 32 frames
  const tracked = _updateTrackedBullets(state, walls);
  const HORIZON = 32;
  const numB = tracked.length;
  const bTrajX = new Float32Array(numB * HORIZON);
  const bTrajY = new Float32Array(numB * HORIZON);
  const bLethal = new Uint8Array(numB * HORIZON);

  for (let i = 0; i < numB; i++) {
    const b = { x: tracked[i].x, y: tracked[i].y, vx: tracked[i].vx, vy: tracked[i].vy };
    const isOwn = tracked[i].owner === you.id;
    const baseAge = tracked[i].age;
    for (let f = 0; f < HORIZON; f++) {
      _stepBulletSub(b, walls, 2.5);
      const idx = i * HORIZON + f;
      bTrajX[idx] = b.x;
      bTrajY[idx] = b.y;
      bLethal[idx] = (!isOwn || (baseAge + f + 1) >= env.selfSafe - 2) ? 1 : 0;
    }
  }

  // Check if we can fire right now at current angle
  const canFire = (you.bullets < env.bmax) && (state.frame - _MEM.lastFireFrame >= env.fcool);
  let shouldFire = false;
  if (canFire) {
    const curShot = _evaluateShot(you, enemy, you.angle, env, walls, 95, 130);
    if (curShot.hit && !curShot.selfDanger) {
      shouldFire = true;
    }
  }

  // Find best aiming angle for offense
  const bestAimAngle = _findBestAimAngle(you, enemy, env, walls);

  // Pathfinding target via precomputed BFS
  const myCell = _cellOf(you.x, you.y);
  const enCell = _cellOf(enemy.x, enemy.y);
  const nCells = _MEM.cols * _MEM.rows;
  let targetX = enemy.x;
  let targetY = enemy.y;
  const directDist = Math.hypot(enemy.x - you.x, enemy.y - you.y);
  const hasDirectLOS = _hasLOS(you.x, you.y, enemy.x, enemy.y, walls, 8);

  if (!hasDirectLOS && myCell !== enCell) {
    let nextC = _MEM.nextCell[myCell * nCells + enCell];
    if (nextC !== -1) {
      // Look one cell further if we have clear LOS to it for smoother cornering
      const next2 = _MEM.nextCell[nextC * nCells + enCell];
      if (next2 !== -1) {
        const n2x = ((next2 % _MEM.cols) + 0.5) * _MEM.cell;
        const n2y = (Math.floor(next2 / _MEM.cols) + 0.5) * _MEM.cell;
        if (_hasLOS(you.x, you.y, n2x, n2y, walls, 10)) {
          nextC = next2;
        }
      }
      targetX = ((nextC % _MEM.cols) + 0.5) * _MEM.cell;
      targetY = (Math.floor(nextC / _MEM.cols) + 0.5) * _MEM.cell;
    }
  }

  // Evaluate all 9 (throttle x steer) actions
  const throttles = [1, 0, -1];
  const steers = [-1, 0, 1];
  let bestAction = { throttle: 0, steer: 0 };
  let bestActionScore = -Infinity;

  const lateGameAggro = state.frame > 1500 ? 1.5 : 1.0;

  for (let ti = 0; ti < 3; ti++) {
    for (let si = 0; si < 3; si++) {
      const throttle = throttles[ti];
      const steer = steers[si];

      const sim = { x: you.x, y: you.y, vx: you.vx, vy: you.vy, angle: you.angle };
      let dangerPenalty = 0;
      let minBulletDist = 999;

      // Simulate 4 committed frames + 12 continuation frames (16 total) and check bullets up to HORIZON
      for (let f = 0; f < HORIZON; f++) {
        if (f < env.aiEvery) {
          _stepTank(sim, throttle, steer, env, walls);
        } else if (f < 14) {
          _stepTank(sim, throttle, 0, env, walls);
        } else {
          _stepTank(sim, 0, 0, env, walls);
        }

        for (let b = 0; b < numB; b++) {
          const idx = b * HORIZON + f;
          if (!bLethal[idx]) continue;
          const dx = sim.x - bTrajX[idx];
          const dy = sim.y - bTrajY[idx];
          const d = Math.hypot(dx, dy);
          if (d < minBulletDist) minBulletDist = d;

          const timeWeight = 1.0 - f / (HORIZON + 8);
          if (d < 13.5) {
            dangerPenalty += 12000 * timeWeight;
          } else if (d < 22) {
            const p = (22 - d) / 8.5;
            dangerPenalty += 1800 * p * p * timeWeight;
          } else if (d < 34) {
            const p = (34 - d) / 12;
            dangerPenalty += 120 * p * p * timeWeight;
          }
        }
      }

      // Position after the 4 committed frames
      const sim4 = { x: you.x, y: you.y, vx: you.vx, vy: you.vy, angle: you.angle };
      for (let f = 0; f < env.aiEvery; f++) {
        _stepTank(sim4, throttle, steer, env, walls);
      }

      let score = -dangerPenalty;

      // 1. Aiming reward when we have a shot opportunity and aren't in immediate lethal peril
      if (bestAimAngle !== null && minBulletDist > 16) {
        const angDiff = Math.abs(_normAngle(bestAimAngle - sim4.angle));
        score += (Math.PI - angDiff) * 55;
      }

      // 2. Navigation / spacing reward
      const newDistToTarget = Math.hypot(targetX - sim4.x, targetY - sim4.y);
      const oldDistToTarget = Math.hypot(targetX - you.x, targetY - you.y);
      const progress = oldDistToTarget - newDistToTarget;

      if (hasDirectLOS && directDist < 110 && state.frame < 2000) {
        // Too close: back off slightly or strafe to avoid mutual destruction
        score -= progress * 10;
      } else {
        score += progress * 22 * lateGameAggro;
      }

      // Heading alignment toward navigation target when no immediate aim angle
      if (bestAimAngle === null) {
        const navAngle = Math.atan2(targetY - sim4.y, targetX - sim4.x);
        const navDiff = Math.abs(_normAngle(navAngle - sim4.angle));
        // Allow reversing cleanly if target is directly behind
        const bestNavDiff = Math.min(navDiff, Math.PI - navDiff);
        score += (Math.PI - bestNavDiff) * 18;
      }

      // 3. Encourage movement over standing still (harder to hit, avoids stalemate)
      const spd4 = Math.hypot(sim4.vx, sim4.vy);
      score += spd4 * 6;

      // 4. Unstick bias
      if (_MEM.stuckFrames > 16) {
        if (throttle === -1) score += 25;
        if (steer === _MEM.wanderDir) score += 15;
      }

      if (score > bestActionScore) {
        bestActionScore = score;
        bestAction = { throttle, steer };
      }
    }
  }

  if (shouldFire) {
    _MEM.lastFireFrame = state.frame;
  }

  return {
    forward: bestAction.throttle === 1,
    backward: bestAction.throttle === -1,
    left: bestAction.steer === -1,
    right: bestAction.steer === 1,
    fire: shouldFire
  };
}
