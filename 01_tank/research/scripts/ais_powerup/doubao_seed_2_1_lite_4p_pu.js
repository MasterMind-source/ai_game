let M = {
  round: -1,
  cols: 0,
  rows: 0,
  graph: null,
  lastFire: 0,
  lastWeaponFire: 0,
  stuckPos: null,
  stuckTimer: 0,
  bfsCache: 0,
  dist: null,
  parent: null
};

function resetForRound(state) {
  if (M.round === state.round) return;
  M.round = state.round;
  M.lastFire = 0;
  M.lastWeaponFire = 0;
  M.stuckPos = null;
  M.stuckTimer = 0;
  M.bfsCache = 0;
  M.dist = null;
  M.parent = null;

  const size = state.env.cell;
  const arena = state.arena;
  M.cols = Math.max(1, Math.floor(arena.width / size));
  M.rows = Math.max(1, Math.floor(arena.height / size));
  const N = M.cols * M.rows;
  M.graph = new Array(N);
  for (let i = 0; i < N; i++) M.graph[i] = [];

  const cx = c => (c % M.cols + 0.5) * size;
  const cy = c => (Math.floor(c / M.cols) + 0.5) * size;

  for (let y = 0; y < M.rows; y++) {
    for (let x = 0; x < M.cols; x++) {
      const c = y * M.cols + x;
      const p1x = cx(c), p1y = cy(c);
      if (x + 1 < M.cols) {
        const n = c + 1;
        if (!segHitsWall(state, p1x, p1y, cx(n), cy(n), 11)) {
          M.graph[c].push(n);
          M.graph[n].push(c);
        }
      }
      if (y + 1 < M.rows) {
        const n = c + M.cols;
        if (!segHitsWall(state, p1x, p1y, cx(n), cy(n), 11)) {
          M.graph[c].push(n);
          M.graph[n].push(c);
        }
      }
    }
  }
}

function segHitsWall(state, x1, y1, x2, y2, r) {
  const walls = state.arena.walls;
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    const rx = w.x - r, ry = w.y - r, rw = w.w + 2 * r, rh = w.h + 2 * r;
    if (segAabb(x1, y1, x2, y2, rx, ry, rw, rh)) return true;
  }
  return false;
}

function segAabb(x1, y1, x2, y2, rx, ry, rw, rh) {
  const dx = x2 - x1, dy = y2 - y1;
  let tmin = 0, tmax = 1;
  if (Math.abs(dx) < 1e-9) {
    if (x1 < rx || x1 > rx + rw) return false;
  } else {
    let t1 = (rx - x1) / dx, t2 = (rx + rw - x1) / dx;
    if (t1 > t2) { const t = t1; t1 = t2; t2 = t; }
    tmin = Math.max(tmin, t1);
    tmax = Math.min(tmax, t2);
    if (tmin > tmax) return false;
  }
  if (Math.abs(dy) < 1e-9) {
    if (y1 < ry || y1 > ry + rh) return false;
  } else {
    let t1 = (ry - y1) / dy, t2 = (ry + rh - y1) / dy;
    if (t1 > t2) { const t = t1; t1 = t2; t2 = t; }
    tmin = Math.max(tmin, t1);
    tmax = Math.min(tmax, t2);
    if (tmin > tmax) return false;
  }
  return true;
}

function cellOf(state, x, y) {
  const size = state.env.cell;
  const gx = Math.max(0, Math.min(M.cols - 1, Math.floor(x / size)));
  const gy = Math.max(0, Math.min(M.rows - 1, Math.floor(y / size)));
  return gy * M.cols + gx;
}

function centerOf(state, cell) {
  const size = state.env.cell;
  return [
    (cell % M.cols + 0.5) * size,
    (Math.floor(cell / M.cols) + 0.5) * size
  ];
}

function bfs(state, start) {
  if (M.dist && M.bfsCache === start) return;
  const N = M.cols * M.rows;
  M.dist = new Array(N).fill(-1);
  M.parent = new Array(N).fill(-1);
  M.dist[start] = 0;
  M.bfsCache = start;
  const q = [start];
  let head = 0;
  while (head < q.length) {
    const c = q[head++];
    const nb = M.graph[c];
    for (let i = 0; i < nb.length; i++) {
      const n = nb[i];
      if (M.dist[n] === -1) {
        M.dist[n] = M.dist[c] + 1;
        M.parent[n] = c;
        q.push(n);
      }
    }
  }
}

function nextCellToward(state, target) {
  if (!M.parent || M.dist[target] === -1) return -1;
  let cur = target;
  while (M.parent[cur] !== -1 && M.parent[cur] !== M.bfsCache) cur = M.parent[cur];
  return cur;
}

function normAngle(a) {
  while (a > Math.PI) a -= Math.PI * 2;
  while (a < -Math.PI) a += Math.PI * 2;
  return a;
}

function losBlocked(state, x1, y1, x2, y2) {
  for (let i = 0; i < state.arena.walls.length; i++) {
    const w = state.arena.walls[i];
    if (segAabb(x1, y1, x2, y2, w.x - 3, w.y - 3, w.w + 6, w.h + 6)) return true;
  }
  return false;
}

function nearestEnemy(state) {
  const you = state.you;
  let best = null, bd = 1e9;
  const tanks = state.tanks;
  for (let i = 0; i < tanks.length; i++) {
    const t = tanks[i];
    if (t.isYou || !t.alive) continue;
    const d = Math.hypot(t.x - you.x, t.y - you.y);
    if (d < bd) { bd = d; best = t; }
  }
  return { t: best, d: bd };
}

function bulletThreatAngle(state) {
  const you = state.you;
  const bullets = state.bullets;
  let bestAngle = null, bestScore = 1e9;
  for (let i = 0; i < bullets.length; i++) {
    const b = bullets[i];
    if (b.owner === you.id && b.age < (b.kind === 'shotgun' ? state.env.shotgunSelfSafe : state.env.selfSafe)) continue;
    const rx = you.x - b.x, ry = you.y - b.y;
    const vx = b.vx, vy = b.vy;
    const denom = vx * vx + vy * vy;
    if (denom < 1e-6) continue;
    const t = (rx * vx + ry * vy) / denom;
    if (t < 0 || t > 32) continue;
    const px = b.x + vx * t, py = b.y + vy * t;
    const d = Math.hypot(you.x - px, you.y - py);
    const hitR = state.env.tankR + b.r;
    if (d < hitR + 14 && t < bestScore) {
      bestScore = t;
      const bulletAng = Math.atan2(vy, vx);
      const away = Math.atan2(ry, rx);
      const perp1 = bulletAng + Math.PI / 2;
      const perp2 = bulletAng - Math.PI / 2;
      const s1 = Math.cos(perp1 - away);
      bestAngle = s1 > 0 ? perp1 : perp2;
    }
  }
  return bestAngle;
}

function laserSafeAngle(state, ang) {
  const you = state.you;
  let x = you.x + Math.cos(ang) * 14;
  let y = you.y + Math.sin(ang) * 14;
  let a = ang;
  let bounces = 0;
  let traveled = 0;
  const maxRange = state.env.powerups.laserMaxRange;
  while (traveled < maxRange && bounces <= state.env.powerups.laserMaxBounces) {
    const step = 60;
    const nx = x + Math.cos(a) * step;
    const ny = y + Math.sin(a) * step;
    let wallT = 1e9;
    let wallNorm = null;
    const walls = state.arena.walls;
    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      const t = rayRectT(x, y, nx, ny, w.x, w.y, w.w, w.h);
      if (t !== null && t < wallT) {
        wallT = t;
        wallNorm = wallNormal(x, y, nx, ny, w);
      }
    }
    let enemyT = 1e9;
    let hitEnemy = false;
    let hitSelf = false;
    const tanks = state.tanks;
    for (let i = 0; i < tanks.length; i++) {
      const t = tanks[i];
      if (!t.alive) continue;
      const tt = rayCircleT(x, y, nx, ny, t.x, t.y, state.env.tankR + state.env.powerups.laserHitDist);
      if (tt !== null && tt < enemyT) {
        enemyT = tt;
        hitEnemy = !t.isYou;
        hitSelf = t.isYou && bounces > 0;
      }
    }
    if (hitSelf) return false;
    if (enemyT < wallT && enemyT <= 1) return hitEnemy;
    if (wallT < 1) {
      if (wallNorm) {
        a = reflectAngle(a, wallNorm);
        x += Math.cos(a) * 2;
        y += Math.sin(a) * 2;
      }
      bounces++;
      traveled += wallT * step;
      continue;
    }
    x = nx;
    y = ny;
    traveled += step;
  }
  return false;
}

function rayRectT(x1, y1, x2, y2, rx, ry, rw, rh) {
  const dx = x2 - x1, dy = y2 - y1;
  let tmin = 0, tmax = 1;
  if (Math.abs(dx) < 1e-9) {
    if (x1 < rx || x1 > rx + rw) return null;
  } else {
    let t1 = (rx - x1) / dx, t2 = (rx + rw - x1) / dx;
    if (t1 > t2) { const t = t1; t1 = t2; t2 = t; }
    tmin = Math.max(tmin, t1);
    tmax = Math.min(tmax, t2);
    if (tmin > tmax) return null;
  }
  if (Math.abs(dy) < 1e-9) {
    if (y1 < ry || y1 > ry + rh) return null;
  } else {
    let t1 = (ry - y1) / dy, t2 = (ry + rh - y1) / dy;
    if (t1 > t2) { const t = t1; t1 = t2; t2 = t; }
    tmin = Math.max(tmin, t1);
    tmax = Math.min(tmax, t2);
    if (tmin > tmax) return null;
  }
  return tmin;
}

function rayCircleT(x1, y1, x2, y2, cx, cy, r) {
  const dx = x2 - x1, dy = y2 - y1;
  const fx = x1 - cx, fy = y1 - cy;
  const a = dx * dx + dy * dy;
  if (a < 1e-9) return null;
  const b = 2 * (fx * dx + fy * dy);
  const c = fx * fx + fy * fy - r * r;
  let disc = b * b - 4 * a * c;
  if (disc < 0) return null;
  disc = Math.sqrt(disc);
  const t1 = (-b - disc) / (2 * a);
  if (t1 >= 0 && t1 <= 1) return t1;
  const t2 = (-b + disc) / (2 * a);
  if (t2 >= 0 && t2 <= 1) return t2;
  return null;
}

function wallNormal(x1, y1, x2, y2, w) {
  const mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
  const cx = w.x + w.w / 2, cy = w.y + w.h / 2;
  if (Math.abs(mx - cx) > Math.abs(my - cy)) return mx > cx ? 0 : Math.PI;
  return my > cy ? Math.PI / 2 : -Math.PI / 2;
}

function reflectAngle(a, norm) {
  const d = Math.cos(a) * Math.cos(norm) + Math.sin(a) * Math.sin(norm);
  return Math.atan2(Math.sin(a) - 2 * d * Math.sin(norm), Math.cos(a) - 2 * d * Math.cos(norm));
}

function ai(state) {
  resetForRound(state);
  const you = state.you;
  const out = { up: false, down: false, left: false, right: false, fire: false };
  if (!you.alive) return out;

  const start = cellOf(state, you.x, you.y);
  bfs(state, start);

  const dangerAng = bulletThreatAngle(state);
  const enemy = nearestEnemy(state);

  let targetCell = -1;
  let targetPoint = null;

  if (dangerAng !== null) {
    targetPoint = [you.x + Math.cos(dangerAng) * 60, you.y + Math.sin(dangerAng) * 60];
  } else if (!you.weapon && state.pickups.length > 0) {
    let bp = null, bd = 1e9;
    for (let i = 0; i < state.pickups.length; i++) {
      const p = state.pickups[i];
      const d = Math.hypot(p.x - you.x, p.y - you.y);
      if (d < bd) { bd = d; bp = p; }
    }
    if (bp) {
      targetCell = cellOf(state, bp.x, bp.y);
      targetPoint = [bp.x, bp.y];
    }
  } else if (enemy.t) {
    targetCell = cellOf(state, enemy.t.x, enemy.t.y);
    targetPoint = [enemy.t.x, enemy.t.y];
  }

  let moveAng = you.angle;
  if (targetPoint) {
    const nc = targetCell >= 0 ? nextCellToward(state, targetCell) : -1;
    if (nc >= 0) {
      const [cx, cy] = centerOf(state, nc);
      moveAng = Math.atan2(cy - you.y, cx - you.x);
    } else {
      moveAng = Math.atan2(targetPoint[1] - you.y, targetPoint[0] - you.x);
    }
  }

  let aimAng = moveAng;
  let wantFire = false;

  if (enemy.t && enemy.d < 500) {
    const ea = Math.atan2(enemy.t.y - you.y, enemy.t.x - you.x);
    if (!losBlocked(state, you.x, you.y, enemy.t.x, enemy.t.y)) {
      aimAng = ea;
      if (normAngle(ea - you.angle) < 0.14) wantFire = true;
    }
  }

  if (you.weapon) {
    const w = you.weapon;
    if (w.type === 'laser') {
      if (laserSafeAngle(state, you.angle)) wantFire = true;
    } else if (w.type === 'homing' || w.type === 'shotgun') {
      if (enemy.t && enemy.d < 360 && state.frame - M.lastWeaponFire > (w.type === 'shotgun' ? state.env.shotgunCooldown : state.env.fcool)) wantFire = true;
    } else if (w.type === 'frag') {
      if (!w.armed) {
        if (enemy.t && enemy.d < 300 && normAngle(aimAng - you.angle) < 0.25) wantFire = true;
      } else {
        let frag = null;
        for (let i = 0; i < state.bullets.length; i++) {
          const b = state.bullets[i];
          if (b.owner === you.id && b.kind === 'frag') { frag = b; break; }
        }
        if (w.armAge >= state.env.fragDetonateMinAge && frag) {
          const dYou = Math.hypot(frag.x - you.x, frag.y - you.y);
          let dEnemy = 1e9;
          if (enemy.t) dEnemy = Math.hypot(frag.x - enemy.t.x, frag.y - enemy.t.y);
          if (dYou > 60 && dEnemy < 150) wantFire = true;
          else wantFire = false;
        } else {
          wantFire = false;
        }
      }
    }
  } else {
    if (you.bullets < state.env.bmax && state.frame - M.lastFire >= state.env.fcool && wantFire) {
      out.fire = true;
      M.lastFire = state.frame;
    }
  }

  if (you.weapon && wantFire) {
    out.fire = true;
    M.lastWeaponFire = state.frame;
  }

  let turnDiff = normAngle(aimAng - you.angle);
  if (turnDiff > 0.12) out.right = true;
  else if (turnDiff < -0.12) out.left = true;

  const moveDiff = normAngle(moveAng - you.angle);
  if (Math.abs(moveDiff) < 0.35) out.up = true;
  else if (Math.abs(moveDiff) > 2.6) out.down = true;

  if (state.frame - M.stuckTimer > 60) {
    if (M.stuckPos) {
      const d = Math.hypot(you.x - M.stuckPos[0], you.y - M.stuckPos[1]);
      if (d < 12) {
        out.up = false;
        out.down = true;
      }
    }
    M.stuckPos = [you.x, you.y];
    M.stuckTimer = state.frame;
  }

  return out;
}
