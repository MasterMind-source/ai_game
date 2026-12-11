function ai(state) {
  "use strict";

  const idle = { forward: false, backward: false, left: false, right: false, fire: false };
  const me = state.you;
  if (!me || !me.alive) return idle;

  const env = state.env || {};
  const R = env.tankR || 9;
  const BS = env.bspd || 3.4;
  const TURN = env.turn || 0.055;
  const ACC = env.acc || 0.22;
  const FRIC = env.fric || 0.9;
  const VMAX = env.vmax || 2.4;
  const W = state.arena.width;
  const H = state.arena.height;
  const CELL = state.arena.cell || 80;
  const frame = state.frame;
  const PI = Math.PI;
  const TAU = PI * 2;

  function wrap(a) {
    a %= TAU;
    return a > PI ? a - TAU : a < -PI ? a + TAU : a;
  }

  let mem = ai._memory;
  if (!mem || mem.round !== state.round || frame < mem.frame) {
    const walls = state.arena.walls.map(function (w) {
      return {
        x0: w.x, y0: w.y, x1: w.x + w.w, y1: w.y + w.h,
        bx0: w.x - 2.5, by0: w.y - 2.5,
        bx1: w.x + w.w + 2.5, by1: w.y + w.h + 2.5,
        vertical: w.h > w.w
      };
    });
    mem = ai._memory = {
      round: state.round, frame: 0, walls: walls,
      cols: Math.round(W / CELL), rows: Math.round(H / CELL),
      graph: null, ex: 0, ey: 0, evx: 0, evy: 0,
      lastFire: -1000, aimAngle: me.angle, aimQuality: 0,
      aimFrame: -1000, oldX: me.x, oldY: me.y,
      stuck: 0
    };
  }

  const walls = mem.walls;

  // Earliest swept point collision with bullet-expanded wall rectangles.
  function intersection(x, y, vx, vy, limit, radius) {
    let best = limit + 0.000001, nx = 0, ny = 0;
    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      const x0 = radius === 2.5 ? w.bx0 : w.x0 - radius;
      const x1 = radius === 2.5 ? w.bx1 : w.x1 + radius;
      const y0 = radius === 2.5 ? w.by0 : w.y0 - radius;
      const y1 = radius === 2.5 ? w.by1 : w.y1 + radius;
      let tx0 = -Infinity, tx1 = Infinity;
      let ty0 = -Infinity, ty1 = Infinity;
      if (Math.abs(vx) < 1e-10) {
        if (x <= x0 || x >= x1) continue;
      } else {
        tx0 = (x0 - x) / vx;
        tx1 = (x1 - x) / vx;
        if (tx0 > tx1) { const z = tx0; tx0 = tx1; tx1 = z; }
      }
      if (Math.abs(vy) < 1e-10) {
        if (y <= y0 || y >= y1) continue;
      } else {
        ty0 = (y0 - y) / vy;
        ty1 = (y1 - y) / vy;
        if (ty0 > ty1) { const z = ty0; ty0 = ty1; ty1 = z; }
      }
      const enter = Math.max(tx0, ty0);
      const exit = Math.min(tx1, ty1);
      if (enter > exit || exit < 0 || enter < -0.00001 || enter > best) continue;
      best = Math.max(0, enter);
      nx = tx0 >= ty0 - 1e-7 ? (vx > 0 ? -1 : 1) : 0;
      ny = ty0 >= tx0 - 1e-7 ? (vy > 0 ? -1 : 1) : 0;
    }
    return best <= limit ? { t: best, nx: nx, ny: ny } : null;
  }

  function clear(x, y, xx, yy, radius) {
    return !intersection(x, y, xx - x, yy - y, 1, radius);
  }

  function collide(p) {
    for (let pass = 0; pass < 2; pass++) {
      for (let i = 0; i < walls.length; i++) {
        const w = walls[i];
        if (p.x < w.x0 - R || p.x > w.x1 + R ||
            p.y < w.y0 - R || p.y > w.y1 + R) continue;
        const qx = Math.max(w.x0, Math.min(w.x1, p.x));
        const qy = Math.max(w.y0, Math.min(w.y1, p.y));
        let dx = p.x - qx, dy = p.y - qy;
        const d2 = dx * dx + dy * dy;
        if (d2 >= R * R) continue;
        let nx, ny, push;
        if (d2 > 1e-10) {
          const d = Math.sqrt(d2);
          nx = dx / d; ny = dy / d; push = R - d + 0.001;
        } else {
          const a = p.x - w.x0, b = w.x1 - p.x;
          const c = p.y - w.y0, d = w.y1 - p.y;
          const v = Math.min(a, b, c, d);
          nx = v === a ? -1 : v === b ? 1 : 0;
          ny = v === c ? -1 : v === d ? 1 : 0;
          push = R + v + 0.001;
        }
        p.x += nx * push; p.y += ny * push;
        const vn = p.vx * nx + p.vy * ny;
        if (vn < 0) {
          p.vx -= 1.2 * vn * nx;
          p.vy -= 1.2 * vn * ny;
        }
      }
    }
    p.x = Math.max(R + 2, Math.min(W - R - 2, p.x));
    p.y = Math.max(R + 2, Math.min(H - R - 2, p.y));
  }

  function stepTank(p, drive, turn) {
    p.a = wrap(p.a + turn * TURN);
    p.vx = (p.vx + Math.cos(p.a) * ACC * drive) * FRIC;
    p.vy = (p.vy + Math.sin(p.a) * ACC * drive) * FRIC;
    const v = Math.hypot(p.vx, p.vy);
    if (v > VMAX) { p.vx *= VMAX / v; p.vy *= VMAX / v; }
    p.x += p.vx; p.y += p.vy;
    collide(p);
  }

  function trace(x, y, vx, vy, horizon, bounceLimit) {
    const segments = [];
    let t = 0;
    for (let i = 0; i <= bounceLimit && t < horizon; i++) {
      const hit = intersection(x, y, vx, vy, horizon - t, 2.5);
      const duration = hit ? hit.t : horizon - t;
      segments.push({ x: x, y: y, vx: vx, vy: vy, t: t, end: t + duration });
      x += vx * duration;
      y += vy * duration;
      t += duration;
      if (!hit) break;
      if (hit.nx) vx = -vx;
      if (hit.ny) vy = -vy;
      x += hit.nx * 0.002;
      y += hit.ny * 0.002;
      if (duration < 0.00001) t += 0.00001;
    }
    return segments;
  }

  function sampleTrace(segments, horizon) {
    const xs = new Float32Array(horizon + 1);
    const ys = new Float32Array(horizon + 1);
    let k = 0;
    for (let t = 0; t <= horizon; t++) {
      while (k + 1 < segments.length && segments[k].end < t) k++;
      const s = segments[k];
      if (!s || t > s.end + 0.01) {
        xs[t] = -10000; ys[t] = -10000;
      } else {
        xs[t] = s.x + s.vx * (t - s.t);
        ys[t] = s.y + s.vy * (t - s.t);
      }
    }
    return { x: xs, y: ys };
  }

  let enemy = null;
  for (let i = 0; i < state.tanks.length; i++) {
    const t = state.tanks[i];
    if (t.alive && t.id !== me.id && !t.isYou) { enemy = t; break; }
  }

  const dt = Math.max(1, frame - mem.frame);
  if (enemy) {
    if (mem.frame > 0) {
      let vx = (enemy.x - mem.ex) / dt;
      let vy = (enemy.y - mem.ey) / dt;
      const speed = Math.hypot(vx, vy);
      if (speed > VMAX) { vx *= VMAX / speed; vy *= VMAX / speed; }
      mem.evx = mem.evx * 0.25 + vx * 0.75;
      mem.evy = mem.evy * 0.25 + vy * 0.75;
    }
    mem.ex = enemy.x; mem.ey = enemy.y;
  }
  if (Math.hypot(me.x - mem.oldX, me.y - mem.oldY) < 0.65) mem.stuck += dt;
  else mem.stuck = Math.max(0, mem.stuck - dt * 2);
  mem.oldX = me.x; mem.oldY = me.y;
  mem.frame = frame;

  if (!mem.graph) {
    const n = mem.cols * mem.rows;
    const graph = Array.from({ length: n }, function () { return []; });
    for (let j = 0; j < mem.rows; j++) {
      for (let i = 0; i < mem.cols; i++) {
        const u = j * mem.cols + i;
        const x = (i + 0.5) * CELL, y = (j + 0.5) * CELL;
        if (i + 1 < mem.cols && clear(x, y, x + CELL, y, R + 1)) {
          graph[u].push(u + 1); graph[u + 1].push(u);
        }
        if (j + 1 < mem.rows && clear(x, y, x, y + CELL, R + 1)) {
          graph[u].push(u + mem.cols); graph[u + mem.cols].push(u);
        }
      }
    }
    mem.graph = graph;
  }

  function cellOf(x, y) {
    const cx = Math.max(0, Math.min(mem.cols - 1, Math.floor(x / CELL)));
    const cy = Math.max(0, Math.min(mem.rows - 1, Math.floor(y / CELL)));
    return cy * mem.cols + cx;
  }
  function center(u) {
    return { x: (u % mem.cols + 0.5) * CELL, y: (Math.floor(u / mem.cols) + 0.5) * CELL };
  }

  let goal = { x: me.x, y: me.y };
  let enemyDistance = 1000;
  if (enemy) {
    enemyDistance = Math.hypot(enemy.x - me.x, enemy.y - me.y);
    const start = cellOf(me.x, me.y);
    const end = cellOf(enemy.x, enemy.y);
    const prev = new Int16Array(mem.graph.length);
    prev.fill(-1);
    const queue = [start];
    prev[start] = start;
    for (let h = 0; h < queue.length && prev[end] < 0; h++) {
      const u = queue[h], adj = mem.graph[u];
      for (let k = 0; k < adj.length; k++) {
        const v = adj[k];
        if (prev[v] < 0) { prev[v] = u; queue.push(v); }
      }
    }
    if (prev[end] >= 0) {
      const path = [end];
      while (path[path.length - 1] !== start) path.push(prev[path[path.length - 1]]);
      path.reverse();
      goal = center(start);
      for (let k = 1; k < path.length; k++) {
        const c = center(path[k]);
        if (!clear(me.x, me.y, c.x, c.y, R + 2)) break;
        goal = c;
      }
      if (clear(me.x, me.y, enemy.x, enemy.y, R + 2)) {
        goal = { x: enemy.x, y: enemy.y };
      }
    } else goal = { x: enemy.x, y: enemy.y };
  }

  const HORIZON = 180;
  const enemyX = new Float32Array(HORIZON + 1);
  const enemyY = new Float32Array(HORIZON + 1);
  if (enemy) {
    const p = { x: enemy.x, y: enemy.y, vx: mem.evx, vy: mem.evy };
    for (let t = 0; t <= HORIZON; t++) {
      enemyX[t] = p.x; enemyY[t] = p.y;
      p.x += p.vx; p.y += p.vy;
      collide(p);
      if (t > 28) { p.vx *= 0.965; p.vy *= 0.965; }
    }
  }

  function shotPath(x, y, a, vx, vy, horizon) {
    const cx = Math.cos(a), cy = Math.sin(a);
    let muzzle = 12;
    const obstruction = intersection(x, y, cx, cy, muzzle, 2.5);
    if (obstruction) muzzle = Math.max(0, obstruction.t - 0.2);
    return trace(
      x + cx * muzzle, y + cy * muzzle,
      cx * BS + vx * 0.35, cy * BS + vy * 0.35,
      horizon, 13
    );
  }

  function evaluateShot(segments, limit) {
    let k = 0, best = Infinity, hitTime = Infinity;
    for (let t = 1; t <= limit; t += 2) {
      while (k + 1 < segments.length && segments[k].end < t) k++;
      const s = segments[k];
      if (!s || s.end < t - 0.01) break;
      const x = s.x + s.vx * (t - s.t);
      const y = s.y + s.vy * (t - s.t);
      const distance = Math.hypot(x - enemyX[t], y - enemyY[t]);
      const metric = distance + t * 0.035;
      if (metric < best) best = metric;
      if (distance < 10.5 && hitTime === Infinity) hitTime = t;
    }
    return { metric: best, time: hitTime };
  }

  // Search legal direct and single-mirror aiming directions.
  if (enemy && (frame - mem.aimFrame >= 8 || mem.aimQuality <= 0)) {
    mem.aimFrame = frame;
    let bestScore = -Infinity, bestAngle = Math.atan2(enemy.y - me.y, enemy.x - me.x);
    let quality = 0;
    const angles = [];
    const lead = Math.min(100, Math.max(1, Math.round(enemyDistance / BS)));
    angles.push(Math.atan2(enemyY[lead] - me.y, enemyX[lead] - me.x));
    angles.push(Math.atan2(enemy.y - me.y, enemy.x - me.x));
    if (mem.aimQuality > 0) angles.push(mem.aimAngle);
    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      let tx, ty;
      if (w.vertical) {
        const line = me.x < (w.x0 + w.x1) * 0.5 ? w.x0 - 2.5 : w.x1 + 2.5;
        tx = 2 * line - enemy.x; ty = enemy.y;
      } else {
        const line = me.y < (w.y0 + w.y1) * 0.5 ? w.y0 - 2.5 : w.y1 + 2.5;
        tx = enemy.x; ty = 2 * line - enemy.y;
      }
      const tm = Math.min(150, Math.round(Math.hypot(tx - me.x, ty - me.y) / BS));
      if (w.vertical) {
        const line = me.x < (w.x0 + w.x1) * 0.5 ? w.x0 - 2.5 : w.x1 + 2.5;
        tx = 2 * line - enemyX[tm]; ty = enemyY[tm];
      } else {
        const line = me.y < (w.y0 + w.y1) * 0.5 ? w.y0 - 2.5 : w.y1 + 2.5;
        tx = enemyX[tm]; ty = 2 * line - enemyY[tm];
      }
      angles.push(Math.atan2(ty - me.y, tx - me.x));
    }
    const seen = new Set();
    for (let i = 0; i < angles.length; i++) {
      const angle = angles[i];
      const key = Math.round(wrap(angle) * 250);
      if (seen.has(key)) continue;
      seen.add(key);
      const result = evaluateShot(shotPath(me.x, me.y, angle, me.vx, me.vy, HORIZON), HORIZON);
      if (result.metric > 18) continue;
      const t = isFinite(result.time) ? result.time : 160;
      const score = 110 - t * 0.42 - result.metric * 2.2 -
                    Math.abs(wrap(angle - me.angle)) * 7;
      if (score > bestScore) {
        bestScore = score; bestAngle = angle;
        quality = Math.max(0.1, 1 - result.metric / 22);
      }
    }
    mem.aimAngle = bestAngle;
    mem.aimQuality = quality;
  }

  const forecasts = [];
  const bullets = state.bullets || [];
  for (let i = 0; i < bullets.length; i++) {
    const b = bullets[i];
    const path = sampleTrace(trace(b.x, b.y, b.vx, b.vy, 64, 14), 64);
    path.own = b.owner === me.id;
    path.ignore = path.own &&
      Math.hypot(b.x - me.x, b.y - me.y) < 27 &&
      (b.x - me.x) * b.vx + (b.y - me.y) * b.vy > 0;
    forecasts.push(path);
  }

  const goalDistance = Math.hypot(goal.x - me.x, goal.y - me.y);
  const combat = !!enemy && mem.aimQuality > 0.15;
  let best = null;
  const SIM = 36;

  for (let drive = -1; drive <= 1; drive++) {
    for (let turn = -1; turn <= 1; turn++) {
      const p = { x: me.x, y: me.y, vx: me.vx || 0, vy: me.vy || 0, a: me.angle };
      const px = new Float32Array(SIM + 1), py = new Float32Array(SIM + 1);
      px[0] = p.x; py[0] = p.y;
      let penalty = 0, minClearance = 1000, first = null;
      for (let t = 1; t <= SIM; t++) {
        let d = drive, tr = turn;
        if (t > 8) {
          const target = combat ? mem.aimAngle : Math.atan2(goal.y - p.y, goal.x - p.x);
          let diff = wrap(target - p.a);
          tr = Math.abs(diff) > TURN * 0.55 ? (diff > 0 ? 1 : -1) : 0;
          if (!combat) {
            const gd = Math.atan2(goal.y - p.y, goal.x - p.x);
            const da = Math.abs(wrap(gd - p.a));
            d = da < 1.1 ? 1 : da > 2.1 ? -1 : 0;
          } else {
            d = drive;
          }
        }
        stepTank(p, d, tr);
        px[t] = p.x; py[t] = p.y;
        if (t === 1) first = { x: p.x, y: p.y, vx: p.vx, vy: p.vy, a: p.a };
        for (let b = 0; b < forecasts.length; b++) {
          const f = forecasts[b];
          if (f.ignore && t < 11) continue;
          const dx = p.x - f.x[t], dy = p.y - f.y[t];
          const dist = Math.sqrt(dx * dx + dy * dy);
          if (dist < minClearance) minClearance = dist;
          if (dist < 13.5) penalty += 9000 * (1.15 - t / 90);
          else if (dist < 37) {
            const q = (37 - dist) / 23.5;
            penalty += 20 * q * q * (1.25 - t / 60);
          }
        }
      }
      let score = (goalDistance - Math.hypot(goal.x - p.x, goal.y - p.y)) * 1.15;
      const target = combat ? mem.aimAngle : Math.atan2(goal.y - p.y, goal.x - p.x);
      score -= (combat ? 27 : 10) * (1 - Math.cos(wrap(target - p.a)));
      if (combat) {
        score *= 0.7;
        if (enemyDistance < 95 && drive !== 0) score += 7;
        if (enemyDistance < 48 && drive === 1) score -= 20;
      }
      if (mem.stuck > 40 && drive !== 0) score += 5;
      score -= penalty;
      score += Math.min(60, minClearance) * 0.025;
      if (drive === 0) score -= combat ? 0.3 : 1.5;
      if (!best || score > best.score) {
        best = { score: score, drive: drive, turn: turn, x: px, y: py, first: first, end: p };
      }
    }
  }

  let fire = false;
  if (enemy && (me.bullets || 0) < (env.bmax || 5) &&
      frame - mem.lastFire >= 12) {
    const p = best.first;
    const shot = shotPath(p.x, p.y, p.a, p.vx, p.vy, 160);
    const result = evaluateShot(shot, 160);
    const acceptable = result.metric < 12.5 &&
      (isFinite(result.time) || result.metric < 10);
    if (acceptable) {
      const points = sampleTrace(shot, 120);
      let safe = true;
      const future = {
        x: best.end.x, y: best.end.y,
        vx: best.end.vx, vy: best.end.vy, a: best.end.a
      };
      for (let t = 20; t <= 120; t++) {
        let x, y;
        if (t + 1 <= SIM) {
          x = best.x[t + 1]; y = best.y[t + 1];
        } else {
          const target = combat ? mem.aimAngle : Math.atan2(goal.y - future.y, goal.x - future.x);
          const diff = wrap(target - future.a);
          const tr = Math.abs(diff) > TURN * 0.6 ? (diff > 0 ? 1 : -1) : 0;
          stepTank(future, best.drive, tr);
          x = future.x; y = future.y;
        }
        const distance = Math.hypot(points.x[t] - x, points.y[t] - y);
        const margin = t < 48 ? 18 : 15;
        if (distance < margin) { safe = false; break; }
        if (isFinite(result.time) && t > result.time + 12) break;
      }
      if (safe) { fire = true; mem.lastFire = frame; }
    }
  }

  return {
    forward: best.drive > 0,
    backward: best.drive < 0,
    left: best.turn < 0,
    right: best.turn > 0,
    fire: fire
  };
}
