/**
 * Baseline Chaser AI (Smoke-test reference bot #2)
 * Strategy:
 * - Caches maze cell graph per round in top-level memory (tests cross-frame state)
 * - Runs BFS shortest path to hunt nearest alive opponent
 * - Evaluates incoming bullets over short horizon to sidestep danger
 * - Fires on direct LOS AND 1-bounce bank shots while avoiding close-range self-kills
 */

let cachedRound = -1;
let gridCols = 0;
let gridRows = 0;
let gridCell = 40;
let adj = null; // adjacency list per cell index

function wrapAngle(a) {
  let d = a;
  while (d > Math.PI) d -= Math.PI * 2;
  while (d <= -Math.PI) d += Math.PI * 2;
  return d;
}

function segmentHitsWall(x1, y1, x2, y2, walls, pad) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    const minX = w.x - pad;
    const maxX = w.x + w.w + pad;
    const minY = w.y - pad;
    const maxY = w.y + w.h + pad;

    let txMin, txMax;
    if (Math.abs(dx) < 1e-9) {
      if (x1 <= minX || x1 >= maxX) continue;
      txMin = -Infinity;
      txMax = Infinity;
    } else {
      const t1 = (minX - x1) / dx;
      const t2 = (maxX - x1) / dx;
      txMin = Math.min(t1, t2);
      txMax = Math.max(t1, t2);
    }

    let tyMin, tyMax;
    if (Math.abs(dy) < 1e-9) {
      if (y1 <= minY || y1 >= maxY) continue;
      tyMin = -Infinity;
      tyMax = Infinity;
    } else {
      const t1 = (minY - y1) / dy;
      const t2 = (maxY - y1) / dy;
      tyMin = Math.min(t1, t2);
      tyMax = Math.max(t1, t2);
    }

    const tEnter = Math.max(txMin, tyMin);
    const tExit = Math.min(txMax, tyMax);
    if (tEnter <= tExit && tExit > 0 && tEnter >= 0 && tEnter <= 1) {
      return true;
    }
  }
  return false;
}

function buildGrid(arena) {
  gridCell = arena.cell;
  gridCols = Math.floor(arena.width / gridCell);
  gridRows = Math.floor(arena.height / gridCell);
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

function bfsNextCell(startIdx, goalIdx) {
  if (startIdx === goalIdx) return goalIdx;
  const total = gridCols * gridRows;
  const prev = new Int32Array(total).fill(-1);
  const queue = new Int32Array(total);
  let head = 0;
  let tail = 0;
  prev[startIdx] = startIdx;
  queue[tail++] = startIdx;

  while (head < tail) {
    const cur = queue[head++];
    if (cur === goalIdx) break;
    const neighbors = adj[cur];
    for (let i = 0; i < neighbors.length; i++) {
      const nb = neighbors[i];
      if (prev[nb] === -1) {
        prev[nb] = cur;
        queue[tail++] = nb;
      }
    }
  }

  if (prev[goalIdx] === -1) return startIdx;
  let step = goalIdx;
  let next2 = goalIdx;
  while (prev[step] !== startIdx && prev[step] !== step) {
    next2 = step;
    step = prev[step];
  }
  return { first: step, second: next2 };
}

/** Simulate a raycast with up to 1 wall bounce to check enemy hit and self-safety */
function simulateShot(you, angle, enemy, walls, env) {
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
  const maxFrames = 90;

  for (let f = 1; f <= maxFrames; f++) {
    let nx = x + vx;
    let ny = y + vy;

    // Coarse bounce check per frame
    let bouncedX = false;
    let bouncedY = false;
    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      const minX = w.x - bWallR;
      const maxX = w.x + w.w + bWallR;
      const minY = w.y - bWallR;
      const maxY = w.y + w.h + bWallR;
      if (nx > minX && nx < maxX && ny > minY && ny < maxY) {
        const wasOutX = x <= minX || x >= maxX;
        const wasOutY = y <= minY || y >= maxY;
        if (wasOutX) bouncedX = true;
        if (wasOutY) bouncedY = true;
        if (!wasOutX && !wasOutY) {
          bouncedX = true;
          bouncedY = true;
        }
      }
    }
    if (bouncedX || bouncedY) {
      if (bouncedX) vx = -vx;
      if (bouncedY) vy = -vy;
      bounces += 1;
      if (bounces > 2) return { hitsEnemy: false, hitsSelf: false };
      nx = x + vx;
      ny = y + vy;
    }
    x = nx;
    y = ny;

    // Self-kill check after selfSafe
    if (f >= env.selfSafe) {
      const sdx = x - you.x;
      const sdy = y - you.y;
      if (sdx * sdx + sdy * sdy < 16 * 16) {
        return { hitsEnemy: false, hitsSelf: true };
      }
    }

    // Enemy hit check
    const edx = x - enemy.x;
    const edy = y - enemy.y;
    if (edx * edx + edy * edy < 12 * 12) {
      return { hitsEnemy: true, hitsSelf: false, bounces, frames: f };
    }
  }
  return { hitsEnemy: false, hitsSelf: false };
}

/** Find immediate incoming bullet threat */
function findBulletThreat(you, bullets) {
  let mostUrgent = null;
  let bestTime = 26;
  for (let i = 0; i < bullets.length; i++) {
    const b = bullets[i];
    const rx = you.x - b.x;
    const ry = you.y - b.y;
    const dist = Math.hypot(rx, ry);
    if (dist > 110) continue;
    const bspdSq = b.vx * b.vx + b.vy * b.vy;
    if (bspdSq < 0.01) continue;
    const t = (rx * b.vx + ry * b.vy) / bspdSq;
    if (t > 0 && t < bestTime) {
      const px = b.x + b.vx * t;
      const py = b.y + b.vy * t;
      const missDist = Math.hypot(px - you.x, py - you.y);
      if (missDist < 20) {
        bestTime = t;
        mostUrgent = { b, t, px, py, missDist };
      }
    }
  }
  return mostUrgent;
}

function ai(state) {
  const { you, tanks, bullets, arena, env, round } = state;
  if (!you.alive) {
    return { forward: false, backward: false, left: false, right: false, fire: false };
  }

  if (round !== cachedRound || !adj) {
    cachedRound = round;
    buildGrid(arena);
  }

  const walls = arena.walls;
  const enemies = tanks.filter((t) => !t.isYou && t.alive);
  let target = null;
  let targetDist = Infinity;
  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    const d = Math.hypot(e.x - you.x, e.y - you.y);
    if (d < targetDist) {
      targetDist = d;
      target = e;
    }
  }

  let forward = false;
  let backward = false;
  let left = false;
  let right = false;
  let fire = false;

  // 1. Check bullet threat dodge
  const threat = findBulletThreat(you, bullets);
  if (threat) {
    const b = threat.b;
    // Perpendicular escape direction away from bullet trajectory
    const bLen = Math.hypot(b.vx, b.vy) || 1;
    const perpX = -b.vy / bLen;
    const perpY = b.vx / bLen;
    const side = (you.x - b.x) * perpX + (you.y - b.y) * perpY >= 0 ? 1 : -1;
    const escX = perpX * side;
    const escY = perpY * side;
    const escAngle = Math.atan2(escY, escX);
    const diffF = wrapAngle(escAngle - you.angle);
    const diffB = wrapAngle(escAngle - (you.angle + Math.PI));

    if (Math.abs(diffF) <= Math.abs(diffB)) {
      forward = true;
      if (diffF < -0.1) left = true;
      else if (diffF > 0.1) right = true;
    } else {
      backward = true;
      if (diffB < -0.1) left = true;
      else if (diffB > 0.1) right = true;
    }
    return { forward, backward, left, right, fire: false };
  }

  if (!target) {
    return { forward: false, backward: false, left: false, right: false, fire: false };
  }

  // 2. Check firing opportunity (current aim)
  const canFire = you.bullets < env.bmax;
  if (canFire) {
    const curSim = simulateShot(you, you.angle, target, walls, env);
    if (curSim.hitsEnemy && !curSim.hitsSelf) {
      fire = true;
    }
  }

  // 3. Direct LOS combat vs BFS chase
  const hasLOS = !segmentHitsWall(you.x, you.y, target.x, target.y, walls, 3.0);
  if (hasLOS) {
    const aimAngle = Math.atan2(target.y - you.y, target.x - you.x);
    const diff = wrapAngle(aimAngle - you.angle);
    if (diff < -0.05) left = true;
    else if (diff > 0.05) right = true;

    if (targetDist > env.cell * 2.2 && Math.abs(diff) < 0.7) {
      forward = true;
    } else if (targetDist < env.cell * 1.1) {
      backward = true;
    }
    return { forward, backward, left, right, fire };
  }

  // 4. BFS shortest path navigation
  const myC = Math.max(0, Math.min(gridCols - 1, Math.floor(you.x / gridCell)));
  const myR = Math.max(0, Math.min(gridRows - 1, Math.floor(you.y / gridCell)));
  const enC = Math.max(0, Math.min(gridCols - 1, Math.floor(target.x / gridCell)));
  const enR = Math.max(0, Math.min(gridRows - 1, Math.floor(target.y / gridCell)));

  const startIdx = myR * gridCols + myC;
  const goalIdx = enR * gridCols + enC;
  const res = bfsNextCell(startIdx, goalIdx);
  const nextCellIdx = typeof res === 'object' ? res.first : res;
  const secondCellIdx = typeof res === 'object' ? res.second : res;

  // Smooth corner cutting if second cell is also unobstructed
  let wpIdx = nextCellIdx;
  const sC = secondCellIdx % gridCols;
  const sR = Math.floor(secondCellIdx / gridCols);
  const sX = (sC + 0.5) * gridCell;
  const sY = (sR + 0.5) * gridCell;
  if (!segmentHitsWall(you.x, you.y, sX, sY, walls, env.tankR + 1)) {
    wpIdx = secondCellIdx;
  }

  const wpC = wpIdx % gridCols;
  const wpR = Math.floor(wpIdx / gridCols);
  const wpX = (wpC + 0.5) * gridCell;
  const wpY = (wpR + 0.5) * gridCell;

  const moveAngle = Math.atan2(wpY - you.y, wpX - you.x);
  const diff = wrapAngle(moveAngle - you.angle);

  if (diff < -0.08) left = true;
  else if (diff > 0.08) right = true;

  if (Math.abs(diff) < 0.95) {
    forward = true;
  }

  return { forward, backward, left, right, fire };
}
