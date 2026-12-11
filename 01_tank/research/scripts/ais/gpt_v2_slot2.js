function ai(state) {
  const E = state.env || {};
  const R = E.tankR || 9;
  const BS = E.bspd || 3.4;
  const TURN = E.turn || 0.055;
  const ACC = E.acc || 0.22;
  const FRIC = E.fric || 0.9;
  const VMAX = E.vmax || 2.4;
  const STEP = E.aiEvery || 4;
  const me = state.you;
  const walls = state.arena.walls;
  const W = state.arena.width;
  const H = state.arena.height;
  const C = state.arena.cell || 80;
  const PI2 = Math.PI * 2;
  const idle = {
    forward: false, backward: false,
    left: false, right: false, fire: false
  };
  if (!me || !me.alive) return idle;

  let enemy = null;
  for (const t of state.tanks) {
    if (t.id !== me.id && t.alive) {
      enemy = t;
      break;
    }
  }

  function clamp(x, a, b) { return Math.max(a, Math.min(b, x)); }
  function angleDiff(a, b) {
    let d = (a - b) % PI2;
    if (d > Math.PI) d -= PI2;
    if (d < -Math.PI) d += PI2;
    return d;
  }
  function dist2(x, y, a, b) {
    const dx = x - a, dy = y - b;
    return dx * dx + dy * dy;
  }

  // Conservative swept point versus an expanded rectangle.
  function entry(x, y, dx, dy, w, radius, limit) {
    const loX = w.x - radius, hiX = w.x + w.w + radius;
    const loY = w.y - radius, hiY = w.y + w.h + radius;
    let tx0 = -Infinity, tx1 = Infinity;
    let ty0 = -Infinity, ty1 = Infinity;
    if (Math.abs(dx) < 1e-10) {
      if (x < loX || x > hiX) return null;
    } else {
      tx0 = (loX - x) / dx;
      tx1 = (hiX - x) / dx;
      if (tx0 > tx1) { const z = tx0; tx0 = tx1; tx1 = z; }
    }
    if (Math.abs(dy) < 1e-10) {
      if (y < loY || y > hiY) return null;
    } else {
      ty0 = (loY - y) / dy;
      ty1 = (hiY - y) / dy;
      if (ty0 > ty1) { const z = ty0; ty0 = ty1; ty1 = z; }
    }
    const near = Math.max(tx0, ty0), far = Math.min(tx1, ty1);
    if (far < Math.max(near, 0) || near > limit || near < -0.00001) return null;
    return [Math.max(0, near), tx0 > ty0 ? 0 : 1];
  }

  function clear(x, y, a, b, radius, skip) {
    const dx = a - x, dy = b - y;
    for (let i = 0; i < walls.length; i++) {
      if (i === skip) continue;
      const z = entry(x, y, dx, dy, walls[i], radius, 1);
      if (z && z[0] < 0.99999) return false;
    }
    return true;
  }

  function moveTank(p) {
    p.x += p.vx;
    p.y += p.vy;
    for (let pass = 0; pass < 2; pass++) {
      for (let i = 0; i < walls.length; i++) {
        const w = walls[i];
        if (p.x < w.x - R || p.x > w.x + w.w + R ||
            p.y < w.y - R || p.y > w.y + w.h + R) continue;
        const qx = clamp(p.x, w.x, w.x + w.w);
        const qy = clamp(p.y, w.y, w.y + w.h);
        let dx = p.x - qx, dy = p.y - qy;
        const dd = dx * dx + dy * dy;
        if (dd >= R * R) continue;
        if (dd > 1e-10) {
          const d = Math.sqrt(dd);
          dx /= d; dy /= d;
          p.x += dx * (R - d + 0.001);
          p.y += dy * (R - d + 0.001);
        } else {
          const sides = [
            Math.abs(p.x - w.x), Math.abs(p.x - w.x - w.w),
            Math.abs(p.y - w.y), Math.abs(p.y - w.y - w.h)
          ];
          let k = 0;
          for (let j = 1; j < 4; j++) if (sides[j] < sides[k]) k = j;
          dx = k === 0 ? -1 : k === 1 ? 1 : 0;
          dy = k === 2 ? -1 : k === 3 ? 1 : 0;
          if (k === 0) p.x = w.x - R - 0.001;
          if (k === 1) p.x = w.x + w.w + R + 0.001;
          if (k === 2) p.y = w.y - R - 0.001;
          if (k === 3) p.y = w.y + w.h + R + 0.001;
        }
        const vn = p.vx * dx + p.vy * dy;
        if (vn < 0) {
          p.vx -= 1.2 * vn * dx;
          p.vy -= 1.2 * vn * dy;
        }
      }
    }
  }

  // Analytic wall events, sampled at physical-frame boundaries.
  function trace(x, y, vx, vy, frames) {
    const xs = new Float64Array(frames + 1);
    const ys = new Float64Array(frames + 1);
    xs[0] = x; ys[0] = y;
    let now = 0, sample = 1, events = 0;
    while (now < frames && events++ < 100) {
      let dt = frames - now, axis = -1;
      for (let i = 0; i < walls.length; i++) {
        const z = entry(x, y, vx, vy, walls[i], 2.5, dt);
        if (z && z[0] <= dt) {
          dt = z[0];
          axis = z[1];
        }
      }
      const end = now + dt;
      while (sample <= frames && sample <= end + 1e-8) {
        xs[sample] = x + vx * (sample - now);
        ys[sample] = y + vy * (sample - now);
        sample++;
      }
      x += vx * dt; y += vy * dt; now = end;
      if (axis < 0) break;
      if (axis === 0) vx = -vx;
      else vy = -vy;
      x += vx * 0.0001;
      y += vy * 0.0001;
      now += 0.0001;
    }
    while (sample <= frames) {
      xs[sample] = x; ys[sample] = y; sample++;
    }
    return { x: xs, y: ys, vx, vy };
  }

  let mem = ai._memory;
  if (!mem || mem.round !== state.round || state.frame < mem.frame) {
    mem = ai._memory = {
      round: state.round, frame: state.frame,
      enemy: null, evx: 0, evy: 0,
      bullets: [], lastFire: -100,
      nodes: [], adjacency: []
    };
    const cols = Math.round(W / C), rows = Math.round(H / C);
    mem.cols = cols;
    mem.rows = rows;
    for (let y = 0; y < rows; y++) {
      for (let x = 0; x < cols; x++) {
        mem.nodes.push({ x: (x + 0.5) * C, y: (y + 0.5) * C });
        mem.adjacency.push([]);
      }
    }
    for (let i = 0; i < mem.nodes.length; i++) {
      const n = mem.nodes[i];
      const col = i % cols, row = (i / cols) | 0;
      const adjacent = [];
      if (col + 1 < cols) adjacent.push(i + 1);
      if (row + 1 < rows) adjacent.push(i + cols);
      for (const j of adjacent) {
        const q = mem.nodes[j];
        if (clear(n.x, n.y, q.x, q.y, R + 2, -1)) {
          mem.adjacency[i].push(j);
          mem.adjacency[j].push(i);
        }
      }
    }
  }

  const elapsed = Math.max(1, state.frame - mem.frame);
  if (enemy && mem.enemy && elapsed <= 12) {
    const vx = clamp((enemy.x - mem.enemy.x) / elapsed, -VMAX, VMAX);
    const vy = clamp((enemy.y - mem.enemy.y) / elapsed, -VMAX, VMAX);
    mem.evx = 0.75 * vx + 0.25 * mem.evx;
    mem.evy = 0.75 * vy + 0.25 * mem.evy;
  } else {
    mem.evx = 0; mem.evy = 0;
  }

  const horizon = 140;
  const ex = new Float64Array(horizon + 1);
  const ey = new Float64Array(horizon + 1);
  if (enemy) {
    const p = { x: enemy.x, y: enemy.y, vx: mem.evx, vy: mem.evy };
    ex[0] = p.x; ey[0] = p.y;
    for (let t = 1; t <= horizon; t++) {
      if (t > 20) { p.vx *= 0.965; p.vy *= 0.965; }
      moveTank(p);
      ex[t] = p.x; ey[t] = p.y;
    }
  }

  const predictedBullets = [];
  const nextBulletMemory = [];
  const used = new Set();
  for (const b of state.bullets) {
    let age = b.owner === me.id &&
      dist2(b.x, b.y, me.x, me.y) < 2500 ? 4 : 40;
    let match = -1, best = 100;
    for (let j = 0; j < mem.bullets.length; j++) {
      if (used.has(j)) continue;
      const old = mem.bullets[j];
      if (old.owner !== b.owner) continue;
      const d = dist2(b.x, b.y, old.x, old.y);
      if (d < best) { best = d; match = j; }
    }
    if (match >= 0) {
      used.add(match);
      age = mem.bullets[match].age + elapsed;
    }
    const path = trace(b.x, b.y, b.vx, b.vy, 48);
    predictedBullets.push({ path, age, own: b.owner === me.id });
    nextBulletMemory.push({
      owner: b.owner, x: path.x[STEP], y: path.y[STEP], age
    });
  }

  let waypoint = { x: me.x, y: me.y };
  let direct = false;
  let distance = 9999;
  if (enemy) {
    distance = Math.hypot(enemy.x - me.x, enemy.y - me.y);
    direct = clear(me.x, me.y, enemy.x, enemy.y, R + 2, -1);
    const nodeId = (x, y) =>
      clamp((y / C) | 0, 0, mem.rows - 1) * mem.cols +
      clamp((x / C) | 0, 0, mem.cols - 1);
    const start = nodeId(me.x, me.y), goal = nodeId(enemy.x, enemy.y);
    const ds = new Int16Array(mem.nodes.length);
    ds.fill(-1);
    const queue = [goal];
    ds[goal] = 0;
    for (let head = 0; head < queue.length; head++) {
      const n = queue[head];
      for (const j of mem.adjacency[n]) {
        if (ds[j] < 0) { ds[j] = ds[n] + 1; queue.push(j); }
      }
    }
    const route = [];
    let u = start;
    for (let k = 0; k < 60 && u !== goal; k++) {
      let v = -1;
      for (const j of mem.adjacency[u]) {
        if (ds[j] >= 0 && (v < 0 || ds[j] < ds[v])) v = j;
      }
      if (v < 0 || ds[v] >= ds[u]) break;
      route.push(mem.nodes[v]);
      u = v;
    }
    waypoint = mem.nodes[start];
    for (const n of route) {
      if (!clear(me.x, me.y, n.x, n.y, R + 2, -1)) break;
      waypoint = n;
    }
    if (direct) {
      const dx = enemy.x - me.x, dy = enemy.y - me.y;
      const d = Math.max(1, distance);
      const preferred = 145;
      waypoint = {
        x: enemy.x - dx / d * preferred,
        y: enemy.y - dy / d * preferred
      };
      if (distance < 95) {
        waypoint.x = me.x - dx / d * 65;
        waypoint.y = me.y - dy / d * 65;
      }
    }
  }

  function compensatedAngle(dx, dy) {
    const a = Math.atan2(dy, dx);
    const lateral = (-Math.sin(a) * (me.vx || 0) +
                      Math.cos(a) * (me.vy || 0)) * 0.35;
    return a - Math.asin(clamp(lateral / BS, -0.9, 0.9));
  }

  const shots = [];
  function addShot(tx, ty, length, bounce, wallIndex, bx, by) {
    if (length > BS * 130 || length < 1) return;
    const a = compensatedAngle(tx - me.x, ty - me.y);
    const rank = length / BS +
      Math.abs(angleDiff(a, me.angle)) * 12 + (bounce ? 8 : 0);
    shots.push({ a, rank, bounce, wallIndex, bx, by });
  }

  if (enemy) {
    const t0 = clamp(Math.round(distance / BS), 1, horizon);
    for (const offset of [-10, 0, 10]) {
      const t = clamp(t0 + offset, 1, horizon);
      if (clear(me.x, me.y, ex[t], ey[t], 2.6, -1)) {
        addShot(ex[t], ey[t], Math.hypot(ex[t] - me.x, ey[t] - me.y), false);
      }
    }

    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      for (let side = 0; side < 4; side++) {
        const vertical = side < 2;
        const plane = side === 0 ? w.x - 2.5 :
          side === 1 ? w.x + w.w + 2.5 :
          side === 2 ? w.y - 2.5 : w.y + w.h + 2.5;
        const ownCoord = vertical ? me.x : me.y;
        if ((side === 0 || side === 2) ? ownCoord >= plane : ownCoord <= plane) continue;
        let t = t0, tx = 0, ty = 0, length = 0;
        for (let it = 0; it < 2; it++) {
          tx = vertical ? 2 * plane - ex[t] : ex[t];
          ty = vertical ? ey[t] : 2 * plane - ey[t];
          length = Math.hypot(tx - me.x, ty - me.y);
          t = clamp(Math.round(length / BS), 1, horizon);
        }
        if (length > BS * 125) continue;
        const targetCoord = vertical ? ex[t] : ey[t];
        if ((side === 0 || side === 2) ? targetCoord >= plane : targetCoord <= plane) continue;
        tx = vertical ? 2 * plane - ex[t] : ex[t];
        ty = vertical ? ey[t] : 2 * plane - ey[t];
        const denominator = (vertical ? tx - me.x : ty - me.y);
        if (Math.abs(denominator) < 1e-8) continue;
        const f = (plane - ownCoord) / denominator;
        if (f <= 0 || f >= 1) continue;
        const bx = me.x + (tx - me.x) * f;
        const by = me.y + (ty - me.y) * f;
        if (vertical ? (by < w.y || by > w.y + w.h) :
                       (bx < w.x || bx > w.x + w.w)) continue;
        if (!clear(me.x, me.y, bx, by, 2.6, i) ||
            !clear(bx, by, ex[t], ey[t], 2.6, i)) continue;
        addShot(tx, ty, length, true, i, bx, by);
      }
    }
  }

  function firingPath(a, vx, vy, x, y) {
    const ca = Math.cos(a), sa = Math.sin(a);
    let muzzle = 12;
    while (muzzle >= 3 &&
           !clear(x, y, x + ca * muzzle, y + sa * muzzle, 2.6, -1)) muzzle -= 1;
    if (muzzle < 8) return null;
    return trace(x + ca * muzzle, y + sa * muzzle,
      BS * ca + 0.35 * vx, BS * sa + 0.35 * vy, horizon);
  }

  let aim = Math.atan2(waypoint.y - me.y, waypoint.x - me.x);
  let canAim = false, bestShotScore = Infinity;
  shots.sort((a, b) => a.rank - b.rank);
  for (let i = 0; i < Math.min(8, shots.length); i++) {
    const s = shots[i];
    const p = firingPath(s.a, me.vx || 0, me.vy || 0, me.x, me.y);
    if (!p) continue;
    let closest = Infinity, hitTime = 140;
    for (let t = 1; t <= horizon; t++) {
      const d = dist2(p.x[t], p.y[t], ex[t], ey[t]);
      if (d < closest) { closest = d; hitTime = t; }
    }
    if (closest > 23 * 23) continue;
    const score = Math.sqrt(closest) * 2 + hitTime * 0.22 +
      Math.abs(angleDiff(s.a, me.angle)) * 9 + (s.bounce ? 3 : 0);
    if (score < bestShotScore) {
      bestShotScore = score;
      aim = s.a;
      canAim = true;
    }
  }

  const N = 40;
  let bestAction = null, bestValue = -Infinity, bestTrajectory = null;
  const goalAngle = Math.atan2(waypoint.y - me.y, waypoint.x - me.x);
  const initialGoalDistance = Math.hypot(waypoint.x - me.x, waypoint.y - me.y);

  for (let throttle = -1; throttle <= 1; throttle++) {
    for (let steer = -1; steer <= 1; steer++) {
      const p = {
        x: me.x, y: me.y,
        vx: me.vx || 0, vy: me.vy || 0, a: me.angle
      };
      const px = new Float64Array(N + 1);
      const py = new Float64Array(N + 1);
      px[0] = p.x; py[0] = p.y;
      let risk = 0, angle4 = p.a, pos4x = p.x, pos4y = p.y;
      for (let t = 1; t <= N; t++) {
        let turn = steer;
        let thrust = throttle;
        if (t > STEP) {
          let desired;
          if (canAim && (direct || initialGoalDistance < 25)) {
            desired = aim;
          } else {
            desired = Math.atan2(waypoint.y - p.y, waypoint.x - p.x);
            if (throttle < 0) desired += Math.PI;
          }
          const da = angleDiff(desired, p.a);
          turn = Math.abs(da) < TURN * 0.55 ? 0 : Math.sign(da);
          if (t > 16 && initialGoalDistance < 20) thrust = 0;
        }
        p.a += turn * TURN;
        p.vx = (p.vx + Math.cos(p.a) * ACC * thrust) * FRIC;
        p.vy = (p.vy + Math.sin(p.a) * ACC * thrust) * FRIC;
        const speed = Math.hypot(p.vx, p.vy);
        if (speed > VMAX) { p.vx *= VMAX / speed; p.vy *= VMAX / speed; }
        moveTank(p);
        px[t] = p.x; py[t] = p.y;
        if (t === STEP) {
          angle4 = p.a; pos4x = p.x; pos4y = p.y;
        }

        for (const b of predictedBullets) {
          if (b.own && b.age + t <= (E.selfSafe || 20)) continue;
          const rx0 = px[t - 1] - b.path.x[t - 1];
          const ry0 = py[t - 1] - b.path.y[t - 1];
          const rx1 = p.x - b.path.x[t], ry1 = p.y - b.path.y[t];
          const dx = rx1 - rx0, dy = ry1 - ry0;
          const f = clamp(-(rx0 * dx + ry0 * dy) /
            (dx * dx + dy * dy + 1e-8), 0, 1);
          const d = Math.hypot(rx0 + f * dx, ry0 + f * dy);
          const urgency = t <= 12 ? 1.5 : t <= 24 ? 1 : 0.65;
          if (d < 13) risk += (180 + (13 - d) * 25) * urgency;
          else if (d < 30) risk += (30 - d) * (30 - d) * 0.055 * urgency;
        }
      }
      const progress = initialGoalDistance -
        Math.hypot(waypoint.x - p.x, waypoint.y - p.y);
      let value = progress * 0.34 - risk;
      if (canAim) {
        value -= Math.abs(angleDiff(aim, angle4)) * (direct ? 14 : 7);
      } else {
        const intended = throttle < 0 ? goalAngle + Math.PI : goalAngle;
        value -= Math.abs(angleDiff(intended, angle4)) * 4;
      }
      value += Math.hypot(pos4x - me.x, pos4y - me.y) * 0.04;
      if (direct && distance < 95) {
        value += (Math.hypot(p.x - enemy.x, p.y - enemy.y) - distance) * 0.2;
      }
      if (throttle === 0) value -= initialGoalDistance > 35 ? 0.9 : 0;
      if (steer === 0) value += 0.12;
      if (value > bestValue) {
        bestValue = value;
        bestAction = { throttle, steer };
        bestTrajectory = { x: px, y: py };
      }
    }
  }

  const action = {
    forward: bestAction.throttle > 0,
    backward: bestAction.throttle < 0,
    left: bestAction.steer < 0,
    right: bestAction.steer > 0,
    fire: false
  };

  if (enemy && (me.bullets || 0) < (E.bmax || 5) &&
      state.frame - mem.lastFire >= (E.fcool || 10)) {
    const a = me.angle + bestAction.steer * TURN;
    const vx = ((me.vx || 0) + Math.cos(a) * ACC * bestAction.throttle) * FRIC;
    const vy = ((me.vy || 0) + Math.sin(a) * ACC * bestAction.throttle) * FRIC;
    const p = firingPath(a, vx, vy, me.x, me.y);
    if (p) {
      let hit = Infinity, hitTime = 0, unsafe = false;
      for (let t = 1; t <= horizon; t++) {
        const d = dist2(p.x[t], p.y[t], ex[t], ey[t]);
        if (d < hit) { hit = d; hitTime = t; }
        if (t > (E.selfSafe || 20)) {
          if (t <= N) {
            if (dist2(p.x[t], p.y[t], bestTrajectory.x[t], bestTrajectory.y[t]) < 19 * 19) {
              unsafe = true;
            }
          } else if (t < 85 &&
              dist2(p.x[t], p.y[t], bestTrajectory.x[N], bestTrajectory.y[N]) < 23 * 23) {
            unsafe = true;
          }
        }
      }
      const tolerance = hitTime < 28 ? 13 : hitTime < 65 ? 15 : 17;
      if (!unsafe && hit < tolerance * tolerance) {
        action.fire = true;
        mem.lastFire = state.frame;
      }
    }
  }

  mem.frame = state.frame;
  mem.enemy = enemy ? { x: enemy.x, y: enemy.y } : null;
  mem.bullets = nextBulletMemory;
  return action;
}
