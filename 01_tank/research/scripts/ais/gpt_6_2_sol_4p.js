const tankTroubleBot = (() => {
  const TAU = 2 * Math.PI;
  const EPS = 1e-7;
  const BR = 2.5;             // 子弹对墙半径
  const BULLET_R = 3;         // 子弹对坦克命中半径
  const SUB = 3;
  const clock = typeof performance !== "undefined" &&
    typeof performance.now === "function"
    ? () => performance.now()
    : () => Date.now();

  const actions = [];
  for (const drive of [0, 1, -1]) {
    for (const turn of [0, -1, 1]) actions.push({ drive, turn });
  }

  let mem, env, map;
  let hitT, hitX, hitY;

  const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
  const dist = (ax, ay, bx, by) => Math.hypot(ax - bx, ay - by);
  const wrap = a => {
    a %= TAU;
    return a > Math.PI ? a - TAU : a < -Math.PI ? a + TAU : a;
  };

  function makeMap(arena) {
    const size = env.baseCell;
    const nx = Math.ceil(arena.width / size);
    const ny = Math.ceil(arena.height / size);
    const bins = Array.from({ length: nx * ny }, () => []);
    const walls = arena.walls.map(w => ({
      l: w.x, r: w.x + w.w, t: w.y, b: w.y + w.h
    }));
    const pad = Math.max(env.tankR + 2, BR);

    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      const x0 = clamp(Math.floor((w.l - pad) / size), 0, nx - 1);
      const x1 = clamp(Math.floor((w.r + pad) / size), 0, nx - 1);
      const y0 = clamp(Math.floor((w.t - pad) / size), 0, ny - 1);
      const y1 = clamp(Math.floor((w.b + pad) / size), 0, ny - 1);
      for (let y = y0; y <= y1; y++) {
        for (let x = x0; x <= x1; x++) bins[y * nx + x].push(i);
      }
    }
    return {
      width: arena.width, height: arena.height,
      size, nx, ny, bins, walls, seen: new Uint32Array(walls.length), stamp: 0
    };
  }

  function take(t, nx, ny) {
    if (t >= -EPS && t <= 1 + EPS && t < hitT) {
      hitT = Math.max(0, t);
      hitX = nx;
      hitY = ny;
    }
  }

  function corner(cx, cy, sx, sy, x, y, dx, dy, vv, r) {
    const px = x - cx, py = y - cy;
    const b = px * dx + py * dy;
    if (b >= 0) return;
    const d = b * b - vv * (px * px + py * py - r * r);
    if (d < 0) return;
    const t = (-b - Math.sqrt(d)) / vv;
    if (t < -EPS || t > 1 + EPS || t >= hitT) return;
    const qx = px + dx * t, qy = py + dy * t;
    if (qx * sx >= -EPS && qy * sy >= -EPS) {
      take(t, qx / r, qy / r);
    }
  }

  // 扫掠圆：矩形四条边和四个圆角分别求首次接触。
  function sweep(x, y, dx, dy, r) {
    hitT = Infinity;
    hitX = hitY = 0;
    const ex = x + dx, ey = y + dy;
    if (dx < -EPS && ex < r) take(Math.max(0, (r - x) / dx), 1, 0);
    if (dx > EPS && ex > map.width - r)
      take(Math.max(0, (map.width - r - x) / dx), -1, 0);
    if (dy < -EPS && ey < r) take(Math.max(0, (r - y) / dy), 0, 1);
    if (dy > EPS && ey > map.height - r)
      take(Math.max(0, (map.height - r - y) / dy), 0, -1);

    const lx = Math.min(x, ex), rx = Math.max(x, ex);
    const ty = Math.min(y, ey), by = Math.max(y, ey);
    const x0 = clamp(Math.floor(lx / map.size), 0, map.nx - 1);
    const x1 = clamp(Math.floor(rx / map.size), 0, map.nx - 1);
    const y0 = clamp(Math.floor(ty / map.size), 0, map.ny - 1);
    const y1 = clamp(Math.floor(by / map.size), 0, map.ny - 1);
    const vv = dx * dx + dy * dy;
    const rr = r * r;
    const stamp = map.stamp = (map.stamp + 1) >>> 0;
    if (stamp === 0) map.seen.fill(0xffffffff);

    for (let iy = y0; iy <= y1; iy++) {
      for (let ix = x0; ix <= x1; ix++) {
        const bin = map.bins[iy * map.nx + ix];
        for (let j = 0; j < bin.length; j++) {
          const i = bin[j];
          if (map.seen[i] === stamp) continue;
          map.seen[i] = stamp;
          const w = map.walls[i];
          if (rx < w.l - r || lx > w.r + r ||
              by < w.t - r || ty > w.b + r) continue;

          const qx = x - clamp(x, w.l, w.r);
          const qy = y - clamp(y, w.t, w.b);
          const q2 = qx * qx + qy * qy;
          if (q2 < rr - EPS) {
            let nx, ny;
            if (q2 > EPS) {
              const q = Math.sqrt(q2);
              nx = qx / q;
              ny = qy / q;
            } else {
              const a = x - w.l, b = w.r - x;
              const c = y - w.t, d = w.b - y;
              const m = Math.min(a, b, c, d);
              nx = a <= m + EPS ? -1 : b <= m + EPS ? 1 : 0;
              ny = nx ? 0 : c <= m + EPS ? -1 : 1;
            }
            if (vv < EPS || dx * nx + dy * ny < -EPS) take(0, nx, ny);
            continue;
          }
          if (vv < EPS) continue;

          if (Math.abs(dx) > EPS) {
            const n = dx > 0 ? -1 : 1;
            const t = ((dx > 0 ? w.l : w.r) + n * r - x) / dx;
            const yy = y + dy * t;
            if (yy >= w.t && yy <= w.b) take(t, n, 0);
          }
          if (Math.abs(dy) > EPS) {
            const n = dy > 0 ? -1 : 1;
            const t = ((dy > 0 ? w.t : w.b) + n * r - y) / dy;
            const xx = x + dx * t;
            if (xx >= w.l && xx <= w.r) take(t, 0, n);
          }

          if (lx <= w.l && ty <= w.t) corner(w.l, w.t, -1, -1, x, y, dx, dy, vv, r);
          if (rx >= w.r && ty <= w.t) corner(w.r, w.t, 1, -1, x, y, dx, dy, vv, r);
          if (lx <= w.l && by >= w.b) corner(w.l, w.b, -1, 1, x, y, dx, dy, vv, r);
          if (rx >= w.r && by >= w.b) corner(w.r, w.b, 1, 1, x, y, dx, dy, vv, r);
        }
      }
    }
    return hitT !== Infinity;
  }

  function clear(ax, ay, bx, by, r) {
    return !sweep(ax, ay, bx - ax, by - ay, r);
  }

  function advance(p, dt, r, reflect) {
    for (let k = 0; k < 4 && dt > EPS; k++) {
      const dx = p.vx * dt, dy = p.vy * dt;
      if (!sweep(p.x, p.y, dx, dy, r)) {
        p.x += dx;
        p.y += dy;
        return;
      }
      const t = Math.min(1, hitT);
      p.x += dx * t + hitX * 0.002;
      p.y += dy * t + hitY * 0.002;
      const vn = p.vx * hitX + p.vy * hitY;
      if (vn < 0) {
        p.vx -= (1 + reflect) * vn * hitX;
        p.vy -= (1 + reflect) * vn * hitY;
      }
      p.contacts++;
      dt *= 1 - t;
    }
  }

  function tankStep(p, a) {
    p.a = wrap(p.a + a.turn * env.turn);
    const accel = a.drive * env.acc;
    p.vx = (p.vx + Math.cos(p.a) * accel) * env.fric;
    p.vy = (p.vy + Math.sin(p.a) * accel) * env.fric;
    const v2 = p.vx * p.vx + p.vy * p.vy;
    if (v2 > env.vmax * env.vmax) {
      const k = env.vmax / Math.sqrt(v2);
      p.vx *= k;
      p.vy *= k;
    }
    advance(p, 1, env.tankR, 0.2);
  }

  function makeGraph() {
    const c = env.cell;
    const nx = Math.ceil(map.width / c), ny = Math.ceil(map.height / c);
    const nodes = [];
    const g = new Int16Array(nx * ny);
    g.fill(-1);
    const r = env.tankR + 0.45;
    for (let y = 0; y < ny; y++) {
      for (let x = 0; x < nx; x++) {
        const px = (x * c + Math.min((x + 1) * c, map.width)) / 2;
        const py = (y * c + Math.min((y + 1) * c, map.height)) / 2;
        if (px < r || py < r || px > map.width - r || py > map.height - r ||
            !clear(px, py, px, py, r)) continue;
        g[y * nx + x] = nodes.length;
        nodes.push({ x: px, y: py, adj: [], gx: x, gy: y });
      }
    }
    for (let i = 0; i < nodes.length; i++) {
      const p = nodes[i], k = p.gy * nx + p.gx;
      const next = [p.gx + 1 < nx ? g[k + 1] : -1, p.gy + 1 < ny ? g[k + nx] : -1];
      for (const j of next) {
        if (j < 0) continue;
        const q = nodes[j];
        if (clear(p.x, p.y, q.x, q.y, r)) {
          p.adj.push(j);
          q.adj.push(i);
        }
      }
    }
    return nodes;
  }

  function anchor(p) {
    const nodes = mem.nodes;
    let best = -1, bd = Infinity, fallback = -1, fd = Infinity;
    for (let i = 0; i < nodes.length; i++) {
      const n = nodes[i];
      const d = (p.x - n.x) ** 2 + (p.y - n.y) ** 2;
      if (d < fd) { fd = d; fallback = i; }
      if (d < bd && clear(p.x, p.y, n.x, n.y, env.tankR)) {
        bd = d;
        best = i;
      }
    }
    return best < 0 ? fallback : best;
  }

  function bfs(start) {
    const nodes = mem.nodes;
    const d = new Int16Array(nodes.length), parent = new Int16Array(nodes.length);
    d.fill(-1);
    parent.fill(-1);
    const q = [];
    if (start >= 0) { q.push(start); d[start] = 0; }
    for (let head = 0; head < q.length; head++) {
      const i = q[head], adj = nodes[i].adj;
      for (let k = 0; k < adj.length; k++) {
        const j = adj[(k + mem.sideSeed) % adj.length];
        if (d[j] >= 0) continue;
        d[j] = d[i] + 1;
        parent[j] = i;
        q.push(j);
      }
    }
    return { d, parent, q };
  }

  function readEnemies(s, horizon) {
    const old = mem.enemies;
    const next = new Map(), out = [];
    for (const t of s.tanks) {
      if (t.isYou || t.id === s.you.id || !t.alive) continue;
      const prev = old.get(t.id);
      let vx = 0, vy = 0;
      if (prev) {
        const dt = s.frame - prev.frame;
        if (dt > 0 && dt <= 3 * env.aiEvery) {
          const dx = t.x - prev.x, dy = t.y - prev.y;
          if (Math.hypot(dx, dy) <= env.vmax * dt + env.tankR) {
            vx = 0.77 * dx / dt + 0.23 * prev.vx;
            vy = 0.77 * dy / dt + 0.23 * prev.vy;
            const v = Math.hypot(vx, vy);
            if (v > env.vmax) { vx *= env.vmax / v; vy *= env.vmax / v; }
          }
        }
      }
      next.set(t.id, { x: t.x, y: t.y, frame: s.frame, vx, vy });
      const e = {
        id: t.id, x: t.x, y: t.y, vx, vy,
        a: t.angle, node: anchor(t), trace: new Float32Array(2 * (horizon + 1))
      };
      const p = { x: t.x, y: t.y, vx, vy, contacts: 0 };
      e.trace[0] = p.x;
      e.trace[1] = p.y;
      for (let f = 1; f <= horizon; f++) {
        advance(p, 1, env.tankR, 0.05);
        p.vx *= 0.982;
        p.vy *= 0.982;
        e.trace[2 * f] = p.x;
        e.trace[2 * f + 1] = p.y;
      }
      out.push(e);
    }
    mem.enemies = next;
    return out;
  }

  function updateRoute(s, enemies, danger) {
    const u = s.you, n = mem.nodes;
    const c = env.cell, r = env.tankR;
    let escape = false;
    if (s.frame - mem.mark.f >= 60) {
      escape = dist(u.x, u.y, mem.mark.x, mem.mark.y) < 12 && enemies.length > 0;
      mem.mark = { x: u.x, y: u.y, f: s.frame };
    }
    if (escape) {
      mem.sideSeed++;
      mem.escapeUntil = s.frame + 12 * env.aiEvery;
      mem.avoid = mem.goal;
    }
    let target = enemies.find(e => e.id === mem.target);
    const remap = !target || target.node !== mem.targetNode;
    if (escape || remap || s.frame - mem.routeF >= 4 * env.aiEvery) {
      const start = anchor(u);
      const tree = bfs(start);
      let best = Infinity;
      target = null;
      for (const e of enemies) {
        const eu = dist(u.x, u.y, e.x, e.y) / c;
        const hops = e.node < 0 || tree.d[e.node] < 0 ? eu + 5 : tree.d[e.node];
        const exposed = clear(u.x, u.y, e.x, e.y, BR);
        const score = 0.68 * hops + 0.55 * eu - (exposed ? 0.68 : 0) -
          (e.id === mem.target ? 0.62 : 0);
        if (score < best) { best = score; target = e; }
      }
      const oldTarget = mem.target;
      mem.target = target ? target.id : null;
      mem.targetNode = target ? target.node : -1;
      const escaping = s.frame < mem.escapeUntil;
      const d0 = target ? dist(u.x, u.y, target.x, target.y) : Infinity;
      const nearby = target && d0 < 2.65 * c &&
        (clear(u.x, u.y, target.x, target.y, BR) ||
         (target.node >= 0 && tree.d[target.node] >= 0 && tree.d[target.node] <= 2));
      let goal = target ? target.node : -1;

      if (nearby || escaping || goal < 0) {
        let value = -Infinity;
        goal = -1;
        for (const i of tree.q) {
          const p = n[i], hops = tree.d[i];
          if (hops > (escaping ? 4 : 3)) continue;
          const move = dist(u.x, u.y, p.x, p.y) / c;
          if (move < 0.36) continue;
          const td = target ? dist(p.x, p.y, target.x, target.y) / c : 1.7;
          const los = target && clear(p.x, p.y, target.x, target.y, BR);
          const ideal = enemies.length > 1 ? 1.8 : 1.45;
          let v = -0.76 * Math.abs(td - ideal) - 0.28 * hops + (los ? 0.43 : 0);
          if (target) {
            const dx = u.x - target.x, dy = u.y - target.y;
            const cross = (dx * (p.y - u.y) - dy * (p.x - u.x)) / (c * (d0 + 1));
            v += 0.34 * clamp(cross, -1, 1) * (mem.sideSeed % 2 ? -1 : 1);
            if (d0 < c && !escaping) v += 0.65 * clamp(td - d0 / c, -1, 1);
          }
          let lanes = 0;
          for (const e of enemies) {
            const ed = dist(p.x, p.y, e.x, e.y) / c;
            if (ed < 1.1) v -= 1.65 * (1.1 - ed);
            if (ed < 2.8 && clear(p.x, p.y, e.x, e.y, BR)) lanes++;
          }
          v -= 0.6 * Math.max(0, lanes - 1);
          if (danger && lanes > 0) v -= 0.11 * lanes;
          if (i === mem.goal && oldTarget === mem.target && !escaping) v += 0.34;
          if (escaping) {
            if (i === mem.avoid) v -= 3;
            v += 0.32 * Math.min(hops, 2) + 0.15 * p.adj.length;
          }
          if (v > value) { value = v; goal = i; }
        }
      }

      mem.goal = goal;
      mem.route = [];
      if (goal >= 0 && tree.d[goal] >= 0) {
        for (let i = goal, k = 0; i >= 0 && k < n.length; i = tree.parent[i], k++) {
          mem.route.push(i);
        }
        mem.route.reverse();
      }
      mem.routeF = s.frame;
    }

    const route = mem.route;
    let waypoint = null, after = null;
    for (let j = route.length - 1; j >= 0; j--) {
      const p = n[route[j]];
      if (clear(u.x, u.y, p.x, p.y, r + 0.35)) {
        waypoint = p;
        after = j + 1 < route.length ? n[route[j + 1]] : null;
        break;
      }
    }
    if ((!waypoint || dist(u.x, u.y, waypoint.x, waypoint.y) < 0.16 * c) &&
        target && mem.goal === target.node &&
        clear(u.x, u.y, target.x, target.y, r + 0.35)) {
      waypoint = target;
      after = null;
    }
    if (!waypoint) {
      const i = anchor(u);
      if (i >= 0) waypoint = n[i];
    }
    return { target, waypoint, after };
  }

  function readBullets(s, horizon) {
    const u = s.you, old = mem.bullets;
    const dt = s.frame - mem.bulletF;
    const used = new Set();
    const traces = [];
    const frames = Array.from({ length: horizon + 1 }, () => []);
    const hit = env.tankR + BULLET_R;
    let urgent = false;

    for (const b of s.bullets) {
      const own = b.owner === u.id;
      let born = -Infinity, best = 2.4 * 2.4, match = -1;
      const at = dt * SUB * 2;
      if (dt > 0) {
        for (let i = 0; i < old.length; i++) {
          const q = old[i];
          if (q.owner !== b.owner || used.has(i) || at + 1 >= q.p.length) continue;
          const dx = q.p[at] - b.x, dy = q.p[at + 1] - b.y;
          const pvx = (q.p[at] - q.p[at - 2]) * SUB;
          const pvy = (q.p[at + 1] - q.p[at - 1]) * SUB;
          const err = dx * dx + dy * dy +
            0.08 * ((pvx - b.vx) ** 2 + (pvy - b.vy) ** 2);
          if (err < best) { best = err; match = i; }
        }
      }
      if (match >= 0) {
        used.add(match);
        born = old[match].born;
      } else if (own && mem.shot && s.frame - mem.shot.f <= env.aiEvery &&
                 s.frame > mem.shot.f &&
                 dist(b.x, b.y, mem.shot.x, mem.shot.y) <
                   env.tankR + BULLET_R + (env.bspd + 1.35 * env.vmax) * dt + 4) {
        // 用本次保持段的最早发射时刻，宁可更早解除自弹免疫估计。
        born = mem.shot.f;
      }

      const spd = Math.hypot(b.vx, b.vy);
      const near = dist(b.x, b.y, u.x, u.y);
      const relevant = near <= (spd + env.vmax) * horizon + hit + 20;
      const count = Math.max(0, Math.min(relevant ? horizon : 2 * env.aiEvery,
        Number.isFinite(born) ? born + env.blife - s.frame : Infinity));
      const trace = {
        p: new Float32Array(2 * (count * SUB + 1)), owner: b.owner, born
      };
      traces.push(trace);
      const p = { x: b.x, y: b.y, vx: b.vx, vy: b.vy, contacts: 0 };
      trace.p[0] = p.x;
      trace.p[1] = p.y;
      for (let f = 1; f <= count; f++) {
        let close = false;
        const reach = env.vmax * f + hit + 17 + spd / SUB;
        for (let j = 1; j <= SUB; j++) {
          advance(p, 1 / SUB, BR, 1);
          const a = 2 * ((f - 1) * SUB + j);
          trace.p[a] = p.x;
          trace.p[a + 1] = p.y;
          if ((p.x - u.x) ** 2 + (p.y - u.y) ** 2 < reach * reach) close = true;
        }
        if (relevant && close && (!own || s.frame + f - 1 - born >= env.selfSafe)) {
          frames[f].push(trace.p);
          if (f <= 3 * env.aiEvery) urgent = true;
        }
      }
    }
    mem.bullets = traces;
    mem.bulletF = s.frame;
    return { frames, urgent };
  }

  // 两个运动点在这一小段内的最近距离平方。
  function relativeD2(x, y, dx, dy) {
    const v2 = dx * dx + dy * dy;
    const t = v2 > EPS ? clamp(-(x * dx + y * dy) / v2, 0, 1) : 0;
    const px = x + dx * t, py = y + dy * t;
    return px * px + py * py;
  }

  function dangerCost(list, f, x, y, px, py) {
    const r = env.tankR + BULLET_R + 0.65;
    const soft = r + 12;
    const dx = (px - x) / SUB, dy = (py - y) / SUB;
    let cost = 0;
    for (const b of list) {
      const k = 2 * (f - 1) * SUB;
      if (Math.abs(b[k] - x) > soft + 7 || Math.abs(b[k + 1] - y) > soft + 7) continue;
      let sq = Infinity;
      for (let j = 0; j < SUB; j++) {
        const i = k + 2 * j;
        sq = Math.min(sq, relativeD2(
          x + j * dx - b[i], y + j * dy - b[i + 1],
          dx - (b[i + 2] - b[i]), dy - (b[i + 3] - b[i + 1])
        ));
      }
      if (sq < r * r) cost += 83 + 2 * (r - Math.sqrt(sq));
      else if (sq < soft * soft) cost += 2.3 * ((soft - Math.sqrt(sq)) / (soft - r)) ** 2;
    }
    return cost / (1 + f * 0.035);
  }

  function tankPose(u) {
    return { x: u.x, y: u.y, a: wrap(u.angle), vx: u.vx, vy: u.vy, contacts: 0 };
  }

  function predictSelf(u, plan, horizon) {
    const p = tankPose(u);
    const out = new Float32Array(2 * (horizon + 1));
    out[0] = p.x;
    out[1] = p.y;
    for (let f = 1; f <= horizon; f++) {
      const i = Math.floor((f - 1) / env.aiEvery);
      tankStep(p, i < plan.length ? actions[plan[i]] : actions[0]);
      out[2 * f] = p.x;
      out[2 * f + 1] = p.y;
    }
    return out;
  }

  function launch(p, a) {
    const cx = Math.cos(a), sy = Math.sin(a);
    let muzzle = env.tankR + BULLET_R;
    if (sweep(p.x, p.y, cx * muzzle, sy * muzzle, BR)) {
      muzzle *= Math.max(0, hitT - 0.015);
    }
    return {
      x: p.x + cx * muzzle, y: p.y + sy * muzzle,
      vx: env.bspd * cx + 0.35 * p.vx,
      vy: env.bspd * sy + 0.35 * p.vy, contacts: 0
    };
  }

  function shotTest(pose, angle, enemies, self, horizon, offset) {
    const p = launch(pose, angle);
    const r = env.tankR + BULLET_R;
    const aimR = r + 8;
    let aim = 0, hit = 0, when = Infinity, risk = 0;
    for (let f = 1; f <= horizon; f++) {
      const x = p.x, y = p.y;
      for (let j = 0; j < SUB; j++) advance(p, 1 / SUB, BR, 1);
      const dx = p.x - x, dy = p.y - y;
      const k = 2 * (f + offset);
      const weight = 1 / (1 + 0.010 * f + 0.23 * p.contacts);
      for (const e of enemies) {
        const q = e.trace;
        const rx = x - q[k - 2], ry = y - q[k - 1];
        if (Math.abs(rx) > aimR + 7 || Math.abs(ry) > aimR + 7) continue;
        const d = relativeD2(rx, ry, dx - q[k] + q[k - 2], dy - q[k + 1] + q[k - 1]);
        if (d < aimR * aimR) {
          const dd = Math.sqrt(d);
          aim = Math.max(aim, weight * (1 - dd / aimR));
          if (dd < r - 0.25) {
            const v = weight * (0.42 + 0.58 * (1 - dd / r));
            if (v > hit) { hit = v; when = f; }
          }
        }
      }
      if (f >= env.selfSafe) {
        const rx = x - self[k - 2], ry = y - self[k - 1];
        const rr = r + 5;
        if (Math.abs(rx) < rr + 8 && Math.abs(ry) < rr + 8) {
          const d = relativeD2(rx, ry, dx - self[k] + self[k - 2],
            dy - self[k + 1] + self[k - 1]);
          if (d < rr * rr) {
            const w = d < r * r ? 0.95 : 0.30 * (rr - Math.sqrt(d)) / (rr - r);
            risk = Math.max(risk, w / (1 + 0.009 * (f - env.selfSafe)) *
              (when + 4 < f ? 0.47 : 1));
          }
        }
      }
    }
    return { a: wrap(angle), aim, hit, when, risk };
  }

  function chooseAim(s, enemies, target, horizon, deadline) {
    if (!target || s.you.bullets >= env.bmax) return null;
    const u = s.you;
    const cached = mem.aim;
    if (cached && s.frame - cached.f < 4 * env.aiEvery &&
        cached.target === target.id &&
        dist(cached.x, cached.y, u.x, u.y) < env.cell * 0.32) return cached.best;
    if (clock() >= deadline) return null;

    const p = tankPose(u);
    const self = predictSelf(u, [mem.lastAction], horizon + 1);
    const lead = clamp((dist(u.x, u.y, target.x, target.y) - env.tankR) / env.bspd, 0, horizon);
    const direct = Math.atan2(target.y - u.y + (target.vy - 0.35 * u.vy) * lead,
      target.x - u.x + (target.vx - 0.35 * u.vx) * lead);
    const step = env.turn * env.aiEvery;
    let best = null, value = 0.12;
    function tryAngle(a) {
      const q = shotTest(p, a, enemies, self, horizon, 0);
      const v = Math.max(q.aim * 0.83, q.hit) - 0.86 * q.risk -
        0.075 * Math.abs(wrap(a - u.angle));
      if (v > value) { best = q; value = v; }
    }

    tryAngle(direct);
    const aligned = u.angle + Math.round(wrap(direct - u.angle) / step) * step;
    for (const a of [u.angle, aligned, aligned - step, aligned + step]) {
      if (clock() >= deadline) break;
      tryAngle(a);
    }
    const bins = 28;
    for (let i = 0; i < bins && clock() < deadline; i++) {
      tryAngle(direct + TAU * ((i * 11) % bins) / bins);
    }
    if (best) {
      const a = best.a;
      for (const d of [-0.11, 0.11, -0.055, 0.055]) {
        if (clock() >= deadline) break;
        tryAngle(a + d);
      }
    }
    mem.aim = { f: s.frame, target: target.id, x: u.x, y: u.y, best };
    return best;
  }

  function planMove(s, nav, enemies, threats, aim, ready, horizon, deadline) {
    const block = env.aiEvery;
    const root = tankPose(s.you);
    root.score = 0;
    root.act = mem.lastAction;
    root.first = -1;
    root.parent = null;
    const goal = nav.waypoint, follow = nav.after;
    const r = env.tankR;
    const turnDead = Math.max(0.12, Math.min(0.16, block * env.turn * 0.64));
    let beam = [root];

    for (let f0 = 0; f0 + block <= horizon; f0 += block) {
      if (f0 > 0 && clock() >= deadline) break;
      const next = [];
      for (const prev of beam) {
        const from = goal ? dist(prev.x, prev.y, goal.x, goal.y) : 0;
        for (let i = 0; i < actions.length; i++) {
          const a = actions[i], last = actions[prev.act];
          const p = {
            x: prev.x, y: prev.y, a: prev.a, vx: prev.vx, vy: prev.vy, contacts: 0,
            score: prev.score, act: i, first: f0 ? prev.first : i, parent: prev
          };
          let penalty = 0;
          for (let j = 1; j <= block; j++) {
            const x = p.x, y = p.y, f = f0 + j;
            tankStep(p, a);
            const list = threats.frames[f];
            if (list.length) penalty += dangerCost(list, f, x, y, p.x, p.y);
            if (j === block) {
              const k = 2 * f;
              for (const e of enemies) {
                const d = dist(p.x, p.y, e.trace[k], e.trace[k + 1]);
                if (d < 3.3 * r) penalty += 0.9 * (3.3 * r - d);
              }
            }
          }

          let stage = 0;
          if (goal) {
            const to = dist(p.x, p.y, goal.x, goal.y);
            const look = follow && to < 2.7 * r ? follow : goal;
            const face = Math.atan2(look.y - p.y, look.x - p.x);
            const err = Math.abs(wrap(face - p.a));
            stage += Math.max(0, from - 0.65 * r) - Math.max(0, to - 0.65 * r);
            if (to > r || look !== goal) {
              stage -= (aim ? 0.88 : 1.55) * (1 - Math.cos(err));
              if (a.drive > 0 && err < 0.8) stage += 0.23;
            }
          }
          if (aim) {
            const err = Math.abs(wrap(aim.a - p.a));
            const canUse = Math.max(0.24, aim.hit - aim.risk);
            stage -= (ready ? 2.15 : 1.15) * canUse * Math.max(0, err - turnDead);
            if (ready && f0 === 0 && err <= turnDead) stage += canUse * 1.35;
          }
          if (a.drive < 0) stage -= threats.urgent ? 0.48 : 1.65;
          if (a.drive !== last.drive) stage -= a.drive * last.drive < 0 ? 0.85 : 0.27;
          if (a.turn !== last.turn) stage -= a.turn * last.turn < 0 ? 0.55 : 0.14;
          stage -= 0.53 * p.contacts;
          p.score += stage / (1 + f0 * 0.034) - penalty;
          next.push(p);
        }
      }
      next.sort((a, b) => b.score - a.score);
      beam = [];
      const count = new Uint8Array(actions.length);
      for (const p of next) {
        if (count[p.first] >= 2) continue;
        count[p.first]++;
        beam.push(p);
        if (beam.length === 9) break;
      }
    }

    const plan = [];
    let p = beam[0];
    while (p.parent) { plan.push(p.act); p = p.parent; }
    plan.reverse();
    return plan.length ? plan : [0];
  }

  function shouldFire(s, enemies, action, plan, horizon) {
    if (!enemies.length) return false;
    const p0 = tankPose(s.you), p1 = { ...p0 };
    tankStep(p1, action);
    const self = predictSelf(s.you, plan, horizon + 1);
    // 两个出膛姿态覆盖这一物理帧内先开火、先更新车体的顺序差异。
    const q0 = shotTest(p0, p0.a, enemies, self, horizon, 0);
    const q1 = shotTest(p1, p1.a, enemies, self, horizon, 1);
    const hi = Math.max(q0.hit, q1.hit), lo = Math.min(q0.hit, q1.hit);
    const risk = Math.max(q0.risk, q1.risk);
    const lastSlot = s.you.bullets >= env.bmax - 1;
    const near = Math.min(q0.when, q1.when) <= 5 * env.aiEvery;
    if (risk > 0.50 || hi < 0.25) return false;
    if (action.turn && lo < 0.17 && !near) return false;
    const value = 0.68 * hi + 0.32 * lo - 0.79 * risk;
    if (lastSlot) return value >= (near ? 0.40 : 0.49) && lo >= 0.24;
    return value >= (near ? 0.26 : 0.31);
  }

  return function decide(s) {
    const t0 = clock();
    env = s.env;
    if (!s.you || !s.you.alive) return {};
    if (!mem || mem.round !== s.round || s.frame < mem.frame) {
      map = makeMap(s.arena);
      mem = {
        round: s.round, frame: s.frame, nodes: makeGraph(), enemies: new Map(),
        bullets: [], bulletF: s.frame, shot: null, lastFire: -Infinity,
        target: null, targetNode: -1, route: [], routeF: -Infinity,
        lastAction: 0, goal: -1, aim: null, sideSeed: 0,
        mark: { x: s.you.x, y: s.you.y, f: s.frame },
        escapeUntil: -Infinity, avoid: -1
      };
    }
    mem.frame = s.frame;

    const shotH = Math.max(1, Math.min(env.blife, 132));
    const moveH = env.aiEvery * 10;
    const enemies = readEnemies(s, Math.max(shotH + 1, moveH));
    if (!enemies.length) return {};

    const threats = readBullets(s, moveH);
    const nav = updateRoute(s, enemies, threats.urgent);
    const ready = s.you.bullets < env.bmax && s.frame - mem.lastFire >= env.fcool;
    const soon = s.frame - mem.lastFire + 3 * env.aiEvery >= env.fcool;
    const aim = soon ? chooseAim(s, enemies, nav.target, shotH,
      t0 + (threats.urgent ? 8 : 14)) : null;
    const plan = planMove(s, nav, enemies, threats, aim, ready, moveH,
      t0 + (ready ? 28 : 33));
    const i = plan[0], a = actions[i];

    const fire = ready && clock() < t0 + 36 && shouldFire(s, enemies, a, plan, shotH);
    if (fire) {
      mem.lastFire = s.frame;
      mem.shot = { f: s.frame, x: s.you.x, y: s.you.y };
    }
    mem.lastAction = i;
    return {
      up: a.drive > 0,
      down: a.drive < 0,
      left: a.turn < 0,
      right: a.turn > 0,
      fire
    };
  };
})();

function ai(state) {
  return tankTroubleBot(state);
}
