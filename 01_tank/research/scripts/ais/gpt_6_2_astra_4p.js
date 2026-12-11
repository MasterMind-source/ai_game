let memory = {
  round: null,
  graph: null,
  walls: null,
  enemyHist: new Map(),
  targetId: null,
  path: null,
  pathIndex: 0,
  pathFrame: -999999,
  pathTargetCell: -1,
  lastFireFrame: -999999,
  aimFrame: -999999,
  aimTargetId: null,
  aimAngle: 0,
  aimGood: false,
  drive: 1,
  unstuck: 0,
  stuckAnchor: null
};

function clamp(v, a, b) {
  return Math.max(a, Math.min(b, v));
}

function angleWrap(a) {
  while (a > Math.PI) a -= Math.PI * 2;
  while (a < -Math.PI) a += Math.PI * 2;
  return a;
}

function circleRect(x, y, r, rect) {
  const qx = clamp(x, rect.x, rect.x + rect.w);
  const qy = clamp(y, rect.y, rect.y + rect.h);
  const dx = x - qx;
  const dy = y - qy;
  return dx * dx + dy * dy <= r * r;
}

function segmentClear(x1, y1, x2, y2, radius, walls) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const n = Math.max(1, Math.ceil(Math.hypot(dx, dy) / 3));
  for (let i = 0; i <= n; i++) {
    const t = i / n;
    const x = x1 + dx * t;
    const y = y1 + dy * t;
    for (let j = 0; j < walls.length; j++) {
      if (circleRect(x, y, radius, walls[j])) return false;
    }
  }
  return true;
}

function wallHit(x, y, radius, walls) {
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    if (!circleRect(x, y, radius, w)) continue;

    const qx = clamp(x, w.x, w.x + w.w);
    const qy = clamp(y, w.y, w.y + w.h);
    let nx = x - qx;
    let ny = y - qy;
    const len = Math.hypot(nx, ny);

    if (len > 1e-6) {
      return { wall: w, nx: nx / len, ny: ny / len };
    }

    const dl = Math.abs(x - w.x);
    const dr = Math.abs(x - (w.x + w.w));
    const dt = Math.abs(y - w.y);
    const db = Math.abs(y - (w.y + w.h));
    const m = Math.min(dl, dr, dt, db);

    if (m === dl) return { wall: w, nx: -1, ny: 0 };
    if (m === dr) return { wall: w, nx: 1, ny: 0 };
    if (m === dt) return { wall: w, nx: 0, ny: -1 };
    return { wall: w, nx: 0, ny: 1 };
  }
  return null;
}

function nearestCell(x, y, cols, rows, cell, passable) {
  let best = -1;
  let bestD = Infinity;

  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const id = r * cols + c;
      if (!passable[id]) continue;
      const cx = (c + 0.5) * cell;
      const cy = (r + 0.5) * cell;
      const d = (x - cx) * (x - cx) + (y - cy) * (y - cy);
      if (d < bestD) {
        bestD = d;
        best = id;
      }
    }
  }

  return best;
}

function buildGraph(arena, env) {
  const cell = env.cell;
  const cols = Math.max(1, Math.round(arena.width / cell));
  const rows = Math.max(1, Math.round(arena.height / cell));
  const total = cols * rows;
  const passable = new Array(total).fill(true);
  const adj = new Array(total);

  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const id = r * cols + c;
      const x = (c + 0.5) * cell;
      const y = (r + 0.5) * cell;

      for (let i = 0; i < arena.walls.length; i++) {
        if (circleRect(x, y, env.tankR, arena.walls[i])) {
          passable[id] = false;
          break;
        }
      }
    }
  }

  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const id = r * cols + c;
      adj[id] = [];
      if (!passable[id]) continue;

      const x = (c + 0.5) * cell;
      const y = (r + 0.5) * cell;
      const dirs = [[1, 0], [-1, 0], [0, 1], [0, -1]];

      for (let i = 0; i < dirs.length; i++) {
        const nc = c + dirs[i][0];
        const nr = r + dirs[i][1];
        if (nc < 0 || nc >= cols || nr < 0 || nr >= rows) continue;

        const nid = nr * cols + nc;
        if (!passable[nid]) continue;

        const nx = (nc + 0.5) * cell;
        const ny = (nr + 0.5) * cell;
        if (segmentClear(x, y, nx, ny, env.tankR, arena.walls)) {
          adj[id].push(nid);
        }
      }
    }
  }

  return { cols, rows, cell, passable, adj };
}

function findPath(graph, start, goal) {
  if (start < 0 || goal < 0) return [];
  if (start === goal) return [start];

  const parent = new Int32Array(graph.passable.length);
  parent.fill(-2);

  const queue = new Int32Array(graph.passable.length);
  let head = 0;
  let tail = 0;

  parent[start] = -1;
  queue[tail++] = start;

  while (head < tail) {
    const cur = queue[head++];
    const next = graph.adj[cur];

    for (let i = 0; i < next.length; i++) {
      const n = next[i];
      if (parent[n] !== -2) continue;
      parent[n] = cur;
      if (n === goal) {
        head = tail;
        break;
      }
      queue[tail++] = n;
    }
  }

  if (parent[goal] === -2) return [];

  const path = [];
  let cur = goal;
  while (cur !== -1) {
    path.push(cur);
    cur = parent[cur];
  }
  path.reverse();
  return path;
}

function cellCenter(id, graph) {
  const c = id % graph.cols;
  const r = Math.floor(id / graph.cols);
  return {
    x: (c + 0.5) * graph.cell,
    y: (r + 0.5) * graph.cell
  };
}

function predictEnemy(t, history, frame) {
  const h = history.get(t.id);
  let vx = 0;
  let vy = 0;

  if (h && h.alive && frame > h.frame) {
    const dt = frame - h.frame;
    vx = clamp((t.x - h.x) / dt, -3.5, 3.5);
    vy = clamp((t.y - h.y) / dt, -3.5, 3.5);
  }

  return { x: t.x, y: t.y, vx, vy };
}

function simulateBullet(x, y, vx, vy, target, arena, env, horizon) {
  let best = Infinity;
  const walls = arena.walls;
  const sx = arena.width;
  const sy = arena.height;

  for (let f = 0; f < horizon; f++) {
    const tx = clamp(target.x + target.vx * f, 0, sx);
    const ty = clamp(target.y + target.vy * f, 0, sy);

    for (let s = 0; s < 3; s++) {
      const ox = x;
      const oy = y;
      const nx = x + vx / 3;
      const ny = y + vy / 3;
      const hit = wallHit(nx, ny, 2.5, walls);

      if (hit) {
        if (Math.abs(hit.nx) > 0.35) vx = -vx;
        if (Math.abs(hit.ny) > 0.35) vy = -vy;
        x = ox + hit.nx * 2.8;
        y = oy + hit.ny * 2.8;
      } else {
        x = nx;
        y = ny;

        if (x < 2.5) {
          x = 2.5;
          vx = Math.abs(vx);
        } else if (x > sx - 2.5) {
          x = sx - 2.5;
          vx = -Math.abs(vx);
        }

        if (y < 2.5) {
          y = 2.5;
          vy = Math.abs(vy);
        } else if (y > sy - 2.5) {
          y = sy - 2.5;
          vy = -Math.abs(vy);
        }
      }
    }

    const d = Math.hypot(x - tx, y - ty);
    if (d < best) best = d;
    if (d < 12) return 0;
  }

  return best;
}

function findAim(you, target, arena, env) {
  const base = Math.atan2(target.y - you.y, target.x - you.x);
  const direct = segmentClear(you.x, you.y, target.x, target.y, 2.5, arena.walls);

  if (direct) {
    return { angle: base, good: true };
  }

  const candidates = [];
  for (let i = 0; i < 24; i++) {
    candidates.push((Math.PI * 2 * i) / 24);
  }

  let bestAngle = base;
  let bestScore = Infinity;
  const inherited = 0.35 * Math.hypot(you.vx || 0, you.vy || 0);

  for (let i = 0; i < candidates.length; i++) {
    const a = candidates[i];
    const speed = env.bspd + inherited;
    const vx = Math.cos(a) * speed + (you.vx || 0) * 0.35;
    const vy = Math.sin(a) * speed + (you.vy || 0) * 0.35;
    const score = simulateBullet(
      you.x,
      you.y,
      vx,
      vy,
      target,
      arena,
      env,
      100
    );

    if (score < bestScore) {
      bestScore = score;
      bestAngle = a;
    }
  }

  return {
    angle: bestAngle,
    good: bestScore < 28
  };
}

function findBulletThreat(state) {
  const you = state.you;
  const bullets = state.bullets || [];
  const walls = state.arena.walls;
  let best = null;

  for (let i = 0; i < bullets.length; i++) {
    const b = bullets[i];

    if (
      b.owner === you.id &&
      state.frame - memory.lastFireFrame < 20
    ) {
      continue;
    }

    let x = b.x;
    let y = b.y;
    let vx = b.vx;
    let vy = b.vy;
    let closest = Infinity;
    let closestFrame = 0;

    for (let f = 0; f < 42; f++) {
      for (let s = 0; s < 3; s++) {
        const nx = x + vx / 3;
        const ny = y + vy / 3;
        const hit = wallHit(nx, ny, 2.5, walls);

        if (hit) {
          if (Math.abs(hit.nx) > 0.35) vx = -vx;
          if (Math.abs(hit.ny) > 0.35) vy = -vy;
          x += hit.nx * 2.8;
          y += hit.ny * 2.8;
        } else {
          x = nx;
          y = ny;
        }

        x = clamp(x, 2.5, state.arena.width - 2.5);
        y = clamp(y, 2.5, state.arena.height - 2.5);
      }

      const px = you.x + (you.vx || 0) * f * 0.5;
      const py = you.y + (you.vy || 0) * f * 0.5;
      const d = Math.hypot(x - px, y - py);

      if (d < closest) {
        closest = d;
        closestFrame = f;
      }

      if (closest < 16) break;
    }

    if (closest < 34 && (!best || closest < best.distance)) {
      best = {
        bullet: b,
        distance: closest,
        frame: closestFrame,
        vx,
        vy
      };
    }
  }

  return best;
}

function chooseTarget(state) {
  const you = state.you;
  const enemies = [];

  for (let i = 0; i < state.tanks.length; i++) {
    const t = state.tanks[i];
    if (t.id === you.id || t.isYou || !t.alive) continue;

    const d = Math.hypot(t.x - you.x, t.y - you.y);
    const visible = segmentClear(
      you.x,
      you.y,
      t.x,
      t.y,
      2.5,
      state.arena.walls
    );

    let score = d;
    if (visible) score -= 55;
    if (t.id === memory.targetId) score -= 24;

    enemies.push({ tank: t, score });
  }

  enemies.sort((a, b) => a.score - b.score);
  return enemies.length ? enemies[0].tank : null;
}

function ai(state) {
  const neutral = {
    up: false,
    down: false,
    left: false,
    right: false,
    fire: false
  };

  try {
    const env = state.env;
    const you = state.you;

    if (memory.round !== state.round) {
      memory.round = state.round;
      memory.graph = buildGraph(state.arena, env);
      memory.walls = state.arena.walls;
      memory.enemyHist = new Map();
      memory.targetId = null;
      memory.path = null;
      memory.pathIndex = 0;
      memory.pathFrame = -999999;
      memory.pathTargetCell = -1;
      memory.lastFireFrame = -999999;
      memory.aimFrame = -999999;
      memory.aimTargetId = null;
      memory.aimGood = false;
      memory.drive = 1;
      memory.unstuck = 0;
      memory.stuckAnchor = {
        frame: state.frame,
        x: you.x,
        y: you.y
      };
    }

    for (let i = 0; i < state.tanks.length; i++) {
      const t = state.tanks[i];
      if (t.id === you.id || t.isYou) continue;

      const old = memory.enemyHist.get(t.id);
      if (t.alive) {
        memory.enemyHist.set(t.id, {
          x: t.x,
          y: t.y,
          frame: state.frame,
          alive: true,
          vx: old && old.alive
            ? (t.x - old.x) / Math.max(1, state.frame - old.frame)
            : 0,
          vy: old && old.alive
            ? (t.y - old.y) / Math.max(1, state.frame - old.frame)
            : 0
        });
      } else {
        memory.enemyHist.set(t.id, {
          x: t.x,
          y: t.y,
          frame: state.frame,
          alive: false,
          vx: 0,
          vy: 0
        });
      }
    }

    const target = chooseTarget(state);
    if (target) memory.targetId = target.id;

    let threat = findBulletThreat(state);
    let dodge = false;
    let desiredAngle = you.angle;
    let forceDown = false;

    if (threat) {
      dodge = true;

      const dx = you.x - threat.bullet.x;
      const dy = you.y - threat.bullet.y;
      const d = Math.hypot(dx, dy) || 1;
      const px = -threat.bullet.vy;
      const py = threat.bullet.vx;
      const plen = Math.hypot(px, py) || 1;
      const p1x = px / plen;
      const p1y = py / plen;
      const p2x = -p1x;
      const p2y = -p1y;
      const dot1 = p1x * dx + p1y * dy;
      const dot2 = p2x * dx + p2y * dy;
      const ex = dot1 > dot2 ? p1x : p2x;
      const ey = dot1 > dot2 ? p1y : p2y;

      desiredAngle = Math.atan2(
        d < 24 ? ey : (dx / d + ex) * 0.5,
        d < 24 ? ex : (dy / d + ey) * 0.5
      );

      forceDown = threat.distance < 19 && threat.frame < 8;
    } else if (target) {
      const predicted = predictEnemy(target, memory.enemyHist, state.frame);
      const graph = memory.graph;
      const startCell = nearestCell(
        you.x,
        you.y,
        graph.cols,
        graph.rows,
        graph.cell,
        graph.passable
      );
      const targetCell = nearestCell(
        predicted.x,
        predicted.y,
        graph.cols,
        graph.rows,
        graph.cell,
        graph.passable
      );

      const needPath =
        !memory.path ||
        state.frame - memory.pathFrame >= 16 ||
        memory.pathTargetCell !== targetCell ||
        memory.pathIndex >= memory.path.length;

      if (needPath) {
        memory.path = findPath(graph, startCell, targetCell);
        memory.pathIndex = memory.path.length > 1 ? 1 : 0;
        memory.pathFrame = state.frame;
        memory.pathTargetCell = targetCell;
      }

      while (
        memory.path &&
        memory.pathIndex < memory.path.length - 1
      ) {
        const here = memory.path[memory.pathIndex];
        const next = memory.path[memory.pathIndex + 1];
        const hp = cellCenter(here, graph);
        const np = cellCenter(next, graph);

        if (
          segmentClear(
            you.x,
            you.y,
            np.x,
            np.y,
            env.tankR,
            state.arena.walls
          )
        ) {
          memory.pathIndex++;
        } else {
          break;
        }
      }

      let wx = predicted.x;
      let wy = predicted.y;

      if (memory.path && memory.pathIndex < memory.path.length) {
        const p = cellCenter(memory.path[memory.pathIndex], graph);
        wx = p.x;
        wy = p.y;

        if (Math.hypot(wx - you.x, wy - you.y) < 13) {
          memory.pathIndex++;
        }
      }

      desiredAngle = Math.atan2(wy - you.y, wx - you.x);
    }

    if (
      !memory.stuckAnchor ||
      state.frame - memory.stuckAnchor.frame >= 60
    ) {
      if (memory.stuckAnchor) {
        const moved = Math.hypot(
          you.x - memory.stuckAnchor.x,
          you.y - memory.stuckAnchor.y
        );

        if (moved < 12 && !dodge) {
          memory.unstuck = 20;
          memory.path = null;
          memory.pathIndex = 0;
        }
      }

      memory.stuckAnchor = {
        frame: state.frame,
        x: you.x,
        y: you.y
      };
    }

    if (memory.unstuck > 0) {
      memory.unstuck -= env.aiEvery;
      desiredAngle = you.angle + (state.frame % 8 < 4 ? 1.8 : -1.8);
      memory.drive = -1;
    } else if (!dodge) {
      const err = Math.abs(angleWrap(desiredAngle - you.angle));
      const preferred = err > 1.95 ? -1 : 1;

      if (
        preferred !== memory.drive &&
        (err > 2.45 || memory.drive === 0)
      ) {
        memory.drive = preferred;
      } else if (memory.drive === 0) {
        memory.drive = preferred;
      }
    }

    const turnError = angleWrap(desiredAngle - you.angle);
    const turnDeadzone = 0.145;
    const left = turnError < -turnDeadzone;
    const right = turnError > turnDeadzone;

    let up = memory.drive > 0;
    let down = memory.drive < 0;

    if (forceDown) {
      up = false;
      down = true;
    }

    let fire = false;

    if (target && !dodge) {
      const predicted = predictEnemy(target, memory.enemyHist, state.frame);

      if (
        memory.aimTargetId !== target.id ||
        state.frame - memory.aimFrame >= 16
      ) {
        const aim = findAim(you, predicted, state.arena, env);
        memory.aimAngle = aim.angle;
        memory.aimGood = aim.good;
        memory.aimTargetId = target.id;
        memory.aimFrame = state.frame;
      }

      const aimError = Math.abs(angleWrap(memory.aimAngle - you.angle));
      const canFire =
        you.bullets < env.bmax &&
        state.frame - memory.lastFireFrame >= env.fcool &&
        memory.aimGood &&
        aimError <= 0.21;

      if (canFire) {
        fire = true;
        memory.lastFireFrame = state.frame;
      }
    }

    return {
      up: !!up,
      down: !!down,
      left: !!left,
      right: !!right,
      fire: !!fire
    };
  } catch (e) {
    return neutral;
  }
}
