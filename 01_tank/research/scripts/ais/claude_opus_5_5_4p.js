/* ===================== Tank Trouble AI ===================== */

const TT_MEM = {
  round: -1,
  grid: null,
  boxes: null,
  path: [],
  pathIdx: 0,
  pathFrame: -9999,
  pathGoal: -1,
  hist: {},
  lastFire: -9999,
  aim: null,
  stuckRef: null,
  stuckUntil: -1,
  turnBias: 1,
  dodgeUntil: -1
};

/* ---------- 数学 / 几何 ---------- */

function ttNorm(a) {
  while (a > Math.PI) a -= 6.283185307179586;
  while (a < -Math.PI) a += 6.283185307179586;
  return a;
}

function ttCircleRect(x, y, r, w) {
  const cx = x < w.x ? w.x : (x > w.x + w.w ? w.x + w.w : x);
  const cy = y < w.y ? w.y : (y > w.y + w.h ? w.y + w.h : y);
  const dx = x - cx, dy = y - cy;
  return dx * dx + dy * dy < r * r;
}

function ttPointBlocked(x, y, r, walls) {
  for (let i = 0; i < walls.length; i++) {
    if (ttCircleRect(x, y, r, walls[i])) return true;
  }
  return false;
}

function ttSegBox(x1, y1, x2, y2, w, r) {
  const bx1 = w.x - r, by1 = w.y - r;
  const bx2 = w.x + w.w + r, by2 = w.y + w.h + r;
  let t0 = 0, t1 = 1;
  const dx = x2 - x1, dy = y2 - y1;
  if (dx > -1e-9 && dx < 1e-9) {
    if (x1 < bx1 || x1 > bx2) return false;
  } else {
    let ta = (bx1 - x1) / dx, tb = (bx2 - x1) / dx;
    if (ta > tb) { const t = ta; ta = tb; tb = t; }
    if (ta > t0) t0 = ta;
    if (tb < t1) t1 = tb;
    if (t0 > t1) return false;
  }
  if (dy > -1e-9 && dy < 1e-9) {
    if (y1 < by1 || y1 > by2) return false;
  } else {
    let ta = (by1 - y1) / dy, tb = (by2 - y1) / dy;
    if (ta > tb) { const t = ta; ta = tb; tb = t; }
    if (ta > t0) t0 = ta;
    if (tb < t1) t1 = tb;
    if (t0 > t1) return false;
  }
  return true;
}

function ttSegClear(x1, y1, x2, y2, r, walls) {
  for (let i = 0; i < walls.length; i++) {
    if (ttSegBox(x1, y1, x2, y2, walls[i], r)) return false;
  }
  return true;
}

function ttInBoxes(x, y, boxes) {
  for (let i = 0; i < boxes.length; i++) {
    const b = boxes[i];
    if (x > b.x1 && x < b.x2 && y > b.y1 && y < b.y2) return true;
  }
  return false;
}

/* ---------- 寻路网格 ---------- */

function ttBuildGrid(arena, walls, cell, R) {
  const cols = Math.max(1, Math.round(arena.width / cell));
  const rows = Math.max(1, Math.round(arena.height / cell));
  const n = cols * rows;
  const blocked = new Uint8Array(n);
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const x = (c + 0.5) * cell, y = (r + 0.5) * cell;
      blocked[r * cols + c] = ttPointBlocked(x, y, R + 1.5, walls) ? 1 : 0;
    }
  }
  return { cols: cols, rows: rows, n: n, cell: cell, blocked: blocked };
}

function ttNearestClear(G, s) {
  if (!G.blocked[s]) return s;
  const cols = G.cols, rows = G.rows;
  const seen = new Uint8Array(G.n);
  seen[s] = 1;
  const q = [s];
  let head = 0;
  while (head < q.length) {
    const i = q[head++];
    if (!G.blocked[i]) return i;
    const c = i % cols, r = (i - c) / cols;
    const nb = [[c - 1, r], [c + 1, r], [c, r - 1], [c, r + 1]];
    for (let k = 0; k < 4; k++) {
      const nc = nb[k][0], nr = nb[k][1];
      if (nc < 0 || nr < 0 || nc >= cols || nr >= rows) continue;
      const j = nr * cols + nc;
      if (!seen[j]) { seen[j] = 1; q.push(j); }
    }
  }
  return s;
}

function ttBfs(G, s, g, walls, R) {
  const n = G.n, cols = G.cols;
  const prev = new Int32Array(n).fill(-2);
  prev[s] = -1;
  const q = [s];
  let head = 0;
  while (head < q.length) {
    const i = q[head++];
    if (i === g) break;
    const c = i % cols, r = (i - c) / cols;
    const cx = (c + 0.5) * G.cell, cy = (r + 0.5) * G.cell;
    const nb = [[c - 1, r], [c + 1, r], [c, r - 1], [c, r + 1]];
    for (let k = 0; k < 4; k++) {
      const nc = nb[k][0], nr = nb[k][1];
      if (nc < 0 || nr < 0 || nc >= cols || nr >= G.rows) continue;
      const j = nr * cols + nc;
      if (prev[j] !== -2 || G.blocked[j]) continue;
      if (!ttSegClear(cx, cy, (nc + 0.5) * G.cell, (nr + 0.5) * G.cell, R + 2, walls)) continue;
      prev[j] = i;
      q.push(j);
    }
  }
  if (prev[g] === -2) return null;
  const out = [];
  let i = g;
  while (i !== -1) { out.push(i); i = prev[i]; }
  out.reverse();
  return out;
}

function ttComputePath(you, target, G, walls, R) {
  const cell = G.cell, cols = G.cols, rows = G.rows;
  let sc = Math.floor(you.x / cell), sr = Math.floor(you.y / cell);
  sc = sc < 0 ? 0 : (sc >= cols ? cols - 1 : sc);
  sr = sr < 0 ? 0 : (sr >= rows ? rows - 1 : sr);
  let gc = Math.floor(target.x / cell), gr = Math.floor(target.y / cell);
  gc = gc < 0 ? 0 : (gc >= cols ? cols - 1 : gc);
  gr = gr < 0 ? 0 : (gr >= rows ? rows - 1 : gr);
  let s = sr * cols + sc, g = gr * cols + gc;
  s = ttNearestClear(G, s);
  g = ttNearestClear(G, g);
  const idxs = ttBfs(G, s, g, walls, R);
  if (!idxs || !idxs.length) return [];
  const pts = [];
  for (let i = 0; i < idxs.length; i++) {
    const c = idxs[i] % cols, r = (idxs[i] - c) / cols;
    pts.push({ x: (c + 0.5) * cell, y: (r + 0.5) * cell });
  }
  // 视线简化，跳过可直达的中间航点
  const out = [];
  let curX = you.x, curY = you.y, i = 0;
  while (i < pts.length) {
    let found = -1;
    for (let j = pts.length - 1; j > i; j--) {
      if (ttSegClear(curX, curY, pts[j].x, pts[j].y, R + 2, walls)) { found = j; break; }
    }
    if (found === -1) {
      out.push(pts[i]); curX = pts[i].x; curY = pts[i].y; i++;
    } else {
      out.push(pts[found]); curX = pts[found].x; curY = pts[found].y; i = found + 1;
    }
  }
  return out;
}

/* ---------- 弹道模拟 ---------- */

function ttTrace(sx, sy, vx0, vy0, boxes, foes, selfX, selfY, selfSafe, maxF) {
  const dt = 1 / 3;
  let x = sx, y = sy, vx = vx0, vy = vy0;
  for (let f = 1; f <= maxF; f++) {
    for (let s = 0; s < 3; s++) {
      let nx = x + vx * dt;
      if (ttInBoxes(nx, y, boxes)) { vx = -vx; nx = x; }
      let ny = y + vy * dt;
      if (ttInBoxes(nx, ny, boxes)) { vy = -vy; ny = y; }
      x = nx; y = ny;
      for (let k = 0; k < foes.length; k++) {
        const t = foes[k];
        const lead = f < 30 ? f : 30;
        const ex = t.x + t.vx * lead - x;
        const ey = t.y + t.vy * lead - y;
        if (ex * ex + ey * ey < 144) return { enemy: t.id, f: f };
      }
      if (f > selfSafe) {
        const dx = x - selfX, dy = y - selfY;
        if (dx * dx + dy * dy < 144) return { enemy: -2, f: f };
      }
    }
  }
  return { enemy: -1, f: 0 };
}

function ttScanAim(you, foes, boxes, env, R, frame) {
  const speed = Number(env.bspd) || 3.4;
  const ivx = (you.vx || 0) * 0.35, ivy = (you.vy || 0) * 0.35;
  const selfSafe = Number(env.selfSafe) || 20;
  let best = null, bestS = -1e18;

  function evalAngle(a) {
    const mx = you.x + Math.cos(a) * 13;
    const my = you.y + Math.sin(a) * 13;
    const vx = Math.cos(a) * speed + ivx;
    const vy = Math.sin(a) * speed + ivy;
    const r = ttTrace(mx, my, vx, vy, boxes, foes, you.x, you.y, selfSafe, 110);
    let sc;
    if (r.enemy === -2) sc = -50000;
    else if (r.enemy >= 0) sc = 2000 - r.f * 8;
    else sc = 0;
    sc -= (1 - Math.cos(ttNorm(a - you.angle))) * 35;
    return { sc: sc, enemy: r.enemy, f: r.f };
  }

  const N = 24;
  let bestA = you.angle;
  for (let i = 0; i < N; i++) {
    const a = (i / N) * 6.283185307179586 - Math.PI;
    const e = evalAngle(a);
    if (e.sc > bestS) { bestS = e.sc; bestA = a; best = { id: e.enemy, f: e.f }; }
  }
  const base = 6.283185307179586 / N;
  for (let k = 1; k <= 3; k++) {
    const off = base * k / 3;
    for (let s = -1; s <= 1; s += 2) {
      const a = bestA + s * off;
      const e = evalAngle(a);
      if (e.sc > bestS) { bestS = e.sc; bestA = a; best = { id: e.enemy, f: e.f }; }
    }
  }
  return { angle: ttNorm(bestA), score: bestS, enemy: best ? best.id : -1, px: you.x, py: you.y, frame: frame };
}

/* ---------- 威胁评估 ---------- */

function ttThreat(b, you, boxes, maxF) {
  let x = b.x, y = b.y, vx = b.vx, vy = b.vy;
  const dt = 1 / 3;
  let minD2 = 1e18, mt = 0, bx = x, by = y;
  for (let f = 1; f <= maxF; f++) {
    for (let s = 0; s < 3; s++) {
      let nx = x + vx * dt;
      if (ttInBoxes(nx, y, boxes)) { vx = -vx; nx = x; }
      let ny = y + vy * dt;
      if (ttInBoxes(nx, ny, boxes)) { vy = -vy; ny = y; }
      x = nx; y = ny;
      const dx = x - you.x, dy = y - you.y;
      const d2 = dx * dx + dy * dy;
      if (d2 < minD2) { minD2 = d2; mt = f; bx = x; by = y; }
    }
  }
  return { minD: Math.sqrt(minD2), t: mt, bx: bx, by: by, vx: vx, vy: vy };
}

/* ===================== 主函数 ===================== */

function ai(state) {
  const you = state.you;
  const env = state.env;
  const OUT = { up: false, down: false, left: false, right: false, fire: false };
  if (!you || !you.alive) return OUT;

  const frame = state.frame | 0;
  const R = Number(env.tankR) || 9;
  const arena = state.arena;
  const walls = arena.walls || [];
  const M = TT_MEM;

  /* ---- 换轮重置 ---- */
  if (M.round !== state.round) {
    M.round = state.round;
    M.grid = ttBuildGrid(arena, walls, Number(env.cell) || 80, R);
    M.boxes = [];
    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      M.boxes.push({ x1: w.x - 2.5, y1: w.y - 2.5, x2: w.x + w.w + 2.5, y2: w.y + w.h + 2.5 });
    }
    M.path = []; M.pathIdx = 0; M.pathFrame = -9999; M.pathGoal = -1;
    M.hist = {};
    M.lastFire = -9999;
    M.aim = null;
    M.stuckRef = { x: you.x, y: you.y, f: frame };
    M.stuckUntil = -1;
    M.dodgeUntil = -1;
    M.turnBias = 1;
  }

  /* ---- 敌人速度估计 ---- */
  const foes = [];
  const tanks = state.tanks || [];
  for (let i = 0; i < tanks.length; i++) {
    const t = tanks[i];
    if (t.isYou) continue;
    if (!t.alive) { delete M.hist[t.id]; continue; }
    let h = M.hist[t.id];
    if (!h) {
      h = M.hist[t.id] = { x: t.x, y: t.y, f: frame, vx: 0, vy: 0 };
    } else {
      const df = frame - h.f;
      if (df > 0) {
        let vx = (t.x - h.x) / df, vy = (t.y - h.y) / df;
        const sp = Math.sqrt(vx * vx + vy * vy);
        if (sp > 3) { vx = vx * 3 / sp; vy = vy * 3 / sp; }
        h.vx = vx; h.vy = vy;
      }
      h.x = t.x; h.y = t.y; h.f = frame;
    }
    foes.push({ id: t.id, x: t.x, y: t.y, angle: t.angle, vx: h.vx, vy: h.vy });
  }

  /* ---- 卡死检测（60 物理帧净位移） ---- */
  if (M.stuckRef && frame - M.stuckRef.f >= 60) {
    const nx = you.x - M.stuckRef.x, ny = you.y - M.stuckRef.y;
    if (nx * nx + ny * ny < 144) {
      M.pathFrame = -9999;
      M.pathIdx = 0;
      M.stuckUntil = frame + 24;
      M.turnBias = Math.random() < 0.5 ? -1 : 1;
    }
    M.stuckRef = { x: you.x, y: you.y, f: frame };
  }
  if (!M.stuckRef) M.stuckRef = { x: you.x, y: you.y, f: frame };

  /* ---- 选择目标 ---- */
  let target = null, bestD = 1e18;
  for (let i = 0; i < foes.length; i++) {
    const f = foes[i];
    const dx = f.x - you.x, dy = f.y - you.y;
    const d = dx * dx + dy * dy;
    if (d < bestD) { bestD = d; target = f; }
  }

  /* ---- 路径 ---- */
  if (target && M.grid) {
    if (frame - M.pathFrame >= 16 || M.pathGoal !== target.id || M.pathIdx >= M.path.length) {
      M.path = ttComputePath(you, target, M.grid, walls, R);
      M.pathIdx = 0;
      M.pathFrame = frame;
      M.pathGoal = target.id;
    }
  } else {
    M.path = [];
    M.pathIdx = 0;
  }

  while (M.pathIdx < M.path.length) {
    const p = M.path[M.pathIdx];
    const dx = p.x - you.x, dy = p.y - you.y;
    if (dx * dx + dy * dy < 576) M.pathIdx++;
    else break;
  }

  let wx, wy;
  if (M.pathIdx < M.path.length) {
    wx = M.path[M.pathIdx].x; wy = M.path[M.pathIdx].y;
  } else if (target) {
    wx = target.x; wy = target.y;
  } else {
    wx = you.x + Math.cos(you.angle) * 45;
    wy = you.y + Math.sin(you.angle) * 45;
  }

  /* ---- 瞄准扫描（缓存 12 物理帧） ---- */
  const needAim = foes.length > 0 && (
    !M.aim ||
    frame - M.aim.frame >= 12 ||
    (M.aim.px - you.x) * (M.aim.px - you.x) + (M.aim.py - you.y) * (M.aim.py - you.y) > 625
  );
  if (needAim) M.aim = ttScanAim(you, foes, M.boxes, env, R, frame);

  /* ---- 当前朝向的直接命中判定（每决策重新计算，用于开火） ---- */
  let directHit = false;
  if (foes.length > 0) {
    const speed = Number(env.bspd) || 3.4;
    const mx = you.x + Math.cos(you.angle) * 13;
    const my = you.y + Math.sin(you.angle) * 13;
    const vx = Math.cos(you.angle) * speed + (you.vx || 0) * 0.35;
    const vy = Math.sin(you.angle) * speed + (you.vy || 0) * 0.35;
    const r = ttTrace(mx, my, vx, vy, M.boxes, foes, you.x, you.y, Number(env.selfSafe) || 20, 110);
    directHit = r.enemy >= 0;
  }

  /* ---- 躲弹 ---- */
  const bullets = state.bullets || [];
  let threat = null, threatScore = 1e18;
  for (let i = 0; i < bullets.length; i++) {
    const b = bullets[i];
    if (b.owner === you.id) continue;
    const th = ttThreat(b, you, M.boxes, 45);
    if (th.minD < 16 && th.t < 30) {
      const s = th.t * 10 + th.minD;
      if (s < threatScore) { threatScore = s; threat = th; }
    }
  }
  if (threat) M.dodgeUntil = frame + 16;

  /* ---- 转向决策 ---- */
  let desired = Math.atan2(wy - you.y, wx - you.x);

  if (M.aim && M.aim.score > 50 && Math.abs(ttNorm(M.aim.angle - desired)) < 1.05) {
    desired = M.aim.angle;
  }

  let forceMove = null;
  if (threat && frame <= M.dodgeUntil) {
    let ex = you.x - threat.bx, ey = you.y - threat.by;
    const d = Math.sqrt(ex * ex + ey * ey);
    if (d < 0.5) { ex = -threat.vy; ey = threat.vx; }
    const fd = Math.cos(you.angle) * ex + Math.sin(you.angle) * ey;
    forceMove = fd >= 0 ? 'up' : 'down';
    const ang = Math.atan2(ey, ex);
    if (Math.abs(ttNorm(ang - you.angle)) < 1.3) desired = ang;
  }

  if (frame < M.stuckUntil) {
    desired = you.angle + M.turnBias * 0.9;
  }

  const diff = ttNorm(desired - you.angle);
  const DEAD = 0.14;
  if (diff > DEAD) OUT.right = true;
  else if (diff < -DEAD) OUT.left = true;

  const absd = Math.abs(diff);
  const fx = Math.cos(you.angle), fy = Math.sin(you.angle);
  const clearF = ttSegClear(you.x, you.y, you.x + fx * 34, you.y + fy * 34, R + 1, walls);
  const clearB = ttSegClear(you.x, you.y, you.x - fx * 22, you.y - fy * 22, R + 1, walls);

  if (forceMove === 'up') {
    if (clearF) OUT.up = true; else if (clearB) OUT.down = true;
  } else if (forceMove === 'down') {
    if (clearB) OUT.down = true; else if (clearF) OUT.up = true;
  } else if (absd < 1.7) {
    if (clearF) OUT.up = true;
  } else {
    if (clearB) OUT.down = true;
    else if (clearF) OUT.up = true;
  }

  if (!OUT.up && !OUT.down) {
    if (clearB) OUT.down = true;
  }

  /* ---- 开火 ---- */
  const bmax = Number(env.bmax) || 5;
  const fcool = Number(env.fcool) || 10;
  const nb = you.bullets | 0;
  if (directHit && nb < bmax && frame - M.lastFire >= fcool) {
    OUT.fire = true;
    M.lastFire = frame;
  }

  return OUT;
}
