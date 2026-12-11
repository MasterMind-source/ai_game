function ai(state) {
  const me = state.you;
  const E = state.env;
  const PI = Math.PI;
  const TAU = PI * 2;
  const H = 150;
  const PH = 36;
  const R = E.tankR || 9;
  const BS = E.bspd || 3.4;
  const TURN = E.turn || 0.055;
  const ACC = E.acc || 0.22;
  const FRIC = E.fric || 0.9;
  const VMAX = E.vmax || 2.4;
  const SAFE = E.selfSafe || 20;
  const empty = {
    forward: false, backward: false,
    left: false, right: false, fire: false
  };
  if (!me || !me.alive) return empty;

  function wrap(a) {
    a %= TAU;
    return a > PI ? a - TAU : a < -PI ? a + TAU : a;
  }
  function clamp(x, a, b) {
    return x < a ? a : x > b ? b : x;
  }

  let m = ai._memory;
  if (!m || m.round !== state.round) {
    const cell = state.arena.cell || 40;
    const nx = Math.ceil(state.arena.width / cell);
    const ny = Math.ceil(state.arena.height / cell);
    const walls = state.arena.walls;
    m = {
      round: state.round, cell, nx, ny, walls,
      bulletRects: [], tankRects: [],
      buckets: Array.from({ length: nx * ny }, () => []),
      links: null, tracks: [], lastFrame: state.frame,
      enemy: null, lastFire: -1000
    };
    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      m.bulletRects.push({
        l: w.x - 2.5, r: w.x + w.w + 2.5,
        t: w.y - 2.5, b: w.y + w.h + 2.5
      });
      m.tankRects.push({
        l: w.x - R, r: w.x + w.w + R,
        t: w.y - R, b: w.y + w.h + R
      });
      const x0 = clamp(Math.floor((w.x - R - 5) / cell), 0, nx - 1);
      const x1 = clamp(Math.floor((w.x + w.w + R + 5) / cell), 0, nx - 1);
      const y0 = clamp(Math.floor((w.y - R - 5) / cell), 0, ny - 1);
      const y1 = clamp(Math.floor((w.y + w.h + R + 5) / cell), 0, ny - 1);
      for (let y = y0; y <= y1; y++) {
        for (let x = x0; x <= x1; x++) {
          m.buckets[y * nx + x].push(i);
        }
      }
    }
    ai._memory = m;
  }

  function cellAt(x, y) {
    const cx = clamp(Math.floor(x / m.cell), 0, m.nx - 1);
    const cy = clamp(Math.floor(y / m.cell), 0, m.ny - 1);
    return cy * m.nx + cx;
  }
  function center(i) {
    return {
      x: (i % m.nx + 0.5) * m.cell,
      y: (Math.floor(i / m.nx) + 0.5) * m.cell
    };
  }

  // Swept point against radius-expanded wall rectangles.
  function cast(x, y, dx, dy, tank) {
    const rects = tank ? m.tankRects : m.bulletRects;
    const local = Math.abs(dx) <= 5 && Math.abs(dy) <= 5;
    const list = local ? m.buckets[cellAt(x, y)] : null;
    const n = local ? list.length : rects.length;
    let best = 1.0000001, bx = 0, by = 0, wi = -1;

    for (let k = 0; k < n; k++) {
      const i = local ? list[k] : k;
      const r = rects[i];
      let tx0 = -Infinity, tx1 = Infinity;
      let ty0 = -Infinity, ty1 = Infinity;
      let nx = 0, ny = 0;

      if (Math.abs(dx) < 1e-10) {
        if (x <= r.l || x >= r.r) continue;
      } else if (dx > 0) {
        tx0 = (r.l - x) / dx;
        tx1 = (r.r - x) / dx;
        nx = -1;
      } else {
        tx0 = (r.r - x) / dx;
        tx1 = (r.l - x) / dx;
        nx = 1;
      }

      if (Math.abs(dy) < 1e-10) {
        if (y <= r.t || y >= r.b) continue;
      } else if (dy > 0) {
        ty0 = (r.t - y) / dy;
        ty1 = (r.b - y) / dy;
        ny = -1;
      } else {
        ty0 = (r.b - y) / dy;
        ty1 = (r.t - y) / dy;
        ny = 1;
      }

      const enter = Math.max(tx0, ty0);
      const exit = Math.min(tx1, ty1);
      if (enter < -1e-7 || enter > exit + 1e-9 ||
          exit < 0 || enter > 1 || enter >= best) continue;

      best = Math.max(0, enter);
      wi = i;
      if (Math.abs(tx0 - ty0) < 1e-8) {
        bx = nx; by = ny;
      } else if (tx0 > ty0) {
        bx = nx; by = 0;
      } else {
        bx = 0; by = ny;
      }
    }
    return wi < 0 ? null : { t: best, nx: bx, ny: by, wall: wi };
  }

  function clear(x, y, xx, yy, tank) {
    const h = cast(x, y, xx - x, yy - y, tank);
    return !h || h.t > 0.9999;
  }

  function bulletStep(b) {
    let remain = 1;
    for (let j = 0; j < 4 && remain > 1e-7; j++) {
      const dx = b.vx * remain;
      const dy = b.vy * remain;
      const h = cast(b.x, b.y, dx, dy, false);
      if (!h) {
        b.x += dx; b.y += dy;
        break;
      }
      b.x += dx * h.t + h.nx * 0.002;
      b.y += dy * h.t + h.ny * 0.002;
      if (h.nx) b.vx = -b.vx;
      if (h.ny) b.vy = -b.vy;
      b.bounces = (b.bounces || 0) + 1;
      remain *= 1 - h.t;
    }
  }

  function tankStep(p, throttle, turn) {
    p.a = wrap(p.a + turn * TURN);
    p.vx = (p.vx + Math.cos(p.a) * ACC * throttle) * FRIC;
    p.vy = (p.vy + Math.sin(p.a) * ACC * throttle) * FRIC;
    const speed = Math.hypot(p.vx, p.vy);
    if (speed > VMAX) {
      p.vx *= VMAX / speed;
      p.vy *= VMAX / speed;
    }
    const ox = p.x, oy = p.y;
    p.x += p.vx; p.y += p.vy;
    const nearby = m.buckets[cellAt(p.x, p.y)];
    let bumps = 0;
    for (let j = 0; j < nearby.length; j++) {
      const w = m.tankRects[nearby[j]];
      if (p.x <= w.l || p.x >= w.r || p.y <= w.t || p.y >= w.b) continue;
      bumps++;
      if (ox <= w.l) {
        p.x = w.l - 0.001; p.vx = -Math.abs(p.vx) * 0.2;
      } else if (ox >= w.r) {
        p.x = w.r + 0.001; p.vx = Math.abs(p.vx) * 0.2;
      } else if (oy <= w.t) {
        p.y = w.t - 0.001; p.vy = -Math.abs(p.vy) * 0.2;
      } else if (oy >= w.b) {
        p.y = w.b + 0.001; p.vy = Math.abs(p.vy) * 0.2;
      } else {
        const dl = p.x - w.l, dr = w.r - p.x;
        const dt = p.y - w.t, db = w.b - p.y;
        const v = Math.min(dl, dr, dt, db);
        if (v === dl) {
          p.x = w.l - 0.001; p.vx = -Math.abs(p.vx) * 0.2;
        } else if (v === dr) {
          p.x = w.r + 0.001; p.vx = Math.abs(p.vx) * 0.2;
        } else if (v === dt) {
          p.y = w.t - 0.001; p.vy = -Math.abs(p.vy) * 0.2;
        } else {
          p.y = w.b + 0.001; p.vy = Math.abs(p.vy) * 0.2;
        }
      }
    }
    return bumps;
  }

  function newTank() {
    return {
      x: me.x, y: me.y, a: me.angle,
      vx: me.vx || 0, vy: me.vy || 0
    };
  }

  if (!m.links) {
    m.links = Array.from({ length: m.nx * m.ny }, () => []);
    for (let i = 0; i < m.links.length; i++) {
      const p = center(i);
      const x = i % m.nx, y = Math.floor(i / m.nx);
      if (x + 1 < m.nx) {
        const q = center(i + 1);
        if (clear(p.x, p.y, q.x, q.y, true)) {
          m.links[i].push(i + 1);
          m.links[i + 1].push(i);
        }
      }
      if (y + 1 < m.ny) {
        const q = center(i + m.nx);
        if (clear(p.x, p.y, q.x, q.y, true)) {
          m.links[i].push(i + m.nx);
          m.links[i + m.nx].push(i);
        }
      }
    }
  }

  const enemy = state.tanks.find(t => t.id !== me.id && !t.isYou && t.alive);
  const dt = Math.max(1, state.frame - m.lastFrame);
  let evx = 0, evy = 0;

  if (enemy && m.enemy && m.enemy.id === enemy.id) {
    const ed = Math.max(1, state.frame - m.enemy.frame);
    const rawx = (enemy.x - m.enemy.x) / ed;
    const rawy = (enemy.y - m.enemy.y) / ed;
    evx = rawx * 0.8 + m.enemy.vx * 0.2;
    evy = rawy * 0.8 + m.enemy.vy * 0.2;
    const speed = Math.hypot(evx, evy);
    if (speed > VMAX) {
      evx *= VMAX / speed;
      evy *= VMAX / speed;
    }
  }
  if (enemy) {
    m.enemy = {
      id: enemy.id, x: enemy.x, y: enemy.y,
      vx: evx, vy: evy, frame: state.frame
    };
  }

  // Enemy extrapolation respects walls and becomes conservative at long horizons.
  const ex = new Float32Array(H + 1);
  const ey = new Float32Array(H + 1);
  if (enemy) {
    ex[0] = enemy.x; ey[0] = enemy.y;
    let x = enemy.x, y = enemy.y, vx = evx, vy = evy;
    for (let t = 1; t <= H; t++) {
      if (t > 28) { vx *= 0.94; vy *= 0.94; }
      const h = cast(x, y, vx, vy, true);
      if (h) {
        x += vx * Math.max(0, h.t - 0.001);
        y += vy * Math.max(0, h.t - 0.001);
        if (h.nx) vx = 0;
        if (h.ny) vy = 0;
      } else {
        x += vx; y += vy;
      }
      ex[t] = x; ey[t] = y;
    }
  }

  // Associate observed bullets with last decision's predictions to recover age.
  const tracks = [];
  const used = new Set();
  for (const observed of state.bullets) {
    let match = -1, best = 25;
    for (let j = 0; j < m.tracks.length; j++) {
      const old = m.tracks[j];
      if (used.has(j) || old.owner !== observed.owner || dt > H) continue;
      const dx = old.x[dt] - observed.x;
      const dy = old.y[dt] - observed.y;
      const d = dx * dx + dy * dy;
      if (d < best) { best = d; match = j; }
    }
    let age = SAFE + 1;
    if (match >= 0) {
      age = m.tracks[match].age + dt;
      used.add(match);
    } else if (observed.owner === me.id) {
      const d = Math.hypot(observed.x - me.x, observed.y - me.y);
      if (d < 75) age = Math.max(0, Math.round((d - 12) / BS));
    }
    const tr = {
      owner: observed.owner, age,
      x: new Float32Array(H + 1),
      y: new Float32Array(H + 1)
    };
    const b = {
      x: observed.x, y: observed.y,
      vx: observed.vx, vy: observed.vy, bounces: 0
    };
    tr.x[0] = b.x; tr.y[0] = b.y;
    for (let t = 1; t <= H; t++) {
      bulletStep(b);
      tr.x[t] = b.x; tr.y[t] = b.y;
    }
    tracks.push(tr);
  }
  m.tracks = tracks;
  m.lastFrame = state.frame;

  let waypoint = { x: me.x, y: me.y };
  let distField = null;
  if (enemy) {
    const goal = cellAt(enemy.x, enemy.y);
    const start = cellAt(me.x, me.y);
    distField = new Int16Array(m.links.length);
    distField.fill(32767);
    const queue = new Int16Array(m.links.length);
    let head = 0, tail = 0;
    queue[tail++] = goal;
    distField[goal] = 0;
    while (head < tail) {
      const v = queue[head++];
      for (const u of m.links[v]) {
        if (distField[u] !== 32767) continue;
        distField[u] = distField[v] + 1;
        queue[tail++] = u;
      }
    }

    let v = start;
    waypoint = center(start);
    for (let k = 0; k < 7; k++) {
      const p = v === goal ? { x: enemy.x, y: enemy.y } : center(v);
      if (clear(me.x, me.y, p.x, p.y, true)) waypoint = p;
      if (v === goal) break;
      let next = v;
      for (const u of m.links[v]) {
        if (distField[u] < distField[next]) next = u;
      }
      if (next === v) break;
      v = next;
    }
    if (clear(me.x, me.y, enemy.x, enemy.y, true)) {
      waypoint = { x: enemy.x, y: enemy.y };
    }
  }

  function relativeDistance(px0, py0, px1, py1, bx0, by0, bx1, by1) {
    const x = px0 - bx0, y = py0 - by0;
    const dx = (px1 - px0) - (bx1 - bx0);
    const dy = (py1 - py0) - (by1 - by0);
    const den = dx * dx + dy * dy;
    const t = den > 1e-12 ? clamp(-(x * dx + y * dy) / den, 0, 1) : 0;
    return Math.hypot(x + dx * t, y + dy * t);
  }

  function correctedAngle(x, y, tx, ty, vx, vy) {
    const a = Math.atan2(ty - y, tx - x);
    const sideways = -vx * Math.sin(a) + vy * Math.cos(a);
    return wrap(a - Math.asin(clamp(0.35 * sideways / BS, -0.8, 0.8)));
  }

  function shootTest(p, angle, ownPath, offset) {
    const ux = Math.cos(angle), uy = Math.sin(angle);
    const muzzleHit = cast(p.x, p.y, ux * 12, uy * 12, false);
    const muzzle = muzzleHit ? Math.max(0, muzzleHit.t * 12 - 0.15) : 12;
    const b = {
      x: p.x + ux * muzzle, y: p.y + uy * muzzle,
      vx: ux * BS + p.vx * 0.35,
      vy: uy * BS + p.vy * 0.35,
      bounces: 0
    };
    let hitTime = 0, selfTime = 0, hitBounces = 0;
    const limit = H - offset;
    for (let t = 1; t <= limit; t++) {
      const ox = b.x, oy = b.y;
      bulletStep(b);
      const et = t + offset;
      if (!hitTime && enemy) {
        const d = relativeDistance(
          ex[et - 1], ey[et - 1], ex[et], ey[et],
          ox, oy, b.x, b.y
        );
        if (d < 11.8) {
          hitTime = t;
          hitBounces = b.bounces;
          if (!ownPath) break;
        }
      }
      if (ownPath && !selfTime && t > SAFE) {
        const d = relativeDistance(
          ownPath.x[et - 1], ownPath.y[et - 1],
          ownPath.x[et], ownPath.y[et],
          ox, oy, b.x, b.y
        );
        if (d < 13) selfTime = t;
      }
      if (hitTime && ownPath && t >= Math.max(hitTime + 12, 42)) break;
    }
    return { hit: hitTime, self: selfTime, bounces: hitBounces };
  }

  let aim = me.angle;
  let aimMode = false;
  let directVisible = false;
  let chosenAimScore = Infinity;

  if (enemy) {
    const distance = Math.hypot(enemy.x - me.x, enemy.y - me.y);
    directVisible = clear(me.x, me.y, enemy.x, enemy.y, false);
    let lead = clamp(Math.round(distance / BS), 0, H - 1);
    for (let i = 0; i < 2; i++) {
      lead = clamp(Math.round(Math.hypot(ex[lead] - me.x, ey[lead] - me.y) / BS), 0, H - 1);
    }
    const base = correctedAngle(me.x, me.y, ex[lead], ey[lead], me.vx || 0, me.vy || 0);
    const candidates = [
      { a: base, rank: -10 },
      { a: correctedAngle(me.x, me.y, enemy.x, enemy.y, me.vx || 0, me.vy || 0), rank: -9 },
      { a: base - 0.035, rank: -8 },
      { a: base + 0.035, rank: -7 }
    ];

    const targetTime = clamp(lead + 18, 0, H - 1);
    const tx = ex[targetTime], ty = ey[targetTime];

    for (let i = 0; i < m.walls.length; i++) {
      const w = m.walls[i], r = m.bulletRects[i];
      const vertical = w.h > w.w;
      const face = vertical
        ? (me.x < (r.l + r.r) / 2 ? r.l : r.r)
        : (me.y < (r.t + r.b) / 2 ? r.t : r.b);
      let vx = tx, vy = ty;
      if (vertical) {
        if ((me.x - face) * (tx - face) <= 0) continue;
        vx = 2 * face - tx;
      } else {
        if ((me.y - face) * (ty - face) <= 0) continue;
        vy = 2 * face - ty;
      }
      const dx = vx - me.x, dy = vy - me.y;
      const den = vertical ? dx : dy;
      if (Math.abs(den) < 1e-6) continue;
      const s = (face - (vertical ? me.x : me.y)) / den;
      if (s <= 0.01 || s >= 0.99) continue;
      const cross = vertical ? me.y + dy * s : me.x + dx * s;
      if (vertical ? cross < r.t + 1 || cross > r.b - 1
                   : cross < r.l + 1 || cross > r.r - 1) continue;
      const length = Math.hypot(dx, dy);
      if (length > BS * (H - 8)) continue;
      const a = correctedAngle(me.x, me.y, vx, vy, me.vx || 0, me.vy || 0);
      const first = cast(me.x, me.y, dx, dy, false);
      if (!first || first.wall !== i) continue;
      candidates.push({
        a,
        rank: length / 100 + Math.abs(wrap(a - me.angle)) * 1.8
      });
    }

    candidates.sort((a, b) => a.rank - b.rank);
    const p = newTank();
    const n = Math.min(11, candidates.length);
    for (let i = 0; i < n; i++) {
      const c = candidates[i];
      const result = shootTest(p, c.a, null, 0);
      if (!result.hit) continue;
      const score = result.hit * 0.016 +
        Math.abs(wrap(c.a - me.angle)) * 1.5 +
        result.bounces * 0.45;
      if (score < chosenAimScore) {
        chosenAimScore = score;
        aim = c.a;
        aimMode = true;
      }
    }

    if (!aimMode && directVisible) {
      aim = base;
      aimMode = true;
    }
  }

  function policy(p) {
    if (!enemy) return { throttle: 0, turn: 0 };
    let desired, throttle = 0;
    if (aimMode) {
      desired = aim;
      const range = Math.hypot(enemy.x - p.x, enemy.y - p.y);
      let move = 0;
      if (range > 155) move = 1;
      else if (range < 65) move = -1;
      const toward = (enemy.x - p.x) * Math.cos(p.a) +
        (enemy.y - p.y) * Math.sin(p.a);
      if (Math.abs(wrap(desired - p.a)) < 0.7) {
        throttle = move * (toward >= 0 ? 1 : -1);
      }
    } else {
      const dx = waypoint.x - p.x, dy = waypoint.y - p.y;
      desired = Math.atan2(dy, dx);
      let err = wrap(desired - p.a);
      if (Math.abs(err) > PI / 2 + 0.12) {
        desired = wrap(desired + PI);
        throttle = -1;
      } else {
        throttle = 1;
      }
      if (Math.hypot(dx, dy) < 5) throttle = 0;
      if (Math.abs(wrap(desired - p.a)) > 0.85) throttle = 0;
    }
    const err = wrap(desired - p.a);
    return {
      throttle,
      turn: err > TURN * 0.55 ? 1 : err < -TURN * 0.55 ? -1 : 0
    };
  }

  const preferred = policy(newTank());
  let bestPlan = null, bestScore = Infinity;

  for (let throttle = -1; throttle <= 1; throttle++) {
    for (let turn = -1; turn <= 1; turn++) {
      const p = newTank();
      const px = new Float32Array(H + 1);
      const py = new Float32Array(H + 1);
      px[0] = p.x; py[0] = p.y;
      let risk = 0, bumps = 0;
      let first = null;
      for (let t = 1; t <= PH; t++) {
        const action = t <= 8 ? { throttle, turn } : policy(p);
        bumps += tankStep(p, action.throttle, action.turn);
        px[t] = p.x; py[t] = p.y;
        if (t === 1) {
          first = { x: p.x, y: p.y, a: p.a, vx: p.vx, vy: p.vy };
        }
        for (let j = 0; j < tracks.length; j++) {
          const b = tracks[j];
          if (b.owner === me.id && b.age + t <= SAFE) continue;
          if (b.age + t > (E.blife || 600)) continue;
          const d = relativeDistance(
            px[t - 1], py[t - 1], px[t], py[t],
            b.x[t - 1], b.y[t - 1], b.x[t], b.y[t]
          );
          const weight = Math.exp(-t / 32);
          if (d < 12.8) {
            risk += (160000 + (12.8 - d) * 8000) * weight;
          } else if (d < 30) {
            const gap = d - 11;
            risk += 90 * weight / (gap * gap);
          }
        }
      }

      let score = risk + bumps * 0.45;
      if (enemy && aimMode) {
        score += Math.abs(wrap(aim - p.a)) * 17;
        const d = Math.hypot(enemy.x - p.x, enemy.y - p.y);
        if (d > 150) score += (d - 150) * 0.07;
        if (d < 62) score += (62 - d) * 0.12;
        score += Math.hypot(p.vx, p.vy) * 0.12;
      } else if (enemy) {
        score += Math.hypot(waypoint.x - p.x, waypoint.y - p.y) * 0.18;
        const desired = Math.atan2(waypoint.y - p.y, waypoint.x - p.x);
        const err = Math.abs(wrap(desired - p.a));
        score += Math.min(err, PI - err) * 5;
        const startD = distField[cellAt(me.x, me.y)];
        const endD = distField[cellAt(p.x, p.y)];
        if (endD < 32767 && startD < 32767) {
          score += (endD - startD) * 2;
        }
      } else {
        score += Math.hypot(p.vx, p.vy) * 0.15;
      }
      if (throttle !== preferred.throttle) score += 0.12;
      if (turn !== preferred.turn) score += 0.08;

      if (score < bestScore) {
        bestScore = score;
        bestPlan = {
          throttle, turn, x: px, y: py, p, first
        };
      }
    }
  }

  // Extend the winning trajectory for the muzzle/self-ricochet test.
  for (let t = PH + 1; t <= H; t++) {
    const a = policy(bestPlan.p);
    tankStep(bestPlan.p, a.throttle, a.turn);
    bestPlan.x[t] = bestPlan.p.x;
    bestPlan.y[t] = bestPlan.p.y;
  }

  let fire = false;
  if (enemy && me.bullets < (E.bmax || 5) &&
      state.frame - m.lastFire >= (E.fcool || 10)) {
    const p = bestPlan.first;
    const result = shootTest(p, p.a, bestPlan, 1);
    if (result.hit) {
      const unsafe = result.self &&
        (result.self <= result.hit + 8 ||
         (result.self < 30 && result.hit > 12));
      if (!unsafe) {
        fire = true;
        m.lastFire = state.frame;
      }
    }
  }

  return {
    forward: bestPlan.throttle > 0,
    backward: bestPlan.throttle < 0,
    left: bestPlan.turn < 0,
    right: bestPlan.turn > 0,
    fire
  };
}
