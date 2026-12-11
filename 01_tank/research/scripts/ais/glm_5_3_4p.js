/* Tank Trouble AI — 4P Free-For-All */

const MEM = {
  round: -1,
  graph: null,
  hist: {},
  lastFire: -99999,
  path: null,
  pathF: -99999,
  goalNode: -2,
  stuckF: 0, stuckX: 0, stuckY: 0, stuckN: 0,
  recover: 0, recDir: 1,
  aimB: null, aimF: -99999,
  forceNav: 0
};

/* ---------------- geometry helpers ---------------- */

function clampN(v, a, b) { return v < a ? a : (v > b ? b : v); }

function normAng(a) {
  a = a % 6.283185307179586;
  if (a > 3.141592653589793) a -= 6.283185307179586;
  else if (a < -3.141592653589793) a += 6.283185307179586;
  return a;
}

function circleHits(x, y, r, walls) {
  for (let k = 0; k < walls.length; k++) {
    const w = walls[k];
    if (x < w.x - r || x > w.x + w.w + r || y < w.y - r || y > w.y + w.h + r) continue;
    const cx = x < w.x ? w.x : (x > w.x + w.w ? w.x + w.w : x);
    const cy = y < w.y ? w.y : (y > w.y + w.h ? w.y + w.h : y);
    const dx = x - cx, dy = y - cy;
    if (dx * dx + dy * dy < r * r) return true;
  }
  return false;
}

function segClear(x1, y1, x2, y2, r, walls) {
  const dx = x2 - x1, dy = y2 - y1;
  const len = Math.sqrt(dx * dx + dy * dy);
  if (len < 0.001) return !circleHits(x1, y1, r, walls);
  const steps = Math.max(1, Math.ceil(len / 6));
  for (let s = 1; s <= steps; s++) {
    const t = s / steps;
    if (circleHits(x1 + dx * t, y1 + dy * t, r, walls)) return false;
  }
  return true;
}

function segCircleDist(x1, y1, x2, y2, cx, cy) {
  const dx = x2 - x1, dy = y2 - y1;
  const l2 = dx * dx + dy * dy;
  let t = l2 > 0 ? ((cx - x1) * dx + (cy - y1) * dy) / l2 : 0;
  t = clampN(t, 0, 1);
  const px = x1 + dx * t, py = y1 + dy * t;
  return Math.sqrt((cx - px) * (cx - px) + (cy - py) * (cy - py));
}

function rayHits(x, y, ang, len, r, walls) {
  const c = Math.cos(ang), s = Math.sin(ang);
  const steps = Math.max(1, Math.ceil(len / 8));
  for (let i = 1; i <= steps; i++) {
    const t = len * i / steps;
    if (circleHits(x + c * t, y + s * t, r, walls)) return true;
  }
  return false;
}

/* ---------------- navigation grid ---------------- */

function ttBuildGraph(cell, W, H, walls, R) {
  const nx = Math.max(1, Math.floor(W / cell));
  const ny = Math.max(1, Math.floor(H / cell));
  const n = nx * ny;
  const cx = new Float64Array(n), cy = new Float64Array(n);
  const pass = new Uint8Array(n);
  for (let j = 0; j < ny; j++) {
    for (let i = 0; i < nx; i++) {
      const k = j * nx + i;
      cx[k] = i * cell + cell / 2;
      cy[k] = j * cell + cell / 2;
      pass[k] = circleHits(cx[k], cy[k], R, walls) ? 0 : 1;
    }
  }
  const adj = [];
  for (let k = 0; k < n; k++) adj.push([]);
  function link(a, b) {
    if (pass[a] && pass[b] && segClear(cx[a], cy[a], cx[b], cy[b], R, walls)) {
      adj[a].push(b);
      adj[b].push(a);
    }
  }
  for (let j = 0; j < ny; j++) {
    for (let i = 0; i < nx; i++) {
      const k = j * nx + i;
      if (i + 1 < nx) link(k, k + 1);
      if (j + 1 < ny) link(k, k + nx);
    }
  }
  return { nx: nx, ny: ny, n: n, cx: cx, cy: cy, pass: pass, adj: adj, cell: cell };
}

function ttNearest(G, x, y) {
  let best = -1, bd = Infinity;
  for (let k = 0; k < G.n; k++) {
    if (!G.pass[k]) continue;
    const dx = G.cx[k] - x, dy = G.cy[k] - y;
    const d = dx * dx + dy * dy;
    if (d < bd) { bd = d; best = k; }
  }
  return best;
}

function ttBFS(G, s, g) {
  if (s < 0 || g < 0) return null;
  if (s === g) return [s];
  const prev = new Int32Array(G.n).fill(-1);
  const q = [s];
  prev[s] = s;
  for (let qi = 0; qi < q.length; qi++) {
    const u = q[qi];
    if (u === g) break;
    const a = G.adj[u];
    for (let i = 0; i < a.length; i++) {
      const v = a[i];
      if (prev[v] === -1) { prev[v] = u; q.push(v); }
    }
  }
  if (prev[g] === -1) return null;
  const path = [g];
  let cur = g;
  while (cur !== s) { cur = prev[cur]; path.push(cur); }
  path.reverse();
  return path;
}

/* ---------------- shooting simulation ---------------- */

function ttSim(sx, sy, ang, ivx, ivy, walls, enemies, you, maxF, bspd) {
  const BR = 2.5, SUB = 3;
  let vx = Math.cos(ang) * bspd + (ivx || 0) * 0.35;
  let vy = Math.sin(ang) * bspd + (ivy || 0) * 0.35;
  let px = sx, py = sy;
  for (let f = 1; f <= maxF; f++) {
    for (let s = 1; s <= SUB; s++) {
      const nx = px + vx / SUB, ny = py + vy / SUB;
      let ax = px, ay = py;
      if (circleHits(nx, ny, BR, walls)) {
        const hx = circleHits(nx, py, BR, walls);
        const hy = circleHits(px, ny, BR, walls);
        if (hx && !hy) { vx = -vx; }
        else if (hy && !hx) { vy = -vy; }
        else { vx = -vx; vy = -vy; }
      } else {
        ax = nx; ay = ny;
      }
      const t = (f - 1) + s / SUB;
      for (let e = 0; e < enemies.length; e++) {
        const en = enemies[e];
        const ex = en.x + en.vx * t, ey = en.y + en.vy * t;
        if (segCircleDist(px, py, ax, ay, ex, ey) < 12) {
          return { hitId: en.id, hitF: t, self: false };
        }
      }
      if (t > 20) {
        const ux = you.x + you.vx * t, uy = you.y + you.vy * t;
        if (segCircleDist(px, py, ax, ay, ux, uy) < 13) {
          return { hitId: null, hitF: t, self: true };
        }
      }
      px = ax; py = ay;
    }
  }
  return { hitId: null, hitF: 0, self: false };
}

function ttDirect(you, en, walls, bspd) {
  let t = Math.hypot(en.x - you.x, en.y - you.y) / bspd;
  let px = en.x, py = en.y;
  for (let i = 0; i < 3; i++) {
    px = en.x + en.vx * t;
    py = en.y + en.vy * t;
    t = Math.hypot(px - you.x, py - you.y) / bspd;
  }
  const want = Math.atan2(py - you.y, px - you.x);
  let ang = want;
  for (let i = 0; i < 4; i++) {
    const bvx = Math.cos(ang) * bspd + 0.35 * you.vx;
    const bvy = Math.sin(ang) * bspd + 0.35 * you.vy;
    ang = ang + normAng(want - Math.atan2(bvy, bvx));
    ang = normAng(ang);
  }
  const mx = you.x + Math.cos(ang) * 12, my = you.y + Math.sin(ang) * 12;
  if (segClear(mx, my, px, py, 3.0, walls)) {
    return { ang: ang, err: Math.abs(normAng(ang - you.angle)), d: Math.hypot(px - you.x, py - you.y) };
  }
  return null;
}

function ttFindShot(you, enemies, walls, bspd) {
  if (!enemies.length) return null;
  let best = null;
  const N = 16;
  for (let i = 0; i < N; i++) {
    const ang = i * (6.283185307179586 / N);
    const r = ttSim(you.x, you.y, ang, you.vx, you.vy, walls, enemies, you, 70, bspd);
    if (r.hitId !== null) {
      const e = Math.abs(normAng(ang - you.angle));
      const sc = r.hitF + e * 40;
      if (!best || sc < best.sc) best = { ang: ang, err: e, sc: sc, hitF: r.hitF, id: r.hitId };
    }
  }
  return best;
}

function ttThreat(you, bullets, walls) {
  for (let i = 0; i < bullets.length; i++) {
    const b = bullets[i];
    const dx = b.x - you.x, dy = b.y - you.y;
    const d0 = dx * dx + dy * dy;
    if (d0 > 230 * 230 || d0 < 26 * 26) continue;
    let px = b.x, py = b.y, vx = b.vx, vy = b.vy;
    for (let f = 1; f <= 34; f++) {
      for (let s = 1; s <= 2; s++) {
        const nx = px + vx * 0.5, ny = py + vy * 0.5;
        let ax = px, ay = py;
        if (circleHits(nx, ny, 2.5, walls)) {
          const hx = circleHits(nx, py, 2.5, walls);
          const hy = circleHits(px, ny, 2.5, walls);
          if (hx && !hy) { vx = -vx; }
          else if (hy && !hx) { vy = -vy; }
          else { vx = -vx; vy = -vy; }
        } else {
          ax = nx; ay = ny;
        }
        const t = (f - 1) + s / 2;
        const ex = you.x + you.vx * t * 0.5, ey = you.y + you.vy * t * 0.5;
        const ddx = ax - ex, ddy = ay - ey;
        if (ddx * ddx + ddy * ddy < 225) {
          return { t: t, vx: vx, vy: vy };
        }
        px = ax; py = ay;
      }
    }
  }
  return null;
}

/* ---------------- main AI ---------------- */

function ai(state) {
  const out = { up: false, down: false, left: false, right: false, fire: false };
  if (!state || !state.you || state.you.alive === false) return out;

  const you = state.you;
  const env = state.env || {};
  const arena = state.arena || {};
  const walls = arena.walls || [];
  const frame = state.frame || 0;
  const tanks = state.tanks || [];
  const bullets = state.bullets || [];

  const bspd = env.bspd || 3.4;
  const tankR = env.tankR || 9;
  const bmax = env.bmax || 5;
  const cell = env.cell || 80;
  const W = arena.width || 720;
  const H = arena.height || 480;
  const NAVR = tankR + 1.5;
  const myBullets = you.bullets || 0;

  /* ---- per round reset ---- */
  if (MEM.round !== state.round) {
    MEM.round = state.round;
    MEM.graph = null;
    MEM.hist = {};
    MEM.lastFire = -99999;
    MEM.path = null; MEM.pathF = -99999; MEM.goalNode = -2;
    MEM.stuckF = frame; MEM.stuckX = you.x; MEM.stuckY = you.y; MEM.stuckN = 0;
    MEM.recover = 0; MEM.recDir = 1;
    MEM.aimB = null; MEM.aimF = -99999;
    MEM.forceNav = 0;
  }
  if (!MEM.graph) MEM.graph = ttBuildGraph(cell, W, H, walls, NAVR);
  const G = MEM.graph;

  /* ---- stuck detection ---- */
  if (frame - MEM.stuckF >= 60) {
    const moved = Math.hypot(you.x - MEM.stuckX, you.y - MEM.stuckY);
    if (moved < 16) {
      MEM.stuckN++;
      MEM.path = null;
      MEM.forceNav = 40;
      if (MEM.stuckN >= 2) {
        MEM.recover = 40;
        MEM.recDir = (((you.x * 7 + you.y * 13 + frame) | 0) % 2 === 0) ? 1 : -1;
        MEM.stuckN = 0;
      }
    } else {
      MEM.stuckN = 0;
    }
    MEM.stuckF = frame; MEM.stuckX = you.x; MEM.stuckY = you.y;
  }

  if (MEM.forceNav > 0) MEM.forceNav -= 4;

  /* ---- escape recovery: short reverse + turn ---- */
  if (MEM.recover > 0) {
    MEM.recover -= 4;
    out.down = true;
    if (MEM.recDir > 0) out.right = true; else out.left = true;
    return out;
  }

  /* ---- track enemies ---- */
  const enemies = [];
  for (let i = 0; i < tanks.length; i++) {
    const t = tanks[i];
    if (!t || t.isYou || !t.alive) continue;
    let h = MEM.hist[t.id];
    if (!h) {
      h = { x: t.x, y: t.y, f: frame, vx: 0, vy: 0 };
      MEM.hist[t.id] = h;
    } else {
      const df = frame - h.f;
      if (df > 0 && df <= 20) {
        const nvx = (t.x - h.x) / df, nvy = (t.y - h.y) / df;
        if (Math.abs(nvx) < 6 && Math.abs(nvy) < 6) {
          h.vx = h.vx * 0.5 + nvx * 0.5;
          h.vy = h.vy * 0.5 + nvy * 0.5;
        }
      }
      h.x = t.x; h.y = t.y; h.f = frame;
    }
    enemies.push({
      id: t.id, x: t.x, y: t.y, vx: h.vx, vy: h.vy,
      d: Math.hypot(t.x - you.x, t.y - you.y)
    });
  }
  enemies.sort(function (a, b) { return a.d - b.d; });
  if (!enemies.length) return out;

  const target = enemies[0];

  /* ---- path planning ---- */
  const goalNode = ttNearest(G, target.x, target.y);
  if (!MEM.path || frame - MEM.pathF > 16 || MEM.goalNode !== goalNode) {
    const sNode = ttNearest(G, you.x, you.y);
    const p = ttBFS(G, sNode, goalNode);
    if (p) { MEM.path = p; }
    else MEM.path = null;
    MEM.pathF = frame;
    MEM.goalNode = goalNode;
  }

  let wp = null;
  if (MEM.path && MEM.path.length > 1) {
    let idx = 0;
    for (let i = MEM.path.length - 1; i >= 0; i--) {
      const k = MEM.path[i];
      if (segClear(you.x, you.y, G.cx[k], G.cy[k], NAVR, walls)) { idx = i; break; }
    }
    let k = MEM.path[idx];
    wp = { x: G.cx[k], y: G.cy[k] };
    if (Math.hypot(wp.x - you.x, wp.y - you.y) < 20) {
      if (idx + 1 < MEM.path.length) {
        k = MEM.path[idx + 1];
        wp = { x: G.cx[k], y: G.cy[k] };
      } else {
        wp = { x: target.x, y: target.y };
      }
    }
  }
  if (!wp) wp = { x: target.x, y: target.y };

  /* ---- aim selection ---- */
  let aimAng = null, aimErr = 99, aimId = null, aimD = 0;
  for (let i = 0; i < enemies.length; i++) {
    const en = enemies[i];
    const ds = ttDirect(you, en, walls, bspd);
    if (ds && ds.err < aimErr) {
      aimErr = ds.err; aimAng = ds.ang; aimId = en.id; aimD = ds.d;
    }
  }
  if (aimAng === null) {
    if (frame - MEM.aimF > 20) {
      MEM.aimB = ttFindShot(you, enemies, walls, bspd);
      MEM.aimF = frame;
    }
    if (MEM.aimB && frame - MEM.aimF < 40) {
      aimAng = MEM.aimB.ang;
      aimErr = Math.abs(normAng(aimAng - you.angle));
      aimId = MEM.aimB.id;
      aimD = 0;
      for (let i = 0; i < enemies.length; i++) {
        if (enemies[i].id === aimId) { aimD = enemies[i].d; break; }
      }
    }
  }

  /* ---- threat / evade ---- */
  const threat = ttThreat(you, bullets, walls);
  let evading = false;
  if (threat && threat.t < 20) {
    const bl = Math.hypot(threat.vx, threat.vy) || 1;
    const bx = threat.vx / bl, by = threat.vy / bl;
    const a1 = Math.atan2(-bx, by);
    const a2 = Math.atan2(bx, -by);
    const e1 = Math.abs(normAng(a1 - you.angle));
    const e2 = Math.abs(normAng(a2 - you.angle));
    let esc = e1 <= e2 ? a1 : a2;
    if (rayHits(you.x, you.y, esc, 42, NAVR, walls)) {
      esc = (esc === a1) ? a2 : a1;
    }
    if (!rayHits(you.x, you.y, esc, 42, NAVR, walls)) {
      evading = true;
    }
  }

  /* ---- desired heading ---- */
  let desired;
  if (evading) {
    const bl = Math.hypot(threat.vx, threat.vy) || 1;
    const bx = threat.vx / bl, by = threat.vy / bl;
    const a1 = Math.atan2(-bx, by);
    const a2 = Math.atan2(bx, -by);
    const e1 = Math.abs(normAng(a1 - you.angle));
    const e2 = Math.abs(normAng(a2 - you.angle));
    desired = e1 <= e2 ? a1 : a2;
    if (rayHits(you.x, you.y, desired, 42, NAVR, walls)) {
      desired = (desired === a1) ? a2 : a1;
    }
  } else if (aimAng !== null && aimErr < 1.15 && MEM.forceNav <= 0) {
    desired = aimAng;
  } else {
    desired = Math.atan2(wp.y - you.y, wp.x - you.x);
  }

  /* ---- steering ---- */
  const ca = Math.cos(you.angle), sa = Math.sin(you.angle);
  const fwd = you.vx * ca + you.vy * sa;
  const spd = Math.hypot(you.vx, you.vy);
  const err = normAng(desired - you.angle);
  const DEAD = 0.12;
  if (err > DEAD) out.right = true;
  else if (err < -DEAD) out.left = true;

  const aheadLen = 16 + Math.max(0, fwd) * 18;
  const behindLen = 16 + Math.max(0, -fwd) * 18;
  const aheadClear = !rayHits(you.x, you.y, you.angle, aheadLen, NAVR, walls);
  const behindClear = !rayHits(you.x, you.y, you.angle + Math.PI, behindLen, NAVR, walls);

  const ae = Math.abs(err);
  const thrustLimit = evading ? 1.4 : 1.25;
  if (ae < thrustLimit) {
    if (fwd > -0.15) {
      if (aheadClear) out.up = true;
      else if (behindClear) out.down = true;
    } else {
      if (behindClear) out.down = true;
      else if (aheadClear) out.up = true;
    }
  } else if (spd > 0.8) {
    if (fwd > 0.15 && behindClear) out.down = true;
    else if (fwd < -0.15 && aheadClear) out.up = true;
  }

  /* ---- fire decision ---- */
  const cd = frame - MEM.lastFire;
  if (!evading && myBullets < bmax && cd >= 12) {
    const r = ttSim(you.x, you.y, you.angle, you.vx, you.vy, walls, enemies, you, 90, bspd);
    if (r.hitId !== null) {
      out.fire = true;
      MEM.lastFire = frame;
    } else if (aimAng !== null && aimErr < 0.05 && aimD > 0 && aimD < 160) {
      out.fire = true;
      MEM.lastFire = frame;
    }
  }

  return out;
}
