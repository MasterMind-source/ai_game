let MEM = {
  round: -1,
  grid: null,
  walls: null,
  enemyHist: {},
  posHist: [],
  stuckFrames: 0,
  unstuckDir: 1,
  lastFireFrame: -999,
  lastWeaponType: null,
  lastWeaponArmed: false,
  lastMoveIdx: 0,
  bfsCache: null,
  bfsCell: -1,
  bfsFrame: -999
};

function ai(state) {
  try {
    return runAI(state);
  } catch (e) {
    return { up: false, down: false, left: false, right: false, fire: false };
  }
}

function normAngle(a) {
  while (a > Math.PI) a -= Math.PI * 2;
  while (a < -Math.PI) a += Math.PI * 2;
  return a;
}

function clamp(v, lo, hi) {
  return v < lo ? lo : v > hi ? hi : v;
}

function dist2(x1, y1, x2, y2) {
  const dx = x1 - x2, dy = y1 - y2;
  return dx * dx + dy * dy;
}

function distPointSegSq(px, py, x1, y1, x2, y2) {
  const vx = x2 - x1, vy = y2 - y1;
  const wx = px - x1, wy = py - y1;
  const c1 = vx * wx + vy * wy;
  if (c1 <= 0) return wx * wx + wy * wy;
  const c2 = vx * vx + vy * vy;
  if (c2 <= c1) {
    const dx = px - x2, dy = py - y2;
    return dx * dx + dy * dy;
  }
  const b = c1 / c2;
  const bx = x1 + b * vx, by = y1 + b * vy;
  const dx = px - bx, dy = py - by;
  return dx * dx + dy * dy;
}

function segIntersectsRect(x1, y1, x2, y2, rx1, ry1, rx2, ry2) {
  let t0 = 0, t1 = 1;
  const dx = x2 - x1, dy = y2 - y1;
  const p = [-dx, dx, -dy, dy];
  const q = [x1 - rx1, rx2 - x1, y1 - ry1, ry2 - y1];
  for (let i = 0; i < 4; i++) {
    if (p[i] === 0) {
      if (q[i] < 0) return false;
    } else {
      const t = q[i] / p[i];
      if (p[i] < 0) {
        if (t > t1) return false;
        if (t > t0) t0 = t;
      } else {
        if (t < t0) return false;
        if (t < t1) t1 = t;
      }
    }
  }
  return t0 <= t1;
}

function buildSpatialGrid(arena, env) {
  const W = arena.width, H = arena.height;
  const cell = env.cell || 80;
  const cols = Math.max(1, Math.round(W / cell));
  const rows = Math.max(1, Math.round(H / cell));
  const walls = arena.walls.map(w => ({
    x: w.x, y: w.y, w: w.w, h: w.h,
    x2: w.x + w.w, y2: w.y + w.h
  }));

  const bCell = 40;
  const bCols = Math.ceil(W / bCell);
  const bRows = Math.ceil(H / bCell);
  const buckets = new Array(bCols * bRows);
  for (let i = 0; i < buckets.length; i++) buckets[i] = [];

  for (let wi = 0; wi < walls.length; wi++) {
    const w = walls[wi];
    const c0 = clamp(Math.floor((w.x - 16) / bCell), 0, bCols - 1);
    const c1 = clamp(Math.floor((w.x2 + 16) / bCell), 0, bCols - 1);
    const r0 = clamp(Math.floor((w.y - 16) / bCell), 0, bRows - 1);
    const r1 = clamp(Math.floor((w.y2 + 16) / bCell), 0, bRows - 1);
    for (let r = r0; r <= r1; r++) {
      for (let c = c0; c <= c1; c++) {
        buckets[r * bCols + c].push(w);
      }
    }
  }

  const tankR = env.tankR || 9;
  const clearMargin = tankR + 2.5;
  const adj = new Array(cols * rows);
  for (let i = 0; i < adj.length; i++) adj[i] = [];

  function hasClearLine(x1, y1, x2, y2, margin) {
    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      if (segIntersectsRect(x1, y1, x2, y2, w.x - margin, w.y - margin, w.x2 + margin, w.y2 + margin)) {
        return false;
      }
    }
    return true;
  }

  const dirs = [[1, 0], [-1, 0], [0, 1], [0, -1], [1, 1], [1, -1], [-1, 1], [-1, -1]];
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const idx = r * cols + c;
      const cx = (c + 0.5) * cell;
      const cy = (r + 0.5) * cell;
      for (let d = 0; d < dirs.length; d++) {
        const nc = c + dirs[d][0], nr = r + dirs[d][1];
        if (nc < 0 || nc >= cols || nr < 0 || nr >= rows) continue;
        if (Math.abs(dirs[d][0]) + Math.abs(dirs[d][1]) === 2) {
          const cx1 = (nc + 0.5) * cell, cy1 = (r + 0.5) * cell;
          const cx2 = (c + 0.5) * cell, cy2 = (nr + 0.5) * cell;
          if (!hasClearLine(cx, cy, cx1, cy1, clearMargin) || !hasClearLine(cx, cy, cx2, cy2, clearMargin)) continue;
        }
        const nx = (nc + 0.5) * cell, ny = (nr + 0.5) * cell;
        if (hasClearLine(cx, cy, nx, ny, clearMargin)) {
          const cost = (dirs[d][0] !== 0 && dirs[d][1] !== 0) ? 1.4142 : 1.0;
          adj[idx].push({ to: nr * cols + nc, cost });
        }
      }
    }
  }

  // Degree of openness per cell (avoid dead ends)
  const openness = new Float32Array(cols * rows);
  for (let i = 0; i < adj.length; i++) {
    let ortho = 0;
    for (const e of adj[i]) if (e.cost < 1.2) ortho++;
    openness[i] = ortho;
  }

  return { W, H, cell, cols, rows, walls, bCell, bCols, bRows, buckets, adj, openness, hasClearLine };
}

function getWallsAt(grid, x, y) {
  const c = clamp(Math.floor(x / grid.bCell), 0, grid.bCols - 1);
  const r = clamp(Math.floor(y / grid.bCell), 0, grid.bRows - 1);
  return grid.buckets[r * grid.bCols + c];
}

function stepTankPhysics(grid, env, x, y, vx, vy, angle, act, otherTanks) {
  const turn = env.turn || 0.055;
  const acc = env.acc || 0.22;
  const fric = env.fric || 0.9;
  const vmax = env.vmax || 2.4;
  const R = env.tankR || 9;

  if (act.left) angle -= turn;
  if (act.right) angle += turn;
  angle = normAngle(angle);

  let thrust = 0;
  if (act.up) thrust += acc;
  if (act.down) thrust -= acc;

  if (thrust !== 0) {
    vx += Math.cos(angle) * thrust;
    vy += Math.sin(angle) * thrust;
  }
  vx *= fric;
  vy *= fric;
  const spd = Math.hypot(vx, vy);
  if (spd > vmax) {
    vx = (vx / spd) * vmax;
    vy = (vy / spd) * vmax;
  }

  x += vx;
  y += vy;

  // Tank-tank push
  if (otherTanks) {
    const minDist = R * 2;
    const minDist2 = minDist * minDist;
    for (let i = 0; i < otherTanks.length; i++) {
      const ot = otherTanks[i];
      const dx = x - ot.x, dy = y - ot.y;
      const d2 = dx * dx + dy * dy;
      if (d2 < minDist2 && d2 > 1e-6) {
        const d = Math.sqrt(d2);
        const push = (minDist - d) * 0.5;
        x += (dx / d) * push;
        y += (dy / d) * push;
      }
    }
  }

  // Wall Circle vs AABB collision
  const nearWalls = getWallsAt(grid, x, y);
  let hitWall = false;
  for (let i = 0; i < nearWalls.length; i++) {
    const w = nearWalls[i];
    const cx = clamp(x, w.x, w.x2);
    const cy = clamp(y, w.y, w.y2);
    let dx = x - cx, dy = y - cy;
    const d2 = dx * dx + dy * dy;
    if (d2 < R * R) {
      hitWall = true;
      if (d2 > 1e-8) {
        const d = Math.sqrt(d2);
        const nx = dx / d, ny = dy / d;
        x = cx + nx * R;
        y = cy + ny * R;
        const vn = vx * nx + vy * ny;
        if (vn < 0) {
          vx -= 1.2 * vn * nx;
          vy -= 1.2 * vn * ny;
        }
      } else {
        const dl = x - w.x, dr = w.x2 - x, dt = y - w.y, db = w.y2 - y;
        const m = Math.min(dl, dr, dt, db);
        if (m === dl) { x = w.x - R; if (vx > 0) vx *= -0.2; }
        else if (m === dr) { x = w.x2 + R; if (vx < 0) vx *= -0.2; }
        else if (m === dt) { y = w.y - R; if (vy > 0) vy *= -0.2; }
        else { y = w.y2 + R; if (vy < 0) vy *= -0.2; }
      }
    }
  }

  x = clamp(x, R, grid.W - R);
  y = clamp(y, R, grid.H - R);
  return { x, y, vx, vy, angle, hitWall };
}

function stepBulletSubsteps(grid, x, y, vx, vy, br, substeps) {
  const dt = 1 / substeps;
  let bounced = false;
  for (let s = 0; s < substeps; s++) {
    const px = x, py = y;
    x += vx * dt;
    y += vy * dt;
    const nearWalls = getWallsAt(grid, x, y);
    for (let i = 0; i < nearWalls.length; i++) {
      const w = nearWalls[i];
      const cx = clamp(x, w.x, w.x2);
      const cy = clamp(y, w.y, w.y2);
      const dx = x - cx, dy = y - cy;
      const d2 = dx * dx + dy * dy;
      if (d2 < br * br) {
        bounced = true;
        if (d2 > 1e-8) {
          const d = Math.sqrt(d2);
          let nx = dx / d, ny = dy / d;
          // Prefer axis-aligned normal if clearly hitting flat face
          if (cx > w.x && cx < w.x2) { nx = 0; ny = dy >= 0 ? 1 : -1; }
          else if (cy > w.y && cy < w.y2) { ny = 0; nx = dx >= 0 ? 1 : -1; }
          x = cx + nx * (br + 0.05);
          y = cy + ny * (br + 0.05);
          const vn = vx * nx + vy * ny;
          if (vn < 0) {
            vx -= 2 * vn * nx;
            vy -= 2 * vn * ny;
          }
        } else {
          if (px <= w.x || px >= w.x2) vx = -vx;
          else vy = -vy;
          x = px + vx * dt;
          y = py + vy * dt;
        }
      }
    }
    if (x < br) { x = br; vx = Math.abs(vx); bounced = true; }
    else if (x > grid.W - br) { x = grid.W - br; vx = -Math.abs(vx); bounced = true; }
    if (y < br) { y = br; vy = Math.abs(vy); bounced = true; }
    else if (y > grid.H - br) { y = grid.H - br; vy = -Math.abs(vy); bounced = true; }
  }
  return { x, y, vx, vy, bounced };
}

function runDijkstraFrom(grid, srcIdx) {
  const N = grid.cols * grid.rows;
  const dist = new Float32Array(N).fill(1e9);
  const prev = new Int32Array(N).fill(-1);
  const visited = new Uint8Array(N);
  dist[srcIdx] = 0;

  for (let iter = 0; iter < N; iter++) {
    let u = -1, best = 1e9;
    for (let i = 0; i < N; i++) {
      if (!visited[i] && dist[i] < best) {
        best = dist[i];
        u = i;
      }
    }
    if (u === -1) break;
    visited[u] = 1;
    const edges = grid.adj[u];
    for (let i = 0; i < edges.length; i++) {
      const e = edges[i];
      const nd = best + e.cost;
      if (nd < dist[e.to]) {
        dist[e.to] = nd;
        prev[e.to] = u;
      }
    }
  }
  return { dist, prev };
}

function runBFS4DirSteps(grid, srcIdx) {
  const N = grid.cols * grid.rows;
  const dist = new Int16Array(N).fill(9999);
  const q = new Int32Array(N);
  let head = 0, tail = 0;
  dist[srcIdx] = 0;
  q[tail++] = srcIdx;
  while (head < tail) {
    const u = q[head++];
    const d = dist[u] + 1;
    const edges = grid.adj[u];
    for (let i = 0; i < edges.length; i++) {
      const e = edges[i];
      if (e.cost > 1.2) continue; // 4-dir maze steps for homing logic
      if (d < dist[e.to]) {
        dist[e.to] = d;
        q[tail++] = e.to;
      }
    }
  }
  return dist;
}

function posToCell(grid, x, y) {
  const c = clamp(Math.floor(x / grid.cell), 0, grid.cols - 1);
  const r = clamp(Math.floor(y / grid.cell), 0, grid.rows - 1);
  return r * grid.cols + c;
}

function cellToPos(grid, idx) {
  const c = idx % grid.cols;
  const r = Math.floor(idx / grid.cols);
  return { x: (c + 0.5) * grid.cell, y: (r + 0.5) * grid.cell };
}

function getWaypointTo(grid, bfs, myX, myY, targetX, targetY, tankR) {
  const srcIdx = posToCell(grid, myX, myY);
  const dstIdx = posToCell(grid, targetX, targetY);
  const margin = tankR + 2.0;

  if (grid.hasClearLine(myX, myY, targetX, targetY, margin)) {
    return { x: targetX, y: targetY, direct: true };
  }
  if (srcIdx === dstIdx || bfs.dist[dstIdx] >= 1e8) {
    return { x: targetX, y: targetY, direct: false };
  }

  const path = [];
  let cur = dstIdx;
  while (cur !== -1 && cur !== srcIdx) {
    path.push(cur);
    cur = bfs.prev[cur];
  }
  path.reverse();

  // Line-of-sight smoothing: pick farthest reachable node in path
  let bestPt = cellToPos(grid, path[0]);
  for (let i = path.length - 1; i >= 0; i--) {
    const pt = cellToPos(grid, path[i]);
    if (grid.hasClearLine(myX, myY, pt.x, pt.y, margin)) {
      bestPt = pt;
      break;
    }
  }
  return { x: bestPt.x, y: bestPt.y, direct: false };
}

function getMuzzlePos(grid, x, y, angle, bulletR) {
  const barrelLen = 12;
  let mx = x + Math.cos(angle) * barrelLen;
  let my = y + Math.sin(angle) * barrelLen;
  // Retract muzzle if inside or crossing wall
  const margin = bulletR + 0.5;
  if (!grid.hasClearLine(x, y, mx, my, margin)) {
    for (let d = 9; d >= 0; d -= 3) {
      const tx = x + Math.cos(angle) * d;
      const ty = y + Math.sin(angle) * d;
      if (grid.hasClearLine(x, y, tx, ty, margin)) {
        return { x: tx, y: ty };
      }
    }
    return { x, y };
  }
  return { x: mx, y: my };
}

function simulateLaser(grid, env, you, enemies, fireAngle) {
  const pu = env.powerups || {};
  const maxBounces = pu.laserMaxBounces ?? 4;
  const maxRange = pu.laserMaxRange ?? 900;
  const hitDist = pu.laserHitDist ?? 11;
  const hitDist2 = hitDist * hitDist;

  let curX = you.x + Math.cos(fireAngle) * 10;
  let curY = you.y + Math.sin(fireAngle) * 10;
  if (!grid.hasClearLine(you.x, you.y, curX, curY, 1.0)) {
    curX = you.x;
    curY = you.y;
  }
  let dx = Math.cos(fireAngle);
  let dy = Math.sin(fireAngle);
  let remRange = maxRange;

  for (let seg = 0; seg <= maxBounces && remRange > 0.5; seg++) {
    // Raycast against all walls to find closest intersection
    let bestT = remRange;
    let hitNx = 0, hitNy = 0;
    let bouncedWall = false;

    for (let i = 0; i < grid.walls.length; i++) {
      const w = grid.walls[i];
      let tmin = 0, tmax = bestT;
      let nx = 0, ny = 0;

      if (Math.abs(dx) < 1e-9) {
        if (curX < w.x || curX > w.x2) continue;
      } else {
        const inv = 1 / dx;
        let t1 = (w.x - curX) * inv, t2 = (w.x2 - curX) * inv;
        let sgn = -1;
        if (t1 > t2) { const tmp = t1; t1 = t2; t2 = tmp; sgn = 1; }
        if (t1 > tmin) { tmin = t1; nx = sgn; ny = 0; }
        if (t2 < tmax) tmax = t2;
        if (tmin > tmax) continue;
      }

      if (Math.abs(dy) < 1e-9) {
        if (curY < w.y || curY > w.y2) continue;
      } else {
        const inv = 1 / dy;
        let t1 = (w.y - curY) * inv, t2 = (w.y2 - curY) * inv;
        let sgn = -1;
        if (t1 > t2) { const tmp = t1; t1 = t2; t2 = tmp; sgn = 1; }
        if (t1 > tmin) { tmin = t1; nx = 0; ny = sgn; }
        if (t2 < tmax) tmax = t2;
        if (tmin > tmax) continue;
      }

      if (tmin > 1e-4 && tmin < bestT) {
        bestT = tmin;
        hitNx = nx;
        hitNy = ny;
        bouncedWall = true;
      }
    }

    const endX = curX + dx * bestT;
    const endY = curY + dy * bestT;

    // Check tank hits along segment [cur, end]
    let earliestTankT = bestT + 1;
    let hitSelf = false;
    let hitEnemy = null;

    if (seg >= 1) {
      // Self can be hit on bounce >= 1! Use wider safety margin (14px) to avoid suicide
      const selfSafeD2 = (hitDist + 3.5) * (hitDist + 3.5);
      const d2Self = distPointSegSq(you.x, you.y, curX, curY, endX, endY);
      if (d2Self <= selfSafeD2) {
        const projT = clamp((you.x - curX) * dx + (you.y - curY) * dy, 0, bestT);
        earliestTankT = projT;
        hitSelf = true;
      }
    }

    for (let i = 0; i < enemies.length; i++) {
      const e = enemies[i];
      // Use slightly tighter hit radius (hitDist - 1.5) to guarantee hit despite slight movement
      const effHit2 = (hitDist - 1.5) * (hitDist - 1.5);
      const d2E = distPointSegSq(e.x, e.y, curX, curY, endX, endY);
      if (d2E <= effHit2) {
        const projT = clamp((e.x - curX) * dx + (e.y - curY) * dy, 0, bestT);
        if (projT < earliestTankT - 0.5) {
          earliestTankT = projT;
          hitSelf = false;
          hitEnemy = e;
        } else if (Math.abs(projT - earliestTankT) <= 0.5 && hitSelf) {
          // Simultaneous hit with self = bad unless we have shield
          if (you.shield <= 0) hitEnemy = null;
        }
      }
    }

    if (hitSelf && you.shield <= 0) return { hitEnemy: null, selfHit: true };
    if (hitEnemy) return { hitEnemy, selfHit: false, seg };

    // Also verify if actual hitDist (11px) could graze self even if enemy wasn't hit
    if (seg >= 1 && distPointSegSq(you.x, you.y, curX, curY, endX, endY) <= hitDist2 + 12) {
      if (you.shield <= 0) return { hitEnemy: null, selfHit: true };
    }

    if (!bouncedWall) break;
    remRange -= bestT;
    curX = endX + hitNx * 0.1;
    curY = endY + hitNy * 0.1;
    if (hitNx !== 0) dx = -dx;
    if (hitNy !== 0) dy = -dy;
  }

  return { hitEnemy: null, selfHit: false };
}

function predictBulletTrajectories(grid, env, bullets, tanks, you, horizon) {
  const tankR = env.tankR || 9;
  const pu = env.powerups || {};
  const homingArm = pu.homingArmAge ?? 36;
  const homingTurn = pu.homingTurn ?? 0.085;
  const fragMinAge = pu.fragDetonateMinAge ?? 8;
  const shrapSpd = pu.shrapnelSpeed ?? 4.6;
  const shrapR = pu.shrapnelR ?? 2.5;

  const trajs = [];
  const aliveTanks = tanks.filter(t => t.alive);

  for (let bi = 0; bi < bullets.length; bi++) {
    const b = bullets[bi];
    const maxF = Math.min(horizon, Math.max(0, b.life - b.age));
    if (maxF <= 0) continue;

    const br = b.r || 3;
    const hitR = tankR + br;
    let selfSafeUntil = 0;
    if (b.owner === you.id) {
      if (b.kind === 'normal' || b.kind === 'frag') selfSafeUntil = Math.max(0, (env.selfSafe || 20) - b.age);
      else if (b.kind === 'shotgun') selfSafeUntil = Math.max(0, (pu.shotgunSelfSafe ?? 16) - b.age);
      else if (b.kind === 'homing') selfSafeUntil = Math.max(0, homingArm - b.age);
      else if (b.kind === 'shrapnel') selfSafeUntil = 0;
    }

    const pts = new Float32Array((maxF + 1) * 2);
    let x = b.x, y = b.y, vx = b.vx, vy = b.vy;
    pts[0] = x; pts[1] = y;
    const spd = Math.hypot(vx, vy) || 3.4;
    const isHoming = b.kind === 'homing';
    const substeps = isHoming ? 1 : 2;

    let lockedTarget = null;
    if (isHoming && b.targetId) {
      lockedTarget = aliveTanks.find(t => t.id === b.targetId) || null;
    }

    for (let f = 1; f <= maxF; f++) {
      const curAge = b.age + f;
      if (isHoming && curAge >= homingArm) {
        if (!lockedTarget || (f % 8 === 1)) {
          // Approximate nearest tank for homing guidance
          let bestD2 = 1e12;
          for (let ti = 0; ti < aliveTanks.length; ti++) {
            const t = aliveTanks[ti];
            const d2 = dist2(x, y, t.x, t.y);
            if (d2 < bestD2) { bestD2 = d2; lockedTarget = t; }
          }
        }
        if (lockedTarget) {
          const desired = Math.atan2(lockedTarget.y - y, lockedTarget.x - x);
          const curAng = Math.atan2(vy, vx);
          const diff = clamp(normAngle(desired - curAng), -homingTurn, homingTurn);
          const na = curAng + diff;
          vx = Math.cos(na) * spd;
          vy = Math.sin(na) * spd;
        }
      }

      const st = stepBulletSubsteps(grid, x, y, vx, vy, br === 3 ? 2.5 : br, substeps);
      x = st.x; y = st.y; vx = st.vx; vy = st.vy;
      pts[f * 2] = x;
      pts[f * 2 + 1] = y;
    }

    trajs.push({
      id: b.id,
      owner: b.owner,
      kind: b.kind,
      pts,
      maxF,
      hitR,
      selfSafeUntil,
      age: b.age,
      targetId: b.targetId
    });

    // Enemy armed frag bullet can detonate at any moment once age >= fragMinAge!
    // Add virtual danger zone around enemy frag trajectory
    if (b.kind === 'frag' && b.owner !== you.id) {
      const checkF = Math.min(maxF, 28);
      for (let f = 0; f <= checkF; f += 6) {
        if (b.age + f < fragMinAge) continue;
        const fx = pts[f * 2], fy = pts[f * 2 + 1];
        if (dist2(fx, fy, you.x, you.y) < 190 * 190) {
          const baseAng = Math.atan2(b.vy, b.vx);
          for (let k = 0; k < 8; k++) {
            const sa = baseAng + k * (Math.PI / 4);
            const sMax = Math.min(horizon - f, 28);
            if (sMax <= 0) continue;
            const sPts = new Float32Array((f + sMax + 1) * 2);
            for (let z = 0; z <= f; z++) { sPts[z * 2] = fx; sPts[z * 2 + 1] = fy; }
            let sx = fx, sy = fy, svx = Math.cos(sa) * shrapSpd, svy = Math.sin(sa) * shrapSpd;
            for (let s = 1; s <= sMax; s++) {
              const sst = stepBulletSubsteps(grid, sx, sy, svx, svy, shrapR, 1);
              sx = sst.x; sy = sst.y; svx = sst.vx; svy = sst.vy;
              sPts[(f + s) * 2] = sx;
              sPts[(f + s) * 2 + 1] = sy;
            }
            trajs.push({
              id: -1,
              owner: b.owner,
              kind: 'virtual_shrapnel',
              pts: sPts,
              maxF: f + sMax,
              hitR: tankR + shrapR,
              selfSafeUntil: f,
              age: 0,
              weight: 0.35
            });
          }
          break;
        }
      }
    }
  }

  return trajs;
}

function evaluateFragDetonation(grid, env, you, enemies, fragBullet) {
  const pu = env.powerups || {};
  const shrapCount = pu.shrapnelCount ?? 8;
  const shrapSpd = pu.shrapnelSpeed ?? 4.6;
  const shrapLife = pu.shrapnelLife ?? 90;
  const shrapR = pu.shrapnelR ?? 2.5;
  const tankR = env.tankR || 9;
  const hitR2 = (tankR + shrapR - 1.0) * (tankR + shrapR - 1.0);
  const selfHitR2 = (tankR + shrapR + 5.5) * (tankR + shrapR + 5.5);

  // Remember: AI action persists up to 4 frames, detonation occurs on current frame (step 0 of decision)
  const fx = fragBullet.x, fy = fragBullet.y;
  const selfDist = Math.hypot(fx - you.x, fy - you.y);
  if (selfDist < 58 && you.shield <= 0) {
    return { shouldDetonate: false, selfDanger: true };
  }

  const baseAng = Math.atan2(fragBullet.vy, fragBullet.vx);
  const simHorizon = Math.min(shrapLife, 56);
  let enemyHits = 0;
  let minEnemyHitFrame = 999;

  // Predict our own position roughly over simHorizon
  let myPredX = you.x, myPredY = you.y;

  for (let k = 0; k < shrapCount; k++) {
    const ang = baseAng + k * (Math.PI * 2 / shrapCount);
    let sx = fx, sy = fy;
    let svx = Math.cos(ang) * shrapSpd;
    let svy = Math.sin(ang) * shrapSpd;

    for (let f = 1; f <= simHorizon; f++) {
      const st = stepBulletSubsteps(grid, sx, sy, svx, svy, shrapR, 2);
      sx = st.x; sy = st.y; svx = st.vx; svy = st.vy;

      // Self safety check across ALL frames (shrapnel kills owner from frame 0!)
      const mx = myPredX + you.vx * Math.min(f, 12) * 0.6;
      const my = myPredY + you.vy * Math.min(f, 12) * 0.6;
      if (you.shield <= 0 && (dist2(sx, sy, mx, my) < selfHitR2 || dist2(sx, sy, you.x, you.y) < selfHitR2)) {
        return { shouldDetonate: false, selfDanger: true };
      }

      if (f <= 36) {
        for (let ei = 0; ei < enemies.length; ei++) {
          const e = enemies[ei];
          const ex = e.x + e.vx * f * 0.75;
          const ey = e.y + e.vy * f * 0.75;
          if (dist2(sx, sy, ex, ey) <= hitR2) {
            enemyHits++;
            if (f < minEnemyHitFrame) minEnemyHitFrame = f;
            break;
          }
        }
      }
    }
  }

  // Also check if frag is about to expire or bounce away from a very close enemy
  let minEDistNow = 1e9, minEDistNext = 1e9;
  const nfx = fx + fragBullet.vx * 4, nfy = fy + fragBullet.vy * 4;
  for (let ei = 0; ei < enemies.length; ei++) {
    const e = enemies[ei];
    const dNow = Math.hypot(fx - e.x, fy - e.y);
    const dNext = Math.hypot(nfx - (e.x + e.vx * 4), nfy - (e.y + e.vy * 4));
    if (dNow < minEDistNow) minEDistNow = dNow;
    if (dNext < minEDistNext) minEDistNext = dNext;
  }

  if (enemyHits >= 1 && (minEnemyHitFrame <= 18 || minEDistNext > minEDistNow || fragBullet.life - fragBullet.age <= 12)) {
    return { shouldDetonate: true, selfDanger: false };
  }
  if (minEDistNow < 42 && minEDistNext > minEDistNow + 2 && selfDist > 95) {
    return { shouldDetonate: true, selfDanger: false };
  }

  return { shouldDetonate: false, selfDanger: false };
}

function evaluateShotAngle(grid, env, you, enemies, weaponType, fireAngle, existingBulletsCount) {
  const tankR = env.tankR || 9;
  const pu = env.powerups || {};

  if (weaponType === 'laser') {
    const res = simulateLaser(grid, env, you, enemies, fireAngle);
    if (res.selfHit) return { score: -9999, safe: false };
    if (res.hitEnemy) return { score: 150 - (res.seg || 0) * 5, safe: true, immediateFire: true };
    return { score: 0, safe: true };
  }

  if (weaponType === 'shotgun') {
    const spreads = pu.shotgunSpread || [-0.24, -0.12, 0, 0.12, 0.24];
    const spd = pu.shotgunSpeed ?? 4.2;
    const inherit = pu.shotgunInheritVel ?? 0.25;
    const br = pu.shotgunR ?? 2.5;
    const safeF = pu.shotgunSelfSafe ?? 16;
    const simF = 55;
    const muz = getMuzzlePos(grid, you.x, you.y, fireAngle, br);

    // Check narrow corridor / close wall ahead: avoid 5 pellets bouncing right back into face
    const aheadX = you.x + Math.cos(fireAngle) * 46;
    const aheadY = you.y + Math.sin(fireAngle) * 46;
    if (!grid.hasClearLine(you.x, you.y, aheadX, aheadY, 4) && you.shield <= 0) {
      return { score: -500, safe: false };
    }

    let enemyHits = 0;
    let closeBounceCount = 0;
    const hitR2 = (tankR + br - 0.8) * (tankR + br - 0.8);
    const selfDangerR2 = (tankR + br + 5) * (tankR + br + 5);

    for (let s = 0; s < spreads.length; s++) {
      const a = fireAngle + spreads[s];
      let x = muz.x, y = muz.y;
      let vx = Math.cos(a) * spd + you.vx * inherit;
      let vy = Math.sin(a) * spd + you.vy * inherit;
      let hitE = false;

      for (let f = 1; f <= simF; f++) {
        const st = stepBulletSubsteps(grid, x, y, vx, vy, br, 2);
        x = st.x; y = st.y; vx = st.vx; vy = st.vy;
        if (st.bounced && f < 18) closeBounceCount++;

        if (f > safeF && you.shield <= 0) {
          const mx = you.x + you.vx * Math.min(f, 15) * 0.5;
          const my = you.y + you.vy * Math.min(f, 15) * 0.5;
          if (dist2(x, y, mx, my) < selfDangerR2 || dist2(x, y, you.x, you.y) < selfDangerR2) {
            return { score: -999, safe: false };
          }
        }
        if (!hitE && f <= 42) {
          for (let ei = 0; ei < enemies.length; ei++) {
            const e = enemies[ei];
            const ex = e.x + e.vx * f * 0.8;
            const ey = e.y + e.vy * f * 0.8;
            if (dist2(x, y, ex, ey) <= hitR2) {
              enemyHits += (48 - f);
              hitE = true;
              break;
            }
          }
        }
      }
    }

    if (closeBounceCount >= 3 && you.shield <= 0) return { score: -300, safe: false };
    return { score: enemyHits, safe: true };
  }

  if (weaponType === 'homing') {
    const spd = pu.homingSpeed ?? 2.9;
    const br = pu.homingR ?? 3.5;
    const armAge = pu.homingArmAge ?? 36;
    const muz = getMuzzlePos(grid, you.x, you.y, fireAngle, br);
    let x = muz.x, y = muz.y;
    let vx = Math.cos(fireAngle) * spd, vy = Math.sin(fireAngle) * spd;

    for (let f = 1; f <= armAge; f++) {
      const st = stepBulletSubsteps(grid, x, y, vx, vy, br, 2);
      x = st.x; y = st.y; vx = st.vx; vy = st.vy;
      // Direct hit during straight flight!
      for (let ei = 0; ei < enemies.length; ei++) {
        const e = enemies[ei];
        const ex = e.x + e.vx * f * 0.7;
        const ey = e.y + e.vy * f * 0.7;
        if (dist2(x, y, ex, ey) <= (tankR + br) * (tankR + br)) {
          return { score: 130 - f, safe: true };
        }
      }
    }

    // At frame 36, homing locks onto BFS-closest tank (including YOU!).
    // Run exact 4-dir BFS from missile arming cell!
    const armCell = posToCell(grid, x, y);
    const mBfs = runBFS4DirSteps(grid, armCell);
    const myCell = posToCell(grid, you.x - Math.cos(fireAngle) * 18, you.y - Math.sin(fireAngle) * 18);
    const mySteps = mBfs[myCell];
    const myEuclid = Math.hypot(x - you.x, y - you.y);

    let minEnemySteps = 9999;
    let minEnemyEuclid = 1e9;
    for (let ei = 0; ei < enemies.length; ei++) {
      const e = enemies[ei];
      const ec = posToCell(grid, e.x, e.y);
      const stp = mBfs[ec];
      const euc = Math.hypot(x - e.x, y - e.y);
      if (stp < minEnemySteps || (stp === minEnemySteps && euc < minEnemyEuclid)) {
        minEnemySteps = stp;
        minEnemyEuclid = euc;
      }
    }

    // Only fire homing if an enemy is STRICTLY closer in maze steps (or same steps & much closer in pixels)
    if (minEnemySteps < mySteps) {
      return { score: 95 + (mySteps - minEnemySteps) * 15, safe: true };
    }
    if (minEnemySteps === mySteps && minEnemyEuclid + 45 < myEuclid) {
      return { score: 75, safe: true };
    }
    return { score: -800, safe: false };
  }

  if (weaponType === 'frag') {
    const spd = pu.fragSpeed ?? 3.0;
    const br = pu.fragR ?? 4;
    const muz = getMuzzlePos(grid, you.x, you.y, fireAngle, br);
    let x = muz.x, y = muz.y;
    let vx = Math.cos(fireAngle) * spd + you.vx * 0.35;
    let vy = Math.sin(fireAngle) * spd + you.vy * 0.35;

    let bestScore = 0;
    for (let f = 1; f <= 70; f++) {
      const st = stepBulletSubsteps(grid, x, y, vx, vy, br, 2);
      x = st.x; y = st.y; vx = st.vx; vy = st.vy;

      const dSelf = Math.hypot(x - you.x, y - you.y);
      if (f >= 8 && dSelf < 55 && st.bounced) {
        return { score: -600, safe: false };
      }

      if (f >= 10 && dSelf > 85) {
        for (let ei = 0; ei < enemies.length; ei++) {
          const e = enemies[ei];
          const ex = e.x + e.vx * f * 0.7;
          const ey = e.y + e.vy * f * 0.7;
          const de = Math.hypot(x - ex, y - ey);
          // Frag airburst sweet spot: passes within 55px of enemy with clear line!
          if (de < 55 && grid.hasClearLine(x, y, ex, ey, 2)) {
            const sc = 110 - f * 0.8 - de * 0.5;
            if (sc > bestScore) bestScore = sc;
          }
        }
      }
    }
    return { score: bestScore, safe: true };
  }

  // Normal bullet simulation
  const bspd = env.bspd || 3.4;
  const br = 2.5;
  const safeF = env.selfSafe || 20;
  const muz = getMuzzlePos(grid, you.x, you.y, fireAngle, br);
  let x = muz.x, y = muz.y;
  let vx = Math.cos(fireAngle) * bspd + you.vx * 0.35;
  let vy = Math.sin(fireAngle) * bspd + you.vy * 0.35;

  // Don't shoot directly perpendicular into an adjacent wall
  const testWallX = you.x + Math.cos(fireAngle) * 34;
  const testWallY = you.y + Math.sin(fireAngle) * 34;
  const closeWallAhead = !grid.hasClearLine(you.x, you.y, testWallX, testWallY, 3);

  const simF = existingBulletsCount >= 3 ? 65 : 95;
  const hitR2 = (tankR + 3 - 1.2) * (tankR + 3 - 1.2);
  const selfDangerR2 = (tankR + 3 + 5.5) * (tankR + 3 + 5.5);
  let bestHitScore = 0;
  let bounces = 0;

  for (let f = 1; f <= simF; f++) {
    const st = stepBulletSubsteps(grid, x, y, vx, vy, br, 2);
    x = st.x; y = st.y; vx = st.vx; vy = st.vy;
    if (st.bounced) bounces++;

    if (f > safeF - 2 && you.shield <= 0) {
      const mx = you.x + you.vx * Math.min(f, 16) * 0.5;
      const my = you.y + you.vy * Math.min(f, 16) * 0.5;
      if (dist2(x, y, mx, my) < selfDangerR2 || dist2(x, y, you.x, you.y) < selfDangerR2) {
        return { score: -999, safe: false };
      }
    }

    if (bestHitScore === 0) {
      for (let ei = 0; ei < enemies.length; ei++) {
        const e = enemies[ei];
        // Lead factor decays slightly for long bounce shots due to enemy movement uncertainty
        const leadScale = bounces === 0 ? 0.92 : 0.65;
        const ex = clamp(e.x + e.vx * f * leadScale, tankR, grid.W - tankR);
        const ey = clamp(e.y + e.vy * f * leadScale, tankR, grid.H - tankR);
        const effR2 = bounces === 0 ? hitR2 : (tankR + 1.0) * (tankR + 1.0);
        if (dist2(x, y, ex, ey) <= effR2) {
          if (closeWallAhead && bounces >= 1 && f > 35) continue;
          bestHitScore = 120 - f * 0.85 - bounces * 12;
          break;
        }
      }
    }
  }

  return { score: bestHitScore, safe: true };
}

function runAI(state) {
  const { frame, round, arena, env, you, tanks, bullets, pickups } = state;
  if (!you || !you.alive) {
    return { up: false, down: false, left: false, right: false, fire: false };
  }

  // Round reset
  if (MEM.round !== round || !MEM.grid) {
    MEM.round = round;
    MEM.grid = buildSpatialGrid(arena, env);
    MEM.enemyHist = {};
    MEM.posHist = [];
    MEM.stuckFrames = 0;
    MEM.unstuckDir = (round % 2 === 0) ? 1 : -1;
    MEM.lastFireFrame = -999;
    MEM.lastWeaponType = null;
    MEM.lastWeaponArmed = false;
    MEM.lastMoveIdx = 0;
    MEM.bfsCache = null;
    MEM.bfsCell = -1;
    MEM.bfsFrame = -999;
  }

  const grid = MEM.grid;
  const tankR = env.tankR || 9;
  const pu = env.powerups || {};

  // Track enemies & estimate velocities
  const enemies = [];
  const aliveEnemyIds = new Set();
  for (let i = 0; i < tanks.length; i++) {
    const t = tanks[i];
    if (t.isYou || !t.alive) continue;
    aliveEnemyIds.add(t.id);
    const prev = MEM.enemyHist[t.id];
    let vx = 0, vy = 0;
    if (prev && frame > prev.frame && frame - prev.frame <= 16) {
      const dt = frame - prev.frame;
      const rvx = (t.x - prev.x) / dt;
      const rvy = (t.y - prev.y) / dt;
      vx = prev.vx * 0.35 + rvx * 0.65;
      vy = prev.vy * 0.35 + rvy * 0.65;
      const sp = Math.hypot(vx, vy);
      if (sp > (env.vmax || 2.4) * 1.15) {
        vx = (vx / sp) * (env.vmax || 2.4);
        vy = (vy / sp) * (env.vmax || 2.4);
      }
    }
    MEM.enemyHist[t.id] = { x: t.x, y: t.y, vx, vy, frame };
    enemies.push({
      id: t.id, x: t.x, y: t.y, angle: t.angle,
      vx, vy, weapon: t.weapon, shield: t.shield || 0
    });
  }
  for (const id in MEM.enemyHist) {
    if (!aliveEnemyIds.has(id)) delete MEM.enemyHist[id];
  }

  // Stuck detection over ~60 frames
  MEM.posHist.push({ x: you.x, y: you.y, frame });
  while (MEM.posHist.length > 0 && frame - MEM.posHist[0].frame > 64) {
    MEM.posHist.shift();
  }
  if (MEM.posHist.length >= 12 && frame - MEM.posHist[0].frame >= 48) {
    const netMove = Math.hypot(you.x - MEM.posHist[0].x, you.y - MEM.posHist[0].y);
    if (netMove < 12) {
      MEM.stuckFrames += 4;
      if (MEM.stuckFrames >= 24) {
        MEM.unstuckDir = -MEM.unstuckDir;
        MEM.stuckFrames = 8;
      }
    } else {
      MEM.stuckFrames = 0;
    }
  }

  // Single-source Dijkstra from our cell (cached up to 12 frames if same cell)
  const myCell = posToCell(grid, you.x, you.y);
  if (!MEM.bfsCache || MEM.bfsCell !== myCell || frame - MEM.bfsFrame >= 12) {
    MEM.bfsCache = runDijkstraFrom(grid, myCell);
    MEM.bfsCell = myCell;
    MEM.bfsFrame = frame;
  }
  const bfs = MEM.bfsCache;

  // Detect cooldown tracking
  const curWeaponType = you.weapon ? you.weapon.type : null;
  const curArmed = !!(you.weapon && you.weapon.armed);

  // =========================================================================
  // 1. HANDLE ARMED FRAG DETONATION (CRITICAL RED LINE #7)
  // =========================================================================
  let forceFire = false;
  let forbidFire = false;
  let myArmedFragBullet = null;

  if (curArmed && you.weapon && you.weapon.type === 'frag') {
    forbidFire = true; // Default MUST be false to avoid 8-frame face-detonation!
    const armAge = you.weapon.armAge || 0;
    const pId = you.weapon.projectileId;
    myArmedFragBullet = bullets.find(b => b.id === pId || (b.owner === you.id && b.kind === 'frag')) || null;

    if (armAge >= (pu.fragDetonateMinAge ?? 8) && myArmedFragBullet && enemies.length > 0) {
      const detEval = evaluateFragDetonation(grid, env, you, enemies, myArmedFragBullet);
      if (detEval.shouldDetonate && !detEval.selfDanger) {
        forceFire = true;
        forbidFire = false;
      }
    }
  }

  // =========================================================================
  // 2. PREDICT BULLET TRAJECTORIES FOR DODGING
  // =========================================================================
  const dodgeHorizon = 52;
  const bulletTrajs = predictBulletTrajectories(grid, env, bullets, tanks, you, dodgeHorizon);

  // Check if any homing missile is locked on us or arming soon near us
  const activeHomingsOnMe = [];
  for (let i = 0; i < bullets.length; i++) {
    const b = bullets[i];
    if (b.kind === 'homing') {
      const armed = b.age >= (pu.homingArmAge ?? 36);
      if ((armed && b.targetId === you.id) || (!armed && dist2(b.x, b.y, you.x, you.y) < 220 * 220)) {
        activeHomingsOnMe.push(b);
      }
    }
  }

  // =========================================================================
  // 3. STRATEGIC GOAL SELECTION (Pickups vs Enemies vs Evasion)
  // =========================================================================
  let goalX = you.x, goalY = you.y;
  let desiredCombatDist = 185;
  let primaryEnemy = null;

  if (enemies.length > 0) {
    let bestEScore = -1e9;
    for (let i = 0; i < enemies.length; i++) {
      const e = enemies[i];
      const ec = posToCell(grid, e.x, e.y);
      const gDist = bfs.dist[ec] < 1e8 ? bfs.dist[ec] * grid.cell : Math.hypot(e.x - you.x, e.y - you.y) * 1.5;
      let sc = -gDist;
      if (e.shield > 0) sc -= 90;
      if (e.weapon && (e.weapon.type === 'laser' || e.weapon.type === 'shotgun')) sc -= 55;
      if (grid.hasClearLine(you.x, you.y, e.x, e.y, tankR)) sc += 45;
      if (sc > bestEScore) {
        bestEScore = sc;
        primaryEnemy = e;
      }
    }
  }

  // Evaluate pickups (only chase active weapons if weapon === null; chase shield if shield <= 0)
  let bestPickup = null;
  let bestPickupUtility = 0;
  if (env.powerupsEnabled && pickups && pickups.length > 0) {
    const weaponWeights = { laser: 145, homing: 125, shotgun: 120, frag: 105, shield: 155 };
    for (let i = 0; i < pickups.length; i++) {
      const p = pickups[i];
      if (p.type === 'shield') {
        if ((you.shield || 0) > 40) continue;
      } else {
        if (you.weapon !== null) continue; // Holding weapon -> cannot pick up another!
      }
      const pc = posToCell(grid, p.x, p.y);
      const pDistPx = bfs.dist[pc] < 1e8 ? bfs.dist[pc] * grid.cell : 9999;
      if (pDistPx / (env.vmax || 2.4) > p.life - 15) continue;

      // Check if an enemy is much closer to this pickup
      let enemyCloser = false;
      for (let ei = 0; ei < enemies.length; ei++) {
        const e = enemies[ei];
        if (p.type !== 'shield' && e.weapon !== null) continue;
        if (Math.hypot(e.x - p.x, e.y - p.y) * 1.25 < pDistPx - 35) {
          enemyCloser = true;
          break;
        }
      }

      let util = (weaponWeights[p.type] || 100) - pDistPx * 0.32;
      if (enemyCloser) util -= 65;
      if (util > bestPickupUtility && util > 20) {
        bestPickupUtility = util;
        bestPickup = p;
      }
    }
  }

  // Desired engagement distance depends on our weapon & enemy weapon
  if (curWeaponType === 'shotgun') desiredCombatDist = 115;
  else if (curWeaponType === 'laser') desiredCombatDist = 230;
  else if (curWeaponType === 'homing') desiredCombatDist = 240;
  else if (curWeaponType === 'frag') desiredCombatDist = 195;
  else desiredCombatDist = you.bullets >= (env.bmax || 5) - 1 ? 250 : 180;

  if (primaryEnemy && primaryEnemy.weapon && primaryEnemy.weapon.type === 'shotgun' && you.shield <= 0) {
    desiredCombatDist = Math.max(desiredCombatDist, 235);
  }

  let chasingPickup = false;
  if (bestPickup && (bestPickupUtility > 55 || !primaryEnemy)) {
    goalX = bestPickup.x;
    goalY = bestPickup.y;
    chasingPickup = true;
  } else if (primaryEnemy) {
    goalX = primaryEnemy.x;
    goalY = primaryEnemy.y;
  } else {
    goalX = arena.width * 0.5;
    goalY = arena.height * 0.5;
  }

  const waypoint = getWaypointTo(grid, bfs, you.x, you.y, goalX, goalY, tankR);

  // =========================================================================
  // 4. OFFENSIVE AIMING & WEAPON FIRING EVALUATION
  // =========================================================================
  let cooldownFrames = env.fcool || 10;
  if (MEM.lastWeaponType === 'shotgun') cooldownFrames = pu.shotgunCooldown ?? 16;
  const cooldownReady = (frame - MEM.lastFireFrame) >= cooldownFrames;
  const hasAmmo = (you.weapon !== null && !curArmed) || (you.weapon === null && you.bullets < (env.bmax || 5));

  let bestAimAngle = null;
  let bestShotScore = 0;
  let readyToFireNow = false;

  if (!curArmed && enemies.length > 0 && hasAmmo) {
    const activeWep = curWeaponType || 'normal';

    // Check current barrel angle first!
    const curEval = evaluateShotAngle(grid, env, you, enemies, activeWep, you.angle, you.bullets);
    if (curEval.safe && curEval.score > 25 && cooldownReady) {
      readyToFireNow = true;
      bestAimAngle = you.angle;
      bestShotScore = curEval.score;
    }

    // Build smart candidate angles: direct leads to all enemies + 24 coarse bounce directions
    const candAngles = [];
    const projSpd = activeWep === 'laser' ? 999
      : activeWep === 'shotgun' ? (pu.shotgunSpeed ?? 4.2)
      : activeWep === 'frag' ? (pu.fragSpeed ?? 3.0)
      : activeWep === 'homing' ? (pu.homingSpeed ?? 2.9)
      : (env.bspd || 3.4);

    for (let ei = 0; ei < enemies.length; ei++) {
      const e = enemies[ei];
      const d = Math.hypot(e.x - you.x, e.y - you.y);
      const tFlight = projSpd > 100 ? 0 : d / projSpd;
      const lx = e.x + e.vx * tFlight * 0.9;
      const ly = e.y + e.vy * tFlight * 0.9;
      const baseA = Math.atan2(ly - you.y, lx - you.x);
      candAngles.push(baseA, baseA - 0.06, baseA + 0.06, Math.atan2(e.y - you.y, e.x - you.x));
    }

    // Coarse 24-angle scan for bank shots (especially deadly with laser, normal, frag)
    const numCoarse = activeWep === 'laser' ? 32 : 20;
    const phase = ((frame >> 2) % 2) * (Math.PI / numCoarse);
    for (let k = 0; k < numCoarse; k++) {
      candAngles.push(-Math.PI + k * (Math.PI * 2 / numCoarse) + phase);
    }

    for (let ci = 0; ci < candAngles.length; ci++) {
      const a = normAngle(candAngles[ci]);
      const ev = evaluateShotAngle(grid, env, you, enemies, activeWep, a, you.bullets);
      if (ev.safe && ev.score > bestShotScore) {
        bestShotScore = ev.score;
        bestAimAngle = a;
      }
    }

    // Local refinement around bestAimAngle
    if (bestAimAngle !== null && bestShotScore > 20) {
      const baseBest = bestAimAngle;
      const step = activeWep === 'laser' ? 0.022 : 0.035;
      for (let delta = -2; delta <= 2; delta++) {
        if (delta === 0) continue;
        const ra = normAngle(baseBest + delta * step);
        const ev = evaluateShotAngle(grid, env, you, enemies, activeWep, ra, you.bullets);
        if (ev.safe && ev.score > bestShotScore) {
          bestShotScore = ev.score;
          bestAimAngle = ra;
        }
      }
    }

    // Re-verify if current angle is close enough to fire immediately
    if (!readyToFireNow && cooldownReady && bestAimAngle !== null && bestShotScore > 30) {
      const angErr = Math.abs(normAngle(bestAimAngle - you.angle));
      if (angErr < 0.045) {
        const verifyCur = evaluateShotAngle(grid, env, you, enemies, activeWep, you.angle, you.bullets);
        if (verifyCur.safe && verifyCur.score > 25) {
          readyToFireNow = true;
        }
      }
    }
  }

  // =========================================================================
  // 5. EVALUATE 9 CANDIDATE MOVEMENT ACTIONS (4-FRAME BLOCK ROLLOUTS)
  // =========================================================================
  // Actions:
  // 0: idle, 1: up, 2: down, 3: up+left, 4: up+right, 5: down+left, 6: down+right, 7: left, 8: right
  const CANDIDATES = [
    { up: false, down: false, left: false, right: false },
    { up: true,  down: false, left: false, right: false },
    { up: false, down: true,  left: false, right: false },
    { up: true,  down: false, left: true,  right: false },
    { up: true,  down: false, left: false, right: true  },
    { up: false, down: true,  left: true,  right: false },
    { up: false, down: true,  left: false, right: true  },
    { up: false, down: false, left: true,  right: false },
    { up: false, down: false, left: false, right: true  }
  ];

  // Quick check if any bullet poses danger within 48 frames around us
  let imminentDanger = activeHomingsOnMe.length > 0;
  if (!imminentDanger) {
    for (let ti = 0; ti < bulletTrajs.length; ti++) {
      const tr = bulletTrajs[ti];
      for (let f = tr.selfSafeUntil; f <= tr.maxF; f += 3) {
        if (dist2(tr.pts[f * 2], tr.pts[f * 2 + 1], you.x, you.y) < 115 * 115) {
          imminentDanger = true;
          break;
        }
      }
      if (imminentDanger) break;
    }
  }

  const simSteps = imminentDanger ? 32 : 16;
  let bestActIdx = 0;
  let bestTotalScore = -1e12;

  for (let ci = 0; ci < CANDIDATES.length; ci++) {
    const cand = CANDIDATES[ci];
    let sx = you.x, sy = you.y, svx = you.vx, svy = you.vy, sang = you.angle;
    let minBulletClearance = 9999;
    let hitFrame = -1;
    let hitWeight = 1.0;
    let wallScrapeCount = 0;

    for (let f = 1; f <= simSteps; f++) {
      // First 4 frames MUST execute candidate action literally;
      // After frame 4, continue linear/curved trajectory (drop pure spin to straight coast/drive)
      const effAct = f <= 4 ? cand : {
        up: cand.up,
        down: cand.down,
        left: f <= 8 ? cand.left : false,
        right: f <= 8 ? cand.right : false
      };

      const st = stepTankPhysics(grid, env, sx, sy, svx, svy, sang, effAct, enemies);
      sx = st.x; sy = st.y; svx = st.vx; svy = st.vy; sang = st.angle;
      if (st.hitWall && f <= 8) wallScrapeCount++;

      // Bullet collision check at frame f
      for (let ti = 0; ti < bulletTrajs.length; ti++) {
        const tr = bulletTrajs[ti];
        if (f > tr.maxF || f <= tr.selfSafeUntil) continue;
        const bx = tr.pts[f * 2], by = tr.pts[f * 2 + 1];
        const prevBx = tr.pts[(f - 1) * 2], prevBy = tr.pts[(f - 1) * 2 + 1];
        const dSegSq = distPointSegSq(sx, sy, prevBx, prevBy, bx, by);
        const killR = tr.hitR + 2.2; // safety buffer
        if (dSegSq < killR * killR) {
          const w = tr.weight || 1.0;
          if (hitFrame === -1 || (w > hitWeight && f < hitFrame + 8)) {
            hitFrame = f;
            hitWeight = w;
          }
        } else if (dSegSq < 48 * 48) {
          const clr = Math.sqrt(dSegSq) - tr.hitR;
          if (clr < minBulletClearance) minBulletClearance = clr;
        }
      }
    }

    let score = 0;

    // 1. Survival (HIGHEST PRIORITY - Red Line #12)
    if (hitFrame !== -1) {
      const shieldMitigation = (you.shield > hitFrame + 6) ? 0.25 : 1.0;
      score -= (250000 - hitFrame * 3500) * hitWeight * shieldMitigation;
    }
    if (minBulletClearance < 36) {
      score -= (36 - minBulletClearance) * (36 - minBulletClearance) * 18;
    }

    // Extra safety from our own armed frag bullet!
    if (myArmedFragBullet) {
      const ffx = myArmedFragBullet.x + myArmedFragBullet.vx * 8;
      const ffy = myArmedFragBullet.y + myArmedFragBullet.vy * 8;
      const df = Math.hypot(sx - ffx, sy - ffy);
      if (df < 95 && you.shield <= 0) score -= (95 - df) * 45;
    }

    // 2. Homing missile evasion: maximize distance from missile & pull enemy closer to missile
    for (let hi = 0; hi < activeHomingsOnMe.length; hi++) {
      const hb = activeHomingsOnMe[hi];
      const dHoming = Math.hypot(sx - hb.x, sy - hb.y);
      score += dHoming * 3.5;
      // Bonus if an enemy is between us and the homing missile
      for (let ei = 0; ei < enemies.length; ei++) {
        const e = enemies[ei];
        const deH = Math.hypot(e.x - hb.x, e.y - hb.y);
        if (deH < dHoming) score += 80;
      }
    }

    // 3. Beware enemy holding Laser or Shotgun LOS
    for (let ei = 0; ei < enemies.length; ei++) {
      const e = enemies[ei];
      if (!e.weapon || you.shield > 30) continue;
      const de = Math.hypot(sx - e.x, sy - e.y);
      if (e.weapon.type === 'shotgun' && de < 150) {
        score -= (150 - de) * 4.5;
      } else if (e.weapon.type === 'laser') {
        // Penalize standing directly in front of enemy laser barrel
        const enemyAimDiff = Math.abs(normAngle(Math.atan2(sy - e.y, sx - e.x) - e.angle));
        if (enemyAimDiff < 0.28 && grid.hasClearLine(e.x, e.y, sx, sy, 2)) {
          score -= (0.28 - enemyAimDiff) * 900;
        }
      }
    }

    // 4. Navigation & Combat Positioning
    const endCell = posToCell(grid, sx, sy);
    if (chasingPickup) {
      const dWp = Math.hypot(sx - waypoint.x, sy - waypoint.y);
      score -= dWp * 2.6;
      if (bestPickup && dist2(sx, sy, bestPickup.x, bestPickup.y) < 20 * 20) {
        score += 220; // Instant pickup!
      }
    } else if (primaryEnemy) {
      const dEnemy = Math.hypot(sx - primaryEnemy.x, sy - primaryEnemy.y);
      const hasLOS = grid.hasClearLine(sx, sy, primaryEnemy.x, primaryEnemy.y, tankR);

      if (!hasLOS) {
        // Navigate toward waypoint to close gap / acquire LOS
        const dWp = Math.hypot(sx - waypoint.x, sy - waypoint.y);
        score -= dWp * 2.1;
      } else {
        // Maintain tactical combat distance & strafe
        const distErr = Math.abs(dEnemy - desiredCombatDist);
        score -= distErr * 1.35;
        if (dEnemy < 75 && curWeaponType !== 'shotgun' && you.shield <= 0) {
          score -= (75 - dEnemy) * 8; // Avoid point-blank mutual destruction
        }
      }

      // Multi-enemy anti-sandwiching: avoid being in the middle of 2+ enemies
      if (enemies.length >= 2) {
        let losCount = 0;
        for (let ei = 0; ei < enemies.length; ei++) {
          if (grid.hasClearLine(sx, sy, enemies[ei].x, enemies[ei].y, 4)) losCount++;
        }
        if (losCount >= 2 && you.shield <= 0) score -= (losCount - 1) * 55;
      }
    }

    // 5. Aiming alignment (decoupled when safe: rotate toward bestAimAngle or waypoint)
    // Evaluate angle after 4 frames (actual decision interval!)
    let ang4 = you.angle;
    if (cand.left) ang4 -= (env.turn || 0.055) * 4;
    if (cand.right) ang4 += (env.turn || 0.055) * 4;
    ang4 = normAngle(ang4);

    if (bestAimAngle !== null && bestShotScore > 25 && !imminentDanger) {
      const aimDiff = Math.abs(normAngle(bestAimAngle - ang4));
      score -= aimDiff * (bestShotScore > 85 ? 165 : 95);
      // If we are very close to firing angle, prefer pure rotation over driving off-angle
      if (Math.abs(normAngle(bestAimAngle - you.angle)) < 0.35 && !cand.up && !cand.down) {
        score += 22;
      }
    } else {
      // Align chassis toward waypoint (either forward or reverse!)
      const wpAngle = Math.atan2(waypoint.y - you.y, waypoint.x - you.x);
      const fwdDiff = Math.abs(normAngle(wpAngle - ang4));
      const revDiff = Math.abs(normAngle(wpAngle - (ang4 + Math.PI)));
      if (cand.down) {
        score -= revDiff * 38;
      } else {
        score -= fwdDiff * 38;
      }
    }

    // 6. Wall scrape, dead-end avoidance, unstuck & hysteresis
    score -= wallScrapeCount * 28;
    if (grid.openness[endCell] <= 1 && imminentDanger) {
      score -= 45; // Don't corner ourselves into a 1-exit dead end while dodging!
    }

    if (MEM.stuckFrames >= 12 && !imminentDanger) {
      if (cand.down && ((MEM.unstuckDir > 0 && cand.left) || (MEM.unstuckDir < 0 && cand.right))) {
        score += 85;
      }
      if (cand.up && wallScrapeCount > 0) score -= 120;
    }

    // Hysteresis to prevent 15Hz jitter (deadband ~0.14 rad)
    if (ci === MEM.lastMoveIdx) {
      score += 12;
    }

    if (score > bestTotalScore) {
      bestTotalScore = score;
      bestActIdx = ci;
    }
  }

  MEM.lastMoveIdx = bestActIdx;
  const chosenMove = CANDIDATES[bestActIdx];

  // =========================================================================
  // 6. FINAL FIRE DECISION & SAFETY GATE
  // =========================================================================
  let fire = false;
  if (forceFire) {
    fire = true;
  } else if (!forbidFire && readyToFireNow && cooldownReady && hasAmmo) {
    // Final sanity check: if turning on this frame, firing happens BEFORE or ON step 1 of frame
    // Engine processes AI fire on the current frame; re-verify safety at exact you.angle
    const activeWep = curWeaponType || 'normal';
    const finalCheck = evaluateShotAngle(grid, env, you, enemies, activeWep, you.angle, you.bullets);
    if (finalCheck.safe && finalCheck.score > 22) {
      fire = true;
    }
  }

  if (fire && !curArmed) {
    MEM.lastFireFrame = frame;
    MEM.lastWeaponType = curWeaponType || 'normal';
  }
  MEM.lastWeaponArmed = curArmed;

  return {
    up: !!chosenMove.up,
    down: !!chosenMove.down,
    left: !!chosenMove.left,
    right: !!chosenMove.right,
    fire: !!fire
  };
}
