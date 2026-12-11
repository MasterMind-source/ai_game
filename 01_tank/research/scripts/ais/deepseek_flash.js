let ROUND_ID = -1;
let MEM = null;

function clamp(v, a, b) {
  return v < a ? a : v > b ? b : v;
}

function normAngle(a) {
  while (a > Math.PI) a -= Math.PI * 2;
  while (a < -Math.PI) a += Math.PI * 2;
  return a;
}

function angleDiff(a, b) {
  return normAngle(a - b);
}

function isCircleClear(x, y, r, walls) {
  const rr = r * r;
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    const cx = Math.max(w.x, Math.min(x, w.x + w.w));
    const cy = Math.max(w.y, Math.min(y, w.y + w.h));
    const dx = x - cx;
    const dy = y - cy;
    if (dx * dx + dy * dy < rr) return false;
  }
  return true;
}

function segmentClear(x1, y1, x2, y2, r, walls) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const d = Math.sqrt(dx * dx + dy * dy);
  const steps = Math.max(1, Math.ceil(d / 3));
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    if (!isCircleClear(x1 + dx * t, y1 + dy * t, r, walls)) return false;
  }
  return true;
}

function cellCenter(id, cell, cols) {
  const cx = id % cols;
  const cy = Math.floor(id / cols);
  return {
    x: cx * cell + cell / 2,
    y: cy * cell + cell / 2
  };
}

function posToCell(x, y, cell, cols, rows) {
  let cx = Math.floor(x / cell);
  let cy = Math.floor(y / cell);
  if (cx < 0) cx = 0;
  else if (cx >= cols) cx = cols - 1;
  if (cy < 0) cy = 0;
  else if (cy >= rows) cy = rows - 1;
  return cy * cols + cx;
}

function buildGraph(cell, cols, rows, walls) {
  const n = cols * rows;
  const graph = new Array(n);
  for (let i = 0; i < n; i++) graph[i] = [];

  for (let y = 0; y < rows; y++) {
    for (let x = 0; x < cols; x++) {
      const id = y * cols + x;

      if (x + 1 < cols) {
        const a = cellCenter(id, cell, cols);
        const b = cellCenter(id + 1, cell, cols);
        if (segmentClear(a.x, a.y, b.x, b.y, 8.3, walls)) {
          graph[id].push(id + 1);
          graph[id + 1].push(id);
        }
      }

      if (y + 1 < rows) {
        const id2 = id + cols;
        const a = cellCenter(id, cell, cols);
        const b = cellCenter(id2, cell, cols);
        if (segmentClear(a.x, a.y, b.x, b.y, 8.3, walls)) {
          graph[id].push(id2);
          graph[id2].push(id);
        }
      }
    }
  }

  return graph;
}

function heuristic(a, b, cols) {
  const ax = a % cols;
  const ay = Math.floor(a / cols);
  const bx = b % cols;
  const by = Math.floor(b / cols);
  return Math.abs(ax - bx) + Math.abs(ay - by);
}

function aStar(start, target, graph, cols, rows) {
  if (start === target) return [start];

  const n = graph.length;
  const gs = new Array(n).fill(Infinity);
  const fs = new Array(n).fill(Infinity);
  const came = new Array(n).fill(-1);
  const inOpen = new Array(n).fill(false);
  const open = [start];

  gs[start] = 0;
  fs[start] = heuristic(start, target, cols);
  inOpen[start] = true;

  while (open.length > 0) {
    let bestIndex = 0;
    let bestScore = fs[open[0]];
    for (let i = 1; i < open.length; i++) {
      const id = open[i];
      if (fs[id] < bestScore) {
        bestScore = fs[id];
        bestIndex = i;
      }
    }

    const cur = open.splice(bestIndex, 1)[0];
    inOpen[cur] = false;

    if (cur === target) {
      const path = [];
      let p = cur;
      while (p !== -1) {
        path.push(p);
        p = came[p];
      }
      path.reverse();
      return path;
    }

    const neighbours = graph[cur];
    for (let i = 0; i < neighbours.length; i++) {
      const nb = neighbours[i];
      const tentative = gs[cur] + 1;
      if (tentative < gs[nb]) {
        came[nb] = cur;
        gs[nb] = tentative;
        fs[nb] = tentative + heuristic(nb, target, cols);
        if (!inOpen[nb]) {
          open.push(nb);
          inOpen[nb] = true;
        }
      }
    }
  }

  return [start];
}

function stepBullet(pos, walls, radius) {
  const rr = radius || 2.5;
  const sub = 3;

  for (let s = 0; s < sub; s++) {
    pos.x += pos.vx / sub;
    pos.y += pos.vy / sub;

    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      const cx = Math.max(w.x, Math.min(pos.x, w.x + w.w));
      const cy = Math.max(w.y, Math.min(pos.y, w.y + w.h));
      const dx = pos.x - cx;
      const dy = pos.y - cy;
      const d2 = dx * dx + dy * dy;

      if (d2 < rr * rr) {
        const d = Math.sqrt(d2);
        let nx, ny, pen;

        if (d > 1e-7) {
          nx = dx / d;
          ny = dy / d;
          pen = rr - d;
        } else {
          const left = pos.x - w.x;
          const right = w.x + w.w - pos.x;
          const top = pos.y - w.y;
          const bottom = w.y + w.h - pos.y;
          const mn = Math.min(left, right, top, bottom);

          if (mn === left) {
            nx = -1;
            ny = 0;
            pen = rr + left;
          } else if (mn === right) {
            nx = 1;
            ny = 0;
            pen = rr + right;
          } else if (mn === top) {
            nx = 0;
            ny = -1;
            pen = rr + top;
          } else {
            nx = 0;
            ny = 1;
            pen = rr + bottom;
          }
        }

        pos.x += nx * pen;
        pos.y += ny * pen;

        const vn = pos.vx * nx + pos.vy * ny;
        if (vn < 0) {
          pos.vx -= 2 * vn * nx;
          pos.vy -= 2 * vn * ny;
        }
        break;
      }
    }
  }
}

function predictBulletPaths(bullets, walls, frames) {
  const out = [];

  for (let i = 0; i < bullets.length; i++) {
    const b = bullets[i];
    const pos = { x: b.x, y: b.y, vx: b.vx, vy: b.vy };
    const arr = new Array(frames + 1);
    arr[0] = { x: pos.x, y: pos.y };

    for (let f = 1; f <= frames; f++) {
      stepBullet(pos, walls, 2.5);
      arr[f] = { x: pos.x, y: pos.y };
    }

    out.push(arr);
  }

  return out;
}

function resolveTankWalls(t, r, walls) {
  for (let iter = 0; iter < 3; iter++) {
    let collided = false;

    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      const cx = Math.max(w.x, Math.min(t.x, w.x + w.w));
      const cy = Math.max(w.y, Math.min(t.y, w.y + w.h));
      const dx = t.x - cx;
      const dy = t.y - cy;
      const d2 = dx * dx + dy * dy;

      if (d2 < r * r) {
        collided = true;
        const d = Math.sqrt(d2);
        let nx, ny, pen;

        if (d > 1e-7) {
          nx = dx / d;
          ny = dy / d;
          pen = r - d;
        } else {
          const left = t.x - w.x;
          const right = w.x + w.w - t.x;
          const top = t.y - w.y;
          const bottom = w.y + w.h - t.y;
          const mn = Math.min(left, right, top, bottom);

          if (mn === left) {
            nx = -1;
            ny = 0;
            pen = left + r;
          } else if (mn === right) {
            nx = 1;
            ny = 0;
            pen = right + r;
          } else if (mn === top) {
            nx = 0;
            ny = -1;
            pen = top + r;
          } else {
            nx = 0;
            ny = 1;
            pen = bottom + r;
          }
        }

        t.x += nx * pen;
        t.y += ny * pen;

        const vn = t.vx * nx + t.vy * ny;
        if (vn < 0) {
          const e = 0.2;
          t.vx -= (1 + e) * vn * nx;
          t.vy -= (1 + e) * vn * ny;
        }
      }
    }

    if (!collided) break;
  }
}

function simulateTank(start, env, walls, turnDir, moveDir, frames) {
  let x = start.x;
  let y = start.y;
  let angle = start.angle;
  let vx = start.vx || 0;
  let vy = start.vy || 0;

  const r = env.tankR || 9;
  const turn = env.turn || 0.055;
  const acc = env.acc || 0.22;
  const fric = env.fric || 0.9;
  const vmax = env.vmax || 2.4;

  const positions = [];

  for (let f = 0; f < frames; f++) {
    if (turnDir !== 0) angle += turnDir * turn;

    if (moveDir > 0) {
      vx += Math.cos(angle) * acc;
      vy += Math.sin(angle) * acc;
    } else if (moveDir < 0) {
      vx -= Math.cos(angle) * acc;
      vy -= Math.sin(angle) * acc;
    }

    vx *= fric;
    vy *= fric;

    const sp = Math.sqrt(vx * vx + vy * vy);
    if (sp > vmax) {
      vx = vx / sp * vmax;
      vy = vy / sp * vmax;
    }

    x += vx;
    y += vy;

    const temp = { x, y, vx, vy };
    resolveTankWalls(temp, r, walls);
    x = temp.x;
    y = temp.y;
    vx = temp.vx;
    vy = temp.vy;

    positions.push({ x, y, angle, vx, vy });
  }

  return { x, y, angle, vx, vy, positions };
}

function computeLeadAngle(you, enemy, evx, evy, env) {
  const bspd = env.bspd || 3.4;
  const dx = enemy.x - you.x;
  const dy = enemy.y - you.y;
  const dist = Math.sqrt(dx * dx + dy * dy);

  if (dist < 1) return you.angle;
  if (dist < 35) return Math.atan2(dy, dx);

  let t = dist / bspd;
  const ownVx = you.vx || 0;
  const ownVy = you.vy || 0;

  for (let iter = 0; iter < 6; iter++) {
    const ax = enemy.x + evx * t;
    const ay = enemy.y + evy * t;
    const rx = ax - you.x;
    const ry = ay - you.y;

    const reqX = rx / t - ownVx * 0.35;
    const reqY = ry / t - ownVy * 0.35;
    const len = Math.sqrt(reqX * reqX + reqY * reqY) || 1;
    const dirX = reqX / len;
    const dirY = reqY / len;

    const vx = dirX * bspd + ownVx * 0.35;
    const vy = dirY * bspd + ownVy * 0.35;

    const rvx = vx - evx;
    const rvy = vy - evy;
    const den = rvx * rvx + rvy * rvy;

    let nt = dist / bspd;
    if (den > 1e-6) {
      nt = (dx * rvx + dy * rvy) / den;
      if (!(nt > 0.001)) nt = dist / bspd;
    }

    if (nt > 4) nt = 4;
    if (Math.abs(nt - t) < 0.005) {
      t = nt;
      break;
    }
    t = nt;
  }

  const ax = enemy.x + evx * t;
  const ay = enemy.y + evy * t;
  const rx = ax - you.x;
  const ry = ay - you.y;
  const reqX = rx / t - ownVx * 0.35;
  const reqY = ry / t - ownVy * 0.35;

  return Math.atan2(reqY, reqX);
}

function simulateShot(angle, enemy, evx, evy, you, env, walls) {
  const bspd = env.bspd || 3.4;
  const dirX = Math.cos(angle);
  const dirY = Math.sin(angle);

  let sx = you.x + dirX * 12;
  let sy = you.y + dirY * 12;

  for (let k = 0; k < 14 && !isCircleClear(sx, sy, 2.6, walls); k++) {
    sx -= dirX;
    sy -= dirY;
  }

  if (!isCircleClear(sx, sy, 2.6, walls)) {
    sx = you.x;
    sy = you.y;
  }

  const pos = {
    x: sx,
    y: sy,
    vx: dirX * bspd + (you.vx || 0) * 0.35,
    vy: dirY * bspd + (you.vy || 0) * 0.35
  };

  let selfRisk = false;
  const maxFrames = 240;

  for (let f = 1; f <= maxFrames; f++) {
    stepBullet(pos, walls, 2.5);

    const ex = enemy.x + evx * f;
    const ey = enemy.y + evy * f;
    const edx = pos.x - ex;
    const edy = pos.y - ey;
    const enemyDist2 = edx * edx + edy * edy;

    if (enemyDist2 < 12.5 * 12.5) {
      return { hit: true, hitFrame: f, selfRisk: false };
    }

    if (f > 20) {
      const sdx = pos.x - you.x;
      const sdy = pos.y - you.y;
      if (sdx * sdx + sdy * sdy < 11.5 * 11.5) {
        selfRisk = true;
        break;
      }
    }
  }

  return { hit: false, hitFrame: -1, selfRisk };
}

function chooseWaypoint(you, enemy, visible, walls, cell, cols, rows, graph) {
  const start = posToCell(you.x, you.y, cell, cols, rows);
  const target = posToCell(enemy.x, enemy.y, cell, cols, rows);
  const path = aStar(start, target, graph, cols, rows);

  let way = { x: enemy.x, y: enemy.y };

  if (path.length > 1) {
    let found = false;
    for (let i = path.length - 1; i >= 1; i--) {
      const c = cellCenter(path[i], cell, cols);
      if (segmentClear(you.x, you.y, c.x, c.y, 8.4, walls)) {
        way = c;
        found = true;
        break;
      }
    }
    if (!found) way = cellCenter(path[1], cell, cols);
  } else if (start !== target) {
    way = cellCenter(target, cell, cols);
  }

  if (visible) {
    way = { x: enemy.x, y: enemy.y };
  } else if (path.length > 1) {
    const dx = way.x - you.x;
    const dy = way.y - you.y;
    if (dx * dx + dy * dy < 100) {
      way = cellCenter(path[1], cell, cols);
    }
  }

  return { way, path, start, target };
}

function initMemory(state) {
  const arena = state.arena;
  const env = state.env;
  const cell = arena.cell;
  const cols = Math.round(arena.width / cell);
  const rows = Math.round(arena.height / cell);
  const walls = arena.walls;

  return {
    env,
    walls,
    cell,
    cols,
    rows,
    graph: buildGraph(cell, cols, rows, walls),
    prevYouAngle: null,
    prevControls: null,
    leftDelta: -1,
    prevEnemyFrame: null,
    prevEnemyX: 0,
    prevEnemyY: 0,
    enemyVx: 0,
    enemyVy: 0,
    lastFireFrame: -999
  };
}

function ai(state) {
  if (state.round !== ROUND_ID) {
    ROUND_ID = state.round;
    MEM = initMemory(state);
  }

  const M = MEM;
  const you = state.you;

  if (!you || !you.alive) {
    return {
      forward: false,
      backward: false,
      left: false,
      right: false,
      fire: false
    };
  }

  if (M.prevYouAngle !== null && M.prevControls !== null) {
    const delta = normAngle(you.angle - M.prevYouAngle);
    if (Math.abs(delta) > 0.005) {
      if (M.prevControls.left && !M.prevControls.right) {
        M.leftDelta = delta > 0 ? 1 : -1;
      } else if (M.prevControls.right && !M.prevControls.left) {
        M.leftDelta = delta > 0 ? -1 : 1;
      }
    }
  }

  let enemy = null;
  for (let i = 0; i < state.tanks.length; i++) {
    if (!state.tanks[i].isYou) {
      enemy = state.tanks[i];
      break;
    }
  }

  if (enemy) {
    if (M.prevEnemyFrame !== null) {
      const dt = state.frame - M.prevEnemyFrame;
      if (dt > 0 && dt < 20) {
        const rvx = (enemy.x - M.prevEnemyX) / dt;
        const rvy = (enemy.y - M.prevEnemyY) / dt;

        if (Math.abs(rvx) < 20 && Math.abs(rvy) < 20) {
          M.enemyVx = M.enemyVx * 0.25 + rvx * 0.75;
          M.enemyVy = M.enemyVy * 0.25 + rvy * 0.75;
        }
      }
    }

    M.prevEnemyFrame = state.frame;
    M.prevEnemyX = enemy.x;
    M.prevEnemyY = enemy.y;
  }

  if (!enemy || !enemy.alive) {
    M.prevYouAngle = you.angle;
    M.prevControls = { left: false, right: false };
    return {
      forward: false,
      backward: false,
      left: false,
      right: false,
      fire: false
    };
  }

  const visible = segmentClear(you.x, you.y, enemy.x, enemy.y, 2.6, M.walls);
  const route = chooseWaypoint(
    you,
    enemy,
    visible,
    M.walls,
    M.cell,
    M.cols,
    M.rows,
    M.graph
  );

  const way = route.way;
  const dxEnemy = enemy.x - you.x;
  const dyEnemy = enemy.y - you.y;
  const enemyDist = Math.sqrt(dxEnemy * dxEnemy + dyEnemy * dyEnemy);

  let aimAngle;
  if (visible) {
    if (enemyDist < 35) {
      aimAngle = Math.atan2(dyEnemy, dxEnemy);
    } else {
      aimAngle = computeLeadAngle(you, enemy, M.enemyVx, M.enemyVy, M.env);
    }
  } else {
    const wdx = way.x - you.x;
    const wdy = way.y - you.y;
    aimAngle = Math.atan2(wdy, wdx);
  }

  const horizon = 16;
  const bulletPaths = predictBulletPaths(state.bullets, M.walls, horizon);

  let bestScore = -1e100;
  let bestTurn = 0;
  let bestMove = 0;

  for (let turnDir = -1; turnDir <= 1; turnDir++) {
    for (let moveDir = -1; moveDir <= 1; moveDir++) {
      const sim = simulateTank(
        you,
        M.env,
        M.walls,
        turnDir,
        moveDir,
        horizon
      );

      let score = 0;

      const d0x = you.x - way.x;
      const d0y = you.y - way.y;
      const d1x = sim.x - way.x;
      const d1y = sim.y - way.y;
      const d0 = Math.sqrt(d0x * d0x + d0y * d0y);
      const d1 = Math.sqrt(d1x * d1x + d1y * d1y);

      score += (d0 - d1) * 3.2;

      const ad = Math.abs(normAngle(aimAngle - sim.angle));
      score -= ad * (visible ? 150 : 110);

      if (moveDir < 0) score -= 28;

      if (visible && enemyDist > 180 && moveDir > 0) {
        if (Math.abs(normAngle(aimAngle - you.angle)) < 0.35) {
          score += 12;
        }
      }

      for (let bi = 0; bi < bulletPaths.length; bi++) {
        const arr = bulletPaths[bi];

        for (let f = 1; f <= horizon; f++) {
          const p = sim.positions[f - 1];
          const bpos = arr[f];
          const dx = p.x - bpos.x;
          const dy = p.y - bpos.y;
          const d2 = dx * dx + dy * dy;

          if (d2 < 27 * 27) {
            const d = Math.sqrt(d2);
            const timeWeight = 1 + (horizon - f) / horizon;

            if (d < 13.5) {
              score -= 20000000;
            } else {
              const z = 27 - d;
              score -= z * z * 70 * timeWeight;
            }
          }
        }
      }

      let tie = (state.frame * 17 + (turnDir + 2) * 7 + (moveDir + 2) * 11) % 13;
      if (tie < 0) tie += 13;
      score += tie * 0.001;

      if (score > bestScore) {
        bestScore = score;
        bestTurn = turnDir;
        bestMove = moveDir;
      }
    }
  }

  let fire = false;

  if (
    enemy &&
    enemy.alive &&
    you.bullets < 5 &&
    state.frame - M.lastFireFrame >= 8 &&
    bestTurn === 0
  ) {
    const shot = simulateShot(
      you.angle,
      enemy,
      M.enemyVx,
      M.enemyVy,
      you,
      M.env,
      M.walls
    );

    const aimError = Math.abs(normAngle(aimAngle - you.angle));

    if (
      (shot.hit && !shot.selfRisk) ||
      (visible && aimError < 0.03 && !shot.selfRisk)
    ) {
      fire = true;
      M.lastFireFrame = state.frame;
    }
  }

  let left = false;
  let right = false;

  if (bestTurn > 0) {
    if (M.leftDelta > 0) left = true;
    else right = true;
  } else if (bestTurn < 0) {
    if (M.leftDelta > 0) right = true;
    else left = true;
  }

  const out = {
    forward: bestMove > 0,
    backward: bestMove < 0,
    left,
    right,
    fire
  };

  M.prevYouAngle = you.angle;
  M.prevControls = { left, right };

  return out;
}
