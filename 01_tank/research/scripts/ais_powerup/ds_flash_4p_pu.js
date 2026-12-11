let MEM = { round: -1, lastFrame: -1 };

const TAU = Math.PI * 2;

function normAng(a) {
  while (a > Math.PI) a -= TAU;
  while (a < -Math.PI) a += TAU;
  return a;
}

function dist2(ax, ay, bx, by) {
  const dx = ax - bx, dy = ay - by;
  return dx * dx + dy * dy;
}

function clamp(v, a, b) {
  return v < a ? a : (v > b ? b : v);
}

function circleWallHit(x, y, r, walls, arena) {
  if (x - r < 0 || x + r > arena.width || y - r < 0 || y + r > arena.height) return true;
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    const cx = x < w.x ? w.x : (x > w.x + w.w ? w.x + w.w : x);
    const cy = y < w.y ? w.y : (y > w.y + w.h ? w.y + w.h : y);
    const dx = x - cx, dy = y - cy;
    if (dx * dx + dy * dy < r * r) return true;
  }
  return false;
}

function edgeClear(x1, y1, x2, y2, r, walls, arena) {
  const d = Math.hypot(x2 - x1, y2 - y1);
  const steps = Math.max(2, Math.ceil(d / 3));
  for (let i = 1; i < steps; i++) {
    const t = i / steps;
    if (circleWallHit(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t, r, walls, arena)) return false;
  }
  return true;
}

function lineClear(x1, y1, x2, y2, r, walls, arena) {
  return edgeClear(x1, y1, x2, y2, r, walls, arena);
}

function cellOf(g, x, y) {
  let c = Math.floor(x / g.cell);
  let r = Math.floor(y / g.cell);
  c = clamp(c, 0, g.cols - 1);
  r = clamp(r, 0, g.rows - 1);
  return r * g.cols + c;
}

function nearestPassable(g, x, y) {
  let best = -1, bestD = Infinity;
  for (let i = 0; i < g.nodes.length; i++) {
    const n = g.nodes[i];
    if (!n.pass) continue;
    const d = dist2(n.x, n.y, x, y);
    if (d < bestD) { bestD = d; best = i; }
  }
  return best;
}

function nearestPassableToPointIndex(g, x, y) {
  return nearestPassable(g, x, y);
}

function ensureGrid(mem, state) {
  if (mem.grid) return;
  const arena = state.arena;
  const env = state.env;
  const cell = env.cell || 80;
  const cols = Math.max(1, Math.floor(arena.width / cell));
  const rows = Math.max(1, Math.floor(arena.height / cell));
  const nodes = [];
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      nodes.push({
        c, r,
        x: (c + 0.5) * cell,
        y: (r + 0.5) * cell,
        pass: false,
        adj: []
      });
    }
  }
  const margin = (env.tankR || 9) + 1.5;
  for (let i = 0; i < nodes.length; i++) {
    const n = nodes[i];
    n.pass = !circleWallHit(n.x, n.y, margin, arena.walls, arena);
  }
  const dirs = [[1, 0], [0, 1]];
  for (let i = 0; i < nodes.length; i++) {
    const n = nodes[i];
    if (!n.pass) continue;
    for (let k = 0; k < dirs.length; k++) {
      const dc = dirs[k][0], dr = dirs[k][1];
      const c2 = n.c + dc, r2 = n.r + dr;
      if (c2 < 0 || c2 >= cols || r2 < 0 || r2 >= rows) continue;
      const j = r2 * cols + c2;
      const m = nodes[j];
      if (!m.pass) continue;
      if (edgeClear(n.x, n.y, m.x, m.y, margin, arena.walls, arena)) {
        n.adj.push(j);
        m.adj.push(i);
      }
    }
  }
  mem.grid = { cell, cols, rows, nodes };
}

function runBFS(mem, state) {
  const g = mem.grid;
  if (!g) return null;
  const you = state.you;
  let start = cellOf(g, you.x, you.y);
  if (!g.nodes[start] || !g.nodes[start].pass) start = nearestPassable(g, you.x, you.y);
  const N = g.nodes.length;
  const dist = new Array(N).fill(-1);
  const prev = new Array(N).fill(-1);
  if (start < 0) {
    mem.bfs = { dist, prev, start: -1 };
    return mem.bfs;
  }
  const q = [start];
  dist[start] = 0;
  for (let head = 0; head < q.length; head++) {
    const u = q[head];
    const adj = g.nodes[u].adj;
    for (let i = 0; i < adj.length; i++) {
      const v = adj[i];
      if (dist[v] === -1) {
        dist[v] = dist[u] + 1;
        prev[v] = u;
        q.push(v);
      }
    }
  }
  mem.bfs = { dist, prev, start };
  return mem.bfs;
}

function bfsDistanceToPoint(mem, x, y) {
  const g = mem.grid, bfs = mem.bfs;
  if (!g || !bfs || bfs.start < 0) return -1;
  const idx = nearestPassableToPointIndex(g, x, y);
  if (idx < 0) return -1;
  return bfs.dist[idx];
}

function getWaypointTo(state, tx, ty) {
  const mem = MEM;
  const g = mem.grid, bfs = mem.bfs;
  const you = state.you;
  const arena = state.arena;
  const margin = (state.env.tankR || 9) + 1.0;
  if (edgeClear(you.x, you.y, tx, ty, margin, arena.walls, arena)) {
    return { x: tx, y: ty };
  }
  if (!g || !bfs || bfs.start < 0) return null;
  let tIdx = nearestPassableToPointIndex(g, tx, ty);
  if (tIdx < 0) return null;
  if (bfs.dist[tIdx] < 0) {
    let best = -1, bestD = Infinity;
    for (let i = 0; i < g.nodes.length; i++) {
      if (!g.nodes[i].pass || bfs.dist[i] < 0) continue;
      const d = dist2(g.nodes[i].x, g.nodes[i].y, tx, ty);
      if (d < bestD) { bestD = d; best = i; }
    }
    if (best < 0) return null;
    tIdx = best;
  }
  let cur = tIdx;
  const arr = [];
  let guard = 0;
  while (cur !== -1 && guard++ < 200) {
    arr.push(cur);
    if (cur === bfs.start) break;
    cur = bfs.prev[cur];
  }
  if (arr.length === 0 || arr[arr.length - 1] !== bfs.start) return null;
  arr.reverse();
  const pts = arr.map(i => ({ x: g.nodes[i].x, y: g.nodes[i].y }));
  let wp = pts[0];
  for (let i = pts.length - 1; i >= 0; i--) {
    if (edgeClear(you.x, you.y, pts[i].x, pts[i].y, margin, arena.walls, arena)) {
      wp = pts[i];
      break;
    }
  }
  return wp;
}

function updateEnemies(mem, state) {
  const out = {};
  const vm = state.env.vmax || 2.4;
  for (let i = 0; i < state.tanks.length; i++) {
    const t = state.tanks[i];
    if (!t.alive || t.isYou) continue;
    const old = mem.vel[t.id];
    let vx = 0, vy = 0;
    if (old && state.frame > old.frame) {
      const df = state.frame - old.frame;
      if (df > 0 && df <= 24) {
        vx = (t.x - old.x) / df;
        vy = (t.y - old.y) / df;
      }
    }
    if (old) {
      vx = old.vx * 0.55 + vx * 0.45;
      vy = old.vy * 0.55 + vy * 0.45;
    }
    const sp = Math.hypot(vx, vy);
    if (sp > vm) { vx = vx / sp * vm; vy = vy / sp * vm; }
    out[t.id] = { x: t.x, y: t.y, frame: state.frame, vx, vy };
  }
  mem.vel = out;
}

function aimAtTarget(state, t, speed) {
  const you = state.you;
  const v = (MEM.vel && MEM.vel[t.id]) ? MEM.vel[t.id] : { vx: 0, vy: 0 };
  const dx = t.x - you.x, dy = t.y - you.y;
  const d = Math.hypot(dx, dy);
  const travel = Math.min(Math.max(0, d / (speed || 3.4)), 24);
  const px = t.x + v.vx * travel;
  const py = t.y + v.vy * travel;
  return {
    x: px, y: py,
    angle: Math.atan2(py - you.y, px - you.x),
    dist: d
  };
}

function chooseTarget(state, mem) {
  const g = mem.grid, bfs = mem.bfs;
  let best = null, bestScore = Infinity;
  for (let i = 0; i < state.tanks.length; i++) {
    const t = state.tanks[i];
    if (!t.alive || t.isYou) continue;
    let score;
    if (g && bfs) {
      const idx = nearestPassableToPointIndex(g, t.x, t.y);
      const d = idx >= 0 ? bfs.dist[idx] : -1;
      score = d >= 0 ? d : 1000 + Math.hypot(t.x - state.you.x, t.y - state.you.y) * 0.01;
    } else {
      score = Math.hypot(t.x - state.you.x, t.y - state.you.y) * 0.02;
    }
    if (score < bestScore) { bestScore = score; best = t; }
  }
  return best;
}

function choosePickup(state, mem) {
  if (!state.env.powerupsEnabled || !state.pickups || state.pickups.length === 0) return null;
  if (state.you.weapon) return null;
  const g = mem.grid, bfs = mem.bfs;
  let best = null;
  for (let i = 0; i < state.pickups.length; i++) {
    const p = state.pickups[i];
    if (p.type === 'shield' && state.you.shield > 0) continue;
    let d = 0;
    if (g && bfs) {
      const idx = nearestPassableToPointIndex(g, p.x, p.y);
      d = idx >= 0 ? bfs.dist[idx] : -1;
    }
    if (d < 0 || d >= 999) continue;
    let score = d;
    if (p.type === 'shield' && state.you.shield <= 0) score -= 0.4;
    if (p.life < 150) score += 1.5;
    if (!best || score < best.score) best = { p, score };
  }
  return best ? best.p : null;
}

function chooseCombat(state, target, weapon) {
  if (!target) return null;
  if (weapon && weapon.type === 'laser') return null;
  if (weapon && weapon.type === 'frag' && weapon.armed) return null;
  const you = state.you;
  let speed = state.env.bspd || 3.4;
  if (weapon) {
    if (weapon.type === 'shotgun') speed = 4.2;
    else if (weapon.type === 'frag') speed = 3.0;
    else if (weapon.type === 'homing') speed = 2.9;
    else speed = 3.4;
  }
  const aim = aimAtTarget(state, target, speed);
  let maxR = 420;
  if (weapon && weapon.type === 'homing') maxR = 520;
  if (weapon && weapon.type === 'shotgun') maxR = 330;
  if (weapon && weapon.type === 'frag') maxR = 420;
  if (aim.dist > maxR) return null;
  if (!lineClear(you.x, you.y, aim.x, aim.y, 3.0, state.arena.walls, state.arena)) return null;
  return { target, angle: aim.angle, dist: aim.dist };
}

function idealDistance(weapon) {
  if (!weapon) return 170;
  if (weapon.type === 'shotgun') return 140;
  if (weapon.type === 'frag') return 220;
  if (weapon.type === 'homing') return 260;
  if (weapon.type === 'laser') return 300;
  return 170;
}

function turnToward(act, curAngle, desired, deadzone) {
  const diff = normAng(desired - curAngle);
  if (diff > deadzone) act.right = true;
  else if (diff < -deadzone) act.left = true;
  return diff;
}

function driveToGoal(act, state, mem, goal) {
  const you = state.you;
  const wp = getWaypointTo(state, goal.x, goal.y);
  if (!wp) return;
  const dx = wp.x - you.x, dy = wp.y - you.y;
  const d = Math.hypot(dx, dy);
  if (d < 6) return;
  const desired = Math.atan2(dy, dx);
  const diff = turnToward(act, you.angle, desired, 0.12);
  if (Math.abs(diff) < 0.55 && d > 20) act.up = true;
  if (d < 18) {
    act.up = false;
    const sp = Math.hypot(you.vx, you.vy);
    if (sp > 1.0) act.down = true;
  }
}

function simulateTankAction(you, act, frames, state) {
  const env = state.env;
  const arena = state.arena;
  const r = env.tankR || 9;
  let x = you.x, y = you.y, a = you.angle, vx = you.vx, vy = you.vy;
  const positions = [];
  let collided = false;
  for (let f = 1; f <= frames; f++) {
    if (act.left) a -= env.turn;
    if (act.right) a += env.turn;
    if (act.up) {
      vx += Math.cos(a) * env.acc;
      vy += Math.sin(a) * env.acc;
    }
    if (act.down) {
      vx -= Math.cos(a) * env.acc;
      vy -= Math.sin(a) * env.acc;
    }
    vx *= env.fric;
    vy *= env.fric;
    const sp = Math.hypot(vx, vy);
    if (sp > env.vmax) {
      vx = vx / sp * env.vmax;
      vy = vy / sp * env.vmax;
    }
    const nx = x + vx, ny = y + vy;
    if (!circleWallHit(nx, ny, r, arena.walls, arena)) {
      x = nx; y = ny;
    } else {
      collided = true;
      if (!circleWallHit(nx, y, r, arena.walls, arena)) {
        x = nx; vy *= -0.2;
      } else if (!circleWallHit(x, ny, r, arena.walls, arena)) {
        y = ny; vx *= -0.2;
      } else {
        vx *= -0.2; vy *= -0.2;
      }
    }
    positions.push({ x, y });
  }
  return { positions, collided, angle: a, vx, vy };
}

function predictBulletPath(b, state, horizon) {
  const arena = state.arena;
  const env = state.env;
  const walls = arena.walls;
  const P = env.powerups || {};
  const homingArm = P.homingArmAge != null ? P.homingArmAge : 36;
  const homingTurn = P.homingTurn != null ? P.homingTurn : 0.085;
  let x = b.x, y = b.y, vx = b.vx, vy = b.vy;
  let rw = b.r || 2.5;
  if (b.kind === 'normal') rw = 2.5;
  else if (b.kind === 'frag') rw = 3.5;
  else if (b.kind === 'homing') rw = 3.0;
  else if (b.kind === 'shotgun') rw = 2.2;
  else if (b.kind === 'shrapnel') rw = 2.2;
  const pts = [];
  for (let f = 1; f <= horizon; f++) {
    if (b.kind === 'homing' && b.age + f >= homingArm) {
      let tx, ty;
      if (b.targetId === state.you.id) {
        tx = state.you.x; ty = state.you.y;
      } else {
        const tt = state.tanks.find(t => t.id === b.targetId && t.alive);
        if (tt) { tx = tt.x; ty = tt.y; }
        else { tx = state.you.x; ty = state.you.y; }
      }
      const cur = Math.atan2(vy, vx);
      const want = Math.atan2(ty - y, tx - x);
      let d = normAng(want - cur);
      if (d > homingTurn) d = homingTurn;
      else if (d < -homingTurn) d = -homingTurn;
      const sp = Math.hypot(vx, vy) || 2.9;
      const na = cur + d;
      vx = Math.cos(na) * sp;
      vy = Math.sin(na) * sp;
    }
    for (let s = 0; s < 2; s++) {
      x += vx * 0.5;
      y += vy * 0.5;
      for (let wi = 0; wi < walls.length; wi++) {
        const w = walls[wi];
        const l = w.x - rw, r = w.x + w.w + rw;
        const t = w.y - rw, bo = w.y + w.h + rw;
        if (x > l && x < r && y > t && y < bo) {
          const pl = x - l, pr = r - x, pt = y - t, pb = bo - y;
          const m = Math.min(pl, pr, pt, pb);
          if (m === pl) { x = l; vx = -Math.abs(vx); }
          else if (m === pr) { x = r; vx = Math.abs(vx); }
          else if (m === pt) { y = t; vy = -Math.abs(vy); }
          else { y = bo; vy = Math.abs(vy); }
          break;
        }
      }
      if (x < rw) { x = rw; vx = Math.abs(vx); }
      else if (x > arena.width - rw) { x = arena.width - rw; vx = -Math.abs(vx); }
      if (y < rw) { y = rw; vy = Math.abs(vy); }
      else if (y > arena.height - rw) { y = arena.height - rw; vy = -Math.abs(vy); }
    }
    pts.push({ x, y, f });
  }
  return pts;
}

function buildThreats(state, you, env) {
  const out = [];
  for (let i = 0; i < state.bullets.length; i++) {
    const b = state.bullets[i];
    if (b.life <= 0 || b.age >= b.life) continue;
    const horizon = Math.min(60, b.life - b.age);
    if (horizon <= 0) continue;
    const pts = predictBulletPath(b, state, horizon);
    if (pts.length) out.push({ b, pts, hitR: (env.tankR || 9) + b.r });
  }
  return out;
}

function isSelfSafe(b, age, myId, env) {
  if (b.owner !== myId) return false;
  const P = env.powerups || {};
  if (b.kind === 'normal') return age < (env.selfSafe != null ? env.selfSafe : 20);
  if (b.kind === 'frag') return age < (env.selfSafe != null ? env.selfSafe : 20);
  if (b.kind === 'shotgun') return age < (P.shotgunSelfSafe != null ? P.shotgunSelfSafe : 16);
  if (b.kind === 'homing') return age < (P.homingArmAge != null ? P.homingArmAge : 36);
  return false;
}

function earliestHit(threats, you, env) {
  let best = null;
  for (let i = 0; i < threats.length; i++) {
    const th = threats[i];
    const b = th.b;
    for (let j = 0; j < th.pts.length; j++) {
      const p = th.pts[j];
      const age = b.age + p.f;
      if (isSelfSafe(b, age, you.id, env)) continue;
      const d = Math.hypot(p.x - you.x, p.y - you.y);
      if (d < th.hitR + 1.5) {
        if (!best || p.f < best.time) best = { time: p.f, threat: th, x: p.x, y: p.y };
        break;
      }
    }
  }
  return best;
}

function chooseEvasive(state, threats, earliest, mem) {
  const eTime = earliest ? earliest.time : 0;
  const horizon = Math.min(52, Math.max(18, eTime + 10));
  const cands = [
    { up: true, left: false, right: false },
    { up: true, left: true, right: false },
    { up: true, left: false, right: true },
    { down: true, left: false, right: false },
    { down: true, left: true, right: false },
    { down: true, left: false, right: true },
    { up: false, left: true, right: false },
    { up: false, left: false, right: true },
    { up: false, left: false, right: false }
  ];
  let best = null, bestScore = -Infinity;
  for (let ci = 0; ci < cands.length; ci++) {
    const c = cands[ci];
    const sim = simulateTankAction(state.you, c, horizon, state);
    let minClear = 999;
    let dangerScore = 0;
    for (let f = 1; f <= horizon; f++) {
      const pos = sim.positions[f - 1];
      for (let ti = 0; ti < threats.length; ti++) {
        const th = threats[ti];
        if (f > th.pts.length) continue;
        const p = th.pts[f - 1];
        const age = th.b.age + f;
        if (isSelfSafe(th.b, age, state.you.id, state.env)) continue;
        const d = Math.hypot(p.x - pos.x, p.y - pos.y);
        const clear = d - (th.hitR + 1.5);
        if (clear < minClear) minClear = clear;
        if (clear < 0) dangerScore += (-clear) * (1 + (horizon - f) / horizon);
      }
    }
    let score = minClear * 20 - dangerScore * 6;
    if (sim.collided) score -= 60;
    if (earliest && earliest.threat) {
      const b = earliest.threat.b;
      const dx = state.you.x - b.x, dy = state.you.y - b.y;
      const dd = Math.hypot(dx, dy) || 1;
      const pos = sim.positions[Math.min(horizon, 8) - 1];
      const moveAway = ((pos.x - state.you.x) * dx + (pos.y - state.you.y) * dy) / dd;
      score += moveAway * 0.5;
    }
    if (score > bestScore) { bestScore = score; best = c; }
  }
  return {
    up: !!best.up,
    down: !!best.down,
    left: !!best.left,
    right: !!best.right,
    fire: false
  };
}

function rayAABB(ox, oy, dx, dy, w) {
  let tmin = -Infinity, tmax = Infinity;
  let nx = 0, ny = 0;
  if (Math.abs(dx) < 1e-9) {
    if (ox < w.x || ox > w.x + w.w) return null;
  } else {
    let t1 = (w.x - ox) / dx;
    let t2 = (w.x + w.w - ox) / dx;
    let n1 = -1, n2 = 1;
    if (t1 > t2) {
      const tmp = t1; t1 = t2; t2 = tmp;
      n1 = 1; n2 = -1;
    }
    if (t1 > tmin) { tmin = t1; nx = n1; ny = 0; }
    if (t2 < tmax) tmax = t2;
  }
  if (Math.abs(dy) < 1e-9) {
    if (oy < w.y || oy > w.y + w.h) return null;
  } else {
    let t1 = (w.y - oy) / dy;
    let t2 = (w.y + w.h - oy) / dy;
    let n1 = -1, n2 = 1;
    if (t1 > t2) {
      const tmp = t1; t1 = t2; t2 = tmp;
      n1 = 1; n2 = -1;
    }
    if (t1 > tmin) { tmin = t1; nx = 0; ny = n1; }
    if (t2 < tmax) tmax = t2;
  }
  if (tmin > tmax) return null;
  if (tmax < 0) return null;
  let t = tmin;
  if (t < 0) t = tmax;
  if (t < 1e-4) return null;
  return { t, nx, ny };
}

function rayNearestWall(ox, oy, dx, dy, walls, arena) {
  let best = null;
  for (let i = 0; i < walls.length; i++) {
    const r = rayAABB(ox, oy, dx, dy, walls[i]);
    if (r && (!best || r.t < best.t)) best = { t: r.t, nx: r.nx, ny: r.ny };
  }
  const W = arena.width, H = arena.height;
  if (dx > 1e-6) {
    const t = (W - ox) / dx;
    if (t > 0.5 && (!best || t < best.t)) best = { t, nx: -1, ny: 0 };
  } else if (dx < -1e-6) {
    const t = (0 - ox) / dx;
    if (t > 0.5 && (!best || t < best.t)) best = { t, nx: 1, ny: 0 };
  }
  if (dy > 1e-6) {
    const t = (H - oy) / dy;
    if (t > 0.5 && (!best || t < best.t)) best = { t, nx: 0, ny: -1 };
  } else if (dy < -1e-6) {
    const t = (0 - oy) / dy;
    if (t > 0.5 && (!best || t < best.t)) best = { t, nx: 0, ny: 1 };
  }
  return best;
}

function laserTrace(state, angle) {
  const you = state.you;
  const arena = state.arena;
  const env = state.env;
  const P = env.powerups || {};
  const walls = arena.walls;
  let ox = you.x, oy = you.y;
  let dx = Math.cos(angle), dy = Math.sin(angle);
  let remaining = P.laserMaxRange != null ? P.laserMaxRange : 900;
  const maxB = P.laserMaxBounces != null ? P.laserMaxBounces : 4;
  const hitR = P.laserHitDist != null ? P.laserHitDist : 11;
  let bounces = 0;
  let total = 0;
  const result = { hitEnemy: false, selfHit: false, dist: 0, targetId: null, bounces: 0 };
  for (let seg = 0; seg < maxB + 2; seg++) {
    if (remaining <= 0.5) break;
    const wall = rayNearestWall(ox, oy, dx, dy, walls, arena);
    let wallT = wall ? wall.t : Infinity;
    if (wallT > remaining) wallT = Infinity;
    let nearestT = Infinity;
    let nearestHits = [];
    for (let i = 0; i < state.tanks.length; i++) {
      const t = state.tanks[i];
      if (!t.alive) continue;
      if (bounces === 0 && t.id === you.id) continue;
      const ex = t.x - ox, ey = t.y - oy;
      const proj = ex * dx + ey * dy;
      if (proj < -hitR) continue;
      const perp2 = ex * ex + ey * ey - proj * proj;
      if (perp2 <= hitR * hitR) {
        const th = Math.sqrt(Math.max(0, hitR * hitR - perp2));
        let tt = proj - th;
        if (tt < 0) tt = 0;
        if (tt <= wallT + 0.01 && tt <= remaining + 0.01) {
          if (tt < nearestT - 0.5) {
            nearestT = tt;
            nearestHits = [{ t: tt, tank: t }];
          } else if (tt <= nearestT + 0.5) {
            nearestHits.push({ t: tt, tank: t });
          }
        }
      }
    }
    if (nearestHits.length > 0) {
      const d = total + nearestT;
      let selfAmong = false, enemyAmong = false;
      for (let i = 0; i < nearestHits.length; i++) {
        if (nearestHits[i].tank.id === you.id) selfAmong = true;
        else enemyAmong = true;
      }
      if (selfAmong && bounces >= 1) {
        result.selfHit = true;
        result.dist = d;
        return result;
      }
      if (enemyAmong) {
        result.hitEnemy = true;
        result.dist = d;
        for (let i = 0; i < nearestHits.length; i++) {
          if (nearestHits[i].tank.id !== you.id) {
            result.targetId = nearestHits[i].tank.id;
            break;
          }
        }
        result.bounces = bounces;
        return result;
      }
    }
    if (wall && wallT <= remaining + 0.01) {
      total += wallT;
      remaining -= wallT;
      ox += dx * wallT;
      oy += dy * wallT;
      const dot = dx * wall.nx + dy * wall.ny;
      dx = dx - 2 * dot * wall.nx;
      dy = dy - 2 * dot * wall.ny;
      const len = Math.hypot(dx, dy) || 1;
      dx /= len;
      dy /= len;
      bounces++;
      if (bounces > maxB) break;
    } else {
      total += remaining;
      break;
    }
  }
  return result;
}

function findLaserAngle(state, mem) {
  const you = state.you;
  if (!you.weapon || you.weapon.type !== 'laser') return null;
  let res = laserTrace(state, you.angle);
  if (res.hitEnemy && !res.selfHit) {
    mem.laserAim = null;
    return you.angle;
  }
  if (mem.laserAim && state.frame < mem.laserAim.expire) {
    res = laserTrace(state, mem.laserAim.angle);
    if (res.hitEnemy && !res.selfHit) return mem.laserAim.angle;
  }
  const step = (state.env.turn || 0.055) * 4;
  let best = null;
  for (let k = -14; k <= 14; k++) {
    const a = you.angle + k * step;
    res = laserTrace(state, a);
    if (res.hitEnemy && !res.selfHit) {
      let score = -Math.abs(k) * 0.15 - res.dist * 0.0002;
      if (res.bounces === 0) score += 0.15;
      if (!best || score > best.score) best = { angle: a, score };
    }
  }
  if (best) {
    mem.laserAim = { angle: best.angle, expire: state.frame + 12 };
    return best.angle;
  }
  return null;
}

function findNormalHit(state, angle) {
  const you = state.you;
  const env = state.env;
  const arena = state.arena;
  const dx = Math.cos(angle), dy = Math.sin(angle);
  const wall = rayNearestWall(you.x, you.y, dx, dy, arena.walls, arena);
  const wd = wall ? wall.t : 9999;
  const R = (env.tankR || 9) + 3.0;
  const speed = env.bspd || 3.4;
  for (let i = 0; i < state.tanks.length; i++) {
    const t = state.tanks[i];
    if (!t.alive || t.isYou) continue;
    const v = (MEM.vel && MEM.vel[t.id]) ? MEM.vel[t.id] : { vx: 0, vy: 0 };
    const rawD = Math.hypot(t.x - you.x, t.y - you.y);
    const lead = Math.min(rawD / speed, 20);
    const px = t.x + v.vx * lead;
    const py = t.y + v.vy * lead;
    const ex = px - you.x, ey = py - you.y;
    const proj = ex * dx + ey * dy;
    if (proj <= 0 || proj > 520) continue;
    const perp2 = ex * ex + ey * ey - proj * proj;
    if (perp2 > R * R) continue;
    const tt = proj - Math.sqrt(R * R - perp2);
    if (tt > 0 && tt < wd) return t;
  }
  return null;
}

function findMotherBullet(state) {
  if (!state.you.weapon || state.you.weapon.type !== 'frag') return null;
  const pid = state.you.weapon.projectileId;
  for (let i = 0; i < state.bullets.length; i++) {
    if (state.bullets[i].id === pid) return state.bullets[i];
  }
  return null;
}

function updateStuck(mem, state, act) {
  const you = state.you;
  mem.posHist.push({ x: you.x, y: you.y, f: state.frame });
  while (mem.posHist.length > 40) mem.posHist.shift();
  if (mem.stuckUntil > state.frame) return;
  if (mem.posHist.length < 2) return;
  const first = mem.posHist[0];
  if (state.frame - first.f < 56) return;
  let minX = you.x, maxX = you.x, minY = you.y, maxY = you.y;
  for (let i = 0; i < mem.posHist.length; i++) {
    const p = mem.posHist[i];
    if (p.x < minX) minX = p.x;
    if (p.x > maxX) maxX = p.x;
    if (p.y < minY) minY = p.y;
    if (p.y > maxY) maxY = p.y;
  }
  const moved = Math.hypot(maxX - minX, maxY - minY);
  if (moved < 14) {
    mem.stuckUntil = state.frame + 26;
    mem.unstickDir = ((state.frame >> 2) & 1) ? 1 : -1;
    mem.posHist = [];
  }
}

function ai(state) {
  try {
    const frame = state.frame;
    const round = state.round;
    const arena = state.arena;
    const env = state.env;
    const you = state.you;
    const tanks = state.tanks;
    const bullets = state.bullets;
    const pickups = state.pickups;

    if (!you || !you.alive) {
      return { up: false, down: false, left: false, right: false, fire: false };
    }

    if (MEM.round !== round || MEM.lastFrame > frame) {
      MEM = {
        round,
        lastFrame: 0,
        grid: null,
        vel: {},
        lastNormalFire: -9999,
        laserAim: null,
        fleeUntil: -1,
        posHist: [],
        stuckUntil: -1,
        unstickDir: 1,
        bfs: null
      };
    }
    MEM.lastFrame = frame;

    ensureGrid(MEM, state);
    updateEnemies(MEM, state);
    runBFS(MEM, state);

    const threats = buildThreats(state, you, env);
    const earliest = earliestHit(threats, you, env);

    const target = chooseTarget(state, MEM);
    let pickup = null;
    let goal = null;
    let pickupPriority = false;

    if (!you.weapon) {
      pickup = choosePickup(state, MEM);
      if (pickup) {
        goal = { x: pickup.x, y: pickup.y, kind: 'pickup' };
        const pd = bfsDistanceToPoint(MEM, pickup.x, pickup.y);
        const ed = target ? bfsDistanceToPoint(MEM, target.x, target.y) : 999;
        const eu = target ? Math.hypot(target.x - you.x, target.y - you.y) : 9999;
        if (pd >= 0 && pd <= 7 && (eu > 200 || pd <= ed + 1)) pickupPriority = true;
      }
    }
    if (!goal && target) goal = { x: target.x, y: target.y, kind: 'enemy' };

    let act = { up: false, down: false, left: false, right: false, fire: false };
    let mode = 'nav';
    let laserAngle = null;

    const urgent = earliest && earliest.time <= 45;

    if (urgent) {
      act = chooseEvasive(state, threats, earliest, MEM);
      mode = 'evade';
    } else if (you.weapon && you.weapon.type === 'laser') {
      laserAngle = findLaserAngle(state, MEM);
      if (laserAngle !== null) {
        mode = 'laser';
        turnToward(act, you.angle, laserAngle, 0.02);
      } else if (goal) {
        driveToGoal(act, state, MEM, goal);
      }
    } else if (you.weapon && you.weapon.type === 'frag' && you.weapon.armed) {
      mode = 'fragArmed';
      const mother = findMotherBullet(state);
      if (mother) {
        const md = Math.hypot(mother.x - you.x, mother.y - you.y);
        if (md < 70) {
          const away = Math.atan2(you.y - mother.y, you.x - mother.x);
          const diff = turnToward(act, you.angle, away, 0.12);
          if (Math.abs(diff) < 0.7) act.up = true;
        } else if (goal) {
          driveToGoal(act, state, MEM, goal);
        }
      } else if (goal) {
        driveToGoal(act, state, MEM, goal);
      }
    } else {
      const combat = chooseCombat(state, target, you.weapon);
      if (pickupPriority && (!combat || combat.dist > 180 || (target && Math.hypot(target.x - you.x, target.y - you.y) > 220))) {
        if (goal) driveToGoal(act, state, MEM, goal);
        mode = 'pickup';
      } else if (combat) {
        mode = 'combat';
        const diff = turnToward(act, you.angle, combat.angle, 0.10);
        const ideal = idealDistance(you.weapon);
        if (Math.abs(diff) < 0.5) {
          if (combat.dist < ideal - 40) {
            act.down = true;
          } else if (combat.dist > ideal + 80) {
            act.up = true;
          } else {
            if (Math.hypot(you.vx, you.vy) < 0.4 && combat.dist > ideal) act.up = true;
          }
        }
      } else if (goal) {
        driveToGoal(act, state, MEM, goal);
      }
    }

    if (MEM.fleeUntil > frame && mode !== 'evade') {
      const bx = you.x - Math.cos(you.angle) * 45;
      const by = you.y - Math.sin(you.angle) * 45;
      act.up = false;
      act.down = false;
      act.left = false;
      act.right = false;
      if (!circleWallHit(bx, by, (env.tankR || 9) + 2, arena.walls, arena)) {
        act.down = true;
      } else {
        const away = you.angle + Math.PI;
        const diff = turnToward(act, you.angle, away, 0.10);
        if (Math.abs(diff) < 0.7) act.up = true;
      }
    }

    if (MEM.stuckUntil > frame) {
      const bx = you.x + Math.cos(you.angle) * 20;
      const by = you.y + Math.sin(you.angle) * 20;
      if (circleWallHit(bx, by, (env.tankR || 9) + 1, arena.walls, arena)) {
        act.up = false;
        act.down = true;
      } else {
        act.up = true;
        act.down = false;
      }
      act.left = MEM.unstickDir < 0;
      act.right = MEM.unstickDir > 0;
    }

    if (mode !== 'evade') {
      const w = you.weapon;
      if (!w) {
        const ready = (frame - MEM.lastNormalFire) >= (env.fcool || 10) && you.bullets < (env.bmax || 5);
        if (ready) {
          const hit = findNormalHit(state, you.angle);
          if (hit) {
            act.fire = true;
            act.left = false;
            act.right = false;
            MEM.lastNormalFire = frame;
          }
        }
      } else if (w.type === 'laser') {
        const cur = laserTrace(state, you.angle);
        if (cur.hitEnemy && !cur.selfHit) {
          act.fire = true;
          act.left = false;
          act.right = false;
        }
      } else if (w.type === 'frag') {
        if (!w.armed) {
          if (target) {
            const aim = aimAtTarget(state, target, 3.0);
            const diff = Math.abs(normAng(aim.angle - you.angle));
            if (diff < 0.17 && aim.dist > 80 && aim.dist < 400 &&
                lineClear(you.x, you.y, aim.x, aim.y, 4.2, arena.walls, arena)) {
              act.fire = true;
            }
          }
        } else {
          const mother = findMotherBullet(state);
          if (mother && w.armAge >= 8) {
            let nearEnemy = false;
            for (let i = 0; i < tanks.length; i++) {
              const t = tanks[i];
              if (!t.alive || t.isYou) continue;
              if (Math.hypot(mother.x - t.x, mother.y - t.y) < 58) {
                nearEnemy = true;
                break;
              }
            }
            const selfDist = Math.hypot(mother.x - you.x, mother.y - you.y);
            if (nearEnemy && selfDist > 52) act.fire = true;
          }
        }
      } else if (w.type === 'homing') {
        if (target) {
          const aim = aimAtTarget(state, target, 2.9);
          const diff = Math.abs(normAng(aim.angle - you.angle));
          const behindX = you.x - Math.cos(aim.angle) * 120;
          const behindY = you.y - Math.sin(aim.angle) * 120;
          const behindClear = !circleWallHit(behindX, behindY, (env.tankR || 9) + 2, arena.walls, arena);
          if (diff < 0.24 && aim.dist < 470 && behindClear &&
              lineClear(you.x, you.y, aim.x, aim.y, 3.0, arena.walls, arena)) {
            act.fire = true;
            MEM.fleeUntil = frame + 50;
          }
        }
      } else if (w.type === 'shotgun') {
        if (target) {
          const aim = aimAtTarget(state, target, 4.2);
          const diff = Math.abs(normAng(aim.angle - you.angle));
          const forwardClear = !circleWallHit(
            you.x + Math.cos(aim.angle) * 30,
            you.y + Math.sin(aim.angle) * 30,
            (env.tankR || 9) + 1,
            arena.walls, arena
          );
          if (diff < 0.21 && aim.dist > 65 && aim.dist < 300 && forwardClear &&
              lineClear(you.x, you.y, aim.x, aim.y, 2.8, arena.walls, arena)) {
            act.fire = true;
          }
        }
      }
      if (you.weapon && you.weapon.type === 'frag' && you.weapon.armed && !act.fire) {
        act.fire = false;
      }
    }

    updateStuck(MEM, state, act);

    return {
      up: !!act.up,
      down: !!act.down,
      left: !!act.left,
      right: !!act.right,
      fire: !!act.fire
    };
  } catch (e) {
    return { up: false, down: false, left: false, right: false, fire: false };
  }
}
