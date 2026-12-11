// ================= Tank Trouble V2 (PowerUp) AI =================
// 同步返回 {up,down,left,right,fire}

let MEM = {
  round: -1,
  grid: null,
  lastFire: -100000,
  hist: {},
  stuck: { x: 0, y: 0, f: 0, n: 0, escapeUntil: 0, dir: 1 },
  lastMove: null
};

const _PI2 = Math.PI * 2;

function ai(state) {
  try { return _aiMain(state); }
  catch (e) { return { up: false, down: false, left: false, right: false, fire: false }; }
}

/* ---------------- 基础工具 ---------------- */

function _nrm(a) {
  a %= _PI2;
  if (a > Math.PI) a -= _PI2;
  else if (a < -Math.PI) a += _PI2;
  return a;
}
function _cl(v, a, b) { return v < a ? a : (v > b ? b : v); }
function _hyp(x, y) { return Math.sqrt(x * x + y * y); }

function _circleRect(cx, cy, r, w) {
  let px = cx, py = cy;
  if (px < w.x) px = w.x; else if (px > w.x + w.w) px = w.x + w.w;
  if (py < w.y) py = w.y; else if (py > w.y + w.h) py = w.y + w.h;
  const dx = cx - px, dy = cy - py;
  return dx * dx + dy * dy < r * r;
}

function _hitWall(cx, cy, r, walls) {
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    if (cx < w.x - r || cx > w.x + w.w + r || cy < w.y - r || cy > w.y + w.h + r) continue;
    if (_circleRect(cx, cy, r, w)) return true;
  }
  return false;
}

function _losClear(x1, y1, x2, y2, r, walls) {
  const dx = x2 - x1, dy = y2 - y1;
  const l2 = dx * dx + dy * dy;
  if (l2 < 4) return true;
  const len = Math.sqrt(l2);
  const steps = Math.ceil(len / 4);
  for (let i = 1; i <= steps; i++) {
    const t = i / steps;
    const px = x1 + dx * t, py = y1 + dy * t;
    for (let k = 0; k < walls.length; k++) {
      const w = walls[k];
      if (px < w.x - r || px > w.x + w.w + r || py < w.y - r || py > w.y + w.h + r) continue;
      if (_circleRect(px, py, r, w)) return false;
    }
  }
  return true;
}

/* ---------------- 通行网格 + BFS ---------------- */

function _buildGrid(state) {
  const env = state.env || {};
  const arena = state.arena || {};
  const cell = env.cell || 80;
  const W = arena.width || 720, H = arena.height || 480;
  const nx = Math.max(2, Math.round(W / cell));
  const ny = Math.max(2, Math.round(H / cell));
  const walls = arena.walls || [];
  const R = Math.max(10, (env.tankR || 9) + 1.5);
  const n = nx * ny;
  const walk = new Uint8Array(n);
  for (let j = 0; j < ny; j++) {
    for (let i = 0; i < nx; i++) {
      const cx = (i + 0.5) * cell, cy = (j + 0.5) * cell;
      walk[j * nx + i] = _hitWall(cx, cy, R, walls) ? 0 : 1;
    }
  }
  const edge = new Uint8Array(n * 4);
  const DX = [1, 0, -1, 0], DY = [0, 1, 0, -1];
  for (let j = 0; j < ny; j++) {
    for (let i = 0; i < nx; i++) {
      const c = j * nx + i;
      if (!walk[c]) continue;
      const x1 = (i + 0.5) * cell, y1 = (j + 0.5) * cell;
      for (let d = 0; d < 4; d++) {
        const ni = i + DX[d], nj = j + DY[d];
        if (ni < 0 || nj < 0 || ni >= nx || nj >= ny) continue;
        const nc = nj * nx + ni;
        if (!walk[nc]) continue;
        const x2 = (ni + 0.5) * cell, y2 = (nj + 0.5) * cell;
        edge[c * 4 + d] = _losClear(x1, y1, x2, y2, R, walls) ? 1 : 0;
      }
    }
  }
  return {
    nx: nx, ny: ny, cell: cell, walk: walk, edge: edge, DX: DX, DY: DY, R: R,
    cellOf: function (x, y) {
      let i = Math.floor(x / cell); if (i < 0) i = 0; else if (i >= nx) i = nx - 1;
      let j = Math.floor(y / cell); if (j < 0) j = 0; else if (j >= ny) j = ny - 1;
      return j * nx + i;
    },
    center: function (idx) {
      const i = idx % nx, j = Math.floor(idx / nx);
      return { x: (i + 0.5) * cell, y: (j + 0.5) * cell };
    }
  };
}

function _bfs(G, src) {
  const n = G.nx * G.ny;
  const dist = new Int32Array(n); dist.fill(-1);
  const parent = new Int32Array(n); parent.fill(-1);
  const q = new Int32Array(n);
  let head = 0, tail = 0;
  let s = src;
  if (s < 0 || s >= n || !G.walk[s]) {
    let best = -1, bd = 1e9;
    const si = ((s < 0 ? 0 : s) % G.nx), sj = Math.floor((s < 0 ? 0 : s) / G.nx);
    for (let dj = -3; dj <= 3; dj++) for (let di = -3; di <= 3; di++) {
      const ni = si + di, nj = sj + dj;
      if (ni < 0 || nj < 0 || ni >= G.nx || nj >= G.ny) continue;
      const c = nj * G.nx + ni;
      if (!G.walk[c]) continue;
      const d = di * di + dj * dj;
      if (d < bd) { bd = d; best = c; }
    }
    if (best < 0) return { dist: dist, parent: parent, src: s, ok: false };
    s = best;
  }
  dist[s] = 0;
  q[tail++] = s;
  while (head < tail) {
    const c = q[head++];
    const i = c % G.nx, j = Math.floor(c / G.nx);
    const base = c * 4;
    for (let d = 0; d < 4; d++) {
      if (!G.edge[base + d]) continue;
      const ni = i + G.DX[d], nj = j + G.DY[d];
      const nc = nj * G.nx + ni;
      if (dist[nc] !== -1) continue;
      dist[nc] = dist[c] + 1;
      parent[nc] = c;
      q[tail++] = nc;
    }
  }
  return { dist: dist, parent: parent, src: s, ok: true };
}

function _waypoint(you, goal, G, B, walls) {
  const gIdx = G.cellOf(goal.x, goal.y);
  if (gIdx === B.src) return { x: goal.x, y: goal.y };
  let target = gIdx;
  if (B.dist[target] < 0) {
    let bestC = -1, bd = 1e18;
    const gi = gIdx % G.nx, gj = Math.floor(gIdx / G.nx);
    for (let dj = -1; dj <= 1; dj++) for (let di = -1; di <= 1; di++) {
      const ni = gi + di, nj = gj + dj;
      if (ni < 0 || nj < 0 || ni >= G.nx || nj >= G.ny) continue;
      const c = nj * G.nx + ni;
      if (B.dist[c] < 0) continue;
      const ctr = G.center(c);
      const d = _hyp(ctr.x - goal.x, ctr.y - goal.y);
      if (d < bd) { bd = d; bestC = c; }
    }
    if (bestC < 0) return { x: goal.x, y: goal.y };
    target = bestC;
  }
  const path = [];
  let c = target, guard = 0;
  while (c !== -1 && guard++ < 500) {
    path.push(c);
    if (c === B.src) break;
    c = B.parent[c];
  }
  if (path.length === 0) return { x: goal.x, y: goal.y };
  if (path[path.length - 1] !== B.src) return { x: goal.x, y: goal.y };
  path.reverse();
  if (path.length <= 1) return { x: goal.x, y: goal.y };
  let pick = 1;
  const lim = Math.min(path.length - 1, 7);
  for (let i = 1; i <= lim; i++) {
    const ctr = G.center(path[i]);
    const dd = _hyp(ctr.x - you.x, ctr.y - you.y);
    if (dd < 14) continue;
    if (_losClear(you.x, you.y, ctr.x, ctr.y, 10, walls)) pick = i;
    else break;
  }
  return G.center(path[pick]);
}

function _fleeTarget(G, B, threatCell) {
  const B2 = _bfs(G, threatCell);
  const n = G.nx * G.ny;
  let best = -1, bs = -1e18;
  for (let c = 0; c < n; c++) {
    if (B.dist[c] < 0) continue;
    const d2 = B2.dist[c];
    if (d2 < 0) continue;
    const sc = d2 - 0.6 * B.dist[c];
    if (sc > bs) { bs = sc; best = c; }
  }
  if (best < 0) return null;
  return G.center(best);
}

/* ---------------- 子弹预测 / 坦克模拟 / 射线 ---------------- */

function _predictBullet(b, horizon, walls) {
  let x = b.x, y = b.y, vx = b.vx, vy = b.vy;
  const r = b.r || 3;
  const out = [];
  for (let f = 1; f <= horizon; f++) {
    x += vx; y += vy;
    for (let k = 0; k < walls.length; k++) {
      const w = walls[k];
      if (x <= w.x - r || x >= w.x + w.w + r || y <= w.y - r || y >= w.y + w.h + r) continue;
      const ex = w.x - r, ey = w.y - r, ew = w.w + 2 * r, eh = w.h + 2 * r;
      const p1 = x - ex, p2 = ex + ew - x, p3 = y - ey, p4 = ey + eh - y;
      const m = Math.min(p1, p2, p3, p4);
      if (m === p1) { x = ex - 0.1; vx = -vx; }
      else if (m === p2) { x = ex + ew + 0.1; vx = -vx; }
      else if (m === p3) { y = ey - 0.1; vy = -vy; }
      else { y = ey + eh + 0.1; vy = -vy; }
      break;
    }
    if ((f & 1) === 0) out.push([x, y]);
  }
  return out;
}

function _simTank(you, act, frames, walls, env, tankR) {
  let x = you.x, y = you.y, ang = you.angle;
  let vx = you.vx || 0, vy = you.vy || 0;
  const acc = env.acc || 0.22, fric = env.fric || 0.9;
  const vmax = env.vmax || 2.4, turn = env.turn || 0.055;
  const out = [];
  for (let f = 1; f <= frames; f++) {
    if (act.up) { vx += Math.cos(ang) * acc; vy += Math.sin(ang) * acc; }
    if (act.down) { vx -= Math.cos(ang) * acc; vy -= Math.sin(ang) * acc; }
    if (act.left) ang -= turn;
    if (act.right) ang += turn;
    vx *= fric; vy *= fric;
    const sp = Math.sqrt(vx * vx + vy * vy);
    if (sp > vmax) { const k = vmax / sp; vx *= k; vy *= k; }
    const nx = x + vx, ny = y + vy;
    if (!_hitWall(nx, ny, tankR, walls)) { x = nx; y = ny; }
    else if (!_hitWall(x + vx, y, tankR, walls)) { x += vx; vy *= -0.2; }
    else if (!_hitWall(x, y + vy, tankR, walls)) { y += vy; vx *= -0.2; }
    else { vx *= -0.2; vy *= -0.2; }
    if ((f & 1) === 0) out.push([x, y]);
  }
  return out;
}

function _threats(bullets, you, tankR, walls, horizon) {
  const out = [];
  for (let i = 0; i < bullets.length; i++) {
    const b = bullets[i];
    if (b.owner === you.id) {
      let safe = 0;
      if (b.kind === 'normal' || b.kind === 'frag') safe = 20;
      else if (b.kind === 'shotgun') safe = 16;
      else if (b.kind === 'homing') safe = 36;
      if (b.age < safe) continue;
    }
    const dx = b.x - you.x, dy = b.y - you.y;
    if (dx * dx + dy * dy > 400 * 400) continue;
    const traj = _predictBullet(b, horizon, walls);
    let minClear = 1e9;
    for (let k = 0; k < traj.length; k++) {
      const d = _hyp(traj[k][0] - you.x, traj[k][1] - you.y) - tankR - (b.r || 3);
      if (d < minClear) minClear = d;
    }
    if (minClear < 22) out.push({ b: b, traj: traj });
  }
  return out;
}

function _traceRay(sx, sy, ang, walls, tanks, selfId, maxDist, maxBounces, selfR, enemyR, step) {
  let px = sx, py = sy;
  let dx = Math.cos(ang), dy = Math.sin(ang);
  let bounces = 0, dist = 0, guard = 0;
  const maxSteps = Math.ceil(maxDist / step) + 60;
  while (dist < maxDist && guard++ < maxSteps) {
    const nx = px + dx * step, ny = py + dy * step;
    let hw = null;
    for (let k = 0; k < walls.length; k++) {
      const w = walls[k];
      if (nx > w.x && nx < w.x + w.w && ny > w.y && ny < w.y + w.h) { hw = w; break; }
    }
    if (hw) {
      bounces++;
      if (bounces > maxBounces) return { result: 'wall' };
      if (px <= hw.x || px >= hw.x + hw.w) {
        dx = -dx;
        px = dx > 0 ? hw.x - 0.5 : hw.x + hw.w + 0.5;
        py = ny;
      } else {
        dy = -dy;
        py = dy > 0 ? hw.y - 0.5 : hw.y + hw.h + 0.5;
        px = nx;
      }
      continue;
    }
    px = nx; py = ny; dist += step;
    for (let k = 0; k < tanks.length; k++) {
      const t = tanks[k];
      if (!t.alive) continue;
      const ddx = px - t.x, ddy = py - t.y;
      const rr = (t.id === selfId) ? selfR : enemyR;
      if (ddx * ddx + ddy * ddy < rr * rr) {
        if (t.id === selfId) {
          if (bounces >= 1) return { result: 'self' };
        } else {
          return { result: 'enemy', id: t.id };
        }
      }
    }
  }
  return { result: 'none' };
}

function _pickAim(you, enemies, walls, hist, tankR) {
  let best = null, bestScore = 1e18;
  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    const dx = e.x - you.x, dy = e.y - you.y;
    const d = Math.sqrt(dx * dx + dy * dy);
    if (d > 500) continue;
    if (!_losClear(you.x, you.y, e.x, e.y, 2.2, walls)) continue;
    let lx = e.x, ly = e.y;
    const h = hist[e.id];
    if (h && (Math.abs(h.vx) > 0.05 || Math.abs(h.vy) > 0.05)) {
      const tt = _cl(d / 3.4, 0, 22);
      const tx = e.x + h.vx * tt, ty = e.y + h.vy * tt;
      if (_losClear(you.x, you.y, tx, ty, 2.2, walls)) { lx = tx; ly = ty; }
    }
    if (d < bestScore) { bestScore = d; best = { tgt: e, x: lx, y: ly, dist: d }; }
  }
  return best;
}

function _dodge(you, threats, goal, walls, env, tankR) {
  const CANDS = [
    { up: true, down: false, left: false, right: false },
    { up: true, down: false, left: true, right: false },
    { up: true, down: false, left: false, right: true },
    { up: false, down: true, left: false, right: false },
    { up: false, down: true, left: true, right: false },
    { up: false, down: true, left: false, right: true },
    { up: false, down: false, left: true, right: false },
    { up: false, down: false, left: false, right: true },
    { up: false, down: false, left: false, right: false }
  ];
  const gdx = goal.x - you.x, gdy = goal.y - you.y;
  const gl = _hyp(gdx, gdy) || 1;
  let best = null, bestScore = -1e18;
  for (let ci = 0; ci < CANDS.length; ci++) {
    const c = CANDS[ci];
    const traj = _simTank(you, c, 22, walls, env, tankR);
    let minClear = 1e9;
    for (let ti = 0; ti < threats.length; ti++) {
      const th = threats[ti];
      const tr = th.traj, lim = Math.min(tr.length, traj.length);
      for (let k = 0; k < lim; k++) {
        const dx = traj[k][0] - tr[k][0], dy = traj[k][1] - tr[k][1];
        const d = Math.sqrt(dx * dx + dy * dy) - tankR - (th.b.r || 3);
        if (d < minClear) minClear = d;
      }
    }
    const last = traj[traj.length - 1];
    const prog = ((last[0] - you.x) * gdx + (last[1] - you.y) * gdy) / gl;
    let sc = Math.min(minClear, 22) + prog * 0.9;
    if (MEM.lastMove && MEM.lastMove.up === c.up && MEM.lastMove.down === c.down &&
        MEM.lastMove.left === c.left && MEM.lastMove.right === c.right) sc += 1.2;
    if (sc > bestScore) { bestScore = sc; best = c; }
  }
  return best;
}

/* ---------------- 主逻辑 ---------------- */

function _aiMain(state) {
  const env = state.env || {};
  const you = state.you;
  if (!you || !you.alive) return { up: false, down: false, left: false, right: false, fire: false };
  const frame = state.frame | 0;

  if (MEM.round !== state.round) {
    MEM.round = state.round;
    MEM.grid = null;
    MEM.lastFire = -100000;
    MEM.hist = {};
    MEM.stuck = { x: you.x, y: you.y, f: frame, n: 0, escapeUntil: 0, dir: 1 };
    MEM.lastMove = null;
  }

  const walls = (state.arena && state.arena.walls) || [];
  const tanks = state.tanks || [];
  const bullets = state.bullets || [];
  const pickups = state.pickups || [];
  const tankR = env.tankR || 9;
  const bmax = env.bmax || 5;

  // ---- 敌方速度估计 ----
  const hist = MEM.hist;
  for (let i = 0; i < tanks.length; i++) {
    const t = tanks[i];
    if (t.isYou || !t.alive) continue;
    const h = hist[t.id];
    if (!h) { hist[t.id] = { x: t.x, y: t.y, f: frame, vx: 0, vy: 0 }; continue; }
    const df = frame - h.f;
    if (df > 0 && df <= 36) {
      h.vx = _cl((t.x - h.x) / df, -4, 4);
      h.vy = _cl((t.y - h.y) / df, -4, 4);
      h.x = t.x; h.y = t.y; h.f = frame;
    }
  }
  for (const k in hist) {
    let alive = false;
    for (let i = 0; i < tanks.length; i++) { if (tanks[i].id === k && tanks[i].alive) { alive = true; break; } }
    if (!alive) delete hist[k];
  }

  const G = MEM.grid || (MEM.grid = _buildGrid(state));
  const srcIdx = G.cellOf(you.x, you.y);
  const B = _bfs(G, srcIdx);

  const enemies = [];
  for (let i = 0; i < tanks.length; i++) {
    const t = tanks[i];
    if (!t.isYou && t.alive) enemies.push(t);
  }

  const threats = _threats(bullets, you, tankR, walls, 22);
  const inDanger = threats.length > 0;
  const aim = _pickAim(you, enemies, walls, hist, tankR);

  // ---- 开火决策 ----
  let fire = false;
  const w = you.weapon || null;

  if (w && w.type === 'laser') {
    const mx = you.x + Math.cos(you.angle) * 13;
    const my = you.y + Math.sin(you.angle) * 13;
    const tr = _traceRay(mx, my, you.angle, walls, tanks, you.id, 900, 4, 13, 10, 2.5);
    if (tr && tr.result === 'enemy') fire = true;
  } else if (w && w.type === 'frag') {
    if (!w.armed) {
      if (aim && aim.dist < 550) {
        const e = Math.abs(_nrm(Math.atan2(aim.y - you.y, aim.x - you.x) - you.angle));
        const aheadX = you.x + Math.cos(you.angle) * 130;
        const aheadY = you.y + Math.sin(you.angle) * 130;
        if (e < 1.0 && _losClear(you.x, you.y, aheadX, aheadY, 8, walls)) fire = true;
      }
    } else {
      const armAge = (w.armAge || 0);
      if (armAge >= 8) {
        let fb = null;
        for (let i = 0; i < bullets.length; i++) {
          const b = bullets[i];
          if (b.owner === you.id && b.kind === 'frag') { fb = b; break; }
        }
        if (fb) {
          const dSelf = _hyp(fb.x - you.x, fb.y - you.y);
          let dEnemy = 1e9;
          for (let i = 0; i < enemies.length; i++) {
            const d = _hyp(fb.x - enemies[i].x, fb.y - enemies[i].y);
            if (d < dEnemy) dEnemy = d;
          }
          if (dSelf > 95 && dEnemy < 70) fire = true;
        }
      }
    }
  } else if (w && w.type === 'homing') {
    if (aim && aim.dist < 340) {
      const e = Math.abs(_nrm(Math.atan2(aim.y - you.y, aim.x - you.x) - you.angle));
      if (e < 0.5) fire = true;
    }
  } else if (w && w.type === 'shotgun') {
    if (aim && aim.dist > 75 && aim.dist < 260) {
      const e = Math.abs(_nrm(Math.atan2(aim.y - you.y, aim.x - you.x) - you.angle));
      if (e < 0.32 && _losClear(you.x, you.y, aim.x, aim.y, 2, walls)) fire = true;
    }
  } else if (!w) {
    if (you.bullets < bmax && (frame - MEM.lastFire) >= 12 && aim && aim.dist < 320) {
      const e = Math.abs(_nrm(Math.atan2(aim.y - you.y, aim.x - you.x) - you.angle));
      if (e < 0.115) fire = true;
    }
  }
  if (fire) MEM.lastFire = frame;

  // ---- 追踪弹逃逸目标 ----
  let fleeGoal = null;
  for (let i = 0; i < bullets.length; i++) {
    const b = bullets[i];
    if (b.kind !== 'homing' || b.targetId !== you.id) continue;
    if (b.age < 36) continue;
    if (_hyp(b.x - you.x, b.y - you.y) > 340) continue;
    fleeGoal = _fleeTarget(G, B, G.cellOf(b.x, b.y));
    if (fleeGoal) break;
  }

  // ---- 目标选择 ----
  let goal = null;
  if (fleeGoal) {
    goal = fleeGoal;
  } else {
    let bestP = null, bestPD = 1e9;
    for (let i = 0; i < pickups.length; i++) {
      const p = pickups[i];
      if (p.type === 'shield') {
        if (you.shield > 0) continue;
      } else {
        if (you.weapon) continue; // 手持主动武器时不追其他武器
      }
      const idx = G.cellOf(p.x, p.y);
      const d = B.dist[idx] >= 0 ? B.dist[idx] : 99;
      const sc = d - (p.type === 'shield' ? 1.5 : 0);
      if (sc < bestPD) { bestPD = sc; bestP = p; }
    }
    let bestE = null, bestED = 1e9;
    for (let i = 0; i < enemies.length; i++) {
      const idx = G.cellOf(enemies[i].x, enemies[i].y);
      const d = B.dist[idx] >= 0 ? B.dist[idx] : 99;
      if (d < bestED) { bestED = d; bestE = enemies[i]; }
    }
    if (bestP && (!bestE || bestPD <= bestED + 2)) goal = { x: bestP.x, y: bestP.y };
    else if (bestE) goal = { x: bestE.x, y: bestE.y };
    else if (bestP) goal = { x: bestP.x, y: bestP.y };
  }

  // ---- 朝向 ----
  const engaging = !fleeGoal && !!aim && aim.dist < 340 && (!!w || you.bullets < bmax);
  let desired = you.angle;
  let bias = 'hold';
  if (engaging) {
    desired = Math.atan2(aim.y - you.y, aim.x - you.x);
    if (aim.dist > 210) bias = 'fwd';
    else if (aim.dist < 100) bias = 'back';
    else bias = 'hold';
  } else if (goal) {
    const wp = _waypoint(you, goal, G, B, walls);
    const dx = wp.x - you.x, dy = wp.y - you.y;
    if (dx * dx + dy * dy > 4) desired = Math.atan2(dy, dx);
    bias = 'fwd';
  }

  const err = _nrm(desired - you.angle);
  let dUp = false, dDown = false, dLeft = false, dRight = false;
  if (err > 0.10) dRight = true;
  else if (err < -0.10) dLeft = true;
  if (bias === 'fwd' && Math.abs(err) < 0.95) dUp = true;
  if (bias === 'back' && Math.abs(err) < 1.15) dDown = true;

  // ---- 卡死检测 ----
  const st = MEM.stuck;
  if (frame - st.f >= 60) {
    const moved = _hyp(you.x - st.x, you.y - st.y);
    if (moved < 15 && !inDanger) {
      st.n++;
      st.escapeUntil = frame + 44;
      st.dir = -st.dir;
    } else if (moved >= 15) {
      st.n = 0;
    }
    st.x = you.x; st.y = you.y; st.f = frame;
  }
  if (frame < st.escapeUntil && !inDanger) {
    dUp = false; dDown = true;
    if (st.dir > 0) { dLeft = true; dRight = false; }
    else { dLeft = false; dRight = true; }
  }

  // ---- 保命优先：躲避弹道 ----
  if (inDanger) {
    const g = goal || { x: you.x, y: you.y };
    const d = _dodge(you, threats, g, walls, env, tankR);
    if (d) { dUp = d.up; dDown = d.down; dLeft = d.left; dRight = d.right; }
  }

  MEM.lastMove = { up: dUp, down: dDown, left: dLeft, right: dRight };
  return { up: dUp, down: dDown, left: dLeft, right: dRight, fire: !!fire };
}
