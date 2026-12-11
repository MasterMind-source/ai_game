/**
 * Stage 0 Powerup Baseline Collector AI (`baseline_pu_collector.js`)
 * Lightweight rule-based reference bot for V2 Powerup engine verification & smoke tests:
 * - Builds per-round cell graph and runs fast BFS
 * - Prioritizes collecting nearest eligible powerup (respecting weapon slot & shield)
 * - Uses all 4 core active weapons safely & effectively:
 *   - laser: multi-bounce exact ray check (hits enemy, never self-kills)
 *   - frag: shoots toward corridor/enemy, then manually detonates at >= detonateMinAge near enemies
 *   - homing: fires toward enemy along open line and creates separation
 *   - shotgun: closes distance and fires 5-pellet burst on clear close/mid-range LOS
 * - Falls back to classic bullet dodging + LOS/bank-shot combat
 */

let cachedRound = -1;
let gridCols = 0;
let gridRows = 0;
let gridCell = 80;
let adj = null;

function wrapAngle(a) {
  let d = a;
  while (d > Math.PI) d -= Math.PI * 2;
  while (d <= -Math.PI) d += Math.PI * 2;
  return d;
}

function rayVsWall(ox, oy, dx, dy, wall, expand) {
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
  return {
    t: tEnter,
    hitX: txMin >= tyMin - eps,
    hitY: tyMin >= txMin - eps,
  };
}

function segmentHitsWall(x1, y1, x2, y2, walls, pad) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  for (let i = 0; i < walls.length; i++) {
    if (rayVsWall(x1, y1, dx, dy, walls[i], pad)) return true;
  }
  return false;
}

function buildGrid(arena, env) {
  gridCell = env.cell || arena.cell || 80;
  gridCols = Math.max(1, Math.floor(arena.width / gridCell));
  gridRows = Math.max(1, Math.floor(arena.height / gridCell));
  const total = gridCols * gridRows;
  adj = Array.from({ length: total }, () => []);

  for (let r = 0; r < gridRows; r++) {
    for (let c = 0; c < gridCols; c++) {
      const idx = r * gridCols + c;
      const cx = (c + 0.5) * gridCell;
      const cy = (r + 0.5) * gridCell;
      if (c + 1 < gridCols) {
        const nx = (c + 1.5) * gridCell;
        if (!segmentHitsWall(cx, cy, nx, cy, arena.walls, 2)) {
          const nidx = r * gridCols + (c + 1);
          adj[idx].push(nidx);
          adj[nidx].push(idx);
        }
      }
      if (r + 1 < gridRows) {
        const ny = (r + 1.5) * gridCell;
        if (!segmentHitsWall(cx, cy, cx, ny, arena.walls, 2)) {
          const nidx = (r + 1) * gridCols + c;
          adj[idx].push(nidx);
          adj[nidx].push(idx);
        }
      }
    }
  }
}

function cellIndex(x, y) {
  const c = Math.max(0, Math.min(gridCols - 1, Math.floor(x / gridCell)));
  const r = Math.max(0, Math.min(gridRows - 1, Math.floor(y / gridCell)));
  return r * gridCols + c;
}

function bfsAll(startIdx) {
  const total = gridCols * gridRows;
  const dist = new Int32Array(total).fill(-1);
  const prev = new Int32Array(total).fill(-1);
  const queue = new Int32Array(total);
  let head = 0;
  let tail = 0;
  dist[startIdx] = 0;
  prev[startIdx] = startIdx;
  queue[tail++] = startIdx;

  while (head < tail) {
    const cur = queue[head++];
    const nbs = adj[cur];
    const nd = dist[cur] + 1;
    for (let i = 0; i < nbs.length; i++) {
      const nb = nbs[i];
      if (dist[nb] === -1) {
        dist[nb] = nd;
        prev[nb] = cur;
        queue[tail++] = nb;
      }
    }
  }
  return { dist, prev, startIdx };
}

function getWaypointFromBfs(bfs, goalIdx, you, walls, tankR) {
  if (goalIdx === bfs.startIdx || bfs.dist[goalIdx] <= 0) {
    return null;
  }
  let step = goalIdx;
  let second = goalIdx;
  while (bfs.prev[step] !== bfs.startIdx && bfs.prev[step] !== step && bfs.prev[step] !== -1) {
    second = step;
    step = bfs.prev[step];
  }
  let chosen = step;
  const sc = second % gridCols;
  const sr = (second - sc) / gridCols;
  const sx = (sc + 0.5) * gridCell;
  const sy = (sr + 0.5) * gridCell;
  if (!segmentHitsWall(you.x, you.y, sx, sy, walls, tankR + 1)) {
    chosen = second;
  }
  const wc = chosen % gridCols;
  const wr = (chosen - wc) / gridCols;
  return { x: (wc + 0.5) * gridCell, y: (wr + 0.5) * gridCell };
}

/** Exact multi-bounce laser simulation mirroring engine geometry */
function simulateLaser(you, angle, tanks, walls, pu) {
  const maxBounces = pu ? pu.laserMaxBounces : 4;
  const maxRange = pu ? pu.laserMaxRange : 900;
  const hitDist = pu ? pu.laserHitDist : 11;
  const hitDistSq = hitDist * hitDist;

  let ox = you.x + Math.cos(angle) * 12;
  let oy = you.y + Math.sin(angle) * 12;
  if (segmentHitsWall(you.x, you.y, ox, oy, walls, 1.5)) {
    ox = you.x;
    oy = you.y;
  }
  let dirX = Math.cos(angle);
  let dirY = Math.sin(angle);
  let rem = maxRange;

  for (let seg = 0; seg <= maxBounces && rem > 1; seg++) {
    const dx = dirX * rem;
    const dy = dirY * rem;
    let bestWall = null;
    for (let i = 0; i < walls.length; i++) {
      const h = rayVsWall(ox, oy, dx, dy, walls[i], 1.0);
      if (h && (!bestWall || h.t < bestWall.t)) bestWall = h;
    }
    const tWall = bestWall ? bestWall.t : 1;
    const segLen = rem * tWall;
    const ex = ox + dx * tWall;
    const ey = oy + dy * tWall;
    const svx = ex - ox;
    const svy = ey - oy;
    const lenSq = svx * svx + svy * svy;

    let firstHit = null;
    let firstS = Infinity;
    for (let t = 0; t < tanks.length; t++) {
      const tk = tanks[t];
      if (!tk.alive) continue;
      if (seg === 0 && tk.isYou) continue;
      let u = lenSq > 1e-12 ? ((tk.x - ox) * svx + (tk.y - oy) * svy) / lenSq : 0;
      if (u < 0) u = 0;
      else if (u > 1) u = 1;
      const cx = ox + u * svx;
      const cy = oy + u * svy;
      const ddx = tk.x - cx;
      const ddy = tk.y - cy;
      if (ddx * ddx + ddy * ddy < hitDistSq) {
        const s = u * segLen;
        if (s < firstS) {
          firstS = s;
          firstHit = tk;
        }
      }
    }

    if (firstHit) {
      return { hitsEnemy: !firstHit.isYou, hitsSelf: firstHit.isYou, bounces: seg };
    }

    rem -= segLen;
    if (!bestWall || seg === maxBounces) break;
    let nx = 0;
    let ny = 0;
    if (bestWall.hitX) {
      nx = dirX > 0 ? -1 : 1;
      dirX = -dirX;
    }
    if (bestWall.hitY) {
      ny = dirY > 0 ? -1 : 1;
      dirY = -dirY;
    }
    const tBack = Math.max(0, tWall - 1e-4);
    ox = ox + dx * tBack + nx * 0.2;
    oy = oy + dy * tBack + ny * 0.2;
  }

  return { hitsEnemy: false, hitsSelf: false, bounces: 0 };
}

/** Coarse normal bullet simulation */
function simulateNormalShot(you, angle, enemies, walls, env) {
  const bWallR = 2.5;
  let x = you.x + Math.cos(angle) * 12;
  let y = you.y + Math.sin(angle) * 12;
  if (segmentHitsWall(you.x, you.y, x, y, walls, bWallR)) {
    x = you.x;
    y = you.y;
  }
  let vx = Math.cos(angle) * env.bspd + you.vx * 0.35;
  let vy = Math.sin(angle) * env.bspd + you.vy * 0.35;
  let bounces = 0;

  for (let f = 1; f <= 80; f++) {
    let nx = x + vx;
    let ny = y + vy;
    let bx = false;
    let by = false;
    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      const minX = w.x - bWallR;
      const maxX = w.x + w.w + bWallR;
      const minY = w.y - bWallR;
      const maxY = w.y + w.h + bWallR;
      if (nx > minX && nx < maxX && ny > minY && ny < maxY) {
        const outX = x <= minX || x >= maxX;
        const outY = y <= minY || y >= maxY;
        if (outX) bx = true;
        if (outY) by = true;
        if (!outX && !outY) {
          bx = true;
          by = true;
        }
      }
    }
    if (bx || by) {
      if (bx) vx = -vx;
      if (by) vy = -vy;
      bounces += 1;
      if (bounces > 2) return { hitsEnemy: false, hitsSelf: false };
      nx = x + vx;
      ny = y + vy;
    }
    x = nx;
    y = ny;

    if (f >= env.selfSafe) {
      const sdx = x - you.x;
      const sdy = y - you.y;
      if (sdx * sdx + sdy * sdy < 16 * 16) {
        return { hitsEnemy: false, hitsSelf: true };
      }
    }

    for (let e = 0; e < enemies.length; e++) {
      const en = enemies[e];
      const edx = x - en.x;
      const edy = y - en.y;
      if (edx * edx + edy * edy < 12 * 12) {
        return { hitsEnemy: true, hitsSelf: false, bounces };
      }
    }
  }
  return { hitsEnemy: false, hitsSelf: false };
}

function findBulletThreat(you, bullets) {
  let mostUrgent = null;
  let bestTime = 28;
  for (let i = 0; i < bullets.length; i++) {
    const b = bullets[i];
    if (b.owner === you.id && b.kind !== 'shrapnel' && b.age < 14) continue;
    const rx = you.x - b.x;
    const ry = you.y - b.y;
    const dist = Math.hypot(rx, ry);
    const threatRange = b.kind === 'homing' && b.targetId === you.id ? 140 : 115;
    if (dist > threatRange) continue;
    const bspdSq = b.vx * b.vx + b.vy * b.vy;
    if (bspdSq < 0.01) continue;
    const t = (rx * b.vx + ry * b.vy) / bspdSq;
    if (t > 0 && t < bestTime) {
      const px = b.x + b.vx * t;
      const py = b.y + b.vy * t;
      const missDist = Math.hypot(px - you.x, py - you.y);
      const margin = (b.r || 3) + 18;
      if (missDist < margin) {
        bestTime = t;
        mostUrgent = { b, t };
      }
    }
  }
  return mostUrgent;
}

function steerToward(you, tx, ty, allowReverse) {
  const desired = Math.atan2(ty - you.y, tx - you.x);
  const diffF = wrapAngle(desired - you.angle);
  let forward = false;
  let backward = false;
  let left = false;
  let right = false;

  if (allowReverse) {
    const diffB = wrapAngle(desired - (you.angle + Math.PI));
    if (Math.abs(diffB) + 0.25 < Math.abs(diffF)) {
      backward = Math.abs(diffB) < 0.95;
      if (diffB < -0.07) left = true;
      else if (diffB > 0.07) right = true;
      return { forward, backward, left, right };
    }
  }

  if (diffF < -0.07) left = true;
  else if (diffF > 0.07) right = true;
  if (Math.abs(diffF) < 0.95) forward = true;
  return { forward, backward, left, right };
}

function ai(state) {
  const { you, tanks, bullets, pickups = [], arena, env, round } = state;
  if (!you.alive) {
    return { forward: false, backward: false, left: false, right: false, fire: false };
  }

  if (round !== cachedRound || !adj) {
    cachedRound = round;
    buildGrid(arena, env);
  }

  const walls = arena.walls;
  const pu = env.powerups || null;
  const enemies = tanks.filter((t) => !t.isYou && t.alive);
  const myCell = cellIndex(you.x, you.y);
  const bfs = bfsAll(myCell);

  // Pick nearest enemy by maze steps, tie-break by euclidean distance
  let target = null;
  let targetDist = Infinity;
  let targetSteps = Infinity;
  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    const ec = cellIndex(e.x, e.y);
    const steps = bfs.dist[ec] >= 0 ? bfs.dist[ec] : 999;
    const d = Math.hypot(e.x - you.x, e.y - you.y);
    if (steps < targetSteps || (steps === targetSteps && d < targetDist)) {
      targetSteps = steps;
      targetDist = d;
      target = e;
    }
  }

  let fire = false;
  const weapon = you.weapon || null;

  // 0. Check armed Frag Bomb manual detonation before everything else
  if (weapon && weapon.type === 'frag' && weapon.armed) {
    const minAge = pu ? pu.fragDetonateMinAge : 8;
    const fb = bullets.find((b) => b.id === weapon.projectileId);
    if (fb && fb.age >= minAge) {
      const selfDist = Math.hypot(fb.x - you.x, fb.y - you.y);
      let minEnemyDist = Infinity;
      for (let i = 0; i < enemies.length; i++) {
        const d = Math.hypot(fb.x - enemies[i].x, fb.y - enemies[i].y);
        if (d < minEnemyDist) minEnemyDist = d;
      }
      if (minEnemyDist < 95 && selfDist > 42) {
        fire = true;
      }
    }
  }

  // 1. Incoming projectile evasion
  const threat = findBulletThreat(you, bullets);
  if (threat) {
    const b = threat.b;
    const bLen = Math.hypot(b.vx, b.vy) || 1;
    const perpX = -b.vy / bLen;
    const perpY = b.vx / bLen;
    const side = (you.x - b.x) * perpX + (you.y - b.y) * perpY >= 0 ? 1 : -1;
    const escAngle = Math.atan2(perpY * side, perpX * side);
    const diffF = wrapAngle(escAngle - you.angle);
    const diffB = wrapAngle(escAngle - (you.angle + Math.PI));
    let forward = false;
    let backward = false;
    let left = false;
    let right = false;

    if (Math.abs(diffF) <= Math.abs(diffB)) {
      forward = true;
      if (diffF < -0.1) left = true;
      else if (diffF > 0.1) right = true;
    } else {
      backward = true;
      if (diffB < -0.1) left = true;
      else if (diffB > 0.1) right = true;
    }
    return { forward, backward, left, right, fire };
  }

  // 2. Special weapon firing evaluation (when unarmed special weapon is held)
  if (weapon && !weapon.armed && target) {
    const hasLOS = !segmentHitsWall(you.x, you.y, target.x, target.y, walls, 3.0);
    const aimToTarget = Math.atan2(target.y - you.y, target.x - you.x);
    const aimDiff = wrapAngle(aimToTarget - you.angle);

    if (weapon.type === 'laser') {
      const sim = simulateLaser(you, you.angle, tanks, walls, pu);
      if (sim.hitsEnemy && !sim.hitsSelf) {
        fire = true;
      }
    } else if (weapon.type === 'shotgun') {
      if (hasLOS && targetDist < 185 && Math.abs(aimDiff) < 0.28) {
        fire = true;
      }
    } else if (weapon.type === 'homing') {
      // Fire homing missile if facing generally toward target and not hugging a wall directly in front
      const frontClear = !segmentHitsWall(
        you.x,
        you.y,
        you.x + Math.cos(you.angle) * 42,
        you.y + Math.sin(you.angle) * 42,
        walls,
        3.5
      );
      if (frontClear && (Math.abs(aimDiff) < 0.55 || targetDist < 220)) {
        fire = true;
      }
    } else if (weapon.type === 'frag') {
      const frontClear = !segmentHitsWall(
        you.x,
        you.y,
        you.x + Math.cos(you.angle) * 48,
        you.y + Math.sin(you.angle) * 48,
        walls,
        4.0
      );
      if (frontClear && targetDist > 55 && Math.abs(aimDiff) < 0.4) {
        fire = true;
      }
    }
  } else if (!weapon && target && you.bullets < env.bmax) {
    const curSim = simulateNormalShot(you, you.angle, enemies, walls, env);
    if (curSim.hitsEnemy && !curSim.hitsSelf) {
      fire = true;
    }
  }

  // 3. Pickup collection priority (when eligible and no enemy dangerously close with LOS)
  const enemyVeryClose =
    target &&
    targetDist < 95 &&
    !segmentHitsWall(you.x, you.y, target.x, target.y, walls, 3.0);

  if (env.powerupsEnabled && pickups.length > 0 && !enemyVeryClose) {
    let bestPickup = null;
    let bestPickupSteps = Infinity;
    let bestPickupDist = Infinity;

    for (let i = 0; i < pickups.length; i++) {
      const p = pickups[i];
      const eligible =
        p.type === 'shield' ? (you.shield || 0) <= 0 : weapon === null;
      if (!eligible) continue;

      const pc = cellIndex(p.x, p.y);
      const steps = bfs.dist[pc] >= 0 ? bfs.dist[pc] : 999;
      const d = Math.hypot(p.x - you.x, p.y - you.y);
      if (steps < bestPickupSteps || (steps === bestPickupSteps && d < bestPickupDist)) {
        bestPickupSteps = steps;
        bestPickupDist = d;
        bestPickup = p;
      }
    }

    if (bestPickup) {
      const clearToPickup = !segmentHitsWall(
        you.x,
        you.y,
        bestPickup.x,
        bestPickup.y,
        walls,
        env.tankR + 1
      );
      if (clearToPickup) {
        const move = steerToward(you, bestPickup.x, bestPickup.y, false);
        return { ...move, fire };
      }
      const wp = getWaypointFromBfs(bfs, cellIndex(bestPickup.x, bestPickup.y), you, walls, env.tankR);
      if (wp) {
        const move = steerToward(you, wp.x, wp.y, false);
        return { ...move, fire };
      }
    }
  }

  if (!target) {
    return { forward: false, backward: false, left: false, right: false, fire };
  }

  // 4. Direct LOS engagement vs BFS pursuit
  const hasLOS = !segmentHitsWall(you.x, you.y, target.x, target.y, walls, 3.0);
  if (hasLOS) {
    const aimAngle = Math.atan2(target.y - you.y, target.x - you.x);
    const diff = wrapAngle(aimAngle - you.angle);
    let forward = false;
    let backward = false;
    let left = false;
    let right = false;

    if (diff < -0.05) left = true;
    else if (diff > 0.05) right = true;

    const wantClose = weapon && weapon.type === 'shotgun';
    const minKeepDist = wantClose ? env.cell * 0.75 : env.cell * 1.15;
    const chaseDist = wantClose ? env.cell * 1.25 : env.cell * 2.1;

    if (targetDist > chaseDist && Math.abs(diff) < 0.7) {
      forward = true;
    } else if (targetDist < minKeepDist) {
      backward = true;
    }
    return { forward, backward, left, right, fire };
  }

  // 5. BFS pathfinding toward target
  const wp = getWaypointFromBfs(bfs, cellIndex(target.x, target.y), you, walls, env.tankR);
  if (wp) {
    const move = steerToward(you, wp.x, wp.y, false);
    return { ...move, fire };
  }

  return { forward: false, backward: false, left: false, right: false, fire };
}
