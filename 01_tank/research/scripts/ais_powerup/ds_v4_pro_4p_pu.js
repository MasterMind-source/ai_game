let __AI = { round: -1 };

function nop() {
  return { up: false, down: false, left: false, right: false, fire: false };
}

function resetAI(round) {
  __AI = {
    round: round,
    prev: {},
    vel: {},
    targetId: null,
    lastFireFrame: -9999,
    grid: null,
    stuckFrame: 0,
    stuckX: 0,
    stuckY: 0,
    stuckUntil: 0,
    stuckDir: 1
  };
}

function clamp(v, a, b) {
  return v < a ? a : (v > b ? b : v);
}

function angleNorm(a) {
  while (a > Math.PI) a -= Math.PI * 2;
  while (a < -Math.PI) a += Math.PI * 2;
  return a;
}

function angleDiff(target, current) {
  return angleNorm(target - current);
}

function dist(a, b) {
  const dx = a.x - b.x;
  const dy = a.y - b.y;
  return Math.sqrt(dx * dx + dy * dy);
}

function distXY(x1, y1, x2, y2) {
  const dx = x1 - x2;
  const dy = y1 - y2;
  return Math.sqrt(dx * dx + dy * dy);
}

function pointWallDist(x, y, w) {
  const dx = Math.max(w.x - x, 0, x - (w.x + w.w));
  const dy = Math.max(w.y - y, 0, y - (w.y + w.h));
  return Math.sqrt(dx * dx + dy * dy);
}

function minWallDist(x, y, walls) {
  let best = 9999;
  for (let i = 0; i < walls.length; i++) {
    const d = pointWallDist(x, y, walls[i]);
    if (d < best) best = d;
  }
  return best;
}

function collidesWalls(x, y, r, walls) {
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    if (x + r > w.x && x - r < w.x + w.w && y + r > w.y && y - r < w.y + w.h) {
      return true;
    }
  }
  return false;
}

function lineClear(x1, y1, x2, y2, r, walls) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const len = Math.sqrt(dx * dx + dy * dy);
  if (len < 0.001) return !collidesWalls(x1, y1, r, walls);
  const steps = Math.max(1, Math.ceil(len / 5));
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    if (collidesWalls(x1 + dx * t, y1 + dy * t, r, walls)) return false;
  }
  return true;
}

function cellIdx(x, y, grid) {
  let i = Math.floor(x / grid.cell);
  let j = Math.floor(y / grid.cell);
  i = clamp(i, 0, grid.cols - 1);
  j = clamp(j, 0, grid.rows - 1);
  return j * grid.cols + i;
}

function nodeFor(x, y, grid) {
  const idx = cellIdx(x, y, grid);
  if (!grid.blocked[idx]) return idx;
  let best = idx;
  let bestD = 1e9;
  for (let i = 0; i < grid.nodes.length; i++) {
    if (grid.blocked[i]) continue;
    const n = grid.nodes[i];
    const d = distXY(x, y, n.x, n.y);
    if (d < bestD) {
      bestD = d;
      best = i;
    }
  }
  return best;
}

function buildGrid(arena, env, walls) {
  const cell = (env.cell && env.cell > 0) ? env.cell : 80;
  const tankR = env.tankR || 9;
  const cols = Math.max(1, Math.floor(arena.width / cell));
  const rows = Math.max(1, Math.floor(arena.height / cell));
  const nodes = [];
  const blocked = [];

  for (let j = 0; j < rows; j++) {
    for (let i = 0; i < cols; i++) {
      const x = (i + 0.5) * cell;
      const y = (j + 0.5) * cell;
      nodes.push({ x: x, y: y, i: i, j: j, idx: nodes.length });
      blocked.push(collidesWalls(x, y, tankR + 1, walls));
    }
  }

  const adj = [];
  for (let i = 0; i < nodes.length; i++) adj.push([]);

  const dirs = [[1, 0], [-1, 0], [0, 1], [0, -1]];
  for (let j = 0; j < rows; j++) {
    for (let i = 0; i < cols; i++) {
      const idx = j * cols + i;
      if (blocked[idx]) continue;
      const a = nodes[idx];
      for (let k = 0; k < dirs.length; k++) {
        const ni = i + dirs[k][0];
        const nj = j + dirs[k][1];
        if (ni < 0 || ni >= cols || nj < 0 || nj >= rows) continue;
        const nidx = nj * cols + ni;
        if (blocked[nidx]) continue;
        const b = nodes[nidx];
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        const len = Math.sqrt(dx * dx + dy * dy);
        const steps = Math.max(1, Math.ceil(len / 4));
        let ok = true;
        for (let s = 0; s <= steps; s++) {
          const t = s / steps;
          if (collidesWalls(a.x + dx * t, a.y + dy * t, Math.max(6, tankR - 1), walls)) {
            ok = false;
            break;
          }
        }
        if (ok) adj[idx].push(nidx);
      }
    }
  }

  return {
    cell: cell,
    cols: cols,
    rows: rows,
    nodes: nodes,
    blocked: blocked,
    adj: adj,
    width: arena.width,
    height: arena.height
  };
}

function bfsGrid(grid, start) {
  const n = grid.nodes.length;
  const dists = new Float64Array(n);
  const parent = new Int32Array(n);
  for (let i = 0; i < n; i++) {
    dists[i] = Infinity;
    parent[i] = -1;
  }
  if (start < 0 || start >= n || grid.blocked[start]) {
    return { dist: dists, parent: parent };
  }
  const q = new Int32Array(n + 4);
  let head = 0;
  let tail = 0;
  q[tail++] = start;
  dists[start] = 0;
  while (head < tail) {
    const cur = q[head++];
    const nb = grid.adj[cur];
    for (let i = 0; i < nb.length; i++) {
      const nx = nb[i];
      if (dists[nx] !== Infinity) continue;
      dists[nx] = dists[cur] + 1;
      parent[nx] = cur;
      q[tail++] = nx;
    }
  }
  return { dist: dists, parent: parent };
}

function pathToPoint(tx, ty, self, grid, bfs, walls, tankR) {
  let best = -1;
  let bestScore = Infinity;
  for (let i = 0; i < grid.nodes.length; i++) {
    if (!isFinite(bfs.dist[i])) continue;
    const n = grid.nodes[i];
    const d = distXY(n.x, n.y, tx, ty) + bfs.dist[i] * grid.cell * 0.3;
    if (d < bestScore) {
      bestScore = d;
      best = i;
    }
  }
  if (best < 0) return null;

  const path = [];
  let cur = best;
  let guard = 0;
  while (cur !== -1 && guard++ < 200) {
    path.push(grid.nodes[cur]);
    if (bfs.dist[cur] === 0) break;
    cur = bfs.parent[cur];
  }
  path.reverse();
  if (path.length === 0) return null;

  let pick = 0;
  for (let i = 0; i < path.length; i++) {
    if (lineClear(self.x, self.y, path[i].x, path[i].y, tankR + 1, walls)) pick = i;
  }
  return path[pick];
}

function predictBullet(b, horizon, walls) {
  let x = b.x;
  let y = b.y;
  let vx = b.vx || 0;
  let vy = b.vy || 0;
  const r = b.r || 3;
  const arr = [{ x: x, y: y }];
  const life = b.life || 600;
  const age = b.age || 0;

  for (let f = 1; f <= horizon; f++) {
    if (age + f > life) break;
    const sp = Math.sqrt(vx * vx + vy * vy);
    const steps = Math.max(1, Math.ceil(sp / 2));
    for (let s = 0; s < steps; s++) {
      let nx = x + vx / steps;
      let ny = y + vy / steps;
      if (collidesWalls(nx, y, r, walls)) {
        vx = -vx;
        nx = x;
      }
      if (collidesWalls(x, ny, r, walls)) {
        vy = -vy;
        ny = y;
      }
      x = nx;
      y = ny;
    }
    arr.push({ x: x, y: y });
  }
  return arr;
}

function ownSafeAt(b, you, frameOffset, env) {
  if (b.owner !== you.id) return false;
  const age = (b.age || 0) + frameOffset;
  if (b.kind === 'normal' || b.kind === 'frag') {
    return age < (env.selfSafe || 20);
  }
  if (b.kind === 'shotgun') {
    const p = env.powerups || {};
    return age < (p.shotgunSelfSafe || 16);
  }
  if (b.kind === 'homing') {
    const p = env.powerups || {};
    return age < (p.homingArmAge || 36);
  }
  return false;
}

function rayAABB(px, py, dx, dy, w) {
  let tmin = -Infinity;
  let tmax = Infinity;
  let nx = 0;
  let ny = 0;

  if (Math.abs(dx) < 1e-9) {
    if (px < w.x || px > w.x + w.w) return null;
  } else {
    let t1 = (w.x - px) / dx;
    let t2 = (w.x + w.w - px) / dx;
    if (t1 > t2) {
      const q = t1;
      t1 = t2;
      t2 = q;
    }
    if (t1 > tmin) {
      tmin = t1;
      nx = dx > 0 ? -1 : 1;
      ny = 0;
    }
    if (t2 < tmax) tmax = t2;
  }

  if (Math.abs(dy) < 1e-9) {
    if (py < w.y || py > w.y + w.h) return null;
  } else {
    let t1 = (w.y - py) / dy;
    let t2 = (w.y + w.h - py) / dy;
    if (t1 > t2) {
      const q = t1;
      t1 = t2;
      t2 = q;
    }
    if (t1 > tmin) {
      tmin = t1;
      nx = 0;
      ny = dy > 0 ? -1 : 1;
    }
    if (t2 < tmax) tmax = t2;
  }

  if (tmin > tmax) return null;
  let t = tmin;
  if (t < 0) {
    t = tmax;
    if (t < 0) return null;
  }
  if (!isFinite(t)) return null;
  return { t: t, nx: nx, ny: ny };
}

function laserCheck(sx, sy, angle, selfId, tanks, walls, env) {
  const p = env.powerups || {};
  const maxRange = p.laserMaxRange || 900;
  const maxBounce = p.laserMaxBounces || 4;
  const hitDist = p.laserHitDist || 11;

  let px = sx;
  let py = sy;
  let dx = Math.cos(angle);
  let dy = Math.sin(angle);
  let rem = maxRange;

  for (let seg = 0; seg <= maxBounce; seg++) {
    let wallHit = null;
    let wallT = rem;

    for (let i = 0; i < walls.length; i++) {
      const h = rayAABB(px, py, dx, dy, walls[i]);
      if (h && h.t > 0.01 && h.t < wallT) {
        wallT = h.t;
        wallHit = h;
      }
    }

    let hitTank = null;
    let hitT = wallT + 1;

    for (let i = 0; i < tanks.length; i++) {
      const t = tanks[i];
      if (!t || !t.alive) continue;
      if (seg === 0 && t.id === selfId) continue;

      const ox = t.x - px;
      const oy = t.y - py;
      const proj = ox * dx + oy * dy;
      if (proj < 0 || proj > wallT) continue;
      const perp = Math.abs(ox * dy - oy * dx);
      if (perp < hitDist && proj < hitT) {
        hitT = proj;
        hitTank = t;
      }
    }

    if (hitTank) {
      if (hitTank.id === selfId) return { hit: 'self' };
      return { hit: 'enemy', id: hitTank.id };
    }

    if (!wallHit || wallT > rem) break;
    rem -= wallT;
    if (rem <= 0.01) break;

    px += dx * wallT;
    py += dy * wallT;

    if (Math.abs(wallHit.nx) > 0.5) dx = -dx;
    if (Math.abs(wallHit.ny) > 0.5) dy = -dy;

    px += dx * 0.01;
    py += dy * 0.01;
  }

  return { hit: null };
}

function normalShotSafe(you, angle, walls, env) {
  const selfSpeed = Math.sqrt((you.vx || 0) * (you.vx || 0) + (you.vy || 0) * (you.vy || 0));
  const speed = (env.bspd || 3.4) + 0.35 * selfSpeed;
  const mx = you.x + Math.cos(angle) * 12;
  const my = you.y + Math.sin(angle) * 12;
  if (collidesWalls(mx, my, 3, walls)) return false;

  const b = {
    x: mx,
    y: my,
    vx: Math.cos(angle) * speed + (you.vx || 0) * 0.35,
    vy: Math.sin(angle) * speed + (you.vy || 0) * 0.35,
    age: 0,
    life: 600,
    r: 3
  };
  const arr = predictBullet(b, 100, walls);
  for (let f = 24; f < arr.length; f += 2) {
    if (distXY(arr[f].x, arr[f].y, you.x, you.y) < 19) return false;
  }
  return true;
}

function shotgunSafe(you, walls, env) {
  if (minWallDist(you.x, you.y, walls) < 18) return false;
  const p = env.powerups || {};
  const angles = p.shotgunSpread || [-0.24, -0.12, 0, 0.12, 0.24];
  const selfSpeed = Math.sqrt((you.vx || 0) * (you.vx || 0) + (you.vy || 0) * (you.vy || 0));
  const speed = (p.shotgunSpeed || 4.2) + 0.25 * selfSpeed;

  for (let i = 0; i < angles.length; i++) {
    const a = you.angle + angles[i];
    const mx = you.x + Math.cos(a) * 12;
    const my = you.y + Math.sin(a) * 12;
    if (collidesWalls(mx, my, 2.5, walls)) return false;
    const b = {
      x: mx,
      y: my,
      vx: Math.cos(a) * speed + (you.vx || 0) * 0.25,
      vy: Math.sin(a) * speed + (you.vy || 0) * 0.25,
      age: 0,
      life: 135,
      r: 2.5
    };
    const arr = predictBullet(b, 75, walls);
    for (let f = 18; f < arr.length; f += 2) {
      if (distXY(arr[f].x, arr[f].y, you.x, you.y) < 18) return false;
    }
  }
  return true;
}

function fragSelfDanger(frag, you) {
  const d = dist(frag, you);
  if (d < 90) return true;
  if (d > 280) return false;
  const toSelf = Math.atan2(you.y - frag.y, you.x - frag.x);
  const dir = Math.atan2(frag.vy || 0, frag.vx || 0);
  const step = Math.PI / 4;
  let rel = angleNorm(toSelf - dir);
  let m = rel % step;
  if (m < 0) m += step;
  const off = Math.min(m, step - m);
  return off < 0.28;
}

function simulateTank(you, action, frames, holdFrames, tankR, walls, env) {
  const acc = env.acc || 0.22;
  const fric = env.fric || 0.9;
  const vmax = env.vmax || 2.4;
  const turn = env.turn || 0.055;

  let x = you.x;
  let y = you.y;
  let angle = you.angle || 0;
  let vx = you.vx || 0;
  let vy = you.vy || 0;
  const path = [{ x: x, y: y, angle: angle, vx: vx, vy: vy }];
  let hit = false;

  for (let f = 1; f <= frames; f++) {
    if (f <= holdFrames) {
      if (action.up) {
        vx += Math.cos(angle) * acc;
        vy += Math.sin(angle) * acc;
      }
      if (action.down) {
        vx -= Math.cos(angle) * acc;
        vy -= Math.sin(angle) * acc;
      }
      if (action.left) angle -= turn;
      if (action.right) angle += turn;
    }

    vx *= fric;
    vy *= fric;
    let sp = Math.sqrt(vx * vx + vy * vy);
    if (sp > vmax) {
      vx *= vmax / sp;
      vy *= vmax / sp;
    }

    let nx = x + vx;
    let ny = y + vy;

    if (collidesWalls(nx, ny, tankR, walls)) {
      hit = true;
      if (!collidesWalls(nx, y, tankR, walls)) {
        ny = y;
        vy *= -0.2;
      } else if (!collidesWalls(x, ny, tankR, walls)) {
        nx = x;
        vx *= -0.2;
      } else {
        nx = x;
        ny = y;
        vx *= -0.2;
        vy *= -0.2;
      }
    }

    x = nx;
    y = ny;
    path.push({ x: x, y: y, angle: angle, vx: vx, vy: vy });
  }

  return {
    path: path,
    hit: hit,
    end: { x: x, y: y, angle: angle, vx: vx, vy: vy }
  };
}

function ai(state) {
  try {
    const you = state.you;
    if (!you || !you.alive) return nop();

    const frame = state.frame || 0;
    const round = state.round || 0;
    const arena = state.arena || { width: 720, height: 480, walls: [] };
    const env = state.env || {};
    const walls = arena.walls || [];
    const tankR = env.tankR || 9;
    const bmax = env.bmax || 5;
    const fcool = env.fcool || 10;

    if (__AI.round !== round) resetAI(round);
    const M = __AI;

    const enemies = [];
    const allTanks = state.tanks || [];
    for (let i = 0; i < allTanks.length; i++) {
      const t = allTanks[i];
      if (!t || !t.alive || t.isYou) continue;
      enemies.push(t);

      const old = M.prev[t.id];
      let evx = 0;
      let evy = 0;
      if (old && frame > old.f) {
        const dt = frame - old.f;
        evx = (t.x - old.x) / dt;
        evy = (t.y - old.y) / dt;
        const sp = Math.sqrt(evx * evx + evy * evy);
        if (sp > 3.2) {
          evx *= 3.2 / sp;
          evy *= 3.2 / sp;
        }
      }
      M.vel[t.id] = { vx: evx, vy: evy };
      M.prev[t.id] = { x: t.x, y: t.y, f: frame };
    }

    if (!M.grid ||
        M.grid.cell !== ((env.cell && env.cell > 0) ? env.cell : 80) ||
        M.grid.width !== arena.width ||
        M.grid.height !== arena.height) {
      M.grid = buildGrid(arena, env, walls);
    }
    const grid = M.grid;

    const startIdx = nodeFor(you.x, you.y, grid);
    const bfs = bfsGrid(grid, startIdx);

    function enemyScore(e) {
      const ci = cellIdx(e.x, e.y, grid);
      const gd = isFinite(bfs.dist[ci]) ? bfs.dist[ci] * grid.cell : 5000;
      return gd * 0.58 + dist(you, e) * 0.42;
    }

    let target = null;
    let bestEnemyScore = Infinity;
    let currentTarget = null;
    for (let i = 0; i < enemies.length; i++) {
      const e = enemies[i];
      const s = enemyScore(e);
      if (e.id === M.targetId) currentTarget = e;
      if (s < bestEnemyScore) {
        bestEnemyScore = s;
        target = e;
      }
    }
    if (currentTarget && enemyScore(currentTarget) <= bestEnemyScore * 1.35) {
      target = currentTarget;
    }
    if (target) M.targetId = target.id;
    else M.targetId = null;

    let chosenPickup = null;
    const pickups = state.pickups || [];
    if (env.powerupsEnabled && env.powerups && env.powerups.enabled !== false && pickups.length > 0) {
      let bestPickupScore = -1e9;
      for (let i = 0; i < pickups.length; i++) {
        const p = pickups[i];
        let value = 0;

        if (p.type === 'shield') {
          if ((you.shield || 0) > 0) continue;
          value = 220;
        } else {
          if (you.weapon) continue;
          if (p.type === 'frag') value = 155;
          else if (p.type === 'laser') value = 150;
          else if (p.type === 'homing') value = 138;
          else if (p.type === 'shotgun') value = 132;
          else value = 100;
        }

        const ci = cellIdx(p.x, p.y, grid);
        const gd = isFinite(bfs.dist[ci]) ? bfs.dist[ci] * grid.cell : 5000;
        let score = value - gd * 0.36 - dist(you, p) * 0.22;
        if (p.life < 150) score -= 25;
        if (target && dist(you, target) < 90 && p.type !== 'shield') score -= 45;

        if (score > bestPickupScore) {
          bestPickupScore = score;
          chosenPickup = p;
        }
      }
    }

    const bulletList = state.bullets || [];
    const preds = [];
    for (let i = 0; i < bulletList.length; i++) {
      const b = bulletList[i];
      if (!b) continue;
      if (b.life && b.age > b.life) continue;
      preds.push({ b: b, arr: predictBullet(b, 22, walls) });
    }

    let urgent = false;
    for (let i = 0; i < preds.length; i++) {
      const pr = preds[i];
      const b = pr.b;
      for (let f = 1; f <= 8 && f < pr.arr.length; f++) {
        if (ownSafeAt(b, you, f, env)) continue;
        const cx = you.x + (you.vx || 0) * f;
        const cy = you.y + (you.vy || 0) * f;
        const d = distXY(cx, cy, pr.arr[f].x, pr.arr[f].y);
        if (d < tankR + (b.r || 3) + 8) {
          urgent = true;
          break;
        }
      }
      if (urgent) break;
    }

    const weaponType = you.weapon ? you.weapon.type : null;
    let targetDist = Infinity;
    let targetVisible = false;
    let aimAngle = null;

    if (target) {
      targetDist = dist(you, target);
      targetVisible = lineClear(you.x, you.y, target.x, target.y, 4, walls);
      const vel = M.vel[target.id] || { vx: 0, vy: 0 };
      let leadTime = 0;
      if (weaponType === 'laser' || weaponType === 'homing') leadTime = 0;
      else if (weaponType === 'frag') leadTime = targetDist / 3.0;
      else if (weaponType === 'shotgun') leadTime = targetDist / 4.2;
      else leadTime = targetDist / 3.4;

      const px = target.x + vel.vx * leadTime;
      const py = target.y + vel.vy * leadTime;
      aimAngle = Math.atan2(py - you.y, px - you.x);
    }

    let aimDiff = aimAngle === null ? 999 : Math.abs(angleDiff(aimAngle, you.angle));
    let fire = false;
    let cooldown = fcool;
    if (weaponType === 'shotgun') {
      cooldown = (env.powerups && env.powerups.shotgunCooldown) || 16;
    }
    const cooldownOK = frame - M.lastFireFrame >= cooldown;

    function markFire() {
      fire = true;
      M.lastFireFrame = frame;
    }

    if (weaponType === 'frag') {
      if (you.weapon.armed) {
        let fragBullet = null;
        for (let i = 0; i < bulletList.length; i++) {
          const b = bulletList[i];
          if (b.kind === 'frag' && b.owner === you.id) {
            fragBullet = b;
            break;
          }
        }
        if (fragBullet && (you.weapon.armAge || 0) >= 8 && cooldownOK) {
          const dSelf = dist(fragBullet, you);
          let dEnemy = 9999;
          for (let i = 0; i < enemies.length; i++) {
            const d = dist(fragBullet, enemies[i]);
            if (d < dEnemy) dEnemy = d;
          }
          if (dSelf > 110 && dEnemy < 90 && dSelf > dEnemy + 45 &&
              !fragSelfDanger(fragBullet, you)) {
            markFire();
          }
        }
      } else {
        if (target && targetVisible && aimAngle !== null && cooldownOK &&
            aimDiff < 0.115 && targetDist > 55 && targetDist < 330) {
          markFire();
        }
      }
    } else if (weaponType === 'laser') {
      if (target && aimAngle !== null && cooldownOK && aimDiff < 0.085) {
        const lr = laserCheck(you.x, you.y, you.angle, you.id, allTanks, walls, env);
        if (lr.hit === 'enemy') markFire();
      }
    } else if (weaponType === 'shotgun') {
      if (target && targetVisible && aimAngle !== null && cooldownOK &&
          aimDiff < 0.13 && targetDist < 240 &&
          shotgunSafe(you, walls, env)) {
        markFire();
      }
    } else if (weaponType === 'homing') {
      if (target && targetVisible && aimAngle !== null && cooldownOK &&
          aimDiff < 0.115 && targetDist > 155 && targetDist < 560) {
        markFire();
      }
    } else {
      const myBullets = typeof you.bullets === 'number' ? you.bullets : 0;
      if (target && targetVisible && aimAngle !== null && cooldownOK &&
          aimDiff < 0.09 && myBullets < bmax &&
          targetDist > 38 && targetDist < 720 &&
          normalShotSafe(you, you.angle, walls, env)) {
        markFire();
      }
    }

    let moveGoal = { x: arena.width * 0.5, y: arena.height * 0.5 };

    if (target) {
      if (targetVisible) {
        if (targetDist > 235) {
          moveGoal = { x: target.x, y: target.y };
        } else if (targetDist < 95) {
          const dx = you.x - target.x;
          const dy = you.y - target.y;
          const dd = Math.max(0.001, Math.sqrt(dx * dx + dy * dy));
          moveGoal = { x: you.x + (dx / dd) * 120, y: you.y + (dy / dd) * 120 };
        } else {
          const dx = target.x - you.x;
          const dy = target.y - you.y;
          const dd = Math.max(0.001, Math.sqrt(dx * dx + dy * dy));
          const px = -dy / dd;
          const py = dx / dd;
          const g1 = { x: you.x + px * 95, y: you.y + py * 95 };
          const g2 = { x: you.x - px * 95, y: you.y - py * 95 };
          const c1 = lineClear(you.x, you.y, g1.x, g1.y, tankR + 1, walls);
          const c2 = lineClear(you.x, you.y, g2.x, g2.y, tankR + 1, walls);
          if (c1 && (!c2 || (frame & 4))) moveGoal = g1;
          else if (c2) moveGoal = g2;
          else moveGoal = { x: target.x, y: target.y };
        }
      } else {
        moveGoal = { x: target.x, y: target.y };
      }
    }

    if (chosenPickup && !urgent) {
      const pd = dist(you, chosenPickup);
      const td = target ? dist(you, target) : 9999;
      if (!target || pd < 65 || td > 115 || chosenPickup.type === 'shield') {
        moveGoal = { x: chosenPickup.x, y: chosenPickup.y };
      }
    }

    moveGoal.x = clamp(moveGoal.x, tankR + 4, arena.width - tankR - 4);
    moveGoal.y = clamp(moveGoal.y, tankR + 4, arena.height - tankR - 4);

    let waypoint = { x: moveGoal.x, y: moveGoal.y };
    if (!lineClear(you.x, you.y, waypoint.x, waypoint.y, tankR + 1, walls)) {
      const wp = pathToPoint(waypoint.x, waypoint.y, you, grid, bfs, walls, tankR);
      if (wp) waypoint = { x: wp.x, y: wp.y };
      else waypoint = { x: you.x, y: you.y };
    }

    if (frame - M.stuckFrame >= 60) {
      const moved = distXY(you.x, you.y, M.stuckX, M.stuckY);
      if (M.stuckFrame > 0 && moved < 14) {
        M.stuckUntil = frame + 120;
        M.stuckDir = ((frame >> 2) % 2) ? 1 : -1;
      }
      M.stuckFrame = frame;
      M.stuckX = you.x;
      M.stuckY = you.y;
    }

    if (!urgent && M.stuckUntil > frame) {
      if (waypoint.x === you.x && waypoint.y === you.y) {
        const a = Math.atan2(moveGoal.y - you.y, moveGoal.x - you.x) + M.stuckDir * Math.PI / 2;
        const nx = you.x + Math.cos(a) * grid.cell * 0.75;
        const ny = you.y + Math.sin(a) * grid.cell * 0.75;
        if (nx > tankR && nx < arena.width - tankR && ny > tankR && ny < arena.height - tankR) {
          waypoint = { x: nx, y: ny };
        }
      }
    }

    const moveAngle = Math.atan2(waypoint.y - you.y, waypoint.x - you.x);
    let faceAngle = moveAngle;
    if (target && aimAngle !== null && (targetVisible || weaponType !== null) && targetDist < 540) {
      faceAngle = aimAngle;
    }

    const actions = [];
    const trans = [1, 0, -1];
    const turns = [-1, 0, 1];
    for (let ti = 0; ti < trans.length; ti++) {
      for (let ri = 0; ri < turns.length; ri++) {
        actions.push({
          up: trans[ti] > 0,
          down: trans[ti] < 0,
          left: turns[ri] < 0,
          right: turns[ri] > 0
        });
      }
    }

    let bestAction = actions[0];
    let bestScore = -1e15;

    for (let ai2 = 0; ai2 < actions.length; ai2++) {
      const action = actions[ai2];
      const sim = simulateTank(you, action, 18, 4, tankR, walls, env);
      let sc = 0;

      for (let pi = 0; pi < preds.length; pi++) {
        const pr = preds[pi];
        const b = pr.b;
        const br = b.r || 3;
        const hitD = tankR + br;

        for (let f = 1; f < sim.path.length && f < pr.arr.length; f++) {
          if (ownSafeAt(b, you, f, env)) continue;
          const d = distXY(sim.path[f].x, sim.path[f].y, pr.arr[f].x, pr.arr[f].y);
          if (d < hitD + 1) {
            sc -= 7200 / (f + 1);
          } else if (d < hitD + 10) {
            sc -= (hitD + 10 - d) * 55 / (f + 1);
          }
          if (b.kind === 'homing' && b.targetId === you.id && (b.age || 0) + f >= 36) {
            sc -= 140 / (f + 1);
          }
        }
      }

      if (sim.hit) sc -= 420;

      const d0 = dist(you, waypoint);
      const d1 = dist(sim.end, waypoint);
      sc += (d0 - d1) * 16;

      sc -= Math.abs(angleDiff(faceAngle, sim.end.angle)) * 14;
      sc += Math.sqrt(sim.end.vx * sim.end.vx + sim.end.vy * sim.end.vy) * 2;

      for (let ei = 0; ei < enemies.length; ei++) {
        const e = enemies[ei];
        for (let f = 0; f < sim.path.length; f += 2) {
          const d = distXY(sim.path[f].x, sim.path[f].y, e.x, e.y);
          if (d < 17) sc -= 110;
          else if (d < 27) sc -= 20;
        }
      }

      if (M.stuckUntil > frame) {
        if (action.left && M.stuckDir < 0) sc += 70;
        if (action.right && M.stuckDir > 0) sc += 70;
        if (action.up || action.down) sc -= 18;
      }

      const endWall = minWallDist(sim.end.x, sim.end.y, walls);
      if (endWall < tankR + 2) sc -= 90;
      if (sim.end.x < tankR || sim.end.x > arena.width - tankR ||
          sim.end.y < tankR || sim.end.y > arena.height - tankR) {
        sc -= 600;
      }

      if (sc > bestScore) {
        bestScore = sc;
        bestAction = action;
      }
    }

    return {
      up: !!bestAction.up,
      down: !!bestAction.down,
      left: !!bestAction.left,
      right: !!bestAction.right,
      fire: !!fire
    };
  } catch (e) {
    return nop();
  }
}
