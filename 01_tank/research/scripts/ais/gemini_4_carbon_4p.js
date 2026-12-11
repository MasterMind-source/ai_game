const AI_MEM = {
  round: -1,
  lastFrame: -1,
  maze: null,
  enemies: Object.create(null),
  trackedBullets: [],
  lastFireFrame: -999,
  prevYouBullets: 0,
  posHist: [],
  escapeUntil: -1,
  escapeAngle: 0,
  lastUnstuckFrame: -999,
  blockedCell: -1,
  blockedUntil: -1,
  lingerCell: -1,
  lingerFrames: 0,
  navCache: {
    frame: -999,
    goalCell: -1,
    targetX: 360,
    targetY: 240,
  },
  aimCache: {
    frame: -999,
    valid: false,
    angle: 0,
    score: 0,
    hitTime: 999,
    bounces: 0,
    targetId: null,
  },
  aimLockFrames: 0,
  aimCooldownUntil: -1,
  lastAction: { drive: 1, steer: 0 },
};

function normAngle(a) {
  a = a % (Math.PI * 2);
  if (a <= -Math.PI) a += Math.PI * 2;
  else if (a > Math.PI) a -= Math.PI * 2;
  return a;
}

function clampVal(v, lo, hi) {
  return v < lo ? lo : v > hi ? hi : v;
}

function distSqPointSeg(px, py, ax, ay, bx, by) {
  const abx = bx - ax;
  const aby = by - ay;
  const apx = px - ax;
  const apy = py - ay;
  const lenSq = abx * abx + aby * aby;
  if (lenSq <= 1e-8) return apx * apx + apy * apy;
  let t = (apx * abx + apy * aby) / lenSq;
  if (t < 0) t = 0;
  else if (t > 1) t = 1;
  const dx = px - (ax + abx * t);
  const dy = py - (ay + aby * t);
  return dx * dx + dy * dy;
}

function circleHitsWall(x, y, r, w) {
  const cx = x < w.x0 ? w.x0 : x > w.x1 ? w.x1 : x;
  const cy = y < w.y0 ? w.y0 : y > w.y1 ? w.y1 : y;
  const dx = x - cx;
  const dy = y - cy;
  return dx * dx + dy * dy < r * r;
}

function pointClearOfWalls(x, y, r, maze, W, H) {
  if (x < r || x > W - r || y < r || y > H - r) return false;
  const gc = clampVal((x * maze.invG) | 0, 0, maze.gCols - 1);
  const gr = clampVal((y * maze.invG) | 0, 0, maze.gRows - 1);
  const bucket = maze.grid[gr * maze.gCols + gc];
  const walls = maze.walls;
  for (let i = 0; i < bucket.length; i++) {
    if (circleHitsWall(x, y, r, walls[bucket[i]])) return false;
  }
  return true;
}

function segmentClearOfWalls(x1, y1, x2, y2, r, maze, W, H) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const dist = Math.hypot(dx, dy);
  const steps = Math.max(1, Math.ceil(dist / 3.5));
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    if (!pointClearOfWalls(x1 + dx * t, y1 + dy * t, r, maze, W, H)) {
      return false;
    }
  }
  return true;
}

function buildMazeData(arena, env) {
  const W = arena.width || 720;
  const H = arena.height || 480;
  const tankR = env.tankR || 9;
  const gSize = env.baseCell || arena.cell || 40;
  const invG = 1 / gSize;
  const gCols = Math.max(1, Math.ceil(W / gSize));
  const gRows = Math.max(1, Math.ceil(H / gSize));
  const grid = new Array(gCols * gRows);
  for (let i = 0; i < grid.length; i++) grid[i] = [];

  const rawWalls = arena.walls || [];
  const walls = new Array(rawWalls.length);
  const pad = Math.max(tankR + 6, 16);

  for (let i = 0; i < rawWalls.length; i++) {
    const rw = rawWalls[i];
    const x0 = Math.min(rw.x, rw.x + rw.w);
    const x1 = Math.max(rw.x, rw.x + rw.w);
    const y0 = Math.min(rw.y, rw.y + rw.h);
    const y1 = Math.max(rw.y, rw.y + rw.h);
    walls[i] = { x0, y0, x1, y1 };

    const c0 = clampVal(((x0 - pad) * invG) | 0, 0, gCols - 1);
    const c1 = clampVal(((x1 + pad) * invG) | 0, 0, gCols - 1);
    const r0 = clampVal(((y0 - pad) * invG) | 0, 0, gRows - 1);
    const r1 = clampVal(((y1 + pad) * invG) | 0, 0, gRows - 1);
    for (let r = r0; r <= r1; r++) {
      const rowOff = r * gCols;
      for (let c = c0; c <= c1; c++) {
        grid[rowOff + c].push(i);
      }
    }
  }

  const cell = env.cell || 80;
  const cols = Math.max(1, Math.round(W / cell));
  const rows = Math.max(1, Math.round(H / cell));
  const nCells = cols * rows;
  const cellX = new Float32Array(nCells);
  const cellY = new Float32Array(nCells);
  const passable = new Uint8Array(nCells);
  const degree = new Uint8Array(nCells);
  const adj = new Array(nCells);

  const maze = {
    W,
    H,
    gSize,
    invG,
    gCols,
    gRows,
    walls,
    grid,
    cell,
    cols,
    rows,
    nCells,
    cellX,
    cellY,
    passable,
    degree,
    adj,
  };

  const clearR = tankR + 1.2;
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const idx = r * cols + c;
      adj[idx] = [];
      let cx = (c + 0.5) * (W / cols);
      let cy = (r + 0.5) * (H / rows);
      if (pointClearOfWalls(cx, cy, clearR, maze, W, H)) {
        cellX[idx] = cx;
        cellY[idx] = cy;
        passable[idx] = 1;
      } else {
        let found = false;
        const offsets = [-8, 8, -16, 16];
        for (let oi = 0; oi < offsets.length && !found; oi++) {
          for (let oj = 0; oj < offsets.length && !found; oj++) {
            const nx = cx + offsets[oi];
            const ny = cy + offsets[oj];
            if (pointClearOfWalls(nx, ny, clearR, maze, W, H)) {
              cellX[idx] = nx;
              cellY[idx] = ny;
              passable[idx] = 1;
              found = true;
            }
          }
        }
        if (!found) {
          cellX[idx] = cx;
          cellY[idx] = cy;
          passable[idx] = 0;
        }
      }
    }
  }

  const edgeClearR = tankR + 1.6;
  const dirs = [
    [1, 0, false],
    [-1, 0, false],
    [0, 1, false],
    [0, -1, false],
    [1, 1, true],
    [1, -1, true],
    [-1, 1, true],
    [-1, -1, true],
  ];

  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const u = r * cols + c;
      if (!passable[u]) continue;
      let cardDeg = 0;
      for (let d = 0; d < dirs.length; d++) {
        const nc = c + dirs[d][0];
        const nr = r + dirs[d][1];
        const isDiag = dirs[d][2];
        if (nc < 0 || nc >= cols || nr < 0 || nr >= rows) continue;
        const v = nr * cols + nc;
        if (!passable[v]) continue;

        const rReq = isDiag ? edgeClearR + 1.4 : edgeClearR;
        if (
          segmentClearOfWalls(
            cellX[u],
            cellY[u],
            cellX[v],
            cellY[v],
            rReq,
            maze,
            W,
            H
          )
        ) {
          const cost = Math.hypot(cellX[v] - cellX[u], cellY[v] - cellY[u]);
          adj[u].push({ to: v, cost });
          if (!isDiag) cardDeg++;
        }
      }
      degree[u] = cardDeg;
    }
  }

  return maze;
}

function nearestPassableCell(x, y, maze) {
  const c0 = clampVal(Math.floor((x / maze.W) * maze.cols), 0, maze.cols - 1);
  const r0 = clampVal(Math.floor((y / maze.H) * maze.rows), 0, maze.rows - 1);
  const idx0 = r0 * maze.cols + c0;
  if (
    maze.passable[idx0] &&
    segmentClearOfWalls(
      x,
      y,
      maze.cellX[idx0],
      maze.cellY[idx0],
      4.0,
      maze,
      maze.W,
      maze.H
    )
  ) {
    return idx0;
  }

  let bestVis = -1;
  let bestVisD2 = 1e18;
  let bestAny = -1;
  let bestAnyD2 = 1e18;

  for (let i = 0; i < maze.nCells; i++) {
    if (!maze.passable[i]) continue;
    const dx = maze.cellX[i] - x;
    const dy = maze.cellY[i] - y;
    const d2 = dx * dx + dy * dy;
    if (d2 < bestAnyD2) {
      bestAnyD2 = d2;
      bestAny = i;
    }
    if (
      d2 < bestVisD2 &&
      d2 < maze.cell * maze.cell * 2.6 &&
      segmentClearOfWalls(
        x,
        y,
        maze.cellX[i],
        maze.cellY[i],
        4.0,
        maze,
        maze.W,
        maze.H
      )
    ) {
      bestVisD2 = d2;
      bestVis = i;
    }
  }
  return bestVis !== -1 ? bestVis : bestAny;
}

function computeGraphDistances(maze, startCell) {
  const n = maze.nCells;
  const dist = new Float32Array(n);
  const next = new Int16Array(n);
  const visited = new Uint8Array(n);
  dist.fill(1e9);
  next.fill(-1);
  if (startCell < 0 || startCell >= n || !maze.passable[startCell]) {
    return { dist, next };
  }

  dist[startCell] = 0;
  next[startCell] = startCell;

  for (let iter = 0; iter < n; iter++) {
    let u = -1;
    let best = 1e9;
    for (let i = 0; i < n; i++) {
      if (!visited[i] && dist[i] < best) {
        best = dist[i];
        u = i;
      }
    }
    if (u === -1) break;
    visited[u] = 1;
    const edges = maze.adj[u];
    for (let e = 0; e < edges.length; e++) {
      const v = edges[e].to;
      const nd = best + edges[e].cost;
      if (nd < dist[v]) {
        dist[v] = nd;
        next[v] = u;
      }
    }
  }
  return { dist, next };
}

function stepBulletFrame(b, maze) {
  const W = maze.W;
  const H = maze.H;
  const BR = 2.5;
  const walls = maze.walls;
  const grid = maze.grid;
  const gCols = maze.gCols;
  const gRows = maze.gRows;
  const invG = maze.invG;
  let bounces = 0;

  for (let s = 0; s < 3; s++) {
    const px = b.x;
    const py = b.y;
    let bx = px + b.vx / 3;
    let by = py + b.vy / 3;
    let hit = false;

    if (bx < BR) {
      bx = BR + (BR - bx);
      if (b.vx < 0) b.vx = -b.vx;
      hit = true;
    } else if (bx > W - BR) {
      bx = W - BR - (bx - (W - BR));
      if (b.vx > 0) b.vx = -b.vx;
      hit = true;
    }
    if (by < BR) {
      by = BR + (BR - by);
      if (b.vy < 0) b.vy = -b.vy;
      hit = true;
    } else if (by > H - BR) {
      by = H - BR - (by - (H - BR));
      if (b.vy > 0) b.vy = -b.vy;
      hit = true;
    }

    const gc = clampVal((bx * invG) | 0, 0, gCols - 1);
    const gr = clampVal((by * invG) | 0, 0, gRows - 1);
    const bucket = grid[gr * gCols + gc];

    for (let i = 0; i < bucket.length; i++) {
      const w = walls[bucket[i]];
      const cx = bx < w.x0 ? w.x0 : bx > w.x1 ? w.x1 : bx;
      const cy = by < w.y0 ? w.y0 : by > w.y1 ? w.y1 : by;
      const dx = bx - cx;
      const dy = by - cy;
      const d2 = dx * dx + dy * dy;
      if (d2 >= BR * BR) continue;

      hit = true;
      if (d2 > 1e-8) {
        const d = Math.sqrt(d2);
        const nx = dx / d;
        const ny = dy / d;
        const vn = b.vx * nx + b.vy * ny;
        if (vn < 0) {
          b.vx -= 2 * vn * nx;
          b.vy -= 2 * vn * ny;
        }
        bx = cx + nx * (BR + 0.04);
        by = cy + ny * (BR + 0.04);
      } else {
        const dl = Math.abs(px - w.x0);
        const dr = Math.abs(px - w.x1);
        const dt = Math.abs(py - w.y0);
        const db = Math.abs(py - w.y1);
        const m = Math.min(dl, dr, dt, db);
        if (m === dl) {
          bx = w.x0 - BR - 0.04;
          if (b.vx > 0) b.vx = -b.vx;
        } else if (m === dr) {
          bx = w.x1 + BR + 0.04;
          if (b.vx < 0) b.vx = -b.vx;
        } else if (m === dt) {
          by = w.y0 - BR - 0.04;
          if (b.vy > 0) b.vy = -b.vy;
        } else {
          by = w.y1 + BR + 0.04;
          if (b.vy < 0) b.vy = -b.vy;
        }
      }
    }

    b.x = bx;
    b.y = by;
    if (hit) bounces++;
  }
  return bounces;
}

function stepTankFrame(t, drive, steer, env, maze, obstacles) {
  const R = env.tankR;
  const W = maze.W;
  const H = maze.H;

  if (steer < 0) t.angle -= env.turn;
  else if (steer > 0) t.angle += env.turn;

  if (drive !== 0) {
    t.vx += Math.cos(t.angle) * (drive * env.acc);
    t.vy += Math.sin(t.angle) * (drive * env.acc);
  }
  t.vx *= env.fric;
  t.vy *= env.fric;

  const spdSq = t.vx * t.vx + t.vy * t.vy;
  if (spdSq > env.vmax * env.vmax) {
    const scale = env.vmax / Math.sqrt(spdSq);
    t.vx *= scale;
    t.vy *= scale;
  }

  t.x += t.vx;
  t.y += t.vy;

  if (t.x < R) {
    t.x = R;
    if (t.vx < 0) t.vx *= -0.2;
  } else if (t.x > W - R) {
    t.x = W - R;
    if (t.vx > 0) t.vx *= -0.2;
  }
  if (t.y < R) {
    t.y = R;
    if (t.vy < 0) t.vy *= -0.2;
  } else if (t.y > H - R) {
    t.y = H - R;
    if (t.vy > 0) t.vy *= -0.2;
  }

  const gc = clampVal((t.x * maze.invG) | 0, 0, maze.gCols - 1);
  const gr = clampVal((t.y * maze.invG) | 0, 0, maze.gRows - 1);
  const bucket = maze.grid[gr * maze.gCols + gc];
  const walls = maze.walls;

  for (let i = 0; i < bucket.length; i++) {
    const w = walls[bucket[i]];
    const cx = t.x < w.x0 ? w.x0 : t.x > w.x1 ? w.x1 : t.x;
    const cy = t.y < w.y0 ? w.y0 : t.y > w.y1 ? w.y1 : t.y;
    const dx = t.x - cx;
    const dy = t.y - cy;
    const d2 = dx * dx + dy * dy;
    if (d2 >= R * R) continue;

    if (d2 > 1e-8) {
      const d = Math.sqrt(d2);
      const nx = dx / d;
      const ny = dy / d;
      t.x = cx + nx * R;
      t.y = cy + ny * R;
      const vn = t.vx * nx + t.vy * ny;
      if (vn < 0) {
        t.vx -= 1.2 * vn * nx;
        t.vy -= 1.2 * vn * ny;
      }
    } else {
      const dl = Math.abs(t.x - w.x0);
      const dr = Math.abs(t.x - w.x1);
      const dt = Math.abs(t.y - w.y0);
      const db = Math.abs(t.y - w.y1);
      const m = Math.min(dl, dr, dt, db);
      if (m === dl) {
        t.x = w.x0 - R;
        if (t.vx > 0) t.vx *= -0.2;
      } else if (m === dr) {
        t.x = w.x1 + R;
        if (t.vx < 0) t.vx *= -0.2;
      } else if (m === dt) {
        t.y = w.y0 - R;
        if (t.vy > 0) t.vy *= -0.2;
      } else {
        t.y = w.y1 + R;
        if (t.vy < 0) t.vy *= -0.2;
      }
    }
  }

  if (obstacles) {
    const minD = R * 2;
    const minD2 = minD * minD;
    for (let i = 0; i < obstacles.length; i++) {
      const ob = obstacles[i];
      const dx = t.x - ob.x;
      const dy = t.y - ob.y;
      const d2 = dx * dx + dy * dy;
      if (d2 > 1e-8 && d2 < minD2) {
        const d = Math.sqrt(d2);
        const push = (minD - d) * 0.6;
        t.x += (dx / d) * push;
        t.y += (dy / d) * push;
      }
    }
  }
}

function createSpawnedBullet(x, y, angle, vx, vy, env, maze) {
  const ca = Math.cos(angle);
  const sa = Math.sin(angle);
  const muzzleLen = 12;
  let spawnDist = 0;
  for (let d = 2; d <= muzzleLen; d += 2) {
    const tx = x + ca * d;
    const ty = y + sa * d;
    if (pointClearOfWalls(tx, ty, 2.7, maze, maze.W, maze.H)) {
      spawnDist = d;
    } else {
      break;
    }
  }
  return {
    x: x + ca * spawnDist,
    y: y + sa * spawnDist,
    vx: ca * env.bspd + 0.35 * vx,
    vy: sa * env.bspd + 0.35 * vy,
  };
}

function syncTrackedBullets(state, dt, maze) {
  const env = state.env;
  const you = state.you;
  const prev = AI_MEM.trackedBullets;

  for (let i = 0; i < prev.length; i++) {
    const pb = prev[i];
    for (let f = 0; f < dt; f++) {
      stepBulletFrame(pb, maze);
    }
    pb.age += dt;
    pb.matched = false;
  }

  const nextList = [];
  const curBullets = state.bullets || [];
  for (let i = 0; i < curBullets.length; i++) {
    const cb = curBullets[i];
    let bestIdx = -1;
    let bestScore = 900;

    for (let j = 0; j < prev.length; j++) {
      const pb = prev[j];
      if (pb.matched || pb.owner !== cb.owner) continue;
      const dx = pb.x - cb.x;
      const dy = pb.y - cb.y;
      const dvx = pb.vx - cb.vx;
      const dvy = pb.vy - cb.vy;
      const d2 = dx * dx + dy * dy + (dvx * dvx + dvy * dvy) * 16;
      if (d2 < bestScore) {
        bestScore = d2;
        bestIdx = j;
      }
    }

    let age = env.selfSafe + 5;
    if (bestIdx !== -1) {
      prev[bestIdx].matched = true;
      age = prev[bestIdx].age;
    } else if (cb.owner === you.id) {
      const distYou = Math.hypot(cb.x - you.x, cb.y - you.y);
      const sinceFire = state.frame - AI_MEM.lastFireFrame;
      if (distYou < (env.bspd + env.vmax) * 6 + 22 && sinceFire < env.selfSafe) {
        age = clampVal(sinceFire, 1, env.selfSafe);
      }
    }

    nextList.push({
      owner: cb.owner,
      x: cb.x,
      y: cb.y,
      vx: cb.vx,
      vy: cb.vy,
      age,
      matched: false,
    });
  }

  AI_MEM.trackedBullets = nextList;
  return nextList;
}

function updateAndPredictEnemies(state, maze, horizon) {
  const env = state.env;
  const tanks = state.tanks || [];
  const bulletCountByOwner = Object.create(null);
  const bullets = state.bullets || [];
  for (let i = 0; i < bullets.length; i++) {
    const ow = bullets[i].owner;
    bulletCountByOwner[ow] = (bulletCountByOwner[ow] || 0) + 1;
  }

  const aliveList = [];
  const seenIds = Object.create(null);

  for (let i = 0; i < tanks.length; i++) {
    const t = tanks[i];
    if (!t || t.isYou || !t.alive) continue;
    seenIds[t.id] = true;

    const prev = AI_MEM.enemies[t.id];
    let vx = 0;
    let vy = 0;
    let jukeFactor = 0;

    if (prev && prev.alive) {
      const dt = state.frame - prev.frame;
      if (dt > 0 && dt <= 20) {
        let rvx = (t.x - prev.x) / dt;
        let rvy = (t.y - prev.y) / dt;
        const rSpd = Math.hypot(rvx, rvy);
        if (rSpd > env.vmax * 1.2) {
          const s = (env.vmax * 1.2) / rSpd;
          rvx *= s;
          rvy *= s;
        }
        vx = prev.vx * 0.3 + rvx * 0.7;
        vy = prev.vy * 0.3 + rvy * 0.7;

        prev.hist.push({ f: state.frame, x: t.x, y: t.y });
        while (prev.hist.length > 8) prev.hist.shift();
        if (prev.hist.length >= 5) {
          const h0 = prev.hist[0];
          let pathLen = 0;
          for (let k = 1; k < prev.hist.length; k++) {
            pathLen += Math.hypot(
              prev.hist[k].x - prev.hist[k - 1].x,
              prev.hist[k].y - prev.hist[k - 1].y
            );
          }
          const netLen = Math.hypot(t.x - h0.x, t.y - h0.y);
          if (pathLen > 16 && netLen < pathLen * 0.45) {
            jukeFactor = clampVal(1 - netLen / pathLen, 0, 0.85);
          }
        }
      }
    }

    const hist = prev && prev.alive ? prev.hist : [{ f: state.frame, x: t.x, y: t.y }];
    AI_MEM.enemies[t.id] = {
      id: t.id,
      x: t.x,
      y: t.y,
      angle: t.angle,
      vx,
      vy,
      frame: state.frame,
      alive: true,
      hist,
    };

    const px = new Float32Array(horizon + 1);
    const py = new Float32Array(horizon + 1);
    px[0] = t.x;
    py[0] = t.y;

    const sim = { x: t.x, y: t.y, angle: t.angle, vx, vy };
    const damp = jukeFactor > 0.25 ? 0.935 : 0.985;
    for (let f = 1; f <= horizon; f++) {
      if (f > 14 || jukeFactor > 0.25) {
        sim.vx *= damp;
        sim.vy *= damp;
      }
      sim.x += sim.vx;
      sim.y += sim.vy;

      const R = env.tankR;
      if (sim.x < R) {
        sim.x = R;
        sim.vx *= -0.3;
      } else if (sim.x > maze.W - R) {
        sim.x = maze.W - R;
        sim.vx *= -0.3;
      }
      if (sim.y < R) {
        sim.y = R;
        sim.vy *= -0.3;
      } else if (sim.y > maze.H - R) {
        sim.y = maze.H - R;
        sim.vy *= -0.3;
      }

      const gc = clampVal((sim.x * maze.invG) | 0, 0, maze.gCols - 1);
      const gr = clampVal((sim.y * maze.invG) | 0, 0, maze.gRows - 1);
      const bucket = maze.grid[gr * maze.gCols + gc];
      for (let wi = 0; wi < bucket.length; wi++) {
        const w = maze.walls[bucket[wi]];
        const cx = sim.x < w.x0 ? w.x0 : sim.x > w.x1 ? w.x1 : sim.x;
        const cy = sim.y < w.y0 ? w.y0 : sim.y > w.y1 ? w.y1 : sim.y;
        const dx = sim.x - cx;
        const dy = sim.y - cy;
        const d2 = dx * dx + dy * dy;
        if (d2 > 1e-8 && d2 < R * R) {
          const d = Math.sqrt(d2);
          const nx = dx / d;
          const ny = dy / d;
          sim.x = cx + nx * R;
          sim.y = cy + ny * R;
          const vn = sim.vx * nx + sim.vy * ny;
          if (vn < 0) {
            sim.vx -= 1.2 * vn * nx;
            sim.vy -= 1.2 * vn * ny;
          }
        }
      }
      px[f] = sim.x;
      py[f] = sim.y;
    }

    aliveList.push({
      id: t.id,
      x: t.x,
      y: t.y,
      angle: t.angle,
      vx,
      vy,
      jukeFactor,
      bulletsUsed: bulletCountByOwner[t.id] || 0,
      cell: nearestPassableCell(t.x, t.y, maze),
      px,
      py,
    });
  }

  for (const id in AI_MEM.enemies) {
    if (!seenIds[id]) AI_MEM.enemies[id].alive = false;
  }

  return aliveList;
}

function buildBulletTrajectories(trackedBullets, enemies, you, env, maze, horizon) {
  const realTrajs = [];
  for (let i = 0; i < trackedBullets.length; i++) {
    const src = trackedBullets[i];
    const remLife = Math.max(12, env.blife - src.age);
    const maxF = Math.min(horizon, remLife);
    const tx = new Float32Array(maxF + 1);
    const ty = new Float32Array(maxF + 1);
    tx[0] = src.x;
    ty[0] = src.y;
    const sim = { x: src.x, y: src.y, vx: src.vx, vy: src.vy };
    for (let f = 1; f <= maxF; f++) {
      stepBulletFrame(sim, maze);
      tx[f] = sim.x;
      ty[f] = sim.y;
    }
    const safeFrames =
      src.owner === you.id ? Math.max(0, env.selfSafe - 3 - src.age) : 0;
    realTrajs.push({
      owner: src.owner,
      isYou: src.owner === you.id,
      safeFrames,
      maxF,
      tx,
      ty,
    });
  }

  const virtualTrajs = [];
  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    if (e.bulletsUsed >= env.bmax) continue;
    const dx = you.x - e.x;
    const dy = you.y - e.y;
    const dist = Math.hypot(dx, dy);
    if (dist > 260) continue;
    const toYou = Math.atan2(dy, dx);
    const aimDiff = Math.abs(normAngle(toYou - e.angle));
    if (aimDiff > 0.42) continue;

    const vb = createSpawnedBullet(e.x, e.y, e.angle, e.vx, e.vy, env, maze);
    const vHorizon = 36;
    const tx = new Float32Array(vHorizon + 1);
    const ty = new Float32Array(vHorizon + 1);
    tx[0] = vb.x;
    ty[0] = vb.y;
    for (let f = 1; f <= vHorizon; f++) {
      stepBulletFrame(vb, maze);
      tx[f] = vb.x;
      ty[f] = vb.y;
    }
    virtualTrajs.push({ maxF: vHorizon, tx, ty });
  }

  return { realTrajs, virtualTrajs };
}

function updateTacticalGoal(state, maze, myCell, enemies, bulletData) {
  const env = state.env;
  const you = state.you;
  const myGraph = computeGraphDistances(maze, myCell);
  const enemyGraphs = new Array(enemies.length);
  for (let i = 0; i < enemies.length; i++) {
    enemyGraphs[i] = computeGraphDistances(maze, enemies[i].cell);
  }

  const cellBulletDanger = new Float32Array(maze.nCells);
  const cellOwnStream = new Float32Array(maze.nCells);
  const realTrajs = bulletData.realTrajs;
  for (let b = 0; b < realTrajs.length; b++) {
    const tr = realTrajs[b];
    const maxCheck = Math.min(tr.maxF, 68);
    for (let f = 4; f <= maxCheck; f += 4) {
      const c = clampVal(Math.floor((tr.tx[f] / maze.W) * maze.cols), 0, maze.cols - 1);
      const r = clampVal(Math.floor((tr.ty[f] / maze.H) * maze.rows), 0, maze.rows - 1);
      const idx = r * maze.cols + c;
      const w = 18 / (1 + f * 0.04);
      cellBulletDanger[idx] += w;
      if (tr.isYou) cellOwnStream[idx] += w * 1.4;
    }
  }

  const isFFA = enemies.length >= 2;
  const lowAmmo = you.bullets >= env.bmax - 1;
  let bestCell = myCell;
  let bestScore = -1e18;

  for (let c = 0; c < maze.nCells; c++) {
    if (!maze.passable[c]) continue;
    const dSelf = myGraph.dist[c];
    if (dSelf > 1e8) continue;

    if (c === AI_MEM.blockedCell && state.frame < AI_MEM.blockedUntil) {
      continue;
    }

    let score = 0;
    const cx = maze.cellX[c];
    const cy = maze.cellY[c];
    const deg = maze.degree[c];

    if (deg <= 1) score -= isFFA ? 95 : 70;
    else if (deg === 2) score += 12;
    else if (deg === 3) score += 18;
    else if (deg >= 4) score += isFFA ? -14 : 6;

    score -= cellBulletDanger[c];
    score -= cellOwnStream[c];

    let minEnemyDist = 1e9;
    let nearestEnemyIdx = 0;
    let losCount = 0;

    for (let i = 0; i < enemies.length; i++) {
      const ed = enemyGraphs[i].dist[c];
      if (ed < minEnemyDist) {
        minEnemyDist = ed;
        nearestEnemyIdx = i;
      }
      const euclid = Math.hypot(enemies[i].x - cx, enemies[i].y - cy);
      if (
        euclid < 340 &&
        segmentClearOfWalls(cx, cy, enemies[i].x, enemies[i].y, 3.0, maze, maze.W, maze.H)
      ) {
        losCount++;
      }
    }

    if (isFFA) {
      if (losCount >= 2) score -= 90 * (losCount - 1);
      for (let i = 0; i < enemies.length; i++) {
        for (let j = i + 1; j < enemies.length; j++) {
          const dBetween = enemyGraphs[i].dist[enemies[j].cell];
          const sumD = enemyGraphs[i].dist[c] + enemyGraphs[j].dist[c];
          if (dBetween < 1e8 && sumD < dBetween + maze.cell * 0.85) {
            score -= 65;
          }
        }
      }

      const idealMin = lowAmmo ? 240 : 185;
      const idealMax = lowAmmo ? 360 : 300;
      if (minEnemyDist < 110) score -= (110 - minEnemyDist) * 1.4;
      else if (minEnemyDist < idealMin) score -= (idealMin - minEnemyDist) * 0.45;
      else if (minEnemyDist > idealMax) score -= (minEnemyDist - idealMax) * 0.28;
      else score += 28;
    } else if (enemies.length === 1) {
      const e = enemies[0];
      const enemyOutAmmo = e.bulletsUsed >= env.bmax - 1;
      const idealMin = lowAmmo ? 220 : enemyOutAmmo ? 115 : 155;
      const idealMax = lowAmmo ? 320 : enemyOutAmmo ? 205 : 255;

      if (minEnemyDist < 85) score -= (85 - minEnemyDist) * 1.5;
      else if (minEnemyDist < idealMin) score -= (idealMin - minEnemyDist) * 0.4;
      else if (minEnemyDist > idealMax) score -= (minEnemyDist - idealMax) * 0.35;
      else score += 32;

      if (losCount === 1 && minEnemyDist >= 130 && minEnemyDist <= 280 && !lowAmmo) {
        score += 14;
      }
    }

    score -= dSelf * 0.08;

    if (c === myCell && AI_MEM.lingerFrames > 20) {
      score -= 45;
    }
    if (dSelf < 35) {
      score -= 18;
    }
    if (c === AI_MEM.navCache.goalCell) {
      score += 24;
    } else if (
      AI_MEM.navCache.goalCell >= 0 &&
      Math.hypot(
        cx - maze.cellX[AI_MEM.navCache.goalCell],
        cy - maze.cellY[AI_MEM.navCache.goalCell]
      ) <=
        maze.cell * 1.5
    ) {
      score += 10;
    }

    if (enemies.length > 0 && nearestEnemyIdx >= 0) {
      const ne = enemies[nearestEnemyIdx];
      if (minEnemyDist > 500) score -= (minEnemyDist - 500) * 0.25;
      if (ne.bulletsUsed === 0 && minEnemyDist < 120) score -= 20;
    }

    if (score > bestScore) {
      bestScore = score;
      bestCell = c;
    }
  }

  if (bestCell === myCell) {
    const edges = maze.adj[myCell];
    let bestNeighbor = myCell;
    let bestNScore = -1e18;
    for (let i = 0; i < edges.length; i++) {
      const nb = edges[i].to;
      if (nb === AI_MEM.blockedCell && state.frame < AI_MEM.blockedUntil) continue;
      let ns = maze.degree[nb] * 12 - cellBulletDanger[nb] - cellOwnStream[nb];
      const ang = Math.atan2(maze.cellY[nb] - you.y, maze.cellX[nb] - you.x);
      ns -= Math.abs(normAngle(ang - you.angle)) * 8;
      if (ns > bestNScore) {
        bestNScore = ns;
        bestNeighbor = nb;
      }
    }
    bestCell = bestNeighbor;
  }

  const goalGraph = computeGraphDistances(maze, bestCell);
  const path = [];
  let cur = myCell;
  let guard = 0;
  while (cur !== -1 && cur !== bestCell && guard < maze.nCells) {
    const nxt = goalGraph.next[cur];
    if (nxt === -1 || nxt === cur) break;
    path.push(nxt);
    cur = nxt;
    guard++;
  }
  if (path.length === 0) path.push(bestCell);

  const sweepR = env.tankR + 2.8;
  let targetX = maze.cellX[path[0]];
  let targetY = maze.cellY[path[0]];
  for (let i = Math.min(path.length - 1, 5); i >= 1; i--) {
    const px = maze.cellX[path[i]];
    const py = maze.cellY[path[i]];
    if (segmentClearOfWalls(you.x, you.y, px, py, sweepR, maze, maze.W, maze.H)) {
      targetX = px;
      targetY = py;
      break;
    }
  }

  AI_MEM.navCache.frame = state.frame;
  AI_MEM.navCache.goalCell = bestCell;
  AI_MEM.navCache.targetX = targetX;
  AI_MEM.navCache.targetY = targetY;
}

function evalAimRay(angle, you, enemies, env, maze, maxFrames) {
  const b = createSpawnedBullet(you.x, you.y, angle, you.vx, you.vy, env, maze);
  let bounces = 0;
  const selfSafeLimit = env.selfSafe - 3;

  for (let f = 1; f <= maxFrames; f++) {
    const px = b.x;
    const py = b.y;
    bounces += stepBulletFrame(b, maze);
    if (bounces > 3) break;

    if (f >= selfSafeLimit) {
      const selfPredX = you.x + you.vx * Math.min(f, 20);
      const selfPredY = you.y + you.vy * Math.min(f, 20);
      const selfR = f <= 52 ? 23 : 16;
      if (distSqPointSeg(selfPredX, selfPredY, px, py, b.x, b.y) < selfR * selfR) {
        return null;
      }
    }

    for (let i = 0; i < enemies.length; i++) {
      const e = enemies[i];
      const ex = e.px[f];
      const ey = e.py[f];
      const hitR = bounces === 0 ? 11.5 : 10.5;
      const d2 = distSqPointSeg(ex, ey, px, py, b.x, b.y);
      if (d2 < hitR * hitR) {
        const score =
          220 -
          f * 1.15 -
          bounces * 22 -
          Math.sqrt(d2) * 1.5 -
          Math.abs(normAngle(angle - you.angle)) * 14;
        return {
          valid: true,
          angle,
          score,
          hitTime: f,
          bounces,
          targetId: e.id,
        };
      }
    }
  }
  return null;
}

function scanBestAim(state, maze, enemies) {
  const you = state.you;
  const env = state.env;
  const maxFrames = 128;
  let best = null;

  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    const dist = Math.hypot(e.x - you.x, e.y - you.y);
    const estT = clampVal(Math.round(dist / env.bspd), 1, maxFrames);
    const leadAng = Math.atan2(e.py[estT] - you.y, e.px[estT] - you.x);
    const directAng = Math.atan2(e.y - you.y, e.x - you.x);
    const cands = [leadAng, directAng, normAngle(leadAng + 0.06), normAngle(leadAng - 0.06)];
    for (let k = 0; k < cands.length; k++) {
      const res = evalAimRay(cands[k], you, enemies, env, maze, maxFrames);
      if (res && (!best || res.score > best.score)) best = res;
    }
  }

  const N_COARSE = 28;
  for (let i = 0; i < N_COARSE; i++) {
    const ang = -Math.PI + (i / N_COARSE) * Math.PI * 2;
    const res = evalAimRay(ang, you, enemies, env, maze, maxFrames);
    if (res && (!best || res.score > best.score)) best = res;
  }

  if (best) {
    const base = best.angle;
    const deltas = [-0.075, -0.045, -0.02, 0.02, 0.045, 0.075];
    for (let i = 0; i < deltas.length; i++) {
      const res = evalAimRay(normAngle(base + deltas[i]), you, enemies, env, maze, maxFrames);
      if (res && res.score > best.score) best = res;
    }
  }

  if (best) {
    AI_MEM.aimCache = {
      frame: state.frame,
      valid: true,
      angle: best.angle,
      score: best.score,
      hitTime: best.hitTime,
      bounces: best.bounces,
      targetId: best.targetId,
    };
  } else {
    AI_MEM.aimCache = {
      frame: state.frame,
      valid: false,
      angle: you.angle,
      score: 0,
      hitTime: 999,
      bounces: 0,
      targetId: null,
    };
  }
}

function chooseEscapeAngle(you, env, maze) {
  let bestAng = normAngle(you.angle + Math.PI * 0.65);
  let bestDist = -1;
  const r = env.tankR + 1.5;
  for (let i = 0; i < 16; i++) {
    const ang = -Math.PI + (i / 16) * Math.PI * 2;
    const ca = Math.cos(ang);
    const sa = Math.sin(ang);
    let maxD = 0;
    for (let d = 8; d <= 160; d += 8) {
      if (pointClearOfWalls(you.x + ca * d, you.y + sa * d, r, maze, maze.W, maze.H)) {
        maxD = d;
      } else {
        break;
      }
    }
    const turnCost = Math.abs(normAngle(ang - you.angle)) * 12;
    const score = maxD - turnCost;
    if (score > bestDist) {
      bestDist = score;
      bestAng = ang;
    }
  }
  return bestAng;
}

function simulateRollout(
  drive0,
  steer0,
  policyMode,
  you,
  desiredHeading,
  evadeAngle,
  env,
  maze,
  enemies,
  bulletData,
  rolloutFrames
) {
  const aiEvery = env.aiEvery || 4;
  const deadzone = Math.max(0.12, env.turn * aiEvery * 0.62);
  const sim = {
    x: you.x,
    y: you.y,
    angle: you.angle,
    vx: you.vx,
    vy: you.vy,
  };

  const trajX = new Float32Array(rolloutFrames + 1);
  const trajY = new Float32Array(rolloutFrames + 1);
  trajX[0] = you.x;
  trajY[0] = you.y;

  let curDrive = drive0;
  let curSteer = steer0;
  let bulletPenalty = 0;
  let hitFrame = 999;

  const realTrajs = bulletData.realTrajs;
  const virtualTrajs = bulletData.virtualTrajs;

  for (let f = 1; f <= rolloutFrames; f++) {
    if (f > aiEvery && (f - 1) % aiEvery === 0) {
      if (policyMode === 0) {
        const diff = normAngle(desiredHeading - sim.angle);
        curSteer = diff > deadzone ? 1 : diff < -deadzone ? -1 : 0;
        curDrive = 1;
      } else if (policyMode === 1) {
        if (f > aiEvery * 3) {
          const diff = normAngle(desiredHeading - sim.angle);
          curSteer = diff > deadzone ? 1 : diff < -deadzone ? -1 : 0;
          curDrive = 1;
        }
      } else {
        const fwdDiff = normAngle(evadeAngle - sim.angle);
        const revDiff = normAngle(evadeAngle - (sim.angle + Math.PI));
        if (drive0 < 0 && Math.abs(revDiff) < Math.abs(fwdDiff) + 0.35) {
          curDrive = -1;
          curSteer = revDiff > deadzone ? 1 : revDiff < -deadzone ? -1 : 0;
        } else {
          curDrive = 1;
          curSteer = fwdDiff > deadzone ? 1 : fwdDiff < -deadzone ? -1 : 0;
        }
      }
    }

    const prevX = sim.x;
    const prevY = sim.y;
    stepTankFrame(sim, curDrive, curSteer, env, maze, enemies);
    trajX[f] = sim.x;
    trajY[f] = sim.y;

    for (let b = 0; b < realTrajs.length; b++) {
      const tr = realTrajs[b];
      if (f > tr.maxF || f <= tr.safeFrames) continue;
      const d1 = distSqPointSeg(sim.x, sim.y, tr.tx[f - 1], tr.ty[f - 1], tr.tx[f], tr.ty[f]);
      const d2 = distSqPointSeg(tr.tx[f], tr.ty[f], prevX, prevY, sim.x, sim.y);
      const minD2 = d1 < d2 ? d1 : d2;

      if (minD2 < 13.8 * 13.8) {
        if (f < hitFrame) hitFrame = f;
        bulletPenalty += 120000 / (f + 2);
      } else if (minD2 < 34 * 34) {
        const d = Math.sqrt(minD2);
        const m = (34 - d) / 20.2;
        bulletPenalty += (m * m * 240) / (1 + f * 0.08);
      }
    }

    for (let v = 0; v < virtualTrajs.length; v++) {
      const vt = virtualTrajs[v];
      if (f > vt.maxF) continue;
      const d2 = distSqPointSeg(sim.x, sim.y, vt.tx[f - 1], vt.ty[f - 1], vt.tx[f], vt.ty[f]);
      if (d2 < 21 * 21) {
        const d = Math.sqrt(d2);
        bulletPenalty += ((21 - d) / 21) * (36 / (1 + f * 0.1));
      }
    }
  }

  for (let b = 0; b < realTrajs.length; b++) {
    const tr = realTrajs[b];
    const endCheck = Math.min(tr.maxF, rolloutFrames + 28);
    for (let f = rolloutFrames + 1; f <= endCheck; f += 2) {
      if (f <= tr.safeFrames) continue;
      const dx = sim.x - tr.tx[f];
      const dy = sim.y - tr.ty[f];
      const d2 = dx * dx + dy * dy;
      if (d2 < 18 * 18) {
        bulletPenalty += 420 / (1 + (f - rolloutFrames) * 0.15);
      }
    }
  }

  return {
    endX: sim.x,
    endY: sim.y,
    endAngle: sim.angle,
    step4Angle: you.angle + steer0 * env.turn * aiEvery,
    trajX,
    trajY,
    bulletPenalty,
    hitFrame,
  };
}

function decideFiring(
  bestDrive,
  bestSteer,
  bestTrajX,
  bestTrajY,
  state,
  maze,
  enemies
) {
  const env = state.env;
  const you = state.you;
  if (enemies.length === 0) return { fire: false, fireOffset: 0 };
  if (you.bullets >= env.bmax) return { fire: false, fireOffset: 0 };

  const aiEvery = env.aiEvery || 4;
  const sinceLast = state.frame - AI_MEM.lastFireFrame;
  const fireOffset = you.bullets === 0 && sinceLast >= env.fcool ? 0 : Math.max(0, env.fcool - sinceLast);
  if (fireOffset >= aiEvery) return { fire: false, fireOffset: 0 };

  const sim = {
    x: you.x,
    y: you.y,
    angle: you.angle,
    vx: you.vx,
    vy: you.vy,
  };
  for (let f = 0; f < fireOffset; f++) {
    stepTankFrame(sim, bestDrive, bestSteer, env, maze, enemies);
  }

  const maxShotF = 132;
  const b = createSpawnedBullet(sim.x, sim.y, sim.angle, sim.vx, sim.vy, env, maze);
  let bounces = 0;
  const selfSafeLimit = env.selfSafe - 3;
  let hitEnemy = null;
  let hitFrame = 999;
  let hitDist = 999;
  let hitBounces = 0;

  for (let f = 1; f <= maxShotF; f++) {
    const px = b.x;
    const py = b.y;
    bounces += stepBulletFrame(b, maze);
    if (bounces > 3) break;

    const myF = Math.min(f + fireOffset, bestTrajX.length - 1);
    if (f >= selfSafeLimit) {
      const mx = bestTrajX[myF];
      const my = bestTrajY[myF];
      const safeR = f <= 52 ? 23.5 : 16.5;
      if (distSqPointSeg(mx, my, px, py, b.x, b.y) < safeR * safeR) {
        return { fire: false, fireOffset: 0 };
      }
    }

    if (!hitEnemy) {
      const ef = Math.min(f + fireOffset, enemies[0].px.length - 1);
      for (let i = 0; i < enemies.length; i++) {
        const e = enemies[i];
        const d2 = distSqPointSeg(e.px[ef], e.py[ef], px, py, b.x, b.y);
        const maxTol =
          bounces === 0
            ? Math.min(19.5, 12.2 + f * 0.11)
            : bounces === 1
            ? 14.2
            : 12.6;
        if (d2 < maxTol * maxTol) {
          hitEnemy = e;
          hitFrame = f;
          hitDist = Math.sqrt(d2);
          hitBounces = bounces;
          break;
        }
      }
    }
  }

  if (!hitEnemy) return { fire: false, fireOffset: 0 };

  const spare = env.bmax - you.bullets;
  if (spare === 1) {
    if (hitBounces > 0 || hitFrame > 40 || hitDist > 13.5) {
      return { fire: false, fireOffset: 0 };
    }
  } else if (spare === 2) {
    if (hitBounces > 1 || hitFrame > 78 || hitDist > 15.0) {
      return { fire: false, fireOffset: 0 };
    }
  } else if (hitBounces >= 2 && (hitFrame > 125 || spare < 3)) {
    return { fire: false, fireOffset: 0 };
  }

  if (hitDist > 11.2 && AI_MEM.aimCache.valid && bestSteer !== 0) {
    const curErr = Math.abs(normAngle(AI_MEM.aimCache.angle - sim.angle));
    const nextAng = sim.angle + bestSteer * env.turn * (aiEvery - fireOffset);
    const nextErr = Math.abs(normAngle(AI_MEM.aimCache.angle - nextAng));
    if (curErr > 0.145 && nextErr < curErr * 0.55) {
      return { fire: false, fireOffset: 0 };
    }
  }

  return { fire: true, fireOffset };
}

function ai(state) {
  try {
    if (!state || !state.you || !state.you.alive) {
      return { up: false, down: false, left: false, right: false, fire: false };
    }

    const env = state.env;
    const you = state.you;

    if (
      state.round !== AI_MEM.round ||
      AI_MEM.lastFrame < 0 ||
      state.frame < AI_MEM.lastFrame ||
      !AI_MEM.maze
    ) {
      AI_MEM.round = state.round;
      AI_MEM.lastFrame = state.frame;
      AI_MEM.maze = buildMazeData(state.arena, env);
      AI_MEM.enemies = Object.create(null);
      AI_MEM.trackedBullets = [];
      AI_MEM.lastFireFrame = -999;
      AI_MEM.prevYouBullets = you.bullets || 0;
      AI_MEM.posHist = [];
      AI_MEM.escapeUntil = -1;
      AI_MEM.escapeAngle = you.angle;
      AI_MEM.lastUnstuckFrame = -999;
      AI_MEM.blockedCell = -1;
      AI_MEM.blockedUntil = -1;
      AI_MEM.lingerCell = -1;
      AI_MEM.lingerFrames = 0;
      AI_MEM.navCache = {
        frame: -999,
        goalCell: -1,
        targetX: state.arena.width * 0.5,
        targetY: state.arena.height * 0.5,
      };
      AI_MEM.aimCache = {
        frame: -999,
        valid: false,
        angle: you.angle,
        score: 0,
        hitTime: 999,
        bounces: 0,
        targetId: null,
      };
      AI_MEM.aimLockFrames = 0;
      AI_MEM.aimCooldownUntil = -1;
      AI_MEM.lastAction = { drive: 1, steer: 0 };
    }

    const maze = AI_MEM.maze;
    const aiEvery = env.aiEvery || 4;
    const dt = Math.max(1, state.frame - AI_MEM.lastFrame);

    if (you.bullets > AI_MEM.prevYouBullets && state.frame - AI_MEM.lastFireFrame > env.fcool) {
      AI_MEM.lastFireFrame = state.frame - Math.min(dt, aiEvery);
    }

    const trackedBullets = syncTrackedBullets(state, dt, maze);
    const enemies = updateAndPredictEnemies(state, maze, 138);
    const bulletData = buildBulletTrajectories(trackedBullets, enemies, you, env, maze, 92);

    const myCell = nearestPassableCell(you.x, you.y, maze);
    if (myCell === AI_MEM.lingerCell) {
      AI_MEM.lingerFrames += dt;
    } else {
      AI_MEM.lingerCell = myCell;
      AI_MEM.lingerFrames = 0;
    }

    AI_MEM.posHist.push({ frame: state.frame, x: you.x, y: you.y });
    while (AI_MEM.posHist.length > 0 && state.frame - AI_MEM.posHist[0].frame > 76) {
      AI_MEM.posHist.shift();
    }

    if (
      state.frame > 64 &&
      state.frame - AI_MEM.lastUnstuckFrame > 48 &&
      enemies.length > 0
    ) {
      let refPos = null;
      for (let i = 0; i < AI_MEM.posHist.length; i++) {
        if (state.frame - AI_MEM.posHist[i].frame >= 54) {
          refPos = AI_MEM.posHist[i];
        } else {
          break;
        }
      }
      if (refPos && Math.hypot(you.x - refPos.x, you.y - refPos.y) < 13.5) {
        AI_MEM.lastUnstuckFrame = state.frame;
        AI_MEM.blockedCell = AI_MEM.navCache.goalCell;
        AI_MEM.blockedUntil = state.frame + 120;
        AI_MEM.escapeAngle = chooseEscapeAngle(you, env, maze);
        AI_MEM.escapeUntil = state.frame + 24;
        AI_MEM.navCache.frame = -999;
      }
    }

    const distToNavTarget = Math.hypot(
      AI_MEM.navCache.targetX - you.x,
      AI_MEM.navCache.targetY - you.y
    );
    if (
      enemies.length > 0 &&
      (state.frame - AI_MEM.navCache.frame >= 12 ||
        distToNavTarget < 24 ||
        AI_MEM.navCache.goalCell < 0)
    ) {
      updateTacticalGoal(state, maze, myCell, enemies, bulletData);
    }

    const aimPeriod = enemies.length === 1 ? 8 : 12;
    let aimTargetAlive = false;
    for (let i = 0; i < enemies.length; i++) {
      if (enemies[i].id === AI_MEM.aimCache.targetId) {
        aimTargetAlive = true;
        break;
      }
    }
    if (
      enemies.length > 0 &&
      you.bullets < env.bmax &&
      (state.frame - AI_MEM.aimCache.frame >= aimPeriod || !aimTargetAlive)
    ) {
      scanBestAim(state, maze, enemies);
    } else if (enemies.length === 0) {
      AI_MEM.aimCache.valid = false;
    }

    let evadeAngle = you.angle;
    let nearestBulletDist = 1e9;
    let hasBulletThreat = false;
    for (let b = 0; b < bulletData.realTrajs.length; b++) {
      const tr = bulletData.realTrajs[b];
      const checkF = Math.min(tr.maxF, 36);
      for (let f = Math.max(1, tr.safeFrames + 1); f <= checkF; f += 2) {
        const dx = you.x - tr.tx[f];
        const dy = you.y - tr.ty[f];
        const d = Math.hypot(dx, dy);
        if (d < 64 && d < nearestBulletDist) {
          nearestBulletDist = d;
          hasBulletThreat = true;
          const bvx = tr.tx[f] - tr.tx[f - 1];
          const bvy = tr.ty[f] - tr.ty[f - 1];
          const cross = bvx * dy - bvy * dx;
          const perpAng = Math.atan2(bvy, bvx) + (cross >= 0 ? Math.PI * 0.5 : -Math.PI * 0.5);
          evadeAngle = perpAng;
        }
      }
    }

    const navAngle =
      state.frame < AI_MEM.escapeUntil
        ? AI_MEM.escapeAngle
        : Math.atan2(AI_MEM.navCache.targetY - you.y, AI_MEM.navCache.targetX - you.x);

    let desiredHeading = navAngle;
    const canFireSoon =
      you.bullets < env.bmax && state.frame - AI_MEM.lastFireFrame >= env.fcool - aiEvery * 2;
    const useAimAssist =
      enemies.length > 0 &&
      AI_MEM.aimCache.valid &&
      canFireSoon &&
      !hasBulletThreat &&
      state.frame >= AI_MEM.escapeUntil &&
      state.frame >= AI_MEM.aimCooldownUntil &&
      (you.bullets < env.bmax - 1 || AI_MEM.aimCache.hitTime <= 42);

    if (useAimAssist) {
      const aimNavDiff = Math.abs(normAngle(AI_MEM.aimCache.angle - navAngle));
      if (aimNavDiff < 0.85 || (AI_MEM.aimCache.hitTime <= 78 && AI_MEM.aimLockFrames < 16)) {
        desiredHeading = AI_MEM.aimCache.angle;
        AI_MEM.aimLockFrames += dt;
        if (AI_MEM.aimLockFrames >= 16) {
          AI_MEM.aimCooldownUntil = state.frame + 28;
          AI_MEM.aimLockFrames = 0;
        }
      } else {
        AI_MEM.aimLockFrames = Math.max(0, AI_MEM.aimLockFrames - dt);
      }
    } else {
      AI_MEM.aimLockFrames = Math.max(0, AI_MEM.aimLockFrames - dt);
    }

    const rolloutFrames = 36;
    const drives = [1, 0, -1];
    const steers = [0, -1, 1];
    const deadzone = Math.max(0.12, env.turn * aiEvery * 0.62);

    let bestDrive = 1;
    let bestSteer = 0;
    let bestScore = -1e18;
    let bestRollout = null;

    const targetX =
      state.frame < AI_MEM.escapeUntil
        ? you.x + Math.cos(AI_MEM.escapeAngle) * 120
        : AI_MEM.navCache.targetX;
    const targetY =
      state.frame < AI_MEM.escapeUntil
        ? you.y + Math.sin(AI_MEM.escapeAngle) * 120
        : AI_MEM.navCache.targetY;
    const startDistTarget = Math.hypot(targetX - you.x, targetY - you.y);

    const noseBlocked = !pointClearOfWalls(
      you.x + Math.cos(you.angle) * 6,
      you.y + Math.sin(you.angle) * 6,
      env.tankR + 1.0,
      maze,
      maze.W,
      maze.H
    );

    for (let di = 0; di < drives.length; di++) {
      const d0 = drives[di];
      for (let si = 0; si < steers.length; si++) {
        const s0 = steers[si];

        const maxPolicies = hasBulletThreat || enemies.length === 0 ? 3 : 2;
        let candBest = null;
        let candScore = -1e18;

        for (let pm = 0; pm < maxPolicies; pm++) {
          const ro = simulateRollout(
            d0,
            s0,
            pm,
            you,
            desiredHeading,
            evadeAngle,
            env,
            maze,
            enemies,
            bulletData,
            rolloutFrames
          );

          let sc = -ro.bulletPenalty;

          if (enemies.length > 0) {
            const endDist = Math.hypot(targetX - ro.endX, targetY - ro.endY);
            sc += (startDistTarget - endDist) * 1.15;

            const headErrNow = Math.abs(normAngle(desiredHeading - you.angle));
            const headErrNext = Math.abs(normAngle(desiredHeading - ro.step4Angle));
            if (headErrNow <= deadzone) {
              if (s0 === 0) sc += 14;
              else sc -= 12;
            } else {
              sc += (headErrNow - headErrNext) * 42;
            }

            if (useAimAssist && AI_MEM.aimCache.valid) {
              const aimErrNext = Math.abs(normAngle(AI_MEM.aimCache.angle - ro.step4Angle));
              sc -= aimErrNext * 22;
            }
          } else {
            const centerBonus =
              -Math.hypot(ro.endX - maze.W * 0.5, ro.endY - maze.H * 0.5) * 0.04;
            sc += centerBonus;
          }

          if (!pointClearOfWalls(ro.endX, ro.endY, env.tankR + 3.5, maze, maze.W, maze.H)) {
            sc -= 18;
          }

          const netMove = Math.hypot(ro.endX - you.x, ro.endY - you.y);
          if (netMove < 10 && enemies.length > 0) {
            sc -= 22;
          }

          if (d0 === 0) sc -= 12;
          else if (d0 === -1) {
            if (hasBulletThreat) sc -= 4;
            else if (noseBlocked && state.frame < AI_MEM.escapeUntil) sc -= 6;
            else sc -= 28;
          }

          if (d0 === AI_MEM.lastAction.drive) sc += 5;
          else if (d0 * AI_MEM.lastAction.drive === -1) sc -= hasBulletThreat ? 3 : 14;

          if (s0 === AI_MEM.lastAction.steer) sc += 4;
          else if (s0 * AI_MEM.lastAction.steer === -1) sc -= 10;

          if (sc > candScore) {
            candScore = sc;
            candBest = ro;
          }
        }

        if (candScore > bestScore) {
          bestScore = candScore;
          bestDrive = d0;
          bestSteer = s0;
          bestRollout = candBest;
        }
      }
    }

    const fireDecision = decideFiring(
      bestDrive,
      bestSteer,
      bestRollout.trajX,
      bestRollout.trajY,
      state,
      maze,
      enemies
    );

    if (fireDecision.fire) {
      AI_MEM.lastFireFrame = state.frame + fireDecision.fireOffset;
      AI_MEM.aimLockFrames = 0;
    }

    AI_MEM.lastFrame = state.frame;
    AI_MEM.prevYouBullets = you.bullets;
    AI_MEM.lastAction.drive = bestDrive;
    AI_MEM.lastAction.steer = bestSteer;

    return {
      up: bestDrive > 0,
      down: bestDrive < 0,
      left: bestSteer < 0,
      right: bestSteer > 0,
      fire: fireDecision.fire,
    };
  } catch (e) {
    return { up: false, down: false, left: false, right: false, fire: false };
  }
}
