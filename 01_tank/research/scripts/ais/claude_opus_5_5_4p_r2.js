let TTM = {
  round: -99,
  grid: null,
  path: null,
  pathFrame: -9999,
  pathKey: "",
  lastFire: -9999,
  hist: [],
  ehist: {},
  aimFrame: -9999,
  aimAngle: 0,
  aimHit: false,
  dodgeUntil: -9999,
  dodgeHeading: 0,
  stuckUntil: -9999,
  stuckTurn: 1,
  prevMove: false
};

function normAng(a) {
  while (a > Math.PI) a -= Math.PI * 2;
  while (a < -Math.PI) a += Math.PI * 2;
  return a;
}

function circWall(cx, cy, r, w) {
  const nx = cx < w.x ? w.x : (cx > w.x + w.w ? w.x + w.w : cx);
  const ny = cy < w.y ? w.y : (cy > w.y + w.h ? w.y + w.h : cy);
  const dx = cx - nx, dy = cy - ny;
  return dx * dx + dy * dy < r * r;
}

function hitAnyWall(cx, cy, r, walls) {
  for (let i = 0; i < walls.length; i++) {
    if (circWall(cx, cy, r, walls[i])) return true;
  }
  return false;
}

function segClear(x1, y1, x2, y2, r, walls) {
  const dx = x2 - x1, dy = y2 - y1;
  const d = Math.sqrt(dx * dx + dy * dy);
  const steps = Math.max(1, Math.ceil(d / 6));
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    if (hitAnyWall(x1 + dx * t, y1 + dy * t, r, walls)) return false;
  }
  return true;
}

function cellOf(g, x, y) {
  let gx = Math.floor(x / g.cell);
  let gy = Math.floor(y / g.cell);
  if (gx < 0) gx = 0; else if (gx >= g.cols) gx = g.cols - 1;
  if (gy < 0) gy = 0; else if (gy >= g.rows) gy = g.rows - 1;
  return gy * g.cols + gx;
}

function buildGrid(state) {
  const cell = state.env.cell;
  const W = state.arena.width, H = state.arena.height;
  const walls = state.arena.walls;
  const cols = Math.max(1, Math.ceil(W / cell));
  const rows = Math.max(1, Math.ceil(H / cell));
  const n = cols * rows;
  const r = state.env.tankR + 2.5;
  const pass = new Uint8Array(n);
  const cx = new Float32Array(n);
  const cy = new Float32Array(n);
  for (let gy = 0; gy < rows; gy++) {
    for (let gx = 0; gx < cols; gx++) {
      const i = gy * cols + gx;
      const px = gx * cell + cell * 0.5;
      const py = gy * cell + cell * 0.5;
      cx[i] = px; cy[i] = py;
      pass[i] = hitAnyWall(px, py, r, walls) ? 0 : 1;
    }
  }
  const edge = new Uint8Array(n * 4);
  for (let gy = 0; gy < rows; gy++) {
    for (let gx = 0; gx < cols; gx++) {
      const i = gy * cols + gx;
      if (!pass[i]) continue;
      if (gx + 1 < cols) {
        const j = i + 1;
        if (pass[j] && segClear(cx[i], cy[i], cx[j], cy[j], r, walls)) {
          edge[i * 4] = 1; edge[j * 4 + 1] = 1;
        }
      }
      if (gy + 1 < rows) {
        const j = i + cols;
        if (pass[j] && segClear(cx[i], cy[i], cx[j], cy[j], r, walls)) {
          edge[i * 4 + 2] = 1; edge[j * 4 + 3] = 1;
        }
      }
    }
  }
  return { cols: cols, rows: rows, n: n, cell: cell, pass: pass, edge: edge, cx: cx, cy: cy };
}

function nearestPassable(g, i) {
  if (g.pass[i]) return i;
  const gx = i % g.cols, gy = (i / g.cols) | 0;
  let best = -1, bd = 1e9;
  for (let dy = -3; dy <= 3; dy++) {
    for (let dx = -3; dx <= 3; dx++) {
      const nx = gx + dx, ny = gy + dy;
      if (nx < 0 || ny < 0 || nx >= g.cols || ny >= g.rows) continue;
      const k = ny * g.cols + nx;
      if (!g.pass[k]) continue;
      const d = dx * dx + dy * dy;
      if (d < bd) { bd = d; best = k; }
    }
  }
  return best;
}

function bfsPath(g, sCell, tCell) {
  const n = g.n;
  sCell = nearestPassable(g, sCell);
  tCell = nearestPassable(g, tCell);
  if (sCell < 0 || tCell < 0) return null;
  if (sCell === tCell) return [sCell];
  const prev = new Int32Array(n);
  for (let i = 0; i < n; i++) prev[i] = -1;
  const q = new Int32Array(n);
  let head = 0, tail = 0;
  q[tail++] = sCell;
  prev[sCell] = sCell;
  const edge = g.edge;
  while (head < tail) {
    const c = q[head++];
    if (c === tCell) break;
    if (edge[c * 4]) { const j = c + 1; if (prev[j] === -1) { prev[j] = c; q[tail++] = j; } }
    if (edge[c * 4 + 1]) { const j = c - 1; if (prev[j] === -1) { prev[j] = c; q[tail++] = j; } }
    if (edge[c * 4 + 2]) { const j = c + g.cols; if (prev[j] === -1) { prev[j] = c; q[tail++] = j; } }
    if (edge[c * 4 + 3]) { const j = c - g.cols; if (prev[j] === -1) { prev[j] = c; q[tail++] = j; } }
  }
  if (prev[tCell] === -1) return null;
  const path = [];
  let c = tCell;
  let guard = 0;
  while (c !== sCell && guard++ < n + 5) {
    path.push(c);
    c = prev[c];
    if (c < 0) return null;
  }
  path.push(sCell);
  path.reverse();
  return path;
}

function simShot(state, sx, sy, ang, horizon, enemies) {
  const walls = state.arena.walls;
  const step = state.env.bspd / 3;
  const r = 2.5;
  const me = state.you;
  let dx = Math.cos(ang) * step;
  let dy = Math.sin(ang) * step;
  let x = sx, y = sy;
  let hitT = -1, hitIdx = -1, minD2 = 1e18, danger = false;
  const selfSafe = state.env.selfSafe;
  for (let f = 1; f <= horizon; f++) {
    for (let s = 0; s < 3; s++) {
      if (hitAnyWall(x + dx, y, r, walls)) dx = -dx; else x += dx;
      if (hitAnyWall(x, y + dy, r, walls)) dy = -dy; else y += dy;
      for (let k = 0; k < enemies.length; k++) {
        const e = enemies[k];
        const px = e.x + e.vx * f;
        const py = e.y + e.vy * f;
        const ddx = px - x, ddy = py - y;
        const d2 = ddx * ddx + ddy * ddy;
        if (d2 < minD2) minD2 = d2;
        if (hitT < 0 && d2 < 144) { hitT = f; hitIdx = k; }
      }
      if (!danger && f > selfSafe) {
        const sdx = me.x - x, sdy = me.y - y;
        if (sdx * sdx + sdy * sdy < 121) danger = true;
      }
    }
    if (hitT >= 0) break;
    if (x < -30 || y < -30 || x > state.arena.width + 30 || y > state.arena.height + 30) break;
  }
  return { hit: hitT >= 0, t: hitT, idx: hitIdx, minD: Math.sqrt(minD2), danger: danger };
}

function searchAim(state, enemies, cached) {
  const me = state.you;
  const horizon = 100;
  if (cached !== null && cached !== undefined) {
    const r0 = simShot(state, me.x, me.y, cached, horizon, enemies);
    if (r0.hit && !r0.danger && r0.t <= 96) {
      return { angle: cached, hit: true };
    }
  }
  const N = 24;
  const full = Math.PI * 2 / N;
  let bestScore = 1e9, bestAngle = me.angle;
  for (let i = 0; i < N; i++) {
    const a = -Math.PI + (i + 0.5) * full;
    const r = simShot(state, me.x, me.y, a, horizon, enemies);
    let sc;
    if (r.hit) sc = r.t + (r.danger ? 45 : 0);
    else sc = 420 + r.minD * 0.5 + (r.danger ? 70 : 0);
    if (sc < bestScore) { bestScore = sc; bestAngle = a; }
    if (r.hit && r.t <= 22 && !r.danger) { return { angle: a, hit: true }; }
  }
  for (let i = -3; i <= 3; i++) {
    if (i === 0) continue;
    const a = bestAngle + i * full / 7;
    const r = simShot(state, me.x, me.y, a, horizon, enemies);
    let sc;
    if (r.hit) sc = r.t + (r.danger ? 45 : 0);
    else sc = 420 + r.minD * 0.5 + (r.danger ? 70 : 0);
    if (sc < bestScore) { bestScore = sc; bestAngle = a; }
  }
  return { angle: bestAngle, hit: bestScore < 420 };
}

function bulletThreat(state, b, mx, my, horizon) {
  const walls = state.arena.walls;
  const r = 2.5;
  let x = b.x, y = b.y;
  let dx = b.vx / 3, dy = b.vy / 3;
  let minD = 1e9, tMin = -1;
  for (let f = 1; f <= horizon; f++) {
    for (let s = 0; s < 3; s++) {
      if (hitAnyWall(x + dx, y, r, walls)) dx = -dx; else x += dx;
      if (hitAnyWall(x, y + dy, r, walls)) dy = -dy; else y += dy;
    }
    const ddx = mx - x, ddy = my - y;
    const d = Math.sqrt(ddx * ddx + ddy * ddy);
    if (d < minD) { minD = d; tMin = f; }
  }
  return { minD: minD, tMin: tMin };
}

function ai(state) {
  const now = state.frame | 0;
  const me = state.you;
  const out = { up: false, down: false, left: false, right: false, fire: false };
  if (!me) return out;

  if (TTM.round !== state.round) {
    TTM.round = state.round;
    TTM.grid = null;
    TTM.path = null;
    TTM.pathFrame = -9999;
    TTM.pathKey = "";
    TTM.lastFire = -9999;
    TTM.hist = [];
    TTM.ehist = {};
    TTM.aimFrame = -9999;
    TTM.aimAngle = 0;
    TTM.aimHit = false;
    TTM.dodgeUntil = -9999;
    TTM.stuckUntil = -9999;
    TTM.prevMove = false;
    TTM.stuckTurn = 1;
  }
  if (!me.alive) return out;

  const env = state.env;
  const walls = state.arena.walls;
  const W = state.arena.width, H = state.arena.height;

  const enemies = [];
  for (let i = 0; i < state.tanks.length; i++) {
    const t = state.tanks[i];
    if (!t || t.isYou || !t.alive) continue;
    let evx = 0, evy = 0;
    const h = TTM.ehist[t.id];
    if (h) {
      const dt = now - h.frame;
      if (dt >= 2 && dt <= 40) {
        evx = (t.x - h.x) / dt;
        evy = (t.y - h.y) / dt;
      }
    }
    TTM.ehist[t.id] = { x: t.x, y: t.y, frame: now };
    const sp = Math.sqrt(evx * evx + evy * evy);
    if (sp > env.vmax) { evx = evx / sp * env.vmax; evy = evy / sp * env.vmax; }
    enemies.push({ id: t.id, x: t.x, y: t.y, vx: evx, vy: evy });
  }
  if (enemies.length === 0) return out;

  if (!TTM.grid) TTM.grid = buildGrid(state);
  const grid = TTM.grid;

  TTM.hist.push({ f: now, x: me.x, y: me.y });
  while (TTM.hist.length > 0 && now - TTM.hist[0].f > 84) TTM.hist.shift();

  if (now - TTM.aimFrame >= 16) {
    const res = searchAim(state, enemies, TTM.aimHit ? TTM.aimAngle : null);
    TTM.aimAngle = res.angle;
    TTM.aimHit = res.hit;
    TTM.aimFrame = now;
  }

  const curShot = simShot(state, me.x, me.y, me.angle, 100, enemies);
  const bulletsOut = me.bullets || 0;
  if (bulletsOut < env.bmax && (now - TTM.lastFire) >= env.fcool) {
    if (curShot.hit && curShot.t <= 90 && !curShot.danger) {
      out.fire = true;
      TTM.lastFire = now;
    }
  }

  let threat = null;
  const bl = state.bullets || [];
  for (let i = 0; i < bl.length; i++) {
    const b = bl[i];
    const th = bulletThreat(state, b, me.x, me.y, 24);
    if (th.tMin !== -1 && th.tMin <= 20 && th.minD < 22) {
      if (!threat || th.minD < threat.minD) { threat = th; threat.b = b; }
    }
  }
  if (threat && now >= TTM.dodgeUntil) {
    const b = threat.b;
    const vl = Math.sqrt(b.vx * b.vx + b.vy * b.vy) || 1;
    let px = -b.vy / vl, py = b.vx / vl;
    const cross = b.vx * (me.y - b.y) - b.vy * (me.x - b.x);
    const sgn = cross > 0 ? 1 : -1;
    let hx = px * sgn, hy = py * sgn;
    if (!segClear(me.x, me.y, me.x + hx * 30, me.y + hy * 30, env.tankR, walls)) {
      hx = -hx; hy = -hy;
    }
    TTM.dodgeHeading = Math.atan2(hy, hx);
    TTM.dodgeUntil = now + 12;
    out.fire = false;
  }

  let tgt = enemies[0], tgtD = 1e9;
  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    const d = Math.hypot(e.x - me.x, e.y - me.y);
    if (d < tgtD) { tgtD = d; tgt = e; }
  }

  const standoff = 140;
  let ux = me.x - tgt.x, uy = me.y - tgt.y;
  let ul = Math.sqrt(ux * ux + uy * uy) || 1;
  let desX = tgt.x + ux / ul * standoff;
  let desY = tgt.y + uy / ul * standoff;
  desX = Math.max(24, Math.min(W - 24, desX));
  desY = Math.max(24, Math.min(H - 24, desY));

  const startCell = cellOf(grid, me.x, me.y);
  const goalCell = cellOf(grid, desX, desY);
  const pkey = goalCell + "|" + startCell;
  if (!TTM.path || now - TTM.pathFrame >= 16 || TTM.pathKey !== pkey) {
    TTM.path = bfsPath(grid, startCell, goalCell);
    TTM.pathFrame = now;
    TTM.pathKey = pkey;
  }

  const losR = env.tankR + 2;
  let wpX = desX, wpY = desY;
  if (!segClear(me.x, me.y, desX, desY, losR, walls)) {
    if (TTM.path && TTM.path.length > 1) {
      let chosen = TTM.path[1];
      for (let k = TTM.path.length - 1; k >= 1; k--) {
        const c = TTM.path[k];
        if (segClear(me.x, me.y, grid.cx[c], grid.cy[c], losR, walls)) { chosen = c; break; }
      }
      wpX = grid.cx[chosen];
      wpY = grid.cy[chosen];
    }
  }

  let moveHeading = Math.atan2(wpY - me.y, wpX - me.x);
  const aimDiff = normAng(TTM.aimAngle - me.angle);
  const engage = TTM.aimHit;

  let turn = 0;
  let thrust = 0;

  if (engage) {
    turn = aimDiff;
    const hd = normAng(moveHeading - me.angle);
    if (tgtD < 85) thrust = -1;
    else if (tgtD > 230 && Math.abs(hd) < 0.55) thrust = 1;
  } else {
    const hd = normAng(moveHeading - me.angle);
    if (Math.abs(hd) <= 2.05) {
      turn = hd;
      if (Math.abs(hd) < 0.62) thrust = 1;
    } else {
      turn = normAng(hd + Math.PI);
      if (Math.abs(turn) < 0.6) thrust = -1;
    }
  }

  let stuck = false;
  if (TTM.hist.length >= 3) {
    const h0 = TTM.hist[0];
    if (now - h0.f >= 64 && TTM.prevMove) {
      const moved = Math.hypot(me.x - h0.x, me.y - h0.y);
      if (moved < 14) stuck = true;
    }
  }
  if (stuck && now >= TTM.stuckUntil) {
    TTM.stuckUntil = now + 26;
    TTM.stuckTurn = Math.random() < 0.5 ? -1 : 1;
    TTM.path = null;
    TTM.hist = [{ f: now, x: me.x, y: me.y }];
  }

  const DZ = 0.14;

  if (now < TTM.dodgeUntil) {
    const hd = normAng(TTM.dodgeHeading - me.angle);
    let t = hd;
    let fwd = true;
    if (Math.abs(t) > 1.85) { t = normAng(hd + Math.PI); fwd = false; }
    if (t > DZ) out.right = true;
    else if (t < -DZ) out.left = true;
    if (fwd) out.up = true; else out.down = true;
  } else if (now < TTM.stuckUntil) {
    out.down = true;
    if (TTM.stuckTurn > 0) out.right = true; else out.left = true;
  } else {
    if (turn > DZ) out.right = true;
    else if (turn < -DZ) out.left = true;
    if (thrust === 1 && Math.abs(turn) <= 0.9) out.up = true;
    else if (thrust === -1 && Math.abs(turn) <= 0.85) out.down = true;
  }

  TTM.prevMove = !!(out.up || out.down);
  return out;
}
