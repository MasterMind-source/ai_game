function ai(state) {
  const empty = { up: false, down: false, left: false, right: false, fire: false };
  if (!state || !state.you || !state.you.alive) return empty;

  const W = state.arena.width, H = state.arena.height;
  const env = state.env;
  const me = state.you;
  const walls = state.arena.walls;
  const TAU = Math.PI * 2;
  const CELL = env.cell;
  const COLS = Math.round(W / CELL);
  const ROWS = Math.round(H / CELL);

  function normAngle(a) {
    while (a > Math.PI) a -= TAU;
    while (a < -Math.PI) a += TAU;
    return a;
  }
  function dist(ax, ay, bx, by) {
    return Math.hypot(ax - bx, ay - by);
  }
  function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }

  function circleHitsWall(x, y, r) {
    for (const w of walls) {
      const cx = clamp(x, w.x, w.x + w.w);
      const cy = clamp(y, w.y, w.y + w.h);
      if ((x - cx) * (x - cx) + (y - cy) * (y - cy) < r * r) return true;
    }
    return false;
  }

  function segmentHitsWall(x1, y1, x2, y2, r) {
    const dx = x2 - x1, dy = y2 - y1;
    const len2 = dx * dx + dy * dy;
    if (len2 < 0.0001) return circleHitsWall(x1, y1, r);
    for (const w of walls) {
      const minX = w.x - r, maxX = w.x + w.w + r;
      const minY = w.y - r, maxY = w.y + w.h + r;
      let tmin = 0, tmax = 1;
      if (Math.abs(dx) < 1e-9) {
        if (x1 < minX || x1 > maxX) continue;
      } else {
        let t1 = (minX - x1) / dx;
        let t2 = (maxX - x1) / dx;
        if (t1 > t2) { const tmp = t1; t1 = t2; t2 = tmp; }
        tmin = Math.max(tmin, t1);
        tmax = Math.min(tmax, t2);
        if (tmin > tmax) continue;
      }
      if (Math.abs(dy) < 1e-9) {
        if (y1 < minY || y1 > maxY) continue;
      } else {
        let t1 = (minY - y1) / dy;
        let t2 = (maxY - y1) / dy;
        if (t1 > t2) { const tmp = t1; t1 = t2; t2 = tmp; }
        tmin = Math.max(tmin, t1);
        tmax = Math.min(tmax, t2);
        if (tmin > tmax) continue;
      }
      if (tmax >= 0 && tmin <= 1) return true;
    }
    return false;
  }

  function hasLOS(x1, y1, x2, y2, r) {
    return !segmentHitsWall(x1, y1, x2, y2, r === undefined ? env.tankR : r);
  }

  function resolveWalls(x, y, r) {
    for (let pass = 0; pass < 2; pass++) {
      for (const w of walls) {
        const cx = clamp(x, w.x, w.x + w.w);
        const cy = clamp(y, w.y, w.y + w.h);
        let dx = x - cx, dy = y - cy;
        let d2 = dx * dx + dy * dy;
        if (d2 < r * r) {
          let d = Math.sqrt(d2);
          if (d < 0.0001) {
            const left = Math.abs(x - w.x), right = Math.abs(x - (w.x + w.w));
            const top = Math.abs(y - w.y), bottom = Math.abs(y - (w.y + w.h));
            const m = Math.min(left, right, top, bottom);
            if (m === left) x = w.x - r;
            else if (m === right) x = w.x + w.w + r;
            else if (m === top) y = w.y - r;
            else y = w.y + w.h + r;
          } else {
            const push = (r - d) / d;
            x += dx * push;
            y += dy * push;
          }
        }
      }
    }
    return { x: clamp(x, r, W - r), y: clamp(y, r, H - r) };
  }

  // ---------- Round-local memory ----------
  if (typeof ai._round !== "number" || ai._round !== state.round) {
    ai._round = state.round;
    ai._lastFire = -999;
    ai._path = null;
    ai._pathFrame = -999;
    ai._bfsFrame = -999;
    ai._bfs = null;
    ai._stuckFrame = state.frame;
    ai._stuckPos = { x: me.x, y: me.y };
    ai._stuckMode = 0;
    ai._lastMove = null;
  }

  const mem = ai;
  const enemies = state.tanks.filter(t => !t.isYou && t.alive);

  // ---------- Grid graph and single-source BFS ----------
  const nodes = [];
  for (let row = 0; row < ROWS; row++) {
    for (let col = 0; col < COLS; col++) {
      nodes.push({ x: col * CELL + CELL / 2, y: row * CELL + CELL / 2, col, row });
    }
  }
  const nidx = (c, r) => r * COLS + c;
  const graph = Array.from({ length: nodes.length }, () => []);

  if (!mem._graph || mem._graphRound !== state.round) {
    for (let r = 0; r < ROWS; r++) {
      for (let c = 0; c < COLS; c++) {
        const i = nidx(c, r), a = nodes[i];
        const dirs = [[1, 0], [-1, 0], [0, 1], [0, -1]];
        for (const [dc, dr] of dirs) {
          const c2 = c + dc, r2 = r + dr;
          if (c2 < 0 || c2 >= COLS || r2 < 0 || r2 >= ROWS) continue;
          const b = nodes[nidx(c2, r2)];
          if (!segmentHitsWall(a.x, a.y, b.x, b.y, env.tankR + 1)) graph[i].push(nidx(c2, r2));
        }
      }
    }
    mem._graph = graph;
    mem._graphRound = state.round;
  }

  function nearestNode(x, y) {
    let best = 0, bd = Infinity;
    for (let i = 0; i < nodes.length; i++) {
      const d = (nodes[i].x - x) ** 2 + (nodes[i].y - y) ** 2;
      if (d < bd) { bd = d; best = i; }
    }
    return best;
  }

  function runBFS() {
    const src = nearestNode(me.x, me.y);
    const q = [src];
    const distMap = new Array(nodes.length).fill(-1);
    const prev = new Array(nodes.length).fill(-1);
    distMap[src] = 0;
    for (let head = 0; head < q.length; head++) {
      const u = q[head];
      for (const v of mem._graph[u]) {
        if (distMap[v] === -1) {
          distMap[v] = distMap[u] + 1;
          prev[v] = u;
          q.push(v);
        }
      }
    }
    return { src, dist: distMap, prev };
  }

  if (state.frame - mem._bfsFrame >= 12 || !mem._bfs) {
    mem._bfs = runBFS();
    mem._bfsFrame = state.frame;
  }
  const bfs = mem._bfs;

  function bfsTo(x, y) {
    let target = nearestNode(x, y);
    if (bfs.dist[target] < 0) {
      let bd = Infinity;
      for (let i = 0; i < nodes.length; i++) {
        if (bfs.dist[i] >= 0) {
          const d = dist(nodes[i].x, nodes[i].y, x, y);
          if (d < bd) { bd = d; target = i; }
        }
      }
    }
    const path = [];
    let cur = target;
    while (cur !== -1 && cur !== bfs.src) {
      path.push(cur);
      cur = bfs.prev[cur];
    }
    path.reverse();
    return { node: target, steps: bfs.dist[target], path };
  }

  // ---------- Bullet threat prediction ----------
  function bulletPath(b, horizon) {
    const pts = [];
    let x = b.x, y = b.y;
    let vx = b.vx, vy = b.vy;
    const r = b.r || 3;
    for (let f = 0; f < horizon; f++) {
      for (let sub = 0; sub < 2; sub++) {
        x += vx * 0.5;
        y += vy * 0.5;
        for (const w of walls) {
          const cx = clamp(x, w.x, w.x + w.w);
          const cy = clamp(y, w.y, w.y + w.h);
          let dx = x - cx, dy = y - cy;
          const d2 = dx * dx + dy * dy;
          if (d2 < r * r) {
            let d = Math.sqrt(d2) || 0.01;
            let nx = dx / d, ny = dy / d;
            if (Math.abs(dx) > Math.abs(dy)) ny = 0; else nx = 0;
            x += nx * (r - d);
            y += ny * (r - d);
            const dot = vx * nx + vy * ny;
            vx -= 2 * dot * nx;
            vy -= 2 * dot * ny;
          }
        }
      }
      if (f % 3 === 0) pts.push({ x, y, f });
    }
    return pts;
  }

  const threatPaths = [];
  for (const b of state.bullets) {
    const selfSafe =
      (b.kind === "normal" && b.age < env.selfSafe) ||
      (b.kind === "frag" && b.age < env.selfSafe) ||
      (b.kind === "shotgun" && b.age < env.powerups.shotgunSelfSafe) ||
      (b.kind === "homing" && b.age < env.powerups.homingArmAge);
    if (b.owner === me.id && selfSafe) continue;
    const horizon = b.kind === "shrapnel" ? 45 : b.kind === "shotgun" ? 55 : 70;
    const path = bulletPath(b, Math.min(horizon, b.life - b.age));
    let danger = false;
    const hitR = env.tankR + b.r + 5;
    for (const p of path) {
      if (dist(p.x, p.y, me.x, me.y) < hitR) { danger = true; break; }
    }
    if (b.kind === "homing" && b.age >= env.powerups.homingArmAge &&
        (b.targetId === me.id || dist(b.x, b.y, me.x, me.y) < 140)) danger = true;
    if (danger) threatPaths.push({ b, pts: path });
  }

  function simulate(input, frames) {
    let x = me.x, y = me.y, a = me.angle;
    let vx = me.vx, vy = me.vy;
    let minThreat = Infinity;
    for (let f = 0; f < frames; f++) {
      if (input.left) a -= env.turn;
      if (input.right) a += env.turn;
      const fx = Math.cos(a), fy = Math.sin(a);
      if (input.up) { vx += fx * env.acc; vy += fy * env.acc; }
      if (input.down) { vx -= fx * env.acc; vy -= fy * env.acc; }
      vx *= env.fric; vy *= env.fric;
      const sp = Math.hypot(vx, vy);
      if (sp > env.vmax) { vx *= env.vmax / sp; vy *= env.vmax / sp; }
      x += vx; y += vy;
      const p = resolveWalls(x, y, env.tankR);
      x = p.x; y = p.y;

      for (const tp of threatPaths) {
        const hitR = env.tankR + tp.b.r + 2;
        for (const pt of tp.pts) {
          if (Math.abs(pt.f - f) <= 3) {
            minThreat = Math.min(minThreat, dist(x, y, pt.x, pt.y) - hitR);
          }
        }
      }
    }
    let wallPenalty = 0;
    if (circleHitsWall(x + 10, y, env.tankR) || circleHitsWall(x - 10, y, env.tankR) ||
        circleHitsWall(x, y + 10, env.tankR) || circleHitsWall(x, y - 10, env.tankR)) wallPenalty = 8;
    return { x, y, minThreat, wallPenalty };
  }

  let action = { up: false, down: false, left: false, right: false, fire: false };

  if (threatPaths.length) {
    const candidates = [
      { up: true, down: false, left: false, right: false },
      { up: false, down: true, left: false, right: false },
      { up: true, down: false, left: true, right: false },
      { up: true, down: false, left: false, right: true },
      { up: false, down: true, left: true, right: false },
      { up: false, down: true, left: false, right: true },
      { up: false, down: false, left: true, right: false },
      { up: false, down: false, left: false, right: true }
    ];
    let best = null, bestScore = -Infinity;
    for (const c of candidates) {
      const s = simulate(c, 24);
      const score = s.minThreat - s.wallPenalty * 4 - dist(s.x, s.y, me.x, me.y) * 0.02;
      if (score > bestScore) { bestScore = score; best = c; }
    }
    if (best && bestScore < 12) {
      action = { up: best.up, down: best.down, left: best.left, right: best.right, fire: false };
      mem._lastMove = action;
      return action;
    }
  }

  // ---------- Target selection ----------
  let target = null;
  let targetRoute = null;
  let bestScore = Infinity;

  for (const e of enemies) {
    const route = bfsTo(e.x, e.y);
    const eu = dist(me.x, me.y, e.x, e.y);
    const score = (route.steps < 0 ? 999 : route.steps) * 28 + eu * 0.15;
    if (score < bestScore) {
      bestScore = score;
      target = { x: e.x, y: e.y, type: "enemy", tank: e };
      targetRoute = route;
    }
  }

  if (env.powerupsEnabled) {
    for (const p of state.pickups) {
      if (me.weapon && p.type !== "shield") continue;
      if (p.type === "shield" && me.shield > 0) continue;
      const route = bfsTo(p.x, p.y);
      if (route.steps < 0) continue;
      const score = route.steps * 30 + dist(me.x, me.y, p.x, p.y) * 0.25 +
        (p.type === "shield" ? 12 : 0);
      if (score < bestScore) {
        bestScore = score;
        target = { x: p.x, y: p.y, type: "pickup", pickup: p };
        targetRoute = route;
      }
    }
  }

  // ---------- Pathing and stuck recovery ----------
  if (state.frame - mem._stuckFrame >= 60) {
    const moved = dist(me.x, me.y, mem._stuckPos.x, mem._stuckPos.y);
    if (moved < 13) mem._stuckMode = (mem._stuckMode + 1) % 2;
    else mem._stuckMode = 0;
    mem._stuckFrame = state.frame;
    mem._stuckPos = { x: me.x, y: me.y };
  }

  let goal = null;
  if (targetRoute && targetRoute.path.length) {
    if (state.frame - mem._pathFrame >= 16 || !mem._path ||
        mem._pathGoalX !== target.x || mem._pathGoalY !== target.y) {
      const full = targetRoute.path.map(i => nodes[i]);
      const shortened = [];
      let from = { x: me.x, y: me.y };
      for (let i = 0; i < full.length; i++) {
        let reach = i;
        for (let j = full.length - 1; j >= i; j--) {
          if (hasLOS(from.x, from.y, full[j].x, full[j].y, env.tankR + 1)) {
            reach = j;
            break;
          }
        }
        shortened.push(full[reach]);
        from = full[reach];
        i = reach;
      }
      mem._path = shortened;
      mem._pathFrame = state.frame;
      mem._pathGoalX = target.x;
      mem._pathGoalY = target.y;
    }
    while (mem._path && mem._path.length &&
           hasLOS(me.x, me.y, mem._path[0].x, mem._path[0].y, env.tankR + 1) &&
           dist(me.x, me.y, mem._path[0].x, mem._path[0].y) < 14) {
      mem._path.shift();
    }
    if (mem._path && mem._path.length) goal = mem._path[0];
    else goal = { x: target.x, y: target.y };
  } else if (target) {
    goal = { x: target.x, y: target.y };
  }

  if (goal) {
    if (mem._stuckMode) {
      action.down = true;
      if (mem._stuckMode === 1) action.left = true;
      else action.right = true;
    } else {
      const want = Math.atan2(goal.y - me.y, goal.x - me.x);
      const diff = normAngle(want - me.angle);
      if (Math.abs(diff) > 0.14) {
        if (diff > 0) action.right = true;
        else action.left = true;
      }
      if (Math.abs(diff) < 0.75) action.up = true;
      if (Math.abs(diff) > 2.2) action.down = true;
    }
  }

  // ---------- Laser reflection safety ----------
  function rayWall(x, y, a, maxRange) {
    const dx = Math.cos(a), dy = Math.sin(a);
    let best = null;
    for (const w of walls) {
      const minX = w.x - 0.5, maxX = w.x + w.w + 0.5;
      const minY = w.y - 0.5, maxY = w.y + w.h + 0.5;
      let tmin = 0, tmax = maxRange;
      if (Math.abs(dx) < 1e-9) {
        if (x < minX || x > maxX) continue;
      } else {
        let t1 = (minX - x) / dx, t2 = (maxX - x) / dx;
        if (t1 > t2) { const tmp = t1; t1 = t2; t2 = tmp; }
        tmin = Math.max(tmin, t1); tmax = Math.min(tmax, t2);
        if (tmin > tmax) continue;
      }
      if (Math.abs(dy) < 1e-9) {
        if (y < minY || y > maxY) continue;
      } else {
        let t1 = (minY - y) / dy, t2 = (maxY - y) / dy;
        if (t1 > t2) { const tmp = t1; t1 = t2; t2 = tmp; }
        tmin = Math.max(tmin, t1); tmax = Math.min(tmax, t2);
        if (tmin > tmax) continue;
      }
      if (tmax >= 0 && tmin >= 0 && tmin <= maxRange) {
        if (!best || tmin < best.t) {
          const hx = x + dx * tmin, hy = y + dy * tmin;
          let nx = 0, ny = 0;
          const dl = Math.abs(hx - w.x), dr = Math.abs(hx - (w.x + w.w));
          const dt = Math.abs(hy - w.y), db = Math.abs(hy - (w.y + w.h));
          const m = Math.min(dl, dr, dt, db);
          if (m === dl) nx = -1;
          else if (m === dr) nx = 1;
          else if (m === dt) ny = -1;
          else ny = 1;
          best = { t: tmin, x: hx, y: hy, nx, ny, wall: w };
        }
      }
    }
    return best;
  }

  function pointSegmentDist(px, py, x1, y1, x2, y2) {
    const dx = x2 - x1, dy = y2 - y1;
    const l2 = dx * dx + dy * dy;
    if (l2 < 1e-9) return { d: dist(px, py, x1, y1), t: 0 };
    let t = ((px - x1) * dx + (py - y1) * dy) / l2;
    t = clamp(t, 0, 1);
    const qx = x1 + dx * t, qy = y1 + dy * t;
    return { d: dist(px, py, qx, qy), t: t * Math.sqrt(l2) };
  }

  function laserCanFire() {
    const cfg = env.powerups;
    let x = me.x, y = me.y, a = me.angle;
    let remain = cfg.laserMaxRange;
    let bounced = false;
    for (let k = 0; k <= cfg.laserMaxBounces; k++) {
      const hit = rayWall(x, y, a, remain);
      const endT = hit ? hit.t : remain;
      const ex = x + Math.cos(a) * endT;
      const ey = y + Math.sin(a) * endT;

      let enemyT = Infinity;
      for (const e of enemies) {
        const s = pointSegmentDist(e.x, e.y, x, y, ex, ey);
        if (s.d < cfg.laserHitDist && s.t < enemyT) enemyT = s.t;
      }
      if (bounced) {
        const self = pointSegmentDist(me.x, me.y, x, y, ex, ey);
        if (self.d < cfg.laserHitDist && self.t < enemyT) return false;
      }
      if (enemyT < Infinity) return true;
      if (!hit) return false;
      const dx = Math.cos(a), dy = Math.sin(a);
      const dot = dx * hit.nx + dy * hit.ny;
      const rx = dx - 2 * dot * hit.nx;
      const ry = dy - 2 * dot * hit.ny;
      a = Math.atan2(ry, rx);
      x = hit.x + hit.nx * 0.6;
      y = hit.y + hit.ny * 0.6;
      remain -= hit.t;
      bounced = true;
      if (remain <= 0) return false;
    }
    return false;
  }

  // ---------- Firing ----------
  const cooled = state.frame - mem._lastFire >= env.fcool;
  let fire = false;

  function aimInfo(t) {
    const d = dist(me.x, me.y, t.x, t.y);
    const want = Math.atan2(t.y - me.y, t.x - me.x);
    return { d, diff: Math.abs(normAngle(want - me.angle)), los: hasLOS(me.x, me.y, t.x, t.y, env.tankR) };
  }

  if (me.weapon) {
    const wp = me.weapon;
    if (wp.type === "laser" && cooled && wp.ammo > 0) {
      fire = laserCanFire();
    } else if (wp.type === "frag") {
      if (!wp.armed && cooled && wp.ammo > 0 && enemies.length) {
        let near = null;
        for (const e of enemies) {
          const ai2 = aimInfo(e);
          if (ai2.los && ai2.d > 75 && ai2.d < 320 && ai2.diff < 0.22) {
            if (!near || ai2.d < near.d) near = ai2;
          }
        }
        fire = !!near;
      } else if (wp.armed && wp.armAge >= 8 && wp.projectileId !== null && wp.projectileId !== undefined) {
        const bomb = state.bullets.find(b => b.id === wp.projectileId);
        if (bomb) {
          let enemyNear = Infinity;
          for (const e of enemies) enemyNear = Math.min(enemyNear, dist(bomb.x, bomb.y, e.x, e.y));
          const selfD = dist(bomb.x, bomb.y, me.x, me.y);
          fire = enemyNear < 65 && selfD > 95;
        }
      }
    } else if (wp.type === "homing" && cooled && wp.ammo > 0 && enemies.length) {
      const e = enemies[0];
      const ai2 = aimInfo(e);
      fire = (ai2.los || bfsTo(e.x, e.y).steps <= 6) && ai2.diff < 0.25;
    } else if (wp.type === "shotgun" && cooled && wp.ammo > 0 && enemies.length) {
      let bestA = null;
      for (const e of enemies) {
        const ai2 = aimInfo(e);
        const wallClose = circleHitsWall(me.x + Math.cos(me.angle) * 18, me.y + Math.sin(me.angle) * 18, env.tankR);
        if (ai2.los && ai2.d > 55 && ai2.d < 240 && ai2.diff < 0.2 && !wallClose) {
          if (!bestA || ai2.d < bestA.d) bestA = ai2;
        }
      }
      fire = !!bestA;
    }
  } else if (cooled && me.bullets < env.bmax && enemies.length) {
    for (const e of enemies) {
      const ai2 = aimInfo(e);
      if (ai2.los && ai2.d < 330 && ai2.diff < 0.16) {
        fire = true;
        break;
      }
    }
  }

  if (fire) mem._lastFire = state.frame;
  action.fire = fire;

  // Avoid holding contradictory movement for long periods.
  if (action.up && action.down) action.up = false;
  if (action.left && action.right) {
    action.left = false;
    action.right = false;
  }

  return action;
}
