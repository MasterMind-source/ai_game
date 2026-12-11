/* ===================== Tank Trouble — Battle AI ===================== */

const TT_PI2 = Math.PI * 2;
const TT_IDLE = { up: false, down: false, left: false, right: false, fire: false };

function ttNorm(a) {
  a %= TT_PI2;
  if (a > Math.PI) a -= TT_PI2;
  else if (a < -Math.PI) a += TT_PI2;
  return a;
}
function ttClamp(v, lo, hi) { return v < lo ? lo : (v > hi ? hi : v); }

/* ---------- wall spatial hash ---------- */
function ttBuildHash(walls, W, H, bs, pad) {
  const cols = Math.max(1, Math.ceil(W / bs) + 1);
  const rows = Math.max(1, Math.ceil(H / bs) + 1);
  const g = new Array(cols * rows);
  for (let i = 0; i < g.length; i++) g[i] = null;
  for (let n = 0; n < walls.length; n++) {
    const w = walls[n];
    let x0 = Math.floor((w.x - pad) / bs), x1 = Math.floor((w.x + w.w + pad) / bs);
    let y0 = Math.floor((w.y - pad) / bs), y1 = Math.floor((w.y + w.h + pad) / bs);
    if (x0 < 0) x0 = 0;
    if (y0 < 0) y0 = 0;
    if (x1 > cols - 1) x1 = cols - 1;
    if (y1 > rows - 1) y1 = rows - 1;
    for (let y = y0; y <= y1; y++) {
      for (let x = x0; x <= x1; x++) {
        const k = y * cols + x;
        if (!g[k]) g[k] = [];
        g[k].push(w);
      }
    }
  }
  return { bs: bs, cols: cols, rows: rows, grid: g };
}

function ttHit(x, y, r, hash) {
  let i = Math.floor(x / hash.bs), j = Math.floor(y / hash.bs);
  if (i < 0) i = 0; else if (i >= hash.cols) i = hash.cols - 1;
  if (j < 0) j = 0; else if (j >= hash.rows) j = hash.rows - 1;
  const arr = hash.grid[j * hash.cols + i];
  if (!arr) return false;
  const r2 = r * r;
  for (let k = 0; k < arr.length; k++) {
    const w = arr[k];
    const cx = x < w.x ? w.x : (x > w.x + w.w ? w.x + w.w : x);
    const cy = y < w.y ? w.y : (y > w.y + w.h ? w.y + w.h : y);
    const dx = x - cx, dy = y - cy;
    if (dx * dx + dy * dy < r2) return true;
  }
  return false;
}

function ttSegClear(x0, y0, x1, y1, r, hash) {
  const dx = x1 - x0, dy = y1 - y0;
  const d = Math.sqrt(dx * dx + dy * dy);
  if (d < 0.01) return !ttHit(x0, y0, r, hash);
  const n = Math.ceil(d / 4);
  for (let i = 1; i <= n; i++) {
    const t = i / n;
    if (ttHit(x0 + dx * t, y0 + dy * t, r, hash)) return false;
  }
  return true;
}

/* ===================== persistent memory ===================== */
let G = null;

function ttInit(st) {
  const env = st.env, arena = st.arena, walls = arena.walls;
  const cell = env.cell;
  const cols = Math.max(2, Math.round(arena.width / cell));
  const rows = Math.max(2, Math.round(arena.height / cell));
  const hash = ttBuildHash(walls, arena.width, arena.height, 40, 12);

  const N = cols * rows;
  const centers = new Array(N);
  const nodeOK = new Uint8Array(N);
  for (let j = 0; j < rows; j++) {
    for (let i = 0; i < cols; i++) {
      const x = (i + 0.5) * cell, y = (j + 0.5) * cell;
      centers[j * cols + i] = { x: x, y: y };
      nodeOK[j * cols + i] = ttHit(x, y, env.tankR + 0.6, hash) ? 0 : 1;
    }
  }

  const adj = new Uint8Array(N);
  const R = env.tankR - 0.6;
  for (let j = 0; j < rows; j++) {
    for (let i = 0; i < cols; i++) {
      const k = j * cols + i;
      if (!nodeOK[k]) continue;
      const a = centers[k];
      if (i + 1 < cols && nodeOK[k + 1] &&
          ttSegClear(a.x, a.y, centers[k + 1].x, centers[k + 1].y, R, hash)) adj[k] |= 2;
      if (i - 1 >= 0 && nodeOK[k - 1] &&
          ttSegClear(a.x, a.y, centers[k - 1].x, centers[k - 1].y, R, hash)) adj[k] |= 1;
      if (j + 1 < rows && nodeOK[k + cols] &&
          ttSegClear(a.x, a.y, centers[k + cols].x, centers[k + cols].y, R, hash)) adj[k] |= 8;
      if (j - 1 >= 0 && nodeOK[k - cols] &&
          ttSegClear(a.x, a.y, centers[k - cols].x, centers[k - cols].y, R, hash)) adj[k] |= 4;
    }
  }

  G = {
    round: st.round,
    lastFrame: 0,
    hash: hash,
    cols: cols, rows: rows, cell: cell,
    centers: centers, nodeOK: nodeOK, adj: adj,

    path: null, pathI: 0, pathFrame: -999, pathGoal: -1,
    hist: [],
    intent: 0,
    ev: {}, vel: {},
    aim: null, aimFull: -999,
    lastFire: -999,
    recoverUntil: -1, recoverDir: 1, recoverTurn: 0,
    stand: 0,
    dodgeAct: null, dodgeFrame: -999,
    lastUp: false,
    side: Math.random() < 0.5 ? -1 : 1
  };
}

function ttCellIndex(x, y) {
  let i = Math.floor(x / G.cell), j = Math.floor(y / G.cell);
  i = ttClamp(i, 0, G.cols - 1);
  j = ttClamp(j, 0, G.rows - 1);
  return j * G.cols + i;
}

function ttNearestOK(idx) {
  if (idx >= 0 && G.nodeOK[idx]) return idx;
  const ci = idx % G.cols, cj = (idx - ci) / G.cols;
  let best = -1, bd = 1e18;
  for (let j = 0; j < G.rows; j++) {
    for (let i = 0; i < G.cols; i++) {
      const k = j * G.cols + i;
      if (!G.nodeOK[k]) continue;
      const d = (i - ci) * (i - ci) + (j - cj) * (j - cj);
      if (d < bd) { bd = d; best = k; }
    }
  }
  return best;
}

function ttBFS(start, goal) {
  if (start < 0 || goal < 0) return null;
  if (start === goal) return [start];
  const cols = G.cols, adj = G.adj, N = G.cols * G.rows;
  const prev = new Int32Array(N);
  prev.fill(-2);
  const q = [start];
  prev[start] = -1;
  let head = 0, found = false;
  while (head < q.length) {
    const cur = q[head++];
    if (cur === goal) { found = true; break; }
    const m = adj[cur];
    let n;
    if (m & 1) { n = cur - 1; if (prev[n] === -2) { prev[n] = cur; q.push(n); } }
    if (m & 2) { n = cur + 1; if (prev[n] === -2) { prev[n] = cur; q.push(n); } }
    if (m & 4) { n = cur - cols; if (prev[n] === -2) { prev[n] = cur; q.push(n); } }
    if (m & 8) { n = cur + cols; if (prev[n] === -2) { prev[n] = cur; q.push(n); } }
  }
  if (!found && prev[goal] === -2) return null;
  const path = [];
  let c = goal, guard = 0;
  while (c !== -1 && guard++ < 512) { path.push(c); c = prev[c]; }
  path.reverse();
  return path;
}

function ttSmooth(cells) {
  const centers = G.centers, hash = G.hash, r = 8.2;
  if (!cells || cells.length === 0) return [];
  if (cells.length === 1) return [centers[cells[0]]];
  const out = [];
  let i = 0, guard = 0;
  while (i < cells.length - 1 && guard++ < 128) {
    let far = i + 1;
    const a = centers[cells[i]];
    for (let j = cells.length - 1; j > i + 1; j--) {
      const b = centers[cells[j]];
      if (ttSegClear(a.x, a.y, b.x, b.y, r, hash)) { far = j; break; }
    }
    out.push(centers[cells[far]]);
    i = far;
  }
  if (out.length === 0) out.push(centers[cells[cells.length - 1]]);
  return out;
}

/* ---------- bullet ray simulation (aim search) ---------- */
function ttRay(st, hash, me, ang, foes, maxF) {
  const env = st.env;
  const spd = env.bspd, TR = env.tankR;

  const ca = Math.cos(ang), sa = Math.sin(ang);
  let d0 = TR + 4;
  let x = me.x + ca * d0, y = me.y + sa * d0;
  let guard = 0;
  while (d0 > 1 && ttHit(x, y, 2.5, hash) && guard++ < 12) {
    d0 -= 3;
    x = me.x + ca * d0;
    y = me.y + sa * d0;
  }

  let vx = ca * spd + (me.vx || 0) * 0.35;
  let vy = sa * spd + (me.vy || 0) * 0.35;

  let self = false;
  const SUB = 3, inv = 1 / SUB;
  for (let f = 1; f <= maxF; f++) {
    for (let s = 0; s < SUB; s++) {
      let nx = x + vx * inv;
      if (ttHit(nx, y, 2.5, hash)) { vx = -vx; nx = x; }
      let ny = y + vy * inv;
      if (ttHit(nx, ny, 2.5, hash)) { vy = -vy; ny = y; }
      x = nx; y = ny;

      const t = f - 1 + (s + 1) * inv;

      if (!self && t > env.selfSafe) {
        const sx = x - me.x, sy = y - me.y;
        if (sx * sx + sy * sy < (TR + 1.5) * (TR + 1.5)) self = true;
      }

      for (let k = 0; k < foes.length; k++) {
        const e = foes[k];
        const v = G.vel[e.id];
        let ex = e.x, ey = e.y;
        if (v) {
          const tt = t < 26 ? t : 26;
          ex += v.vx * tt;
          ey += v.vy * tt;
        }
        const dx = x - ex, dy = y - ey;
        if (dx * dx + dy * dy < (TR + 3) * (TR + 3)) {
          return { hit: true, t: t, id: e.id, self: self };
        }
      }
    }
  }
  return { hit: false, t: maxF, id: null, self: self };
}

function ttSearchAim(st, me, foes) {
  const hash = G.hash;
  const list = [];
  const N = 48;
  for (let i = 0; i < N; i++) {
    const a = -Math.PI + (i / N) * TT_PI2;
    const r = ttRay(st, hash, me, a, foes, 110);
    if (r.hit) list.push({ a: a, t: r.t, id: r.id, self: r.self });
  }
  if (list.length === 0) return null;
  list.sort(function (p, q) { return p.t - q.t; });

  let best = null;
  function consider(a, t, id, self) {
    let sc = 900 - t * 4;
    if (self) sc -= 950;
    if (!best || sc > best.sc) {
      best = { ang: a, t: t, id: id, self: self, sc: sc };
    }
  }
  const top = list.length < 3 ? list.length : 3;
  for (let k = 0; k < top; k++) {
    const b = list[k];
    consider(b.a, b.t, b.id, b.self);
    const offs = [-0.06, -0.03, 0.03, 0.06];
    for (let q = 0; q < offs.length; q++) {
      const a = b.a + offs[q];
      const r = ttRay(st, hash, me, a, foes, 110);
      if (r.hit && r.t <= b.t + 14) consider(a, r.t, r.id, r.self);
    }
  }
  return best;
}

/* ---------- bullet trajectory trace (dodge) ---------- */
function ttTraceBullet(st, hash, bx, by, bvx, bvy, frames) {
  const out = new Array(frames * 2);
  let x = bx, y = by, vx = bvx, vy = bvy;
  const inv = 1 / 3;
  for (let f = 0; f < frames; f++) {
    for (let s = 0; s < 3; s++) {
      let nx = x + vx * inv;
      if (ttHit(nx, y, 2.5, hash)) { vx = -vx; nx = x; }
      let ny = y + vy * inv;
      if (ttHit(nx, ny, 2.5, hash)) { vy = -vy; ny = y; }
      x = nx; y = ny;
    }
    out[f * 2] = x;
    out[f * 2 + 1] = y;
  }
  return out;
}

function ttSimTank(st, me, act, frames) {
  const env = st.env;
  let x = me.x, y = me.y, a = me.angle;
  let vx = me.vx || 0, vy = me.vy || 0;
  const res = new Array(frames);
  for (let f = 0; f < frames; f++) {
    if (act.turn < 0) a -= env.turn;
    else if (act.turn > 0) a += env.turn;
    const fx = Math.cos(a), fy = Math.sin(a);
    if (act.acc === 1) { vx += fx * env.acc; vy += fy * env.acc; }
    else if (act.acc === -1) { vx -= fx * env.acc; vy -= fy * env.acc; }
    vx *= env.fric; vy *= env.fric;
    const sp = Math.sqrt(vx * vx + vy * vy);
    if (sp > env.vmax) { vx = vx / sp * env.vmax; vy = vy / sp * env.vmax; }
    x += vx; y += vy;
    res[f] = [x, y];
  }
  return res;
}

/* ===================== main decision ===================== */
function ai(state) {
  try {
    return ttDecide(state);
  } catch (e) {
    return { up: false, down: false, left: false, right: false, fire: false };
  }
}

function ttDecide(st) {
  const you = st.you, env = st.env, nowF = st.frame;

  if (!G || G.round !== st.round || nowF < G.lastFrame) ttInit(st);
  G.lastFrame = nowF;

  const out = { up: false, down: false, left: false, right: false, fire: false };
  if (!you || !you.alive) return out;

  /* ---- enemies ---- */
  const foes = [];
  for (let i = 0; i < st.tanks.length; i++) {
    const t = st.tanks[i];
    if (t.isYou || !t.alive) continue;
    foes.push(t);
  }
  if (foes.length === 0) return out;

  /* ---- enemy velocity estimation ---- */
  for (let i = 0; i < foes.length; i++) {
    const t = foes[i];
    const p = G.ev[t.id];
    if (p && nowF > p.f) {
      const df = nowF - p.f;
      if (df >= 2 && df <= 18) {
        G.vel[t.id] = { vx: (t.x - p.x) / df, vy: (t.y - p.y) / df };
      }
    }
    G.ev[t.id] = { x: t.x, y: t.y, f: nowF };
  }

  /* ---- position history / stuck detection ---- */
  G.hist.push({ f: nowF, x: you.x, y: you.y });
  while (G.hist.length > 40) G.hist.shift();
  if (G.lastUp) G.intent += 4; else G.intent = Math.max(0, G.intent - 4);

  let stuck = false;
  if (G.intent > 50) {
    for (let i = 0; i < G.hist.length; i++) {
      if (nowF - G.hist[i].f >= 60) {
        const dx = you.x - G.hist[i].x, dy = you.y - G.hist[i].y;
        if (dx * dx + dy * dy < 13 * 13) stuck = true;
        break;
      }
    }
  }

  if (stuck && nowF > G.recoverUntil) {
    G.recoverUntil = nowF + 40;
    G.recoverDir = Math.random() < 0.5 ? 1 : -1;
    let lt = 0, rt = 0;
    for (let d = 8; d <= 40; d += 8) {
      if (!ttHit(you.x + Math.cos(you.angle - d * 0.03) * (you.x * 0 + d + 10),
                 you.y + Math.sin(you.angle - d * 0.03) * (d + 10), env.tankR, G.hash)) lt++;
      if (!ttHit(you.x + Math.cos(you.angle + d * 0.03) * (d + 10),
                 you.y + Math.sin(you.angle + d * 0.03) * (d + 10), env.tankR, G.hash)) rt++;
    }
    G.recoverTurn = lt >= rt ? -1 : 1;
    G.path = null;
    G.pathFrame = -999;
    G.intent = 0;
  }

  /* ---- nearest foe ---- */
  let near = foes[0], nd2 = 1e18;
  for (let i = 0; i < foes.length; i++) {
    const dx = foes[i].x - you.x, dy = foes[i].y - you.y;
    const d2 = dx * dx + dy * dy;
    if (d2 < nd2) { nd2 = d2; near = foes[i]; }
  }
  const nearDist = Math.sqrt(nd2);

  /* ---- aim solution (cached) ---- */
  let needFull = false;
  if (!G.aim) needFull = true;
  else if (nowF - G.aimFull >= 10) needFull = true;
  else {
    const r = ttRay(st, G.hash, you, G.aim.ang, foes, 110);
    if (r.hit && !r.self) G.aim = { ang: G.aim.ang, t: r.t, id: r.id, self: r.self, sc: 0 };
    else needFull = true;
  }
  if (needFull) {
    G.aim = ttSearchAim(st, you, foes);
    G.aimFull = nowF;
  }
  const aim = G.aim;

  /* ---- path planning ---- */
  const myCellRaw = ttCellIndex(you.x, you.y);
  const myCell = ttNearestOK(myCellRaw);
  const goalCell = ttNearestOK(ttCellIndex(near.x, near.y));

  let needPath = false;
  if (!G.path) needPath = true;
  else if (G.pathGoal !== goalCell) needPath = true;
  else if (nowF - G.pathFrame > 16) needPath = true;

  if (needPath && myCell >= 0 && goalCell >= 0) {
    const cells = ttBFS(myCell, goalCell);
    if (cells && cells.length) {
      G.path = ttSmooth(cells);
      if (G.path.length === 0) G.path = [G.centers[myCell]];
      G.pathI = 0;
    } else {
      G.path = null;
    }
    G.pathFrame = nowF;
    G.pathGoal = goalCell;
  }

  /* ---- waypoint ---- */
  let wp = null;
  if (G.path && G.path.length) {
    while (G.pathI < G.path.length - 1) {
      const q = G.path[G.pathI];
      const dx = q.x - you.x, dy = q.y - you.y;
      if (dx * dx + dy * dy < 30 * 30) G.pathI++;
      else break;
    }
    wp = G.path[G.pathI];
  }

  let wpAng;
  if (wp) wpAng = Math.atan2(wp.y - you.y, wp.x - you.x);
  else wpAng = Math.atan2(near.y - you.y, near.x - you.x);

  /* ---- movement + aim blending ---- */
  let faceAng = wpAng;
  let allowMove = true;

  if (aim && !aim.self) {
    if (nearDist < 150) {
      faceAng = aim.ang;
      if (Math.abs(ttNorm(aim.ang - you.angle)) > 0.36) allowMove = false;
    } else {
      const d = ttNorm(aim.ang - wpAng);
      faceAng = wpAng + ttClamp(d, -0.42, 0.42);
    }
  }

  if (!allowMove) G.stand += 4; else G.stand = 0;
  if (G.stand > 110) { allowMove = true; G.stand = 0; }

  const spd = Math.sqrt((you.vx || 0) * (you.vx || 0) + (you.vy || 0) * (you.vy || 0));

  /* ---- dodge evaluation ---- */
  let dodge = null;
  {
    const trajs = [];
    const bl = st.bullets;
    for (let i = 0; i < bl.length; i++) {
      const b = bl[i];
      const mine = (b.owner === you.id);
      const safe = mine ? env.selfSafe : 0;
      const pts = ttTraceBullet(st, G.hash, b.x, b.y, b.vx, b.vy, 54);
      let bd = 1e18, bf = 0;
      for (let f = 0; f < 54; f++) {
        const dx = pts[f * 2] - you.x, dy = pts[f * 2 + 1] - you.y;
        const d2 = dx * dx + dy * dy;
        if (d2 < bd) { bd = d2; bf = f; }
      }
      if (bd < 19 * 19 && bf >= safe - 1 && bf <= 46) {
        trajs.push({ pts: pts, safe: safe });
      }
    }

    if (trajs.length > 0) {
      const acts = [
        { acc: 1, turn: -1 }, { acc: 1, turn: 0 }, { acc: 1, turn: 1 },
        { acc: -1, turn: -1 }, { acc: -1, turn: 0 }, { acc: -1, turn: 1 },
        { acc: 0, turn: -1 }, { acc: 0, turn: 0 }, { acc: 0, turn: 1 }
      ];
      let bestSc = -1e18, bestAct = null;
      const FR = 26;
      for (let a = 0; a < acts.length; a++) {
        const sim = ttSimTank(st, you, acts[a], FR);
        let sc = 0;
        for (let t = 0; t < trajs.length; t++) {
          const tr = trajs[t];
          let m = 1e18;
          for (let f = 0; f < FR; f++) {
            if (f < tr.safe) continue;
            const bx = tr.pts[f * 2], by = tr.pts[f * 2 + 1];
            const p = sim[f];
            const dx = p[0] - bx, dy = p[1] - by;
            const d2 = dx * dx + dy * dy;
            if (d2 < m) m = d2;
          }
          sc += m > 1200 ? 1200 : m;
        }
        const end = sim[FR - 1];
        if (ttHit(end[0], end[1], env.tankR * 0.9, G.hash)) sc -= 3000;
        if (G.dodgeAct && acts[a].acc === G.dodgeAct.acc &&
            acts[a].turn === G.dodgeAct.turn) sc += 90;
        if (sc > bestSc) { bestSc = sc; bestAct = acts[a]; }
      }
      if (bestAct) dodge = bestAct;
    }
  }

  /* ---- build action ---- */
  if (nowF < G.recoverUntil) {
    out.down = true;
    if (G.recoverTurn < 0) out.left = true;
    else if (G.recoverTurn > 0) out.right = true;
    G.lastUp = false;
    if (G.aim && !G.aim.self && Math.abs(ttNorm(G.aim.ang - you.angle)) < 0.13) {
      if (you.bullets < env.bmax && nowF - G.lastFire >= env.fcool) {
        out.fire = true;
        G.lastFire = nowF;
      }
    }
    return out;
  }

  if (dodge) {
    G.dodgeAct = dodge;
    if (dodge.acc === 1) out.up = true;
    else if (dodge.acc === -1) out.down = true;
    if (dodge.turn < 0) out.left = true;
    else if (dodge.turn > 0) out.right = true;
  } else {
    G.dodgeAct = null;

    const dErr = ttNorm(faceAng - you.angle);
    const DZ = 0.13;

    if (dErr > DZ) out.right = true;
    else if (dErr < -DZ) out.left = true;

    if (allowMove) {
      if (Math.abs(dErr) < 0.55) {
        out.up = true;
      } else if (Math.abs(dErr) > 1.15 && spd > 1.0) {
        out.down = true;
      }
    } else {
      if (spd > 0.9) out.down = true;
    }

    if (out.up && out.down) out.down = false;
  }

  /* ---- fire ---- */
  if (!out.fire && aim && !aim.self && aim.t < 105) {
    const da = Math.abs(ttNorm(aim.ang - you.angle));
    const distToAim = Math.sqrt(
      (near.x - you.x) * (near.x - you.x) + (near.y - you.y) * (near.y - you.y)
    );
    const tol = ttClamp(16 / (distToAim + 1), 0.085, 0.14);
    if (da < tol &&
        you.bullets < env.bmax &&
        nowF - G.lastFire >= env.fcool) {
      out.fire = true;
      G.lastFire = nowF;
    }
  }

  G.lastUp = !!out.up;
  return out;
}
