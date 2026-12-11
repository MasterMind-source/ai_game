/* ================= Tank Trouble AI ================= */
let MEM = null;

const TWO_PI = Math.PI * 2;
const DX4 = [1, 0, -1, 0];
const DY4 = [0, 1, 0, -1];
const EMPTY_A = [];
const GC = 40, GN = 24, GMAX = GN * GN;

function clamp(v, a, b) { return v < a ? a : (v > b ? b : v); }

function na(a) {
  if (!isFinite(a)) return 0;
  a = a % TWO_PI;
  if (a > Math.PI) a -= TWO_PI;
  else if (a < -Math.PI) a += TWO_PI;
  return a;
}

function distRect(x, y, w) {
  const dx = Math.max(w.x - x, 0, x - (w.x + w.w));
  const dy = Math.max(w.y - y, 0, y - (w.y + w.h));
  return Math.sqrt(dx * dx + dy * dy);
}

/* ---------- wall hash grid (fast proximity queries) ---------- */
function buildWallGrid(walls) {
  const g = new Array(GMAX);
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    const x0 = Math.floor((w.x - 14) / GC), x1 = Math.floor((w.x + w.w + 14) / GC);
    const y0 = Math.floor((w.y - 14) / GC), y1 = Math.floor((w.y + w.h + 14) / GC);
    for (let x = x0; x <= x1; x++) {
      for (let y = y0; y <= y1; y++) {
        const bx = clamp(x + 2, 0, GN - 1), by = clamp(y + 2, 0, GN - 1);
        const k = bx + by * GN;
        let a = g[k];
        if (!a) { a = []; g[k] = a; }
        a.push(i);
      }
    }
  }
  return g;
}

function nearWalls(g, x, y) {
  const bx = clamp(Math.floor(x / GC) + 2, 0, GN - 1);
  const by = clamp(Math.floor(y / GC) + 2, 0, GN - 1);
  const a = g[bx + by * GN];
  return a || EMPTY_A;
}

function segClear(g, walls, x1, y1, x2, y2, r) {
  const dx = x2 - x1, dy = y2 - y1;
  const len = Math.sqrt(dx * dx + dy * dy);
  const steps = Math.max(2, Math.ceil(len / 5));
  for (let s = 0; s <= steps; s++) {
    const t = s / steps;
    const x = x1 + dx * t, y = y1 + dy * t;
    const arr = nearWalls(g, x, y);
    for (let k = 0; k < arr.length; k++) {
      if (distRect(x, y, walls[arr[k]]) < r) return false;
    }
  }
  return true;
}

/* ---------- navigation graph (per round) ---------- */
function buildNav(state) {
  const env = state.env;
  const cell = Math.max(20, env.cell);
  const W = state.arena.width, H = state.arena.height;
  const cols = Math.max(1, Math.round(W / cell));
  const rows = Math.max(1, Math.round(H / cell));
  const walls = state.arena.walls;
  const g = buildWallGrid(walls);
  const n = cols * rows;
  const free = new Uint8Array(n);
  const r = env.tankR + 2.5;

  for (let j = 0; j < rows; j++) {
    for (let i = 0; i < cols; i++) {
      const x = i * cell + cell / 2, y = j * cell + cell / 2;
      let ok = 1;
      const arr = nearWalls(g, x, y);
      for (let k = 0; k < arr.length; k++) {
        if (distRect(x, y, walls[arr[k]]) < r) { ok = 0; break; }
      }
      free[i + j * cols] = ok;
    }
  }

  const link = new Uint8Array(n * 4);
  for (let j = 0; j < rows; j++) {
    for (let i = 0; i < cols; i++) {
      const idx = i + j * cols;
      if (!free[idx]) continue;
      const x = i * cell + cell / 2, y = j * cell + cell / 2;
      if (i + 1 < cols && free[idx + 1]) {
        link[idx * 4 + 0] = segClear(g, walls, x, y, x + cell, y, env.tankR + 1) ? 1 : 0;
      }
      if (j + 1 < rows && free[idx + cols]) {
        link[idx * 4 + 1] = segClear(g, walls, x, y, x, y + cell, env.tankR + 1) ? 1 : 0;
      }
      if (i > 0) link[idx * 4 + 2] = link[(idx - 1) * 4 + 0];
      if (j > 0) link[idx * 4 + 3] = link[(idx - cols) * 4 + 1];
    }
  }
  return { cols: cols, rows: rows, cell: cell, walls: walls, wallGrid: g, free: free, link: link, w: W, h: H };
}

function cellAt(nav, x, y) {
  const i = clamp(Math.floor(x / nav.cell), 0, nav.cols - 1);
  const j = clamp(Math.floor(y / nav.cell), 0, nav.rows - 1);
  return i + j * nav.cols;
}

function nearestFree(nav, idx) {
  if (nav.free[idx]) return idx;
  const i0 = idx % nav.cols, j0 = (idx / nav.cols) | 0;
  for (let r = 1; r < 7; r++) {
    for (let dj = -r; dj <= r; dj++) {
      for (let di = -r; di <= r; di++) {
        if (Math.max(Math.abs(di), Math.abs(dj)) !== r) continue;
        const i = i0 + di, j = j0 + dj;
        if (i < 0 || j < 0 || i >= nav.cols || j >= nav.rows) continue;
        const k = i + j * nav.cols;
        if (nav.free[k]) return k;
      }
    }
  }
  return idx;
}

function findPath(nav, si, gi) {
  if (si === gi) return [si];
  const n = nav.free.length;
  const prev = new Int32Array(n);
  for (let i = 0; i < n; i++) prev[i] = -1;
  const q = new Int32Array(n);
  let qh = 0, qt = 0;
  q[qt++] = si;
  prev[si] = si;
  let found = false;
  while (qh < qt) {
    const cur = q[qh++];
    if (cur === gi) { found = true; break; }
    const ci = cur % nav.cols, cj = (cur / nav.cols) | 0;
    for (let d = 0; d < 4; d++) {
      const nx = ci + DX4[d], ny = cj + DY4[d];
      if (nx < 0 || ny < 0 || nx >= nav.cols || ny >= nav.rows) continue;
      const ni = nx + ny * nav.cols;
      if (prev[ni] !== -1 || !nav.free[ni]) continue;
      if (!nav.link[cur * 4 + d]) continue;
      prev[ni] = cur;
      q[qt++] = ni;
    }
  }
  if (!found) return null;
  const path = [];
  let c = gi;
  let guard = 0;
  while (c !== si && guard++ < 4096) { path.push(c); c = prev[c]; }
  path.push(si);
  path.reverse();
  return path;
}

/* ---------- tank physics mirror ---------- */
function resolveTank(p, nav, r) {
  for (let it = 0; it < 2; it++) {
    const arr = nearWalls(nav.wallGrid, p.x, p.y);
    let any = false;
    for (let k = 0; k < arr.length; k++) {
      const w = nav.walls[arr[k]];
      const cx = clamp(p.x, w.x, w.x + w.w), cy = clamp(p.y, w.y, w.y + w.h);
      const dx = p.x - cx, dy = p.y - cy;
      const d = Math.sqrt(dx * dx + dy * dy);
      if (d >= r) continue;
      let nx, ny;
      if (d > 1e-4) { nx = dx / d; ny = dy / d; }
      else {
        const l = p.x - w.x, rr = w.x + w.w - p.x, t = p.y - w.y, b = w.y + w.h - p.y;
        const m = Math.min(l, rr, t, b);
        if (m === l) { nx = -1; ny = 0; }
        else if (m === rr) { nx = 1; ny = 0; }
        else if (m === t) { nx = 0; ny = -1; }
        else { nx = 0; ny = 1; }
      }
      const pen = r - d;
      p.x += nx * pen; p.y += ny * pen;
      const vn = p.vx * nx + p.vy * ny;
      if (vn < 0) { p.vx -= 1.2 * vn * nx; p.vy -= 1.2 * vn * ny; }
      any = true;
    }
    if (!any) break;
  }
  p.x = clamp(p.x, r, nav.w - r);
  p.y = clamp(p.y, r, nav.h - r);
}

function stepTank(p, act, env, nav) {
  if (act.left) p.angle -= env.turn;
  if (act.right) p.angle += env.turn;
  const c = Math.cos(p.angle), s = Math.sin(p.angle);
  if (act.up) { p.vx += c * env.acc; p.vy += s * env.acc; }
  if (act.down) { p.vx -= c * env.acc; p.vy -= s * env.acc; }
  const sp = Math.sqrt(p.vx * p.vx + p.vy * p.vy);
  if (sp > env.vmax) { const k = env.vmax / sp; p.vx *= k; p.vy *= k; }
  p.vx *= env.fric; p.vy *= env.fric;
  p.x += p.vx; p.y += p.vy;
  resolveTank(p, nav, env.tankR);
}

/* ---------- bullet tracing ---------- */
function traceBullet(nav, env, sx, sy, dir, tvx, tvy, frames, preds, selfPos, biasId) {
  const sp = env.bspd;
  let vx = Math.cos(dir) * sp + tvx * 0.35;
  let vy = Math.sin(dir) * sp + tvy * 0.35;
  let x = sx, y = sy;
  let danger = false;
  const safeF = env.selfSafe + 4;

  for (let f = 0; f < frames; f++) {
    for (let s = 0; s < 3; s++) {
      x += vx / 3; y += vy / 3;
      const arr = nearWalls(nav.wallGrid, x, y);
      for (let k = 0; k < arr.length; k++) {
        const w = nav.walls[arr[k]];
        const cx = clamp(x, w.x, w.x + w.w), cy = clamp(y, w.y, w.y + w.h);
        const dx = x - cx, dy = y - cy;
        const d = Math.sqrt(dx * dx + dy * dy);
        if (d >= 2.6) continue;
        let nx, ny;
        if (d > 1e-4) { nx = dx / d; ny = dy / d; }
        else {
          const l = x - w.x, rr = w.x + w.w - x, t = y - w.y, b = w.y + w.h - y;
          const m = Math.min(l, rr, t, b);
          if (m === l) { nx = -1; ny = 0; }
          else if (m === rr) { nx = 1; ny = 0; }
          else if (m === t) { nx = 0; ny = -1; }
          else { nx = 0; ny = 1; }
        }
        x += nx * (2.6 - d); y += ny * (2.6 - d);
        const vn = vx * nx + vy * ny;
        if (vn < 0) { vx -= 2 * vn * nx; vy -= 2 * vn * ny; }
      }
    }

    for (let t = 0; t < preds.length; t++) {
      const p = preds[t];
      const pf = Math.min(f, 28);
      const ex = p.x + p.vx * pf, ey = p.y + p.vy * pf;
      const dx = x - ex, dy = y - ey;
      if (dx * dx + dy * dy < 144) {
        return { hit: true, id: p.id, f: f, x: x, y: y, self: false };
      }
    }

    if (selfPos && f > safeF) {
      const dx = x - selfPos.x, dy = y - selfPos.y;
      if (dx * dx + dy * dy < 81) danger = true;
    }
  }
  return { hit: false, id: -1, f: frames, x: x, y: y, self: danger };
}

function predictBullet(nav, b, FR, out) {
  let x = b.x, y = b.y, vx = b.vx, vy = b.vy;
  let n = 0;
  for (let f = 0; f < FR; f++) {
    for (let s = 0; s < 3; s++) {
      x += vx / 3; y += vy / 3;
      const arr = nearWalls(nav.wallGrid, x, y);
      for (let k = 0; k < arr.length; k++) {
        const w = nav.walls[arr[k]];
        const cx = clamp(x, w.x, w.x + w.w), cy = clamp(y, w.y, w.y + w.h);
        const dx = x - cx, dy = y - cy;
        const d = Math.sqrt(dx * dx + dy * dy);
        if (d >= 2.6) continue;
        let nx, ny;
        if (d > 1e-4) { nx = dx / d; ny = dy / d; }
        else {
          const l = x - w.x, rr = w.x + w.w - x, t = y - w.y, bb = w.y + w.h - y;
          const m = Math.min(l, rr, t, bb);
          if (m === l) { nx = -1; ny = 0; }
          else if (m === rr) { nx = 1; ny = 0; }
          else if (m === t) { nx = 0; ny = -1; }
          else { nx = 0; ny = 1; }
        }
        x += nx * (2.6 - d); y += ny * (2.6 - d);
        const vn = vx * nx + vy * ny;
        if (vn < 0) { vx -= 2 * vn * nx; vy -= 2 * vn * ny; }
      }
    }
    out[n++] = x;
    out[n++] = y;
  }
}

/* ---------- aim scan (coarse + local refine) ---------- */
function doAimScan(nav, env, me, preds, fr, curTarget) {
  let best = null;
  const N = 32;
  for (let i = 0; i < N; i++) {
    const a = -Math.PI + (i + 0.5) * TWO_PI / N;
    const r = traceBullet(nav, env, me.x, me.y, a, me.vx, me.vy, 120, preds, null, curTarget);
    if (!r.hit) continue;
    let sc = 620 - r.f * 2.2;
    if (r.id === curTarget) sc += 90;
    if (!best || sc > best.sc) best = { sc: sc, angle: a, id: r.id, f: r.f };
  }
  if (best) {
    const base = best.angle;
    for (let d = -0.09; d <= 0.0901; d += 0.03) {
      const a = na(base + d);
      const r = traceBullet(nav, env, me.x, me.y, a, me.vx, me.vy, 120, preds, null, curTarget);
      if (!r.hit) continue;
      let sc = 620 - r.f * 2.2;
      if (r.id === curTarget) sc += 90;
      if (sc > best.sc) best = { sc: sc, angle: a, id: r.id, f: r.f };
    }
  }
  return {
    frame: fr,
    angle: best ? best.angle : null,
    id: best ? best.id : -1,
    f: best ? best.f : 0,
    sc: best ? best.sc : -1
  };
}

/* ---------- dodge evaluation ---------- */
function pickDodge(nav, state, me, base) {
  const env = state.env;
  const bs = state.bullets;
  if (!bs || !bs.length) return null;

  const list = [];
  for (let i = 0; i < bs.length; i++) {
    const b = bs[i];
    if (!isFinite(b.x) || !isFinite(b.y)) continue;
    const d = Math.sqrt((b.x - me.x) * (b.x - me.x) + (b.y - me.y) * (b.y - me.y));
    if (d < 300) list.push(b);
  }
  if (!list.length) return null;
  if (list.length > 6) {
    list.sort(function (a, b) {
      const da = (a.x - me.x) * (a.x - me.x) + (a.y - me.y) * (a.y - me.y);
      const db = (b.x - me.x) * (b.x - me.x) + (b.y - me.y) * (b.y - me.y);
      return da - db;
    });
    list.length = 6;
  }

  const FR = 40;
  const paths = [];
  for (let i = 0; i < list.length; i++) {
    const arr = new Float32Array(FR * 2);
    predictBullet(nav, list[i], FR, arr);
    paths.push(arr);
  }

  const acts = [
    { up: 1, right: 1 }, { up: 1 }, { up: 1, left: 1 },
    { down: 1, right: 1 }, { down: 1 }, { down: 1, left: 1 },
    { right: 1 }, { left: 1 }
  ];

  let best = null, bestD = -1, baseD = -1;

  for (let i = 0; i < acts.length; i++) {
    const a = acts[i];
    const p = { x: me.x, y: me.y, angle: me.angle, vx: me.vx, vy: me.vy };
    let md = 1e9;
    for (let f = 0; f < FR; f++) {
      stepTank(p, a, env, nav);
      for (let j = 0; j < paths.length; j++) {
        const dx = p.x - paths[j][f * 2], dy = p.y - paths[j][f * 2 + 1];
        const d2 = dx * dx + dy * dy;
        if (d2 < md) md = d2;
      }
    }
    const mdd = Math.sqrt(md);
    const isBase = (!!a.up === !!base.up) && (!!a.down === !!base.down) &&
                   (!!a.left === !!base.left) && (!!a.right === !!base.right);
    if (isBase && mdd > baseD) baseD = mdd;
    if (mdd > bestD) { bestD = mdd; best = a; }
  }

  if (baseD < 0) {
    const p2 = { x: me.x, y: me.y, angle: me.angle, vx: me.vx, vy: me.vy };
    let md2 = 1e9;
    for (let f = 0; f < FR; f++) {
      stepTank(p2, { up: !!base.up, down: !!base.down, left: !!base.left, right: !!base.right }, env, nav);
      for (let j = 0; j < paths.length; j++) {
        const dx = p2.x - paths[j][f * 2], dy = p2.y - paths[j][f * 2 + 1];
        const d2 = dx * dx + dy * dy;
        if (d2 < md2) md2 = d2;
      }
    }
    baseD = Math.sqrt(md2);
  }

  if (baseD > 13) return null;
  if (!best) return null;
  if (bestD <= baseD + 1.2) return null;
  return { up: !!best.up, down: !!best.down, left: !!best.left, right: !!best.right };
}

/* ================= main ================= */
function ai(state) {
  const out = { up: false, down: false, left: false, right: false, fire: false };
  try {
    if (!state || !state.you || !state.you.alive) return out;

    const env = state.env, me = state.you, fr = state.frame;

    if (!MEM || MEM.round !== state.round) {
      MEM = {
        round: state.round, nav: null,
        path: null, pathGoal: -1, pathFrame: -9999, forcePath: false,
        aim: null, lastFire: -9999,
        hist: [], escapeTo: -9999, escapeDir: 1,
        target: -1, eHist: {}
      };
    }
    if (!MEM.nav) MEM.nav = buildNav(state);
    const nav = MEM.nav;

    /* ---- enemy prediction ---- */
    const preds = [];
    const eh = MEM.eHist;
    if (state.tanks) {
      for (let i = 0; i < state.tanks.length; i++) {
        const t = state.tanks[i];
        if (t.isYou || !t.alive) continue;
        let e = eh[t.id];
        if (!e || fr <= e.f) {
          e = { f: fr, x: t.x, y: t.y, vx: 0, vy: 0 };
          eh[t.id] = e;
        } else {
          const dt = fr - e.f;
          let vx = (t.x - e.x) / dt, vy = (t.y - e.y) / dt;
          let sp = Math.sqrt(vx * vx + vy * vy);
          const cap = env.vmax * 1.1;
          if (sp > cap) { vx = vx / sp * cap; vy = vy / sp * cap; sp = cap; }
          if (sp > env.vmax * 2.6) { vx = 0; vy = 0; }
          vx = e.vx * 0.35 + vx * 0.65;
          vy = e.vy * 0.35 + vy * 0.65;
          e = { f: fr, x: t.x, y: t.y, vx: vx, vy: vy };
          eh[t.id] = e;
        }
        const ddx = t.x - me.x, ddy = t.y - me.y;
        preds.push({ id: t.id, x: t.x, y: t.y, vx: e.vx, vy: e.vy, d: Math.sqrt(ddx * ddx + ddy * ddy) });
      }
    }

    if (!preds.length) return out;

    /* ---- target selection with hysteresis ---- */
    let target = null, td = 1e18;
    for (let i = 0; i < preds.length; i++) {
      if (preds[i].d < td) { td = preds[i].d; target = preds[i]; }
    }
    if (MEM.target >= 0) {
      for (let i = 0; i < preds.length; i++) {
        if (preds[i].id === MEM.target && preds[i].d < td * 1.45) { target = preds[i]; break; }
      }
    }
    MEM.target = target.id;

    /* ---- path ---- */
    const meCell = nearestFree(nav, cellAt(nav, me.x, me.y));
    const goalCell = nearestFree(nav, cellAt(nav, target.x, target.y));

    const needPath = !MEM.path || MEM.pathGoal !== goalCell ||
                     (fr - MEM.pathFrame) > 18 || MEM.forcePath;
    if (needPath) {
      MEM.path = findPath(nav, meCell, goalCell);
      MEM.pathGoal = goalCell;
      MEM.pathFrame = fr;
      MEM.forcePath = false;
    }

    /* ---- waypoint ---- */
    let wpX = null, wpY = null;
    const losR = env.tankR + 1;
    if (segClear(nav.wallGrid, nav.walls, me.x, me.y, target.x, target.y, losR)) {
      wpX = target.x; wpY = target.y;
    } else if (MEM.path && MEM.path.length > 1) {
      let k = 1;
      for (let i = MEM.path.length - 1; i >= 1; i--) {
        const c = MEM.path[i];
        const cx = (c % nav.cols) * nav.cell + nav.cell / 2;
        const cy = ((c / nav.cols) | 0) * nav.cell + nav.cell / 2;
        if (segClear(nav.wallGrid, nav.walls, me.x, me.y, cx, cy, losR)) { k = i; break; }
      }
      const c = MEM.path[k];
      wpX = (c % nav.cols) * nav.cell + nav.cell / 2;
      wpY = ((c / nav.cols) | 0) * nav.cell + nav.cell / 2;
    } else {
      wpX = target.x; wpY = target.y;
    }

    let pathDir = Math.atan2(wpY - me.y, wpX - me.x);

    /* ---- aim scan (cached) ---- */
    const aimStale = !MEM.aim || (fr - MEM.aim.frame) >= 10;
    const aimDead = MEM.aim && MEM.aim.id >= 0 && !preds.some(function (p) { return p.id === MEM.aim.id; });
    if (aimStale || aimDead) {
      MEM.aim = doAimScan(nav, env, me, preds, fr, target.id);
    }

    /* ---- desired heading ---- */
    let desired = pathDir;
    if (MEM.aim && MEM.aim.angle !== null && (fr - MEM.aim.frame) < 40) {
      const da = Math.abs(na(MEM.aim.angle - pathDir));
      if (da < 1.10) desired = MEM.aim.angle;
      else if (target.d < 220) desired = MEM.aim.angle;
    }

    const diff = na(desired - me.angle);
    const DEAD = 0.13;
    if (diff > DEAD) out.right = true;
    else if (diff < -DEAD) out.left = true;

    if (Math.abs(diff) < 1.00) out.up = true;
    else if (Math.abs(diff) > 2.10) out.down = true;

    /* ---- stuck detection ---- */
    const h = MEM.hist;
    h.push({ f: fr, x: me.x, y: me.y });
    while (h.length && (fr - h[0].f) > 96) h.shift();

    let ref = null;
    for (let i = 0; i < h.length; i++) {
      if ((fr - h[i].f) >= 58) { ref = h[i]; break; }
    }

    if (ref && (out.up || out.down)) {
      const dx = me.x - ref.x, dy = me.y - ref.y;
      if (dx * dx + dy * dy < 144 && fr > MEM.escapeTo) {
        MEM.escapeTo = fr + 28;
        MEM.escapeDir = (Math.floor(fr / 28) % 2) ? 1 : -1;
        MEM.forcePath = true;
        MEM.pathFrame = -9999;
      }
    }

    if (fr < MEM.escapeTo) {
      out.up = true;
      out.down = false;
      out.left = false;
      out.right = false;
      if (MEM.escapeDir > 0) out.right = true;
      else out.left = true;
    }

    /* ---- dodge ---- */
    const dodge = pickDodge(nav, state, me, out);
    if (dodge) {
      out.up = dodge.up;
      out.down = dodge.down;
      out.left = dodge.left;
      out.right = dodge.right;
    }

    /* ---- fire ---- */
    if (me.bullets < env.bmax && (fr - MEM.lastFire) >= env.fcool) {
      const r = traceBullet(nav, env, me.x, me.y, me.angle, me.vx, me.vy, 110, preds,
                            { x: me.x, y: me.y }, target.id);
      if (r.hit && !r.self) {
        const reserveOk = me.bullets < 3;
        const pointBlank = r.f < 52;
        if (reserveOk || pointBlank) {
          out.fire = true;
          MEM.lastFire = fr;
        }
      }
    }

    return out;
  } catch (e) {
    return out;
  }
}
