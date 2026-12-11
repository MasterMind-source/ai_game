let mem = null;

function ai(state) {
  const IDLE = { up: false, down: false, left: false, right: false, fire: false };
  if (!state || !state.you || !state.you.alive) return IDLE;

  const { arena, env, you, tanks, bullets, pickups, frame, round } = state;
  const pu = env.powerups || {};
  const tankR = env.tankR || 9;
  const bspd = env.bspd || 3.4;
  const vmax = env.vmax || 2.4;
  const acc = env.acc || 0.22;
  const fric = env.fric || 0.9;
  const turn = env.turn || 0.055;
  const bmax = env.bmax || 5;
  const fcool = env.fcool || 10;
  const selfSafe = env.selfSafe || 20;
  const cellSize = env.cell || 80;
  const puEnabled = !!env.powerupsEnabled;

  // 1. Round / Reset check
  if (!mem || mem.round !== round || frame < mem.lastFrame) {
    mem = {
      round,
      lastFrame: frame,
      nextFireFrame: 0,
      enemies: Object.create(null),
      posHist: [],
      unstuckUntil: 0,
      unstuckAct: null,
      grid: null,
      buckets: null,
      bCols: 0,
      bRows: 0,
      bSize: 40,
      walls: arena.walls || [],
      lastTargetId: null,
      lastGoal: null,
      path: null,
      pathFrame: -100,
      pathSrcCell: -1,
      pathDstCell: -1
    };
    buildStaticMap(mem, arena, cellSize, tankR);
  }
  mem.lastFrame = frame;

  const walls = mem.walls;
  const grid = mem.grid;

  // 2. Update enemy velocity estimates
  const aliveEnemies = [];
  for (let i = 0; i < tanks.length; i++) {
    const t = tanks[i];
    if (t.isYou) continue;
    if (!t.alive) {
      delete mem.enemies[t.id];
      continue;
    }
    const prev = mem.enemies[t.id];
    let vx = 0, vy = 0;
    if (prev && frame > prev.frame && frame - prev.frame <= 16) {
      const dt = frame - prev.frame;
      const ivx = (t.x - prev.x) / dt;
      const ivy = (t.y - prev.y) / dt;
      vx = prev.vx * 0.45 + ivx * 0.55;
      vy = prev.vy * 0.45 + ivy * 0.55;
      const sp = Math.hypot(vx, vy);
      if (sp > vmax) {
        vx = (vx / sp) * vmax;
        vy = (vy / sp) * vmax;
      }
    }
    mem.enemies[t.id] = { x: t.x, y: t.y, frame, vx, vy };
    aliveEnemies.push({
      id: t.id,
      x: t.x,
      y: t.y,
      angle: t.angle,
      vx,
      vy,
      weapon: t.weapon,
      shield: t.shield || 0
    });
  }

  // 3. Single-source BFS distance field from our current cell
  const myCell = posToCell(you.x, you.y, grid);
  const bfs = runBFS(grid, myCell);

  // 4. Simulate bullets forward for danger evaluation
  const HORIZON = 52;
  const bTrajs = simulateBullets(bullets, HORIZON, you, mem, env, pu);

  // 5. Evaluate 9 candidate movement actions over 40 frames
  const ACTIONS = [
    { up: true, down: false, left: false, right: false },
    { up: true, down: false, left: true, right: false },
    { up: true, down: false, left: false, right: true },
    { up: false, down: true, left: false, right: false },
    { up: false, down: true, left: true, right: false },
    { up: false, down: true, left: false, right: true },
    { up: false, down: false, left: false, right: false },
    { up: false, down: false, left: true, right: false },
    { up: false, down: false, left: false, right: true }
  ];

  const evals = new Array(ACTIONS.length);
  let minDanger = Infinity;
  let maxDanger = 0;

  for (let i = 0; i < ACTIONS.length; i++) {
    const res = rolloutTank(you, ACTIONS[i], bTrajs, HORIZON, mem, tankR, acc, fric, vmax, turn);
    evals[i] = res;
    if (res.danger < minDanger) minDanger = res.danger;
    if (res.danger > maxDanger) maxDanger = res.danger;
  }

  // 6. Anti-stuck detection (~60 frames net displacement)
  mem.posHist.push({ frame, x: you.x, y: you.y });
  if (mem.posHist.length > 18) mem.posHist.shift();
  if (mem.posHist.length >= 15 && frame >= mem.unstuckUntil) {
    const old = mem.posHist[0];
    if (frame - old.frame >= 52 && Math.hypot(you.x - old.x, you.y - old.y) < 13) {
      mem.unstuckUntil = frame + 20;
      const revLeft = Math.random() < 0.5;
      mem.unstuckAct = { up: false, down: true, left: revLeft, right: !revLeft };
      mem.pathFrame = -100;
    }
  }

  // 7. Strategic Goal Selection (Pickup vs Enemy)
  let goalX = you.x, goalY = you.y;
  let bestEnemy = null;
  let bestEnemyScore = Infinity;

  for (let i = 0; i < aliveEnemies.length; i++) {
    const e = aliveEnemies[i];
    const eCell = posToCell(e.x, e.y, grid);
    const stepD = bfs.dist[eCell];
    const euclid = Math.hypot(e.x - you.x, e.y - you.y);
    const score = (stepD < 999 ? stepD * cellSize : euclid * 1.5) + euclid * 0.25;
    if (score < bestEnemyScore) {
      bestEnemyScore = score;
      bestEnemy = e;
    }
  }

  let bestPickup = null;
  let bestPickupScore = -Infinity;
  if (puEnabled && pickups && pickups.length > 0) {
    for (let i = 0; i < pickups.length; i++) {
      const p = pickups[i];
      const isShield = p.type === 'shield';
      if (isShield) {
        if ((you.shield || 0) > 0) continue;
      } else {
        if (you.weapon !== null) continue;
      }
      const pCell = posToCell(p.x, p.y, grid);
      const stepD = bfs.dist[pCell];
      if (stepD >= 999) continue;
      const distPx = stepD * cellSize;
      // Check if pickup will expire before we arrive
      if (p.life < (distPx / vmax) * 1.15) continue;

      let val = 100;
      if (p.type === 'laser') val = 170;
      else if (p.type === 'shield') val = 165;
      else if (p.type === 'homing') val = 145;
      else if (p.type === 'shotgun') val = 135;
      else if (p.type === 'frag') val = 120;

      // Penalize if an enemy is much closer
      let enemyCloserPenalty = 0;
      for (let j = 0; j < aliveEnemies.length; j++) {
        const ed = Math.hypot(aliveEnemies[j].x - p.x, aliveEnemies[j].y - p.y);
        if (ed + 40 < Math.hypot(you.x - p.x, you.y - p.y)) {
          enemyCloserPenalty += 60;
        }
      }
      const sc = val - distPx * 0.32 - enemyCloserPenalty;
      if (sc > bestPickupScore) {
        bestPickupScore = sc;
        bestPickup = p;
      }
    }
  }

  let chasingPickup = false;
  if (bestPickup && bestPickupScore > 25) {
    goalX = bestPickup.x;
    goalY = bestPickup.y;
    chasingPickup = true;
  } else if (bestEnemy) {
    goalX = bestEnemy.x;
    goalY = bestEnemy.y;
  }

  // 8. Pathfinding & Line-of-Sight Waypoint Skipping
  const dstCell = posToCell(goalX, goalY, grid);
  let wpX = goalX, wpY = goalY;

  if (!hasLineOfSight(you.x, you.y, goalX, goalY, tankR + 1.5, mem)) {
    if (
      !mem.path ||
      frame - mem.pathFrame >= 12 ||
      mem.pathSrcCell !== myCell ||
      mem.pathDstCell !== dstCell
    ) {
      mem.path = reconstructPath(bfs, myCell, dstCell, grid);
      mem.pathFrame = frame;
      mem.pathSrcCell = myCell;
      mem.pathDstCell = dstCell;
    }
    if (mem.path && mem.path.length > 0) {
      // Find furthest visible waypoint
      let chosen = mem.path[0];
      for (let i = mem.path.length - 1; i >= 0; i--) {
        const c = mem.path[i];
        const cx = (c.col + 0.5) * grid.cell;
        const cy = (c.row + 0.5) * grid.cell;
        if (hasLineOfSight(you.x, you.y, cx, cy, tankR + 1.5, mem)) {
          chosen = c;
          break;
        }
      }
      wpX = (chosen.col + 0.5) * grid.cell;
      wpY = (chosen.row + 0.5) * grid.cell;
    }
  }

  // 9. Weapon & Firing Logic
  let wantFire = false;
  let aimAngle = null;
  const canFireCooldown = frame >= mem.nextFireFrame;

  if (you.weapon && you.weapon.type === 'frag' && you.weapon.armed) {
    // Frag manual detonation check (strictly false unless safe & hitting enemy)
    const minAge = pu.fragDetonateMinAge || 8;
    if ((you.weapon.armAge || 0) >= minAge) {
      const fragB = findMyFrag(bullets, you.id);
      if (fragB && shouldDetonateFrag(fragB, you, aliveEnemies, mem, pu, tankR)) {
        wantFire = true;
      }
    }
  } else if (canFireCooldown && aliveEnemies.length > 0) {
    const wType = you.weapon ? you.weapon.type : 'normal';

    if (wType === 'laser') {
      const res = evaluateLaser(you, aliveEnemies, walls, pu, tankR, turn);
      if (res.fireNow) {
        wantFire = true;
      } else if (res.bestAimAngle !== null) {
        aimAngle = res.bestAimAngle;
      }
    } else if (wType === 'shotgun') {
      const res = evaluateShotgun(you, aliveEnemies, mem, pu, tankR, turn);
      if (res.fireNow) {
        wantFire = true;
      } else if (res.bestAimAngle !== null) {
        aimAngle = res.bestAimAngle;
      }
    } else if (wType === 'homing') {
      if (evaluateHomingFire(you, aliveEnemies, grid, bfs, mem, pu, tankR)) {
        wantFire = true;
      }
    } else if (wType === 'frag') {
      const res = evaluateNormalOrFragFire(you, aliveEnemies, mem, env, pu, tankR, true);
      if (res.fireNow) wantFire = true;
      else if (res.bestAimAngle !== null) aimAngle = res.bestAimAngle;
    } else {
      // Normal bullet
      if (you.bullets < bmax) {
        const res = evaluateNormalOrFragFire(you, aliveEnemies, mem, env, pu, tankR, false);
        if (res.fireNow) wantFire = true;
        else if (res.bestAimAngle !== null) aimAngle = res.bestAimAngle;
      }
    }
  }

  // 10. Combine Dodge + Navigation + Aiming into final movement decision
  let chosenIdx = 0;

  if (frame < mem.unstuckUntil && mem.unstuckAct && minDanger < 50) {
    // Use unstuck if not in lethal bullet danger
    const ua = mem.unstuckAct;
    for (let i = 0; i < ACTIONS.length; i++) {
      if (ACTIONS[i].up === ua.up && ACTIONS[i].down === ua.down && ACTIONS[i].left === ua.left && ACTIONS[i].right === ua.right) {
        chosenIdx = i;
        break;
      }
    }
  } else {
    const desiredAngle = Math.atan2(wpY - you.y, wpX - you.x);
    const distToWp = Math.hypot(wpX - you.x, wpY - you.y);
    const inDanger = minDanger > 10 || (maxDanger > 400 && evals[0].danger > 15);

    let bestScore = -Infinity;
    for (let i = 0; i < ACTIONS.length; i++) {
      const a = ACTIONS[i];
      const ev = evals[i];
      let score = -ev.danger * 12;

      if (inDanger) {
        // Prioritize survival; tie-break by staying away from walls and moving toward waypoint
        score -= ev.wallPen * 3;
        const dWpAfter = Math.hypot(wpX - ev.endX, wpY - ev.endY);
        score -= dWpAfter * 0.15;
      } else {
        score -= ev.wallPen * 5;
        // Aiming override when safe and close to a good shot
        if (aimAngle !== null && !chasingPickup) {
          const adiff = Math.abs(normAngle(ev.endAngle - aimAngle));
          score -= adiff * 85;
          if (a.up && distToWp > 60) score += 8;
        } else {
          // Navigation along waypoint
          const diff = Math.abs(normAngle(ev.endAngle - desiredAngle));
          const revDiff = Math.abs(normAngle(ev.endAngle + Math.PI - desiredAngle));
          const dWpAfter = Math.hypot(wpX - ev.endX, wpY - ev.endY);

          if (revDiff < 0.7 && distToWp < 70 && !chasingPickup) {
            // Short reverse is faster than 180 turn
            score -= revDiff * 40;
            score -= dWpAfter * 1.4;
            if (a.down) score += 12;
          } else {
            score -= diff * 48;
            score -= dWpAfter * 1.5;
            // Deadzone hysteresis to prevent jitter
            if (diff < 0.16 && (a.left || a.right)) score -= 8;
            if (a.up && diff < 1.1) score += 15;
          }
        }
      }

      if (score > bestScore) {
        bestScore = score;
        chosenIdx = i;
      }
    }
  }

  const finalAct = ACTIONS[chosenIdx];

  if (wantFire) {
    if (you.weapon && you.weapon.type === 'shotgun') {
      mem.nextFireFrame = frame + (pu.shotgunCooldown || 16);
    } else if (!(you.weapon && you.weapon.type === 'frag' && you.weapon.armed)) {
      mem.nextFireFrame = frame + fcool;
    }
  }

  return {
    up: finalAct.up,
    down: finalAct.down,
    left: finalAct.left,
    right: finalAct.right,
    fire: wantFire
  };
}

// ==================== Helpers ====================

function normAngle(a) {
  while (a > Math.PI) a -= Math.PI * 2;
  while (a < -Math.PI) a += Math.PI * 2;
  return a;
}

function clamp(v, lo, hi) {
  return v < lo ? lo : v > hi ? hi : v;
}

function buildStaticMap(mem, arena, cellSize, tankR) {
  const bSize = 40;
  const bCols = Math.ceil(arena.width / bSize);
  const bRows = Math.ceil(arena.height / bSize);
  const buckets = new Array(bCols * bRows);
  for (let i = 0; i < buckets.length; i++) buckets[i] = [];

  const pad = 14;
  const walls = mem.walls;
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    const x0 = clamp(Math.floor((w.x - pad) / bSize), 0, bCols - 1);
    const x1 = clamp(Math.floor((w.x + w.w + pad) / bSize), 0, bCols - 1);
    const y0 = clamp(Math.floor((w.y - pad) / bSize), 0, bRows - 1);
    const y1 = clamp(Math.floor((w.y + w.h + pad) / bSize), 0, bRows - 1);
    for (let by = y0; by <= y1; by++) {
      for (let bx = x0; bx <= x1; bx++) {
        buckets[by * bCols + bx].push(w);
      }
    }
  }
  mem.buckets = buckets;
  mem.bCols = bCols;
  mem.bRows = bRows;
  mem.bSize = bSize;

  // Build navigation grid
  const cols = Math.round(arena.width / cellSize);
  const rows = Math.round(arena.height / cellSize);
  const total = cols * rows;
  const adj = new Array(total);
  for (let i = 0; i < total; i++) adj[i] = [];

  const dirs = [
    [1, 0], [-1, 0], [0, 1], [0, -1],
    [1, 1], [1, -1], [-1, 1], [-1, -1]
  ];

  const margin = tankR + 1.5;
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const idx = r * cols + c;
      const x1 = (c + 0.5) * cellSize;
      const y1 = (r + 0.5) * cellSize;
      for (let d = 0; d < dirs.length; d++) {
        const nc = c + dirs[d][0];
        const nr = r + dirs[d][1];
        if (nc < 0 || nc >= cols || nr < 0 || nr >= rows) continue;
        const x2 = (nc + 0.5) * cellSize;
        const y2 = (nr + 0.5) * cellSize;
        if (hasLineOfSight(x1, y1, x2, y2, margin, mem)) {
          adj[idx].push(nr * cols + nc);
        }
      }
    }
  }
  mem.grid = { cols, rows, cell: cellSize, total, adj };
}

function getBucketWalls(x, y, mem) {
  const bx = clamp(Math.floor(x / mem.bSize), 0, mem.bCols - 1);
  const by = clamp(Math.floor(y / mem.bSize), 0, mem.bRows - 1);
  return mem.buckets[by * mem.bCols + bx];
}

function posToCell(x, y, grid) {
  const c = clamp(Math.floor(x / grid.cell), 0, grid.cols - 1);
  const r = clamp(Math.floor(y / grid.cell), 0, grid.rows - 1);
  return r * grid.cols + c;
}

function hasLineOfSight(x1, y1, x2, y2, radius, mem) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const dist = Math.hypot(dx, dy);
  const steps = Math.max(1, Math.ceil(dist / 5));
  const r2 = radius * radius;
  for (let s = 0; s <= steps; s++) {
    const t = s / steps;
    const px = x1 + dx * t;
    const py = y1 + dy * t;
    const bw = getBucketWalls(px, py, mem);
    for (let i = 0; i < bw.length; i++) {
      const w = bw[i];
      const qx = clamp(px, w.x, w.x + w.w);
      const qy = clamp(py, w.y, w.y + w.h);
      const ddx = px - qx;
      const ddy = py - qy;
      if (ddx * ddx + ddy * ddy < r2) return false;
    }
  }
  return true;
}

function runBFS(grid, srcCell) {
  const dist = new Int16Array(grid.total);
  const parent = new Int16Array(grid.total);
  dist.fill(9999);
  parent.fill(-1);
  const q = new Int16Array(grid.total);
  let head = 0, tail = 0;
  dist[srcCell] = 0;
  q[tail++] = srcCell;
  while (head < tail) {
    const u = q[head++];
    const nb = grid.adj[u];
    const nd = dist[u] + 1;
    for (let i = 0; i < nb.length; i++) {
      const v = nb[i];
      if (dist[v] > nd) {
        dist[v] = nd;
        parent[v] = u;
        q[tail++] = v;
      }
    }
  }
  return { dist, parent };
}

function reconstructPath(bfs, src, dst, grid) {
  if (bfs.dist[dst] >= 9999 || src === dst) return [];
  const path = [];
  let cur = dst;
  let guard = 0;
  while (cur !== -1 && cur !== src && guard++ < grid.total) {
    path.push({
      col: cur % grid.cols,
      row: Math.floor(cur / grid.cols)
    });
    cur = bfs.parent[cur];
  }
  path.reverse();
  return path;
}

function resolveTankWalls(x, y, vx, vy, r, mem) {
  const bw = getBucketWalls(x, y, mem);
  const r2 = r * r;
  let wallPen = 0;
  for (let i = 0; i < bw.length; i++) {
    const w = bw[i];
    const qx = clamp(x, w.x, w.x + w.w);
    const qy = clamp(y, w.y, w.y + w.h);
    const dx = x - qx;
    const dy = y - qy;
    const d2 = dx * dx + dy * dy;
    if (d2 < r2) {
      wallPen += 1;
      if (d2 > 1e-6) {
        const d = Math.sqrt(d2);
        const nx = dx / d;
        const ny = dy / d;
        x = qx + nx * r;
        y = qy + ny * r;
        const vn = vx * nx + vy * ny;
        if (vn < 0) {
          vx -= 1.2 * vn * nx;
          vy -= 1.2 * vn * ny;
        }
      }
    } else if (d2 < (r + 2.5) * (r + 2.5)) {
      wallPen += 0.15;
    }
  }
  return { x, y, vx, vy, wallPen };
}

function stepBulletSubsteps(bx, by, vx, vy, wallR, mem, substeps) {
  const dt = 1 / substeps;
  const r2 = wallR * wallR;
  for (let s = 0; s < substeps; s++) {
    bx += vx * dt;
    by += vy * dt;
    const bw = getBucketWalls(bx, by, mem);
    for (let i = 0; i < bw.length; i++) {
      const w = bw[i];
      const qx = clamp(bx, w.x, w.x + w.w);
      const qy = clamp(by, w.y, w.y + w.h);
      const dx = bx - qx;
      const dy = by - qy;
      const d2 = dx * dx + dy * dy;
      if (d2 < r2 && d2 > 1e-8) {
        const d = Math.sqrt(d2);
        const nx = dx / d;
        const ny = dy / d;
        bx = qx + nx * wallR;
        by = qy + ny * wallR;
        const vn = vx * nx + vy * ny;
        if (vn < 0) {
          vx -= 2 * vn * nx;
          vy -= 2 * vn * ny;
        }
      }
    }
  }
  return { bx, by, vx, vy };
}

function simulateBullets(bullets, horizon, you, mem, env, pu) {
  const trajs = [];
  if (!bullets || bullets.length === 0) return trajs;

  const selfSafe = env.selfSafe || 20;
  const shotgunSelfSafe = pu.shotgunSelfSafe || 16;
  const homingArmAge = pu.homingArmAge || 36;
  const homingTurn = pu.homingTurn || 0.085;

  for (let i = 0; i < bullets.length; i++) {
    const b = bullets[i];
    const maxT = Math.min(horizon, Math.max(0, b.life - b.age));
    if (maxT <= 0) continue;

    // Quick coarse cull: if very far and slow, still simulate if within possible reach
    const speed = Math.hypot(b.vx, b.vy);
    const distToMe = Math.hypot(b.x - you.x, b.y - you.y);
    if (b.kind !== 'homing' && distToMe > (speed + 2.6) * horizon + 30) continue;

    const wallR = b.kind === 'normal' ? 2.5 : Math.min(b.r || 2.5, 3.0);
    const xs = new Float32Array(maxT + 1);
    const ys = new Float32Array(maxT + 1);
    let bx = b.x, by = b.y, vx = b.vx, vy = b.vy;
    xs[0] = bx;
    ys[0] = by;

    const sub = speed > 3.6 ? 3 : 2;
    const isMine = b.owner === you.id;

    for (let t = 1; t <= maxT; t++) {
      if (b.kind === 'homing' && b.age + t >= homingArmAge && b.targetId === you.id) {
        const curA = Math.atan2(vy, vx);
        const wantA = Math.atan2(you.y - by, you.x - bx);
        const diff = normAngle(wantA - curA);
        const stepA = clamp(diff, -homingTurn, homingTurn);
        const na = curA + stepA;
        vx = Math.cos(na) * speed;
        vy = Math.sin(na) * speed;
      }
      const res = stepBulletSubsteps(bx, by, vx, vy, wallR, mem, sub);
      bx = res.bx; by = res.by; vx = res.vx; vy = res.vy;
      xs[t] = bx;
      ys[t] = by;
    }

    let safeUntil = 0;
    if (isMine) {
      if (b.kind === 'normal' || b.kind === 'frag') safeUntil = Math.max(0, selfSafe - b.age);
      else if (b.kind === 'shotgun') safeUntil = Math.max(0, shotgunSelfSafe - b.age);
      else if (b.kind === 'homing') safeUntil = Math.max(0, homingArmAge - b.age);
      else if (b.kind === 'shrapnel') safeUntil = 0;
    }

    trajs.push({
      r: b.r || 3,
      maxT,
      safeUntil,
      xs,
      ys
    });
  }
  return trajs;
}

function rolloutTank(you, act, bTrajs, horizon, mem, tankR, acc, fric, vmax, turn) {
  let x = you.x, y = you.y, vx = you.vx || 0, vy = you.vy || 0, a = you.angle;
  let danger = 0;
  let wallPen = 0;
  let endX = x, endY = y, endAngle = a;

  const simFrames = Math.min(40, horizon);
  for (let t = 1; t <= simFrames; t++) {
    // Hold chosen action for first 4 frames, then coast/brake gently
    const u = t <= 4 ? act.up : false;
    const d = t <= 4 ? act.down : false;
    const l = t <= 4 ? act.left : false;
    const r = t <= 4 ? act.right : false;

    if (l) a -= turn;
    if (r) a += turn;
    let ax = 0, ay = 0;
    if (u) { ax += acc * Math.cos(a); ay += acc * Math.sin(a); }
    if (d) { ax -= acc * Math.cos(a); ay -= acc * Math.sin(a); }
    vx = (vx + ax) * fric;
    vy = (vy + ay) * fric;
    const sp = Math.hypot(vx, vy);
    if (sp > vmax) {
      const s = vmax / sp;
      vx *= s; vy *= s;
    }
    x += vx;
    y += vy;
    const rw = resolveTankWalls(x, y, vx, vy, tankR, mem);
    x = rw.x; y = rw.y; vx = rw.vx; vy = rw.vy;
    if (t <= 8) wallPen += rw.wallPen;

    if (t === 4) {
      endX = x; endY = y; endAngle = a;
    }

    for (let j = 0; j < bTrajs.length; j++) {
      const bt = bTrajs[j];
      if (t > bt.maxT || t < bt.safeUntil) continue;
      const dist = Math.hypot(x - bt.xs[t], y - bt.ys[t]);
      const hitR = tankR + bt.r;
      if (dist < hitR + 2.5) {
        danger += 1200 / (t + 4);
      } else if (dist < hitR + 10) {
        const clr = hitR + 10 - dist;
        danger += (clr * 8) / (t + 6);
      }
    }
  }

  return { danger, wallPen, endX, endY, endAngle };
}

function findMyFrag(bullets, myId) {
  for (let i = 0; i < bullets.length; i++) {
    const b = bullets[i];
    if (b.owner === myId && b.kind === 'frag') return b;
  }
  return null;
}

function shouldDetonateFrag(fragB, you, enemies, mem, pu, tankR) {
  const distToMe = Math.hypot(fragB.x - you.x, fragB.y - you.y);
  if (distToMe < 72) return false;

  const shrapSpd = pu.shrapnelSpeed || 4.6;
  const shrapR = pu.shrapnelR || 2.5;
  const hitR = tankR + shrapR;
  const baseA = Math.atan2(fragB.vy, fragB.vx);

  let hitsEnemy = false;
  let hitsMe = false;

  for (let k = 0; k < 8; k++) {
    const a = baseA + (k * Math.PI) / 4;
    let sx = fragB.x, sy = fragB.y;
    let svx = Math.cos(a) * shrapSpd;
    let svy = Math.sin(a) * shrapSpd;

    for (let t = 1; t <= 32; t++) {
      const res = stepBulletSubsteps(sx, sy, svx, svy, shrapR, mem, 3);
      sx = res.bx; sy = res.by; svx = res.vx; svy = res.vy;

      if (Math.hypot(sx - you.x, sy - you.y) < hitR + 5) {
        hitsMe = true;
        break;
      }
      if (!hitsEnemy && t <= 22) {
        for (let e = 0; e < enemies.length; e++) {
          const en = enemies[e];
          const ex = en.x + en.vx * t;
          const ey = en.y + en.vy * t;
          if (Math.hypot(sx - ex, sy - ey) < hitR + 3) {
            hitsEnemy = true;
          }
        }
      }
    }
    if (hitsMe) return false;
  }

  if (hitsEnemy) return true;

  // Also detonate if very close to an enemy and far from self
  for (let e = 0; e < enemies.length; e++) {
    if (Math.hypot(fragB.x - enemies[e].x, fragB.y - enemies[e].y) < 55 && distToMe > 95) {
      return true;
    }
  }
  return false;
}

function castLaser(ox, oy, angle, you, enemies, walls, pu) {
  const maxBounces = pu.laserMaxBounces !== undefined ? pu.laserMaxBounces : 4;
  const maxRange = pu.laserMaxRange || 900;
  const hitDist = pu.laserHitDist || 11;
  const hitDist2 = hitDist * hitDist;

  let dx = Math.cos(angle);
  let dy = Math.sin(angle);
  let remRange = maxRange;
  let cx = ox, cy = oy;

  let firstEnemyDist = Infinity;
  let selfHitDist = Infinity;

  for (let seg = 0; seg <= maxBounces && remRange > 1; seg++) {
    let bestT = remRange;
    let hitNx = 0, hitNy = 0;
    let hitWall = false;

    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      let tMin = 0, tMax = bestT;
      let nx = 0, ny = 0;

      if (Math.abs(dx) < 1e-9) {
        if (cx < w.x || cx > w.x + w.w) continue;
      } else {
        const inv = 1 / dx;
        let t1 = (w.x - cx) * inv;
        let t2 = (w.x + w.w - cx) * inv;
        let s = -1;
        if (t1 > t2) { const tmp = t1; t1 = t2; t2 = tmp; s = 1; }
        if (t1 > tMin) { tMin = t1; nx = s; ny = 0; }
        if (t2 < tMax) tMax = t2;
        if (tMin > tMax) continue;
      }

      if (Math.abs(dy) < 1e-9) {
        if (cy < w.y || cy > w.y + w.h) continue;
      } else {
        const inv = 1 / dy;
        let t1 = (w.y - cy) * inv;
        let t2 = (w.y + w.h - cy) * inv;
        let s = -1;
        if (t1 > t2) { const tmp = t1; t1 = t2; t2 = tmp; s = 1; }
        if (t1 > tMin) { tMin = t1; nx = 0; ny = s; }
        if (t2 < tMax) tMax = t2;
        if (tMin > tMax) continue;
      }

      if (tMin > 0.01 && tMin < bestT) {
        bestT = tMin;
        hitNx = nx;
        hitNy = ny;
        hitWall = true;
      }
    }

    const totalBefore = maxRange - remRange;

    // Check self on seg >= 1
    if (seg >= 1) {
      const proj = clamp((you.x - cx) * dx + (you.y - cy) * dy, 0, bestT);
      const px = cx + dx * proj;
      const py = cy + dy * proj;
      const d2 = (you.x - px) * (you.x - px) + (you.y - py) * (you.y - py);
      if (d2 < hitDist2) {
        const d = totalBefore + proj;
        if (d < selfHitDist) selfHitDist = d;
      }
    }

    // Check enemies
    for (let i = 0; i < enemies.length; i++) {
      const en = enemies[i];
      const proj = clamp((en.x - cx) * dx + (en.y - cy) * dy, 0, bestT);
      const px = cx + dx * proj;
      const py = cy + dy * proj;
      const d2 = (en.x - px) * (en.x - px) + (en.y - py) * (en.y - py);
      if (d2 < hitDist2) {
        const d = totalBefore + proj;
        if (d < firstEnemyDist) firstEnemyDist = d;
      }
    }

    if (selfHitDist <= firstEnemyDist && selfHitDist < Infinity) {
      return { hitsEnemy: false, selfSuicide: true, dist: selfHitDist };
    }
    if (firstEnemyDist < Infinity) {
      return { hitsEnemy: true, selfSuicide: false, dist: firstEnemyDist };
    }

    if (!hitWall) break;
    cx = cx + dx * bestT + hitNx * 0.05;
    cy = cy + dy * bestT + hitNy * 0.05;
    remRange -= bestT;
    const dot = dx * hitNx + dy * hitNy;
    dx -= 2 * dot * hitNx;
    dy -= 2 * dot * hitNy;
  }

  return { hitsEnemy: false, selfSuicide: false, dist: Infinity };
}

function evaluateLaser(you, enemies, walls, pu, tankR, turn) {
  const cur = castLaser(you.x, you.y, you.angle, you, enemies, walls, pu);
  if (cur.hitsEnemy && !cur.selfSuicide) {
    return { fireNow: true, bestAimAngle: null };
  }

  // Scan angles to find a clean laser shot
  let bestAim = null;
  let bestScore = Infinity;

  // Direct angles to enemies + 36 uniform sweep
  for (let i = 0; i < enemies.length; i++) {
    const a = Math.atan2(enemies[i].y - you.y, enemies[i].x - you.x);
    const res = castLaser(you.x, you.y, a, you, enemies, walls, pu);
    if (res.hitsEnemy && !res.selfSuicide) {
      const diff = Math.abs(normAngle(a - you.angle));
      if (diff < bestScore) {
        bestScore = diff;
        bestAim = a;
      }
    }
  }

  if (bestAim === null) {
    for (let k = 0; k < 36; k++) {
      const a = (k * Math.PI * 2) / 36;
      const res = castLaser(you.x, you.y, a, you, enemies, walls, pu);
      if (res.hitsEnemy && !res.selfSuicide) {
        const diff = Math.abs(normAngle(a - you.angle));
        if (diff < bestScore) {
          bestScore = diff;
          bestAim = a;
        }
      }
    }
  }

  return { fireNow: false, bestAimAngle: bestAim };
}

function getMuzzlePos(you, angle, mem) {
  const dx = Math.cos(angle);
  const dy = Math.sin(angle);
  let dist = 12;
  for (let d = 4; d <= 12; d += 2) {
    const px = you.x + dx * d;
    const py = you.y + dy * d;
    const bw = getBucketWalls(px, py, mem);
    let hit = false;
    for (let i = 0; i < bw.length; i++) {
      const w = bw[i];
      if (px >= w.x - 1 && px <= w.x + w.w + 1 && py >= w.y - 1 && py <= w.y + w.h + 1) {
        hit = true;
        break;
      }
    }
    if (hit) {
      dist = Math.max(0, d - 2);
      break;
    }
  }
  return { x: you.x + dx * dist, y: you.y + dy * dist };
}

function evaluateShotgun(you, enemies, mem, pu, tankR, turn) {
  const spread = pu.shotgunSpread || [-0.24, -0.12, 0, 0.12, 0.24];
  const spd = pu.shotgunSpeed || 4.2;
  const inherit = pu.shotgunInheritVel !== undefined ? pu.shotgunInheritVel : 0.25;
  const r = pu.shotgunR || 2.5;
  const safe = pu.shotgunSelfSafe || 16;
  const hitR = tankR + r;

  const testAngle = (baseA) => {
    const m = getMuzzlePos(you, baseA, mem);
    let enemyHits = 0;
    let selfThreats = 0;

    for (let p = 0; p < spread.length; p++) {
      const a = baseA + spread[p];
      let bx = m.x, by = m.y;
      let vx = Math.cos(a) * spd + (you.vx || 0) * inherit;
      let vy = Math.sin(a) * spd + (you.vy || 0) * inherit;
      let hitE = false;

      for (let t = 1; t <= 48; t++) {
        const res = stepBulletSubsteps(bx, by, vx, vy, r, mem, 3);
        bx = res.bx; by = res.by; vx = res.vx; vy = res.vy;

        if (t >= safe && Math.hypot(bx - you.x, by - you.y) < hitR + 4) {
          selfThreats++;
          break;
        }
        if (!hitE) {
          for (let e = 0; e < enemies.length; e++) {
            const en = enemies[e];
            const ex = en.x + en.vx * t;
            const ey = en.y + en.vy * t;
            if (Math.hypot(bx - ex, by - ey) < hitR + 1.5) {
              hitE = true;
              enemyHits++;
              break;
            }
          }
        }
      }
    }
    return { enemyHits, selfThreats };
  };

  const cur = testAngle(you.angle);
  if (cur.enemyHits >= 1 && cur.selfThreats === 0) {
    return { fireNow: true, bestAimAngle: null };
  }

  let bestAim = null;
  let bestHits = 0;
  for (let k = -3; k <= 3; k++) {
    if (k === 0) continue;
    const a = you.angle + k * turn * 2;
    const res = testAngle(a);
    if (res.enemyHits > bestHits && res.selfThreats === 0) {
      bestHits = res.enemyHits;
      bestAim = a;
    }
  }
  return { fireNow: false, bestAimAngle: bestAim };
}

function evaluateHomingFire(you, enemies, grid, bfs, mem, pu, tankR) {
  const spd = pu.homingSpeed || 2.9;
  const r = pu.homingR || 3.5;
  const armAge = pu.homingArmAge || 36;

  // Check if missile ends up closer to an enemy than to us at frame 36
  const m = getMuzzlePos(you, you.angle, mem);
  let bx = m.x, by = m.y;
  let vx = Math.cos(you.angle) * spd;
  let vy = Math.sin(you.angle) * spd;

  for (let t = 1; t <= armAge; t++) {
    const res = stepBulletSubsteps(bx, by, vx, vy, r, mem, 2);
    bx = res.bx; by = res.by; vx = res.vx; vy = res.vy;
    for (let e = 0; e < enemies.length; e++) {
      if (Math.hypot(bx - enemies[e].x, by - enemies[e].y) < tankR + r + 2) {
        return true;
      }
    }
  }

  const mCell = posToCell(bx, by, grid);
  const mBfs = runBFS(grid, mCell);
  const myStep = mBfs.dist[posToCell(you.x, you.y, grid)];
  let minEnemyStep = 9999;
  for (let e = 0; e < enemies.length; e++) {
    const es = mBfs.dist[posToCell(enemies[e].x, enemies[e].y, grid)];
    if (es < minEnemyStep) minEnemyStep = es;
  }

  return minEnemyStep <= myStep && (myStep >= 2 || minEnemyStep < myStep);
}

function evaluateNormalOrFragFire(you, enemies, mem, env, pu, tankR, isFrag) {
  const spd = isFrag ? (pu.fragSpeed || 3.0) : (env.bspd || 3.4);
  const r = isFrag ? (pu.fragR || 4) : 3;
  const wallR = isFrag ? r : 2.5;
  const safe = env.selfSafe || 20;
  const hitR = tankR + r;
  const maxFrames = isFrag ? 65 : (you.bullets >= (env.bmax || 5) - 1 ? 55 : 85);

  const testAngle = (angle) => {
    const m = getMuzzlePos(you, angle, mem);
    let bx = m.x, by = m.y;
    let vx = Math.cos(angle) * spd + (you.vx || 0) * 0.35;
    let vy = Math.sin(angle) * spd + (you.vy || 0) * 0.35;

    let hitEnemyT = Infinity;
    let selfHit = false;

    for (let t = 1; t <= maxFrames; t++) {
      const res = stepBulletSubsteps(bx, by, vx, vy, wallR, mem, 3);
      bx = res.bx; by = res.by; vx = res.vx; vy = res.vy;

      if (t >= safe && Math.hypot(bx - you.x, by - you.y) < hitR + 3.5) {
        selfHit = true;
        break;
      }
      if (hitEnemyT === Infinity) {
        for (let e = 0; e < enemies.length; e++) {
          const en = enemies[e];
          const ex = en.x + en.vx * t * 0.85;
          const ey = en.y + en.vy * t * 0.85;
          if (Math.hypot(bx - ex, by - ey) < hitR + (isFrag ? 8 : 1.5)) {
            hitEnemyT = t;
            break;
          }
        }
      }
      if (hitEnemyT < Infinity && t > hitEnemyT + 15) break;
    }
    return { hit: hitEnemyT < Infinity && !selfHit, t: hitEnemyT };
  };

  const cur = testAngle(you.angle);
  if (cur.hit) {
    return { fireNow: true, bestAimAngle: null };
  }

  const turn = env.turn || 0.055;
  let bestAim = null;
  let bestT = Infinity;
  for (let k = -3; k <= 3; k++) {
    if (k === 0) continue;
    const a = you.angle + k * turn * 2;
    const res = testAngle(a);
    if (res.hit && res.t < bestT) {
      bestT = res.t;
      bestAim = a;
    }
  }
  return { fireNow: false, bestAimAngle: bestAim };
}
