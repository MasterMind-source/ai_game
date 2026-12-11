function ai(state) {
  const mem = ai.mem || (ai.mem = {
    round: null,
    map: null,
    enemies: {},
    bullets: {},
    lastPos: null,
    stuck: 0,
    waypoint: null,
    lastPlan: -999,
    fireFrame: -999,
    lastAction: null
  });

  const { frame, round, arena, env, you } = state;
  const cell = env.cell;
  const tankR = env.tankR;
  const walls = arena.walls || [];
  const power = env.powerups || {};
  const aliveEnemies = state.tanks.filter(t => !t.isYou && t.alive);
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const norm = a => {
    while (a > Math.PI) a -= Math.PI * 2;
    while (a < -Math.PI) a += Math.PI * 2;
    return a;
  };
  const dist2 = (x1, y1, x2, y2) => (x1 - x2) ** 2 + (y1 - y2) ** 2;
  const dist = (x1, y1, x2, y2) => Math.sqrt(dist2(x1, y1, x2, y2));

  if (mem.round !== round) {
    mem.round = round;
    mem.map = null;
    mem.enemies = {};
    mem.bullets = {};
    mem.lastPos = null;
    mem.stuck = 0;
    mem.waypoint = null;
    mem.lastPlan = -999;
    mem.fireFrame = -999;
    mem.lastAction = null;
  }

  if (!you.alive) return { up: false, down: false, left: false, right: false, fire: false };

  const blockedPoint = (x, y, r = tankR) => {
    if (x < r || y < r || x > arena.width - r || y > arena.height - r) return true;
    for (const w of walls) {
      const qx = clamp(x, w.x, w.x + w.w);
      const qy = clamp(y, w.y, w.y + w.h);
      if (dist2(x, y, qx, qy) < r * r) return true;
    }
    return false;
  };

  const segmentClear = (x1, y1, x2, y2, r = tankR) => {
    const d = dist(x1, y1, x2, y2);
    const n = Math.max(1, Math.ceil(d / Math.max(3, r * 0.45)));
    for (let i = 1; i <= n; i++) {
      const f = i / n;
      if (blockedPoint(x1 + (x2 - x1) * f, y1 + (y2 - y1) * f, r)) return false;
    }
    return true;
  };

  const cols = Math.max(1, Math.floor(arena.width / cell));
  const rows = Math.max(1, Math.floor(arena.height / cell));
  const gx = x => clamp(Math.round(x / cell - 0.5), 0, cols - 1);
  const gy = y => clamp(Math.round(y / cell - 0.5), 0, rows - 1);
  const center = (x, y) => ({ x: (x + 0.5) * cell, y: (y + 0.5) * cell });
  const key = (x, y) => y * cols + x;

  if (!mem.map || mem.map.cols !== cols || mem.map.rows !== rows) {
    const nodes = Array.from({ length: cols * rows }, (_, i) => {
      const x = i % cols, y = Math.floor(i / cols), c = center(x, y);
      return { x, y, c, ok: !blockedPoint(c.x, c.y, tankR + 1), edges: [] };
    });
    for (const n of nodes) {
      if (!n.ok) continue;
      for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
        const nx = n.x + dx, ny = n.y + dy;
        if (nx < 0 || ny < 0 || nx >= cols || ny >= rows) continue;
        const m = nodes[key(nx, ny)];
        if (m.ok && segmentClear(n.c.x, n.c.y, m.c.x, m.c.y, tankR + 1)) n.edges.push(m);
      }
    }
    mem.map = { cols, rows, nodes };
  }

  const nodes = mem.map.nodes;
  const sx = gx(you.x), sy = gy(you.y);
  let start = nodes[key(sx, sy)];
  if (!start || !start.ok) {
    let best = null, bd = Infinity;
    for (const n of nodes) if (n.ok) {
      const d = dist2(you.x, you.y, n.c.x, n.c.y);
      if (d < bd) { bd = d; best = n; }
    }
    start = best;
  }

  const bfs = new Int16Array(nodes.length);
  bfs.fill(-1);
  const queue = new Int32Array(nodes.length);
  let head = 0, tail = 0;
  if (start) {
    const si = key(start.x, start.y);
    bfs[si] = 0;
    queue[tail++] = si;
    while (head < tail) {
      const i = queue[head++], n = nodes[i];
      for (const m of n.edges) {
        const mi = key(m.x, m.y);
        if (bfs[mi] < 0) {
          bfs[mi] = bfs[i] + 1;
          queue[tail++] = mi;
        }
      }
    }
  }

  for (const t of aliveEnemies) {
    const old = mem.enemies[t.id];
    if (old && frame > old.frame) {
      const dt = frame - old.frame;
      t._vx = clamp((t.x - old.x) / dt, -env.vmax, env.vmax);
      t._vy = clamp((t.y - old.y) / dt, -env.vmax, env.vmax);
    } else {
      t._vx = 0;
      t._vy = 0;
    }
    mem.enemies[t.id] = { x: t.x, y: t.y, frame };
  }

  let moved = mem.lastPos ? dist(you.x, you.y, mem.lastPos.x, mem.lastPos.y) : 999;
  mem.stuck = moved < 12 ? mem.stuck + 1 : 0;
  mem.lastPos = { x: you.x, y: you.y };

  const availableTarget = () => {
    let best = null, score = Infinity;
    for (const t of aliveEnemies) {
      const tx = gx(t.x), ty = gy(t.y), d = bfs[key(tx, ty)];
      if (d < 0) continue;
      const s = d * 80 + dist(you.x, you.y, t.x, t.y) * 0.2;
      if (s < score) { score = s; best = t; }
    }
    return best;
  };

  const opponents = aliveEnemies;
  const chosen = availableTarget();
  let goal = null, goalType = "enemy";

  const hasActiveWeapon = you.weapon && you.weapon.type;
  const shieldLow = (you.shield || 0) <= 0;
  const threat = (() => {
    let danger = 0;
    for (const b of state.bullets) {
      if (b.owner === you.id && b.kind !== "homing") continue;
      let x = b.x, y = b.y, vx = b.vx, vy = b.vy;
      let best = Infinity;
      const safe = b.owner === you.id
        ? (b.kind === "frag" ? 20 : b.kind === "shotgun" ? (power.shotgunSelfSafe || 16) : env.selfSafe)
        : 0;
      for (let k = 1; k <= 16; k++) {
        let nx = x + vx, ny = y + vy;
        if (blockedPoint(nx, ny, b.r || 2)) {
          if (blockedPoint(nx, y, b.r || 2)) vx *= -1;
          if (blockedPoint(x, ny, b.r || 2)) vy *= -1;
          nx = x + vx; ny = y + vy;
        }
        x = nx; y = ny;
        if (k * 4 < safe) continue;
        const d = dist(x, y, you.x + you.vx * k * 0.2, you.y + you.vy * k * 0.2);
        best = Math.min(best, d - tankR - (b.r || 2));
      }
      if (best < 30) danger += (30 - best) / 30;
    }
    return danger;
  })();

  const urgentDodge = threat > 0.7;
  if (urgentDodge) {
    let best = null, bestScore = -Infinity;
    for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1], [1, 1], [1, -1], [-1, 1], [-1, -1]]) {
      const x = you.x + dx * cell * 0.7, y = you.y + dy * cell * 0.7;
      if (!segmentClear(you.x, you.y, x, y)) continue;
      let score = 0;
      for (const b of state.bullets) {
        let bx = b.x, by = b.y;
        for (let k = 1; k <= 8; k++) {
          bx += b.vx; by += b.vy;
          score += 1 / (1 + dist(bx, by, x, y));
        }
      }
      score += Math.random() * 0.0001;
      if (score > bestScore) { bestScore = score; best = { x, y }; }
    }
    goal = best;
    goalType = "dodge";
  }

  if (!goal && chosen) {
    goal = { x: chosen.x, y: chosen.y };
  }

  const pickups = state.pickups || [];
  if (!goal && !hasActiveWeapon) {
    let best = null, bestCost = Infinity;
    for (const p of pickups) {
      if (p.type !== "shield" && hasActiveWeapon) continue;
      const d = bfs[key(gx(p.x), gy(p.y))];
      if (d < 0) continue;
      const cost = d * cell + dist(you.x, you.y, p.x, p.y) * 0.25;
      if (cost < bestCost) { bestCost = cost; best = p; }
    }
    if (best && (!chosen || bestCost < dist(you.x, you.y, chosen.x, chosen.y) * 1.4)) {
      goal = { x: best.x, y: best.y };
      goalType = "pickup";
    }
  }

  if (!goal) {
    const n = start;
    if (n) goal = n.c;
    else goal = { x: arena.width / 2, y: arena.height / 2 };
  }

  const shouldReplan = !mem.waypoint || frame - mem.lastPlan >= 20 || mem.stuck >= 15 ||
    dist(mem.waypoint.x, mem.waypoint.y, goal.x, goal.y) > cell * 0.8;
  if (shouldReplan && start) {
    const tx = gx(goal.x), ty = gy(goal.y), dest = nodes[key(tx, ty)];
    let path = [];
    if (dest && dest.ok && bfs[key(tx, ty)] >= 0) {
      let cur = dest;
      path.push(cur);
      while (cur !== start && path.length < nodes.length) {
        let prev = null;
        for (const n of nodes) {
          if (bfs[key(n.x, n.y)] === bfs[key(cur.x, cur.y)] - 1 &&
              n.edges.includes(cur)) { prev = n; break; }
        }
        if (!prev) break;
        cur = prev;
        path.push(cur);
      }
      path.reverse();
    }
    let wp = goal;
    if (path.length > 1) {
      let idx = 1;
      while (idx + 1 < path.length &&
             segmentClear(you.x, you.y, path[idx + 1].c.x, path[idx + 1].c.y)) idx++;
      wp = path[idx].c;
    } else if (!segmentClear(you.x, you.y, goal.x, goal.y)) {
      wp = start.c;
    }
    mem.waypoint = { x: wp.x, y: wp.y };
    mem.lastPlan = frame;
    mem.stuck = 0;
  }

  const wp = mem.waypoint || goal;
  const moveAngle = Math.atan2(wp.y - you.y, wp.x - you.x);
  const moveErr = norm(moveAngle - you.angle);
  const turnDead = 0.14;
  let left = moveErr < -turnDead;
  let right = moveErr > turnDead;
  let up = Math.abs(moveErr) < 1.35;
  let down = Math.abs(moveErr) > 2.45 || (mem.stuck > 8 && Math.abs(moveErr) > 1.5);
  if (goalType === "dodge" && urgentDodge) up = true;

  let fire = false;
  const weapon = you.weapon;
  const cooldownReady = frame - mem.fireFrame >= (env.fcool || 10);
  const aimAt = (tx, ty, tvx = 0, tvy = 0, speed = env.bspd) => {
    let bestA = Math.atan2(ty - you.y, tx - you.x);
    for (let i = 0; i < 3; i++) {
      const d = dist(you.x, you.y, tx + tvx * i * 8, ty + tvy * i * 8);
      bestA = Math.atan2(ty + tvy * d / Math.max(1, speed) - you.y,
                         tx + tvx * d / Math.max(1, speed) - you.x);
    }
    return bestA;
  };

  let target = chosen;
  if (target) {
    const shotAngle = aimAt(target.x, target.y, target._vx || 0, target._vy || 0,
      weapon && weapon.type === "homing" ? power.homingSpeed : env.bspd);
    const aimErr = norm(shotAngle - you.angle);
    if (Math.abs(aimErr) < 0.14) {
      if (weapon && weapon.type === "frag") {
        if (!weapon.armed) {
          fire = cooldownReady;
        } else if (weapon.armAge >= (power.fragDetonateMinAge || 8)) {
          const proj = state.bullets.find(b => b.id === weapon.projectileId);
          if (proj && dist(proj.x, proj.y, target.x, target.y) < 95 &&
              dist(proj.x, proj.y, you.x, you.y) > 55) fire = true;
        }
      } else if (weapon && weapon.type === "laser") {
        let x = you.x, y = you.y, dx = Math.cos(you.angle), dy = Math.sin(you.angle);
        let hitEnemy = false, hitSelf = false, bounced = 0, remaining = power.laserMaxRange || 900;
        for (let step = 0; step < 4 && remaining > 0; step++) {
          let nearest = remaining, wallHit = false, wx = 0, wy = 0;
          for (let s = 2; s <= remaining; s += 2) {
            const px = x + dx * s, py = y + dy * s;
            if (blockedPoint(px, py, 1)) { nearest = s; wallHit = true; wx = px; wy = py; break; }
            for (const t of state.tanks) if (t.alive) {
              const along = (t.x - x) * dx + (t.y - y) * dy;
              const perp = Math.abs((t.x - x) * dy - (t.y - y) * dx);
              if (along >= 0 && along <= s && perp < (power.laserHitDist || 11) && along < nearest) {
                nearest = along;
                wallHit = false;
                if (t.id === you.id) hitSelf = true;
                else hitEnemy = true;
              }
            }
          }
          remaining -= nearest;
          if (!wallHit) break;
          bounced++;
          if (bounced > (power.laserMaxBounces || 4)) break;
          const nx = blockedPoint(wx + 1, wy, 1) ? -1 : blockedPoint(wx - 1, wy, 1) ? 1 : 0;
          const ny = blockedPoint(wx, wy + 1, 1) ? -1 : blockedPoint(wx, wy - 1, 1) ? 1 : 0;
          if (nx) dx *= -1;
          if (ny) dy *= -1;
          x = wx; y = wy;
        }
        if (hitEnemy && !hitSelf) fire = true;
      } else if (weapon && weapon.type === "homing") {
        fire = cooldownReady && dist(you.x, you.y, target.x, target.y) > 80;
      } else if (weapon && weapon.type === "shotgun") {
        const d = dist(you.x, you.y, target.x, target.y);
        fire = cooldownReady && d < 230 && !urgentDodge;
      } else if (!weapon && you.bullets < env.bmax && cooldownReady) {
        fire = true;
      }
    }
  }

  if (fire) mem.fireFrame = frame;
  mem.lastAction = { up, down, left, right, fire };
  return { up: !!up, down: !!down, left: !!left, right: !!right, fire: !!fire };
}
