/* ================= Tank Trouble V2 — PowerUp FFA AI ================= */
let MEM = {
  round: -1,
  lastFrame: 0,
  graph: null,
  vel: {},
  lastFire: -9999,
  lastWeaponFire: -9999,
  aim: 0,
  aimId: null,
  stuck: 0,
  hist: [],
  dodgeDir: 1,
  detonateWait: 0
};

/* ---------------- small helpers ---------------- */
function _now() {
  return (typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now();
}
function _d2(ax, ay, bx, by) { const dx = ax - bx, dy = ay - by; return dx * dx + dy * dy; }
function _hyp(ax, ay, bx, by) { return Math.sqrt(_d2(ax, ay, bx, by)); }
function _norm(a) { while (a > Math.PI) a -= 6.283185307179586; while (a < -Math.PI) a += 6.283185307179586; return a; }

function hitWalls(x, y, r, walls) {
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    if (x < w.x - r || x > w.x + w.w + r || y < w.y - r || y > w.y + w.h + r) continue;
    const cx = x < w.x ? w.x : (x > w.x + w.w ? w.x + w.w : x);
    const cy = y < w.y ? w.y : (y > w.y + w.h ? w.y + w.h : y);
    const dx = x - cx, dy = y - cy;
    if (dx * dx + dy * dy < r * r) return true;
  }
  return false;
}

function segClear(x1, y1, x2, y2, r, walls) {
  const d = Math.sqrt((x2 - x1) * (x2 - x1) + (y2 - y1) * (y2 - y1));
  const n = Math.max(1, Math.ceil(d / 5));
  for (let s = 0; s <= n; s++) {
    if (hitWalls(x1 + (x2 - x1) * s / n, y1 + (y2 - y1) * s / n, r, walls)) return false;
  }
  return true;
}

/* ---------------- grid / BFS ---------------- */
function buildGraph(arena, env, walls) {
  const cell = env.cell || 80;
  const tankR = env.tankR || 9;
  const gw = Math.max(1, Math.round(arena.width / cell));
  const gh = Math.max(1, Math.round(arena.height / cell));
  const N = gw * gh;
  const pass = new Uint8Array(N);
  for (let j = 0; j < gh; j++) for (let i = 0; i < gw; i++) {
    const x = i * cell + cell / 2, y = j * cell + cell / 2;
    pass[j * gw + i] = hitWalls(x, y, tankR + 1, walls) ? 0 : 1;
  }
  const adj = new Array(N);
  for (let i = 0; i < N; i++) adj[i] = [];
  for (let j = 0; j < gh; j++) for (let i = 0; i < gw; i++) {
    const a = j * gw + i;
    if (!pass[a]) continue;
    const ax = i * cell + cell / 2, ay = j * cell + cell / 2;
    const dirs = [[1, 0], [0, 1]];
    for (let k = 0; k < 2; k++) {
      const ni = i + dirs[k][0], nj = j + dirs[k][1];
      if (ni >= gw || nj >= gh) continue;
      const b = nj * gw + ni;
      if (!pass[b]) continue;
      const bx = ni * cell + cell / 2, by = nj * cell + cell / 2;
      if (segClear(ax, ay, bx, by, tankR + 0.5, walls)) { adj[a].push(b); adj[b].push(a); }
    }
  }
  return { gw, gh, cell, N, pass, adj };
}

function cellIndex(g, x, y) {
  let i = Math.floor(x / g.cell), j = Math.floor(y / g.cell);
  i = Math.max(0, Math.min(g.gw - 1, i));
  j = Math.max(0, Math.min(g.gh - 1, j));
  return j * g.gw + i;
}

function nearestFree(g, idx) {
  if (g.pass[idx]) return idx;
  const i0 = idx % g.gw, j0 = (idx - i0) / g.gw;
  let best = -1, bd = 1e9;
  for (let r = 1; r <= 4; r++) {
    for (let dj = -r; dj <= r; dj++) for (let di = -r; di <= r; di++) {
      if (Math.abs(di) !== r && Math.abs(dj) !== r) continue;
      const i = i0 + di, j = j0 + dj;
      if (i < 0 || j < 0 || i >= g.gw || j >= g.gh) continue;
      const k = j * g.gw + i;
      if (!g.pass[k]) continue;
      const d = di * di + dj * dj;
      if (d < bd) { bd = d; best = k; }
    }
    if (best >= 0) return best;
  }
  return idx;
}

function bfsFrom(g, start) {
  const dist = new Int16Array(g.N).fill(-1);
  if (start < 0) return dist;
  const q = new Int32Array(g.N);
  let h = 0, t = 0;
  dist[start] = 0; q[t++] = start;
  while (h < t) {
    const c = q[h++];
    const d = dist[c] + 1;
    const nb = g.adj[c];
    for (let i = 0; i < nb.length; i++) {
      const k = nb[i];
      if (dist[k] < 0) { dist[k] = d; q[t++] = k; }
    }
  }
  return dist;
}

/* ---------------- ray / bullet trace ---------------- */
function segAABB(px, py, dx, dy, x0, y0, x1, y1, pad) {
  x0 -= pad; x1 += pad; y0 -= pad; y1 += pad;
  if (px >= x0 && px <= x1 && py >= y0 && py <= y1) return null;
  let tmin = 0, tmax = 1, axis = -1, sign = 0;
  if (Math.abs(dx) < 1e-12) {
    if (px < x0 || px > x1) return null;
  } else {
    let ta = (x0 - px) / dx, tb = (x1 - px) / dx, s = -1;
    if (ta > tb) { const q = ta; ta = tb; tb = q; s = 1; }
    if (ta > tmin) { tmin = ta; axis = 0; sign = s; }
    if (tb < tmax) tmax = tb;
    if (tmin > tmax) return null;
  }
  if (Math.abs(dy) < 1e-12) {
    if (py < y0 || py > y1) return null;
  } else {
    let ta = (y0 - py) / dy, tb = (y1 - py) / dy, s = -1;
    if (ta > tb) { const q = ta; ta = tb; tb = q; s = 1; }
    if (ta > tmin) { tmin = ta; axis = 1; sign = s; }
    if (tb < tmax) tmax = tb;
    if (tmin > tmax) return null;
  }
  if (axis < 0) return null;
  return { t: tmin, axis: axis, sign: sign };
}

function segCircle(px, py, dx, dy, cx, cy, R, maxT) {
  const ox = px - cx, oy = py - cy;
  const b = ox * dx + oy * dy;
  const c = ox * ox + oy * oy - R * R;
  let disc = b * b - c;
  if (disc < 0) return null;
  const sq = Math.sqrt(disc);
  let t = -b - sq;
  if (t < 0) t = -b + sq;
  if (t < 0 || t > maxT) return null;
  return t;
}

/* trace a shot; tanks: [{id,x,y}] ; returns {tank,t,bounces,path} */
function trace(px, py, ang, tanks, walls, r, hitR, maxRange, maxBounces, selfId) {
  let dx = Math.cos(ang), dy = Math.sin(ang);
  let x = px, y = py;
  let remaining = maxRange;
  let bounces = 0;
  const path = [{ x: x, y: y }];
  for (let seg = 0; seg <= maxBounces; seg++) {
    let bestT = Infinity, bestAxis = -1, bestSign = 0;
    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      const h = segAABB(x, y, dx, dy, w.x, w.y, w.x + w.w, w.y + w.h, r);
      if (h && h.t > 1e-6 && h.t < bestT) { bestT = h.t; bestAxis = h.axis; bestSign = h.sign; }
    }
    let segLen = Math.min(remaining, bestT);
    let hitTank = null, hitT = Infinity;
    for (let i = 0; i < tanks.length; i++) {
      const tk = tanks[i];
      const tt = segCircle(x, y, dx, dy, tk.x, tk.y, hitR + r, segLen);
      if (tt === null) continue;
      if (tk.id === selfId && seg === 0 && tt < 30) continue;
      if (tt < hitT) { hitT = tt; hitTank = tk; }
    }
    if (hitTank) {
      path.push({ x: x + dx * hitT, y: y + dy * hitT });
      return { tank: hitTank, t: hitT, bounces: bounces, path: path };
    }
    if (bestT <= segLen && seg < maxBounces) {
      x += dx * bestT; y += dy * bestT;
      remaining -= bestT;
      path.push({ x: x, y: y });
      if (bestAxis === 0) dx = -dx; else dy = -dy;
      bounces++;
      x += dx * 0.6; y += dy * 0.6;
      remaining -= 0.6;
      continue;
    }
    return { tank: null, t: remaining, bounces: bounces, path: path };
  }
  return { tank: null, t: remaining, bounces: bounces, path: path };
}

/* ---------------- bullet motion prediction ---------------- */
function stepBullet(st, walls) {
  let x = st.x + st.vx, y = st.y + st.vy, vx = st.vx, vy = st.vy;
  const r = st.r;
  for (let it = 0; it < 3; it++) {
    let nx = 0, ny = 0, pen = 0, found = false;
    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      if (x < w.x - r || x > w.x + w.w + r || y < w.y - r || y > w.y + w.h + r) continue;
      const cx = x < w.x ? w.x : (x > w.x + w.w ? w.x + w.w : x);
      const cy = y < w.y ? w.y : (y > w.y + w.h ? w.y + w.h : y);
      const ddx = x - cx, ddy = y - cy;
      const d2 = ddx * ddx + ddy * ddy;
      if (d2 < r * r) {
        if (d2 > 1e-6) {
          const d = Math.sqrt(d2);
          nx = ddx / d; ny = ddy / d; pen = r - d;
        } else {
          const l = x - w.x, rr = w.x + w.w - x, tt = y - w.y, bb = w.y + w.h - y;
          const m = Math.min(l, rr, tt, bb);
          if (m === l) { nx = -1; ny = 0; pen = r + l; }
          else if (m === rr) { nx = 1; ny = 0; pen = r + rr; }
          else if (m === tt) { nx = 0; ny = -1; pen = r + tt; }
          else { nx = 0; ny = 1; pen = r + bb; }
        }
        found = true;
        break;
      }
    }
    if (!found) break;
    x += nx * pen; y += ny * pen;
    const dot = vx * nx + vy * ny;
    if (dot < 0) { vx -= 2 * dot * nx; vy -= 2 * dot * ny; }
    else break;
  }
  return { x: x, y: y, vx: vx, vy: vy, r: r };
}

function predictPaths(bullets, walls, frames) {
  const out = [];
  for (let i = 0; i < bullets.length; i++) {
    const b = bullets[i];
    const lifeLeft = Math.max(0, (b.life || 600) - (b.age || 0));
    const n = Math.min(frames, lifeLeft);
    let st = { x: b.x, y: b.y, vx: b.vx, vy: b.vy, r: b.r || 3 };
    const pts = [{ x: st.x, y: st.y, r: st.r, age: b.age || 0 }];
    for (let f = 0; f < n; f++) {
      st = stepBullet(st, walls);
      pts.push({ x: st.x, y: st.y, r: st.r, age: (b.age || 0) + f + 1 });
    }
    out.push({ b: b, pts: pts });
  }
  return out;
}

/* ---------------- self motion simulation ---------------- */
function simSelf(you, act, frames, walls, tankR, acc, fric, vmax, turn) {
  let x = you.x, y = you.y, a = you.angle, vx = you.vx || 0, vy = you.vy || 0;
  const pts = [];
  for (let f = 0; f < frames; f++) {
    if (act.left) a -= turn;
    if (act.right) a += turn;
    const cs = Math.cos(a), sn = Math.sin(a);
    if (act.up) { vx += cs * acc; vy += sn * acc; }
    else if (act.down) { vx -= cs * acc * 0.85; vy -= sn * acc * 0.85; }
    vx *= fric; vy *= fric;
    const sp = Math.sqrt(vx * vx + vy * vy);
    if (sp > vmax) { vx = vx / sp * vmax; vy = vy / sp * vmax; }
    let nx = x + vx, ny = y + vy;
    if (hitWalls(nx, ny, tankR, walls)) {
      if (!hitWalls(nx, y, tankR, walls)) { ny = y; vy *= -0.2; }
      else if (!hitWalls(x, ny, tankR, walls)) { nx = x; vx *= -0.2; }
      else { nx = x; ny = y; vx *= -0.2; vy *= -0.2; }
    }
    x = nx; y = ny;
    pts.push({ x: x, y: y });
  }
  return pts;
}

function evalClear(pts, paths, selfId, selfSafe, tankR) {
  let minC = 1e9;
  for (let i = 0; i < paths.length; i++) {
    const p = paths[i], bp = p.pts, own = (p.b.owner === selfId);
    const lim = Math.min(pts.length, bp.length);
    for (let f = 0; f < lim; f++) {
      const q = bp[f];
      if (own && q.age < selfSafe + 3) continue;
      const ddx = pts[f].x - q.x, ddy = pts[f].y - q.y;
      const d = Math.sqrt(ddx * ddx + ddy * ddy) - (tankR + q.r);
      if (d < minC) minC = d;
    }
  }
  return minC;
}

/* ---------------- shot scanning ---------------- */
function scanShot(you, enemies, walls, cfg) {
  const tanks = [];
  for (let i = 0; i < enemies.length; i++) tanks.push({ id: enemies[i].id, x: enemies[i].x, y: enemies[i].y });
  tanks.push({ id: you.id, x: you.x, y: you.y });
  let best = null;
  const consider = (ang) => {
    const res = trace(you.x, you.y, ang, tanks, walls, cfg.r, cfg.hitR, cfg.maxRange, cfg.maxBounces, you.id);
    if (!res.tank || res.tank.id === you.id) return;
    let sc = cfg.base - res.t * 0.5 - res.bounces * cfg.bouncePenalty;
    if (!best || sc > best.score) {
      best = { ang: ang, score: sc, t: res.t, id: res.tank.id, bounces: res.bounces };
    }
  };
  const coarse = cfg.coarse;
  for (let k = 0; k < coarse; k++) consider(k * 6.283185307179586 / coarse);
  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    const v = MEM.vel[e.id] || { vx: 0, vy: 0 };
    let px = e.x, py = e.y;
    for (let it = 0; it < 3; it++) {
      const dd = _hyp(px, py, you.x, you.y);
      const tt = dd / cfg.speed;
      px = e.x + v.vx * tt * 0.9;
      py = e.y + v.vy * tt * 0.9;
    }
    consider(Math.atan2(py - you.y, px - you.x));
    consider(Math.atan2(e.y - you.y, e.x - you.x));
  }
  if (best) {
    const b0 = best.ang;
    for (let k = -cfg.fine; k <= cfg.fine; k++) {
      if (k === 0) continue;
      consider(b0 + k * cfg.fineStep);
    }
  }
  return best;
}

/* ================= MAIN ================= */
function ai(state) {
  try {
    return _ai(state);
  } catch (e) {
    return { up: false, down: false, left: false, right: false, fire: false };
  }
}

function _ai(state) {
  const NOACT = { up: false, down: false, left: false, right: false, fire: false };
  const T0 = _now();
  const you = state.you;
  if (!you || !you.alive) return NOACT;

  const env = state.env || {};
  const arena = state.arena || { width: 720, height: 480, walls: [] };
  const walls = arena.walls || [];
  const P = env.powerups || {};
  const frame = state.frame | 0;
  const round = state.round | 0;

  const tankR = env.tankR || 9;
  const acc = env.acc || 0.22;
  const fric = env.fric || 0.9;
  const vmax = env.vmax || 2.4;
  const turn = env.turn || 0.055;
  const bmax = env.bmax || 5;
  const bspd = env.bspd || 3.4;
  const selfSafe = env.selfSafe != null ? env.selfSafe : 20;
  const powerOn = env.powerupsEnabled !== false;

  /* --- reset per round --- */
  if (MEM.round !== round || frame < MEM.lastFrame) {
    MEM.round = round;
    MEM.graph = null;
    MEM.vel = {};
    MEM.lastFire = -9999;
    MEM.lastWeaponFire = -9999;
    MEM.aim = you.angle || 0;
    MEM.aimId = null;
    MEM.stuck = 0;
    MEM.hist = [];
    MEM.dodgeDir = 1;
    MEM.detonateWait = 0;
  }
  MEM.lastFrame = frame;

  const bullets = state.bullets || [];
  const pickups = (powerOn && state.pickups) ? state.pickups : [];
  const allTanks = state.tanks || [];

  /* --- enemy list + velocity estimation --- */
  const enemies = [];
  for (let i = 0; i < allTanks.length; i++) {
    const t = allTanks[i];
    if (!t || t.id === you.id || !t.alive) continue;
    enemies.push(t);
  }
  for (let i = 0; i < allTanks.length; i++) {
    const t = allTanks[i];
    if (!t || t.id === you.id) continue;
    if (!t.alive) { delete MEM.vel[t.id]; continue; }
    const rec = MEM.vel[t.id];
    if (rec) {
      const dt = frame - rec.f;
      if (dt > 0 && dt <= 20) {
        let vx = (t.x - rec.x) / dt, vy = (t.y - rec.y) / dt;
        const sp = Math.sqrt(vx * vx + vy * vy);
        const cap = vmax * 1.3;
        if (sp > cap) { vx = vx / sp * cap; vy = vy / sp * cap; }
        rec.vx = vx; rec.vy = vy;
      } else { rec.vx = 0; rec.vy = 0; }
      rec.x = t.x; rec.y = t.y; rec.f = frame;
    } else {
      MEM.vel[t.id] = { x: t.x, y: t.y, f: frame, vx: 0, vy: 0 };
    }
  }

  /* --- graph (cached per round) --- */
  let g = MEM.graph;
  if (!g) {
    g = buildGraph(arena, env, walls);
    MEM.graph = g;
  }
  const myCell = nearestFree(g, cellIndex(g, you.x, you.y));
  const distSelf = bfsFrom(g, myCell);

  /* --- stuck detection --- */
  MEM.hist.push({ f: frame, x: you.x, y: you.y });
  while (MEM.hist.length > 48) MEM.hist.shift();
  let back = null;
  for (let i = 0; i < MEM.hist.length; i++) {
    if (frame - MEM.hist[i].f >= 55) { back = MEM.hist[i]; break; }
  }
  if (back && _hyp(back.x, back.y, you.x, you.y) < 14) MEM.stuck++;
  else MEM.stuck = Math.max(0, MEM.stuck - 2);

  /* --- weapon info --- */
  const w = you.weapon || null;
  const wType = w ? w.type : null;
  const wArmed = !!(w && w.armed);

  /* --- danger prediction --- */
  const dbul = [];
  for (let i = 0; i < bullets.length && dbul.length < 12; i++) {
    const b = bullets[i];
    if (!b) continue;
    if (b.owner === you.id) {
      if ((b.age || 0) < selfSafe) continue;
      if (_hyp(b.x, b.y, you.x, you.y) > 320) continue;
    } else if (_hyp(b.x, b.y, you.x, you.y) > 300) continue;
    dbul.push(b);
  }
  const paths = predictPaths(dbul, walls, 36);

  /* --- best shot --- */
  let cfg;
  if (wType === 'laser') {
    cfg = { r: 0.6, hitR: 11, maxRange: 900, maxBounces: 4, speed: 60, base: 1200, bouncePenalty: 60, coarse: 40, fine: 6, fineStep: 0.022 };
  } else if (wType === 'shotgun') {
    cfg = { r: 2.5, hitR: tankR, maxRange: 620, maxBounces: 2, speed: 4.2, base: 1000, bouncePenalty: 110, coarse: 36, fine: 5, fineStep: 0.03 };
  } else if (wType === 'frag') {
    cfg = { r: 4, hitR: tankR, maxRange: 700, maxBounces: 1, speed: 3.0, base: 1000, bouncePenalty: 120, coarse: 32, fine: 5, fineStep: 0.035 };
  } else if (wType === 'homing') {
    cfg = { r: 3.5, hitR: tankR, maxRange: 520, maxBounces: 0, speed: 2.9, base: 900, bouncePenalty: 200, coarse: 24, fine: 4, fineStep: 0.06 };
  } else {
    cfg = { r: 3, hitR: tankR, maxRange: 900, maxBounces: 2, speed: bspd, base: 1000, bouncePenalty: 130, coarse: 32, fine: 5, fineStep: 0.03 };
  }

  const budgetLeft = 45 - (_now() - T0);
  if (budgetLeft < 22) { cfg.coarse = Math.max(16, cfg.coarse >> 1); cfg.fine = 3; }

  const shot = scanShot(you, enemies, walls, cfg);

  /* --- decide fire --- */
  let fire = false;
  let angErr = shot ? _norm(shot.ang - you.angle) : 0;

  if (wType === 'frag') {
    if (!wArmed) {
      if (shot) {
        const tol = Math.max(0.05, Math.min(0.16, Math.atan2(9, Math.max(60, shot.t))));
        if (Math.abs(angErr) < tol) fire = true;
      }
    } else {
      fire = false;
      let fb = null;
      for (let i = 0; i < bullets.length; i++) {
        if (bullets[i].id === w.projectileId) { fb = bullets[i]; break; }
      }
      if (fb && (w.armAge || 0) >= 10) {
        const dS = _hyp(fb.x, fb.y, you.x, you.y);
        let dE = 1e9;
        for (let i = 0; i < enemies.length; i++) {
          const d = _hyp(fb.x, fb.y, enemies[i].x, enemies[i].y);
          if (d < dE) dE = d;
        }
        const blocked = !segClear(fb.x, fb.y, you.x, you.y, 2, walls);
        if (dS > 118 && dE < 78) fire = true;
        else if (dS > 150 && dE < 120) fire = true;
        else if (blocked && dS > 70 && dE < 95) fire = true;
      }
    }
  } else if (wType === 'laser') {
    if (shot) {
      const tol = Math.max(0.022, Math.min(0.11, Math.atan2(8, Math.max(60, shot.t))));
      if (Math.abs(angErr) < tol) fire = true;
    }
  } else if (wType === 'shotgun') {
    if (shot) {
      const tol = Math.max(0.04, Math.min(0.13, Math.atan2(10, Math.max(60, shot.t))));
      let selfRisk = false;
      if (shot.t > 90) {
        const spread = [-0.24, -0.12, 0, 0.12, 0.24];
        const tanksT = enemies.map(e => ({ id: e.id, x: e.x, y: e.y }));
        tanksT.push({ id: you.id, x: you.x, y: you.y });
        for (let s = 0; s < 5; s++) {
          const r2 = trace(you.x, you.y, you.angle + spread[s], tanksT, walls, 2.5, tankR, 570, 2, you.id);
          if (r2.tank && r2.tank.id === you.id) { selfRisk = true; break; }
        }
      }
      if (!selfRisk && Math.abs(angErr) < tol) fire = true;
    }
  } else if (wType === 'homing') {
    if (shot) {
      const tol = Math.max(0.08, Math.min(0.22, Math.atan2(12, Math.max(60, shot.t))));
      if (Math.abs(angErr) < tol && shot.t < 480) fire = true;
    }
  } else {
    if (shot) {
      const tol = Math.max(0.035, Math.min(0.14, Math.atan2(9, Math.max(50, shot.t))));
      const coolOk = (frame - MEM.lastFire) >= (env.fcool || 10) + 2;
      const ammoOk = (you.bullets || 0) < bmax;
      if (coolOk && ammoOk && Math.abs(angErr) < tol) fire = true;
    }
  }

  if (fire) {
    if (wType && wType !== 'frag') MEM.lastWeaponFire = frame;
    else MEM.lastFire = frame;
  }
  if (wType === 'frag' && !wArmed && fire) MEM.lastWeaponFire = frame;
  if (wType === 'frag' && wArmed && fire) MEM.detonateWait = 0;

  /* --- navigation goal --- */
  let goalCell = -1;
  let goalIsEnemy = false;
  let goalEnemy = null;

  if (powerOn && !w && pickups.length && frame - MEM.lastWeaponFire > 30) {
    let bestP = null, bestScore = 1e9;
    for (let i = 0; i < pickups.length; i++) {
      const p = pickups[i];
      const pd = _hyp(p.x, p.y, you.x, you.y);
      if (pd > 460) continue;
      const pc = distSelf[nearestFree(g, cellIndex(g, p.x, p.y))];
      if (pc < 0) continue;
      let contested = false;
      for (let k = 0; k < enemies.length; k++) {
        const e = enemies[k];
        if (_hyp(p.x, p.y, e.x, e.y) < pd - 30) { contested = true; break; }
      }
      if (contested && pd > 110) continue;
      const sc = pc * 90 + pd * 0.25;
      if (sc < bestScore) { bestScore = sc; bestP = p; }
    }
    if (bestP) goalCell = nearestFree(g, cellIndex(g, bestP.x, bestP.y));
  }

  if (goalCell < 0 && enemies.length) {
    let bd = 1e9, bt = null;
    for (let i = 0; i < enemies.length; i++) {
      const e = enemies[i];
      const ec = nearestFree(g, cellIndex(g, e.x, e.y));
      let d = distSelf[ec];
      if (d < 0) d = 40 + _hyp(e.x, e.y, you.x, you.y) / 80;
      if (d < bd) { bd = d; bt = e; }
    }
    if (bt) {
      goalCell = nearestFree(g, cellIndex(g, bt.x, bt.y));
      goalIsEnemy = true;
      goalEnemy = bt;
    }
  }

  /* --- waypoint from gradient --- */
  let wpX = you.x, wpY = you.y, hasWp = false;
  if (goalCell >= 0) {
    const gd = bfsFrom(g, goalCell);
    let cur = myCell;
    const chain = [];
    for (let step = 0; step < 8; step++) {
      let nb = -1, bd = gd[cur];
      if (bd < 0) break;
      const nbArr = g.adj[cur];
      for (let i = 0; i < nbArr.length; i++) {
        const k = nbArr[i];
        if (gd[k] >= 0 && gd[k] < bd) { bd = gd[k]; nb = k; }
      }
      if (nb < 0) break;
      chain.push(nb);
      cur = nb;
    }
    let targetIdx = -1;
    for (let i = chain.length - 1; i >= 0; i--) {
      const ci = chain[i];
      const cx = (ci % g.gw) * g.cell + g.cell / 2;
      const cy = Math.floor(ci / g.gw) * g.cell + g.cell / 2;
      if (segClear(you.x, you.y, cx, cy, tankR + 1.2, walls)) { targetIdx = ci; break; }
    }
    if (targetIdx >= 0) {
      wpX = (targetIdx % g.gw) * g.cell + g.cell / 2;
      wpY = Math.floor(targetIdx / g.gw) * g.cell + g.cell / 2;
      hasWp = true;
    } else if (chain.length) {
      const ci = chain[0];
      wpX = (ci % g.gw) * g.cell + g.cell / 2;
      wpY = Math.floor(ci / g.gw) * g.cell + g.cell / 2;
      hasWp = true;
    }
  }

  /* --- movement direction --- */
  let moveAng = hasWp ? Math.atan2(wpY - you.y, wpX - you.x) : you.angle;
  let wantApproach = true;

  if (goalIsEnemy && goalEnemy) {
    const ed = _hyp(goalEnemy.x, goalEnemy.y, you.x, you.y);
    if (ed < 95) { moveAng = Math.atan2(you.y - goalEnemy.y, you.x - goalEnemy.x); wantApproach = false; }
    else if (ed < 165 && segClear(you.x, you.y, goalEnemy.x, goalEnemy.y, tankR, walls)) {
      wantApproach = false;
    }
  }

  /* --- build desired action --- */
  let desired = { up: false, down: false, left: false, right: false, fire: false };

  if (MEM.stuck >= 2 && !fire) {
    const dir = (MEM.stuck % 4 < 2) ? 1 : -1;
    desired.down = true;
    if (dir > 0) desired.right = true; else desired.left = true;
    if (MEM.stuck > 6) MEM.stuck = 0;
  } else if (shot && shot.score > 0 && !(goalIsEnemy && _hyp(goalEnemy.x, goalEnemy.y, you.x, you.y) > 400 && shot.bounces > 0)) {
    /* AIM MODE */
    const aerr = _norm(shot.ang - you.angle);
    if (Math.abs(aerr) > 0.03) {
      if (aerr > 0) desired.right = true; else desired.left = true;
    }
    const md = _norm(moveAng - you.angle);
    if (!fire) {
      if (wantApproach && Math.abs(md) < 1.1) desired.up = true;
      else if (!wantApproach && Math.abs(md) < 1.1) desired.down = true;
      else if (Math.abs(_norm(moveAng - you.angle)) > 2.3) desired.down = true;
    } else {
      if (wantApproach && Math.abs(md) < 0.9) desired.up = true;
    }
  } else {
    /* NAVIGATE MODE */
    let target = hasWp ? moveAng : you.angle;
    const aerr = _norm(target - you.angle);
    if (Math.abs(aerr) > 0.14) {
      if (aerr > 0) desired.right = true; else desired.left = true;
      if (Math.abs(aerr) > 2.2) desired.down = true;
      else if (Math.abs(aerr) < 1.0) desired.up = true;
    } else {
      if (wantApproach) desired.up = true; else desired.down = true;
    }
  }

  /* --- dodge override --- */
  if (paths.length) {
    const cands = [
      { up: true, down: false, left: false, right: false },
      { up: true, down: false, left: true, right: false },
      { up: true, down: false, left: false, right: true },
      { up: false, down: true, left: false, right: false },
      { up: false, down: true, left: true, right: false },
      { up: false, down: true, left: false, right: true },
      { up: false, down: false, left: true, right: false },
      { up: false, down: false, left: false, right: true }
    ];
    let bestAct = null, bestC = -1e9;
    const desiredC = evalClear(simSelf(you, desired, 32, walls, tankR, acc, fric, vmax, turn), paths, you.id, selfSafe, tankR);
    if (desiredC < 4) {
      for (let i = 0; i < cands.length; i++) {
        const pts = simSelf(you, cands[i], 32, walls, tankR, acc, fric, vmax, turn);
        let c = evalClear(pts, paths, you.id, selfSafe, tankR);
        if (i === 0 || i === 3) c += 0.5;
        if (c > bestC) { bestC = c; bestAct = cands[i]; }
      }
    }
    if (bestAct && bestC > desiredC + 0.5) {
      desired.up = bestAct.up; desired.down = bestAct.down;
      desired.left = bestAct.left; desired.right = bestAct.right;
      if (bestC < 2 && shot) {
        const aerr = _norm(shot.ang - you.angle);
        if (Math.abs(aerr) > 0.2) { desired.left = aerr < 0; desired.right = aerr > 0; }
      }
    }
  }

  /* --- frag safety: never sit on our own armed frag --- */
  if (wType === 'frag' && wArmed) {
    let fb = null;
    for (let i = 0; i < bullets.length; i++) {
      if (bullets[i].id === w.projectileId) { fb = bullets[i]; break; }
    }
    if (fb) {
      const dS = _hyp(fb.x, fb.y, you.x, you.y);
      if (dS < 100) {
        const away = Math.atan2(you.y - fb.y, you.x - fb.x);
        const aerr = _norm(away - you.angle);
        desired.left = aerr < -0.05;
        desired.right = aerr > 0.05;
        desired.up = Math.abs(aerr) < 1.2;
        desired.down = Math.abs(aerr) > 2.0;
        fire = false;
      }
    }
  }

  /* --- do not spin forever in place while a bullet is coming --- */
  if (desired.left && desired.right) desired.right = false;

  you.angle = you.angle || 0;
  return {
    up: !!desired.up,
    down: !!desired.down,
    left: !!desired.left,
    right: !!desired.right,
    fire: !!fire
  };
}
