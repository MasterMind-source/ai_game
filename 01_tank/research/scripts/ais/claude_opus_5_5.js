'use strict';

/* =========================================================================
   坦克动荡 AI —— 60Hz 物理 / 15Hz 决策
   ========================================================================= */

const TAU = Math.PI * 2;

const DEFAULT_ENV = {
  cell: 80, baseCell: 40, wide: true, tankR: 9, bspd: 3.4, vmax: 2.4,
  acc: 0.22, fric: 0.9, turn: 0.055, bmax: 5, fcool: 10, blife: 600, selfSafe: 20
};

/* ---------------- 跨帧状态 ---------------- */
let CACHE = null;

let TURN_FLIP = 1;          // +1: right = 角度增大 ; -1: 相反
let TURN_VOTES = 0;

let PREV = { round: -1, angle: 0, cmdL: false, cmdR: false };
let ES = { round: -1, id: null, x: 0, y: 0, f: 0, vx: 0, vy: 0 };  // 敌速度估计
let SHOTS = [];             // 自己发射的子弹轨迹推算（用于年龄判定）
let LASTFIRE = -9999;
let LASTP = { round: -1, x: 0, y: 0, f: 0 };
let STUCK_UNTIL = -1;

/* 碰撞返回缓冲 */
let _hx = 0, _hy = 0, _hnx = 0, _hny = 0;

/* ---------------- 小工具 ---------------- */
function wrapAngle(a) {
  a = (a + Math.PI) % TAU;
  if (a < 0) a += TAU;
  return a - Math.PI;
}
function clampf(v, a, b) { return v < a ? a : (v > b ? b : v); }

/* ---------------- 圆 vs 墙（带空间桶） ---------------- */
function wallHit(x, y, r) {
  const C = CACHE;
  const BS = C.BS, bnx = C.bnx, bny = C.bny, buckets = C.buckets;
  let x0 = Math.floor((x - r) / BS), x1 = Math.floor((x + r) / BS);
  let y0 = Math.floor((y - r) / BS), y1 = Math.floor((y + r) / BS);
  if (x0 < 0) x0 = 0;
  if (y0 < 0) y0 = 0;
  if (x1 >= bnx) x1 = bnx - 1;
  if (y1 >= bny) y1 = bny - 1;

  let found = false, bestPen = -1;
  for (let j = y0; j <= y1; j++) {
    const row = j * bnx;
    for (let i = x0; i <= x1; i++) {
      const arr = buckets[row + i];
      for (let k = 0; k < arr.length; k++) {
        const w = arr[k];
        const cx = x < w.x ? w.x : (x > w.x + w.w ? w.x + w.w : x);
        const cy = y < w.y ? w.y : (y > w.y + w.h ? w.y + w.h : y);
        const dx = x - cx, dy = y - cy;
        const d2 = dx * dx + dy * dy;
        if (d2 < r * r) {
          let nx, ny, pen;
          if (d2 > 1e-9) {
            const d = Math.sqrt(d2);
            nx = dx / d; ny = dy / d; pen = r - d;
          } else {
            const l = x - w.x, rr = w.x + w.w - x, t = y - w.y, bb = w.y + w.h - y;
            const m = Math.min(l, rr, t, bb);
            if (m === l) { nx = -1; ny = 0; }
            else if (m === rr) { nx = 1; ny = 0; }
            else if (m === t) { nx = 0; ny = -1; }
            else { nx = 0; ny = 1; }
            pen = r + m;
          }
          if (pen > bestPen) {
            bestPen = pen; found = true;
            _hnx = nx; _hny = ny;
            _hx = x + nx * pen; _hy = y + ny * pen;
          }
        }
      }
    }
  }
  return found;
}

/* ---------------- 子弹单帧推进（3 子步 + 镜面反弹） ---------------- */
function stepB(b, n) {
  for (let f = 0; f < n; f++) {
    for (let s = 0; s < 3; s++) {
      b.x += b.vx / 3;
      b.y += b.vy / 3;
      if (wallHit(b.x, b.y, 2.5)) {
        b.x = _hx; b.y = _hy;
        const vn = b.vx * _hnx + b.vy * _hny;
        if (vn < 0) { b.vx -= 2 * vn * _hnx; b.vy -= 2 * vn * _hny; }
      }
    }
  }
}

/* ---------------- 建图缓存 ---------------- */
function buildCache(state) {
  const ar = state.arena;
  const env = {};
  const src = state.env || DEFAULT_ENV;
  for (const k in DEFAULT_ENV) env[k] = (src[k] !== undefined ? src[k] : DEFAULT_ENV[k]);

  const BS = 40;
  const bnx = Math.max(1, Math.ceil(ar.width / BS));
  const bny = Math.max(1, Math.ceil(ar.height / BS));
  const buckets = new Array(bnx * bny);
  for (let i = 0; i < buckets.length; i++) buckets[i] = [];

  const walls = ar.walls;
  for (let k = 0; k < walls.length; k++) {
    const w = walls[k];
    const x0 = clampf(Math.floor(w.x / BS), 0, bnx - 1);
    const x1 = clampf(Math.floor((w.x + w.w - 0.01) / BS), 0, bnx - 1);
    const y0 = clampf(Math.floor(w.y / BS), 0, bny - 1);
    const y1 = clampf(Math.floor((w.y + w.h - 0.01) / BS), 0, bny - 1);
    for (let j = y0; j <= y1; j++)
      for (let i = x0; i <= x1; i++)
        buckets[j * bnx + i].push(w);
  }

  CACHE = {
    round: state.round, walls, buckets, bnx, bny, BS, env,
    w: ar.width, h: ar.height,
    GS: 20, gnx: 0, gny: 0, free: null
  };

  const GS = 20;
  const gnx = Math.ceil(ar.width / GS), gny = Math.ceil(ar.height / GS);
  const free = new Uint8Array(gnx * gny);
  const R = 11;
  for (let gy = 0; gy < gny; gy++) {
    for (let gx = 0; gx < gnx; gx++) {
      const cx = (gx + 0.5) * GS, cy = (gy + 0.5) * GS;
      free[gy * gnx + gx] = wallHit(cx, cy, R) ? 0 : 1;
    }
  }
  CACHE.gnx = gnx; CACHE.gny = gny; CACHE.free = free;

  /* 每回合重置 */
  ES = { round: -1, id: null, x: 0, y: 0, f: 0, vx: 0, vy: 0 };
  SHOTS = [];
  LASTFIRE = -9999;
  LASTP = { round: -1, x: 0, y: 0, f: 0 };
  STUCK_UNTIL = -1;
  TURN_FLIP = 1; TURN_VOTES = 0;
}

/* ---------------- 导航网格 ---------------- */
function idxOf(x, y) {
  const C = CACHE;
  const gx = clampf(Math.floor(x / C.GS), 0, C.gnx - 1);
  const gy = clampf(Math.floor(y / C.GS), 0, C.gny - 1);
  return gy * C.gnx + gx;
}

function nearestFree(idx) {
  const C = CACHE;
  if (idx < 0) return -1;
  if (C.free[idx]) return idx;
  const gx0 = idx % C.gnx, gy0 = (idx / C.gnx) | 0;
  for (let rad = 1; rad <= 8; rad++) {
    for (let dy = -rad; dy <= rad; dy++) {
      for (let dx = -rad; dx <= rad; dx++) {
        if (Math.abs(dx) !== rad && Math.abs(dy) !== rad) continue;
        const nx = gx0 + dx, ny = gy0 + dy;
        if (nx < 0 || ny < 0 || nx >= C.gnx || ny >= C.gny) continue;
        const ni = ny * C.gnx + nx;
        if (C.free[ni]) return ni;
      }
    }
  }
  return -1;
}

function bfsPath(start, goal) {
  const C = CACHE;
  const gnx = C.gnx, gny = C.gny, free = C.free;
  const N = gnx * gny;
  if (start === goal) return [start];

  const prev = new Int32Array(N).fill(-1);
  const seen = new Uint8Array(N);
  const q = new Int32Array(N);
  let qh = 0, qt = 0;
  q[qt++] = start; seen[start] = 1;

  while (qh < qt) {
    const c = q[qh++];
    if (c === goal) break;
    const cx = c % gnx, cy = (c / gnx) | 0;
    if (cx + 1 < gnx) { const n = c + 1; if (free[n] && !seen[n]) { seen[n] = 1; prev[n] = c; q[qt++] = n; } }
    if (cx - 1 >= 0) { const n = c - 1; if (free[n] && !seen[n]) { seen[n] = 1; prev[n] = c; q[qt++] = n; } }
    if (cy + 1 < gny) { const n = c + gnx; if (free[n] && !seen[n]) { seen[n] = 1; prev[n] = c; q[qt++] = n; } }
    if (cy - 1 >= 0) { const n = c - gnx; if (free[n] && !seen[n]) { seen[n] = 1; prev[n] = c; q[qt++] = n; } }
  }
  if (!seen[goal]) return null;

  const out = [];
  let c = goal;
  while (c !== -1) { out.push(c); if (c === start) break; c = prev[c]; }
  out.reverse();
  return out;
}

function cellCenterX(idx) { return ((idx % CACHE.gnx) + 0.5) * CACHE.GS; }
function cellCenterY(idx) { return (((idx / CACHE.gnx) | 0) + 0.5) * CACHE.GS; }

function clearLine(x0, y0, x1, y1, r) {
  const dx = x1 - x0, dy = y1 - y0;
  const d = Math.sqrt(dx * dx + dy * dy);
  if (d < 1) return true;
  const steps = Math.ceil(d / 8);
  for (let i = 1; i <= steps; i++) {
    const t = i / steps;
    if (wallHit(x0 + dx * t, y0 + dy * t, r)) return false;
  }
  return true;
}

/* ---------------- 射击评估 ---------------- */
/* 返回 { eh: 命中敌, ehF: 命中帧, sh: 自伤, shF: 自伤帧 } */
function evalShot(me, ang, enemy, env) {
  const res = { eh: false, ehF: 9999, sh: false, shF: 9999 };
  const ca = Math.cos(ang), sa = Math.sin(ang);

  let bx = me.x + ca * 12, by = me.y + sa * 12;
  let guard = 0;
  while (guard < 8 && wallHit(bx, by, 2.6)) { bx -= ca * 2; by -= sa * 2; guard++; }
  if (guard >= 8) return res;
  if (bx < 2 || by < 2 || bx > CACHE.w - 2 || by > CACHE.h - 2) return res;

  const b = {
    x: bx, y: by,
    vx: ca * env.bspd + me.vx * 0.35,
    vy: sa * env.bspd + me.vy * 0.35
  };

  const EV = 13, SV = 12;
  const maxF = 340;
  const selfSafe = env.selfSafe;

  for (let f = 1; f <= maxF; f++) {
    stepB(b, 1);

    if (!res.eh) {
      const tf = f < 40 ? f : 40;
      const ex = enemy.x + enemy.vx * tf;
      const ey = enemy.y + enemy.vy * tf;
      const dx = b.x - ex, dy = b.y - ey;
      if (dx * dx + dy * dy < EV * EV) { res.eh = true; res.ehF = f; break; }
    }
    if (f > selfSafe && !res.sh) {
      const dx = b.x - me.x, dy = b.y - me.y;
      if (dx * dx + dy * dy < SV * SV) { res.sh = true; res.shF = f; }
    }
  }
  return res;
}

/* ---------------- 威胁评估 ---------------- */
function findThreat(state, me, env) {
  const bs = state.bullets;
  let best = null;

  for (let i = 0; i < bs.length; i++) {
    const b0 = bs[i];

    /* 自己刚打出去的子弹：按推算年龄豁免 */
    if (b0.owner === me.id) {
      let age = -1;
      for (let k = 0; k < SHOTS.length; k++) {
        const s = SHOTS[k];
        const dx = s.b.x - b0.x, dy = s.b.y - b0.y;
        if (dx * dx + dy * dy < 484) { age = s.age; break; }  // 22px 匹配
      }
      if (age >= 0 && age < env.selfSafe) continue;
    }

    const b = { x: b0.x, y: b0.y, vx: b0.vx, vy: b0.vy };
    let bestD = 1e9, bestT = 0, bvx = b0.vx, bvy = b0.vy, bpx = b0.x, bpy = b0.y;

    for (let f = 1; f <= 48; f++) {
      stepB(b, 1);
      const dx = b.x - me.x, dy = b.y - me.y;
      const d2 = dx * dx + dy * dy;
      if (d2 < bestD) { bestD = d2; bestT = f; bvx = b.vx; bvy = b.vy; bpx = b.x; bpy = b.y; }
      if (bestD < 64) break;
    }

    const dd = Math.sqrt(bestD);
    if (dd < 30 && bestT < 48) {
      if (!best || dd < best.d) {
        best = { d: dd, t: bestT, vx: bvx, vy: bvy, px: bpx, py: bpy };
      }
    }
  }
  return best;
}

/* ---------------- 主函数 ---------------- */
function ai(state) {
  const out = { forward: false, backward: false, left: false, right: false, fire: false };
  const me = state.you;
  const round = state.round;

  if (!CACHE || CACHE.round !== round) buildCache(state);
  const env = CACHE.env;
  const W = CACHE.w, H = CACHE.h;

  /* 回合首次调用 */
  if (PREV.round !== round) {
    PREV.round = round;
    PREV.angle = me ? me.angle : 0;
    PREV.cmdL = false; PREV.cmdR = false;
  }

  if (!me || !me.alive) {
    PREV.angle = me ? me.angle : 0;
    PREV.cmdL = false; PREV.cmdR = false;
    return out;
  }

  /* ---- 转向方向自校准（防止 left/right 含义反转） ---- */
  if (PREV.cmdL || PREV.cmdR) {
    const da = wrapAngle(me.angle - PREV.angle);
    if (Math.abs(da) > 0.02) {
      const s = PREV.cmdR ? (da > 0 ? 1 : -1) : (da > 0 ? -1 : 1);
      if (s !== TURN_FLIP) {
        if (++TURN_VOTES >= 2) { TURN_FLIP = s; TURN_VOTES = 0; }
      } else TURN_VOTES = 0;
    }
  }

  /* ---- 找敌人 ---- */
  let enemy = null;
  for (let i = 0; i < state.tanks.length; i++) {
    const t = state.tanks[i];
    if (t.id !== me.id) { enemy = t; break; }
  }

  /* ---- 敌速度差分估计 ---- */
  if (enemy && enemy.alive) {
    if (ES.round !== round || ES.id !== enemy.id) {
      ES = { round: round, id: enemy.id, x: enemy.x, y: enemy.y, f: state.frame, vx: 0, vy: 0 };
    } else if (state.frame > ES.f) {
      const dt = state.frame - ES.f;
      let nvx = (enemy.x - ES.x) / dt, nvy = (enemy.y - ES.y) / dt;
      const sp = Math.sqrt(nvx * nvx + nvy * nvy);
      const cap = env.vmax * 1.5;
      if (sp > cap) { nvx *= cap / sp; nvy *= cap / sp; }
      ES.vx = ES.vx * 0.35 + nvx * 0.65;
      ES.vy = ES.vy * 0.35 + nvy * 0.65;
      ES.x = enemy.x; ES.y = enemy.y; ES.f = state.frame;
    }
  }

  /* ---- 推进自身弹道推算 ---- */
  for (let i = SHOTS.length - 1; i >= 0; i--) {
    const s = SHOTS[i];
    const n = state.frame - s.lastF;
    if (n > 0) { stepB(s.b, n); s.age += n; s.lastF = state.frame; }
    if (s.age > 720) SHOTS.splice(i, 1);
  }

  /* ---- 卡住检测 ---- */
  if (LASTP.round !== round) {
    LASTP.round = round; LASTP.x = me.x; LASTP.y = me.y; LASTP.f = state.frame;
  } else if (state.frame - LASTP.f >= 32) {
    const dx = me.x - LASTP.x, dy = me.y - LASTP.y;
    if (dx * dx + dy * dy < 42) STUCK_UNTIL = state.frame + 44;
    LASTP.x = me.x; LASTP.y = me.y; LASTP.f = state.frame;
  }

  /* ---- 开火判定 ---- */
  if (enemy && enemy.alive) {
    let ownCount = 0;
    for (let i = 0; i < state.bullets.length; i++)
      if (state.bullets[i].owner === me.id) ownCount++;

    const ready = (state.frame - LASTFIRE) >= env.fcool && ownCount < env.bmax;

    if (ready) {
      const ev = evalShot(me, me.angle, ES, env);
      const dist = Math.sqrt((enemy.x - me.x) * (enemy.x - me.x) + (enemy.y - me.y) * (enemy.y - me.y));
      let fire = false;

      if (ev.eh) {
        fire = true;
      } else if (!ev.sh) {
        const bearing = Math.atan2(enemy.y - me.y, enemy.x - me.x);
        const err = Math.abs(wrapAngle(bearing - me.angle));
        if (dist < 300 && err < 0.10 && clearLine(me.x, me.y, enemy.x, enemy.y, 8)) fire = true;
        else if (dist < 130 && err < 0.20) fire = true;
      }

      if (fire) {
        out.fire = true;
        LASTFIRE = state.frame;
        const ca = Math.cos(me.angle), sa = Math.sin(me.angle);
        let mx = me.x + ca * 12, my = me.y + sa * 12;
        let g = 0;
        while (g < 6 && wallHit(mx, my, 2.6)) { mx -= ca * 2; my -= sa * 2; g++; }
        if (g < 6) {
          SHOTS.push({
            b: { x: mx, y: my, vx: ca * env.bspd + me.vx * 0.35, vy: sa * env.bspd + me.vy * 0.35 },
            age: 0, lastF: state.frame
          });
          if (SHOTS.length > 4) SHOTS.shift();
        }
      }
    }
  }

  /* ---- 移动决策 ---- */
  let heading = me.angle;
  let wantFwd = false, wantBwd = false, usedDodge = false;

  const threat = findThreat(state, me, env);

  if (threat && threat.d < 30 && threat.t < 46) {
    /* 侧向闪避 */
    const rx = me.x - threat.px, ry = me.y - threat.py;
    const side = threat.vx * ry - threat.vy * rx;
    let px, py;
    if (side >= 0) { px = -threat.vy; py = threat.vx; }
    else { px = threat.vy; py = -threat.vx; }
    if (px * px + py * py < 1e-6) { px = 1; py = 0; }

    let dodgeAng = Math.atan2(py, px);

    /* 两个方向里挑一个：不撞墙 + 转得少 */
    const optA = dodgeAng, optB = wrapAngle(dodgeAng + Math.PI);
    const aOk = !wallHit(me.x + Math.cos(optA) * 22, me.y + Math.sin(optA) * 22, 9);
    const bOk = !wallHit(me.x + Math.cos(optB) * 22, me.y + Math.sin(optB) * 22, 9);
    const dA = Math.abs(wrapAngle(optA - me.angle));
    const dB = Math.abs(wrapAngle(optB - me.angle));

    let chooseA;
    if (aOk && !bOk) chooseA = true;
    else if (!aOk && bOk) chooseA = false;
    else chooseA = dA <= dB;

    if (chooseA) { heading = optA; wantFwd = true; }
    else { heading = optB; wantBwd = true; }
    usedDodge = true;
  }

  if (!usedDodge) {
    if (enemy && enemy.alive) {
      const distE = Math.sqrt((enemy.x - me.x) * (enemy.x - me.x) + (enemy.y - me.y) * (enemy.y - me.y));

      /* 优先直射视线内的敌人（同时也是瞄准方向） */
      if (clearLine(me.x, me.y, enemy.x, enemy.y, 8) && distE < 460) {
        /* 带提前量的瞄准角 */
        let lead = 0;
        for (let it = 0; it < 3; it++) {
          const tt = clampf(distE / env.bspd, 0, 30);
          const px = enemy.x + ES.vx * tt;
          const py = enemy.y + ES.vy * tt;
          lead = Math.atan2(py - me.y, px - me.x);
        }
        heading = lead;
        wantFwd = distE > 85;
        if (!wantFwd) wantBwd = false;
      } else {
        /* A* 追踪 */
        const si = nearestFree(idxOf(me.x, me.y));
        const gi = nearestFree(idxOf(enemy.x, enemy.y));
        let tx = enemy.x, ty = enemy.y, ok = false;

        if (si >= 0 && gi >= 0) {
          const path = bfsPath(si, gi);
          if (path && path.length > 1) {
            let bestIdx = path[0];
            const lo = Math.max(0, path.length - 18);
            for (let j = path.length - 1; j >= lo; j--) {
              const c = path[j];
              const wx = cellCenterX(c), wy = cellCenterY(c);
              if (clearLine(me.x, me.y, wx, wy, 8)) { bestIdx = c; break; }
            }
            tx = cellCenterX(bestIdx);
            ty = cellCenterY(bestIdx);
            ok = true;
          }
        }
        if (!ok) {
          if (si >= 0) {
            const c = si;
            tx = cellCenterX(c); ty = cellCenterY(c);
          }
        }
        heading = Math.atan2(ty - me.y, tx - me.x);
        wantFwd = true;
      }
    } else {
      heading = me.angle;
    }
  }

  /* 卡住时反向脱困 */
  if (state.frame < STUCK_UNTIL) {
    heading = wrapAngle(heading + Math.PI * 0.75 * (me.angle > 0 ? 1 : -1));
    wantFwd = false; wantBwd = true;
  }

  /* 落控制量 */
  const diff = wrapAngle(heading - me.angle);
  if (diff > 0.02) {
    if (TURN_FLIP > 0) out.right = true; else out.left = true;
  } else if (diff < -0.02) {
    if (TURN_FLIP > 0) out.left = true; else out.right = true;
  }

  if (wantBwd) out.backward = true;
  else if (wantFwd) {
    /* 偏离过大时先转向再给油，避免乱撞 */
    if (Math.abs(diff) < 1.25) out.forward = true;
    else out.forward = true; /* 仍然给油，靠圆角碰撞滑行 */
  }

  PREV.angle = me.angle;
  PREV.cmdL = out.left; PREV.cmdR = out.right;
  return out;
}
