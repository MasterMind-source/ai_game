function ai(state) {
  const E = state.env, A = state.arena, me = state.you;
  const R = E.tankR || 9, BR = 2.5, DT = E.aiEvery || 4;
  const TURN = E.turn || 0.055, SPEED = E.bspd || 3.4;
  const ACC = E.acc || 0.22, FRIC = E.fric || 0.9;
  const VMAX = E.vmax || 2.4, SAFE = E.selfSafe || 20;
  const TAU = Math.PI * 2;
  const norm = a => {
    a %= TAU;
    return a > Math.PI ? a - TAU : a < -Math.PI ? a + TAU : a;
  };
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const empty = { forward: false, backward: false, left: false, right: false, fire: false };
  if (!me || !me.alive) return empty;

  let M = ai.memory;
  if (!M || M.round !== state.round || M.width !== A.width || state.frame < M.frame) {
    const cell = A.cell || E.cell || 40;
    const nx = Math.ceil(A.width / cell), ny = Math.ceil(A.height / cell);
    const makeBins = radius => {
      const bins = Array.from({ length: nx * ny }, () => []);
      for (const w of A.walls) {
        const q = [w.x - radius, w.y - radius, w.x + w.w + radius, w.y + w.h + radius];
        const x0 = clamp(Math.floor(q[0] / cell), 0, nx - 1);
        const x1 = clamp(Math.floor(q[2] / cell), 0, nx - 1);
        const y0 = clamp(Math.floor(q[1] / cell), 0, ny - 1);
        const y1 = clamp(Math.floor(q[3] / cell), 0, ny - 1);
        for (let y = y0; y <= y1; y++)
          for (let x = x0; x <= x1; x++) bins[y * nx + x].push(q);
      }
      return bins;
    };
    M = ai.memory = {
      round: state.round, width: A.width, frame: state.frame,
      cell, nx, ny, tankBins: makeBins(R), bulletBins: makeBins(BR),
      graph: null, tracks: [], enemy: null, lastFire: -1000, seed: 1
    };
  }

  const C = M.cell, NX = M.nx, NY = M.ny;
  const index = (x, y) =>
    clamp(Math.floor(y / C), 0, NY - 1) * NX + clamp(Math.floor(x / C), 0, NX - 1);
  const wallsAt = (x, y, bins) => bins[index(x, y)];
  const blocked = (x, y, bins) => {
    if (x < 0 || y < 0 || x >= A.width || y >= A.height) return true;
    const ws = wallsAt(x, y, bins);
    for (let j = 0; j < ws.length; j++) {
      const w = ws[j];
      if (x > w[0] && x < w[2] && y > w[1] && y < w[3]) return true;
    }
    return false;
  };
  const clearLine = (x, y, xx, yy, bins) => {
    const dx = xx - x, dy = yy - y;
    const n = Math.max(1, Math.ceil(Math.hypot(dx, dy) / 4));
    for (let k = 1; k <= n; k++)
      if (blocked(x + dx * k / n, y + dy * k / n, bins)) return false;
    return true;
  };

  // Axis-resolved expanded-AABB tank collision.
  const moveTank = p => {
    let x = p.x + p.vx, y = p.y;
    let ws = wallsAt(x, y, M.tankBins);
    for (let j = 0; j < ws.length; j++) {
      const w = ws[j];
      if (x > w[0] && x < w[2] && y > w[1] && y < w[3]) {
        x = p.vx > 0 ? w[0] : p.vx < 0 ? w[2] :
          (x - w[0] < w[2] - x ? w[0] : w[2]);
        p.vx *= -0.2;
      }
    }
    y += p.vy;
    ws = wallsAt(x, y, M.tankBins);
    for (let j = 0; j < ws.length; j++) {
      const w = ws[j];
      if (x > w[0] && x < w[2] && y > w[1] && y < w[3]) {
        y = p.vy > 0 ? w[1] : p.vy < 0 ? w[3] :
          (y - w[1] < w[3] - y ? w[1] : w[3]);
        p.vy *= -0.2;
      }
    }
    p.x = clamp(x, R + 2, A.width - R - 2);
    p.y = clamp(y, R + 2, A.height - R - 2);
  };

  // Three substeps, with simultaneous corner reflection when appropriate.
  const bulletStep = p => {
    for (let s = 0; s < 3; s++) {
      const ox = p.x, oy = p.y;
      let x = ox + p.vx / 3, y = oy + p.vy / 3;
      const ws = wallsAt(x, y, M.bulletBins);
      let rx = false, ry = false;
      for (let j = 0; j < ws.length; j++) {
        const w = ws[j];
        if (x > w[0] && x < w[2] && y > w[1] && y < w[3]) {
          let hx = ox <= w[0] || ox >= w[2];
          let hy = oy <= w[1] || oy >= w[3];
          if (!hx && !hy) {
            const px = Math.min(x - w[0], w[2] - x);
            const py = Math.min(y - w[1], w[3] - y);
            hx = px <= py;
            hy = !hx;
          }
          if (hx) {
            const face = ox <= w[0] ? w[0] : ox >= w[2] ? w[2] :
              (x - w[0] < w[2] - x ? w[0] : w[2]);
            x = 2 * face - x;
            rx = true;
          }
          if (hy) {
            const face = oy <= w[1] ? w[1] : oy >= w[3] ? w[3] :
              (y - w[1] < w[3] - y ? w[1] : w[3]);
            y = 2 * face - y;
            ry = true;
          }
        }
      }
      if (rx) p.vx = -p.vx;
      if (ry) p.vy = -p.vy;
      if (x < BR) { x = 2 * BR - x; p.vx = Math.abs(p.vx); }
      if (x > A.width - BR) { x = 2 * (A.width - BR) - x; p.vx = -Math.abs(p.vx); }
      if (y < BR) { y = 2 * BR - y; p.vy = Math.abs(p.vy); }
      if (y > A.height - BR) { y = 2 * (A.height - BR) - y; p.vy = -Math.abs(p.vy); }
      p.x = x; p.y = y;
    }
  };

  if (!M.graph) {
    M.graph = Array.from({ length: NX * NY }, () => []);
    for (let y = 0; y < NY; y++) {
      for (let x = 0; x < NX; x++) {
        const i = y * NX + x, cx = (x + 0.5) * C, cy = (y + 0.5) * C;
        if (x + 1 < NX && clearLine(cx, cy, cx + C, cy, M.tankBins)) {
          M.graph[i].push(i + 1); M.graph[i + 1].push(i);
        }
        if (y + 1 < NY && clearLine(cx, cy, cx, cy + C, M.tankBins)) {
          M.graph[i].push(i + NX); M.graph[i + NX].push(i);
        }
      }
    }
  }

  const enemy = state.tanks.find(t => t.alive && t.id !== me.id);
  let evx = 0, evy = 0;
  if (enemy && M.enemy && M.enemy.id === enemy.id) {
    const dt = state.frame - M.enemy.frame;
    if (dt > 0 && dt < 30) {
      evx = 0.8 * (enemy.x - M.enemy.x) / dt + 0.2 * M.enemy.vx;
      evy = 0.8 * (enemy.y - M.enemy.y) / dt + 0.2 * M.enemy.vy;
      const v = Math.hypot(evx, evy);
      if (v > VMAX) { evx *= VMAX / v; evy *= VMAX / v; }
    }
  }
  if (enemy) M.enemy = { id: enemy.id, x: enemy.x, y: enemy.y, vx: evx, vy: evy, frame: state.frame };

  const H = 44, SH = 150;
  const ep = new Float64Array((SH + 1) * 2);
  if (enemy) {
    const p = { x: enemy.x, y: enemy.y, vx: evx, vy: evy };
    for (let t = 0; t <= SH; t++) {
      ep[t * 2] = p.x; ep[t * 2 + 1] = p.y;
      moveTank(p);
      const decay = t < 16 ? 0.995 : 0.955;
      p.vx *= decay; p.vy *= decay;
    }
  }

  const elapsed = state.frame - M.frame;
  const predictions = [];
  for (const b of state.bullets) {
    let age = 1000, match = null, best = 36;
    for (const tr of M.tracks) {
      if (tr.owner !== b.owner || tr.used) continue;
      const ti = clamp(elapsed, 0, H);
      const dx = tr.path[ti * 2] - b.x, dy = tr.path[ti * 2 + 1] - b.y;
      const dd = dx * dx + dy * dy;
      if (dd < best) { best = dd; match = tr; }
    }
    if (match) { match.used = true; age = match.age + Math.max(0, elapsed); }
    else if (b.owner === me.id && state.frame - M.lastFire <= 16 &&
             Math.hypot(b.x - me.x, b.y - me.y) < 85) {
      age = Math.max(1, state.frame - M.lastFire);
    }
    const path = new Float64Array((H + 1) * 2);
    const p = { x: b.x, y: b.y, vx: b.vx, vy: b.vy };
    for (let t = 0; t <= H; t++) {
      path[2 * t] = p.x; path[2 * t + 1] = p.y;
      if (t < H) bulletStep(p);
    }
    predictions.push({ path, age, owner: b.owner, used: false });
  }
  M.tracks = predictions;
  M.frame = state.frame;

  const dist = new Int16Array(NX * NY);
  dist.fill(-1);
  const goal = enemy ? index(enemy.x, enemy.y) : index(A.width / 2, A.height / 2);
  const queue = new Int16Array(NX * NY);
  let head = 0, tail = 0;
  queue[tail++] = goal; dist[goal] = 0;
  while (head < tail) {
    const i = queue[head++];
    for (const j of M.graph[i]) if (dist[j] < 0) {
      dist[j] = dist[i] + 1; queue[tail++] = j;
    }
  }

  const waypoint = (x, y) => {
    const i = index(x, y);
    if (i === goal && enemy) return [enemy.x, enemy.y];
    let next = i;
    for (const j of M.graph[i])
      if (dist[j] >= 0 && (dist[next] < 0 || dist[j] < dist[next])) next = j;
    let wx = (next % NX + 0.5) * C, wy = (Math.floor(next / NX) + 0.5) * C;
    if (!clearLine(x, y, wx, wy, M.tankBins)) {
      wx = (i % NX + 0.5) * C; wy = (Math.floor(i / NX) + 0.5) * C;
    }
    return [wx, wy];
  };

  const wp = waypoint(me.x, me.y);
  const range = enemy ? Math.hypot(enemy.x - me.x, enemy.y - me.y) : 1000;
  const visible = !!enemy && range < 430 &&
    clearLine(me.x, me.y, enemy.x, enemy.y, M.bulletBins);
  let aim = me.angle;
  if (enemy) {
    const lead = clamp(Math.round(range / SPEED), 0, SH);
    aim = Math.atan2(ep[lead * 2 + 1] - me.y, ep[lead * 2] - me.x);
  }
  const navAngle = Math.atan2(wp[1] - me.y, wp[0] - me.x);
  const desired = visible ? aim : navAngle;
  const startPotential = dist[index(me.x, me.y)] * C;

  let winner = null;
  for (let drive = -1; drive <= 1; drive++) {
    for (let turn = -1; turn <= 1; turn++) {
      const p = { x: me.x, y: me.y, vx: me.vx || 0, vy: me.vy || 0, a: me.angle };
      const path = new Float64Array((H + 1) * 2);
      let risk = 0, collision = 0, nearest = 1000;
      path[0] = p.x; path[1] = p.y;
      for (let t = 1; t <= H; t++) {
        let tr = turn, dr = drive;
        if (t > 12) {
          const err = norm(desired - p.a);
          tr = Math.abs(err) > TURN * 0.6 ? Math.sign(err) : 0;
          if (!visible) {
            const backErr = norm(navAngle - p.a - Math.PI);
            if (Math.abs(backErr) + 0.25 < Math.abs(norm(navAngle - p.a))) {
              tr = Math.abs(backErr) > TURN ? Math.sign(backErr) : 0;
              dr = Math.abs(backErr) < 0.75 ? -1 : 0;
            } else {
              dr = Math.abs(norm(navAngle - p.a)) < 0.85 ? 1 : 0;
            }
          } else dr = range > 135 && Math.abs(err) < 0.6 ? 1 : 0;
        }
        p.a += tr * TURN;
        p.vx = (p.vx + Math.cos(p.a) * ACC * dr) * FRIC;
        p.vy = (p.vy + Math.sin(p.a) * ACC * dr) * FRIC;
        const speed = Math.hypot(p.vx, p.vy);
        if (speed > VMAX) { p.vx *= VMAX / speed; p.vy *= VMAX / speed; }
        const ox = p.x, oy = p.y, before = Math.hypot(p.vx, p.vy);
        moveTank(p);
        if (before > 0.5 && Math.hypot(p.x - ox, p.y - oy) < before * 0.45) collision++;
        path[t * 2] = p.x; path[t * 2 + 1] = p.y;
        for (const b of predictions) {
          if (b.owner === me.id && b.age + t <= SAFE) continue;
          const bx = b.path[t * 2], by = b.path[t * 2 + 1];
          const dx = p.x - bx, dy = p.y - by;
          const dd = dx * dx + dy * dy;
          if (dd < nearest) nearest = dd;
          if (dd < 14 * 14) risk += 2500 * (1.15 - t / (H * 2));
          else if (dd < 27 * 27) risk += (27 - Math.sqrt(dd)) * (1.3 - t / (H * 1.5));
        }
      }
      const i = index(p.x, p.y), endWp = waypoint(p.x, p.y);
      const potential = (dist[i] < 0 ? 10000 : dist[i] * C) +
        Math.hypot(p.x - endWp[0], p.y - endWp[1]);
      let score = -risk - collision * 0.8;
      score += (startPotential - potential) * (visible ? 0.045 : 0.22);
      score -= Math.abs(norm(desired - (me.angle + turn * TURN * 4))) * (visible ? 7 : 2);
      if (visible) {
        const finalRange = Math.hypot(p.x - enemy.x, p.y - enemy.y);
        score -= Math.abs(finalRange - 125) * 0.018;
      }
      score += Math.min(6, Math.sqrt(nearest) * 0.025);
      if (!winner || score > winner.score) winner = { score, drive, turn, path, risk };
    }
  }

  let fire = false;
  if (enemy && me.bullets < (E.bmax || 5) &&
      state.frame - M.lastFire >= (E.fcool || 10) &&
      winner.risk < 1500) {
    const a = me.angle + winner.turn * TURN;
    const fx = Math.cos(a), fy = Math.sin(a);
    let muzzle = 12;
    while (muzzle > 0 && !clearLine(me.x, me.y, me.x + fx * muzzle, me.y + fy * muzzle, M.bulletBins))
      muzzle -= 1;
    const vx = ((me.vx || 0) + fx * ACC * winner.drive) * FRIC;
    const vy = ((me.vy || 0) + fy * ACC * winner.drive) * FRIC;
    const shot = {
      x: me.x + fx * muzzle, y: me.y + fy * muzzle,
      vx: fx * SPEED + vx * 0.35, vy: fy * SPEED + vy * 0.35
    };
    let hitTime = -1, selfDanger = false, hitQuality = 1e9;
    for (let t = 1; t <= SH; t++) {
      bulletStep(shot);
      const dx = shot.x - ep[t * 2], dy = shot.y - ep[t * 2 + 1];
      const d = Math.hypot(dx, dy);
      if (d < hitQuality) hitQuality = d;
      if (hitTime < 0 && d < (t < 35 ? 11.5 : 10)) hitTime = t;
      if (t > SAFE) {
        const k = Math.min(t, H);
        const sx = winner.path[k * 2], sy = winner.path[k * 2 + 1];
        if (Math.hypot(shot.x - sx, shot.y - sy) < (t <= H ? 17 : 20)) {
          if (hitTime < 0 || t <= hitTime + 2) selfDanger = true;
        }
      }
      if (hitTime > 0 && t > hitTime + 3) break;
    }
    fire = hitTime > 0 && !selfDanger;
    if (fire) M.lastFire = state.frame;
  }

  return {
    forward: winner.drive === 1,
    backward: winner.drive === -1,
    left: winner.turn === -1,
    right: winner.turn === 1,
    fire
  };
}
