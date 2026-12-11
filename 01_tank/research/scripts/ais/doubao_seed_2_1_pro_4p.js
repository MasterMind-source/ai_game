function ai(state) {
  const { frame, round, arena, env, you } = state;
  const W = arena.width, H = arena.height;
  const CELL = env.cell;
  const COLS = Math.round(W / CELL);
  const ROWS = Math.round(H / CELL);
  const TANK_R = env.tankR;
  const BULLET_R = 2.5;
  const TWO_PI = Math.PI * 2;

  if (!ai.mem || ai.mem.round !== round) {
    ai.mem = {
      round,
      lastFireFrame: -999,
      enemies: {},
      pathCache: null,
      pathFrame: -999,
      aimCache: null,
      aimFrame: -999,
      trail: [],
      stuckUntil: -99,
      stuckTurn: 1,
      moveMode: "forward",
      graph: null,
      graphKey: ""
    };
  }
  const mem = ai.mem;

  function normAngle(a) {
    while (a > Math.PI) a -= TWO_PI;
    while (a < -Math.PI) a += TWO_PI;
    return a;
  }

  function angleDiff(a, b) {
    return normAngle(a - b);
  }

  function dist(ax, ay, bx, by) {
    return Math.hypot(ax - bx, ay - by);
  }

  function clamp(v, a, b) {
    return Math.max(a, Math.min(b, v));
  }

  function cellOf(x, y) {
    return {
      c: clamp(Math.floor(x / CELL), 0, COLS - 1),
      r: clamp(Math.floor(y / CELL), 0, ROWS - 1)
    };
  }

  function cellCenter(c, r) {
    return { x: c * CELL + CELL / 2, y: r * CELL + CELL / 2 };
  }

  const boundWalls = [
    { x: -8, y: 0, w: 8, h: H },
    { x: W, y: 0, w: 8, h: H },
    { x: 0, y: -8, w: W, h: 8 },
    { x: 0, y: H, w: W, h: 8 }
  ];
  const allWalls = arena.walls.concat(boundWalls);

  function segCircleHitsRect(x1, y1, x2, y2, rect, radius) {
    const rx = rect.x - radius;
    const ry = rect.y - radius;
    const rx2 = rect.x + rect.w + radius;
    const ry2 = rect.y + rect.h + radius;

    let tmin = 0;
    let tmax = 1;
    const dx = x2 - x1;
    const dy = y2 - y1;

    if (Math.abs(dx) < 1e-9) {
      if (x1 < rx || x1 > rx2) return false;
    } else {
      let t1 = (rx - x1) / dx;
      let t2 = (rx2 - x1) / dx;
      if (t1 > t2) { const t = t1; t1 = t2; t2 = t; }
      tmin = Math.max(tmin, t1);
      tmax = Math.min(tmax, t2);
      if (tmin > tmax) return false;
    }

    if (Math.abs(dy) < 1e-9) {
      if (y1 < ry || y1 > ry2) return false;
    } else {
      let t1 = (ry - y1) / dy;
      let t2 = (ry2 - y1) / dy;
      if (t1 > t2) { const t = t1; t1 = t2; t2 = t; }
      tmin = Math.max(tmin, t1);
      tmax = Math.min(tmax, t2);
      if (tmin > tmax) return false;
    }

    return tmax >= 0 && tmin <= 1;
  }

  function segmentBlocked(x1, y1, x2, y2, radius = TANK_R) {
    for (const wall of allWalls) {
      if (segCircleHitsRect(x1, y1, x2, y2, wall, radius)) return true;
    }
    return false;
  }

  function buildGraph() {
    const graph = Array.from({ length: ROWS }, () => new Array(COLS));
    for (let r = 0; r < ROWS; r++) {
      for (let c = 0; c < COLS; c++) graph[r][c] = [];
    }

    for (let r = 0; r < ROWS; r++) {
      for (let c = 0; c < COLS; c++) {
        const a = cellCenter(c, r);
        if (c + 1 < COLS) {
          const b = cellCenter(c + 1, r);
          if (!segmentBlocked(a.x, a.y, b.x, b.y, TANK_R + 1)) {
            graph[r][c].push([c + 1, r]);
            graph[r][c + 1].push([c, r]);
          }
        }
        if (r + 1 < ROWS) {
          const b = cellCenter(c, r + 1);
          if (!segmentBlocked(a.x, a.y, b.x, b.y, TANK_R + 1)) {
            graph[r][c].push([c, r + 1]);
            graph[r + 1][c].push([c, r]);
          }
        }
      }
    }
    return graph;
  }

  if (!mem.graph) mem.graph = buildGraph();

  function bfs(sc, sr) {
    const distGrid = Array.from({ length: ROWS }, () => new Array(COLS).fill(-1));
    const parent = Array.from({ length: ROWS }, () => new Array(COLS).fill(null));
    const q = [[sc, sr]];
    distGrid[sr][sc] = 0;
    let head = 0;

    while (head < q.length) {
      const [c, r] = q[head++];
      for (const [nc, nr] of mem.graph[r][c]) {
        if (distGrid[nr][nc] === -1) {
          distGrid[nr][nc] = distGrid[r][c] + 1;
          parent[nr][nc] = [c, r];
          q.push([nc, nr]);
        }
      }
    }
    return { distGrid, parent };
  }

  function reconstruct(parent, sc, sr, tc, tr) {
    const path = [];
    let c = tc, r = tr;
    if (parent[r] && parent[r][c] === null && (c !== sc || r !== sr)) return null;

    while (c !== sc || r !== sr) {
      path.push(cellCenter(c, r));
      const p = parent[r][c];
      if (!p) return null;
      c = p[0];
      r = p[1];
    }
    path.reverse();
    return path;
  }

  function simplifyPath(x, y, path) {
    if (!path || !path.length) return [];
    const result = [];
    let i = 0;
    let sx = x, sy = y;

    while (i < path.length) {
      let j = path.length - 1;
      while (j > i && segmentBlocked(sx, sy, path[j].x, path[j].y, TANK_R + 1)) {
        j--;
      }
      result.push(path[j]);
      sx = path[j].x;
      sy = path[j].y;
      i = j + 1;
    }
    return result;
  }

  const aliveEnemies = state.tanks.filter(t => !t.isYou && t.alive);

  for (const e of aliveEnemies) {
    const old = mem.enemies[e.id];
    if (old) {
      const dt = Math.max(1, frame - old.frame);
      e.evx = (e.x - old.x) / dt;
      e.evy = (e.y - old.y) / dt;
    } else {
      e.evx = 0;
      e.evy = 0;
    }
    mem.enemies[e.id] = { frame, x: e.x, y: e.y, vx: e.evx, vy: e.evy };
  }

  function rayWall(x1, y1, x2, y2) {
    let best = null;
    const dx = x2 - x1;
    const dy = y2 - y1;

    for (const wall of allWalls) {
      const rx = wall.x - BULLET_R;
      const ry = wall.y - BULLET_R;
      const rx2 = wall.x + wall.w + BULLET_R;
      const ry2 = wall.y + wall.h + BULLET_R;

      let tmin = 0, tmax = 1;
      let nx = 0, ny = 0;

      if (Math.abs(dx) < 1e-9) {
        if (x1 < rx || x1 > rx2) continue;
      } else {
        let ta = (rx - x1) / dx;
        let tb = (rx2 - x1) / dx;
        if (ta > tb) { const t = ta; ta = tb; tb = t; }
        if (ta > tmin) { tmin = ta; nx = dx > 0 ? -1 : 1; ny = 0; }
        tmax = Math.min(tmax, tb);
        if (tmin > tmax) continue;
      }

      if (Math.abs(dy) < 1e-9) {
        if (y1 < ry || y1 > ry2) continue;
      } else {
        let ta = (ry - y1) / dy;
        let tb = (ry2 - y1) / dy;
        if (ta > tb) { const t = ta; ta = tb; tb = t; }
        if (ta > tmin) { tmin = ta; nx = 0; ny = dy > 0 ? -1 : 1; }
        tmax = Math.min(tmax, tb);
        if (tmin > tmax) continue;
      }

      if (tmax >= 0 && tmin <= 1 && tmin > 0.00001) {
        if (!best || tmin < best.t) best = { t: tmin, nx, ny };
      }
    }
    return best;
  }

  function simulateBullet(x, y, vx, vy, horizon) {
    const pts = [{ x, y, t: 0 }];
    let t = 0;
    const substeps = 2;

    while (t < horizon) {
      const speed = Math.hypot(vx, vy) || env.bspd;
      const stepDist = speed / substeps;
      const dx = vx / speed * stepDist;
      const dy = vy / speed * stepDist;

      for (let s = 0; s < substeps && t < horizon; s++) {
        const nx = x + dx;
        const ny = y + dy;
        const hit = rayWall(x, y, nx, ny);

        if (hit) {
          x = x + (nx - x) * hit.t;
          y = y + (ny - y) * hit.t;

          if (Math.abs(hit.nx) > 0.5) vx = -vx;
          if (Math.abs(hit.ny) > 0.5) vy = -vy;

          x += hit.nx * 0.08;
          y += hit.ny * 0.08;
        } else {
          x = nx;
          y = ny;
        }

        t++;
        pts.push({ x, y, t });
      }
    }
    return pts;
  }

  function pointSegmentDist(px, py, x1, y1, x2, y2) {
    const dx = x2 - x1;
    const dy = y2 - y1;
    const l2 = dx * dx + dy * dy;
    let t = l2 > 0 ? ((px - x1) * dx + (py - y1) * dy) / l2 : 0;
    t = clamp(t, 0, 1);
    return dist(px, py, x1 + dx * t, y1 + dy * t);
  }

  function bulletPaths() {
    if (!bulletPaths.cache || bulletPaths.frame !== frame) {
      bulletPaths.cache = state.bullets.map(b => ({
        owner: b.owner,
        x: b.x,
        y: b.y,
        pts: simulateBullet(b.x, b.y, b.vx, b.vy, 70)
      }));
      bulletPaths.frame = frame;
    }
    return bulletPaths.cache;
  }
  bulletPaths.cache = null;
  bulletPaths.frame = -1;

  function immediateThreat() {
    const paths = bulletPaths();
    let bestDanger = 999;

    for (const p of paths) {
      if (p.owner === you.id && dist(p.x, p.y, you.x, you.y) < 28) continue;

      let last = p.pts[0];
      for (let i = 1; i < p.pts.length && i < 46; i++) {
        const cur = p.pts[i];
        const futureX = you.x + you.vx * cur.t * 0.55;
        const futureY = you.y + you.vy * cur.t * 0.55;
        const d = pointSegmentDist(futureX, futureY, last.x, last.y, cur.x, cur.y);

        if (d < TANK_R + 5 + cur.t * 0.12) {
          const danger = d - cur.t * 0.08;
          if (danger < bestDanger) bestDanger = danger;
        }
        last = cur;
      }
    }
    return bestDanger < 15;
  }

  const threatened = immediateThreat();

  function scoreMoveAngle(a) {
    let score = 0;
    const fx = Math.cos(a), fy = Math.sin(a);
    let x = you.x, y = you.y;

    for (let i = 0; i < 18; i++) {
      const nx = x + fx * env.vmax;
      const ny = y + fy * env.vmax;
      if (segmentBlocked(x, y, nx, ny, TANK_R)) {
        score += 80 + (18 - i) * 6;
        break;
      }
      x = nx;
      y = ny;
    }

    for (const p of bulletPaths()) {
      if (p.owner === you.id && dist(p.x, p.y, you.x, you.y) < 28) continue;
      let last = p.pts[0];
      for (let i = 1; i < p.pts.length && i < 52; i++) {
        const cur = p.pts[i];
        const futureX = you.x + fx * env.vmax * cur.t * 0.8;
        const futureY = you.y + fy * env.vmax * cur.t * 0.8;
        const d = pointSegmentDist(futureX, futureY, last.x, last.y, cur.x, cur.y);
        if (d < 18) score += (18 - d) * 3;
        last = cur;
      }
    }

    for (const e of aliveEnemies) {
      const d = dist(x, y, e.x, e.y);
      if (d < 55) score += (55 - d) * 0.25;
    }

    return score;
  }

  function findBestAim() {
    if (mem.aimCache && frame - mem.aimFrame < 12) return mem.aimCache;

    let best = null;
    const tryAngle = (a) => {
      const mx = you.x + Math.cos(a) * 12;
      const my = you.y + Math.sin(a) * 12;
      let bvx = Math.cos(a) * env.bspd + you.vx * 0.35;
      let bvy = Math.sin(a) * env.bspd + you.vy * 0.35;
      const sp = Math.hypot(bvx, bvy);
      if (sp > env.bspd + 1.2) {
        bvx *= env.bspd / sp;
        bvy *= env.bspd / sp;
      }

      const pts = simulateBullet(mx, my, bvx, bvy, 150);
      let bestHit = null;

      for (let i = 1; i < pts.length; i++) {
        const p = pts[i];
        const t = p.t;

        for (const e of aliveEnemies) {
          const evx = mem.enemies[e.id] ? mem.enemies[e.id].vx : 0;
          const evy = mem.enemies[e.id] ? mem.enemies[e.id].vy : 0;
          const ex = e.x + evx * t * 0.65;
          const ey = e.y + evy * t * 0.65;
          const d = dist(p.x, p.y, ex, ey);
          if (d < 12.5) {
            const candidate = { t, d, angle: a, x: p.x, y: p.y };
            if (!bestHit || t < bestHit.t) bestHit = candidate;
          }
        }

        if (t > env.selfSafe && dist(p.x, p.y, you.x, you.y) < 15) {
          return { angle: a, hit: null, selfDanger: true, score: -999 };
        }

        if (bestHit) break;
      }

      return {
        angle: a,
        hit: bestHit,
        selfDanger: false,
        score: bestHit ? 1000 - bestHit.t * 4 - bestHit.d * 3 : 0
      };
    };

    const N = 28;
    for (let i = 0; i < N; i++) {
      const cand = tryAngle(i / N * TWO_PI);
      if (!best || cand.score > best.score) best = cand;
    }

    if (best && best.hit) {
      const base = best.angle;
      for (let i = -5; i <= 5; i++) {
        const cand = tryAngle(normAngle(base + i * 0.025));
        if (cand.score > best.score) best = cand;
      }
    }

    mem.aimCache = best;
    mem.aimFrame = frame;
    return best;
  }

  const aim = findBestAim();
  const canFire =
    you.bullets < env.bmax &&
    frame - mem.lastFireFrame >= env.fcool &&
    aim && aim.hit &&
    !aim.selfDanger &&
    Math.abs(angleDiff(aim.angle, you.angle)) < 0.16;

  let target = null;
  if (aliveEnemies.length) {
    target = aliveEnemies[0];
    for (const e of aliveEnemies) {
      if (dist(e.x, e.y, you.x, you.y) < dist(target.x, target.y, you.x, you.y)) target = e;
    }
  }

  let desiredAngle = null;
  let path = [];

  if (target) {
    const start = cellOf(you.x, you.y);
    const goal = cellOf(target.x, target.y);

    if (!mem.pathCache || frame - mem.pathFrame > 16 || mem.pathCache.goal.c !== goal.c || mem.pathCache.goal.r !== goal.r) {
      const bfsData = bfs(start.c, start.r);
      const raw = reconstruct(bfsData.parent, start.c, start.r, goal.c, goal.r);
      const simple = raw ? simplifyPath(you.x, you.y, raw) : [];
      mem.pathCache = { raw, simple, goal };
      mem.pathFrame = frame;
    }

    path = simplifyPath(you.x, you.y, mem.pathCache.raw || []);
    if (path.length) desiredAngle = Math.atan2(path[0].y - you.y, path[0].x - you.x);
    else desiredAngle = Math.atan2(target.y - you.y, target.x - you.x);
  }

  mem.trail.push({ frame, x: you.x, y: you.y });
  while (mem.trail.length && frame - mem.trail[0].frame > 65) mem.trail.shift();

  let stuck = false;
  if (mem.trail.length > 4 && frame - mem.trail[0].frame >= 55) {
    const old = mem.trail[0];
    if (dist(old.x, old.y, you.x, you.y) < 12) {
      stuck = true;
      if (frame > mem.stuckUntil) {
        mem.stuckUntil = frame + 18 + Math.floor(Math.random() * 10);
        mem.stuckTurn = Math.random() < 0.5 ? -1 : 1;
      }
    }
  }

  if (stuck && frame < mem.stuckUntil) {
    desiredAngle = normAngle(you.angle + mem.stuckTurn * 1.25);
  }

  let evasiveAngle = null;
  let evasiveScore = Infinity;

  if (threatened) {
    for (let i = 0; i < 16; i++) {
      const a = i / 16 * TWO_PI;
      const s = scoreMoveAngle(a) + Math.abs(angleDiff(a, you.angle)) * 0.15;
      if (s < evasiveScore) {
        evasiveScore = s;
        evasiveAngle = a;
      }
    }
  }

  let steerAngle = desiredAngle === null ? you.angle : desiredAngle;

  if (evasiveAngle !== null && evasiveScore < 60) {
    steerAngle = evasiveAngle;
  } else if (aim && aim.hit && !aim.selfDanger && target && dist(target.x, target.y, you.x, you.y) < 360) {
    const aimDiff = Math.abs(angleDiff(aim.angle, you.angle));
    if (aimDiff < 0.9 || (!segmentBlocked(you.x, you.y, you.x + Math.cos(aim.angle) * 70, you.y + Math.sin(aim.angle) * 70, TANK_R) && aimDiff < 1.7)) {
      steerAngle = aim.angle;
    }
  }

  const forwardError = angleDiff(steerAngle, you.angle);
  const reverseError = angleDiff(normAngle(steerAngle + Math.PI), you.angle);
  const useReverse =
    Math.abs(reverseError) < Math.abs(forwardError) - 0.25 ||
    (stuck && frame < mem.stuckUntil) ||
    (evasiveAngle !== null && Math.abs(reverseError) < Math.abs(forwardError));

  let targetOrientation = steerAngle;
  if (useReverse) targetOrientation = normAngle(steerAngle + Math.PI);

  const turnError = angleDiff(targetOrientation, you.angle);
  let left = false, right = false;
  if (turnError < -0.13) left = true;
  if (turnError > 0.13) right = true;

  const fx = Math.cos(you.angle), fy = Math.sin(you.angle);
  const forwardBlocked = segmentBlocked(
    you.x,
    you.y,
    you.x + fx * env.vmax * 5 + you.vx * 3,
    you.y + fy * env.vmax * 5 + you.vy * 3,
    TANK_R
  );
  const backwardBlocked = segmentBlocked(
    you.x,
    you.y,
    you.x - fx * env.vmax * 4 - you.vx * 2,
    you.y - fy * env.vmax * 4 - you.vy * 2,
    TANK_R
  );

  let up = false, down = false;
  if (useReverse) {
    if (!backwardBlocked) down = true;
    else if (!forwardBlocked) up = true;
  } else {
    if (!forwardBlocked) up = true;
    else if (!backwardBlocked) down = true;
  }

  if (stuck && frame < mem.stuckUntil) {
    if (mem.stuckTurn < 0) left = true;
    else right = true;
    if (Math.random() < 0.65) {
      up = false;
      down = !backwardBlocked;
    } else {
      up = !forwardBlocked;
      down = false;
    }
  }

  if (path.length && dist(path[0].x, path[0].y, you.x, you.y) < 14) {
    path.shift();
  }

  let fire = false;
  if (canFire) {
    fire = true;
    mem.lastFireFrame = frame;
  }

  return {
    up: !!up,
    down: !!down,
    left: !!left,
    right: !!right,
    fire: !!fire
  };
}
