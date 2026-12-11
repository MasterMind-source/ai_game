function ai(state) {
  const PI = Math.PI;
  const TAU = Math.PI * 2;
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const wrap = a => {
    while (a > PI) a -= TAU;
    while (a < -PI) a += TAU;
    return a;
  };
  const dist2 = (x1, y1, x2, y2) => (x1 - x2) ** 2 + (y1 - y2) ** 2;
  const result = { up: false, down: false, left: false, right: false, fire: false };

  if (!ai.mem || ai.mem.round !== state.round) {
    ai.mem = {
      round: state.round,
      lastFrame: state.frame,
      lastFireFrame: -1e9,
      enemyHistory: Object.create(null),
      path: [],
      pathFrame: -1e9,
      pathTarget: null,
      stuckAnchor: { x: state.you.x, y: state.you.y, frame: state.frame },
      stuckSince: state.frame,
      stuck: false,
      moveMode: 0,
      moveUntil: 0,
      shotCache: null,
      shotFrame: -1e9
    };
  }

  const m = ai.mem;
  const { you, env, arena } = state;
  const dt = Math.max(1, state.frame - m.lastFrame);
  m.lastFrame = state.frame;

  const aliveEnemies = state.tanks.filter(t => !t.isYou && t.alive);
  const enemyById = Object.create(null);
  for (const t of aliveEnemies) enemyById[t.id] = t;

  const enemyVel = Object.create(null);
  for (const t of aliveEnemies) {
    const old = m.enemyHistory[t.id];
    if (old && state.frame > old.frame) {
      const d = state.frame - old.frame;
      enemyVel[t.id] = {
        x: clamp((t.x - old.x) / d, -env.vmax, env.vmax),
        y: clamp((t.y - old.y) / d, -env.vmax, env.vmax)
      };
    } else {
      enemyVel[t.id] = { x: 0, y: 0 };
    }
    m.enemyHistory[t.id] = { x: t.x, y: t.y, frame: state.frame };
  }
  for (const id of Object.keys(m.enemyHistory)) {
    if (!enemyById[id]) delete m.enemyHistory[id];
  }

  const walls = arena.walls || [];
  const radius = env.tankR;
  const wallHit = (x, y, r = radius) => {
    for (const w of walls) {
      const cx = clamp(x, w.x, w.x + w.w);
      const cy = clamp(y, w.y, w.y + w.h);
      if (dist2(x, y, cx, cy) < r * r) return true;
    }
    return false;
  };
  const segmentBlocked = (x1, y1, x2, y2, r = radius) => {
    const dx = x2 - x1, dy = y2 - y1;
    const n = Math.max(1, Math.ceil(Math.hypot(dx, dy) / 4));
    for (let i = 1; i <= n; i++) {
      const f = i / n;
      if (wallHit(x1 + dx * f, y1 + dy * f, r)) return true;
    }
    return false;
  };

  const cols = Math.floor(arena.width / env.cell);
  const rows = Math.floor(arena.height / env.cell);
  const centers = [];
  for (let y = 0; y < rows; y++) {
    centers[y] = [];
    for (let x = 0; x < cols; x++) {
      const px = (x + 0.5) * env.cell;
      const py = (y + 0.5) * env.cell;
      centers[y][x] = wallHit(px, py, radius + 1) ? null : { x: px, y: py };
    }
  }
  const cellOf = (x, y) => ({
    x: clamp(Math.floor(x / env.cell), 0, cols - 1),
    y: clamp(Math.floor(y / env.cell), 0, rows - 1)
  });
  const startCell = cellOf(you.x, you.y);

  const nearestCell = (x, y) => {
    const c = cellOf(x, y);
    if (centers[c.y][c.x]) return c;
    let best = null, bd = Infinity;
    for (let yy = 0; yy < rows; yy++) for (let xx = 0; xx < cols; xx++) {
      if (!centers[yy][xx]) continue;
      const d = dist2(x, y, centers[yy][xx].x, centers[yy][xx].y);
      if (d < bd) { bd = d; best = { x: xx, y: yy }; }
    }
    return best || c;
  };

  const target = aliveEnemies.length ? aliveEnemies.reduce((best, t) => {
    const threat = Object.values(enemyVel).filter(v => v).length;
    const score = Math.sqrt(dist2(you.x, you.y, t.x, t.y)) + (threat > 1 ? 0 : 0);
    return !best || score < best.score ? { tank: t, score } : best;
  }, null).tank : null;

  let goalCell = null;
  if (target) {
    const tc = nearestCell(target.x, target.y);
    goalCell = tc;
    const movedTargetCell = !m.pathTarget || m.pathTarget.x !== tc.x || m.pathTarget.y !== tc.y;
    if (movedTargetCell || state.frame - m.pathFrame >= 16 || !m.path.length) {
      const sx = nearestCell(you.x, you.y);
      const queue = [sx];
      const prev = Array.from({ length: rows }, () => Array(cols).fill(null));
      const seen = Array.from({ length: rows }, () => Array(cols).fill(false));
      seen[sx.y][sx.x] = true;
      const dirs = [[1, 0], [-1, 0], [0, 1], [0, -1]];
      let found = false;
      for (let qi = 0; qi < queue.length && !found; qi++) {
        const c = queue[qi];
        if (c.x === tc.x && c.y === tc.y) { found = true; break; }
        for (const [dx, dy] of dirs) {
          const nx = c.x + dx, ny = c.y + dy;
          if (nx < 0 || ny < 0 || nx >= cols || ny >= rows || seen[ny][nx] || !centers[ny][nx]) continue;
          const a = centers[c.y][c.x], b = centers[ny][nx];
          if (segmentBlocked(a.x, a.y, b.x, b.y, radius + 1)) continue;
          seen[ny][nx] = true;
          prev[ny][nx] = c;
          queue.push({ x: nx, y: ny });
        }
      }
      let path = [];
      if (found) {
        let c = tc;
        while (c && !(c.x === sx.x && c.y === sx.y)) {
          path.push(centers[c.y][c.x]);
          c = prev[c.y][c.x];
        }
        path.reverse();
      }
      const points = [{ x: you.x, y: you.y }, ...path];
      let simplified = [];
      let i = 0;
      while (i < points.length - 1) {
        let j = points.length - 1;
        while (j > i + 1 && segmentBlocked(points[i].x, points[i].y, points[j].x, points[j].y, radius + 1)) j--;
        simplified.push(points[j]);
        i = j;
      }
      m.path = simplified;
      m.pathFrame = state.frame;
      m.pathTarget = tc;
    }
  } else {
    m.path = [];
    m.pathTarget = null;
  }

  const moved = Math.hypot(you.x - m.stuckAnchor.x, you.y - m.stuckAnchor.y);
  if (state.frame - m.stuckSince >= 60) {
    m.stuck = moved < 12;
    m.stuckAnchor = { x: you.x, y: you.y, frame: state.frame };
    m.stuckSince = state.frame;
    if (m.stuck) {
      m.pathFrame = -1e9;
      m.moveUntil = 0;
    }
  }

  let waypoint = m.path[0] || null;
  while (waypoint && Math.hypot(you.x - waypoint.x, you.y - waypoint.y) < 18) {
    m.path.shift();
    waypoint = m.path[0] || null;
  }
  if (!waypoint && target) waypoint = { x: target.x, y: target.y };

  let desiredMoveAngle = you.angle;
  if (waypoint) desiredMoveAngle = Math.atan2(waypoint.y - you.y, waypoint.x - you.x);

  const bulletThreat = (b) => {
    const dx = you.x - b.x, dy = you.y - b.y;
    const d = Math.hypot(dx, dy);
    if (d < 0.001) return 1;
    const closing = (b.vx * dx + b.vy * dy) / d;
    return closing > 0.4 && d < 120 ? (120 - d) / 120 : 0;
  };
  let danger = 0;
  for (const b of state.bullets) danger = Math.max(danger, bulletThreat(b));

  if (m.stuck) {
    result.down = true;
    if (Math.sin(state.frame * 0.13) > 0) result.left = true;
    else result.right = true;
    m.stuck = false;
  } else {
    const angleError = wrap(desiredMoveAngle - you.angle);
    if (Math.abs(angleError) > 0.14) {
      result.left = angleError < 0;
      result.right = angleError > 0;
      if (Math.abs(angleError) > 1.9) result.down = true;
      else result.up = true;
    } else {
      result.up = true;
    }
    if (danger > 0.45) {
      result.down = true;
      result.up = false;
      const evade = wrap(desiredMoveAngle + (Math.sin(state.frame * 0.17) > 0 ? 1.1 : -1.1) - you.angle);
      result.left = evade < -0.14;
      result.right = evade > 0.14;
    }
  }

  const lineBlocked = (x1, y1, x2, y2, r = 2.5) => segmentBlocked(x1, y1, x2, y2, r);
  const predictShot = (enemy) => {
    const ev = enemyVel[enemy.id] || { x: 0, y: 0 };
    const dx = enemy.x - you.x, dy = enemy.y - you.y;
    const t = Math.hypot(dx, dy) / env.bspd;
    return Math.atan2(enemy.y + ev.y * t - you.y, enemy.x + ev.x * t - you.x);
  };
  let shot = null;
  let shotScore = -Infinity;
  for (const e of aliveEnemies) {
    const angle = predictShot(e);
    const err = Math.abs(wrap(angle - you.angle));
    let blocked = lineBlocked(you.x, you.y, e.x, e.y, 2.5);
    let score = 3 - err * 2 - Math.hypot(e.x - you.x, e.y - you.y) / 500;
    if (!blocked) score += 2;
    else score -= 2;
    if (score > shotScore) { shotScore = score; shot = { angle, enemy: e, blocked }; }
  }

  if (shot) {
    const aimError = wrap(shot.angle - you.angle);
    if (Math.abs(aimError) > 0.14) {
      result.left = aimError < 0;
      result.right = aimError > 0;
    }
    const cooldownReady = state.frame - m.lastFireFrame >= env.fcool;
    const slotsReady = you.bullets < env.bmax;
    const aligned = Math.abs(aimError) <= 0.20;
    if (cooldownReady && slotsReady && aligned) {
      result.fire = true;
      m.lastFireFrame = state.frame;
    }
  }

  return result;
}
