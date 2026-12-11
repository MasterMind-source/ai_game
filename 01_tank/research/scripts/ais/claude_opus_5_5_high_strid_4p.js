// ===== Tank Trouble AI (15Hz decision, 4-frame actions) =====
let MEM = {
  round: -1,
  grid: null, gridRound: -1,
  enemyPos: {}, enemyVel: {},
  path: null, pathFrame: -999, pathGoalId: null, pathGoalX: 0, pathGoalY: 0,
  stuckAnchor: null, recoverUntil: -1, recoverDir: 1,
  lastFireFrame: -999,
  dodgeUntil: -1, dodgeAng: 0,
  upPhase: 0,
  wanderAng: 0, wanderUntil: -1
};

const PI = Math.PI, TAU = PI * 2;

function ttNorm(a) {
  a = a % TAU;
  if (a > PI) a -= TAU;
  else if (a < -PI) a += TAU;
  return a;
}

function ttPtRectDist(px, py, r) {
  const cx = px < r.x ? r.x : (px > r.x + r.w ? r.x + r.w : px);
  const cy = py < r.y ? r.y : (py > r.y + r.h ? r.y + r.h : py);
  const dx = px - cx, dy = py - cy;
  return Math.sqrt(dx * dx + dy * dy);
}

function ttInWall(x, y, walls, r) {
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    if (x > w.x - r && x < w.x + w.w + r && y > w.y - r && y < w.y + w.h + r) return true;
  }
  return false;
}

function ttSegRect(x1, y1, x2, y2, rx, ry, rw, rh) {
  const dx = x2 - x1, dy = y2 - y1;
  let t0 = 0, t1 = 1;
  if (Math.abs(dx) < 1e-9) {
    if (x1 < rx || x1 > rx + rw) return false;
  } else {
    let ta = (rx - x1) / dx, tb = (rx + rw - x1) / dx;
    if (ta > tb) { const q = ta; ta = tb; tb = q; }
    if (ta > t0) t0 = ta;
    if (tb < t1) t1 = tb;
    if (t0 > t1) return false;
  }
  if (Math.abs(dy) < 1e-9) {
    if (y1 < ry || y1 > ry + rh) return false;
  } else {
    let ta = (ry - y1) / dy, tb = (ry + rh - y1) / dy;
    if (ta > tb) { const q = ta; ta = tb; tb = q; }
    if (ta > t0) t0 = ta;
    if (tb < t1) t1 = tb;
    if (t0 > t1) return false;
  }
  return true;
}

function ttLosFree(x1, y1, x2, y2, walls, pad) {
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    if (ttSegRect(x1, y1, x2, y2, w.x - pad, w.y - pad, w.w + pad * 2, w.h + pad * 2)) return false;
  }
  return true;
}

// ---- grid / pathfinding (cached per round) ----
function ttBuildGrid(env, arena, walls) {
  const cell = env.cell || 80;
  const gw = Math.max(1, Math.round(arena.width / cell));
  const gh = Math.max(1, Math.round(arena.height / cell));
  const n = gw * gh;
  const nodes = new Array(n);
  const pad = (env.tankR || 9) + 1;
  for (let j = 0; j < gh; j++) {
    for (let i = 0; i < gw; i++) {
      const x = (i + 0.5) * cell, y = (j + 0.5) * cell;
      let ok = true;
      for (let w = 0; w < walls.length; w++) {
        if (ttPtRectDist(x, y, walls[w]) < pad) { ok = false; break; }
      }
      nodes[j * gw + i] = { i: i, j: j, x: x, y: y, ok: ok, adj: [] };
    }
  }
  const DIRS = [[1, 0], [-1, 0], [0, 1], [0, -1]];
  for (let j = 0; j < gh; j++) {
    for (let i = 0; i < gw; i++) {
      const a = nodes[j * gw + i];
      if (!a.ok) continue;
      for (let d = 0; d < 4; d++) {
        const ni = i + DIRS[d][0], nj = j + DIRS[d][1];
        if (ni < 0 || nj < 0 || ni >= gw || nj >= gh) continue;
        const b = nodes[nj * gw + ni];
        if (!b.ok) continue;
        if (ttLosFree(a.x, a.y, b.x, b.y, walls, pad)) a.adj.push(nj * gw + ni);
      }
    }
  }
  return { gw: gw, gh: gh, cell: cell, nodes: nodes, n: n };
}

function ttNearestNode(grid, x, y) {
  const gw = grid.gw, gh = grid.gh, cell = grid.cell;
  const ci = Math.max(0, Math.min(gw - 1, Math.floor(x / cell)));
  const cj = Math.max(0, Math.min(gh - 1, Math.floor(y / cell)));
  let best = -1, bestD = Infinity;
  for (let dj = -2; dj <= 2; dj++) {
    for (let di = -2; di <= 2; di++) {
      const i = ci + di, j = cj + dj;
      if (i < 0 || j < 0 || i >= gw || j >= gh) continue;
      const nd = grid.nodes[j * gw + i];
      if (!nd.ok) continue;
      const dd = (nd.x - x) * (nd.x - x) + (nd.y - y) * (nd.y - y);
      if (dd < bestD) { bestD = dd; best = j * gw + i; }
    }
  }
  return best;
}

function ttBfs(grid, s, g) {
  if (s < 0 || g < 0) return null;
  if (s === g) return [s];
  const nodes = grid.nodes, n = grid.n;
  const prev = new Int32Array(n).fill(-1);
  const q = [s];
  prev[s] = s;
  let head = 0;
  while (head < q.length) {
    const cur = q[head++];
    if (cur === g) break;
    const adj = nodes[cur].adj;
    for (let k = 0; k < adj.length; k++) {
      const nx = adj[k];
      if (prev[nx] === -1) { prev[nx] = cur; q.push(nx); }
    }
  }
  if (prev[g] === -1) return null;
  const out = [];
  let c = g, guard = 0;
  while (c !== s && guard++ < 2000) { out.push(c); c = prev[c]; }
  out.push(s);
  out.reverse();
  return out;
}

function ttFindPath(grid, walls, sx, sy, gx, gy, tankR) {
  const s = ttNearestNode(grid, sx, sy);
  const g = ttNearestNode(grid, gx, gy);
  const idx = ttBfs(grid, s, g);
  if (!idx) return [{ x: gx, y: gy }];
  const pts = [];
  for (let i = 0; i < idx.length; i++) {
    const nd = grid.nodes[idx[i]];
    pts.push({ x: nd.x, y: nd.y });
  }
  if (pts.length === 0) return [{ x: gx, y: gy }];
  pts[pts.length - 1] = { x: gx, y: gy };
  const pad = (tankR || 9) + 1;
  const out = [];
  let cx = sx, cy = sy, i = 0, guard = 0;
  while (i < pts.length && guard++ < 200) {
    let far = i;
    for (let j = pts.length - 1; j > i; j--) {
      if (ttLosFree(cx, cy, pts[j].x, pts[j].y, walls, pad)) { far = j; break; }
    }
    out.push(pts[far]);
    cx = pts[far].x; cy = pts[far].y;
    i = far + 1;
  }
  return out;
}

// ---- bullet trajectory evaluation ----
function ttShot(sx, sy, ang, svx, svy, walls, enemies, env, horizon) {
  const bspd = env.bspd || 3.4;
  const R = 2.5;
  const ca = Math.cos(ang), sa = Math.sin(ang);
  let vx = ca * bspd + svx * 0.35;
  let vy = sa * bspd + svy * 0.35;
  let x = sx + ca * ((env.tankR || 9) + 10);
  let y = sy + sa * ((env.tankR || 9) + 10);
  let g = 0;
  while (ttInWall(x, y, walls, R) && g < 8) { x -= ca * 3; y -= sa * 3; g++; }

  for (let f = 0; f < horizon; f++) {
    let nx = x + vx * 0.5;
    if (ttInWall(nx, y, walls, R)) { vx = -vx; nx = x; }
    let ny = y + vy * 0.5;
    if (ttInWall(nx, ny, walls, R)) { vy = -vy; ny = y; }
    x = nx; y = ny;
    nx = x + vx * 0.5;
    if (ttInWall(nx, y, walls, R)) { vx = -vx; nx = x; }
    ny = y + vy * 0.5;
    if (ttInWall(nx, ny, walls, R)) { vy = -vy; ny = y; }
    x = nx; y = ny;

    for (let i = 0; i < enemies.length; i++) {
      const e = enemies[i];
      const pf = f < 42 ? f : 42;
      const ex = e.x + e.vx * pf * 0.6;
      const ey = e.y + e.vy * pf * 0.6;
      let dx = x - e.x, dy = y - e.y;
      if (dx * dx + dy * dy < 169) return { hit: true, t: f + 1 };
      dx = x - ex; dy = y - ey;
      if (dx * dx + dy * dy < 169) return { hit: true, t: f + 1 };
    }
  }
  return { hit: false, t: horizon };
}

// ---- incoming bullet threat ----
function ttThreat(state, env, walls, you) {
  const B = state.bullets || [];
  let best = null;
  for (let i = 0; i < B.length; i++) {
    const b = B[i];
    if (!b) continue;
    let x = b.x, y = b.y, vx = b.vx, vy = b.vy;
    let minD = Infinity, minF = 0, hx = 0, hy = 0, hvx = 0, hvy = 0;
    for (let k = 0; k < 54; k++) {
      let nx = x + vx * 0.5;
      if (ttInWall(nx, y, walls, 2.5)) { vx = -vx; nx = x; }
      let ny = y + vy * 0.5;
      if (ttInWall(nx, ny, walls, 2.5)) { vy = -vy; ny = y; }
      x = nx; y = ny;
      nx = x + vx * 0.5;
      if (ttInWall(nx, y, walls, 2.5)) { vx = -vx; nx = x; }
      ny = y + vy * 0.5;
      if (ttInWall(nx, ny, walls, 2.5)) { vy = -vy; ny = y; }
      x = nx; y = ny;

      const dx = x - you.x, dy = y - you.y;
      const d = Math.sqrt(dx * dx + dy * dy);
      if (d < minD) { minD = d; minF = k + 1; hx = x; hy = y; hvx = vx; hvy = vy; }
      if (minD < 7) break;
    }
    if (minD < 26 && minF > 0 && minF <= 38) {
      const sc = (26 - minD) * (44 - minF);
      if (!best || sc > best.sc) {
        best = { sc: sc, minD: minD, minF: minF, hx: hx, hy: hy, hvx: hvx, hvy: hvy };
      }
    }
  }
  if (!best) return null;

  let ex = -best.hvy, ey = best.hvx;
  const len = Math.sqrt(ex * ex + ey * ey) || 1;
  ex /= len; ey /= len;
  if (ex * (you.x - best.hx) + ey * (you.y - best.hy) < 0) { ex = -ex; ey = -ey; }
  let ang = Math.atan2(ey, ex);
  const pad = (env.tankR || 9) + 1;
  if (!ttLosFree(you.x, you.y, you.x + Math.cos(ang) * 42, you.y + Math.sin(ang) * 42, walls, pad)) {
    const a2 = ttNorm(ang + PI);
    if (ttLosFree(you.x, you.y, you.x + Math.cos(a2) * 42, you.y + Math.sin(a2) * 42, walls, pad)) {
      ang = a2;
    } else {
      ang = Math.atan2(-best.hvy, -best.hvx);
    }
  }
  return { ang: ang, minD: best.minD, minF: best.minF };
}

function ttReset(state) {
  MEM.round = state.round;
  MEM.grid = null;
  MEM.gridRound = -1;
  MEM.enemyPos = {};
  MEM.enemyVel = {};
  MEM.path = null;
  MEM.pathFrame = -999;
  MEM.pathGoalId = null;
  MEM.stuckAnchor = null;
  MEM.recoverUntil = -1;
  MEM.lastFireFrame = -999;
  MEM.dodgeUntil = -1;
  MEM.dodgeAng = 0;
  MEM.upPhase = 0;
  MEM.wanderUntil = -1;
}

function ai(state) {
  const A = { up: false, down: false, left: false, right: false, fire: false };
  try {
    const you = state && state.you;
    if (!you || !you.alive) return A;

    const env = state.env || {};
    const arena = state.arena || {};
    const walls = arena.walls || [];
    const f = state.frame;
    const tankR = env.tankR || 9;
    const turnPerDec = 4 * (env.turn || 0.055);
    const steerDZ = 0.11;

    if (MEM.round !== state.round) ttReset(state);
    if (!MEM.stuckAnchor) MEM.stuckAnchor = { x: you.x, y: you.y, f: f };

    // ---------- 1. enemies ----------
    const enemies = [];
    const tanks = state.tanks || [];
    for (let i = 0; i < tanks.length; i++) {
      const t = tanks[i];
      if (!t || t.isYou || !t.alive || t.id === you.id) continue;
      const prev = MEM.enemyPos[t.id];
      let vx = 0, vy = 0;
      if (prev && f > prev.f && f - prev.f <= 12) {
        const dt = f - prev.f;
        let nvx = (t.x - prev.x) / dt, nvy = (t.y - prev.y) / dt;
        const sp = Math.sqrt(nvx * nvx + nvy * nvy);
        const cap = (env.vmax || 2.4) * 1.6;
        if (sp > cap && sp > 1e-6) { nvx = nvx / sp * cap; nvy = nvy / sp * cap; }
        const pv = MEM.enemyVel[t.id];
        if (pv) { vx = pv.vx * 0.35 + nvx * 0.65; vy = pv.vy * 0.35 + nvy * 0.65; }
        else { vx = nvx; vy = nvy; }
      }
      MEM.enemyPos[t.id] = { x: t.x, y: t.y, f: f };
      MEM.enemyVel[t.id] = { vx: vx, vy: vy };
      enemies.push({ id: t.id, x: t.x, y: t.y, vx: vx, vy: vy });
    }
    for (const k in MEM.enemyPos) {
      if (f - MEM.enemyPos[k].f > 40) { delete MEM.enemyPos[k]; delete MEM.enemyVel[k]; }
    }

    // ---------- 2. grid ----------
    if (!MEM.grid || MEM.gridRound !== state.round) {
      MEM.grid = ttBuildGrid(env, arena, walls);
      MEM.gridRound = state.round;
    }

    // ---------- 3. ammo ----------
    let myBullets = 0;
    if (typeof you.bullets === 'number') myBullets = you.bullets;
    else {
      const bl = state.bullets || [];
      for (let i = 0; i < bl.length; i++) if (bl[i] && bl[i].owner === you.id) myBullets++;
    }
    const canFire = myBullets < (env.bmax || 5) && (f - MEM.lastFireFrame) >= (env.fcool || 10);

    // ---------- 4. threat ----------
    const threat = ttThreat(state, env, walls, you);
    if (threat) {
      MEM.dodgeUntil = Math.max(MEM.dodgeUntil, f + 18);
      MEM.dodgeAng = threat.ang;
    }
    const dodging = f < MEM.dodgeUntil;

    // ---------- 5. target ----------
    let target = null, td = Infinity;
    for (let i = 0; i < enemies.length; i++) {
      const e = enemies[i];
      const dx = e.x - you.x, dy = e.y - you.y;
      const d = Math.sqrt(dx * dx + dy * dy);
      if (d < td) { td = d; target = e; }
    }

    // ---------- 6. current-facing shot ----------
    const HORIZON = 110;
    let curShot = { hit: false, t: HORIZON };
    if (enemies.length > 0) {
      curShot = ttShot(you.x, you.y, you.angle, you.vx, you.vy, walls, enemies, env, HORIZON);
    }

    if (canFire && curShot.hit && curShot.t <= 60) {
      A.fire = true;
      MEM.lastFireFrame = f;
    }

    // ---------- 7. mode + desired facing ----------
    let mode = 0; // 0 = navigate, 1 = engage, 2 = evade
    let desiredAng = you.angle;
    let stepHitAng = null;

    if (dodging) {
      mode = 2;
      desiredAng = MEM.dodgeAng;
    } else if (target) {
      const losMove = ttLosFree(you.x, you.y, target.x, target.y, walls, 10);
      const losShoot = ttLosFree(you.x, you.y, target.x, target.y, walls, 3);
      const toT = Math.atan2(target.y - you.y, target.x - you.x);

      // try one-turn-away angles for a real hit
      if (!curShot.hit) {
        const sR = ttShot(you.x, you.y, you.angle + turnPerDec, you.vx, you.vy, walls, enemies, env, HORIZON);
        const sL = ttShot(you.x, you.y, you.angle - turnPerDec, you.vx, you.vy, walls, enemies, env, HORIZON);
        if (sR.hit && (!sL.hit || sR.t <= sL.t)) stepHitAng = you.angle + turnPerDec;
        else if (sL.hit) stepHitAng = you.angle - turnPerDec;
      }

      if (curShot.hit) {
        mode = 1;
        desiredAng = you.angle;
      } else if (stepHitAng !== null) {
        mode = 1;
        desiredAng = stepHitAng;
      } else {
        mode = losMove ? 1 : 0;
        desiredAng = losShoot || losMove ? toT : you.angle;
      }
    }

    // ---------- 8. navigate path ----------
    if (mode === 0 && target) {
      const needPath =
        !MEM.path || MEM.path.length === 0 ||
        (f - MEM.pathFrame) > 18 ||
        MEM.pathGoalId !== target.id ||
        Math.abs(MEM.pathGoalX - target.x) + Math.abs(MEM.pathGoalY - target.y) > 60;

      if (needPath) {
        MEM.path = ttFindPath(MEM.grid, walls, you.x, you.y, target.x, target.y, tankR);
        MEM.pathFrame = f;
        MEM.pathGoalId = target.id;
        MEM.pathGoalX = target.x;
        MEM.pathGoalY = target.y;
      }

      let wp = null;
      if (MEM.path && MEM.path.length) {
        for (let i = MEM.path.length - 1; i >= 0; i--) {
          if (ttLosFree(you.x, you.y, MEM.path[i].x, MEM.path[i].y, walls, tankR + 1)) { wp = MEM.path[i]; break; }
        }
        if (!wp) wp = MEM.path[0];
      }
      if (wp) desiredAng = Math.atan2(wp.y - you.y, wp.x - you.x);
      else desiredAng = Math.atan2(target.y - you.y, target.x - you.x);
    }

    // ---------- 9. steering / throttle ----------
    if (mode === 2) {
      let d2 = ttNorm(MEM.dodgeAng - you.angle);
      if (Math.abs(d2) > 1.9) {
        A.down = true;
        d2 = ttNorm(MEM.dodgeAng + PI - you.angle);
      } else {
        A.up = true;
      }
      if (d2 > steerDZ) A.right = true;
      else if (d2 < -steerDZ) A.left = true;
    } else if (mode === 1) {
      if (td > 155) A.up = true;
      else if (td < 80) A.down = true;
      else { MEM.upPhase ^= 1; A.up = (MEM.upPhase === 1); }

      const da = ttNorm(desiredAng - you.angle);
      if (da > steerDZ) A.right = true;
      else if (da < -steerDZ) A.left = true;
    } else if (target) {
      let da = ttNorm(desiredAng - you.angle);
      if (Math.abs(da) > 2.0) {
        A.down = true;
        da = ttNorm(da + PI);
      } else {
        A.up = true;
      }
      if (da > steerDZ) A.right = true;
      else if (da < -steerDZ) A.left = true;
    } else {
      if (f > MEM.wanderUntil) {
        MEM.wanderAng = Math.random() * TAU;
        MEM.wanderUntil = f + 60;
      }
      const da = ttNorm(MEM.wanderAng - you.angle);
      A.up = true;
      if (da > steerDZ) A.right = true;
      else if (da < -steerDZ) A.left = true;
    }

    // ---------- 10. stuck detection & recovery ----------
    if (f - MEM.stuckAnchor.f >= 60) {
      const moved = Math.sqrt((you.x - MEM.stuckAnchor.x) * (you.x - MEM.stuckAnchor.x) +
                              (you.y - MEM.stuckAnchor.y) * (you.y - MEM.stuckAnchor.y));
      if (moved < 16 && f > MEM.recoverUntil) {
        MEM.path = null;
        MEM.pathFrame = -999;
        MEM.recoverUntil = f + 26;
        MEM.recoverDir = Math.random() < 0.5 ? -1 : 1;
        MEM.wanderUntil = -1;
      }
      MEM.stuckAnchor = { x: you.x, y: you.y, f: f };
    }

    if (f < MEM.recoverUntil && mode !== 2) {
      if (MEM.recoverUntil - f > 12) { A.up = false; A.down = true; }
      else { A.up = true; A.down = false; }
      A.left = MEM.recoverDir < 0;
      A.right = MEM.recoverDir > 0;
    }

    if (A.left && A.right) { A.left = false; A.right = false; }
    if (A.up && A.down) { A.up = false; }

    return A;
  } catch (e) {
    return A;
  }
}
