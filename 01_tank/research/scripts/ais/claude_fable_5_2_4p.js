/* ============ Tank Trouble AI ============ */
const TT_TAU = Math.PI * 2;

function ttNorm(a) {
  a = a % TT_TAU;
  if (a > Math.PI) a -= TT_TAU;
  else if (a < -Math.PI) a += TT_TAU;
  return a;
}
function ttDA(a, b) { return ttNorm(b - a); }

/* swept segment vs axis-aligned box, returns entry t + face normal */
function ttSweep(x, y, dx, dy, rx, ry, rw, rh) {
  let tmin = 0, tmax = 1, nx = 0, ny = 0;
  if (Math.abs(dx) < 1e-9) {
    if (x <= rx || x >= rx + rw) return null;
  } else {
    const inv = 1 / dx;
    let tA = (rx - x) * inv, tB = (rx + rw - x) * inv;
    if (tA > tB) { const t = tA; tA = tB; tB = t; }
    if (tA > tmin) { tmin = tA; nx = dx > 0 ? -1 : 1; ny = 0; }
    if (tB < tmax) tmax = tB;
    if (tmin > tmax) return null;
  }
  if (Math.abs(dy) < 1e-9) {
    if (y <= ry || y >= ry + rh) return null;
  } else {
    const inv = 1 / dy;
    let tA = (ry - y) * inv, tB = (ry + rh - y) * inv;
    if (tA > tB) { const t = tA; tA = tB; tB = t; }
    if (tA > tmin) { tmin = tA; ny = dy > 0 ? -1 : 1; nx = 0; }
    if (tB < tmax) tmax = tB;
    if (tmin > tmax) return null;
  }
  return { t: tmin, nx: nx, ny: ny };
}

function ttHitWall(x, y, dx, dy, r, walls) {
  let best = null;
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    const h = ttSweep(x, y, dx, dy, w.x - r, w.y - r, w.w + r + r, w.h + r + r);
    if (h && (best === null || h.t < best.t)) best = h;
  }
  return best;
}

function ttClear(x1, y1, x2, y2, r, walls) {
  return ttHitWall(x1, y1, x2 - x1, y2 - y1, r, walls) === null;
}

function ttBlocked(x, y, r, walls) {
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    if (x > w.x - r && x < w.x + w.w + r && y > w.y - r && y < w.y + w.h + r) return true;
  }
  return false;
}

/* ---------- navigation grid ---------- */
function ttBuildGrid(arena, env) {
  const cell = env.cell || 80;
  const cols = Math.max(1, Math.floor(arena.width / cell));
  const rows = Math.max(1, Math.floor(arena.height / cell));
  const walls = arena.walls || [];
  const nodes = new Array(cols * rows);
  const marg = 9.5;
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      nodes[r * cols + c] = { x: (c + 0.5) * cell, y: (r + 0.5) * cell, nb: [] };
    }
  }
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const i = r * cols + c;
      if (c + 1 < cols) {
        const j = i + 1;
        if (ttClear(nodes[i].x, nodes[i].y, nodes[j].x, nodes[j].y, marg, walls)) {
          nodes[i].nb.push(j); nodes[j].nb.push(i);
        }
      }
      if (r + 1 < rows) {
        const j = i + cols;
        if (ttClear(nodes[i].x, nodes[i].y, nodes[j].x, nodes[j].y, marg, walls)) {
          nodes[i].nb.push(j); nodes[j].nb.push(i);
        }
      }
    }
  }
  return { cols: cols, rows: rows, cell: cell, nodes: nodes };
}

function ttBfs(grid, from, to) {
  const n = grid.nodes.length;
  if (from === to) return [from];
  const prev = new Int32Array(n).fill(-1);
  const q = new Int32Array(n);
  let qh = 0, qt = 0;
  q[qt++] = from; prev[from] = from;
  while (qh < qt) {
    const u = q[qh++];
    if (u === to) break;
    const nb = grid.nodes[u].nb;
    for (let k = 0; k < nb.length; k++) {
      const v = nb[k];
      if (prev[v] === -1) { prev[v] = u; q[qt++] = v; }
    }
  }
  if (prev[to] === -1) return null;
  const path = [];
  let cur = to, guard = 0;
  while (cur !== from && guard++ < 400) { path.push(cur); cur = prev[cur]; }
  path.push(from);
  path.reverse();
  return path;
}

/* ---------- aiming: fan of simulated bullet trajectories ---------- */
function ttAim(you, enemies, walls, env, targetId) {
  const bspd = env.bspd || 3.4;
  const HOR = 130;
  const N = 32;

  function ev(a) {
    let bx = you.x, by = you.y;
    let vx = Math.cos(a) * bspd + you.vx * 0.35;
    let vy = Math.sin(a) * bspd + you.vy * 0.35;
    for (let f = 1; f <= HOR; f++) {
      const h = ttHitWall(bx, by, vx, vy, 2.5, walls);
      if (h) {
        const px = bx + vx * h.t, py = by + vy * h.t;
        let nx = h.nx, ny = h.ny;
        if (nx === 0 && ny === 0) { ny = -1; }
        const d2 = 2 * (vx * nx + vy * ny);
        vx -= d2 * nx; vy -= d2 * ny;
        bx = px + vx * 0.05; by = py + vy * 0.05;
      } else { bx += vx; by += vy; }
      if (f > 24) {
        const k = 10 * (1 - Math.pow(0.9, f));
        const ox = you.x + you.vx * k, oy = you.y + you.vy * k;
        const sdx = bx - ox, sdy = by - oy;
        if (sdx * sdx + sdy * sdy < 121) return { s: -9000, t: f, id: null };
      }
      for (let i = 0; i < enemies.length; i++) {
        const e = enemies[i];
        const te = f < 26 ? f : 26;
        const ex = e.x + e.vx * te, ey = e.y + e.vy * te;
        const dx = bx - ex, dy = by - ey;
        if (dx * dx + dy * dy < 144) {
          let s = 1200 - f * 4;
          if (e.id === targetId) s += 90;
          s -= Math.abs(ttDA(you.angle, a)) * 16;
          return { s: s, t: f, id: e.id };
        }
      }
    }
    return { s: -1, t: 0, id: null };
  }

  let best = null, bestDir = 0;
  for (let i = 0; i < N; i++) {
    const a = (i / N) * TT_TAU;
    const r = ev(a);
    if (!best || r.s > best.s) { best = r; bestDir = a; }
  }
  if (!best || best.s < 0) return null;
  for (let k = -3; k <= 3; k++) {
    if (k === 0) continue;
    const a = bestDir + k * 0.028;
    const r = ev(a);
    if (r.s > best.s) { best = r; bestDir = a; }
  }
  if (best.s < 0) return null;
  return { dir: ttNorm(bestDir), t: best.t, id: best.id };
}

/* ---------- incoming fire ---------- */
function ttBulletPaths(you, bullets, walls) {
  const out = [];
  for (let i = 0; i < bullets.length; i++) {
    const b = bullets[i];
    let dx0 = b.x - you.x, dy0 = b.y - you.y;
    if (dx0 * dx0 + dy0 * dy0 > 260 * 260) continue;
    let x = b.x, y = b.y, vx = b.vx, vy = b.vy;
    const pts = [];
    for (let f = 0; f < 40; f++) {
      const h = ttHitWall(x, y, vx, vy, 2.5, walls);
      if (h) {
        const px = x + vx * h.t, py = y + vy * h.t;
        let nx = h.nx, ny = h.ny;
        if (nx === 0 && ny === 0) { ny = -1; }
        const d2 = 2 * (vx * nx + vy * ny);
        vx -= d2 * nx; vy -= d2 * ny;
        x = px + vx * 0.05; y = py + vy * 0.05;
      } else { x += vx; y += vy; }
      pts.push(x, y);
    }
    let danger = false;
    for (let f = 1; f <= 40; f++) {
      const k = 10 * (1 - Math.pow(0.9, f));
      const ox = you.x + you.vx * k, oy = you.y + you.vy * k;
      const dx = pts[(f - 1) * 2] - ox, dy = pts[(f - 1) * 2 + 1] - oy;
      if (dx * dx + dy * dy < 26 * 26) { danger = true; break; }
    }
    if (danger) out.push(pts);
  }
  return out;
}

function ttStep(x, y, a, vx, vy, act, walls, env) {
  const acc = env.acc || 0.22, fric = env.fric || 0.9;
  const vmax = env.vmax || 2.4, turn = env.turn || 0.055;
  if (act.left) a -= turn;
  if (act.right) a += turn;
  a = ttNorm(a);
  if (act.up) { vx += Math.cos(a) * acc; vy += Math.sin(a) * acc; }
  if (act.down) { vx -= Math.cos(a) * acc; vy -= Math.sin(a) * acc; }
  const sp = Math.sqrt(vx * vx + vy * vy);
  if (sp > vmax) { vx = vx / sp * vmax; vy = vy / sp * vmax; }
  vx *= fric; vy *= fric;
  const nx = x + vx, ny = y + vy;
  if (ttBlocked(nx, ny, 9, walls)) {
    if (!ttBlocked(nx, y, 9, walls)) { x = nx; vy = 0; }
    else if (!ttBlocked(x, ny, 9, walls)) { y = ny; vx = 0; }
    else { vx = 0; vy = 0; }
  } else { x = nx; y = ny; }
  return [x, y, a, vx, vy];
}

function ttDodge(you, base, paths, walls, env) {
  const cands = [
    base,
    { up: true, down: false, left: true, right: false },
    { up: true, down: false, left: false, right: true },
    { up: false, down: true, left: true, right: false },
    { up: false, down: true, left: false, right: true },
    { up: true, down: false, left: false, right: false },
    { up: false, down: true, left: false, right: false },
    { up: false, down: false, left: true, right: false },
    { up: false, down: false, left: false, right: true }
  ];
  let best = base, bestScore = -1e9;
  for (let c = 0; c < cands.length; c++) {
    const act = cands[c];
    let x = you.x, y = you.y, a = you.angle, vx = you.vx, vy = you.vy;
    let minD = 1e9;
    for (let f = 0; f < 26; f++) {
      const r = ttStep(x, y, a, vx, vy, act, walls, env);
      x = r[0]; y = r[1]; a = r[2]; vx = r[3]; vy = r[4];
      for (let p = 0; p < paths.length; p++) {
        const arr = paths[p];
        const idx = f * 2;
        if (idx + 1 < arr.length) {
          const dx = x - arr[idx], dy = y - arr[idx + 1];
          const d = Math.sqrt(dx * dx + dy * dy);
          if (d < minD) minD = d;
        }
      }
    }
    let sc = minD + (c === 0 ? 3 : 0) + (act.up || act.down ? 1 : 0);
    if (sc > bestScore) { bestScore = sc; best = act; }
  }
  return best;
}

/* ---------- persistent memory ---------- */
const TT_MEM = {
  round: -1,
  grid: null, gridRound: -1,
  path: null, pathFrame: -999, pathGoal: -1, wpIdx: 0,
  hist: {},
  targetId: null,
  lastFire: -999,
  lastFireOk: -999,
  aim: null, aimFrame: -999, aimTarget: null,
  samples: [],
  stuckCount: 0,
  forceMoveUntil: -999,
  repath: true
};

/* ============ main ============ */
function ai(state) {
  const noop = { up: false, down: false, left: false, right: false, fire: false };
  if (!state || !state.you || !state.you.alive) return noop;

  const you = state.you;
  const env = state.env;
  const arena = state.arena;
  const walls = arena.walls || [];
  const tanks = state.tanks || [];
  const bullets = state.bullets || [];
  const frame = state.frame | 0;

  if (TT_MEM.round !== state.round) {
    TT_MEM.round = state.round;
    TT_MEM.grid = null; TT_MEM.gridRound = -1;
    TT_MEM.path = null; TT_MEM.pathFrame = -999; TT_MEM.pathGoal = -1; TT_MEM.wpIdx = 0;
    TT_MEM.hist = {};
    TT_MEM.targetId = null;
    TT_MEM.lastFire = -999; TT_MEM.lastFireOk = -999;
    TT_MEM.aim = null; TT_MEM.aimFrame = -999; TT_MEM.aimTarget = null;
    TT_MEM.samples = []; TT_MEM.stuckCount = 0; TT_MEM.forceMoveUntil = -999;
    TT_MEM.repath = true;
  }

  if (TT_MEM.gridRound !== state.round || !TT_MEM.grid) {
    TT_MEM.grid = ttBuildGrid(arena, env);
    TT_MEM.gridRound = state.round;
  }
  const grid = TT_MEM.grid;

  /* --- enemy tracking --- */
  const enemies = [];
  for (let i = 0; i < tanks.length; i++) {
    const t = tanks[i];
    if (t.isYou || !t.alive) continue;
    const h = TT_MEM.hist[t.id];
    let vx = 0, vy = 0;
    if (h) {
      const df = frame - h.f;
      if (df > 0 && df <= 24) {
        const mvx = (t.x - h.x) / df, mvy = (t.y - h.y) / df;
        vx = h.vx * 0.35 + mvx * 0.65;
        vy = h.vy * 0.35 + mvy * 0.65;
      } else { vx = h.vx; vy = h.vy; }
    }
    const sp = Math.sqrt(vx * vx + vy * vy);
    const lim = env.vmax || 2.4;
    if (sp > lim) { vx = vx / sp * lim; vy = vy / sp * lim; }
    TT_MEM.hist[t.id] = { x: t.x, y: t.y, f: frame, vx: vx, vy: vy };
    enemies.push({ id: t.id, x: t.x, y: t.y, vx: vx, vy: vy });
  }

  /* --- target --- */
  let target = null, bestS = Infinity;
  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    let d = Math.sqrt((e.x - you.x) * (e.x - you.x) + (e.y - you.y) * (e.y - you.y));
    if (e.id === TT_MEM.targetId) d *= 0.7;
    if (d < bestS) { bestS = d; target = e; }
  }
  if (target) TT_MEM.targetId = target.id;
  const distT = target
    ? Math.sqrt((target.x - you.x) * (target.x - you.x) + (target.y - you.y) * (target.y - you.y))
    : 9999;

  /* --- aim solution (cached) --- */
  if (!TT_MEM.aim || frame - TT_MEM.aimFrame >= 20 ||
      (target && TT_MEM.aimTarget !== target.id)) {
    TT_MEM.aim = ttAim(you, enemies, walls, env, target ? target.id : null);
    TT_MEM.aimFrame = frame;
    TT_MEM.aimTarget = target ? target.id : null;
  }
  const aimSol = TT_MEM.aim;

  /* --- path (cached) --- */
  const cell = grid.cell;
  const sc0 = Math.max(0, Math.min(grid.cols - 1, Math.floor(you.x / cell)));
  const sr0 = Math.max(0, Math.min(grid.rows - 1, Math.floor(you.y / cell)));
  const startNode = sr0 * grid.cols + sc0;
  let goalNode = startNode;
  if (target) {
    const gc = Math.max(0, Math.min(grid.cols - 1, Math.floor(target.x / cell)));
    const gr = Math.max(0, Math.min(grid.rows - 1, Math.floor(target.y / cell)));
    goalNode = gr * grid.cols + gc;
  }
  if (TT_MEM.repath || !TT_MEM.path || frame - TT_MEM.pathFrame > 18 || TT_MEM.pathGoal !== goalNode) {
    let p = ttBfs(grid, startNode, goalNode);
    if (!p || !p.length) p = [startNode];
    TT_MEM.path = p;
    TT_MEM.pathFrame = frame;
    TT_MEM.pathGoal = goalNode;
    TT_MEM.wpIdx = 0;
    TT_MEM.repath = false;
  }
  const path = TT_MEM.path;
  let wi = Math.min(TT_MEM.wpIdx, path.length - 1);
  for (let g = 0; g < 8; g++) {
    if (wi >= path.length - 1) break;
    const nd = grid.nodes[path[wi]];
    const dx = nd.x - you.x, dy = nd.y - you.y;
    if (dx * dx + dy * dy < 576) wi++; else break;
  }
  let chosen = wi;
  for (let j = Math.min(path.length - 1, wi + 2); j > wi; j--) {
    const nd = grid.nodes[path[j]];
    if (ttClear(you.x, you.y, nd.x, nd.y, 9, walls)) { chosen = j; break; }
  }
  TT_MEM.wpIdx = chosen;
  const wp = grid.nodes[path[chosen]];

  /* --- out --- */
  const out = { up: false, down: false, left: false, right: false, fire: false };

  /* --- choose heading --- */
  const haveAim = !!aimSol;
  const staleAim = haveAim && distT > 120 && (frame - TT_MEM.lastFireOk) > 95;
  const aimDrive = haveAim && !staleAim && distT < 560;

  let desired;
  if (aimDrive) desired = aimSol.dir;
  else {
    const dx = wp.x - you.x, dy = wp.y - you.y;
    desired = (dx * dx + dy * dy < 4) ? you.angle : Math.atan2(dy, dx);
  }

  const dAng = ttDA(you.angle, desired);
  const DEAD = 0.13;
  if (dAng > DEAD) out.right = true;
  else if (dAng < -DEAD) out.left = true;

  const ca = Math.cos(you.angle), sa = Math.sin(you.angle);
  const aheadClear = ttClear(you.x, you.y, you.x + ca * 28, you.y + sa * 28, 9, walls);
  const behindClear = ttClear(you.x, you.y, you.x - ca * 28, you.y - sa * 28, 9, walls);

  if (aimDrive) {
    if (distT > 265 && aheadClear) out.up = true;
    else if (distT < 105 && behindClear) out.down = true;
    else if (distT > 150 && Math.abs(dAng) < 0.4 && aheadClear) out.up = true;
    else if (!aheadClear && behindClear) out.down = true;
  } else {
    const dx = wp.x - you.x, dy = wp.y - you.y;
    const dWp = ttDA(you.angle, Math.atan2(dy, dx));
    if (Math.abs(dWp) < 1.25 && aheadClear) out.up = true;
    else if (Math.abs(dWp) > 2.0 && behindClear) out.down = true;
  }

  /* --- fire --- */
  const bmax = env.bmax || 5;
  if (aimSol && you.bullets < bmax && (frame - TT_MEM.lastFire) >= 12) {
    const ad = Math.abs(ttDA(you.angle, aimSol.dir));
    if (ad < 0.14) {
      out.fire = true;
      TT_MEM.lastFire = frame;
      TT_MEM.lastFireOk = frame;
    }
  }
  if (out.fire) TT_MEM.lastFireOk = frame;

  /* --- dodge --- */
  const paths = ttBulletPaths(you, bullets, walls);
  if (paths.length) {
    const d = ttDodge(you, out, paths, walls, env);
    out.up = !!d.up; out.down = !!d.down; out.left = !!d.left; out.right = !!d.right;
  }

  /* --- stuck detection --- */
  TT_MEM.samples.push({ f: frame, x: you.x, y: you.y });
  while (TT_MEM.samples.length > 2 && frame - TT_MEM.samples[0].f > 64) TT_MEM.samples.shift();
  if (TT_MEM.samples.length >= 2) {
    const s0 = TT_MEM.samples[0];
    if (frame - s0.f >= 56) {
      const dx = you.x - s0.x, dy = you.y - s0.y;
      if (dx * dx + dy * dy < 196) {
        TT_MEM.stuckCount++;
        TT_MEM.repath = true;
        TT_MEM.path = null;
        TT_MEM.forceMoveUntil = frame + 22;
        TT_MEM.samples = [{ f: frame, x: you.x, y: you.y }];
      }
    }
  }

  if (frame < TT_MEM.forceMoveUntil) {
    out.up = false; out.down = false; out.left = false; out.right = false;
    const odd = (TT_MEM.stuckCount & 1) === 1;
    if (odd) {
      out.down = true;
      out.left = true;
    } else {
      out.up = aheadClear;
      out.down = !aheadClear && behindClear;
      out.right = true;
    }
  }

  return out;
}
