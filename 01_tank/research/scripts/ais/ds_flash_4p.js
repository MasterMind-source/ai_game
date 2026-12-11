let mem = {
  round: -1,
  hist: [],
  enemyHist: null,
  graph: null,
  path: null,
  shotCache: { frame: -999, best: null, x: 0, y: 0 },
  lastFireFrame: -999,
  aimSince: 0,
  recoveryUntil: 0,
  recoveryAngle: 0,
  recoverySpeed: 1
};

function normAngle(a) {
  while (a > Math.PI) a -= Math.PI * 2;
  while (a < -Math.PI) a += Math.PI * 2;
  return a;
}

function circleHitsWalls(x, y, r, walls) {
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    const wx = w.x, wy = w.y, ww = w.w, wh = w.h;
    let cx = x;
    let cy = y;
    if (cx < wx) cx = wx; else if (cx > wx + ww) cx = wx + ww;
    if (cy < wy) cy = wy; else if (cy > wy + wh) cy = wy + wh;
    const dx = x - cx, dy = y - cy;
    if (dx * dx + dy * dy < r * r) return true;
  }
  return false;
}

function segmentClear(x1, y1, x2, y2, r, walls) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const dist = Math.hypot(dx, dy);
  const steps = Math.max(1, Math.ceil(dist / 4));
  for (let s = 0; s <= steps; s++) {
    const t = s / steps;
    const x = x1 + dx * t;
    const y = y1 + dy * t;
    if (circleHitsWalls(x, y, r, walls)) return false;
  }
  return true;
}

function buildGraph(arena, env) {
  const cell = env.cell;
  const cols = Math.max(1, Math.floor(arena.width / cell));
  const rows = Math.max(1, Math.floor(arena.height / cell));
  const nodes = [];
  for (let j = 0; j < rows; j++) {
    for (let i = 0; i < cols; i++) {
      const x = (i + 0.5) * cell;
      const y = (j + 0.5) * cell;
      const r = env.tankR + 1.0;
      const pass =
        x > r && y > r && x < arena.width - r && y < arena.height - r &&
        !circleHitsWalls(x, y, r, arena.walls);
      nodes.push({ i, j, x, y, pass, neighbors: [] });
    }
  }
  const dirs = [[1, 0], [-1, 0], [0, 1], [0, -1]];
  for (let j = 0; j < rows; j++) {
    for (let i = 0; i < cols; i++) {
      const id = j * cols + i;
      if (!nodes[id].pass) continue;
      for (let d = 0; d < dirs.length; d++) {
        const ni = i + dirs[d][0];
        const nj = j + dirs[d][1];
        if (ni < 0 || ni >= cols || nj < 0 || nj >= rows) continue;
        const nid = nj * cols + ni;
        if (!nodes[nid].pass) continue;
        if (segmentClear(nodes[id].x, nodes[id].y, nodes[nid].x, nodes[nid].y, env.tankR + 1.5, arena.walls)) {
          nodes[id].neighbors.push(nid);
        }
      }
    }
  }
  return { cols, rows, cell, nodes };
}

function cellAt(graph, x, y) {
  let i = Math.floor(x / graph.cell);
  let j = Math.floor(y / graph.cell);
  if (i < 0) i = 0; else if (i >= graph.cols) i = graph.cols - 1;
  if (j < 0) j = 0; else if (j >= graph.rows) j = graph.rows - 1;
  return j * graph.cols + i;
}

function nearestPassable(graph, idx) {
  if (graph.nodes[idx] && graph.nodes[idx].pass) return idx;
  const node = graph.nodes[idx] || graph.nodes[0];
  let best = 0;
  let bd = Infinity;
  for (let id = 0; id < graph.nodes.length; id++) {
    if (!graph.nodes[id].pass) continue;
    const dx = graph.nodes[id].x - node.x;
    const dy = graph.nodes[id].y - node.y;
    const d = dx * dx + dy * dy;
    if (d < bd) { bd = d; best = id; }
  }
  return best;
}

function bfsPath(graph, start, goal) {
  start = nearestPassable(graph, start);
  goal = nearestPassable(graph, goal);
  if (start === goal) return [start];
  const n = graph.nodes.length;
  const prev = new Int32Array(n);
  prev.fill(-1);
  const q = [start];
  prev[start] = start;
  let head = 0;
  while (head < q.length) {
    const id = q[head++];
    if (id === goal) break;
    const nb = graph.nodes[id].neighbors;
    for (let k = 0; k < nb.length; k++) {
      const nid = nb[k];
      if (prev[nid] === -1) {
        prev[nid] = id;
        q.push(nid);
        if (nid === goal) break;
      }
    }
  }
  if (prev[goal] === -1) return null;
  const path = [];
  let cur = goal;
  while (cur !== start) {
    path.push(cur);
    cur = prev[cur];
    if (cur === -1) return null;
  }
  path.push(start);
  path.reverse();
  return path;
}

function initRound(state) {
  mem.round = state.round;
  mem.hist = [];
  mem.enemyHist = Object.create(null);
  mem.graph = null;
  mem.path = null;
  mem.shotCache = { frame: -999, best: null, x: state.you.x, y: state.you.y };
  mem.lastFireFrame = -999;
  mem.aimSince = 0;
  mem.recoveryUntil = 0;
  mem.recoveryAngle = state.you.angle;
  mem.recoverySpeed = 1;
}

function updateEnemyVel(state) {
  if (!mem.enemyHist) mem.enemyHist = Object.create(null);
  for (let i = 0; i < state.tanks.length; i++) {
    const t = state.tanks[i];
    if (t.isYou || !t.alive) continue;
    const h = mem.enemyHist[t.id];
    if (!h) {
      mem.enemyHist[t.id] = { frame: state.frame, x: t.x, y: t.y, vx: 0, vy: 0 };
      continue;
    }
    const df = state.frame - h.frame;
    if (df > 0 && df < 30) {
      let mvx = (t.x - h.x) / df;
      let mvy = (t.y - h.y) / df;
      h.vx = h.vx * 0.35 + mvx * 0.65;
      h.vy = h.vy * 0.35 + mvy * 0.65;
      const sp = Math.hypot(h.vx, h.vy);
      const maxSp = state.env.vmax * 1.6;
      if (sp > maxSp) {
        h.vx *= maxSp / sp;
        h.vy *= maxSp / sp;
      }
    } else if (df >= 30) {
      h.vx = 0;
      h.vy = 0;
    }
    h.frame = state.frame;
    h.x = t.x;
    h.y = t.y;
  }
}

function simulateShot(angle, state, enemies, horizon) {
  const you = state.you;
  const env = state.env;
  const walls = state.arena.walls;
  let x = you.x;
  let y = you.y;
  const ca = Math.cos(angle);
  const sa = Math.sin(angle);
  let vx = ca * env.bspd + you.vx * 0.35;
  let vy = sa * env.bspd + you.vy * 0.35;
  let minEnemySq = 1e18;
  const r = 2.5;
  for (let f = 0; f < horizon; f++) {
    for (let s = 0; s < 3; s++) {
      x += vx / 3;
      y += vy / 3;
      const t = f + (s + 1) / 3;

      for (let ei = 0; ei < enemies.length; ei++) {
        const e = enemies[ei];
        const ex = e.x + (e.vx || 0) * t;
        const ey = e.y + (e.vy || 0) * t;
        const dx = x - ex;
        const dy = y - ey;
        const d2 = dx * dx + dy * dy;
        if (d2 < minEnemySq) minEnemySq = d2;
        if (d2 < 144) {
          return {
            hit: true,
            enemyId: e.id,
            time: t,
            x, y,
            selfHit: false,
            minEnemy: Math.sqrt(minEnemySq)
          };
        }
      }

      if (t > env.selfSafe) {
        const dxs = x - you.x;
        const dys = y - you.y;
        if (dxs * dxs + dys * dys < 144) {
          return {
            hit: false,
            selfHit: true,
            time: t,
            x, y,
            minEnemy: Math.sqrt(minEnemySq)
          };
        }
      }

      for (let wi = 0; wi < walls.length; wi++) {
        const w = walls[wi];
        const wx = w.x, wy = w.y, ww = w.w, wh = w.h;
        let cx = x;
        let cy = y;
        if (cx < wx) cx = wx; else if (cx > wx + ww) cx = wx + ww;
        if (cy < wy) cy = wy; else if (cy > wy + wh) cy = wy + wh;
        const dx = x - cx;
        const dy = y - cy;
        const d2 = dx * dx + dy * dy;
        if (d2 < r * r) {
          let dist = Math.sqrt(d2);
          let nx, ny, pen;
          if (dist > 1e-6) {
            nx = dx / dist;
            ny = dy / dist;
            pen = r - dist;
          } else {
            const dl = x - wx;
            const dr = wx + ww - x;
            const dt = y - wy;
            const db = wy + wh - y;
            const m = Math.min(dl, dr, dt, db);
            if (m === dl) { nx = -1; ny = 0; pen = dl + r; }
            else if (m === dr) { nx = 1; ny = 0; pen = dr + r; }
            else if (m === dt) { nx = 0; ny = -1; pen = dt + r; }
            else { nx = 0; ny = 1; pen = db + r; }
          }
          const dot = vx * nx + vy * ny;
          if (dot < 0) {
            vx -= 2 * dot * nx;
            vy -= 2 * dot * ny;
          }
          x += nx * (pen + 0.01);
          y += ny * (pen + 0.01);
          break;
        }
      }
    }
  }
  return {
    hit: false,
    selfHit: false,
    time: horizon,
    x, y,
    minEnemy: Math.sqrt(minEnemySq)
  };
}

function scoreShot(res, angle, state, enemies, env) {
  let score = 800 - res.time * 4;
  for (let i = 0; i < enemies.length; i++) {
    if (enemies[i].id === res.enemyId) {
      const e = enemies[i];
      const d = Math.hypot(e.x - state.you.x, e.y - state.you.y);
      score += Math.max(0, 280 - d) * 0.5;
      break;
    }
  }
  const ad = Math.abs(normAngle(angle - state.you.angle));
  score -= ad * 30;
  if (res.time > 80) score -= (res.time - 80) * 2;
  return score;
}

function scanShots(state, enemies) {
  const horizon = 120;
  const you = state.you;
  const env = state.env;
  const raw = [];

  for (let i = 0; i < 32; i++) {
    raw.push(i * Math.PI * 2 / 32);
  }

  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    raw.push(Math.atan2(e.y - you.y, e.x - you.x));

    let t = Math.hypot(e.x - you.x, e.y - you.y) / Math.max(0.1, env.bspd);
    let px = e.x;
    let py = e.y;
    for (let it = 0; it < 3; it++) {
      px = e.x + (e.vx || 0) * t;
      py = e.y + (e.vy || 0) * t;
      const d = Math.hypot(px - you.x, py - you.y);
      t = d / Math.max(0.1, env.bspd);
    }
    const a = Math.atan2(py - you.y, px - you.x);
    raw.push(a);
    raw.push(a + 0.03);
    raw.push(a - 0.03);
  }

  raw.push(you.angle);
  raw.push(you.angle + 0.06);
  raw.push(you.angle - 0.06);

  const angles = [];
  for (let i = 0; i < raw.length; i++) {
    const a = normAngle(raw[i]);
    let dup = false;
    for (let j = 0; j < angles.length; j++) {
      if (Math.abs(normAngle(a - angles[j])) < 0.012) {
        dup = true;
        break;
      }
    }
    if (!dup) angles.push(a);
  }

  let best = null;
  const misses = [];

  function consider(a) {
    const res = simulateShot(a, state, enemies, horizon);
    if (res.hit && !res.selfHit) {
      const sc = scoreShot(res, a, state, enemies, env);
      const shot = {
        hit: true,
        enemyId: res.enemyId,
        time: res.time,
        angle: a,
        score: sc,
        x: res.x,
        y: res.y
      };
      if (!best || sc > best.score) best = shot;
      return true;
    }
    if (!res.selfHit && res.minEnemy < 60) {
      misses.push({ angle: a, minDist: res.minEnemy });
    }
    return false;
  }

  for (let i = 0; i < angles.length; i++) consider(angles[i]);

  if (best) {
    const ba = best.angle;
    const offs = [-0.05, -0.025, 0.025, 0.05];
    for (let i = 0; i < offs.length; i++) consider(ba + offs[i]);
  }

  misses.sort((a, b) => a.minDist - b.minDist);
  let used = 0;
  for (let i = 0; i < misses.length; i++) {
    if (used >= 6 || misses[i].minDist > 45) break;
    used++;
    const m = misses[i];
    const offs = [-0.06, -0.03, 0.03, 0.06];
    for (let j = 0; j < offs.length; j++) consider(m.angle + offs[j]);
  }

  return { best };
}

function detectThreat(state) {
  const you = state.you;
  const walls = state.arena.walls;
  const r = 2.5;
  let best = null;

  for (let bi = 0; bi < state.bullets.length; bi++) {
    const b = state.bullets[bi];
    if (b.owner === you.id) continue;

    let x = b.x;
    let y = b.y;
    let vx = b.vx;
    let vy = b.vy;
    let hit = false;
    let hitTime = 0;
    let hx = 0, hy = 0, hvx = 0, hvy = 0;

    for (let f = 0; f < 42 && !hit; f++) {
      for (let s = 0; s < 3; s++) {
        x += vx / 3;
        y += vy / 3;
        const t = f + (s + 1) / 3;

        const dx = x - you.x;
        const dy = y - you.y;
        if (t > 1 && dx * dx + dy * dy < 18 * 18) {
          hit = true;
          hitTime = t;
          hx = x;
          hy = y;
          hvx = vx;
          hvy = vy;
          break;
        }

        for (let wi = 0; wi < walls.length; wi++) {
          const w = walls[wi];
          const wx = w.x, wy = w.y, ww = w.w, wh = w.h;
          let cx = x;
          let cy = y;
          if (cx < wx) cx = wx; else if (cx > wx + ww) cx = wx + ww;
          if (cy < wy) cy = wy; else if (cy > wy + wh) cy = wy + wh;
          const dxw = x - cx;
          const dyw = y - cy;
          const d2 = dxw * dxw + dyw * dyw;
          if (d2 < r * r) {
            let dist = Math.sqrt(d2);
            let nx, ny, pen;
            if (dist > 1e-6) {
              nx = dxw / dist;
              ny = dyw / dist;
              pen = r - dist;
            } else {
              const dl = x - wx;
              const dr = wx + ww - x;
              const dt = y - wy;
              const db = wy + wh - y;
              const m = Math.min(dl, dr, dt, db);
              if (m === dl) { nx = -1; ny = 0; pen = dl + r; }
              else if (m === dr) { nx = 1; ny = 0; pen = dr + r; }
              else if (m === dt) { nx = 0; ny = -1; pen = dt + r; }
              else { nx = 0; ny = 1; pen = db + r; }
            }
            const dot = vx * nx + vy * ny;
            if (dot < 0) {
              vx -= 2 * dot * nx;
              vy -= 2 * dot * ny;
            }
            x += nx * (pen + 0.01);
            y += ny * (pen + 0.01);
            break;
          }
        }
      }
    }

    if (hit && (!best || hitTime < best.time)) {
      best = { time: hitTime, bx: hx, by: hy, vx: hvx, vy: hvy };
    }
  }

  return best;
}

function getEvadeAngle(threat, state) {
  const you = state.you;
  let rx = you.x - threat.bx;
  let ry = you.y - threat.by;
  const rl = Math.hypot(rx, ry) || 1;
  let vx = threat.vx;
  let vy = threat.vy;
  const vl = Math.hypot(vx, vy) || 1;
  vx /= vl;
  vy /= vl;

  const nx = -vy;
  const ny = vx;
  const side = nx * rx + ny * ry;
  let sign = side >= 0 ? 1 : -1;
  if (Math.abs(side) < 1) sign = (state.frame % 2 === 0) ? 1 : -1;

  const ex = nx * sign + (rx / rl) * 0.8;
  const ey = ny * sign + (ry / rl) * 0.8;
  return Math.atan2(ey, ex);
}

function chooseTarget(state, enemies, bestShot) {
  if (!enemies.length) return null;
  if (bestShot && bestShot.enemyId !== undefined) {
    for (let i = 0; i < enemies.length; i++) {
      if (enemies[i].id === bestShot.enemyId) {
        const d = Math.hypot(enemies[i].x - state.you.x, enemies[i].y - state.you.y);
        if (d < 420) return enemies[i];
      }
    }
  }
  let best = null;
  let bd = Infinity;
  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    const dx = e.x - state.you.x;
    const dy = e.y - state.you.y;
    const d = dx * dx + dy * dy;
    if (d < bd) {
      bd = d;
      best = e;
    }
  }
  return best;
}

function getWaypoint(state, targetEnemy) {
  const graph = mem.graph;
  if (!graph) return null;
  const you = state.you;
  let goalX = state.arena.width / 2;
  let goalY = state.arena.height / 2;
  let targetId = 0;

  if (targetEnemy) {
    goalX = targetEnemy.x;
    goalY = targetEnemy.y;
    targetId = targetEnemy.id;
  }

  const start = cellAt(graph, you.x, you.y);
  const goal = cellAt(graph, goalX, goalY);
  const now = state.frame;

  if (!mem.path || mem.path.targetId !== targetId || mem.path.goalCell !== goal ||
      now - mem.path.frame > 16 || !mem.path.cells) {
    const cells = bfsPath(graph, start, goal);
    mem.path = {
      targetId,
      goalCell: goal,
      cells,
      frame: now
    };
  }

  const cells = mem.path.cells;
  if (!cells || !cells.length) return { x: goalX, y: goalY };

  const pts = [];
  for (let i = 0; i < cells.length; i++) {
    const n = graph.nodes[cells[i]];
    pts.push({ x: n.x, y: n.y });
  }

  const last = pts[pts.length - 1];
  if (Math.hypot(goalX - last.x, goalY - last.y) > 6 &&
      segmentClear(last.x, last.y, goalX, goalY, state.env.tankR + 1.5, state.arena.walls)) {
    pts.push({ x: goalX, y: goalY });
  }

  let best = null;
  for (let i = 0; i < pts.length; i++) {
    const p = pts[i];
    if (segmentClear(you.x, you.y, p.x, p.y, state.env.tankR + 1.2, state.arena.walls)) {
      best = p;
    } else {
      break;
    }
  }

  if (!best) {
    const n = graph.nodes[cells[0]];
    best = { x: n.x, y: n.y };
  }

  return best;
}

function frontBlocked(state, angle, dist) {
  const x = state.you.x + Math.cos(angle) * dist;
  const y = state.you.y + Math.sin(angle) * dist;
  return circleHitsWalls(x, y, state.env.tankR + 1.5, state.arena.walls);
}

function rearBlocked(state, angle, dist) {
  const x = state.you.x - Math.cos(angle) * dist;
  const y = state.you.y - Math.sin(angle) * dist;
  return circleHitsWalls(x, y, state.env.tankR + 1.5, state.arena.walls);
}

function clearDist(state, angle, maxDist) {
  const env = state.env;
  for (let d = 10; d <= maxDist; d += 6) {
    const x = state.you.x + Math.cos(angle) * d;
    const y = state.you.y + Math.sin(angle) * d;
    if (circleHitsWalls(x, y, env.tankR + 1.5, state.arena.walls)) return d - 6;
  }
  return maxDist;
}

function pickEscape(state) {
  const you = state.you;
  let best = null;
  for (let k = 0; k < 24; k++) {
    const ang = you.angle + k * Math.PI * 2 / 24;
    const front = clearDist(state, ang, 90);
    const rear = clearDist(state, ang + Math.PI, 90);
    const sc1 = front - Math.abs(normAngle(ang - you.angle)) * 6;
    const sc2 = rear - Math.abs(normAngle(ang - you.angle)) * 3;

    if (!best || sc1 > best.score) best = { angle: ang, speed: 1, score: sc1 };
    if (!best || sc2 > best.score) best = { angle: ang, speed: -1, score: sc2 };
  }
  if (!best) best = { angle: you.angle + Math.PI / 2, speed: 1, score: 0 };
  return best;
}

function updateStuckCheck(state) {
  const frame = state.frame;
  while (mem.hist.length && frame - mem.hist[0].frame > 120) mem.hist.shift();
  if (mem.recoveryUntil && frame < mem.recoveryUntil) return;

  let old = null;
  for (let i = 0; i < mem.hist.length; i++) {
    if (frame - mem.hist[i].frame >= 60) {
      old = mem.hist[i];
      break;
    }
  }
  if (!old) return;

  const moved = Math.hypot(state.you.x - old.x, state.you.y - old.y);
  let total = 0;
  let moveCount = 0;
  for (let i = 0; i < mem.hist.length; i++) {
    const p = mem.hist[i];
    if (p.frame >= old.frame) {
      total++;
      if (p.move) moveCount++;
    }
  }

  if (frame - old.frame >= 60 && moved < 12 && total > 0 &&
      moveCount > total * 0.4 && !mem.recoveryUntil) {
    mem.recoveryUntil = frame + 36;
    mem.path = null;
    const esc = pickEscape(state);
    mem.recoveryAngle = esc.angle;
    mem.recoverySpeed = esc.speed;
    mem.aimSince = 0;
  }
}

function recordHistory(state, controls) {
  mem.hist.push({
    frame: state.frame,
    x: state.you.x,
    y: state.you.y,
    move: controls.up || controls.down
  });
  if (mem.hist.length > 70) mem.hist.shift();
}

function controlsFrom(state, desiredAngle, desiredSpeed) {
  const you = state.you;
  let up = false;
  let down = false;
  let left = false;
  let right = false;

  const diff = normAngle(desiredAngle - you.angle);
  const dead = 0.13;
  if (diff > dead) right = true;
  else if (diff < -dead) left = true;

  const fSpeed = you.vx * Math.cos(you.angle) + you.vy * Math.sin(you.angle);

  if (desiredSpeed > 0) {
    if (!frontBlocked(state, you.angle, 18)) {
      if (Math.abs(diff) < 1.7) up = true;
    } else if (fSpeed > 0.4) {
      down = true;
    }
  } else if (desiredSpeed < 0) {
    if (!rearBlocked(state, you.angle, 18)) {
      if (Math.abs(diff) < 1.2) down = true;
    } else if (fSpeed < -0.4) {
      up = true;
    }
  } else {
    const sp = Math.hypot(you.vx, you.vy);
    if (sp > 1.0) {
      if (fSpeed > 0.6) down = true;
      else if (fSpeed < -0.6) up = true;
    }
  }

  if (up && down) down = false;
  return { up, down, left, right, fire: false };
}

function shouldFire(state, enemies) {
  const you = state.you;
  const env = state.env;
  const frame = state.frame;
  if (you.bullets >= env.bmax) return false;
  if (frame - mem.lastFireFrame < env.fcool + 2) return false;

  const res = simulateShot(you.angle, state, enemies, 100);
  if (res.hit && !res.selfHit && res.time < 100) {
    if (you.bullets >= env.bmax - 1 && res.time > 75 && (frame % 20) !== 0) return false;
    return true;
  }
  return false;
}

function ai(state) {
  if (!state || !state.you || !state.you.alive) {
    return { up: false, down: false, left: false, right: false, fire: false };
  }

  if (mem.round !== state.round) initRound(state);

  const frame = state.frame;
  const you = state.you;
  const env = state.env;

  updateEnemyVel(state);

  if (!mem.graph) mem.graph = buildGraph(state.arena, env);

  const enemies = [];
  for (let i = 0; i < state.tanks.length; i++) {
    const t = state.tanks[i];
    if (t.isYou || !t.alive) continue;
    const h = mem.enemyHist[t.id] || { vx: 0, vy: 0 };
    enemies.push({
      id: t.id,
      name: t.name,
      x: t.x,
      y: t.y,
      angle: t.angle,
      vx: h.vx || 0,
      vy: h.vy || 0
    });
  }

  updateStuckCheck(state);

  let needScan = frame - mem.shotCache.frame >= 12;
  if (mem.shotCache.x !== undefined &&
      Math.hypot(you.x - mem.shotCache.x, you.y - mem.shotCache.y) > 35) {
    needScan = true;
  }

  if (needScan) {
    const scan = scanShots(state, enemies);
    mem.shotCache = {
      frame,
      best: scan.best,
      x: you.x,
      y: you.y
    };
  }

  const bestShot = mem.shotCache.best;
  const threat = detectThreat(state);

  let desiredAngle = you.angle;
  let desiredSpeed = 0;

  let override = false;

  if (threat && threat.time < 28) {
    desiredAngle = getEvadeAngle(threat, state);
    desiredSpeed = 1;
    override = true;
  } else if (mem.recoveryUntil && frame < mem.recoveryUntil) {
    desiredAngle = mem.recoveryAngle;
    desiredSpeed = mem.recoverySpeed;
    override = true;
  }

  if (!override) {
    let engage = false;

    if (bestShot && bestShot.hit && bestShot.time < 110) {
      let enemy = null;
      for (let i = 0; i < enemies.length; i++) {
        if (enemies[i].id === bestShot.enemyId) {
          enemy = enemies[i];
          break;
        }
      }

      if (enemy) {
        const dist = Math.hypot(enemy.x - you.x, enemy.y - you.y);
        const ad = Math.abs(normAngle(bestShot.angle - you.angle));
        if (dist < 380 && (ad < 1.1 || (mem.aimSince && frame - mem.aimSince < 48))) {
          if (mem.aimSince === 0) mem.aimSince = frame;
          if (frame - mem.aimSince > 48 && ad > 0.25) {
            engage = false;
          } else {
            engage = true;
            desiredAngle = bestShot.angle;

            if (dist < 110) {
              desiredSpeed = rearBlocked(state, desiredAngle, 22) ? 0 : -1;
            } else if (frontBlocked(state, desiredAngle, 22)) {
              desiredSpeed = 0;
            } else {
              desiredSpeed = 1;
            }

            if (ad > 0.7) desiredSpeed = 0;
          }
        }
      }
    }

    if (engage) {
      // aiming or firing while facing the useful shot
    } else {
      mem.aimSince = 0;
      const targetEnemy = chooseTarget(state, enemies, bestShot);
      const wp = getWaypoint(state, targetEnemy);

      if (wp) {
        const dx = wp.x - you.x;
        const dy = wp.y - you.y;
        const dist = Math.hypot(dx, dy);
        if (dist > 8) desiredAngle = Math.atan2(dy, dx);
        else desiredAngle = you.angle;
        desiredSpeed = dist > 18 ? 1 : 0;
        if (dist < 15) desiredSpeed = 0;
      }
    }
  }

  const controls = controlsFrom(state, desiredAngle, desiredSpeed);
  let fire = shouldFire(state, enemies);

  if (fire) {
    mem.lastFireFrame = frame;
    mem.aimSince = 0;
    if (!(threat && threat.time < 16)) {
      controls.left = false;
      controls.right = false;
    }
  }

  controls.fire = fire;

  recordHistory(state, controls);

  return controls;
}
