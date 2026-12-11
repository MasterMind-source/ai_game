function ai(state) {
  const { frame, round, arena, env, you, tanks, bullets, pickups } = state;
  const W = arena.width, H = arena.height;
  const walls = arena.walls;
  const cell = env.cell || 80;
  const cols = Math.round(W / cell);
  const rows = Math.round(H / cell);
  const R = env.tankR || 9;

  const idle = { up: false, down: false, left: false, right: false, fire: false };
  if (!you || !you.alive) return idle;

  if (!ai.mem || ai.mem.round !== round) {
    ai.mem = {
      round,
      lastFire: -999,
      nextReplan: 0,
      goal: null,
      goalType: null,
      goalId: null,
      stuckFrame: 0,
      stuckPos: { x: you.x, y: you.y },
      wanderAngle: you.angle,
      enemyHist: {},
      cacheKey: '',
      graph: null,
      bfs: null,
      bfsFrame: -999
    };
  }
  const mem = ai.mem;

  const enemies = tanks.filter(t => t.alive && !t.isYou);
  const now = frame;

  function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
  function dist(ax, ay, bx, by) { return Math.hypot(ax - bx, ay - by); }
  function angDiff(a, b) {
    let d = (b - a) % (Math.PI * 2);
    if (d > Math.PI) d -= Math.PI * 2;
    if (d < -Math.PI) d += Math.PI * 2;
    return d;
  }
  function cellOf(x, y) {
    return {
      c: clamp(Math.floor(x / cell), 0, cols - 1),
      r: clamp(Math.floor(y / cell), 0, rows - 1)
    };
  }
  function center(c, r) {
    return { x: c * cell + cell / 2, y: r * cell + cell / 2 };
  }

  function segCircleRaw(x1, y1, x2, y2, cx, cy, rad) {
    const vx = x2 - x1, vy = y2 - y1;
    const l2 = vx * vx + vy * vy;
    let t = l2 > 0 ? ((cx - x1) * vx + (cy - y1) * vy) / l2 : 0;
    t = clamp(t, 0, 1);
    const px = x1 + vx * t, py = y1 + vy * t;
    return dist(px, py, cx, cy) < rad;
  }

  function segHitsWall(x1, y1, x2, y2, rad) {
    for (const w of walls) {
      const cx = clamp(x1, w.x, w.x + w.w);
      const cy = clamp(y1, w.y, w.y + w.h);
      if (segCircleRaw(x1, y1, x2, y2, cx, cy, rad)) {
        // Capsule vs AABB: closest point on AABB to each sampled segment endpoint structure.
        // Exact capsule-AABB test through closest point from segment to rectangle.
        const vx = x2 - x1, vy = y2 - y1;
        const l2 = vx * vx + vy * vy;
        let t = 0;
        if (l2 > 0) {
          // Project rectangle center, then clamp result.
          const midX = w.x + w.w / 2, midY = w.y + w.h / 2;
          t = ((midX - x1) * vx + (midY - y1) * vy) / l2;
          t = clamp(t, 0, 1);
        }
        const qx = clamp(x1 + vx * t, w.x, w.x + w.w);
        const qy = clamp(y1 + vy * t, w.y, w.y + w.h);
        if (segCircleRaw(x1, y1, x2, y2, qx, qy, rad)) return true;
      }
    }
    return false;
  }

  function pointHitsWall(x, y, rad) {
    for (const w of walls) {
      const qx = clamp(x, w.x, w.x + w.w);
      const qy = clamp(y, w.y, w.h);
      if (dist(x, y, qx, qy) < rad) return true;
    }
    return false;
  }

  function resolveWalls(x, y, rad) {
    for (let pass = 0; pass < 2; pass++) {
      for (const w of walls) {
        const qx = clamp(x, w.x, w.x + w.w);
        const qy = clamp(y, w.y, w.h);
        const dx = x - qx, dy = y - qy;
        const d2 = dx * dx + dy * dy;
        if (d2 < rad * rad) {
          const d = Math.sqrt(d2) || 0.001;
          const push = rad - d;
          if (d2 > 0.000001) {
            x += dx / d * push;
            y += dy / d * push;
          } else {
            const left = x - w.x, right = w.x + w.w - x;
            const top = y - w.y, bottom = w.y + w.h - y;
            const m = Math.min(left, right, top, bottom);
            if (m === left) x = w.x - rad;
            else if (m === right) x = w.x + w.w + rad;
            else if (m === top) y = w.y - rad;
            else if (m === bottom) y = w.y + w.h + rad;
          }
        }
      }
    }
    return { x: clamp(x, rad + 1, W - rad - 1), y: clamp(y, rad + 1, H - rad - 1) };
  }

  function buildGraph() {
    const nodes = [];
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) nodes.push({ c, r, n: [] });
    }
    const id = (c, r) => r * cols + c;
    const dirs = [[1,0],[-1,0],[0,1],[0,-1]];
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        const a = center(c, r);
        for (const [dc, dr] of dirs) {
          const nc = c + dc, nr = r + dr;
          if (nc < 0 || nc >= cols || nr < 0 || nr >= rows) continue;
          const b = center(nc, nr);
          if (!segHitsWall(a.x, a.y, b.x, b.y, R + 1.5)) {
            nodes[id(c, r)].n.push(id(nc, nr));
          }
        }
      }
    }
    return nodes;
  }

  const graphKey = `${round}:${W}:${H}:${cell}:${walls.length}`;
  if (!mem.graph || mem.cacheKey !== graphKey) {
    mem.graph = buildGraph();
    mem.cacheKey = graphKey;
    mem.bfsFrame = -999;
  }
  const graph = mem.graph;

  function bfsFrom(x, y) {
    const start = cellOf(x, y);
    const sid = start.r * cols + start.c;
    const d = new Array(graph.length).fill(Infinity);
    const par = new Array(graph.length).fill(-1);
    d[sid] = 0;
    const q = [sid];
    for (let qi = 0; qi < q.length; qi++) {
      const u = q[qi];
      for (const v of graph[u].n) {
        if (d[v] === Infinity) {
          d[v] = d[u] + 1;
          par[v] = u;
          q.push(v);
        }
      }
    }
    return { d, par, sid };
  }

  if (frame >= mem.bfsFrame + 12 || !mem.bfs) {
    mem.bfs = bfsFrom(you.x, you.y);
    mem.bfsFrame = frame;
  }
  const bfs = mem.bfs;

  function bfsTo(x, y) {
    const p = cellOf(x, y);
    const target = p.r * cols + p.c;
    if (!isFinite(bfs.d[target])) return null;
    let cur = target;
    let next = cur;
    while (cur !== bfs.sid && bfs.par[cur] !== -1) {
      next = cur;
      cur = bfs.par[cur];
      if (cur === bfs.sid) break;
    }
    if (target === bfs.sid) return { dist: 0, next: target, target };
    return { dist: bfs.d[target], next, target };
  }

  // Estimate enemy velocities.
  for (const e of enemies) {
    const h = mem.enemyHist[e.id];
    if (!h || h.frame >= frame) {
      mem.enemyHist[e.id] = { x: e.x, y: e.y, frame, vx: 0, vy: 0 };
    } else {
      const dt = Math.max(1, frame - h.frame);
      const vx = (e.x - h.x) / dt;
      const vy = (e.y - h.y) / dt;
      const old = mem.enemyHist[e.id];
      old.vx = old.vx * 0.6 + vx * 0.4;
      old.vy = old.vy * 0.6 + vy * 0.4;
      old.x = e.x; old.y = e.y; old.frame = frame;
    }
  }

  function rayWall(x, y, dx, dy, maxT) {
    let best = null;
    for (const w of walls) {
      const invx = 1 / (dx || 1e-9), invy = 1 / (dy || 1e-9);
      let tx1 = (w.x - x) * invx, tx2 = (w.x + w.w - x) * invx;
      let ty1 = (w.y - y) * invy, ty2 = (w.y + w.h - y) * invy;
      if (tx1 > tx2) [tx1, tx2] = [tx2, tx1];
      if (ty1 > ty2) [ty1, ty2] = [ty2, ty1];
      const tmin = Math.max(tx1, ty1);
      const tmax = Math.min(tx2, ty2);
      if (tmax >= 0 && tmin <= maxT && tmin >= 0) {
        if (!best || tmin < best.t) {
          let nx = 0, ny = 0;
          if (tx1 > ty1) nx = dx > 0 ? -1 : 1;
          else ny = dy > 0 ? -1 : 1;
          best = { t: tmin, x: x + dx * tmin, y: y + dy * tmin, nx, ny };
        }
      }
    }
    return best;
  }

  function pointSegDist(px, py, x1, y1, x2, y2) {
    const vx = x2 - x1, vy = y2 - y1;
    const l2 = vx * vx + vy * vy;
    let t = l2 > 0 ? ((px - x1) * vx + (py - y1) * vy) / l2 : 0;
    t = clamp(t, 0, 1);
    return dist(px, py, x1 + vx * t, y1 + vy * t);
  }

  function losBlocked(x1, y1, x2, y2, rad) {
    return segHitsWall(x1, y1, x2, y2, rad || 0);
  }

  function laserTrace() {
    let x = you.x + Math.cos(you.angle) * 18;
    let y = you.y + Math.sin(you.angle) * 18;
    let dx = Math.cos(you.angle), dy = Math.sin(you.angle);
    let remain = env.powerups?.laserMaxRange || 900;
    const hitR = env.powerups?.laserHitDist || 11;

    for (let bounce = 0; bounce <= 4; bounce++) {
      const hit = rayWall(x, y, dx, dy, remain);
      const endT = hit ? hit.t : remain;
      const ex = x + dx * endT, ey = y + dy * endT;

      let enemyT = Infinity;
      for (const e of enemies) {
        const dd = pointSegDist(e.x, e.y, x, y, ex, ey);
        if (dd < hitR) {
          let t = ((e.x - x) * dx + (e.y - y) * dy);
          t = clamp(t, 0, endT);
          enemyT = Math.min(enemyT, t);
        }
      }

      if (bounce > 0) {
        const selfD = pointSegDist(you.x, you.y, x, y, ex, ey);
        if (selfD < hitR) return { ok: false };
      }

      if (isFinite(enemyT)) return { ok: true };
      if (!hit || bounce === 4) return { ok: false };

      x = ex + hit.nx * 0.01;
      y = ey + hit.ny * 0.01;
      if (Math.abs(hit.nx) > 0) dx = -dx;
      if (Math.abs(hit.ny) > 0) dy = -dy;
      remain -= endT;
      if (remain <= 0) return { ok: false };
    }
    return { ok: false };
  }

  // Bullet reflected path danger segments.
  const dangerSegs = [];
  function makeBulletPaths() {
    for (const b of bullets) {
      const speed = Math.hypot(b.vx, b.vy);
      if (speed < 0.1) continue;
      let x = b.x, y = b.y;
      let dx = b.vx / speed, dy = b.vy / speed;
      let remain = speed * Math.min(48, Math.max(8, b.life - b.age));
      let t0 = b.age;
      const hitR = R + b.r + 4;
      for (let bounce = 0; bounce <= 5; bounce++) {
        const hit = rayWall(x, y, dx, dy, remain);
        const endT = hit ? hit.t : remain;
        dangerSegs.push({
          x1: x, y1: y,
          x2: x + dx * endT, y2: y + dy * endT,
          t0, t1: t0 + endT / speed,
          r: hitR,
          kind: b.kind,
          owner: b.owner,
          id: b.id,
          targetId: b.targetId
        });
        if (!hit || bounce === 5) break;
        x = x + dx * endT;
        y = y + dy * endT;
        if (Math.abs(hit.nx) > 0) dx = -dx;
        if (Math.abs(hit.ny) > 0) dy = -dy;
        x += hit.nx * 0.02;
        y += hit.ny * 0.02;
        remain -= endT;
        t0 += endT / speed;
      }
    }
  }
  makeBulletPaths();

  function positionDanger(x, y, t, ignoreOwnNormal) {
    let danger = 0;
    for (const s of dangerSegs) {
      if (ignoreOwnNormal && s.owner === you.id && s.kind === 'normal' && s.t1 < frame + 24) continue;
      if (t >= s.t0 - 5 && t <= s.t1 + 5) {
        const d = pointSegDist(x, y, s.x1, s.y1, s.x2, s.y2);
        if (d < s.r + 8) {
          const closeness = 1 - clamp(d / (s.r + 8), 0, 1);
          danger += (s.kind === 'shrapnel' ? 180 : 110) * closeness;
        }
      }
    }

    // Homing missiles require maze-aware caution.
    for (const b of bullets) {
      if (b.kind !== 'homing') continue;
      const bd = dist(x, y, b.x, b.y);
      const route = bfsTo(b.x, b.y);
      if (b.age >= 32 && (b.targetId === you.id || (route && route.dist <= 2))) {
        danger += 160 / (1 + bd / 90);
      } else if (b.age >= 32 && bd < 130) {
        danger += 50;
      }
    }
    return danger;
  }

  // Choose goal.
  function chooseGoal() {
    let wantedPickup = null;
    let pickupScore = Infinity;

    if (env.powerupsEnabled && pickups.length) {
      const hasWeapon = !!you.weapon;
      for (const p of pickups) {
        const isShield = p.type === 'shield';
        if (!isShield && hasWeapon) continue;
        if (isShield && you.shield > 0) continue;
        const route = bfsTo(p.x, p.y);
        if (!route) continue;
        const eu = dist(you.x, you.y, p.x, p.y);
        let score = route.dist * 80 + eu;
        if (p.life < 120) score += 200;
        if (isShield) score -= 80;
        if (score < pickupScore) {
          pickupScore = score;
          wantedPickup = p;
        }
      }
    }

    let nearestEnemy = null, nearestScore = Infinity;
    for (const e of enemies) {
      const route = bfsTo(e.x, e.y);
      const eu = dist(you.x, you.y, e.x, y0 = e.y);
      const score = route ? route.dist * 70 : eu;
      if (score < nearestScore) {
        nearestScore = score;
        nearestEnemy = e;
      }
    }

    // Pickup is attractive, but survival is evaluated later.
    if (wantedPickup && (pickupScore < nearestScore + 90 || !nearestEnemy)) {
      mem.goal = { x: wantedPickup.x, y: wantedPickup.y };
      mem.goalType = 'pickup';
      mem.goalId = wantedPickup.id;
    } else if (nearestEnemy) {
      mem.goal = { x: nearestEnemy.x, y: nearestEnemy.y };
      mem.goalType = 'enemy';
      mem.goalId = nearestEnemy.id;
    } else {
      mem.goal = { x: W / 2, y: H / 2 };
      mem.goalType = 'center';
      mem.goalId = null;
    }
  }

  let y0 = 0;
  if (frame >= mem.nextReplan || !mem.goal) {
    chooseGoal();
    mem.nextReplan = frame + 16;
  } else {
    if (mem.goalType === 'enemy' && mem.goalId) {
      const e = enemies.find(t => t.id === mem.goalId);
      if (e) mem.goal = { x: e.x, y: e.y };
      else chooseGoal();
    } else if (mem.goalType === 'pickup' && mem.goalId) {
      const p = pickups.find(q => q.id === mem.goalId);
      if (!p) chooseGoal();
      else mem.goal = { x: p.x, y: p.y };
    }
  }

  // Stuck detection.
  if (frame - mem.stuckFrame >= 60) {
    if (dist(you.x, you.y, mem.stuckPos.x, mem.stuckPos.y) < 13) {
      mem.wanderAngle = you.angle + (Math.random() < 0.5 ? -1 : 1) * (1.0 + Math.random() * 1.4);
      mem.nextReplan = frame;
    }
    mem.stuckFrame = frame;
    mem.stuckPos = { x: you.x, y: you.y };
  }

  let aimPoint = null;
  let aimEnemy = null;
  let bestAimScore = Infinity;
  for (const e of enemies) {
    const route = bfsTo(e.x, e.y);
    const score = route ? route.dist * 60 : dist(you.x, you.y, e.x, e.y);
    if (score < bestAimScore) {
      bestAimScore = score;
      aimEnemy = e;
    }
  }

  function predictAim(e, bulletSpeed) {
    const h = mem.enemyHist[e.id] || { vx: 0, vy: 0 };
    const mx = you.x + Math.cos(you.angle) * 18;
    const my = you.y + Math.sin(you.angle) * 18;
    for (let iter = 0; iter < 4; iter++) {
      const d = dist(mx, my, e.x + (h.vx || 0) * 12, e.y + (h.vy || 0) * 12);
      const tt = d / bulletSpeed;
      aimPoint = {
        x: e.x + (h.vx || 0) * tt,
        y: e.y + (h.vy || 0) * tt
      };
    }
    return aimPoint;
  }

  if (aimEnemy) aimPoint = predictAim(aimEnemy, env.bspd);

  // Movement candidate simulation.
  function simulate(act, horizon) {
    let x = you.x, y = you.y, a = you.angle;
    let vx = you.vx || 0, vy = you.vy || 0;
    let danger = positionDanger(x, y, frame, true);
    let collision = 0;

    for (let i = 1; i <= horizon; i++) {
      if (act.left) a -= env.turn;
      if (act.right) a += env.turn;

      if (act.up) {
        vx += Math.cos(a) * env.acc;
        vy += Math.sin(a) * env.acc;
      }
      if (act.down) {
        vx -= Math.cos(a) * env.acc * 0.8;
        vy -= Math.sin(a) * env.acc * 0.8;
      }
      vx *= env.fric;
      vy *= env.fric;
      const sp = Math.hypot(vx, vy);
      if (sp > env.vmax) {
        vx = vx / sp * env.vmax;
        vy = vy / sp * env.vmax;
      }

      const oldX = x, oldY = y;
      x += vx; y += vy;
      const before = pointHitsWall(x, y, R);
      const resolved = resolveWalls(x, y, R);
      if (before) {
        collision += 1;
        if (resolved.x === x && resolved.y === y) collision += 0;
        vx *= -0.2; vy *= -0.2;
      }
      x = resolved.x; y = resolved.y;

      if (i % 3 === 0) danger += positionDanger(x, y, frame + i, true) * (1.15 - i / horizon * 0.35);
    }

    let target = mem.goal || { x: W / 2, y: H / 2 };
    const goalScore = dist(x, y, target.x, target.y);
    const route = bfsTo(target.x, target.y);
    const routeScore = route ? route.dist * 55 : 0;

    // Keep enemies at a workable fighting distance unless collecting.
    let enemyPressure = 0;
    for (const e of enemies) {
      const d = dist(x, y, e.x, e.y);
      if (d < 45) enemyPressure += (45 - d) * 5;
    }

    return {
      act,
      score: danger * 100 + collision * 180 + goalScore * 0.35 + routeScore + enemyPressure,
      danger
    };
  }

  const candidates = [];
  for (let i = 0; i < 8; i++) {
    const desired = i * Math.PI / 4;
    const d = angDiff(you.angle, desired);
    const act = {
      up: true, down: false,
      left: d < -0.08,
      right: d > 0.08,
      fire: false
    };
    candidates.push(act);

    // Backward escape candidate.
    const back = desired + Math.PI;
    const db = angDiff(you.angle, back);
    candidates.push({
      up: false, down: true,
      left: db < -0.08,
      right: db > 0.08,
      fire: false
    });
  }
  // Brake / turn-in-place candidates.
  candidates.push({ up: false, down: true, left: false, right: false, fire: false });
  candidates.push({ up: false, down: false, left: true, right: false, fire: false });
  candidates.push({ up: false, down: false, left: false, right: true, fire: false });

  let bestMove = null;
  for (const act of candidates) {
    const res = simulate(act, 28);
    if (!bestMove || res.score < bestMove.score) bestMove = res;
  }

  const out = {
    up: !!bestMove.act.up,
    down: !!bestMove.act.down,
    left: !!bestMove.act.left,
    right: !!bestMove.act.right,
    fire: false
  };

  // If badly stuck, use random escape rather than repeatedly pushing wall.
  if (Math.random() < 0.08 && dist(you.x, you.y, mem.stuckPos.x, mem.stuckPos.y) < 8) {
    const d = angDiff(you.angle, mem.wanderAngle);
    out.up = true;
    out.down = false;
    out.left = d < 0;
    out.right = d > 0;
  }

  // Aiming: turn turret/body toward enemy when relatively safe.
  if (aimEnemy && aimPoint && bestMove.danger < 260) {
    const targetAngle = Math.atan2(aimPoint.y - you.y, aimPoint.x - you.x);
    const da = angDiff(you.angle, targetAngle);
    if (Math.abs(da) > 0.10) {
      out.left = da < 0;
      out.right = da > 0;
    } else {
      out.left = false;
      out.right = false;
    }
  }

  function canFire(cooldown) {
    return frame - mem.lastFire >= (cooldown || env.fcool);
  }

  function clearShot(target) {
    const mx = you.x + Math.cos(you.angle) * 18;
    const my = you.y + Math.sin(you.angle) * 18;
    if (losBlocked(mx, my, target.x, target.y, 0)) return false;
    const dd = pointSegDist(target.x, target.y, mx, my, target.x, target.y);
    return dd < R + 5;
  }

  function nearestWallDist(x, y) {
    let m = 999;
    for (const w of walls) {
      const qx = clamp(x, w.x, w.x + w.w);
      const qy = clamp(y, w.y, w.h);
      m = Math.min(m, dist(x, y, qx, qy));
    }
    return m;
  }

  // Firing logic.
  let fire = false;
  const wpn = you.weapon;
  const immediateDanger = bestMove.danger;

  if (wpn && wpn.type === 'frag' && wpn.armed) {
    const frag = bullets.find(b => b.id === wpn.projectileId || (b.kind === 'frag' && b.owner === you.id));
    if (frag && wpn.armAge >= 8) {
      let closeEnemy = null, cd = Infinity;
      for (const e of enemies) {
        const d = dist(frag.x, frag.y, e.x, e.y);
        if (d < cd) { cd = d; closeEnemy = e; }
      }
      const selfD = dist(frag.x, frag.y, you.x, you.y);
      // Detonate around corners / near enemy only when shrapnel is unlikely to kill us.
      if (closeEnemy && cd < 72 && selfD > 115 && immediateDanger < 220 && canFire(10)) {
        fire = true;
      }
    }
  } else if (wpn && wpn.type === 'laser') {
    if (aimEnemy && canFire(10) && immediateDanger < 260) {
      const target = predictAim(aimEnemy, 20);
      const ta = Math.atan2(target.y - you.y, target.x - you.x);
      if (Math.abs(angDiff(you.angle, ta)) < 0.08) {
        const tr = laserTrace();
        if (tr.ok) fire = true;
      }
    }
  } else if (wpn && wpn.type === 'homing') {
    if (aimEnemy && canFire(10) && immediateDanger < 320) {
      const route = bfsTo(aimEnemy.x, aimEnemy.y);
      const d = dist(you.x, you.y, aimEnemy.x, aimEnemy.y);
      // Fire into maze when an enemy is not farther than us after arming.
      if (route && route.dist <= 5 && d < 420) fire = true;
    }
  } else if (wpn && wpn.type === 'shotgun') {
    if (aimEnemy && canFire(env.powerups?.shotgunCooldown || 16) && immediateDanger < 240) {
      const d = dist(you.x, you.y, aimEnemy.x, aimEnemy.y);
      const target = predictAim(aimEnemy, env.powerups?.shotgunSpeed || 4.2);
      const ta = Math.atan2(target.y - you.y, target.x - you.x);
      const openBehind = nearestWallDist(you.x, you.y) > 18;
      if (d < 175 && Math.abs(angDiff(you.angle, ta)) < 0.16 && openBehind && clearShot(target)) {
        fire = true;
      }
    }
  } else if (wpn && wpn.type === 'frag') {
    if (aimEnemy && canFire(10) && immediateDanger < 280) {
      const d = dist(you.x, you.y, aimEnemy.x, aimEnemy.y);
      const target = predictAim(aimEnemy, env.powerups?.fragSpeed || 3.0);
      const ta = Math.atan2(target.y - you.y, target.x - you.x);
      if (d > 70 && d < 330 && Math.abs(angDiff(you.angle, ta)) < 0.14) {
        fire = true;
      }
    }
  } else {
    // Normal bullets.
    if (aimEnemy && aimPoint && canFire(env.fcool) && you.bullets < env.bmax && immediateDanger < 330) {
      const d = dist(you.x, you.y, aimEnemy.x, aimEnemy.y);
      const target = predictAim(aimEnemy, env.bspd);
      const ta = Math.atan2(target.y - you.y, target.x - you.x);
      if (d < 360 && Math.abs(angDiff(you.angle, ta)) < 0.075 && clearShot(target)) {
        // Avoid firing when the muzzle is aimed into a very close wall except as last resort.
        const mx = you.x + Math.cos(you.angle) * 34;
        const my = you.y + Math.sin(you.angle) * 34;
        if (!pointHitsWall(mx, my, 4) || d < 90) fire = true;
      }
    }
  }

  out.fire = fire;
  if (fire) mem.lastFire = frame;

  return out;
}
