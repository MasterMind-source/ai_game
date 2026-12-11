function ai(state) {
  const { frame, round, arena, env, you, tanks, bullets } = state;
  const walls = arena.walls;
  const W = arena.width, H = arena.height, CELL = env.cell;
  const COLS = Math.round(W / CELL), ROWS = Math.round(H / CELL);
  const TANK_R = env.tankR;
  const TURN = env.turn * 4; // 一次决策实际连续转向量
  const DEAD = 0.15;

  if (!ai.mem || ai.mem.round !== round) {
    ai.mem = {
      round,
      lastFrame: frame,
      lastFire: -999,
      hist: Object.create(null),
      pathFrame: -999,
      path: [],
      targetId: null,
      wp: null,
      stuckFrame: frame,
      stuckPos: { x: you.x, y: you.y },
      escapeUntil: -1,
      escapeTurn: 1,
      escapeReverse: false,
      shotCache: { frame: -999, list: [] },
      threatCache: { frame: -999, danger: false, dir: 0 }
    };
  }
  const mem = ai.mem;
  mem.lastFrame = frame;

  const alive = tanks.filter(t => t.alive && !t.isYou);
  if (!you.alive || alive.length === 0) {
    return { up: false, down: false, left: false, right: false, fire: false };
  }

  function angleDiff(a, b) {
    let d = a - b;
    while (d > Math.PI) d -= Math.PI * 2;
    while (d < -Math.PI) d += Math.PI * 2;
    return d;
  }
  function dist(ax, ay, bx, by) {
    return Math.hypot(ax - bx, ay - by);
  }
  function circleRect(cx, cy, r, w) {
    const nx = Math.max(w.x, Math.min(cx, w.x + w.w));
    const ny = Math.max(w.y, Math.min(cy, w.y + w.h));
    return dist(cx, cy, nx, ny) <= r;
  }
  function pointBlocked(x, y, r) {
    if (x < r || y < r || x > W - r || y > H - r) return true;
    for (const w of walls) if (circleRect(x, y, r, w)) return true;
    return false;
  }
  function segmentBlocked(x0, y0, x1, y1, r) {
    const steps = Math.max(4, Math.ceil(dist(x0, y0, x1, y1) / 8));
    for (let i = 0; i <= steps; i++) {
      const t = i / steps;
      if (pointBlocked(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, r)) return true;
    }
    return false;
  }
  function cellCenter(i, j) {
    return { x: CELL / 2 + i * CELL, y: CELL / 2 + j * CELL };
  }
  function posCell(x, y) {
    return {
      i: Math.max(0, Math.min(COLS - 1, Math.floor(x / CELL))),
      j: Math.max(0, Math.min(ROWS - 1, Math.floor(y / CELL)))
    };
  }
  function edgeOpen(a, b) {
    const p = cellCenter(a.i, a.j), q = cellCenter(b.i, b.j);
    return !segmentBlocked(p.x, p.y, q.x, q.y, TANK_R + 2.5);
  }
  function bfs(start, goal) {
    const key = (i, j) => i + ',' + j;
    const q = [start], prev = new Map();
    prev.set(key(start.i, start.j), null);
    while (q.length) {
      const c = q.shift();
      if (c.i === goal.i && c.j === goal.j) break;
      const ns = [
        { i: c.i + 1, j: c.j }, { i: c.i - 1, j: c.j },
        { i: c.i, j: c.j + 1 }, { i: c.i, j: c.j - 1 }
      ];
      for (const n of ns) {
        if (n.i < 0 || n.j < 0 || n.i >= COLS || n.j >= ROWS) continue;
        const k = key(n.i, n.j);
        if (prev.has(k)) continue;
        if (!edgeOpen(c, n)) continue;
        prev.set(k, c);
        q.push(n);
      }
    }
    const gk = key(goal.i, goal.j);
    if (!prev.has(gk)) return [];
    const out = [];
    let cur = goal;
    while (cur) {
      out.push(cellCenter(cur.i, cur.j));
      cur = prev.get(key(cur.i, cur.j));
    }
    return out.reverse();
  }

  // 敌人速度估计：位移 / 物理帧差
  for (const t of alive) {
    const old = mem.hist[t.id];
    if (old) {
      const dt = Math.max(1, frame - old.frame);
      t.evx = (t.x - old.x) / dt;
      t.evy = (t.y - old.y) / dt;
    } else {
      t.evx = 0; t.evy = 0;
    }
    mem.hist[t.id] = { frame, x: t.x, y: t.y };
  }
  for (const id in mem.hist) {
    if (!alive.some(t => t.id === id)) delete mem.hist[id];
  }

  // 目标选择：最近且路径可获得，其次直线最近
  let target = alive[0];
  let bestD = Infinity;
  for (const t of alive) {
    const d = dist(you.x, you.y, t.x, t.y) - Math.hypot(t.evx, t.evy) * 8;
    if (d < bestD) { bestD = d; target = t; }
  }

  const myCell = posCell(you.x, you.y);
  const targetCell = posCell(target.x, target.y);
  const targetCellKey = targetCell.i + ',' + targetCell.j;
  if (mem.targetId !== target.id || mem.targetCellKey !== targetCellKey ||
      frame - mem.pathFrame >= 16) {
    mem.path = bfs(myCell, targetCell);
    mem.pathFrame = frame;
    mem.targetId = target.id;
    mem.targetCellKey = targetCellKey;
  }

  // 视线裁剪航点
  let wp = null;
  const fullPath = mem.path.slice();
  for (let i = fullPath.length - 1; i >= 0; i--) {
    const p = fullPath[i];
    if (!segmentBlocked(you.x, you.y, p.x, p.y, TANK_R + 1.5)) {
      wp = p;
      break;
    }
  }
  if (!wp) wp = { x: target.x, y: target.y };
  if (dist(you.x, you.y, wp.x, wp.y) < 18 && fullPath.length > 1) {
    wp = fullPath[Math.min(fullPath.length - 1, fullPath.indexOf(wp) + 1)] || wp;
  }
  mem.wp = wp;

  // 卡死检测：60 物理帧净位移
  if (frame - mem.stuckFrame >= 60) {
    if (dist(you.x, you.y, mem.stuckPos.x, mem.stackPos || mem.stuckPos.y) < 12) {
      mem.escapeUntil = frame + 42;
      mem.escapeTurn = Math.random() < 0.5 ? -1 : 1;
      mem.escapeReverse = Math.random() < 0.65;
      mem.pathFrame = -999;
    }
    mem.stuckFrame = frame;
    mem.stuckPos = { x: you.x, y: you.y };
  }

  // 子弹反弹轨迹
  function traceBullet(x, y, vx, vy, horizon) {
    const tr = [{ x, y }];
    let px = x, py = y;
    const r = 2.5;
    for (let f = 1; f <= horizon; f++) {
      for (let s = 0; s < 3; s++) {
        px = x; py = y;
        x += vx / 3;
        y += vy / 3;
        for (const w of walls) {
          if (x > w.x - r && x < w.x + w.w + r &&
              y > w.y - r && y < w.y + w.h + r) {
            const fromSide = px <= w.x - r || px >= w.x + w.w + r;
            const fromTop = py <= w.y - r || py >= w.y + w.h + r;
            if (fromSide && !fromTop) vx = -vx;
            else if (fromTop && !fromSide) vy = -vy;
            else { vx = -vx; vy = -vy; }
            x = px + vx / 3;
            y = py + vy / 3;
          }
        }
      }
      tr.push({ x, y });
    }
    return tr;
  }

  // 全局子弹威胁
  let danger = false, dangerDir = 0, dangerScore = Infinity;
  if (frame - mem.threatCache.frame >= 8) {
    for (const b of bullets) {
      const sp = Math.hypot(b.vx, b.vy) || env.bspd;
      const tr = traceBullet(b.x, b.y, b.vx, b.vy, 54);
      for (let f = 2; f < tr.length; f++) {
        const d = dist(you.x, you.y, tr[f].x, tr[f].y);
        if (d < 17) {
          danger = true;
          const dir = Math.atan2(tr[f].y - you.y, tr[f].x - you.x);
          const score = f + d * 0.2;
          if (score < dangerScore) {
            dangerScore = score;
            dangerDir = dir;
          }
          break;
        }
      }
    }
    mem.threatCache = { frame, danger, dir: dangerDir };
  } else {
    danger = mem.threatCache.danger;
    dangerDir = mem.threatCache.dir;
  }

  // 候选弹道粗扫描，定期缓存
  if (frame - mem.shotCache.frame >= 16) {
    const list = [];
    const speed0 = env.bspd + 0.35 * Math.hypot(you.vx, you.vy);
    for (let k = 0; k < 24; k++) {
      const a = k * Math.PI * 2 / 24;
      let vx = Math.cos(a) * speed0, vy = Math.sin(a) * speed0;
      let x = you.x + Math.cos(a) * 13, y = you.y + Math.sin(a) * 13;
      const tr = traceBullet(x, y, vx, vy, 104);
      let hit = null, selfRisk = 999;
      for (let f = 1; f < tr.length; f++) {
        if (f > 20 && dist(tr[f].x, tr[f].y, you.x, you.y) < 13) {
          selfRisk = f; break;
        }
        for (const t of alive) {
          const ex = t.x + (t.evx || 0) * f;
          const ey = t.y + (t.evy || 0) * f;
          if (dist(tr[f].x, tr[f].y, ex, ey) < 14) {
            hit = { id: t.id, frame: f };
            break;
          }
        }
        if (hit) break;
      }
      if (hit && selfRisk > hit.frame + 25) list.push({ angle: a, ...hit, selfRisk });
    }
    mem.shotCache = { frame, list };
  }

  // 选择运动方向
  let moveAngle;
  let reverse = false;
  if (danger) {
    // 垂直于子弹来袭方向，选可通行且远离所有子弹的一侧
    const base = dangerDir + Math.PI / 2;
    const candidates = [base, base + Math.PI, base + 0.55, base - 0.55];
    let best = null, bestScore = -Infinity;
    for (const a of candidates) {
      const nx = you.x + Math.cos(a) * 42;
      const ny = you.y + Math.sin(a) * 42;
      if (pointBlocked(nx, ny, TANK_R + 1)) continue;
      let score = 100;
      for (const b of bullets) {
        const tr = traceBullet(b.x, b.y, b.vx, b.vy, 36);
        for (const p of tr) score -= Math.max(0, 30 - dist(nx, ny, p.x, p.y));
      }
      score -= Math.abs(angleDiff(a, you.angle)) * 8;
      if (score > bestScore) { bestScore = score; best = a; }
    }
    moveAngle = best !== null ? best : dangerDir - Math.PI / 2;
  } else if (frame < mem.escapeUntil) {
    moveAngle = you.angle + mem.escapeTurn * 1.25;
    reverse = mem.escapeReverse;
  } else {
    moveAngle = Math.atan2(wp.y - you.y, wp.x - you.x);
    // 近距离敌人避免正面相撞，略偏向侧方
    if (dist(you.x, you.y, target.x, target.y) < 34) {
      const side = Math.sin(angleDiff(target.angle, moveAngle)) >= 0 ? 1 : -1;
      moveAngle += side * 0.45;
    }
  }

  const diff = angleDiff(moveAngle, you.angle);
  if (Math.abs(diff) > Math.PI * 0.72) {
    reverse = !danger && !reverse ? true : reverse;
  }

  let left = false, right = false, up = false, down = false;
  if (Math.abs(diff) > DEAD) {
    if (diff > 0) right = true;
    else left = true;
  }
  if (Math.abs(diff) < 0.95) {
    if (reverse) down = true;
    else up = true;
  } else if (frame < mem.escapeUntil) {
    down = mem.escapeReverse;
    up = !mem.escapeReverse;
  }

  // 开火：缓存弹道中朝向容差内的安全命中
  let fire = false;
  const coolReady = frame - mem.lastFire >= env.fcool && you.bullets < env.bmax;
  if (coolReady) {
    let bestShot = null, bestShotDiff = Infinity;
    for (const s of mem.shotCache.list) {
      const d = Math.abs(angleDiff(s.angle, you.angle));
      if (d < 0.17 && d < bestShotDiff) {
        bestShotDiff = d;
        bestShot = s;
      }
    }
    // 近身直瞄兜底：要求无墙且短时间不自伤
    if (!bestShot && dist(you.x, you.y, target.x, target.y) < 150) {
      const direct = Math.atan2(target.y - you.y, target.x - you.x);
      if (Math.abs(angleDiff(direct, you.angle)) < 0.17 &&
          !segmentBlocked(you.x, you.y, target.x, target.y, 5)) {
        bestShot = { id: target.id, frame: 30, selfRisk: 999 };
      }
    }
    if (bestShot) {
      fire = true;
      mem.lastFire = frame;
    }
  }

  // 防止贴墙持续加速：车头前方极近有墙且角度未调好时减少前进
  const fx = you.x + Math.cos(you.angle) * 18;
  const fy = you.y + Math.sin(you.angle) * 18;
  if (up && pointBlocked(fx, fy, TANK_R)) up = false;
  const bx = you.x - Math.cos(you.angle) * 18;
  const by = you.y - Math.sin(you.angle) * 18;
  if (down && pointBlocked(bx, by, TANK_R)) down = false;

  return { up, down, left, right, fire };
}
