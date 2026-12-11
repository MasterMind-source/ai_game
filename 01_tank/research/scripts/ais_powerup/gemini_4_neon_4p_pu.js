const mem = {
  round: -1,
  map: null,
  enemies: new Map(),
  lastFireFrame: -999,
  lastAction: { up: false, down: false, left: false, right: false, fire: false },
  posHistory: [],
  stuckUntil: -1,
  stuckTarget: null,
  aimCache: { frame: -999, angle: null, score: -1, targetId: null },
  bfsCache: { frame: -999, srcCell: -1, dist: null, next: null }
};

function ai(state) {
  try {
    if (!state || !state.you || !state.you.alive) {
      return { up: false, down: false, left: false, right: false, fire: false };
    }

    const you = state.you;
    const env = state.env;
    const frame = state.frame;
    const aiEvery = env.aiEvery || 4;
    const pu = (env.powerupsEnabled && env.powerups) ? env.powerups : null;

    if (mem.round !== state.round || !mem.map) {
      resetRound(state);
    }

    const map = mem.map;
    const enemies = updateEnemies(state);
    const pickups = (env.powerupsEnabled && state.pickups) ? state.pickups : [];

    // 更新位置历史与卡死检测
    updateStuckState(you, frame, map);

    // 预测场上所有威胁子弹轨迹
    const bulletPreds = predictAllBullets(state, env, pu, map, enemies);

    // 单源 BFS（若未预计算 APSP 则按需更新）
    const myCell = getCellIdx(you.x, you.y, map);
    ensureMyBFS(myCell, map, frame);

    // 优先处理目标选择（道具 / 敌人）
    const goal = selectGoal(state, env, pu, map, enemies, pickups, myCell, bulletPreds);

    // 搜索最佳瞄准角度（节流复用）
    const aimInfo = updateAimInfo(state, env, pu, map, enemies, frame);

    // 决定是否开火（含所有武器安全自检）
    const fireDecision = decideFire(state, env, pu, map, enemies, aimInfo);
    if (fireDecision.fire) {
      mem.lastFireFrame = frame;
    }

    // 计算当前导航航点（带 LOS 跳点）
    const waypoint = computeWaypoint(you, goal, map, myCell);

    // 统一 9 动作评估（躲弹 + 避墙 + 导航 + 瞄准）
    const moveAct = evaluateMoveActions(
      state, env, pu, map, enemies, bulletPreds, waypoint, goal, aimInfo, fireDecision
    );

    const out = {
      up: moveAct.up,
      down: moveAct.down,
      left: moveAct.left,
      right: moveAct.right,
      fire: fireDecision.fire
    };
    mem.lastAction = out;
    return out;
  } catch (e) {
    return { up: false, down: false, left: false, right: false, fire: false };
  }
}

/* ==================== 轮次初始化与地图构建 ==================== */

function resetRound(state) {
  mem.round = state.round;
  mem.enemies.clear();
  mem.lastFireFrame = -999;
  mem.lastAction = { up: false, down: false, left: false, right: false, fire: false };
  mem.posHistory = [];
  mem.stuckUntil = -1;
  mem.stuckTarget = null;
  mem.aimCache = { frame: -999, angle: null, score: -1, targetId: null };
  mem.bfsCache = { frame: -999, srcCell: -1, dist: null, next: null };
  mem.map = buildMapData(state);
}

function buildMapData(state) {
  const arena = state.arena;
  const env = state.env;
  const W = arena.width;
  const H = arena.height;
  const walls = arena.walls || [];
  const tankR = env.tankR || 9;

  // 空间网格（用 arena.cell=40 做精细墙体索引）
  const sgCell = arena.cell || 40;
  const sgCols = Math.ceil(W / sgCell);
  const sgRows = Math.ceil(H / sgCell);
  const sg = new Array(sgCols * sgRows);
  for (let i = 0; i < sg.length; i++) sg[i] = [];

  const pad = tankR + 6;
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    const c0 = Math.max(0, Math.floor((w.x - pad) / sgCell));
    const c1 = Math.min(sgCols - 1, Math.floor((w.x + w.w + pad) / sgCell));
    const r0 = Math.max(0, Math.floor((w.y - pad) / sgCell));
    const r1 = Math.min(sgRows - 1, Math.floor((w.y + w.h + pad) / sgCell));
    for (let r = r0; r <= r1; r++) {
      for (let c = c0; c <= c1; c++) {
        sg[r * sgCols + c].push(w);
      }
    }
  }

  // 寻路网格（按 env.cell）
  const cell = env.cell || 80;
  const cols = Math.max(1, Math.round(W / cell));
  const rows = Math.max(1, Math.round(H / cell));
  const nCells = cols * rows;
  const centers = new Array(nCells);
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      centers[r * cols + c] = {
        x: Math.min(W - tankR - 4, Math.max(tankR + 4, (c + 0.5) * cell)),
        y: Math.min(H - tankR - 4, Math.max(tankR + 4, (r + 0.5) * cell))
      };
    }
  }

  const map = {
    W, H, walls, tankR,
    sgCell, sgCols, sgRows, sg,
    cell, cols, rows, nCells, centers,
    adj: new Array(nCells),
    apspDist: null,
    apspNext: null
  };

  const dirs = [[1, 0], [-1, 0], [0, 1], [0, -1]];
  const sweepR = tankR + 1.5;
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const u = r * cols + c;
      const list = [];
      const cu = centers[u];
      for (let d = 0; d < 4; d++) {
        const nc = c + dirs[d][0];
        const nr = r + dirs[d][1];
        if (nc < 0 || nc >= cols || nr < 0 || nr >= rows) continue;
        const v = nr * cols + nc;
        const cv = centers[v];
        if (hasSweptLOS(cu.x, cu.y, cv.x, cv.y, sweepR, map)) {
          list.push(v);
        }
      }
      map.adj[u] = list;
    }
  }

  // 若格数 <= 100（宽迷宫为 54 格），预计算全源最短路，供追踪弹与目标评估 O(1) 查询
  if (nCells <= 100) {
    const apspDist = new Array(nCells);
    const apspNext = new Array(nCells);
    for (let s = 0; s < nCells; s++) {
      const res = runBFS(s, map);
      apspDist[s] = res.dist;
      apspNext[s] = res.firstStep;
    }
    map.apspDist = apspDist;
    map.apspNext = apspNext;
  }

  return map;
}

function runBFS(src, map) {
  const n = map.nCells;
  const dist = new Int16Array(n);
  const firstStep = new Int16Array(n);
  dist.fill(-1);
  firstStep.fill(-1);
  if (src < 0 || src >= n) return { dist, firstStep };

  const q = new Int16Array(n);
  let head = 0, tail = 0;
  dist[src] = 0;
  firstStep[src] = src;
  q[tail++] = src;

  const adj = map.adj;
  while (head < tail) {
    const u = q[head++];
    const du = dist[u] + 1;
    const nbrs = adj[u];
    for (let i = 0; i < nbrs.length; i++) {
      const v = nbrs[i];
      if (dist[v] === -1) {
        dist[v] = du;
        firstStep[v] = (u === src) ? v : firstStep[u];
        q[tail++] = v;
      }
    }
  }
  return { dist, firstStep };
}

function ensureMyBFS(myCell, map, frame) {
  if (map.apspDist) return;
  if (mem.bfsCache.srcCell === myCell && mem.bfsCache.dist && frame - mem.bfsCache.frame < 12) return;
  const res = runBFS(myCell, map);
  mem.bfsCache = { frame, srcCell: myCell, dist: res.dist, next: res.firstStep };
}

function getCellIdx(x, y, map) {
  const c = Math.max(0, Math.min(map.cols - 1, Math.floor(x / map.cell)));
  const r = Math.max(0, Math.min(map.rows - 1, Math.floor(y / map.cell)));
  return r * map.cols + c;
}

function getGridDist(u, v, map, myCell) {
  if (u === v) return 0;
  if (map.apspDist) {
    const d = map.apspDist[u][v];
    return d >= 0 ? d : 999;
  }
  if (u === myCell && mem.bfsCache.dist) {
    const d = mem.bfsCache.dist[v];
    return d >= 0 ? d : 999;
  }
  const c1 = map.centers[u], c2 = map.centers[v];
  return Math.round((Math.abs(c1.x - c2.x) + Math.abs(c1.y - c2.y)) / map.cell);
}

function getNextCell(u, v, map, myCell) {
  if (u === v) return u;
  if (map.apspNext) {
    const nxt = map.apspNext[u][v];
    return nxt >= 0 ? nxt : u;
  }
  if (u === myCell && mem.bfsCache.next) {
    const nxt = mem.bfsCache.next[v];
    return nxt >= 0 ? nxt : u;
  }
  return u;
}

/* ==================== 几何与物理碰撞工具 ==================== */

function normAngle(a) {
  while (a > Math.PI) a -= Math.PI * 2;
  while (a < -Math.PI) a += Math.PI * 2;
  return a;
}

function angleDiff(a, b) {
  return normAngle(b - a);
}

function getWallsAt(x, y, map) {
  const c = Math.max(0, Math.min(map.sgCols - 1, Math.floor(x / map.sgCell)));
  const r = Math.max(0, Math.min(map.sgRows - 1, Math.floor(y / map.sgCell)));
  return map.sg[r * map.sgCols + c];
}

function circleHitsWall(x, y, r, map) {
  if (x - r < 0 || x + r > map.W || y - r < 0 || y + r > map.H) return true;
  const walls = getWallsAt(x, y, map);
  const r2 = r * r;
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    const nx = x < w.x ? w.x : (x > w.x + w.w ? w.x + w.w : x);
    const ny = y < w.y ? w.y : (y > w.y + w.h ? w.y + w.h : y);
    const dx = x - nx, dy = y - ny;
    if (dx * dx + dy * dy < r2) return true;
  }
  return false;
}

function hasSweptLOS(x1, y1, x2, y2, r, map) {
  const dx = x2 - x1, dy = y2 - y1;
  const dist = Math.hypot(dx, dy);
  const step = Math.max(4, r * 0.7);
  const steps = Math.max(1, Math.ceil(dist / step));
  for (let i = 1; i <= steps; i++) {
    const t = i / steps;
    if (circleHitsWall(x1 + dx * t, y1 + dy * t, r, map)) return false;
  }
  return true;
}

function resolveCircleAABB(cx, cy, r, w) {
  const nx = cx < w.x ? w.x : (cx > w.x + w.w ? w.x + w.w : cx);
  const ny = cy < w.y ? w.y : (cy > w.y + w.h ? w.y + w.h : cy);
  const dx = cx - nx, dy = cy - ny;
  const d2 = dx * dx + dy * dy;
  if (d2 >= r * r) return null;
  if (d2 < 1e-9) {
    const dl = cx - w.x, dr = w.x + w.w - cx;
    const dt = cy - w.y, db = w.y + w.h - cy;
    const m = Math.min(dl, dr, dt, db);
    if (m === dl) return { nx: -1, ny: 0, pen: r + dl };
    if (m === dr) return { nx: 1, ny: 0, pen: r + dr };
    if (m === dt) return { nx: 0, ny: -1, pen: r + dt };
    return { nx: 0, ny: 1, pen: r + db };
  }
  const d = Math.sqrt(d2);
  return { nx: dx / d, ny: dy / d, pen: r - d };
}

function stepTank(tk, up, down, left, right, env, map) {
  const turn = env.turn || 0.055;
  const acc = env.acc || 0.22;
  const fric = env.fric || 0.9;
  const vmax = env.vmax || 2.4;
  const r = env.tankR || 9;

  if (left) tk.angle -= turn;
  if (right) tk.angle += turn;

  const ca = Math.cos(tk.angle), sa = Math.sin(tk.angle);
  if (up) {
    tk.vx += ca * acc;
    tk.vy += sa * acc;
  }
  if (down) {
    tk.vx -= ca * acc;
    tk.vy -= sa * acc;
  }
  tk.vx *= fric;
  tk.vy *= fric;

  const spd2 = tk.vx * tk.vx + tk.vy * tk.vy;
  if (spd2 > vmax * vmax) {
    const s = vmax / Math.sqrt(spd2);
    tk.vx *= s;
    tk.vy *= s;
  }

  tk.x += tk.vx;
  tk.y += tk.vy;

  let hitWall = false;
  if (tk.x < r) { tk.x = r; if (tk.vx < 0) tk.vx *= -0.2; hitWall = true; }
  else if (tk.x > map.W - r) { tk.x = map.W - r; if (tk.vx > 0) tk.vx *= -0.2; hitWall = true; }
  if (tk.y < r) { tk.y = r; if (tk.vy < 0) tk.vy *= -0.2; hitWall = true; }
  else if (tk.y > map.H - r) { tk.y = map.H - r; if (tk.vy > 0) tk.vy *= -0.2; hitWall = true; }

  const walls = getWallsAt(tk.x, tk.y, map);
  for (let i = 0; i < walls.length; i++) {
    const hit = resolveCircleAABB(tk.x, tk.y, r, walls[i]);
    if (hit) {
      tk.x += hit.nx * hit.pen;
      tk.y += hit.ny * hit.pen;
      const dot = tk.vx * hit.nx + tk.vy * hit.ny;
      if (dot < 0) {
        tk.vx -= 1.2 * dot * hit.nx;
        tk.vy -= 1.2 * dot * hit.ny;
      }
      hitWall = true;
    }
  }
  return hitWall;
}

function stepBulletSub(b, rWall, subSteps, map) {
  const inv = 1 / subSteps;
  let bounced = false;
  for (let s = 0; s < subSteps; s++) {
    b.x += b.vx * inv;
    b.y += b.vy * inv;

    if (b.x < rWall) { b.x = rWall; if (b.vx < 0) b.vx = -b.vx; bounced = true; }
    else if (b.x > map.W - rWall) { b.x = map.W - rWall; if (b.vx > 0) b.vx = -b.vx; bounced = true; }
    if (b.y < rWall) { b.y = rWall; if (b.vy < 0) b.vy = -b.vy; bounced = true; }
    else if (b.y > map.H - rWall) { b.y = map.H - rWall; if (b.vy > 0) b.vy = -b.vy; bounced = true; }

    const walls = getWallsAt(b.x, b.y, map);
    for (let i = 0; i < walls.length; i++) {
      const hit = resolveCircleAABB(b.x, b.y, rWall, walls[i]);
      if (hit) {
        b.x += hit.nx * hit.pen;
        b.y += hit.ny * hit.pen;
        const dot = b.vx * hit.nx + b.vy * hit.ny;
        if (dot < 0) {
          b.vx -= 2 * dot * hit.nx;
          b.vy -= 2 * dot * hit.ny;
        }
        bounced = true;
      }
    }
  }
  return bounced;
}

function getMuzzlePos(x, y, angle, rWall, map) {
  const ca = Math.cos(angle), sa = Math.sin(angle);
  const maxLen = 12;
  let px = x, py = y;
  for (let d = 2; d <= maxLen; d += 2) {
    const tx = x + ca * d;
    const ty = y + sa * d;
    if (circleHitsWall(tx, ty, rWall + 0.5, map)) break;
    px = tx;
    py = ty;
  }
  return { x: px, y: py };
}

/* ==================== 敌人状态追踪 ==================== */

function updateEnemies(state) {
  const frame = state.frame;
  const aliveList = [];
  const seen = new Set();

  for (let i = 0; i < state.tanks.length; i++) {
    const t = state.tanks[i];
    if (t.isYou || !t.alive) continue;
    seen.add(t.id);
    const prev = mem.enemies.get(t.id);
    let vx = 0, vy = 0;
    if (prev && frame > prev.frame && frame - prev.frame <= 12) {
      const df = frame - prev.frame;
      const nvx = (t.x - prev.x) / df;
      const nvy = (t.y - prev.y) / df;
      vx = prev.vx * 0.35 + nvx * 0.65;
      vy = prev.vy * 0.35 + nvy * 0.65;
    }
    const rec = {
      id: t.id, x: t.x, y: t.y, angle: t.angle,
      vx, vy, frame, weapon: t.weapon, shield: t.shield || 0
    };
    mem.enemies.set(t.id, rec);
    aliveList.push(rec);
  }

  for (const key of mem.enemies.keys()) {
    if (!seen.has(key)) mem.enemies.delete(key);
  }
  return aliveList;
}

function predictEnemyPos(e, frames, map) {
  const f = Math.min(frames, 24);
  const decay = 1 - Math.min(0.45, f * 0.015);
  let x = e.x + e.vx * f * decay;
  let y = e.y + e.vy * f * decay;
  if (circleHitsWall(x, y, map.tankR, map)) {
    x = e.x + e.vx * f * 0.35;
    y = e.y + e.vy * f * 0.35;
    if (circleHitsWall(x, y, map.tankR, map)) {
      return { x: e.x, y: e.y };
    }
  }
  return { x, y };
}

/* ==================== 卡死检测 ==================== */

function updateStuckState(you, frame, map) {
  mem.posHistory.push({ frame, x: you.x, y: you.y });
  while (mem.posHistory.length > 0 && frame - mem.posHistory[0].frame > 64) {
    mem.posHistory.shift();
  }
  if (frame < mem.stuckUntil) return;

  if (mem.posHistory.length >= 12) {
    const old = mem.posHistory[0];
    if (frame - old.frame >= 52) {
      const d = Math.hypot(you.x - old.x, you.y - old.y);
      if (d < 13) {
        mem.stuckUntil = frame + 24;
        const myCell = getCellIdx(you.x, you.y, map);
        const nbrs = map.adj[myCell];
        if (nbrs && nbrs.length > 0) {
          const pick = nbrs[Math.floor((frame / 4) % nbrs.length)];
          mem.stuckTarget = map.centers[pick];
        } else {
          mem.stuckTarget = map.centers[myCell];
        }
      }
    }
  }
}

/* ==================== 场上子弹轨迹预测（躲弹核心） ==================== */

function predictAllBullets(state, env, pu, map, enemies) {
  const you = state.you;
  const bullets = state.bullets || [];
  const horizon = 44;
  const preds = [];
  const tankR = env.tankR || 9;
  const defaultSelfSafe = env.selfSafe || 20;
  const sgSelfSafe = pu ? (pu.shotgunSelfSafe || 16) : 16;
  const hArmAge = pu ? (pu.homingArmAge || 36) : 36;
  const hTurn = pu ? (pu.homingTurn || 0.085) : 0.085;
  const hSpd = pu ? (pu.homingSpeed || 2.9) : 2.9;

  for (let i = 0; i < bullets.length; i++) {
    const b = bullets[i];
    const spd = Math.hypot(b.vx, b.vy);
    const maxReach = spd * horizon + 95;
    const distNow = Math.hypot(b.x - you.x, b.y - you.y);
    if (distNow > maxReach && b.kind !== 'homing') continue;

    let safeAge = 0;
    if (b.owner === you.id) {
      if (b.kind === 'normal' || b.kind === 'frag') safeAge = defaultSelfSafe;
      else if (b.kind === 'shotgun') safeAge = sgSelfSafe;
      else if (b.kind === 'homing') safeAge = hArmAge;
      else if (b.kind === 'shrapnel') safeAge = 0;
    }

    const sim = { x: b.x, y: b.y, vx: b.vx, vy: b.vy };
    const rWall = Math.min(b.r || 2.5, 2.5);
    const maxSteps = Math.min(horizon, Math.max(1, Math.ceil(b.life)));
    const xs = new Float32Array(maxSteps + 1);
    const ys = new Float32Array(maxSteps + 1);
    const active = new Uint8Array(maxSteps + 1);

    xs[0] = sim.x;
    ys[0] = sim.y;
    active[0] = (b.age >= safeAge) ? 1 : 0;

    // 追踪弹是否锁定自己或即将锁定自己
    let homingAtMe = (b.kind === 'homing' && b.targetId === you.id);
    if (b.kind === 'homing' && b.age < hArmAge && !homingAtMe) {
      // 若距离自己最近，保守按锁定自己处理
      homingAtMe = isMeClosestToPoint(b.x, b.y, you, enemies, map);
    }

    for (let t = 1; t <= maxSteps; t++) {
      const ageT = b.age + t;
      if (b.kind === 'homing' && ageT >= hArmAge && homingAtMe) {
        // 简单朝向自己转向预测
        const curAng = Math.atan2(sim.vy, sim.vx);
        const desAng = getHomingSteerAngle(sim.x, sim.y, you.x, you.y, map);
        const diff = angleDiff(curAng, desAng);
        const newAng = curAng + Math.max(-hTurn, Math.min(hTurn, diff));
        const sp = spd > 0.1 ? spd : hSpd;
        sim.vx = Math.cos(newAng) * sp;
        sim.vy = Math.sin(newAng) * sp;
      }
      stepBulletSub(sim, rWall, 2, map);
      xs[t] = sim.x;
      ys[t] = sim.y;
      active[t] = (ageT >= safeAge) ? 1 : 0;
    }

    preds.push({
      b, xs, ys, active, len: maxSteps,
      hitR: tankR + (b.r || 3),
      homingAtMe
    });
  }
  return preds;
}

function getHomingSteerAngle(bx, by, tx, ty, map) {
  if (hasSweptLOS(bx, by, tx, ty, 3, map)) {
    return Math.atan2(ty - by, tx - bx);
  }
  const bc = getCellIdx(bx, by, map);
  const tc = getCellIdx(tx, ty, map);
  const nxt = getNextCell(bc, tc, map, -1);
  if (nxt !== bc) {
    const c = map.centers[nxt];
    return Math.atan2(c.y - by, c.x - bx);
  }
  return Math.atan2(ty - by, tx - bx);
}

function isMeClosestToPoint(px, py, you, enemies, map) {
  const pc = getCellIdx(px, py, map);
  const myCell = getCellIdx(you.x, you.y, map);
  const myD = getGridDist(pc, myCell, map, myCell);
  const myE = Math.hypot(you.x - px, you.y - py);
  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    const ec = getCellIdx(e.x, e.y, map);
    const ed = getGridDist(pc, ec, map, myCell);
    if (ed < myD) return false;
    if (ed === myD && Math.hypot(e.x - px, e.y - py) < myE - 8) return false;
  }
  return true;
}

/* ==================== 激光射线精准模拟 ==================== */

function castLaser(startX, startY, angle, state, env, pu, map, enemies) {
  const maxBounces = pu ? (pu.laserMaxBounces != null ? pu.laserMaxBounces : 4) : 4;
  const maxRange = pu ? (pu.laserMaxRange || 900) : 900;
  const hitDist = pu ? (pu.laserHitDist || 11) : 11;
  const selfHitDist = hitDist + 2.5;
  const you = state.you;

  const muzzle = getMuzzlePos(startX, startY, angle, 2.5, map);
  let ox = muzzle.x, oy = muzzle.y;
  let dx = Math.cos(angle), dy = Math.sin(angle);
  let rem = maxRange;

  for (let bounce = 0; bounce <= maxBounces && rem > 1; bounce++) {
    // 1. 求与所有墙及边界的最近交点
    let bestT = rem;
    let hitNx = 0, hitNy = 0;
    let hitWall = false;

    if (dx < -1e-7) {
      const t = (0 - ox) / dx;
      if (t > 1e-3 && t < bestT) { bestT = t; hitNx = 1; hitNy = 0; hitWall = true; }
    } else if (dx > 1e-7) {
      const t = (map.W - ox) / dx;
      if (t > 1e-3 && t < bestT) { bestT = t; hitNx = -1; hitNy = 0; hitWall = true; }
    }
    if (dy < -1e-7) {
      const t = (0 - oy) / dy;
      if (t > 1e-3 && t < bestT) { bestT = t; hitNx = 0; hitNy = 1; hitWall = true; }
    } else if (dy > 1e-7) {
      const t = (map.H - oy) / dy;
      if (t > 1e-3 && t < bestT) { bestT = t; hitNx = 0; hitNy = -1; hitWall = true; }
    }

    const walls = map.walls;
    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      const res = rayAABB(ox, oy, dx, dy, w, bestT);
      if (res && res.t < bestT) {
        bestT = res.t;
        hitNx = res.nx;
        hitNy = res.ny;
        hitWall = true;
      }
    }

    // 2. 检查本段射线是否命中自己（仅 bounce >= 1）和敌人
    let selfT = Infinity;
    if (bounce >= 1) {
      const st = rayCircle(ox, oy, dx, dy, you.x, you.y, selfHitDist, bestT);
      if (st !== null) selfT = st;
    }

    let enemyT = Infinity;
    let hitEnemy = null;
    for (let i = 0; i < enemies.length; i++) {
      const e = enemies[i];
      const et = rayCircle(ox, oy, dx, dy, e.x, e.y, hitDist - 1.2, bestT);
      if (et !== null && et < enemyT) {
        enemyT = et;
        hitEnemy = e;
      }
    }

    if (selfT <= enemyT && selfT < Infinity) {
      return { hitSelf: true, hitEnemy: null, bounces: bounce, dist: maxRange - rem + selfT };
    }
    if (hitEnemy) {
      return { hitSelf: false, hitEnemy, bounces: bounce, dist: maxRange - rem + enemyT };
    }

    if (!hitWall) break;
    ox += dx * bestT + hitNx * 0.05;
    oy += dy * bestT + hitNy * 0.05;
    const dot = dx * hitNx + dy * hitNy;
    dx -= 2 * dot * hitNx;
    dy -= 2 * dot * hitNy;
    rem -= bestT;
  }

  return { hitSelf: false, hitEnemy: null, bounces: maxBounces, dist: maxRange };
}

function rayAABB(ox, oy, dx, dy, w, maxT) {
  let tmin = 1e-4, tmax = maxT;
  let nx = 0, ny = 0;

  if (Math.abs(dx) < 1e-8) {
    if (ox < w.x || ox > w.x + w.w) return null;
  } else {
    const inv = 1 / dx;
    let t1 = (w.x - ox) * inv;
    let t2 = (w.x + w.w - ox) * inv;
    let snx = -1;
    if (t1 > t2) { const tmp = t1; t1 = t2; t2 = tmp; snx = 1; }
    if (t1 > tmin) { tmin = t1; nx = snx; ny = 0; }
    if (t2 < tmax) tmax = t2;
    if (tmin > tmax) return null;
  }

  if (Math.abs(dy) < 1e-8) {
    if (oy < w.y || oy > w.y + w.h) return null;
  } else {
    const inv = 1 / dy;
    let t1 = (w.y - oy) * inv;
    let t2 = (w.y + w.h - oy) * inv;
    let sny = -1;
    if (t1 > t2) { const tmp = t1; t1 = t2; t2 = tmp; sny = 1; }
    if (t1 > tmin) { tmin = t1; nx = 0; ny = sny; }
    if (t2 < tmax) tmax = t2;
    if (tmin > tmax) return null;
  }

  if (tmin < maxT && tmin > 1e-4) return { t: tmin, nx, ny };
  return null;
}

function rayCircle(ox, oy, dx, dy, cx, cy, r, maxT) {
  const fx = cx - ox, fy = cy - oy;
  const proj = fx * dx + fy * dy;
  const clamped = Math.max(0, Math.min(maxT, proj));
  const px = ox + dx * clamped - cx;
  const py = oy + dy * clamped - cy;
  const d2 = px * px + py * py;
  if (d2 >= r * r) return null;
  const halfChord = Math.sqrt(Math.max(0, r * r - d2));
  const tHit = Math.max(0, clamped - halfChord);
  return tHit <= maxT ? tHit : null;
}

/* ==================== 弹道模拟（普通弹/散弹/破片/追踪） ==================== */

function simProjectileShot(you, angle, speed, inheritVel, r, selfSafe, maxFrames, map, enemies, allowNearEnemy) {
  const muzzle = getMuzzlePos(you.x, you.y, angle, Math.min(r, 2.5), map);
  const b = {
    x: muzzle.x,
    y: muzzle.y,
    vx: Math.cos(angle) * speed + you.vx * inheritVel,
    vy: Math.sin(angle) * speed + you.vy * inheritVel
  };
  const rWall = Math.min(r, 2.5);
  const hitR = (map.tankR || 9) + r - 0.8;
  const hitR2 = hitR * hitR;
  const selfDangerR2 = (map.tankR + r + 10) * (map.tankR + r + 10);

  let hitEnemy = null;
  let hitFrame = 999;
  let nearEnemy = null;
  let nearFrame = 999;
  let minNearDist = Infinity;
  let bounces = 0;
  let selfDanger = false;

  for (let t = 1; t <= maxFrames; t++) {
    if (stepBulletSub(b, rWall, 2, map)) bounces++;

    // 检查反弹伤己
    if (t >= selfSafe && t <= 90) {
      const sdx = b.x - (you.x + you.vx * Math.min(t, 6) * 0.5);
      const sdy = b.y - (you.y + you.vy * Math.min(t, 6) * 0.5);
      if (sdx * sdx + sdy * sdy < selfDangerR2) {
        selfDanger = true;
        if (!hitEnemy) break;
      }
    }

    if (!hitEnemy) {
      for (let i = 0; i < enemies.length; i++) {
        const e = enemies[i];
        const ep = predictEnemyPos(e, t, map);
        const dx = b.x - ep.x, dy = b.y - ep.y;
        const d2 = dx * dx + dy * dy;
        if (d2 < hitR2) {
          hitEnemy = e;
          hitFrame = t;
          break;
        }
        if (allowNearEnemy && d2 < 65 * 65 && t >= 10) {
          const d = Math.sqrt(d2);
          if (d < minNearDist && Math.hypot(b.x - you.x, b.y - you.y) > 75) {
            minNearDist = d;
            nearEnemy = e;
            nearFrame = t;
          }
        }
      }
    }
    if (hitEnemy && t >= Math.min(maxFrames, Math.max(hitFrame + 16, selfSafe + 10))) break;
  }

  return { hitEnemy, hitFrame, nearEnemy, nearFrame, minNearDist, bounces, selfDanger };
}

function evalFragDetonate(you, fragB, env, pu, map, enemies) {
  const count = pu ? (pu.shrapnelCount || 8) : 8;
  const spd = pu ? (pu.shrapnelSpeed || 4.6) : 4.6;
  const life = pu ? (pu.shrapnelLife || 90) : 90;
  const r = pu ? (pu.shrapnelR || 2.5) : 2.5;
  const baseAng = Math.atan2(fragB.vy, fragB.vx);
  const tankR = env.tankR || 9;
  const selfR2 = (tankR + r + 8) * (tankR + r + 8);
  const enemyR2 = (tankR + r + 1.5) * (tankR + r + 1.5);

  const distToMe = Math.hypot(fragB.x - you.x, fragB.y - you.y);
  if (distToMe < 42 && (you.shield || 0) <= 0) {
    return { shouldDetonate: false };
  }

  let enemyHits = 0;
  let selfThreat = false;
  const maxSim = Math.min(life, 42);

  for (let k = 0; k < count; k++) {
    const ang = baseAng + (k * Math.PI * 2) / count;
    const sh = {
      x: fragB.x, y: fragB.y,
      vx: Math.cos(ang) * spd,
      vy: Math.sin(ang) * spd
    };
    let hitE = false;
    for (let t = 1; t <= maxSim; t++) {
      stepBulletSub(sh, r, 2, map);
      // 破片第 0 帧即伤己
      if (t <= 32) {
        const mdx = sh.x - (you.x + you.vx * Math.min(t, 4));
        const mdy = sh.y - (you.y + you.vy * Math.min(t, 4));
        if (mdx * mdx + mdy * mdy < selfR2) {
          selfThreat = true;
          break;
        }
      }
      if (!hitE) {
        for (let i = 0; i < enemies.length; i++) {
          const ep = predictEnemyPos(enemies[i], t, map);
          const dx = sh.x - ep.x, dy = sh.y - ep.y;
          if (dx * dx + dy * dy < enemyR2) {
            hitE = true;
            enemyHits++;
            break;
          }
        }
      }
    }
    if (selfThreat) break;
  }

  if (selfThreat && (you.shield || 0) <= 0) {
    return { shouldDetonate: false };
  }
  return { shouldDetonate: enemyHits > 0 && (!selfThreat || enemyHits >= 2) };
}

function evalHomingShot(you, angle, env, pu, map, enemies) {
  if (enemies.length === 0) return { ok: false, score: -999 };
  const spd = pu ? (pu.homingSpeed || 2.9) : 2.9;
  const armAge = pu ? (pu.homingArmAge || 36) : 36;
  const r = pu ? (pu.homingR || 3.5) : 3.5;

  const muzzle = getMuzzlePos(you.x, you.y, angle, 2.5, map);
  const b = { x: muzzle.x, y: muzzle.y, vx: Math.cos(angle) * spd, vy: Math.sin(angle) * spd };

  for (let t = 1; t <= armAge; t++) {
    stepBulletSub(b, 2.5, 2, map);
  }

  // 检查第 36 帧解锁时，谁离导弹最近（含自己）
  const bc = getCellIdx(b.x, b.y, map);
  const myCell = getCellIdx(you.x, you.y, map);
  const myGridD = getGridDist(bc, myCell, map, myCell);
  const myEuclidD = Math.hypot(you.x - b.x, you.y - b.y);

  let bestEnemyGridD = 999;
  let bestEnemyEuclidD = Infinity;
  for (let i = 0; i < enemies.length; i++) {
    const ep = predictEnemyPos(enemies[i], 20, map);
    const ec = getCellIdx(ep.x, ep.y, map);
    const gd = getGridDist(bc, ec, map, myCell);
    const ed = Math.hypot(ep.x - b.x, ep.y - b.y);
    if (gd < bestEnemyGridD || (gd === bestEnemyGridD && ed < bestEnemyEuclidD)) {
      bestEnemyGridD = gd;
      bestEnemyEuclidD = ed;
    }
  }

  // 严防回头咬自己：必须确保敌人比自己明显更近
  if (myEuclidD < 65) return { ok: false, score: -999 };
  if (bestEnemyGridD > myGridD) return { ok: false, score: -999 };
  if (bestEnemyGridD === myGridD && bestEnemyEuclidD >= myEuclidD - 35) {
    return { ok: false, score: -999 };
  }

  const score = 100 - bestEnemyGridD * 15 - bestEnemyEuclidD * 0.12 + myEuclidD * 0.1;
  return { ok: true, score };
}

function evalShotgunShot(you, angle, env, pu, map, enemies) {
  const spread = (pu && pu.shotgunSpread) ? pu.shotgunSpread : [-0.24, -0.12, 0, 0.12, 0.24];
  const spd = pu ? (pu.shotgunSpeed || 4.2) : 4.2;
  const inh = pu ? (pu.shotgunInheritVel != null ? pu.shotgunInheritVel : 0.25) : 0.25;
  const life = pu ? (pu.shotgunLife || 135) : 135;
  const r = pu ? (pu.shotgunR || 2.5) : 2.5;
  const selfSafe = pu ? (pu.shotgunSelfSafe || 16) : 16;

  let hits = 0;
  let minHitFrame = 999;
  let selfDangerCount = 0;

  for (let i = 0; i < spread.length; i++) {
    const res = simProjectileShot(
      you, angle + spread[i], spd, inh, r, selfSafe, Math.min(life, 65), map, enemies, false
    );
    if (res.hitEnemy) {
      hits++;
      if (res.hitFrame < minHitFrame) minHitFrame = res.hitFrame;
    }
    if (res.selfDanger) selfDangerCount++;
  }

  // 窄道防自封：若 >=2 颗折返贴脸且无护盾，禁止发射
  if (selfDangerCount >= 2 && (you.shield || 0) <= 0) {
    return { ok: false, hits: 0, score: -999 };
  }
  if (hits === 0) return { ok: false, hits: 0, score: -999 };
  const score = hits * 40 - minHitFrame * 1.2 - selfDangerCount * 25;
  return { ok: true, hits, minHitFrame, score };
}

/* ==================== 最佳瞄准角搜索与开火决策 ==================== */

function updateAimInfo(state, env, pu, map, enemies, frame) {
  const you = state.you;
  if (enemies.length === 0) {
    return { angle: null, score: -1, weaponType: null };
  }

  const wType = you.weapon ? you.weapon.type : 'normal';
  const interval = (wType === 'laser') ? 4 : 12;

  if (
    mem.aimCache.angle !== null &&
    mem.aimCache.weaponType === wType &&
    frame - mem.aimCache.frame < interval
  ) {
    return mem.aimCache;
  }

  let bestAngle = null;
  let bestScore = -1;

  // 先生成候选角度：朝向每个敌人的预测角 + 均匀扫描角
  const cands = [];
  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    const dist = Math.hypot(e.x - you.x, e.y - you.y);
    const leadT = Math.min(24, dist / (env.bspd || 3.4));
    const ep = predictEnemyPos(e, leadT, map);
    const direct = Math.atan2(ep.y - you.y, ep.x - you.x);
    cands.push(direct, direct - 0.08, direct + 0.08);
  }

  const scanN = (wType === 'laser') ? 48 : 24;
  for (let i = 0; i < scanN; i++) {
    cands.push(-Math.PI + (i * Math.PI * 2) / scanN);
  }

  if (wType === 'laser') {
    for (let i = 0; i < cands.length; i++) {
      const ang = normAngle(cands[i]);
      const res = castLaser(you.x, you.y, ang, state, env, pu, map, enemies);
      if (!res.hitSelf && res.hitEnemy) {
        const turnCost = Math.abs(angleDiff(you.angle, ang));
        const sc = 120 - turnCost * 25 - res.bounces * 8 - (res.hitEnemy.shield > 0 ? 10 : 0);
        if (sc > bestScore) { bestScore = sc; bestAngle = ang; }
      }
    }
  } else if (wType === 'homing') {
    for (let i = 0; i < cands.length; i += 2) {
      const ang = normAngle(cands[i]);
      const res = evalHomingShot(you, ang, env, pu, map, enemies);
      if (res.ok) {
        const turnCost = Math.abs(angleDiff(you.angle, ang));
        const sc = res.score - turnCost * 18;
        if (sc > bestScore) { bestScore = sc; bestAngle = ang; }
      }
    }
  } else if (wType === 'shotgun') {
    for (let i = 0; i < cands.length; i += 2) {
      const ang = normAngle(cands[i]);
      const res = evalShotgunShot(you, ang, env, pu, map, enemies);
      if (res.ok) {
        const turnCost = Math.abs(angleDiff(you.angle, ang));
        const sc = res.score - turnCost * 20;
        if (sc > bestScore) { bestScore = sc; bestAngle = ang; }
      }
    }
  } else if (wType === 'frag' && !you.weapon.armed) {
    const fSpd = pu ? (pu.fragSpeed || 3.0) : 3.0;
    const fR = pu ? (pu.fragR || 4) : 4;
    for (let i = 0; i < cands.length; i += 2) {
      const ang = normAngle(cands[i]);
      const res = simProjectileShot(you, ang, fSpd, 0.35, fR, 20, 85, map, enemies, true);
      if (!res.selfDanger && (res.hitEnemy || res.nearEnemy)) {
        const turnCost = Math.abs(angleDiff(you.angle, ang));
        const base = res.hitEnemy ? (100 - res.hitFrame * 0.8) : (75 - res.nearFrame * 0.6 - res.minNearDist * 0.4);
        const sc = base - turnCost * 22;
        if (sc > bestScore) { bestScore = sc; bestAngle = ang; }
      }
    }
  } else if (wType === 'normal') {
    const bSpd = env.bspd || 3.4;
    const selfSafe = env.selfSafe || 20;
    for (let i = 0; i < cands.length; i++) {
      const ang = normAngle(cands[i]);
      const res = simProjectileShot(you, ang, bSpd, 0.35, 3, selfSafe, 90, map, enemies, false);
      if (!res.selfDanger && res.hitEnemy) {
        const turnCost = Math.abs(angleDiff(you.angle, ang));
        const sc = 95 - res.hitFrame * 0.9 - res.bounces * 10 - turnCost * 28 - (res.hitEnemy.shield > 0 ? 8 : 0);
        if (sc > bestScore) { bestScore = sc; bestAngle = ang; }
      }
    }
  }

  mem.aimCache = { frame, angle: bestAngle, score: bestScore, weaponType: wType };
  return mem.aimCache;
}

function decideFire(state, env, pu, map, enemies, aimInfo) {
  const you = state.you;
  const frame = state.frame;
  const fcool = env.fcool || 10;
  const aiEvery = env.aiEvery || 4;

  // 1. 若手持 frag 且已发射母弹（armed），严格控制手动引爆，严禁误炸！
  if (you.weapon && you.weapon.type === 'frag' && you.weapon.armed) {
    const minAge = pu ? (pu.fragDetonateMinAge || 8) : 8;
    // 只有当前帧已达到可引爆年龄才评估，避免提前 1~3 帧按住 fire 导致第 8 帧贴脸炸
    if (you.weapon.armAge < minAge) {
      return { fire: false, reason: 'frag_wait' };
    }
    const bullets = state.bullets || [];
    let fragB = null;
    for (let i = 0; i < bullets.length; i++) {
      if (bullets[i].id === you.weapon.projectileId) {
        fragB = bullets[i];
        break;
      }
    }
    if (!fragB) return { fire: false, reason: 'frag_missing' };
    const det = evalFragDetonate(you, fragB, env, pu, map, enemies);
    return { fire: det.shouldDetonate, reason: 'frag_det' };
  }

  if (enemies.length === 0) return { fire: false, reason: 'no_enemy' };

  // 2. 冷却检查（主动武器不占普通弹容，但仍遵守开火冷却）
  if (frame - mem.lastFireFrame < fcool) {
    return { fire: false, reason: 'cool' };
  }

  // 3. 激光：当前角度瞬发必中且不自杀
  if (you.weapon && you.weapon.type === 'laser') {
    const res = castLaser(you.x, you.y, you.angle, state, env, pu, map, enemies);
    if (!res.hitSelf && res.hitEnemy) {
      return { fire: true, reason: 'laser' };
    }
    return { fire: false, reason: 'laser_aim' };
  }

  // 4. 追踪导弹
  if (you.weapon && you.weapon.type === 'homing') {
    const res = evalHomingShot(you, you.angle, env, pu, map, enemies);
    if (res.ok && res.score > 20) {
      return { fire: true, reason: 'homing' };
    }
    return { fire: false, reason: 'homing_aim' };
  }

  // 5. 五连散弹
  if (you.weapon && you.weapon.type === 'shotgun') {
    const res = evalShotgunShot(you, you.angle, env, pu, map, enemies);
    if (res.ok && (res.hits >= 2 || res.minHitFrame <= 36)) {
      return { fire: true, reason: 'shotgun' };
    }
    return { fire: false, reason: 'shotgun_aim' };
  }

  // 6. 破片母弹发射
  if (you.weapon && you.weapon.type === 'frag' && !you.weapon.armed) {
    const fSpd = pu ? (pu.fragSpeed || 3.0) : 3.0;
    const fR = pu ? (pu.fragR || 4) : 4;
    const res = simProjectileShot(you, you.angle, fSpd, 0.35, fR, 20, 85, map, enemies, true);
    if (!res.selfDanger && (res.hitEnemy || (res.nearEnemy && res.minNearDist < 55))) {
      return { fire: true, reason: 'frag_launch' };
    }
    return { fire: false, reason: 'frag_aim' };
  }

  // 7. 普通弹
  const bmax = env.bmax || 5;
  if (you.bullets >= bmax) return { fire: false, reason: 'bmax' };

  const bSpd = env.bspd || 3.4;
  const selfSafe = env.selfSafe || 20;
  const maxSim = (you.bullets >= bmax - 1) ? 55 : 95;
  const res = simProjectileShot(you, you.angle, bSpd, 0.35, 3, selfSafe, maxSim, map, enemies, false);
  if (!res.selfDanger && res.hitEnemy) {
    // 弹容紧张时只打高把握弹
    if (you.bullets >= bmax - 1 && (res.bounces > 1 || res.hitFrame > 45)) {
      return { fire: false, reason: 'save_ammo' };
    }
    return { fire: true, reason: 'normal' };
  }

  return { fire: false, reason: 'none' };
}

/* ==================== 战术目标选择与寻路 ==================== */

function selectGoal(state, env, pu, map, enemies, pickups, myCell, bulletPreds) {
  const you = state.you;

  // 若处于脱困模式，优先去脱困航点
  if (state.frame < mem.stuckUntil && mem.stuckTarget) {
    return { type: 'unstuck', x: mem.stuckTarget.x, y: mem.stuckTarget.y, idealDist: 10 };
  }

  // 1. 评估地上道具（无主动武器时抢主动武器，无护盾时抢护盾）
  let bestPickup = null;
  let bestPickupScore = 0;

  if (pickups.length > 0) {
    for (let i = 0; i < pickups.length; i++) {
      const p = pickups[i];
      if (p.type === 'shield') {
        if ((you.shield || 0) > 0) continue;
      } else {
        // 手握主动武器时不盲目追其他主动道具
        if (you.weapon !== null) continue;
      }

      const pc = getCellIdx(p.x, p.y, map);
      const myD = getGridDist(myCell, pc, map, myCell);
      if (myD >= 900) continue;

      // 计算最近敌人到该道具的距离
      let minEnemyD = 999;
      for (let j = 0; j < enemies.length; j++) {
        const ec = getCellIdx(enemies[j].x, enemies[j].y, map);
        const ed = getGridDist(ec, pc, map, myCell);
        if (ed < minEnemyD) minEnemyD = ed;
      }

      let baseVal = 65;
      if (p.type === 'shield') baseVal = 95;
      else if (p.type === 'laser') baseVal = 92;
      else if (p.type === 'homing') baseVal = 88;
      else if (p.type === 'shotgun') baseVal = 78;
      else if (p.type === 'frag') baseVal = 76;

      // 道具快消失且来不及拿则放弃
      const estFrames = (myD * map.cell) / (env.vmax || 2.4);
      if (p.life < estFrames + 25) continue;

      let sc = baseVal - myD * 14;
      if (myD <= minEnemyD) sc += 15;
      else if (myD > minEnemyD + 1) sc -= 25;

      if (sc > bestPickupScore) {
        bestPickupScore = sc;
        bestPickup = p;
      }
    }
  }

  // 2. 评估敌人目标
  let bestEnemy = null;
  let bestEnemyScore = -9999;
  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    const ec = getCellIdx(e.x, e.y, map);
    const gd = getGridDist(myCell, ec, map, myCell);
    const ed = Math.hypot(e.x - you.x, e.y - you.y);
    let sc = 100 - gd * 16 - ed * 0.08;
    if (e.shield > 0) sc -= 12;
    if (sc > bestEnemyScore) {
      bestEnemyScore = sc;
      bestEnemy = e;
    }
  }

  // 若最近敌人非常贴脸，先应对敌人而不是转身抢远道具
  const enemyVeryClose = bestEnemy && Math.hypot(bestEnemy.x - you.x, bestEnemy.y - you.y) < 115;
  if (bestPickup && bestPickupScore > 32 && (!enemyVeryClose || bestPickup.type === 'shield')) {
    return { type: 'pickup', x: bestPickup.x, y: bestPickup.y, idealDist: 0, pickup: bestPickup };
  }

  if (bestEnemy) {
    let idealDist = 155;
    if (you.weapon) {
      if (you.weapon.type === 'shotgun') idealDist = 105;
      else if (you.weapon.type === 'homing') idealDist = 210;
      else if (you.weapon.type === 'laser') idealDist = 180;
      else if (you.weapon.type === 'frag') idealDist = 165;
    }
    return { type: 'enemy', x: bestEnemy.x, y: bestEnemy.y, idealDist, enemy: bestEnemy };
  }

  return { type: 'center', x: map.W * 0.5, y: map.H * 0.5, idealDist: 20 };
}

function computeWaypoint(you, goal, map, myCell) {
  const gx = goal.x, gy = goal.y;
  const sweepR = (map.tankR || 9) + 1.5;

  if (hasSweptLOS(you.x, you.y, gx, gy, sweepR, map)) {
    return { x: gx, y: gy };
  }

  const goalCell = getCellIdx(gx, gy, map);
  if (goalCell === myCell) return { x: gx, y: gy };

  // 构建格子路径并跳过视线可达的中间航点
  const path = [];
  let cur = myCell;
  for (let step = 0; step < 16 && cur !== goalCell; step++) {
    const nxt = getNextCell(cur, goalCell, map, myCell);
    if (nxt === cur || nxt < 0) break;
    path.push(nxt);
    cur = nxt;
  }

  if (path.length === 0) return { x: gx, y: gy };

  // 从远到近找最远视线可达的航点
  for (let i = Math.min(path.length - 1, 5); i >= 0; i--) {
    const pt = map.centers[path[i]];
    if (hasSweptLOS(you.x, you.y, pt.x, pt.y, sweepR, map)) {
      return pt;
    }
  }

  return map.centers[path[0]];
}

/* ==================== 统一 9 动作评估（躲弹 + 导航 + 瞄准） ==================== */

function evaluateMoveActions(state, env, pu, map, enemies, bulletPreds, waypoint, goal, aimInfo, fireDecision) {
  const you = state.you;
  const aiEvery = env.aiEvery || 4;
  const hasShield = (you.shield || 0) > 0;
  const dangerScale = hasShield ? 0.72 : 1.0;

  // 9 种基础动作组合
  const actions = [
    { up: true,  down: false, left: false, right: false },
    { up: true,  down: false, left: true,  right: false },
    { up: true,  down: false, left: false, right: true  },
    { up: false, down: false, left: false, right: false },
    { up: false, down: false, left: true,  right: false },
    { up: false, down: false, left: false, right: true  },
    { up: false, down: true,  left: false, right: false },
    { up: false, down: true,  left: true,  right: false },
    { up: false, down: true,  left: false, right: true  }
  ];

  // 判断当前是否处于高价值瞄准窗口
  const wantAim = (
    aimInfo.angle !== null &&
    aimInfo.score > 30 &&
    goal.type !== 'unstuck' &&
    (
      (you.weapon && you.weapon.type === 'laser') ||
      Math.abs(angleDiff(you.angle, aimInfo.angle)) < 0.85
    )
  );

  // 检测附近敌方 frag 母弹（防空爆）
  const enemyFrags = [];
  for (let i = 0; i < bulletPreds.length; i++) {
    const bp = bulletPreds[i];
    if (bp.b.kind === 'frag' && bp.b.owner !== you.id) {
      enemyFrags.push(bp.b);
    }
  }

  let bestAct = actions[0];
  let bestTotal = -Infinity;

  const simHorizon = 28;
  const curDistToGoal = Math.hypot(goal.x - you.x, goal.y - you.y);
  const curDistToWp = Math.hypot(waypoint.x - you.x, waypoint.y - you.y);

  for (let a = 0; a < actions.length; a++) {
    const act = actions[a];
    const tk = { x: you.x, y: you.y, vx: you.vx, vy: you.vy, angle: you.angle };

    let danger = 0;
    let wallHits = 0;
    let pos4x = tk.x, pos4y = tk.y, ang4 = tk.angle;
    let pos12x = tk.x, pos12y = tk.y;

    for (let t = 1; t <= simHorizon; t++) {
      // 前 aiEvery(4) 帧执行候选动作；之后延续移动但直行，模拟惯性与反应
      const useUp = (t <= aiEvery) ? act.up : (t <= 12 ? act.up : false);
      const useDown = (t <= aiEvery) ? act.down : (t <= 12 ? act.down : false);
      const useLeft = (t <= aiEvery) ? act.left : false;
      const useRight = (t <= aiEvery) ? act.right : false;

      if (stepTank(tk, useUp, useDown, useLeft, useRight, env, map)) {
        if (t <= 12) wallHits++;
      }

      if (t === aiEvery) {
        pos4x = tk.x; pos4y = tk.y; ang4 = tk.angle;
      }
      if (t === 12) {
        pos12x = tk.x; pos12y = tk.y;
      }

      // 检测与所有预测子弹的碰撞风险
      for (let i = 0; i < bulletPreds.length; i++) {
        const bp = bulletPreds[i];
        if (t > bp.len || !bp.active[t]) continue;
        const dx = tk.x - bp.xs[t];
        const dy = tk.y - bp.ys[t];
        const d2 = dx * dx + dy * dy;
        const safeHit = bp.hitR + 3.2;
        if (d2 < safeHit * safeHit) {
          // 越早命中惩罚越重
          danger += (120000 - t * 2800);
        } else {
          const warnR = bp.hitR + 22;
          if (d2 < warnR * warnR) {
            const d = Math.sqrt(d2);
            const ratio = (warnR - d) / 22;
            danger += ratio * ratio * (3200 - t * 65);
          }
        }
      }
    }

    // 被追踪导弹锁定时，奖励拉开距离
    let homingBonus = 0;
    for (let i = 0; i < bulletPreds.length; i++) {
      const bp = bulletPreds[i];
      if (bp.homingAtMe) {
        const dNow = Math.hypot(you.x - bp.b.x, you.y - bp.b.y);
        const dEnd = Math.hypot(tk.x - bp.xs[Math.min(12, bp.len)], tk.y - bp.ys[Math.min(12, bp.len)]);
        homingBonus += (dEnd - dNow) * 18;
      }
    }

    // 远离敌方 frag 母弹
    let fragPenalty = 0;
    for (let i = 0; i < enemyFrags.length; i++) {
      const fb = enemyFrags[i];
      const d = Math.hypot(pos12x - fb.x, pos12y - fb.y);
      if (d < 120) {
        fragPenalty += (120 - d) * 10;
      }
    }

    // 导航与战术得分
    let navScore = 0;
    const dist12Wp = Math.hypot(waypoint.x - pos12x, waypoint.y - pos12y);
    const dist12Goal = Math.hypot(goal.x - pos12x, goal.y - pos12y);

    if (goal.type === 'enemy' && curDistToGoal < goal.idealDist - 25 && hasSweptLOS(you.x, you.y, goal.x, goal.y, 4, map)) {
      // 距离太近时略微拉扯
      navScore += (dist12Goal - curDistToGoal) * 1.2;
    } else if (goal.type === 'enemy' && Math.abs(curDistToGoal - goal.idealDist) <= 30 && wantAim) {
      // 距离合适且在瞄准，不强求推进
      navScore += 0;
    } else {
      navScore += (curDistToWp - dist12Wp) * 2.2;
    }

    // 朝向引导：瞄准优先或航点对齐（支持近距离倒车）
    if (wantAim) {
      const curDiff = Math.abs(angleDiff(you.angle, aimInfo.angle));
      const nextDiff = Math.abs(angleDiff(ang4, aimInfo.angle));
      const aimWeight = (you.weapon && you.weapon.type === 'laser') ? 75 : 42;
      // 朝向死区：已对准时鼓励稳定不乱转
      if (curDiff < 0.13 && !act.left && !act.right) {
        navScore += 10;
      } else {
        navScore += (curDiff - nextDiff) * aimWeight;
      }
    } else {
      const wpAng = Math.atan2(waypoint.y - you.y, waypoint.x - you.x);
      const fwdDiff = Math.abs(angleDiff(ang4, wpAng));
      const bwdDiff = Math.abs(angleDiff(normAngle(ang4 + Math.PI), wpAng));
      // 航点较近且在身后时允许倒车，否则鼓励车头对准航点
      const allowRev = curDistToWp < 95 && bwdDiff < 0.75;
      const bestDirDiff = allowRev ? Math.min(fwdDiff, bwdDiff + 0.15) : fwdDiff;
      navScore -= bestDirDiff * 16;
    }

    // 轻微动作滞后防止抖动
    if (
      act.up === mem.lastAction.up &&
      act.down === mem.lastAction.down &&
      act.left === mem.lastAction.left &&
      act.right === mem.lastAction.right
    ) {
      navScore += 2.5;
    }

    // 避墙与避开多敌夹击
    let crowdPenalty = 0;
    if (enemies.length >= 2) {
      let closeEnemies = 0;
      for (let i = 0; i < enemies.length; i++) {
        if (Math.hypot(pos12x - enemies[i].x, pos12y - enemies[i].y) < 130) closeEnemies++;
      }
      if (closeEnemies >= 2) crowdPenalty = 45;
    }

    const total = -danger * dangerScale - fragPenalty - wallHits * 18 - crowdPenalty + homingBonus + navScore;
    if (total > bestTotal) {
      bestTotal = total;
      bestAct = act;
    }
  }

  return bestAct;
}
