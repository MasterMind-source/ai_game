const _mem = {
  round: -1,
  grid: null,
  gridSize: 40,
  gridCols: 0,
  gridRows: 0,
  walls: null,
  nav: null,
  enemies: Object.create(null),
  lastFireFrame: -999,
  recentShots: [],
  posHist: [],
  unstuckUntil: -1,
  unstuckCell: -1,
  lastActionKey: 0,
  lastMoveDir: 0,
  aimCache: { frame: -999, angle: null, targetId: null, score: -1, hitT: 999 },
  targetCellCache: { id: null, cell: -1 },
  pathWaypoints: [],
  lastPathFrame: -999
};

function _normAngle(a) {
  a = (a + Math.PI) % (Math.PI * 2);
  if (a < 0) a += Math.PI * 2;
  return a - Math.PI;
}

function _angleDiff(target, current) {
  return _normAngle(target - current);
}

function _clamp(v, lo, hi) {
  return v < lo ? lo : (v > hi ? hi : v);
}

function _buildSpatialGrid(walls, width, height, gridSize) {
  const cols = Math.ceil(width / gridSize);
  const rows = Math.ceil(height / gridSize);
  const cells = new Array(cols * rows);
  for (let i = 0; i < cells.length; i++) cells[i] = [];
  const pad = 14;
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    const x0 = _clamp(Math.floor((w.x - pad) / gridSize), 0, cols - 1);
    const x1 = _clamp(Math.floor((w.x + w.w + pad) / gridSize), 0, cols - 1);
    const y0 = _clamp(Math.floor((w.y - pad) / gridSize), 0, rows - 1);
    const y1 = _clamp(Math.floor((w.y + w.h + pad) / gridSize), 0, rows - 1);
    for (let gy = y0; gy <= y1; gy++) {
      const rowOff = gy * cols;
      for (let gx = x0; gx <= x1; gx++) {
        cells[rowOff + gx].push(i);
      }
    }
  }
  return { cells, cols, rows, size: gridSize };
}

function _segIntersectsAABB(x1, y1, x2, y2, rx, ry, rw, rh, pad) {
  const minX = rx - pad;
  const maxX = rx + rw + pad;
  const minY = ry - pad;
  const maxY = ry + rh + pad;
  const dx = x2 - x1;
  const dy = y2 - y1;
  let t0 = 0;
  let t1 = 1;

  if (Math.abs(dx) < 1e-8) {
    if (x1 < minX || x1 > maxX) return false;
  } else {
    let inv = 1 / dx;
    let a = (minX - x1) * inv;
    let b = (maxX - x1) * inv;
    if (a > b) { const tmp = a; a = b; b = tmp; }
    if (a > t0) t0 = a;
    if (b < t1) t1 = b;
    if (t0 > t1) return false;
  }

  if (Math.abs(dy) < 1e-8) {
    if (y1 < minY || y1 > maxY) return false;
  } else {
    let inv = 1 / dy;
    let a = (minY - y1) * inv;
    let b = (maxY - y1) * inv;
    if (a > b) { const tmp = a; a = b; b = tmp; }
    if (a > t0) t0 = a;
    if (b < t1) t1 = b;
    if (t0 > t1) return false;
  }
  return true;
}

function _hasClearSegment(x1, y1, x2, y2, pad, walls) {
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    if (_segIntersectsAABB(x1, y1, x2, y2, w.x, w.y, w.w, w.h, pad)) return false;
  }
  return true;
}

function _pointHitsWall(x, y, r, grid, walls) {
  const gx = _clamp(Math.floor(x / grid.size), 0, grid.cols - 1);
  const gy = _clamp(Math.floor(y / grid.size), 0, grid.rows - 1);
  const list = grid.cells[gy * grid.cols + gx];
  const r2 = r * r;
  for (let i = 0; i < list.length; i++) {
    const w = walls[list[i]];
    const nx = _clamp(x, w.x, w.x + w.w);
    const ny = _clamp(y, w.y, w.y + w.h);
    const dx = x - nx;
    const dy = y - ny;
    if (dx * dx + dy * dy < r2) return true;
  }
  return false;
}

function _buildNavGraph(arena, env, walls) {
  const cell = env.cell;
  const cols = Math.max(1, Math.round(arena.width / cell));
  const rows = Math.max(1, Math.round(arena.height / cell));
  const n = cols * rows;
  const cx = new Float32Array(n);
  const cy = new Float32Array(n);
  const adj = new Array(n);
  const deg = new Uint8Array(n);

  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const idx = r * cols + c;
      cx[idx] = (c + 0.5) * cell;
      cy[idx] = (r + 0.5) * cell;
      adj[idx] = [];
    }
  }

  const pad = env.tankR + 1.5;
  const dirs = [[1, 0], [-1, 0], [0, 1], [0, -1]];
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const u = r * cols + c;
      for (let d = 0; d < 4; d++) {
        const nc = c + dirs[d][0];
        const nr = r + dirs[d][1];
        if (nc < 0 || nc >= cols || nr < 0 || nr >= rows) continue;
        const v = nr * cols + nc;
        if (_hasClearSegment(cx[u], cy[u], cx[v], cy[v], pad, walls)) {
          adj[u].push(v);
        }
      }
      deg[u] = adj[u].length;
    }
  }

  // All-pairs shortest paths via BFS
  const dist = new Int16Array(n * n);
  const next = new Int16Array(n * n);
  dist.fill(999);
  next.fill(-1);
  const queue = new Int16Array(n);

  for (let s = 0; s < n; s++) {
    const base = s * n;
    dist[base + s] = 0;
    next[base + s] = s;
    let qh = 0, qt = 0;
    queue[qt++] = s;
    while (qh < qt) {
      const u = queue[qh++];
      const du = dist[base + u];
      const neighbors = adj[u];
      for (let i = 0; i < neighbors.length; i++) {
        const v = neighbors[i];
        if (dist[base + v] === 999) {
          dist[base + v] = du + 1;
          next[base + v] = (u === s) ? v : next[base + u];
          queue[qt++] = v;
        }
      }
    }
  }

  return { cols, rows, n, cell, cx, cy, adj, deg, dist, next };
}

function _cellOf(x, y, nav) {
  const c = _clamp(Math.floor(x / nav.cell), 0, nav.cols - 1);
  const r = _clamp(Math.floor(y / nav.cell), 0, nav.rows - 1);
  return r * nav.cols + c;
}

function _resetRound(state) {
  _mem.round = state.round;
  _mem.walls = state.arena.walls;
  _mem.gridSize = Math.min(40, state.env.baseCell || 40);
  _mem.grid = _buildSpatialGrid(_mem.walls, state.arena.width, state.arena.height, _mem.gridSize);
  _mem.nav = _buildNavGraph(state.arena, state.env, _mem.walls);
  _mem.enemies = Object.create(null);
  _mem.lastFireFrame = -999;
  _mem.recentShots = [];
  _mem.posHist = [];
  _mem.unstuckUntil = -1;
  _mem.unstuckCell = -1;
  _mem.lastActionKey = 0;
  _mem.lastMoveDir = 0;
  _mem.aimCache = { frame: -999, angle: null, targetId: null, score: -1, hitT: 999 };
  _mem.targetCellCache = { id: null, cell: -1 };
  _mem.pathWaypoints = [];
  _mem.lastPathFrame = -999;
}

function _resolveTankWalls(t, r, grid, walls, width, height) {
  if (t.x < r) { t.x = r; if (t.vx < 0) t.vx *= -0.2; }
  else if (t.x > width - r) { t.x = width - r; if (t.vx > 0) t.vx *= -0.2; }
  if (t.y < r) { t.y = r; if (t.vy < 0) t.vy *= -0.2; }
  else if (t.y > height - r) { t.y = height - r; if (t.vy > 0) t.vy *= -0.2; }

  const gx = _clamp(Math.floor(t.x / grid.size), 0, grid.cols - 1);
  const gy = _clamp(Math.floor(t.y / grid.size), 0, grid.rows - 1);
  const list = grid.cells[gy * grid.cols + gx];
  const r2 = r * r;
  let hit = false;

  for (let i = 0; i < list.length; i++) {
    const w = walls[list[i]];
    const nx = _clamp(t.x, w.x, w.x + w.w);
    const ny = _clamp(t.y, w.y, w.y + w.h);
    const dx = t.x - nx;
    const dy = t.y - ny;
    const d2 = dx * dx + dy * dy;
    if (d2 < r2) {
      hit = true;
      if (d2 > 1e-8) {
        const d = Math.sqrt(d2);
        const ux = dx / d;
        const uy = dy / d;
        t.x = nx + ux * r;
        t.y = ny + uy * r;
        const vn = t.vx * ux + t.vy * uy;
        if (vn < 0) {
          t.vx -= 1.2 * vn * ux;
          t.vy -= 1.2 * vn * uy;
        }
      } else {
        const dl = t.x - w.x;
        const dr = w.x + w.w - t.x;
        const dt = t.y - w.y;
        const db = w.y + w.h - t.y;
        const m = Math.min(dl, dr, dt, db);
        if (m === dl) { t.x = w.x - r; if (t.vx > 0) t.vx *= -0.2; }
        else if (m === dr) { t.x = w.x + w.w + r; if (t.vx < 0) t.vx *= -0.2; }
        else if (m === dt) { t.y = w.y - r; if (t.vy > 0) t.vy *= -0.2; }
        else { t.y = w.y + w.h + r; if (t.vy < 0) t.vy *= -0.2; }
      }
    }
  }
  return hit;
}

function _stepTank(t, moveDir, turnDir, env, grid, walls, width, height) {
  if (turnDir !== 0) t.angle = _normAngle(t.angle + turnDir * env.turn);
  if (moveDir !== 0) {
    const c = Math.cos(t.angle);
    const s = Math.sin(t.angle);
    t.vx += c * env.acc * moveDir;
    t.vy += s * env.acc * moveDir;
  }
  t.vx *= env.fric;
  t.vy *= env.fric;
  const spd2 = t.vx * t.vx + t.vy * t.vy;
  const vmax = env.vmax;
  if (spd2 > vmax * vmax) {
    const sc = vmax / Math.sqrt(spd2);
    t.vx *= sc;
    t.vy *= sc;
  }
  t.x += t.vx;
  t.y += t.vy;
  return _resolveTankWalls(t, env.tankR, grid, walls, width, height);
}

function _stepBulletSub(b, dt, br, grid, walls, width, height) {
  b.x += b.vx * dt;
  b.y += b.vy * dt;
  let bounced = false;

  if (b.x < br) { b.x = br; b.vx = Math.abs(b.vx); bounced = true; }
  else if (b.x > width - br) { b.x = width - br; b.vx = -Math.abs(b.vx); bounced = true; }
  if (b.y < br) { b.y = br; b.vy = Math.abs(b.vy); bounced = true; }
  else if (b.y > height - br) { b.y = height - br; b.vy = -Math.abs(b.vy); bounced = true; }

  const gx = _clamp(Math.floor(b.x / grid.size), 0, grid.cols - 1);
  const gy = _clamp(Math.floor(b.y / grid.size), 0, grid.rows - 1);
  const list = grid.cells[gy * grid.cols + gx];

  for (let i = 0; i < list.length; i++) {
    const w = walls[list[i]];
    const x0 = w.x - br;
    const x1 = w.x + w.w + br;
    const y0 = w.y - br;
    const y1 = w.y + w.h + br;
    if (b.x > x0 && b.x < x1 && b.y > y0 && b.y < y1) {
      const oxL = b.x - x0;
      const oxR = x1 - b.x;
      const oyT = b.y - y0;
      const oyB = y1 - b.y;
      const ox = oxL < oxR ? oxL : oxR;
      const oy = oyT < oyB ? oyT : oyB;
      if (ox < oy) {
        b.x = oxL < oxR ? x0 : x1;
        b.vx = -b.vx;
      } else {
        b.y = oyT < oyB ? y0 : y1;
        b.vy = -b.vy;
      }
      bounced = true;
    }
  }
  return bounced;
}

function _predictBullets(bullets, you, frame, env, grid, walls, width, height, horizon) {
  const count = bullets.length;
  const br = 2.5;
  const dt = 1 / 3;
  // trajX[t * count + i], trajY[t * count + i]
  const trajX = new Float32Array((horizon + 1) * count);
  const trajY = new Float32Array((horizon + 1) * count);
  const safeUntil = new Int16Array(count);

  // Determine initial self-safe frames for own freshly fired bullets
  for (let i = 0; i < count; i++) {
    const src = bullets[i];
    let su = 0;
    if (src.owner === you.id) {
      for (let k = 0; k < _mem.recentShots.length; k++) {
        const rs = _mem.recentShots[k];
        const age = frame - rs.frame;
        if (age >= 0 && age < env.selfSafe) {
          const ex = rs.x + rs.vx * age;
          const ey = rs.y + rs.vy * age;
          const dx = src.x - ex;
          const dy = src.y - ey;
          if (dx * dx + dy * dy < 36 * 36) {
            su = env.selfSafe - age;
            break;
          }
        }
      }
      if (su === 0 && frame - _mem.lastFireFrame < env.selfSafe) {
        const dx = src.x - you.x;
        const dy = src.y - you.y;
        const dot = dx * src.vx + dy * src.vy;
        if (dx * dx + dy * dy < 30 * 30 && dot > 0) {
          su = Math.max(0, env.selfSafe - (frame - _mem.lastFireFrame));
        }
      }
    }
    safeUntil[i] = su;
    const b = { x: src.x, y: src.y, vx: src.vx, vy: src.vy };
    trajX[i] = b.x;
    trajY[i] = b.y;
    for (let t = 1; t <= horizon; t++) {
      _stepBulletSub(b, dt, br, grid, walls, width, height);
      _stepBulletSub(b, dt, br, grid, walls, width, height);
      _stepBulletSub(b, dt, br, grid, walls, width, height);
      trajX[t * count + i] = b.x;
      trajY[t * count + i] = b.y;
    }
  }
  return { count, horizon, trajX, trajY, safeUntil };
}

function _getMuzzlePos(x, y, angle, grid, walls) {
  const c = Math.cos(angle);
  const s = Math.sin(angle);
  const dists = [12, 9, 6, 3, 0];
  for (let i = 0; i < dists.length; i++) {
    const d = dists[i];
    const mx = x + c * d;
    const my = y + s * d;
    if (!_pointHitsWall(mx, my, 2.5, grid, walls)) {
      return { x: mx, y: my };
    }
  }
  return { x, y };
}

function _evalShot(angle, you, enemiesList, env, grid, walls, width, height, maxFrames, checkSelfFrames) {
  const muz = _getMuzzlePos(you.x, you.y, angle, grid, walls);
  const b = {
    x: muz.x,
    y: muz.y,
    vx: Math.cos(angle) * env.bspd + you.vx * 0.35,
    vy: Math.sin(angle) * env.bspd + you.vy * 0.35
  };
  const br = 2.5;
  const dt = 1 / 3;
  const selfR2 = (env.tankR + 8.5) * (env.tankR + 8.5);
  const hitRBase = env.tankR + 2.0;
  const selfSafe = env.selfSafe;
  const simMax = Math.max(maxFrames, checkSelfFrames);

  let bounces = 0;
  let hitEnemy = null;
  let hitT = 999;
  let hitBounces = 0;
  let selfDanger = false;

  // Approximate own future drift position for self-hit check
  const selfFutX = you.x + you.vx * 6;
  const selfFutY = you.y + you.vy * 6;

  for (let t = 1; t <= simMax; t++) {
    if (_stepBulletSub(b, dt, br, grid, walls, width, height)) bounces++;
    if (_stepBulletSub(b, dt, br, grid, walls, width, height)) bounces++;
    if (_stepBulletSub(b, dt, br, grid, walls, width, height)) bounces++;

    if (t >= selfSafe && t <= checkSelfFrames) {
      const dx0 = b.x - you.x;
      const dy0 = b.y - you.y;
      const dx1 = b.x - selfFutX;
      const dy1 = b.y - selfFutY;
      if (dx0 * dx0 + dy0 * dy0 < selfR2 || dx1 * dx1 + dy1 * dy1 < selfR2) {
        selfDanger = true;
        if (!hitEnemy) return { hit: false, selfDanger: true, hitT: 999, bounces, targetId: null };
        break;
      }
    }

    if (!hitEnemy && t <= maxFrames) {
      const leadT = t < 26 ? t : 26;
      const hr = bounces === 0 ? hitRBase : (bounces === 1 ? hitRBase - 0.8 : hitRBase - 1.5);
      const hr2 = hr * hr;
      for (let i = 0; i < enemiesList.length; i++) {
        const e = enemiesList[i];
        const px = e.x + e.vx * leadT;
        const py = e.y + e.vy * leadT;
        const dx = b.x - px;
        const dy = b.y - py;
        if (dx * dx + dy * dy < hr2) {
          // Verify enemy predicted pos isn't inside a wall
          if (leadT > 4 && _pointHitsWall(px, py, env.tankR * 0.7, grid, walls)) {
            const dx2 = b.x - e.x;
            const dy2 = b.y - e.y;
            if (dx2 * dx2 + dy2 * dy2 >= hr2) continue;
          }
          hitEnemy = e;
          hitT = t;
          hitBounces = bounces;
          break;
        }
      }
      if (hitEnemy) {
        // Bullet disappears on hit, so no self-danger after hitT
        return { hit: true, selfDanger: false, hitT, bounces: hitBounces, targetId: hitEnemy.id };
      }
    }
  }

  return { hit: false, selfDanger, hitT: 999, bounces, targetId: null };
}

function _searchBestAim(you, enemiesList, env, grid, walls, width, height) {
  const candidates = [];
  // Direct & lead angles to every alive enemy
  for (let i = 0; i < enemiesList.length; i++) {
    const e = enemiesList[i];
    const dx = e.x - you.x;
    const dy = e.y - you.y;
    const dist = Math.hypot(dx, dy);
    const tEst = Math.min(28, dist / env.bspd);
    const lx = e.x + e.vx * tEst - you.x;
    const ly = e.y + e.vy * tEst - you.y;
    candidates.push(Math.atan2(dy, dx));
    candidates.push(Math.atan2(ly, lx));
  }
  // 28 coarse directions around 360 deg
  const N = 28;
  const step = (Math.PI * 2) / N;
  for (let i = 0; i < N; i++) {
    candidates.push(_normAngle(you.angle + i * step));
  }

  let best = null;
  let bestScore = -1e9;
  const maxF = 115;
  const selfF = 120;

  const scoreRes = (ang, res) => {
    if (!res.hit || res.selfDanger) return -1e9;
    const adiff = Math.abs(_angleDiff(ang, you.angle));
    return 1000 - res.hitT * 6.5 - res.bounces * 110 - adiff * 80;
  };

  for (let i = 0; i < candidates.length; i++) {
    const ang = candidates[i];
    const res = _evalShot(ang, you, enemiesList, env, grid, walls, width, height, maxF, selfF);
    const sc = scoreRes(ang, res);
    if (sc > bestScore) {
      bestScore = sc;
      best = { angle: ang, hitT: res.hitT, bounces: res.bounces, targetId: res.targetId, score: sc };
    }
  }

  // Local refinement around best angle
  if (best) {
    const baseAng = best.angle;
    const offsets = [-0.09, -0.045, 0.045, 0.09];
    for (let i = 0; i < offsets.length; i++) {
      const ang = _normAngle(baseAng + offsets[i]);
      const res = _evalShot(ang, you, enemiesList, env, grid, walls, width, height, maxF, selfF);
      const sc = scoreRes(ang, res);
      if (sc > bestScore) {
        bestScore = sc;
        best = { angle: ang, hitT: res.hitT, bounces: res.bounces, targetId: res.targetId, score: sc };
      }
    }
  }
  return best;
}

function _computeWaypoint(you, targetCell, nav, env, walls) {
  const myCell = _cellOf(you.x, you.y, nav);
  if (myCell === targetCell) {
    return { x: nav.cx[targetCell], y: nav.cy[targetCell] };
  }
  const n = nav.n;
  const path = [];
  let cur = myCell;
  let guard = 0;
  while (cur !== targetCell && cur !== -1 && guard++ < 40) {
    const nxt = nav.next[cur * n + targetCell];
    if (nxt === -1 || nxt === cur) break;
    path.push(nxt);
    cur = nxt;
  }
  if (path.length === 0) {
    return { x: nav.cx[targetCell], y: nav.cy[targetCell] };
  }
  // LOS smoothing: pick farthest visible waypoint
  const losPad = env.tankR + 3.0;
  let chosen = path[0];
  const lim = Math.min(path.length, 6);
  for (let i = lim - 1; i >= 0; i--) {
    const cIdx = path[i];
    if (_hasClearSegment(you.x, you.y, nav.cx[cIdx], nav.cy[cIdx], losPad, walls)) {
      chosen = cIdx;
      break;
    }
  }
  return { x: nav.cx[chosen], y: nav.cy[chosen] };
}

function ai(state) {
  const empty = { up: false, down: false, left: false, right: false, fire: false };
  try {
    if (!state || !state.you || !state.you.alive) return empty;
    if (state.round !== _mem.round) _resetRound(state);

    const frame = state.frame;
    const you = state.you;
    const env = state.env;
    const arena = state.arena;
    const width = arena.width;
    const height = arena.height;
    const walls = _mem.walls;
    const grid = _mem.grid;
    const nav = _mem.nav;

    // 1. Prune recentShots
    for (let i = _mem.recentShots.length - 1; i >= 0; i--) {
      if (frame - _mem.recentShots[i].frame > env.selfSafe + 4) {
        _mem.recentShots.splice(i, 1);
      }
    }

    // 2. Track alive enemies & estimate velocities
    const enemiesList = [];
    const aliveIds = Object.create(null);
    const myCell = _cellOf(you.x, you.y, nav);

    for (let i = 0; i < state.tanks.length; i++) {
      const t = state.tanks[i];
      if (t.isYou || !t.alive) continue;
      aliveIds[t.id] = true;
      const prev = _mem.enemies[t.id];
      let vx = 0, vy = 0;
      if (prev && frame > prev.frame && (frame - prev.frame) <= 24) {
        const dt = frame - prev.frame;
        const rvx = (t.x - prev.x) / dt;
        const rvy = (t.y - prev.y) / dt;
        const spd = Math.hypot(rvx, rvy);
        if (spd <= env.vmax * 1.45) {
          vx = prev.vx * 0.35 + rvx * 0.65;
          vy = prev.vy * 0.35 + rvy * 0.65;
        }
      }
      const cell = _cellOf(t.x, t.y, nav);
      const graphDist = nav.dist[myCell * nav.n + cell];
      const eucDist = Math.hypot(t.x - you.x, t.y - you.y);
      const los = _hasClearSegment(you.x, you.y, t.x, t.y, 2.5, walls);
      const rec = {
        id: t.id, x: t.x, y: t.y, angle: t.angle,
        vx, vy, frame, cell, graphDist, eucDist, los
      };
      _mem.enemies[t.id] = rec;
      enemiesList.push(rec);
    }
    for (const id in _mem.enemies) {
      if (!aliveIds[id]) delete _mem.enemies[id];
    }

    // 3. Stuck detection (~60 physical frames net displacement)
    _mem.posHist.push({ frame, x: you.x, y: you.y });
    while (_mem.posHist.length > 0 && frame - _mem.posHist[0].frame > 68) {
      _mem.posHist.shift();
    }
    let isStuck = false;
    if (_mem.posHist.length >= 12 && frame - _mem.posHist[0].frame >= 56) {
      const old = _mem.posHist[0];
      const netDisp = Math.hypot(you.x - old.x, you.y - old.y);
      if (netDisp < 14) {
        isStuck = true;
        _mem.unstuckUntil = frame + 28;
        const nbrs = nav.adj[myCell];
        if (nbrs.length > 0) {
          // Pick neighbor with highest degree or away from current stuck cell
          let bestN = nbrs[0];
          let bestScore = -1e9;
          for (let i = 0; i < nbrs.length; i++) {
            const nb = nbrs[i];
            const angToNb = Math.atan2(nav.cy[nb] - you.y, nav.cx[nb] - you.x);
            const sc = nav.deg[nb] * 10 - Math.abs(_angleDiff(angToNb, you.angle)) * 3 + (nb === _mem.unstuckCell ? -15 : 0);
            if (sc > bestScore) { bestScore = sc; bestN = nb; }
          }
          _mem.unstuckCell = bestN;
        }
        _mem.posHist = [{ frame, x: you.x, y: you.y }];
      }
    }
    const unstuckActive = frame < _mem.unstuckUntil && _mem.unstuckCell !== -1;

    // 4. Predict all bullets
    const bCount = state.bullets.length;
    const predHorizon = bCount > 14 ? 56 : (bCount > 8 ? 68 : 80);
    const bPred = _predictBullets(state.bullets, you, frame, env, grid, walls, width, height, predHorizon);

    // 5. Select primary target & strategic waypoint
    let primaryTarget = null;
    if (enemiesList.length > 0) {
      let bestTScore = -1e9;
      for (let i = 0; i < enemiesList.length; i++) {
        const e = enemiesList[i];
        let sc = -e.graphDist * 30 - e.eucDist * 0.12;
        if (e.los) sc += 25;
        // In 4P FFA, slightly avoid rushing into a cluster of multiple enemies
        if (enemiesList.length >= 2) {
          let nearOthers = 0;
          for (let j = 0; j < enemiesList.length; j++) {
            if (i === j) continue;
            if (Math.hypot(e.x - enemiesList[j].x, e.y - enemiesList[j].y) < 170) nearOthers++;
          }
          sc -= nearOthers * 22;
        }
        if (sc > bestTScore) {
          bestTScore = sc;
          primaryTarget = e;
        }
      }
    }

    let wp = { x: width * 0.5, y: height * 0.5 };
    if (unstuckActive) {
      wp = { x: nav.cx[_mem.unstuckCell], y: nav.cy[_mem.unstuckCell] };
    } else if (primaryTarget) {
      let goalCell = primaryTarget.cell;
      // If very close or in a dead-end risk during 4P, prefer a flank/higher-degree neighbor
      if (primaryTarget.eucDist < 120 && primaryTarget.los) {
        const nbrs = nav.adj[myCell];
        if (nbrs.length > 0) {
          let bestEsc = myCell;
          let bestEscSc = -1e9;
          for (let i = 0; i < nbrs.length; i++) {
            const nb = nbrs[i];
            const dE = Math.hypot(nav.cx[nb] - primaryTarget.x, nav.cy[nb] - primaryTarget.y);
            // Ideal combat distance ~140-200px, prefer open junctions
            const sc = nav.deg[nb] * 18 - Math.abs(dE - 175) * 0.4;
            if (sc > bestEscSc) { bestEscSc = sc; bestEsc = nb; }
          }
          goalCell = bestEsc;
        }
      }
      wp = _computeWaypoint(you, goalCell, nav, env, walls);
    }

    // 6. Aiming & Firing evaluation
    const canFire = (you.bullets < env.bmax) && (frame - _mem.lastFireFrame >= env.fcool);
    let immediateShot = null;
    if (canFire && enemiesList.length > 0) {
      const shotCheck = _evalShot(you.angle, you, enemiesList, env, grid, walls, width, height, 115, 130);
      if (shotCheck.hit && !shotCheck.selfDanger) {
        // Ammo conservation
        const ammoUsed = you.bullets;
        let allow = false;
        if (ammoUsed <= 2) {
          allow = (shotCheck.bounces <= 2 && shotCheck.hitT <= 105);
        } else if (ammoUsed === 3) {
          allow = (shotCheck.bounces <= 1 && shotCheck.hitT <= 75);
        } else {
          // Last bullet: high-confidence kill or close self-defense
          allow = (shotCheck.bounces === 0 && shotCheck.hitT <= 48) || (shotCheck.bounces === 1 && shotCheck.hitT <= 35);
        }
        if (allow) immediateShot = shotCheck;
      }
    }

    // Periodic full-angle aim search (every 12 frames or target cell changed)
    const tgtId = primaryTarget ? primaryTarget.id : null;
    const tgtCell = primaryTarget ? primaryTarget.cell : -1;
    const needAimRefresh = (frame - _mem.aimCache.frame >= 12) ||
      (_mem.targetCellCache.id !== tgtId) ||
      (_mem.targetCellCache.cell !== tgtCell);

    if (needAimRefresh && enemiesList.length > 0 && you.bullets < env.bmax) {
      const found = _searchBestAim(you, enemiesList, env, grid, walls, width, height);
      _mem.aimCache = found
        ? { frame, angle: found.angle, targetId: found.targetId, score: found.score, hitT: found.hitT }
        : { frame, angle: null, targetId: null, score: -1, hitT: 999 };
      _mem.targetCellCache = { id: tgtId, cell: tgtCell };
    }

    const aimAngle = (!unstuckActive && _mem.aimCache.angle !== null && (frame - _mem.aimCache.frame <= 20))
      ? _mem.aimCache.angle : null;

    // 7. Action Rollout & Unified Scoring (Dodging + Navigation + Aiming)
    // 9 actions: moveDir in {-1, 0, 1}, turnDir in {-1, 0, 1}
    const aiEvery = env.aiEvery || 4;
    const simFrames = 28;
    const hitDangerR = env.tankR + 4.0;
    const hitDangerR2 = hitDangerR * hitDangerR;
    const warnR = env.tankR + 13.0;
    const warnR2 = warnR * warnR;
    const turnDeadzone = env.turn * aiEvery * 0.58; // ~0.128 rad for 15Hz

    // Pre-check current bullet urgency
    let bestActScore = -1e18;
    let bestMove = 0;
    let bestTurn = 0;
    let bestKey = 4;

    const wpDx = wp.x - you.x;
    const wpDy = wp.y - you.y;
    const wpDistNow = Math.hypot(wpDx, wpDy);
    const wpAngNow = Math.atan2(wpDy, wpDx);
    const wpDiffNow = Math.abs(_angleDiff(wpAngNow, you.angle));

    for (let mIdx = 0; mIdx < 3; mIdx++) {
      const moveDir = mIdx - 1; // -1, 0, 1
      for (let tIdx = 0; tIdx < 3; tIdx++) {
        const turnDir = tIdx - 1; // -1, 0, 1
        const actKey = mIdx * 3 + tIdx;

        const sim = { x: you.x, y: you.y, vx: you.vx, vy: you.vy, angle: you.angle };
        let dodgePenalty = 0;
        let wallHits = 0;
        let enemyPenalty = 0;
        let minBulletDist2 = 1e9;
        let lethal = false;

        // First 4 frames: execute candidate action; remaining frames: keep moveDir (coast if turning to avoid spin bias)
        for (let t = 1; t <= simFrames; t++) {
          const curM = t <= 12 ? moveDir : (moveDir === 0 ? 0 : moveDir);
          const curT = t <= aiEvery ? turnDir : 0;
          if (_stepTank(sim, curM, curT, env, grid, walls, width, height)) {
            if (t <= 12) wallHits++;
          }

          // Bullet collision & proximity check
          if (bPred.count > 0 && t <= bPred.horizon) {
            const row = t * bPred.count;
            for (let bi = 0; bi < bPred.count; bi++) {
              if (t <= bPred.safeUntil[bi]) continue;
              const dx = sim.x - bPred.trajX[row + bi];
              const dy = sim.y - bPred.trajY[row + bi];
              const d2 = dx * dx + dy * dy;
              if (d2 < minBulletDist2) minBulletDist2 = d2;
              if (d2 < hitDangerR2) {
                lethal = true;
                dodgePenalty += 120000 / (t + 2);
              } else if (d2 < warnR2) {
                const d = Math.sqrt(d2);
                const prox = (warnR - d) / (warnR - hitDangerR);
                dodgePenalty += prox * prox * (900 / (t * 0.35 + 1));
              }
            }
          }

          // Check enemy proximity & enemy muzzle danger zone at key frames
          if ((t === 8 || t === 16 || t === 24) && enemiesList.length > 0) {
            let visibleEnemies = 0;
            for (let ei = 0; ei < enemiesList.length; ei++) {
              const e = enemiesList[ei];
              const ex = e.x + e.vx * Math.min(t, 12);
              const ey = e.y + e.vy * Math.min(t, 12);
              const dx = sim.x - ex;
              const dy = sim.y - ey;
              const d2 = dx * dx + dy * dy;
              if (d2 < 34 * 34) {
                enemyPenalty += 180; // avoid ramming
              }
              if (d2 < 175 * 175 && e.los) {
                visibleEnemies++;
                // Check if inside enemy's forward firing cone
                const angFromE = Math.atan2(dy, dx);
                const coneDiff = Math.abs(_angleDiff(angFromE, e.angle));
                if (coneDiff < 0.28) {
                  enemyPenalty += (0.28 - coneDiff) * 520 * (1 - Math.sqrt(d2) / 185);
                }
              }
            }
            if (visibleEnemies >= 2) {
              enemyPenalty += 90 * (visibleEnemies - 1); // avoid crossfire
            }
          }
        }

        // Navigation progress score
        const endWpDist = Math.hypot(wp.x - sim.x, wp.y - sim.y);
        const progress = wpDistNow - endWpDist;
        let navScore = progress * 4.2;

        // Encourage aligning body toward waypoint when moving
        const endWpAng = Math.atan2(wp.y - sim.y, wp.x - sim.x);
        const endWpDiff = Math.abs(_angleDiff(endWpAng, sim.angle));
        if (wpDistNow > 24) {
          // If waypoint is roughly behind and close, reversing is fine; otherwise prefer turning forward
          if (wpDiffNow > 2.25 && wpDistNow < 95 && !unstuckActive) {
            navScore -= Math.abs(Math.PI - endWpDiff) * 18;
          } else {
            navScore -= endWpDiff * 24;
          }
        }

        // Slight penalty for standing completely still (prevents passive camping)
        if (moveDir === 0 && turnDir === 0) navScore -= 14;
        if (moveDir === -1 && wpDiffNow < 1.8) navScore -= 12; // discourage unnecessary reversing

        // Aiming score (decoupled from movement: mainly influences turnDir when safe)
        let aimScore = 0;
        if (aimAngle !== null && !lethal) {
          const curAimDiff = Math.abs(_angleDiff(aimAngle, you.angle));
          const endAimDiff = Math.abs(_angleDiff(aimAngle, sim.angle));
          if (curAimDiff > turnDeadzone) {
            const aimGain = curAimDiff - endAimDiff;
            aimScore = aimGain * 145;
          } else if (turnDir === 0) {
            aimScore = 16; // hold steady inside deadzone
          } else {
            aimScore = -12; // avoid overshoot jitter
          }
        }

        // Hysteresis to prevent action oscillation
        let hyst = 0;
        if (actKey === _mem.lastActionKey) hyst += 7;
        if (moveDir === _mem.lastMoveDir) hyst += 4;

        // Dead-end avoidance in 4P when not chasing a target into it
        let mapScore = 0;
        if (enemiesList.length >= 2) {
          const endCell = _cellOf(sim.x, sim.y, nav);
          if (nav.deg[endCell] <= 1 && (!primaryTarget || primaryTarget.cell !== endCell)) {
            mapScore -= 20;
          }
        }

        const totalScore = -dodgePenalty - enemyPenalty - wallHits * 26 + navScore + aimScore + mapScore + hyst;
        if (totalScore > bestActScore) {
          bestActScore = totalScore;
          bestMove = moveDir;
          bestTurn = turnDir;
          bestKey = actKey;
        }
      }
    }

    _mem.lastActionKey = bestKey;
    _mem.lastMoveDir = bestMove;

    // 8. Final fire decision
    let doFire = false;
    if (immediateShot) {
      doFire = true;
    } else if (canFire && enemiesList.length > 0 && bestTurn !== 0) {
      // Check if firing right now is also safe if we are very close to aimAngle
      if (aimAngle !== null && Math.abs(_angleDiff(aimAngle, you.angle)) < 0.08) {
        const recheck = _evalShot(you.angle, you, enemiesList, env, grid, walls, width, height, 110, 125);
        if (recheck.hit && !recheck.selfDanger && (you.bullets < env.bmax - 1 || recheck.bounces === 0)) {
          doFire = true;
        }
      }
    }

    if (doFire) {
      _mem.lastFireFrame = frame;
      const muz = _getMuzzlePos(you.x, you.y, you.angle, grid, walls);
      _mem.recentShots.push({
        frame,
        x: muz.x,
        y: muz.y,
        vx: Math.cos(you.angle) * env.bspd + you.vx * 0.35,
        vy: Math.sin(you.angle) * env.bspd + you.vy * 0.35
      });
    }

    return {
      up: bestMove === 1,
      down: bestMove === -1,
      left: bestTurn === -1,
      right: bestTurn === 1,
      fire: doFire
    };
  } catch (e) {
    return empty;
  }
}
