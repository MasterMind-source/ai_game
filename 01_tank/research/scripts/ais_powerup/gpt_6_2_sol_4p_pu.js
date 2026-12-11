let tankTroubleMemory = null;

function ai(state) {
  const { frame, round, arena, env: e, you: me } = state;
  const pu = e.powerups;
  const R = e.tankR, Q = e.aiEvery, TAU = 2 * Math.PI;
  const clock = () => typeof performance !== "undefined" ? performance.now() : Date.now();
  const start = clock();
  const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
  const wrap = a => Math.atan2(Math.sin(a), Math.cos(a));
  const sq = x => x * x;
  const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
  const empty = () => ({ up: false, down: false, left: false, right: false, fire: false });

  if (!me.alive) return empty();
  if (!tankTroubleMemory || tankTroubleMemory.round !== round ||
      tankTroubleMemory.id !== me.id || frame < tankTroubleMemory.frame) {
    tankTroubleMemory = {
      round, id: me.id, frame, map: buildMap(arena, e), history: new Map(),
      lastFire: -Infinity, cooldown: 0, goal: null, aim: null,
      motion: [], jam: 0, escapeUntil: 0, escapeCell: -1, last: null, field: null
    };
  }

  const m = tankTroubleMemory, map = m.map;
  const weapon = e.powerupsEnabled ? me.weapon : null;
  const type = weapon ? weapon.type : "normal";
  const tanks = [{ ...me, cell: map.cellAt(me.x, me.y) }];
  const enemies = [];
  const byId = new Map([[me.id, 0]]);

  for (const t of state.tanks) {
    if (t.isYou || t.id === me.id) continue;
    if (!t.alive) {
      m.history.delete(t.id);
      continue;
    }
    const old = m.history.get(t.id);
    const dt = old ? frame - old.frame : 0;
    let vx = 0, vy = 0;
    if (dt > 0 && dt <= 3 * Q) {
      vx = (t.x - old.x) / dt;
      vy = (t.y - old.y) / dt;
      if (Math.hypot(vx, vy) > e.vmax * 1.5) vx = vy = 0;
      else {
        vx = 0.75 * vx + 0.25 * old.vx;
        vy = 0.75 * vy + 0.25 * old.vy;
      }
    }
    m.history.set(t.id, { frame, x: t.x, y: t.y, vx, vy });
    const p = { ...t, vx, vy, cell: map.cellAt(t.x, t.y) };
    byId.set(t.id, tanks.length);
    tanks.push(p);
    enemies.push(p);
  }
  m.frame = frame;
  if (!enemies.length) return empty();

  const root = map.anchor(me.x, me.y);
  if (!m.field || m.field.root !== root) m.field = map.field(root);
  const field = m.field;
  const node = i => map.nodes[i];

  m.motion.push({ frame, x: me.x, y: me.y, drive: m.last ? m.last.drive : 0 });
  while (m.motion.length > 1 && frame - m.motion[1].frame >= 60) m.motion.shift();
  if (frame - m.motion[0].frame >= 58 && frame >= m.escapeUntil) {
    let driven = 0;
    for (const p of m.motion) if (p.drive) driven++;
    if (driven >= m.motion.length * 0.55 && dist(me, m.motion[0]) < 12) {
      m.jam++;
      m.escapeUntil = frame + 68;
      m.escapeCell = -1;
      m.goal = m.aim = null;
      m.motion.length = 0;
    } else if (dist(me, m.motion[0]) > 26) {
      m.jam = 0;
    }
  }

  function routeTo(p) {
    const direct = map.clear(me.x, me.y, p.x, p.y, R + 0.2);
    if (direct) return { value: dist(me, p), cell: map.cellAt(p.x, p.y), direct };
    const cell = map.anchor(p.x, p.y);
    if (field.steps[cell] < 0) return null;
    const a = node(root), b = node(cell);
    return { value: dist(me, a) + field.steps[cell] * e.cell + dist(p, b), cell, direct };
  }

  let target = null, targetRoute = null, targetScore = -Infinity;
  let objective = null, objectiveScore = -Infinity;

  function offer(p, key, route, score, pickup) {
    if (!route) return;
    if (m.goal && m.goal.key === key && frame - m.goal.since < 48) score += 15;
    if (score > objectiveScore) {
      objectiveScore = score;
      objective = { p, key, route, pickup };
    }
  }

  for (const t of enemies) {
    const route = routeTo(t);
    if (!route) continue;
    const score = -route.value + (route.direct ? 36 : 0) - (t.shield > 0 ? 32 : 0);
    if (score > targetScore) {
      targetScore = score;
      target = t;
      targetRoute = route;
    }
    offer(t, "t:" + t.id, route, score, false);
  }

  if (e.powerupsEnabled) {
    const values = { laser: 156, frag: 106, homing: 88, shotgun: 123, shield: 175 };
    for (const p of state.pickups) {
      const shield = p.type === "shield";
      if (shield ? me.shield > 0 : weapon !== null) continue;
      const route = routeTo(p);
      if (!route || p.life < route.value / e.vmax + 3 * Q) continue;
      let contest = 0;
      for (const t of enemies) {
        const d = dist(t, p);
        if (d < 0.75 * route.value && d < e.cell &&
            map.clear(t.x, t.y, p.x, p.y, R)) contest = Math.max(contest, 38);
      }
      offer(p, "p:" + p.id, route, (values[p.type] || 80) - 1.14 * route.value - contest, true);
    }
  }

  if (frame < m.escapeUntil) {
    if (m.escapeCell < 0 || (m.escapeCell === root && dist(me, node(root)) < R + 5)) {
      let score = -Infinity;
      for (const n of map.nodes) {
        const d = field.steps[n.i];
        if (d < 1 || d > 3) continue;
        let separation = Infinity, bulletGap = Infinity;
        for (const t of enemies) separation = Math.min(separation, dist(n, t));
        for (const b of state.bullets) bulletGap = Math.min(bulletGap, dist(n, b));
        const s = 14 * n.edges.length - 18 * Math.abs(d - 2) +
          0.23 * Math.min(separation, 200) + 0.35 * Math.min(bulletGap, 70) +
          7 * Math.sin(n.i * 2.399963 + m.jam * 3.1);
        if (s > score) {
          score = s;
          m.escapeCell = n.i;
        }
      }
    }
    if (m.escapeCell >= 0) {
      const p = node(m.escapeCell), route = routeTo(p);
      if (route) objective = { p, route, key: "e:" + p.i, pickup: false };
    }
  }

  if (objective && (!m.goal || m.goal.key !== objective.key)) {
    m.goal = { key: objective.key, since: frame };
  }

  let waypoint = objective ? objective.p : node(root);
  let standoff = 0;
  if (objective && !objective.route.direct) {
    const chain = [];
    let i = objective.route.cell;
    for (let k = 0; k < map.nodes.length && i >= 0; k++) {
      chain.push(i);
      if (i === root) break;
      i = field.parent[i];
    }
    waypoint = node(root);
    for (let k = 0; k < chain.length; k++) {
      const p = node(chain[k]);
      if (map.clear(me.x, me.y, p.x, p.y, R + 0.55)) {
        waypoint = p;
        break;
      }
    }
  } else if (objective && objective.key.startsWith("t:")) {
    standoff = type === "shotgun" ? 69 : type === "laser" ? 132 : 104;
  }

  const H = Math.max(28, 8 * Q);
  const AH = 144;
  const center = (p, f) => {
    const j = 2 * Math.min(f, p.length / 2 - 1);
    return { x: p[j], y: p[j + 1] };
  };
  const paths = tanks.map((t, i) => predictTank(t, i === 0 ? H : AH, i === 0));
  const ready = frame >= m.lastFire + m.cooldown;
  const available = ready && (weapon ? weapon.ammo > 0 && !weapon.armed : me.bullets < e.bmax);
  const hazards = buildHazards();

  const signature = type + "|" + root + "|" + enemies.map(t => t.id + ":" + t.cell).join(",");
  const oldAim = m.aim;
  if (available && type !== "homing" && clock() - start < 14 &&
      (!oldAim || oldAim.key !== signature || frame - oldAim.frame >= 16)) {
    m.aim = scanAim(signature);
  }
  const aim = m.aim && m.aim.key === signature && frame - m.aim.frame <= 24 &&
    Math.hypot(me.x - m.aim.x, me.y - m.aim.y) < 24 ? m.aim : null;
  const aimAngle = aim && aim.score > 0 ? aim.angle :
    (target && targetRoute.direct
      ? Math.atan2(target.y + 5 * target.vy - me.y, target.x + 5 * target.vx - me.x)
      : null);
  const aimWeight = weapon && weapon.armed ? 0 :
    objective && (objective.pickup || objective.key.startsWith("e:")) ? 3 :
    aim && aim.score > 0 ? 22 : target && targetRoute.direct ? 12 : 0;

  const controls = [];
  for (const drive of [1, -1, 0]) {
    for (const turn of [0, -1, 1]) controls.push({ drive, turn });
  }
  if (m.last) controls.sort((a, b) => Number(b.drive === m.last.drive && b.turn === m.last.turn) -
    Number(a.drive === m.last.drive && a.turn === m.last.turn));

  let best = null;
  for (const action of controls) {
    const plan = rollout(action, false);
    if (!best || plan.score > best.score) best = plan;
  }
  if (hazards.length && best.risk > 5 && clock() - start < 24) {
    for (const action of controls) {
      if (clock() - start >= 27) break;
      const plan = rollout(action, true);
      if (plan.score > best.score) best = plan;
    }
  }

  const action = best.action;
  const result = {
    up: action.drive > 0, down: action.drive < 0,
    left: action.turn < 0, right: action.turn > 0, fire: false
  };
  const firing = { ...best.first };
  const immediate = { ...me };

  if (weapon && weapon.type === "frag" && weapon.armed) {
    if (weapon.armAge >= pu.fragDetonateMinAge && clock() - start < 37) {
      const b = state.bullets.find(p => p.id === weapon.projectileId && p.owner === me.id && p.kind === "frag");
      if (b) result.fire = detonate(b, best.track);
    }
  } else if (available && clock() - start < 34) {
    const deadline = start + 42;
    switch (type) {
      case "laser":
        result.fire = laser(immediate, immediate.angle, true) > 0 &&
          laser(firing, firing.angle, true) > 0;
        break;
      case "homing":
        if (best.risk < 19) result.fire = homingShot(firing, best.track, deadline);
        break;
      case "shotgun":
        if (best.risk < 25) result.fire = shotgunShot(firing, best.track, deadline);
        break;
      case "frag":
        if (best.risk < 30) {
          const s = checkShot(firing, firing.angle, "frag", best.track, 104, deadline, false);
          result.fire = s.score > 18 && !s.unsafe && !s.cut;
        }
        break;
      case "normal":
        if (best.risk < 38) {
          const s = checkShot(firing, firing.angle, "normal", best.track, 132, deadline, false);
          const sparse = me.bullets <= Math.floor(e.bmax / 2);
          result.fire = !s.unsafe && !s.cut &&
            (s.hit || (sparse && s.score > 25 && s.nearFrame <= 36));
        }
        break;
    }
  }

  if (result.fire) {
    m.lastFire = frame + 1;
    m.cooldown = type === "shotgun" ? pu.shotgunCooldown : e.fcool;
    m.aim = null;
  }
  m.last = action;
  return result;

  function buildMap(ar, cfg) {
    const W = ar.width, L = ar.height, g = cfg.baseCell;
    const nx = Math.ceil(W / g), ny = Math.ceil(L / g);
    const walls = ar.walls.map(w => ({ x: w.x, y: w.y, X: w.x + w.w, Y: w.y + w.h, tag: 0 }));
    const buckets = Array.from({ length: nx * ny }, () => []);
    const ix = x => clamp(Math.floor(x / g), 0, nx - 1);
    const iy = y => clamp(Math.floor(y / g), 0, ny - 1);
    for (const w of walls) {
      for (let y = iy(w.y); y <= iy(w.Y); y++) {
        for (let x = ix(w.x); x <= ix(w.X); x++) buckets[y * nx + x].push(w);
      }
    }
    let tag = 0;
    const EPS = 1e-7;

    function sweep(x, y, dx, dy, r) {
      if (Math.abs(dx) + Math.abs(dy) < EPS) return null;
      let time = 1 + EPS, hx = 0, hy = 0;
      function hit(t, ax, ay) {
        if (t < -EPS || t > 1 || dx * ax + dy * ay >= -EPS) return;
        if (t < time - EPS) {
          time = Math.max(0, t);
          hx = ax;
          hy = ay;
        } else if (Math.abs(t - time) <= EPS && hx * ax + hy * ay < 0.97) {
          hx += ax;
          hy += ay;
          const d = Math.hypot(hx, hy);
          if (d > EPS) { hx /= d; hy /= d; }
        }
      }
      if (dx < 0 && x + dx <= r) hit(Math.max(0, (r - x) / dx), 1, 0);
      if (dx > 0 && x + dx >= W - r) hit(Math.max(0, (W - r - x) / dx), -1, 0);
      if (dy < 0 && y + dy <= r) hit(Math.max(0, (r - y) / dy), 0, 1);
      if (dy > 0 && y + dy >= L - r) hit(Math.max(0, (L - r - y) / dy), 0, -1);
      const x0 = Math.min(x, x + dx) - r, x1 = Math.max(x, x + dx) + r;
      const y0 = Math.min(y, y + dy) - r, y1 = Math.max(y, y + dy) + r;
      const speed2 = dx * dx + dy * dy, mark = ++tag;
      const xa = ix(x0), xb = ix(x1), ya = iy(y0), yb = iy(y1);

      for (let j = ya; j <= yb; j++) {
        for (let i = xa; i <= xb; i++) {
          for (const w of buckets[j * nx + i]) {
            if (w.tag === mark) continue;
            w.tag = mark;
            if (w.x > x1 || w.X < x0 || w.y > y1 || w.Y < y0) continue;

            if (r > 0) {
              const ux = x - clamp(x, w.x, w.X), uy = y - clamp(y, w.y, w.Y);
              const d2 = ux * ux + uy * uy;
              if (d2 < r * r - EPS) {
                if (d2 > EPS) {
                  const d = Math.sqrt(d2);
                  hit(0, ux / d, uy / d);
                } else {
                  const a = x - w.x, b = w.X - x, c = y - w.y, d = w.Y - y;
                  const min = Math.min(a, b, c, d);
                  if (a === min) hit(0, -1, 0);
                  if (b === min) hit(0, 1, 0);
                  if (c === min) hit(0, 0, -1);
                  if (d === min) hit(0, 0, 1);
                }
              }
            }
            if (Math.abs(dx) > EPS) {
              const t = ((dx > 0 ? w.x - r : w.X + r) - x) / dx;
              const yy = y + t * dy;
              if (yy >= w.y - EPS && yy <= w.Y + EPS) hit(t, dx > 0 ? -1 : 1, 0);
            }
            if (Math.abs(dy) > EPS) {
              const t = ((dy > 0 ? w.y - r : w.Y + r) - y) / dy;
              const xx = x + t * dx;
              if (xx >= w.x - EPS && xx <= w.X + EPS) hit(t, 0, dy > 0 ? -1 : 1);
            }
            if (r > 0) {
              for (let k = 0; k < 4; k++) {
                const sx = k & 1 ? 1 : -1, sy = k & 2 ? 1 : -1;
                const cx = sx > 0 ? w.X : w.x, cy = sy > 0 ? w.Y : w.y;
                if (cx < x0 || cx > x1 || cy < y0 || cy > y1) continue;
                const ux = x - cx, uy = y - cy;
                const b = ux * dx + uy * dy;
                const det = b * b - speed2 * (ux * ux + uy * uy - r * r);
                if (b >= 0 || det < 0) continue;
                const t = (-b - Math.sqrt(det)) / speed2;
                if (t < -EPS || t > 1) continue;
                const ax = ux + t * dx, ay = uy + t * dy;
                if (sx * ax >= -EPS && sy * ay >= -EPS) hit(t, ax / r, ay / r);
              }
            }
          }
        }
      }
      return time <= 1 ? { t: time, nx: hx, ny: hy } : null;
    }

    function clear(x, y, X, Y, r) {
      return !sweep(x, y, X - x, Y - y, r);
    }

    const c = cfg.cell, cols = Math.ceil(W / c), rows = Math.ceil(L / c);
    const nodes = [];
    for (let j = 0; j < rows; j++) {
      for (let i = 0; i < cols; i++) {
        const x = (i * c + Math.min((i + 1) * c, W)) / 2;
        const y = (j * c + Math.min((j + 1) * c, L)) / 2;
        const free = walls.every(w => sq(x - clamp(x, w.x, w.X)) +
          sq(y - clamp(y, w.y, w.Y)) >= sq(cfg.tankR + 0.2));
        nodes.push({ i: nodes.length, x, y, free, edges: [] });
      }
    }
    for (const a of nodes) {
      if (!a.free) continue;
      const right = a.i % cols + 1 < cols ? a.i + 1 : -1;
      const down = a.i + cols < nodes.length ? a.i + cols : -1;
      for (const k of [right, down]) {
        if (k < 0) continue;
        const b = nodes[k];
        if (b.free && clear(a.x, a.y, b.x, b.y, cfg.tankR + 0.2)) {
          a.edges.push(b.i);
          b.edges.push(a.i);
        }
      }
    }

    function cellAt(x, y) {
      return clamp(Math.floor(y / c), 0, rows - 1) * cols +
        clamp(Math.floor(x / c), 0, cols - 1);
    }

    function anchor(x, y) {
      const home = cellAt(x, y), a = nodes[home];
      if (a.free && clear(x, y, a.x, a.y, cfg.tankR)) return home;
      let best = home, d = Infinity;
      for (const b of nodes) {
        if (!b.free) continue;
        const z = sq(x - b.x) + sq(y - b.y);
        if (z < d && clear(x, y, b.x, b.y, cfg.tankR)) { d = z; best = b.i; }
      }
      return best;
    }

    const fields = Array(nodes.length);
    function field(source) {
      if (fields[source]) return fields[source];
      const steps = new Int16Array(nodes.length).fill(-1);
      const parent = new Int16Array(nodes.length).fill(-1);
      const queue = new Int16Array(nodes.length);
      steps[source] = 0;
      queue[0] = source;
      for (let head = 0, tail = 1; head < tail; head++) {
        const i = queue[head];
        for (const j of nodes[i].edges) {
          if (steps[j] >= 0) continue;
          steps[j] = steps[i] + 1;
          parent[j] = i;
          queue[tail++] = j;
        }
      }
      return fields[source] = { root: source, steps, parent };
    }

    return { sweep, clear, nodes, cellAt, anchor, field };
  }

  function moveBody(p, r, dt, restitution) {
    for (let k = 0; k < 3 && dt > 0.0001; k++) {
      const dx = p.vx * dt, dy = p.vy * dt;
      const hit = map.sweep(p.x, p.y, dx, dy, r);
      if (!hit) { p.x += dx; p.y += dy; return; }
      p.x += dx * hit.t + hit.nx * 0.003;
      p.y += dy * hit.t + hit.ny * 0.003;
      const vn = p.vx * hit.nx + p.vy * hit.ny;
      p.vx -= (1 + restitution) * vn * hit.nx;
      p.vy -= (1 + restitution) * vn * hit.ny;
      dt *= 1 - hit.t;
    }
  }

  function tankStep(p, a, f, bump) {
    p.angle = wrap(p.angle + a.turn * e.turn);
    p.vx = (p.vx + a.drive * e.acc * Math.cos(p.angle)) * e.fric;
    p.vy = (p.vy + a.drive * e.acc * Math.sin(p.angle)) * e.fric;
    const v2 = p.vx * p.vx + p.vy * p.vy;
    if (v2 > e.vmax * e.vmax) {
      const s = e.vmax / Math.sqrt(v2);
      p.vx *= s; p.vy *= s;
    }
    moveBody(p, R, 1, 0.2);
    if (!bump) return;
    for (let i = 1; i < paths.length; i++) {
      const q = paths[i], k = 2 * f;
      const dx = p.x - q[k], dy = p.y - q[k + 1], d2 = dx * dx + dy * dy;
      if (d2 >= 4 * R * R || d2 < 0.001) continue;
      const d = Math.sqrt(d2), s = (2 * R - d) * 0.5 / d;
      if (map.clear(p.x, p.y, p.x + dx * s, p.y + dy * s, R)) {
        p.x += dx * s; p.y += dy * s;
      }
    }
  }

  function predictTank(t, horizon, own) {
    const p = { ...t }, out = new Float32Array(2 * (horizon + 1));
    const neutral = { drive: 0, turn: 0 };
    out[0] = p.x; out[1] = p.y;
    for (let f = 1; f <= horizon; f++) {
      if (own) tankStep(p, f <= Q && m.last ? m.last : neutral, f, false);
      else {
        if (Math.abs(p.vx) + Math.abs(p.vy) > 0.01) moveBody(p, R, 1, 0);
        const decay = f <= 10 ? 0.995 : 0.94;
        p.vx *= decay; p.vy *= decay;
      }
      out[2 * f] = p.x; out[2 * f + 1] = p.y;
    }
    return out;
  }

  function stats(kind) {
    switch (kind) {
      case "frag": return [pu.fragSpeed, pu.fragR, pu.fragLife, e.selfSafe, 0.35];
      case "shrapnel": return [pu.shrapnelSpeed, pu.shrapnelR, pu.shrapnelLife, 0, 0];
      case "homing": return [pu.homingSpeed, pu.homingR, pu.homingLife, pu.homingArmAge, 0];
      case "shotgun": return [pu.shotgunSpeed, pu.shotgunR, pu.shotgunLife, pu.shotgunSelfSafe, pu.shotgunInheritVel];
      default: return [e.bspd, 3, e.blife, e.selfSafe, 0.35];
    }
  }

  function makeShot(p, kind, baseAngle, offset = 0) {
    const [v, r, life, safe, inherit] = stats(kind);
    const wallR = kind === "normal" ? 2.5 : r;
    const nx = Math.cos(baseAngle), ny = Math.sin(baseAngle);
    const length = R + r + 5;
    const h = map.sweep(p.x, p.y, nx * length, ny * length, wallR);
    const d = h ? Math.max(0, length * h.t - 0.18) : length;
    const a = baseAngle + offset;
    return {
      x: p.x + nx * d, y: p.y + ny * d, r, wallR, life, safe,
      vx: v * Math.cos(a) + inherit * p.vx, vy: v * Math.sin(a) + inherit * p.vy,
      age: 0, kind, owner: me.id, lock: -1, wp: null
    };
  }

  function lockInfo(p, f, ownPath) {
    const src = map.cellAt(p.x, p.y), distances = map.field(src).steps;
    let winner = -1, best = Infinity, ours = Infinity, other = Infinity;
    for (let i = 0; i < tanks.length; i++) {
      const q = center(i === 0 && ownPath ? ownPath : paths[i], f);
      const c = map.cellAt(q.x, q.y), d = distances[c];
      const direct = Math.hypot(q.x - p.x, q.y - p.y);
      const key = (d < 0 ? map.nodes.length + 1 : d) * 10000 + direct;
      if (i === 0) ours = key;
      else other = Math.min(other, key);
      if (key < best) { best = key; winner = i; }
    }
    return { winner, ours, other, src };
  }

  function steerMissile(p, f, ownPath, force) {
    if (p.age < pu.homingArmAge) return;
    if (force || p.lock < 0 || (p.age - pu.homingArmAge) % pu.homingRepathEvery === 0) {
      const choice = lockInfo(p, f, ownPath);
      p.lock = choice.winner;
      const q = center(p.lock === 0 && ownPath ? ownPath : paths[p.lock], f);
      p.wp = null;
      if (!map.clear(p.x, p.y, q.x, q.y, p.wallR + 0.6)) {
        const dst = map.cellAt(q.x, q.y);
        const field = map.field(dst);
        const next = field.parent[choice.src];
        if (next >= 0) p.wp = map.nodes[next];
      }
    }
    if (p.lock < 0) return;
    const goal = p.wp && Math.hypot(p.x - p.wp.x, p.y - p.wp.y) > 3
      ? p.wp : center(p.lock === 0 && ownPath ? ownPath : paths[p.lock], f);
    const a = Math.atan2(p.vy, p.vx);
    const b = a + clamp(wrap(Math.atan2(goal.y - p.y, goal.x - p.x) - a),
      -pu.homingTurn, pu.homingTurn);
    p.vx = Math.cos(b) * pu.homingSpeed; p.vy = Math.sin(b) * pu.homingSpeed;
  }

  function bulletFrame(p, trail, k) {
    for (let s = 1; s <= 3; s++) {
      moveBody(p, p.wallR, 1 / 3, 1);
      if (trail) { trail[k + 2 * s] = p.x; trail[k + 2 * s + 1] = p.y; }
    }
    p.age++;
  }

  function shards(p) {
    const out = [], a = Math.atan2(p.vy, p.vx);
    for (let i = 0; i < pu.shrapnelCount; i++) {
      const b = a + i * TAU / pu.shrapnelCount;
      out.push({
        x: p.x, y: p.y, vx: Math.cos(b) * pu.shrapnelSpeed, vy: Math.sin(b) * pu.shrapnelSpeed,
        r: pu.shrapnelR, wallR: pu.shrapnelR, kind: "shrapnel", age: 0,
        life: pu.shrapnelLife, safe: 0, owner: p.owner, lock: -1
      });
    }
    return out;
  }

  function buildHazards() {
    const list = [];
    const incoming = [];
    for (const b of state.bullets) {
      const [speed, , maxLife, safe] = stats(b.kind);
      const life = Math.min(b.life, maxLife - b.age);
      if (life < 0) continue;
      const d = dist(me, b), v = Math.max(speed, Math.hypot(b.vx, b.vy));
      let reach = (v + e.vmax) * Math.min(H, life) + R + b.r + 14;
      if (b.kind === "frag") reach = Math.max(reach,
        (Math.max(v, pu.shrapnelSpeed) + e.vmax) * H + R + pu.shrapnelR + 14);
      if (d > reach) continue;
      incoming.push({
        ...b, life, safe, wallR: b.kind === "normal" ? 2.5 : b.r,
        lock: byId.has(b.targetId) ? byId.get(b.targetId) : -1,
        wp: null, priority: d / (v + e.vmax) - (b.targetId === me.id ? 9 : 0)
      });
    }
    incoming.sort((a, b) => a.priority - b.priority);

    function traceBullet(p, from, forks) {
      const n = Math.min(H - from, Math.max(0, p.life));
      const a = new Float32Array(6 * n + 2);
      const safeUntil = p.owner === me.id ? Math.max(0, p.safe - p.age) : 0;
      const initialAge = p.age;
      let count = 0, explode = p.kind === "frag" && p.life === 0;
      let minX = p.x, maxX = p.x, minY = p.y, maxY = p.y;
      a[0] = p.x; a[1] = p.y;
      for (let f = 1; f <= n; f++) {
        if (p.kind === "homing") steerMissile(p, f + from - 1, null, f === 1);
        bulletFrame(p, a, 6 * (f - 1));
        count = f;
        minX = Math.min(minX, p.x); maxX = Math.max(maxX, p.x);
        minY = Math.min(minY, p.y); maxY = Math.max(maxY, p.y);
        if (p.kind === "frag") {
          explode = f >= p.life;
          for (let i = 1; i < tanks.length && !explode; i++) {
            if (tanks[i].id === p.owner && p.age < p.safe) continue;
            const j = 2 * (from + f), q = paths[i];
            explode = sq(p.x - q[j]) + sq(p.y - q[j + 1]) < sq(R + p.r);
          }
          if (explode) break;
        }
      }
      if (count || explode) list.push({
        a, from, count, safeUntil, r: p.r, kind: p.kind, owner: p.owner, initialAge,
        minX, maxX, minY, maxY
      });
      if (explode && forks && from + count < H) {
        for (const s of shards(p)) traceBullet(s, from + count, false);
      }
    }

    for (let i = 0; i < incoming.length; i++) {
      if (i >= 7 && clock() - start >= 13) break;
      traceBullet(incoming[i], 0, true);
    }
    return list;
  }

  function rangeSq(x, y, X, Y) {
    const dx = X - x, dy = Y - y;
    const d = dx * dx + dy * dy;
    const t = d > 1e-10 ? clamp(-(x * dx + y * dy) / d, 0, 1) : 0;
    return sq(x + t * dx) + sq(y + t * dy);
  }

  function danger(track, minX, maxX, minY, maxY) {
    let worst = 0, sum = 0;
    for (const h of hazards) {
      const margin = h.kind === "homing" ? 5 : h.kind === "frag" ? 4 : 2;
      const r = R + h.r + margin, soft = r + 12;
      if (h.minX > maxX + soft + 2 || h.maxX < minX - soft - 2 ||
          h.minY > maxY + soft + 2 || h.maxY < minY - soft - 2) continue;
      let cost = 0;
      if (h.safeUntil === 0 && h.from > 0) {
        const k = 2 * h.from;
        if (sq(track[k] - h.a[0]) + sq(track[k + 1] - h.a[1]) < r * r) cost = 280;
      }
      const first = Math.max(0, h.safeUntil - 1) * 3;
      for (let j = first; j < 3 * h.count; j++) {
        const f = h.from + Math.floor(j / 3), k = 2 * f, s = j % 3, z = 2 * j;
        const vx = (track[k + 2] - track[k]) / 3, vy = (track[k + 3] - track[k + 1]) / 3;
        const x = track[k] + s * vx - h.a[z], y = track[k + 1] + s * vy - h.a[z + 1];
        if (Math.abs(x) > soft + 4 || Math.abs(y) > soft + 4) continue;
        const X = x + vx + h.a[z] - h.a[z + 2], Y = y + vy + h.a[z + 1] - h.a[z + 3];
        const d2 = rangeSq(x, y, X, Y);
        if (d2 >= soft * soft) continue;
        const gap = Math.sqrt(d2) - r, weight = 1 / (1 + 0.042 * f);
        const v = gap < 0 ? (290 + 9 * -gap) * weight : 2.15 * sq(1 - gap / 12) * weight * 10;
        if (v > cost) cost = v;
      }
      worst = Math.max(worst, cost);
      sum += cost;
    }
    return worst + 0.24 * sum;
  }

  function progress(p) {
    const d = dist(p, waypoint);
    if (standoff > 0) {
      if (d < standoff - 27) return 1.35 * (standoff - 27 - d);
      if (d > standoff + 22) return d - standoff - 22;
      return 0.10 * Math.abs(d - standoff);
    }
    return d;
  }

  function follow(p, avoid) {
    const d = dist(p, waypoint);
    let a = Math.atan2(waypoint.y - p.y, waypoint.x - p.x);
    let drive = 1;
    if (standoff > 0 && d < standoff - 25) a = wrap(a + Math.PI);
    if (standoff > 0 && d >= standoff - 25 && d <= standoff + 19) {
      if (aimAngle !== null) a = aimAngle;
      drive = 0;
    }
    if (!standoff && d < 7) drive = 0;
    if (avoid) a += avoid * 0.78;
    let err = wrap(a - p.angle);
    if (drive && Math.abs(err) > Math.PI * 0.55) {
      drive = -1;
      err = wrap(err + Math.PI);
    }
    if (Math.abs(err) > 1.08 && Math.hypot(p.vx, p.vy) > 1.1) drive = 0;
    return { drive, turn: Math.abs(err) < 0.135 ? 0 : Math.sign(err) };
  }

  function rollout(action, evade) {
    const p = { ...me }, track = new Float32Array(2 * (H + 1));
    const fallback = action.turn || (action.drive < 0 ? -1 : 1);
    let a = action, first, short;
    let minX = p.x, maxX = p.x, minY = p.y, maxY = p.y;
    track[0] = p.x; track[1] = p.y;
    for (let f = 1; f <= H; f++) {
      if (f > Q && (f - 1) % Q === 0) {
        if (evade && f <= 3 * Q) {
          a = { drive: action.drive || 1, turn: f <= 2 * Q ? fallback : 0 };
        } else {
          a = follow(p, 0);
        }
      }
      tankStep(p, a, f, true);
      track[2 * f] = p.x; track[2 * f + 1] = p.y;
      minX = Math.min(minX, p.x); maxX = Math.max(maxX, p.x);
      minY = Math.min(minY, p.y); maxY = Math.max(maxY, p.y);
      if (f === 1) first = { ...p };
      if (f === 2 * Q) short = { ...p };
    }
    const risk = danger(track, minX, maxX, minY, maxY);
    let value = 0.67 * (progress(me) - progress(p)) + 0.55 * (progress(me) - progress(short));
    if (aimAngle !== null) {
      const endAngle = wrap(me.angle + action.turn * e.turn * Q);
      value += aimWeight * (Math.cos(wrap(endAngle - aimAngle)) - Math.cos(wrap(me.angle - aimAngle)));
      if (!action.turn && Math.abs(wrap(me.angle - aimAngle)) < 0.13) value += 1.25;
    }
    if (m.last) {
      if (action.drive === m.last.drive) value += 0.65;
      if (action.turn === m.last.turn) value += 0.55;
      else if (action.turn && m.last.turn) value -= 0.65;
    }
    if (action.drive && dist(me, short) < 2.2) value -= 3.5;
    if (frame < m.escapeUntil && action.drive) value += 2.3;
    return { action, first, track, risk, score: value - risk };
  }

  function laser(p, a, strict) {
    const rr = pu.laserHitDist;
    let x = p.x, y = p.y, dx = Math.cos(a), dy = Math.sin(a);
    let remaining = pu.laserMaxRange;
    for (let b = 0; b <= pu.laserMaxBounces && remaining > 0.01; b++) {
      let wall = null, length = 0;
      for (let j = 0, limit = 1 + Math.ceil(remaining / e.baseCell); j < limit; j++) {
        const d = Math.min(e.baseCell, remaining - length);
        if (d <= 0.0001) break;
        const h = map.sweep(x + dx * length, y + dy * length, dx * d, dy * d, 0);
        if (h) { length += d * h.t; wall = h; break; }
        length += d;
      }

      let own = Infinity, enemy = Infinity, victim = null;
      for (let i = b ? 0 : 1; i < tanks.length; i++) {
        const t = i === 0 ? p : tanks[i];
        const tx = t.x + (strict && i ? 0.45 * t.vx : 0);
        const ty = t.y + (strict && i ? 0.45 * t.vy : 0);
        const X = tx - x, Y = ty - y;
        const s = X * dx + Y * dy, off = X * dy - Y * dx;
        const r = i === 0 ? rr + 2.0 : rr - (strict ? 1.4 : 0.3);
        if (Math.abs(off) >= r || s < -r || s > length + r) continue;
        const chord = Math.sqrt(r * r - off * off);
        if (s + chord < 0 || s - chord > length) continue;
        const entry = Math.max(0, s - chord);
        if (i === 0) own = entry;
        else if (entry < enemy) { enemy = entry; victim = t; }
      }
      if (own < Infinity && own <= enemy + 3) return -1000;
      if (victim) {
        if (strict && b === 0 && enemy < R + 3 && dist(p, victim) > 2 * R + 1) return 0;
        return (victim.shield > 0 ? 40 : 96) - 4 * b - 0.015 * (pu.laserMaxRange - remaining + enemy);
      }
      if (!wall || b === pu.laserMaxBounces) break;
      x += dx * length + wall.nx * 0.005;
      y += dy * length + wall.ny * 0.005;
      const dot = dx * wall.nx + dy * wall.ny;
      dx -= 2 * dot * wall.nx; dy -= 2 * dot * wall.ny;
      remaining -= length + 0.005;
    }
    return 0;
  }

  function scanAim(key) {
    const deadline = Math.min(start + 24, clock() + 8);
    let score = 0, angle = me.angle;
    const local = [];
    const test = a => {
      if (clock() >= deadline) return;
      a = wrap(a);
      const s = type === "laser" ? laser(me, a, false) :
        checkShot(me, a, type, paths[0], 108, deadline, true).score;
      const value = s - 4 * Math.abs(wrap(a - me.angle));
      if (value > score) { score = value; angle = a; }
      if (value > 0) local.push({ a, value });
    };

    test(me.angle);
    if (oldAim && oldAim.key === key) test(oldAim.angle);
    for (const t of enemies) {
      const d = dist(me, t);
      const flight = type === "laser" ? 0 : clamp(d / stats(type)[0], 0, 24);
      const q = center(paths[byId.get(t.id)], Math.floor(flight));
      const a = Math.atan2(q.y - me.y, q.x - me.x);
      test(a);
      test(a - e.turn * Q * 0.5);
      test(a + e.turn * Q * 0.5);
    }
    const n = 28;
    for (let i = 0; i < n && clock() < deadline; i++) {
      const j = i === 0 ? 0 : (i % 2 ? 1 : -1) * Math.ceil(i / 2);
      test(me.angle + j * TAU / n);
    }
    local.sort((a, b) => b.value - a.value);
    for (const seed of local.slice(0, 3)) {
      for (const delta of [-0.11, 0.11, -0.055, 0.055]) test(seed.a + delta);
    }
    return { key, score, angle, frame, x: me.x, y: me.y };
  }

  function ownGap(p, own, f, endX, endY) {
    const k = 2 * Math.min(f, own.length / 2 - 1);
    const j = Math.max(0, k - 2);
    return rangeSq(endX - own[j], endY - own[j + 1], p.x - own[k], p.y - own[k + 1]);
  }

  function checkShot(origin, angle, kind, own, horizon, deadline, rough) {
    const p = makeShot(origin, kind, angle);
    const report = { score: 0, unsafe: false, hit: false, nearFrame: Infinity, cut: false };
    const wound = R + p.r;
    let near = Infinity, fragBest = 0, firstHit = Infinity, hitShield = false;
    let density = 0;
    const directOnly = rough && kind === "shotgun";
    for (let f = 1; f <= Math.min(horizon, p.life); f++) {
      if ((f & 7) === 0 && clock() >= deadline) { report.cut = true; break; }
      const x = p.x, y = p.y;
      if (kind === "homing") steerMissile(p, f - 1, own, false);
      bulletFrame(p, null, 0);
      const self2 = ownGap(p, own, f, x, y);
      if (p.age >= p.safe && f <= firstHit + 1) {
        const margin = wound + (rough ? 1 : 2.2);
        if (self2 < margin * margin) {
          report.unsafe = true;
          report.score = -1000;
          return report;
        }
        if (self2 < sq(wound + 12)) density++;
      }
      let hit = false;
      for (let i = 1; i < paths.length; i++) {
        const q = paths[i], k = 2 * f;
        const d2 = rangeSq(x - q[k - 2], y - q[k - 1], p.x - q[k], p.y - q[k + 1]);
        if (d2 < near) { near = d2; report.nearFrame = f; }
        const threshold = wound - (rough ? 0.7 : 1.25 + Math.min(2, f * 0.025));
        if (d2 < threshold * threshold) {
          hit = true;
          if (firstHit === Infinity) { firstHit = f; hitShield = tanks[i].shield > f; }
        }
        if (kind === "frag" && f >= pu.fragDetonateMinAge && f % 2 === 0) {
          const safeGap = R + pu.shrapnelR + pu.shrapnelSpeed * (2 * Q + 4);
          const d = Math.sqrt(d2), range = 58;
          if (self2 > safeGap * safeGap && d < range &&
              (d < 21 || map.clear(p.x, p.y, q[k], q[k + 1], pu.shrapnelR))) {
            const s = 57 - 0.67 * d - 0.24 * f - (tanks[i].shield > f ? 13 : 0);
            fragBest = Math.max(fragBest, s);
          }
        }
      }
      if (hit && kind === "frag") {
        if (self2 < sq(R + pu.shrapnelR + pu.shrapnelSpeed * (Q + 5))) {
          report.unsafe = true; report.score = -1000; return report;
        }
        break;
      }
      if (hit && (directOnly || (!rough && f <= 34))) break;
      if (firstHit < Infinity && f >= firstHit + 16) break;
    }
    report.hit = firstHit < Infinity;
    if (kind === "frag") {
      report.score = fragBest - density * 1.5;
    } else if (report.hit) {
      report.score = (hitShield ? 58 : 91) - firstHit * 0.54 - density * 1.5;
      if (!rough && firstHit > 82 && report.score < 45) report.hit = false;
    } else {
      report.score = Math.max(0, 41 - 1.35 * Math.sqrt(near) - 0.21 * report.nearFrame - 2 * density);
    }
    return report;
  }

  function shotgunShot(origin, own, deadline) {
    let hits = 0, pressure = 0, returns = 0;
    const horizon = Math.min(pu.shotgunLife, 76);
    for (let i = 0; i < Math.min(pu.shotgunCount, pu.shotgunSpread.length); i++) {
      const p = makeShot(origin, "shotgun", origin.angle, pu.shotgunSpread[i]);
      let pelletHit = false, tight = false, close = false;
      for (let f = 1; f <= horizon; f++) {
        if ((f & 7) === 0 && clock() >= deadline) return false;
        const x = p.x, y = p.y;
        bulletFrame(p, null, 0);
        const r = R + p.r;
        if (p.age >= p.safe) {
          const gap = ownGap(p, own, f, x, y);
          if (gap < sq(r + 2.2)) return false;
          if (gap < sq(r + 9)) tight = true;
        }
        for (let j = 1; j < paths.length; j++) {
          const k = 2 * f, q = paths[j];
          const d = rangeSq(x - q[k - 2], y - q[k - 1], p.x - q[k], p.y - q[k + 1]);
          if (f <= 50 && d < sq(r - 2)) pelletHit = true;
          if (f <= 30 && d < sq(r + 7)) close = true;
        }
      }
      hits += Number(pelletHit);
      pressure += Number(close);
      returns += Number(tight);
    }
    const escape = Math.hypot(own[own.length - 2] - me.x, own[own.length - 1] - me.y);
    return hits >= 1 && returns <= (escape > 29 ? 1 : 0) ||
      hits === 0 && pressure >= 3 && returns === 0 && escape > 25 &&
      enemies.some(t => dist(me, t) < 135);
  }

  function homingShot(origin, own, deadline) {
    const p = makeShot(origin, "homing", origin.angle);
    const arm = pu.homingArmAge, horizon = Math.min(pu.homingLife, arm + 54);
    let advantage = 0, chance = false;
    for (let f = 1; f <= horizon; f++) {
      if ((f & 7) === 0 && clock() >= deadline) return false;
      const x = p.x, y = p.y;
      if (p.age === arm) {
        const info = lockInfo(p, f - 1, own);
        advantage = info.ours - info.other;
        if (advantage <= 13) return false;
      }
      steerMissile(p, f - 1, own, false);
      bulletFrame(p, null, 0);
      if (p.age >= arm) {
        const d2 = ownGap(p, own, f, x, y);
        if (d2 < sq(R + p.r + 8)) return false;
        if (p.lock === 0 && d2 < sq(57)) return false;
      }
      for (let i = 1; i < paths.length; i++) {
        const q = paths[i], k = 2 * f;
        const d2 = rangeSq(x - q[k - 2], y - q[k - 1], p.x - q[k], p.y - q[k + 1]);
        if (d2 < sq(R + p.r - 1.7) && f <= arm) return true;
        if (d2 < sq(35) && p.lock !== 0) chance = true;
      }
    }
    return chance || advantage > 10000;
  }

  function detonate(b, own) {
    const deadline = start + 43;
    const early = Math.min(pu.shrapnelLife, 36);
    const follow = Math.min(pu.shrapnelLife, 74);
    const near = enemies.some(t => dist(t, b) < 100);
    if (!near || dist(me, b) < R + pu.shrapnelR + pu.shrapnelSpeed * (Q + 2)) return false;
    let enemyHit = false;
    for (const p of shards(b)) {
      if (ownGap(p, own, 0, p.x, p.y) < sq(R + p.r + 3)) return false;
      for (let f = 1; f <= follow; f++) {
        if ((f & 7) === 0 && clock() >= deadline) return false;
        const x = p.x, y = p.y;
        bulletFrame(p, null, 0);
        if (ownGap(p, own, f, x, y) < sq(R + p.r + (f <= H ? 3.5 : 1.5))) return false;
        if (f > early || enemyHit) continue;
        for (let j = 1; j < paths.length; j++) {
          const q = paths[j], k = 2 * f;
          const reach = R + p.r - 1.7 - (tanks[j].shield > f ? 2.3 : 0);
          if (rangeSq(x - q[k - 2], y - q[k - 1], p.x - q[k], p.y - q[k + 1]) < sq(reach)) {
            enemyHit = true;
            break;
          }
        }
      }
    }
    return enemyHit;
  }
}
