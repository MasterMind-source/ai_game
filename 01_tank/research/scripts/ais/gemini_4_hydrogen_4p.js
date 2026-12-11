const mem = {
  round: -1,
  grid: null,
  enemyHist: {},
  lastFireFrame: -100,
  path: [],
  pathFrame: -100,
  pathGoalKey: "",
  shotCache: { frame: -100, angle: 0, score: -1, hitTime: 999, direct: false, targetId: null },
  stuck: { frame: 0, x: 0, y: 0, until: -1, move: 1, turn: 0 },
  lastMoveIdx: 4
};

function normAngle(a) {
  while (a > Math.PI) a -= 6.283185307179586;
  while (a < -Math.PI) a += 6.283185307179586;
  return a;
}

function segRectHit(x1, y1, x2, y2, rx, ry, rw, rh) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  let tmin = 0;
  let tmax = 1;

  if (Math.abs(dx) < 1e-9) {
    if (x1 < rx || x1 > rx + rw) return 2;
  } else {
    const inv = 1 / dx;
    let t1 = (rx - x1) * inv;
    let t2 = (rx + rw - x1) * inv;
    if (t1 > t2) { const tmp = t1; t1 = t2; t2 = tmp; }
    if (t1 > tmin) tmin = t1;
    if (t2 < tmax) tmax = t2;
    if (tmin > tmax) return 2;
  }

  if (Math.abs(dy) < 1e-9) {
    if (y1 < ry || y1 > ry + rh) return 2;
  } else {
    const inv = 1 / dy;
    let t1 = (ry - y1) * inv;
    let t2 = (ry + rh - y1) * inv;
    if (t1 > t2) { const tmp = t1; t1 = t2; t2 = tmp; }
    if (t1 > tmin) tmin = t1;
    if (t2 < tmax) tmax = t2;
    if (tmin > tmax) return 2;
  }

  return tmin;
}

function hasLOS(x1, y1, x2, y2, pad, walls) {
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    if (segRectHit(x1, y1, x2, y2, w.x - pad, w.y - pad, w.w + pad * 2, w.h + pad * 2) <= 1) {
      return false;
    }
  }
  return true;
}

function raycastWalls(x, y, vx, vy, maxT, walls, pad, width, height) {
  let bestT = maxT;
  let hitAxis = 0; // 1 = flip vx, 2 = flip vy

  if (vx > 1e-9) {
    const t = (width - pad - x) / vx;
    if (t > 1e-4 && t < bestT) { bestT = t; hitAxis = 1; }
  } else if (vx < -1e-9) {
    const t = (pad - x) / vx;
    if (t > 1e-4 && t < bestT) { bestT = t; hitAxis = 1; }
  }

  if (vy > 1e-9) {
    const t = (height - pad - y) / vy;
    if (t > 1e-4 && t < bestT) { bestT = t; hitAxis = 2; }
  } else if (vy < -1e-9) {
    const t = (pad - y) / vy;
    if (t > 1e-4 && t < bestT) { bestT = t; hitAxis = 2; }
  }

  const invVx = Math.abs(vx) > 1e-9 ? 1 / vx : 0;
  const invVy = Math.abs(vy) > 1e-9 ? 1 / vy : 0;

  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    const rx = w.x - pad;
    const ry = w.y - pad;
    const rx2 = w.x + w.w + pad;
    const ry2 = w.y + w.h + pad;

    let tminX = -1e9, tmaxX = 1e9;
    if (invVx !== 0) {
      let t1 = (rx - x) * invVx;
      let t2 = (rx2 - x) * invVx;
      if (t1 > t2) { const tmp = t1; t1 = t2; t2 = tmp; }
      tminX = t1; tmaxX = t2;
    } else if (x < rx || x > rx2) {
      continue;
    }

    let tminY = -1e9, tmaxY = 1e9;
    if (invVy !== 0) {
      let t1 = (ry - y) * invVy;
      let t2 = (ry2 - y) * invVy;
      if (t1 > t2) { const tmp = t1; t1 = t2; t2 = tmp; }
      tminY = t1; tmaxY = t2;
    } else if (y < ry || y > ry2) {
      continue;
    }

    const tEnter = tminX > tminY ? tminX : tminY;
    const tExit = tmaxX < tmaxY ? tmaxX : tmaxY;

    if (tEnter <= tExit && tExit > 1e-4 && tEnter < bestT) {
      if (tEnter > 1e-4) {
        bestT = tEnter;
        hitAxis = tminX > tminY ? 1 : 2;
      }
    }
  }

  return { t: bestT, axis: hitAxis };
}

function traceBullet(bx, by, bvx, bvy, horizon, walls, width, height, maxBounces) {
  const segs = [];
  let x = bx, y = by, vx = bvx, vy = bvy;
  let curT = 0;
  const pad = 2.5;

  for (let b = 0; b <= maxBounces && curT < horizon; b++) {
    const rem = horizon - curT;
    const hit = raycastWalls(x, y, vx, vy, rem, walls, pad, width, height);
    const nx = x + vx * hit.t;
    const ny = y + vy * hit.t;
    segs.push({ x1: x, y1: y, x2: nx, y2: ny, vx, vy, t1: curT, t2: curT + hit.t });
    curT += hit.t;
    if (hit.axis === 0) break;
    x = nx;
    y = ny;
    if (hit.axis === 1) vx = -vx;
    else vy = -vy;
    x += vx * 1e-3;
    y += vy * 1e-3;
  }
  return segs;
}

function buildNavGrid(arena, env) {
  const cell = env.cell || 80;
  const cols = Math.max(1, Math.floor(arena.width / cell));
  const rows = Math.max(1, Math.floor(arena.height / cell));
  const pad = (env.tankR || 9) + 1.5;
  const adj = new Array(cols * rows);
  const centers = new Array(cols * rows);

  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const idx = r * cols + c;
      centers[idx] = { x: c * cell + cell * 0.5, y: r * cell + cell * 0.5, c, r };
      adj[idx] = [];
    }
  }

  const dirs = [[1, 0], [-1, 0], [0, 1], [0, -1]];
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const idx = r * cols + c;
      const p1 = centers[idx];
      for (let d = 0; d < 4; d++) {
        const nc = c + dirs[d][0];
        const nr = r + dirs[d][1];
        if (nc < 0 || nc >= cols || nr < 0 || nr >= rows) continue;
        const nIdx = nr * cols + nc;
        const p2 = centers[nIdx];
        if (hasLOS(p1.x, p1.y, p2.x, p2.y, pad, arena.walls)) {
          adj[idx].push(nIdx);
        }
      }
    }
  }

  return { cols, rows, cell, centers, adj };
}

function findNearestCell(x, y, grid, walls, pad) {
  let c = Math.max(0, Math.min(grid.cols - 1, Math.floor(x / grid.cell)));
  let r = Math.max(0, Math.min(grid.rows - 1, Math.floor(y / grid.cell)));
  const directIdx = r * grid.cols + c;
  const dc = grid.centers[directIdx];
  if (hasLOS(x, y, dc.x, dc.y, pad, walls)) return directIdx;

  let bestIdx = directIdx;
  let bestDist = 1e9;
  for (let i = 0; i < grid.centers.length; i++) {
    const pt = grid.centers[i];
    const d = Math.hypot(pt.x - x, pt.y - y);
    if (d < bestDist && hasLOS(x, y, pt.x, pt.y, pad, walls)) {
      bestDist = d;
      bestIdx = i;
    }
  }
  return bestIdx;
}

function bfsPath(startIdx, goalIdx, grid) {
  if (startIdx === goalIdx) return [grid.centers[goalIdx]];
  const n = grid.centers.length;
  const prev = new Int16Array(n).fill(-1);
  const visited = new Uint8Array(n);
  const queue = [startIdx];
  visited[startIdx] = 1;
  let head = 0;
  let found = false;

  while (head < queue.length) {
    const cur = queue[head++];
    if (cur === goalIdx) { found = true; break; }
    const neighbors = grid.adj[cur];
    for (let i = 0; i < neighbors.length; i++) {
      const nxt = neighbors[i];
      if (!visited[nxt]) {
        visited[nxt] = 1;
        prev[nxt] = cur;
        queue.push(nxt);
      }
    }
  }

  if (!found) return [grid.centers[goalIdx]];
  const path = [];
  let cur = goalIdx;
  while (cur !== -1 && cur !== startIdx) {
    path.push(grid.centers[cur]);
    cur = prev[cur];
  }
  path.reverse();
  return path;
}

function stepTankPhysics(s, moveDir, turnDir, env, arena) {
  let { x, y, vx, vy, angle } = s;
  if (turnDir !== 0) {
    angle = normAngle(angle + turnDir * env.turn);
  }
  if (moveDir !== 0) {
    vx += Math.cos(angle) * env.acc * moveDir;
    vy += Math.sin(angle) * env.acc * moveDir;
  }
  vx *= env.fric;
  vy *= env.fric;
  const spd = Math.hypot(vx, vy);
  if (spd > env.vmax) {
    const k = env.vmax / spd;
    vx *= k;
    vy *= k;
  }

  x += vx;
  y += vy;

  const r = env.tankR;
  if (x < r) { x = r; if (vx < 0) vx *= -0.2; }
  else if (x > arena.width - r) { x = arena.width - r; if (vx > 0) vx *= -0.2; }
  if (y < r) { y = r; if (vy < 0) vy *= -0.2; }
  else if (y > arena.height - r) { y = arena.height - r; if (vy > 0) vy *= -0.2; }

  const walls = arena.walls;
  const r2 = r * r;
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    const cx = x < w.x ? w.x : (x > w.x + w.w ? w.x + w.w : x);
    const cy = y < w.y ? w.y : (y > w.y + w.h ? w.y + w.h : y);
    const dx = x - cx;
    const dy = y - cy;
    const d2 = dx * dx + dy * dy;
    if (d2 < r2 && d2 > 1e-8) {
      const d = Math.sqrt(d2);
      const nx = dx / d;
      const ny = dy / d;
      const pen = r - d;
      x += nx * pen;
      y += ny * pen;
      const vn = vx * nx + vy * ny;
      if (vn < 0) {
        vx -= 1.2 * vn * nx;
        vy -= 1.2 * vn * ny;
      }
    }
  }

  s.x = x; s.y = y; s.vx = vx; s.vy = vy; s.angle = angle;
}

function minSegPointDistSq(rx0, ry0, drx, dry) {
  const len2 = drx * drx + dry * dry;
  let s = 0;
  if (len2 > 1e-9) {
    s = -(rx0 * drx + ry0 * dry) / len2;
    if (s < 0) s = 0;
    else if (s > 1) s = 1;
  }
  const px = rx0 + s * drx;
  const py = ry0 + s * dry;
  return px * px + py * py;
}

function ai(state) {
  const { frame, round, arena, env, you, tanks, bullets } = state;
  if (!you || !you.alive) {
    return { up: false, down: false, left: false, right: false, fire: false };
  }

  // Round reset
  if (round !== mem.round) {
    mem.round = round;
    mem.grid = buildNavGrid(arena, env);
    mem.enemyHist = {};
    mem.lastFireFrame = -100;
    mem.path = [];
    mem.pathFrame = -100;
    mem.pathGoalKey = "";
    mem.shotCache = { frame: -100, angle: you.angle, score: -1, hitTime: 999, direct: false, targetId: null };
    mem.stuck = { frame, x: you.x, y: you.y, until: -1, move: 1, turn: 0 };
    mem.lastMoveIdx = 4;
  }

  const walls = arena.walls;
  const enemies = [];

  // Track enemy velocities
  for (let i = 0; i < tanks.length; i++) {
    const t = tanks[i];
    if (t.isYou || !t.alive) {
      if (!t.isYou && mem.enemyHist[t.id]) {
        mem.enemyHist[t.id].vx = 0;
        mem.enemyHist[t.id].vy = 0;
      }
      continue;
    }
    const prev = mem.enemyHist[t.id];
    let evx = 0, evy = 0;
    if (prev && frame > prev.frame && frame - prev.frame <= 16) {
      const dt = frame - prev.frame;
      const ivx = (t.x - prev.x) / dt;
      const ivy = (t.y - prev.y) / dt;
      evx = 0.65 * ivx + 0.35 * prev.vx;
      evy = 0.65 * ivy + 0.35 * prev.vy;
      const espd = Math.hypot(evx, evy);
      if (espd > env.vmax) {
        const k = env.vmax / espd;
        evx *= k; evy *= k;
      }
    }
    mem.enemyHist[t.id] = { x: t.x, y: t.y, frame, vx: evx, vy: evy };
    enemies.push({ id: t.id, x: t.x, y: t.y, angle: t.angle, vx: evx, vy: evy });
  }

  // Stuck detection (~60 physical frames)
  let isUnstuck = frame < mem.stuck.until;
  if (!isUnstuck && frame - mem.stuck.frame >= 60) {
    const netDisp = Math.hypot(you.x - mem.stuck.x, you.y - mem.stuck.y);
    if (netDisp < 14) {
      mem.stuck.until = frame + 20;
      mem.stuck.move = (Math.random() < 0.45) ? -1 : 1;
      mem.stuck.turn = (Math.random() < 0.5) ? -1 : 1;
      mem.pathFrame = -100;
      isUnstuck = true;
    }
    mem.stuck.frame = frame;
    mem.stuck.x = you.x;
    mem.stuck.y = you.y;
  }

  // Select primary target
  let primaryTarget = null;
  let bestTargetScore = -1e9;
  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    const dist = Math.hypot(e.x - you.x, e.y - you.y);
    const los = hasLOS(you.x, you.y, e.x, e.y, 4, walls);
    const score = (los ? 180 : 0) - dist;
    if (score > bestTargetScore) {
      bestTargetScore = score;
      primaryTarget = e;
    }
  }

  // Pathfinding (every 16 frames or goal cell change)
  let waypoint = primaryTarget ? { x: primaryTarget.x, y: primaryTarget.y } : { x: arena.width * 0.5, y: arena.height * 0.5 };
  if (primaryTarget) {
    const pad = env.tankR + 1.5;
    const goalIdx = findNearestCell(primaryTarget.x, primaryTarget.y, mem.grid, walls, pad);
    const goalKey = String(goalIdx);
    if (frame - mem.pathFrame >= 16 || mem.pathGoalKey !== goalKey || mem.path.length === 0) {
      const startIdx = findNearestCell(you.x, you.y, mem.grid, walls, pad);
      mem.path = bfsPath(startIdx, goalIdx, mem.grid);
      mem.pathFrame = frame;
      mem.pathGoalKey = goalKey;
    }

    // String pulling: skip intermediate waypoints if visible
    if (hasLOS(you.x, you.y, primaryTarget.x, primaryTarget.y, pad, walls)) {
      waypoint = { x: primaryTarget.x, y: primaryTarget.y };
    } else if (mem.path.length > 0) {
      let chosen = mem.path[0];
      for (let i = mem.path.length - 1; i >= 0; i--) {
        if (hasLOS(you.x, you.y, mem.path[i].x, mem.path[i].y, pad, walls)) {
          chosen = mem.path[i];
          break;
        }
      }
      waypoint = chosen;
    }
  }

  // Predict active bullets (event-driven raycast)
  const bulletHorizon = 56;
  const bulletTraces = [];
  for (let i = 0; i < bullets.length; i++) {
    const b = bullets[i];
    const dist = Math.hypot(b.x - you.x, b.y - you.y);
    if (dist > 340) continue;
    // If own bullet very close and moving away, likely in selfSafe window
    if (b.owner === you.id && dist < 24) {
      const dot = (b.x - you.x) * b.vx + (b.y - you.y) * b.vy;
      if (dot > 0) continue;
    }
    const segs = traceBullet(b.x, b.y, b.vx, b.vy, bulletHorizon, walls, arena.width, arena.height, 4);
    bulletTraces.push(segs);
  }

  // Aiming & Firing calculation
  let wantFire = false;
  let aimAngle = null;
  let directAim = false;
  const canFire = (you.bullets < env.bmax) && (frame - mem.lastFireFrame >= env.fcool);

  // 1. Check direct line-of-sight shot first (fast & accurate)
  let bestDirectScore = -1e9;
  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    const dist = Math.hypot(e.x - you.x, e.y - you.y);
    if (dist > 480) continue;
    let tFlight = dist / env.bspd;
    let px = e.x + e.vx * tFlight;
    let py = e.y + e.vy * tFlight;
    tFlight = Math.hypot(px - you.x, py - you.y) / env.bspd;
    px = e.x + e.vx * tFlight;
    py = e.y + e.vy * tFlight;

    if (px < 10 || px > arena.width - 10 || py < 10 || py > arena.height - 10) continue;
    if (hasLOS(you.x, you.y, px, py, 3, walls)) {
      const ang = Math.atan2(py - you.y, px - you.x);
      const diff = Math.abs(normAngle(ang - you.angle));
      const score = 1000 - dist - diff * 120;
      if (score > bestDirectScore) {
        bestDirectScore = score;
        aimAngle = ang;
        directAim = true;
      }
    }
  }

  // 2. Bounce shot search (cached every 12 frames if no direct shot)
  if (!directAim && enemies.length > 0) {
    if (frame - mem.shotCache.frame >= 12) {
      let bestBounceScore = -1e9;
      let bestBounceAng = you.angle;
      let bestBounceTime = 999;
      let bestTargetId = null;

      const evalShotAngle = (ang) => {
        const bvx = Math.cos(ang) * env.bspd + you.vx * 0.35;
        const bvy = Math.sin(ang) * env.bspd + you.vy * 0.35;
        const segs = traceBullet(you.x, you.y, bvx, bvy, 130, walls, arena.width, arena.height, 3);

        // Self-hit check after selfSafe
        for (let s = 0; s < segs.length; s++) {
          const seg = segs[s];
          if (seg.t2 < env.selfSafe) continue;
          const tStart = Math.max(seg.t1, env.selfSafe);
          const frac1 = (tStart - seg.t1) / Math.max(1e-6, seg.t2 - seg.t1);
          const sx1 = seg.x1 + (seg.x2 - seg.x1) * frac1;
          const sy1 = seg.y1 + (seg.y2 - seg.y1) * frac1;
          const d2 = minSegPointDistSq(sx1 - you.x, sy1 - you.y, seg.x2 - sx1, seg.y2 - sy1);
          if (d2 < 289) return { score: -1e9, time: 999, id: null }; // < 17px self-danger
        }

        let topScore = -1e9;
        let topTime = 999;
        let topId = null;

        for (let i = 0; i < enemies.length; i++) {
          const e = enemies[i];
          for (let s = 0; s < segs.length; s++) {
            const seg = segs[s];
            const midT = (seg.t1 + seg.t2) * 0.5;
            const ex = e.x + e.vx * midT;
            const ey = e.y + e.vy * midT;
            const d2 = minSegPointDistSq(seg.x1 - ex, seg.y1 - ey, seg.x2 - seg.x1, seg.y2 - seg.y1);
            if (d2 < 169) { // < 13px hit
              const angDiff = Math.abs(normAngle(ang - you.angle));
              const sc = 600 - seg.t1 * 2.5 - Math.sqrt(d2) * 10 - angDiff * 60;
              if (sc > topScore) {
                topScore = sc;
                topTime = seg.t1;
                topId = e.id;
              }
              break;
            }
          }
        }
        return { score: topScore, time: topTime, id: topId };
      };

      const N = 28;
      const step = 6.283185307179586 / N;
      for (let k = 0; k < N; k++) {
        const ang = -Math.PI + k * step;
        const res = evalShotAngle(ang);
        if (res.score > bestBounceScore) {
          bestBounceScore = res.score;
          bestBounceAng = ang;
          bestBounceTime = res.time;
          bestTargetId = res.id;
        }
      }

      // Local refinement around best coarse angle
      if (bestBounceScore > 0) {
        const center = bestBounceAng;
        for (let r = -2; r <= 2; r++) {
          if (r === 0) continue;
          const ang = normAngle(center + r * (step * 0.35));
          const res = evalShotAngle(ang);
          if (res.score > bestBounceScore) {
            bestBounceScore = res.score;
            bestBounceAng = ang;
            bestBounceTime = res.time;
            bestTargetId = res.id;
          }
        }
      }

      mem.shotCache = {
        frame,
        angle: bestBounceAng,
        score: bestBounceScore,
        hitTime: bestBounceTime,
        direct: false,
        targetId: bestTargetId
      };
    }

    if (mem.shotCache.score > 120) {
      aimAngle = mem.shotCache.angle;
    }
  }

  // Evaluate 9 candidate movement actions over 24 frames (keep action for 12 frames, coast 12 frames)
  const actions = [
    [1, -1], [1, 0], [1, 1],
    [0, -1], [0, 0], [0, 1],
    [-1, -1], [-1, 0], [-1, 1]
  ];

  const wpAngle = Math.atan2(waypoint.y - you.y, waypoint.x - you.x);
  const wpDist = Math.hypot(waypoint.x - you.x, waypoint.y - you.y);

  let bestActIdx = 4;
  let bestActScore = -1e9;
  let minDangerDistOverall = 999;

  for (let aIdx = 0; aIdx < 9; aIdx++) {
    const moveDir = actions[aIdx][0];
    const turnDir = actions[aIdx][1];
    const sim = { x: you.x, y: you.y, vx: you.vx, vy: you.vy, angle: you.angle };

    let dangerPenalty = 0;
    let actMinBulletDist = 999;
    const simFrames = 24;

    for (let f = 0; f < simFrames; f++) {
      const m = f < 12 ? moveDir : 0;
      const t = f < 12 ? turnDir : 0;
      const px = sim.x, py = sim.y;
      stepTankPhysics(sim, m, t, env, arena);
      const tvx = sim.x - px, tvy = sim.y - py;

      for (let b = 0; b < bulletTraces.length; b++) {
        const segs = bulletTraces[b];
        for (let s = 0; s < segs.length; s++) {
          const seg = segs[s];
          if (f + 1 < seg.t1 || f > seg.t2) continue;
          const segDur = Math.max(1e-6, seg.t2 - seg.t1);
          const bx0 = seg.x1 + seg.vx * (f - seg.t1);
          const by0 = seg.y1 + seg.vy * (f - seg.t1);
          const dbx = seg.vx;
          const dby = seg.vy;
          // Clamp approx inside segment
          const d2 = minSegPointDistSq(px - bx0, py - by0, tvx - dbx, tvy - dby);
          if (d2 < 784) { // < 28px
            const d = Math.sqrt(d2);
            if (d < actMinBulletDist) actMinBulletDist = d;
            const timeWeight = (simFrames - f) / simFrames;
            if (d < 13.5) {
              dangerPenalty += (1800 + (13.5 - d) * 400) * (0.5 + timeWeight);
            } else {
              dangerPenalty += (28 - d) * 28 * (0.4 + timeWeight);
            }
          }
          if (segDur > 0 && f > seg.t2) break;
        }
      }
    }

    if (actMinBulletDist < minDangerDistOverall) {
      minDangerDistOverall = actMinBulletDist;
    }

    // Tactical score
    let tacScore = 0;
    const newWpDist = Math.hypot(waypoint.x - sim.x, waypoint.y - sim.y);
    const progress = wpDist - newWpDist;

    if (isUnstuck) {
      tacScore += (moveDir === mem.stuck.move ? 60 : 0) + (turnDir === mem.stuck.turn ? 40 : 0);
      tacScore += Math.hypot(sim.x - you.x, sim.y - you.y) * 2.5;
    } else {
      // Keep healthy distance in combat, advance if far
      if (primaryTarget && wpDist < 120 && hasLOS(you.x, you.y, primaryTarget.x, primaryTarget.y, 4, walls)) {
        tacScore -= Math.abs(newWpDist - 110) * 0.4;
      } else {
        tacScore += progress * 3.0;
      }

      // Align with aimAngle if safe and angle is close, else align with waypoint
      const targetHeading = (aimAngle !== null && (directAim || Math.abs(normAngle(aimAngle - sim.angle)) < 0.7))
        ? aimAngle
        : wpAngle;
      const angErr = Math.abs(normAngle(targetHeading - sim.angle));
      tacScore -= angErr * 28;
      // Deadzone preference for turn=0 when already aligned
      if (angErr < 0.13 && turnDir === 0) tacScore += 8;
    }

    // Hysteresis / switching penalty to prevent oscillation
    const prevMove = actions[mem.lastMoveIdx][0];
    const prevTurn = actions[mem.lastMoveIdx][1];
    if (moveDir !== prevMove) tacScore -= 6;
    if (turnDir !== prevTurn) tacScore -= 4;
    if (moveDir === -1) tacScore -= 3; // slight preference for forward over reverse when equal

    const total = tacScore - dangerPenalty;
    if (total > bestActScore) {
      bestActScore = total;
      bestActIdx = aIdx;
    }
  }

  mem.lastMoveIdx = bestActIdx;
  const chosenMove = actions[bestActIdx][0];
  const chosenTurn = actions[bestActIdx][1];

  // Fire decision
  if (canFire && aimAngle !== null) {
    const err = Math.abs(normAngle(aimAngle - you.angle));
    const targetDist = primaryTarget ? Math.hypot(primaryTarget.x - you.x, primaryTarget.y - you.y) : 250;
    const tol = directAim ? Math.max(0.145, Math.atan2(10, Math.max(40, targetDist))) : 0.145;

    // Ammo conservation: save last 1-2 bullets for direct/close shots
    let ammoOk = true;
    if (!directAim) {
      if (you.bullets >= env.bmax - 1) ammoOk = false;
      else if (you.bullets >= env.bmax - 2 && mem.shotCache.hitTime > 85) ammoOk = false;
    }

    if (err <= tol && ammoOk) {
      // Quick self-safety check for direct shot near wall
      const bvx = Math.cos(you.angle) * env.bspd + you.vx * 0.35;
      const bvy = Math.sin(you.angle) * env.bspd + you.vy * 0.35;
      const hit = raycastWalls(you.x, you.y, bvx, bvy, 16, walls, 2.5, arena.width, arena.height);
      if (hit.t > 5) { // not firing point-blank perpendicular into a wall
        wantFire = true;
        mem.lastFireFrame = frame;
      }
    }
  }

  return {
    up: chosenMove === 1,
    down: chosenMove === -1,
    left: chosenTurn === -1,
    right: chosenTurn === 1,
    fire: wantFire
  };
}
