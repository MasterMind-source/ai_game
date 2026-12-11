"use strict";

// ============ 全局记忆 ============
let mem = {
  round: null,
  enemyPrev: {},
  enemyV: {},
  path: [],
  pathIndex: 0,
  pathTargetId: null,
  pathGoalPos: null,
  lastPathFrame: -9999,
  lastActionKey: null,
  lastFireFrame: -9999,
  stuckCheckFrame: 0,
  stuckCheckPos: null,
  stuckFrames: 0,
  lastStuckPathFrame: -9999,
  fireSearchFrame: -9999,
  fireSearchResult: null,
};

let roundData = {
  round: null,
  graph: null,
  tankWalls: null,
  bulletWalls: null,
};

// ============ 基础工具 ============
function dist(x1, y1, x2, y2) {
  const dx = x1 - x2, dy = y1 - y2;
  return Math.sqrt(dx * dx + dy * dy);
}

function normAngle(a) {
  while (a > Math.PI) a -= 2 * Math.PI;
  while (a < -Math.PI) a += 2 * Math.PI;
  return a;
}

function expandWalls(walls, r) {
  const out = [];
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    out.push({ x: w.x - r, y: w.y - r, w: w.w + 2 * r, h: w.h + 2 * r });
  }
  return out;
}

function pointInRect(x, y, r) {
  return x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h;
}

function segmentIntersectsRect(x1, y1, x2, y2, r) {
  let tmin = 0, tmax = 1;
  const dx = x2 - x1;
  const dy = y2 - y1;

  if (Math.abs(dx) < 1e-9) {
    if (x1 < r.x || x1 > r.x + r.w) return false;
  } else {
    let t1 = (r.x - x1) / dx;
    let t2 = (r.x + r.w - x1) / dx;
    if (t1 > t2) { const tmp = t1; t1 = t2; t2 = tmp; }
    tmin = Math.max(tmin, t1);
    tmax = Math.min(tmax, t2);
    if (tmin > tmax) return false;
  }

  if (Math.abs(dy) < 1e-9) {
    if (y1 < r.y || y1 > r.y + r.h) return false;
  } else {
    let t1 = (r.y - y1) / dy;
    let t2 = (r.y + r.h - y1) / dy;
    if (t1 > t2) { const tmp = t1; t1 = t2; t2 = tmp; }
    tmin = Math.max(tmin, t1);
    tmax = Math.min(tmax, t2);
    if (tmin > tmax) return false;
  }

  return true;
}

function segmentBlocked(x1, y1, x2, y2, walls) {
  for (let i = 0; i < walls.length; i++) {
    if (segmentIntersectsRect(x1, y1, x2, y2, walls[i])) return true;
  }
  return false;
}

function nearestNodeIndex(x, y, nodes) {
  let best = 0;
  let bestD = Infinity;
  for (let i = 0; i < nodes.length; i++) {
    const d = dist(x, y, nodes[i].x, nodes[i].y);
    if (d < bestD) {
      bestD = d;
      best = i;
    }
  }
  return best;
}

// ============ 圆与矩形碰撞 ============
function collideCircleRect(x, y, vx, vy, rect, e, eps) {
  const minx = rect.x, miny = rect.y;
  const maxx = rect.x + rect.w, maxy = rect.y + rect.h;

  if (x < minx || x > maxx || y < miny || y > maxy) {
    return { x, y, vx, vy, hit: false };
  }

  const left = x - minx;
  const right = maxx - x;
  const top = y - miny;
  const bottom = maxy - y;
  const m = Math.min(left, right, top, bottom);

  let nx = 0, ny = 0;
  if (m === left) {
    nx = -1;
    x = minx - eps;
  } else if (m === right) {
    nx = 1;
    x = maxx + eps;
  } else if (m === top) {
    ny = -1;
    y = miny - eps;
  } else {
    ny = 1;
    y = maxy + eps;
  }

  const vn = vx * nx + vy * ny;
  if (vn < 0) {
    vx -= (1 + e) * vn * nx;
    vy -= (1 + e) * vn * ny;
  }

  return { x, y, vx, vy, hit: true };
}

// ============ 建图 ============
function buildGraph(state, tankWalls) {
  const cell = state.env.cell || 80;
  const nx = Math.max(1, Math.round(state.arena.width / cell));
  const ny = Math.max(1, Math.round(state.arena.height / cell));
  const nodes = [];

  for (let j = 0; j < ny; j++) {
    for (let i = 0; i < nx; i++) {
      nodes.push({ x: (i + 0.5) * cell, y: (j + 0.5) * cell });
    }
  }

  const edges = Array.from({ length: nodes.length }, () => []);

  for (let j = 0; j < ny; j++) {
    for (let i = 0; i < nx; i++) {
      const idx = j * nx + i;

      if (i + 1 < nx) {
        const nidx = j * nx + i + 1;
        if (!segmentBlocked(nodes[idx].x, nodes[idx].y, nodes[nidx].x, nodes[nidx].y, tankWalls)) {
          edges[idx].push(nidx);
          edges[nidx].push(idx);
        }
      }

      if (j + 1 < ny) {
        const nidx = (j + 1) * nx + i;
        if (!segmentBlocked(nodes[idx].x, nodes[idx].y, nodes[nidx].x, nodes[nidx].y, tankWalls)) {
          edges[idx].push(nidx);
          edges[nidx].push(idx);
        }
      }
    }
  }

  return { nodes, edges };
}

function addPointEdges(edges, nodes, x, y, pointIdx, walls, maxD) {
  let added = false;
  for (let i = 0; i < nodes.length; i++) {
    const d = dist(x, y, nodes[i].x, nodes[i].y);
    if (d < maxD && !segmentBlocked(x, y, nodes[i].x, nodes[i].y, walls)) {
      edges[pointIdx].push(i);
      edges[i].push(pointIdx);
      added = true;
    }
  }

  if (!added) {
    const ni = nearestNodeIndex(x, y, nodes);
    edges[pointIdx].push(ni);
    edges[ni].push(pointIdx);
  }
}

function astar(edges, nodes, startIdx, goalIdx) {
  const n = nodes.length;
  const dists = new Array(n).fill(Infinity);
  const prev = new Array(n).fill(-1);
  const h = new Array(n).fill(0);
  const visited = new Array(n).fill(false);

  for (let i = 0; i < n; i++) {
    h[i] = dist(nodes[i].x, nodes[i].y, nodes[goalIdx].x, nodes[goalIdx].y);
  }

  dists[startIdx] = 0;
  const open = [startIdx];

  while (open.length) {
    let bestK = 0;
    for (let i = 1; i < open.length; i++) {
      if (dists[open[i]] + h[open[i]] < dists[open[bestK]] + h[open[bestK]]) {
        bestK = i;
      }
    }

    const cur = open[bestK];
    open.splice(bestK, 1);

    if (cur === goalIdx) break;
    if (visited[cur]) continue;
    visited[cur] = true;

    const nbors = edges[cur];
    for (let k = 0; k < nbors.length; k++) {
      const nb = nbors[k];
      if (visited[nb]) continue;
      const nd = dists[cur] + dist(nodes[cur].x, nodes[cur].y, nodes[nb].x, nodes[nb].y);
      if (nd < dists[nb]) {
        dists[nb] = nd;
        prev[nb] = cur;
        open.push(nb);
      }
    }
  }

  if (!isFinite(dists[goalIdx]) || dists[goalIdx] === Infinity) return null;

  const path = [];
  let cur = goalIdx;
  while (cur !== -1) {
    path.push(cur);
    cur = prev[cur];
  }
  path.reverse();

  return path.map(i => ({ x: nodes[i].x, y: nodes[i].y }));
}

function findPath(state, start, goal) {
  const graph = roundData.graph;
  const walls = roundData.tankWalls;
  const cell = state.env.cell || 80;

  if (!graph || !graph.nodes.length) {
    return [{ x: start.x, y: start.y }, { x: goal.x, y: goal.y }];
  }

  if (!segmentBlocked(start.x, start.y, goal.x, goal.y, walls)) {
    return [{ x: start.x, y: start.y }, { x: goal.x, y: goal.y }];
  }

  const nodeCount = graph.nodes.length;
  const nodes = graph.nodes.slice();
  nodes.push({ x: start.x, y: start.y });
  nodes.push({ x: goal.x, y: goal.y });

  const startIdx = nodeCount;
  const goalIdx = nodeCount + 1;

  const edges = graph.edges.map(arr => arr.slice());
  edges.push([]);
  edges.push([]);

  addPointEdges(edges, nodes, start.x, start.y, startIdx, walls, cell * 1.6);
  addPointEdges(edges, nodes, goal.x, goal.y, goalIdx, walls, cell * 1.6);

  return astar(edges, nodes, startIdx, goalIdx) || [
    { x: start.x, y: start.y },
    { x: goal.x, y: goal.y },
  ];
}

// ============ 子弹模拟 ============
function simulateBullet(x, y, vx, vy, maxFrames, walls) {
  const points = [{ x, y, frame: 0 }];
  const steps = 3;
  let bx = x, by = y, bvx = vx, bvy = vy;

  for (let f = 1; f <= maxFrames; f++) {
    for (let s = 0; s < steps; s++) {
      let nx = bx + bvx / steps;
      let ny = by + bvy / steps;

      for (let iter = 0; iter < 3; iter++) {
        let hitAny = false;
        for (let k = 0; k < walls.length; k++) {
          const r = walls[k];
          if (pointInRect(nx, ny, r)) {
            const res = collideCircleRect(nx, ny, bvx, bvy, r, 1.0, 0.2);
            nx = res.x;
            ny = res.y;
            bvx = res.vx;
            bvy = res.vy;
            hitAny = true;
            break;
          }
        }
        if (!hitAny) break;
      }

      bx = nx;
      by = ny;
    }

    points.push({ x: bx, y: by, frame: f });
  }

  return points;
}

function computeBulletDanger(state) {
  const horizon = 36;
  const byFrame = Array.from({ length: horizon + 1 }, () => []);
  const you = state.you;
  const walls = roundData.bulletWalls;

  for (let i = 0; i < state.bullets.length; i++) {
    const b = state.bullets[i];
    if (dist(b.x, b.y, you.x, you.y) > 400) continue;
    const pts = simulateBullet(b.x, b.y, b.vx, b.vy, horizon, walls);
    for (let k = 0; k < pts.length; k++) {
      const p = pts[k];
      if (p.frame <= horizon) byFrame[p.frame].push(p);
    }
  }

  return byFrame;
}

function immediateDanger(byFrame, x, y) {
  for (let f = 0; f <= 12 && f < byFrame.length; f++) {
    const arr = byFrame[f];
    for (let i = 0; i < arr.length; i++) {
      if (dist(x, y, arr[i].x, arr[i].y) < 30) return true;
    }
  }
  return false;
}

// ============ 坦克运动模拟 ============
function simulateTankFrame(x, y, angle, vx, vy, act, env, walls) {
  let a = angle;
  if (act.left) a -= env.turn;
  if (act.right) a += env.turn;

  let vx2 = vx;
  let vy2 = vy;

  if (act.up) {
    vx2 += Math.cos(a) * env.acc;
    vy2 += Math.sin(a) * env.acc;
  }
  if (act.down) {
    vx2 -= Math.cos(a) * env.acc;
    vy2 -= Math.sin(a) * env.acc;
  }

  vx2 *= env.fric;
  vy2 *= env.fric;

  const sp = Math.sqrt(vx2 * vx2 + vy2 * vy2);
  if (sp > env.vmax) {
    vx2 = (vx2 / sp) * env.vmax;
    vy2 = (vy2 / sp) * env.vmax;
  }

  let nx = x + vx2;
  let ny = y + vy2;
  let hits = 0;

  for (let iter = 0; iter < 3; iter++) {
    let hitAny = false;

    for (let i = 0; i < walls.length; i++) {
      const r = walls[i];
      if (pointInRect(nx, ny, r)) {
        const res = collideCircleRect(nx, ny, vx2, vy2, r, 0.2, 0.5);
        nx = res.x;
        ny = res.y;
        vx2 = res.vx;
        vy2 = res.vy;
        hits++;
        hitAny = true;
        break;
      }
    }

    if (!hitAny) break;
  }

  return { x: nx, y: ny, angle: a, vx: vx2, vy: vy2, hits };
}

const MOVE_ACTIONS = [
  { up: false, down: false, left: false, right: false, key: "stop" },
  { up: true, down: false, left: false, right: false, key: "fwd" },
  { up: false, down: true, left: false, right: false, key: "rev" },
  { up: false, down: false, left: true, right: false, key: "left" },
  { up: false, down: false, left: false, right: true, key: "right" },
  { up: true, down: false, left: true, right: false, key: "fwdleft" },
  { up: true, down: false, left: false, right: true, key: "fwdright" },
  { up: false, down: true, left: true, right: false, key: "revleft" },
  { up: false, down: true, left: false, right: true, key: "revright" },
];

function chooseMoveAction(state, targetPoint, enemies, dangerByFrame) {
  const you = state.you;
  const env = state.env;
  const walls = roundData.tankWalls;
  const startDist = dist(you.x, you.y, targetPoint.x, targetPoint.y);
  const horizon = 14;

  let bestAction = MOVE_ACTIONS[0];
  let bestScore = -Infinity;

  for (let a = 0; a < MOVE_ACTIONS.length; a++) {
    const act = MOVE_ACTIONS[a];
    let x = you.x, y = you.y, angle = you.angle, vx = you.vx, vy = you.vy;
    let hits = 0;
    let dangerPenalty = 0;

    for (let f = 1; f <= horizon; f++) {
      const res = simulateTankFrame(x, y, angle, vx, vy, act, env, walls);
      x = res.x;
      y = res.y;
      angle = res.angle;
      vx = res.vx;
      vy = res.vy;
      hits += res.hits;

      if (dangerByFrame[f]) {
        const arr = dangerByFrame[f];
        for (let i = 0; i < arr.length; i++) {
          const d = dist(x, y, arr[i].x, arr[i].y);
          if (d < 30) dangerPenalty += (30 - d) * 2.2;
        }
      }
    }

    const finalDist = dist(x, y, targetPoint.x, targetPoint.y);
    let score = (startDist - finalDist) * 1.5 - finalDist * 0.02;
    score -= hits * 22;
    score -= dangerPenalty;

    for (let e = 0; e < enemies.length; e++) {
      const ed = dist(x, y, enemies[e].x, enemies[e].y);
      if (ed < 32) score -= (32 - ed) * 1.8;
    }

    if (mem.lastActionKey === act.key) score += 3.5;
    if (mem.stuckFrames > 0 && mem.lastActionKey === act.key) score -= 5;
    if (!act.up && !act.down && !act.left && !act.right) score -= 0.8;

    if (score > bestScore) {
      bestScore = score;
      bestAction = act;
    }
  }

  mem.lastActionKey = bestAction.key;
  return bestAction;
}

// ============ 敌人速度估计 ============
function updateEnemyVelocities(state) {
  for (let i = 0; i < state.tanks.length; i++) {
    const t = state.tanks[i];
    if (t.isYou || !t.alive) continue;

    const prev = mem.enemyPrev[t.id];
    if (prev && state.frame > prev.frame) {
      const dt = state.frame - prev.frame;
      const vx = (t.x - prev.x) / dt;
      const vy = (t.y - prev.y) / dt;
      const old = mem.enemyV[t.id];
      if (old) {
        mem.enemyV[t.id] = {
          vx: old.vx * 0.5 + vx * 0.5,
          vy: old.vy * 0.5 + vy * 0.5,
        };
      } else {
        mem.enemyV[t.id] = { vx, vy };
      }
    }

    mem.enemyPrev[t.id] = { x: t.x, y: t.y, frame: state.frame };
  }
}

// ============ 射击 ============
function directFireAngle(state, enemy, walls) {
  const you = state.you;
  const env = state.env;
  let tx = enemy.x;
  let ty = enemy.y;
  const evx = mem.enemyV[enemy.id]?.vx || 0;
  const evy = mem.enemyV[enemy.id]?.vy || 0;

  for (let i = 0; i < 3; i++) {
    const d = dist(you.x, you.y, tx, ty);
    const t = d / env.bspd;
    tx = enemy.x + evx * t;
    ty = enemy.y + evy * t;
  }

  const angle = Math.atan2(ty - you.y, tx - you.x);
  const sx = you.x + Math.cos(angle) * 16;
  const sy = you.y + Math.sin(angle) * 16;

  if (!segmentBlocked(sx, sy, tx, ty, walls)) {
    return {
      angle,
      score: -dist(you.x, you.y, tx, ty),
      targetId: enemy.id,
      direct: true,
    };
  }

  return null;
}

function searchBounceAngles(state, enemies, walls) {
  const you = state.you;
  const env = state.env;
  const maxFrames = Math.min(env.blife, 150);
  const count = 24;
  const enemyData = enemies.map(e => ({
    id: e.id,
    x: e.x,
    y: e.y,
    evx: mem.enemyV[e.id]?.vx || 0,
    evy: mem.enemyV[e.id]?.vy || 0,
  }));

  let best = null;

  for (let i = 0; i < count; i++) {
    const angle = (i / count) * Math.PI * 2;
    const bvx = Math.cos(angle) * env.bspd + you.vx * 0.35;
    const bvy = Math.sin(angle) * env.bspd + you.vy * 0.35;
    const sx = you.x + Math.cos(angle) * 16;
    const sy = you.y + Math.sin(angle) * 16;

    const points = simulateBullet(sx, sy, bvx, bvy, maxFrames, walls);
    let hit = null;
    let selfHit = false;

    for (let p = 0; p < points.length; p++) {
      const pt = points[p];

      if (pt.frame > 20 && dist(pt.x, pt.y, you.x, you.y) < 12) {
        selfHit = true;
        break;
      }

      for (let e = 0; e < enemyData.length; e++) {
        const en = enemyData[e];
        const ex = en.x + en.evx * pt.frame;
        const ey = en.y + en.evy * pt.frame;
        if (dist(pt.x, pt.y, ex, ey) < 12) {
          hit = { frame: pt.frame, enemyId: en.id, angle };
          break;
        }
      }

      if (hit) break;
    }

    if (hit && !selfHit) {
      const score = -hit.frame;
      if (!best || score > best.score) {
        best = { angle: hit.angle, score, targetId: hit.enemyId, direct: false };
      }
    }
  }

  return best;
}

function computeFirePlan(state, aliveEnemies) {
  const you = state.you;
  const env = state.env;

  if (you.bullets >= env.bmax) return null;
  if (state.frame - mem.lastFireFrame < env.fcool) return null;

  const walls = roundData.bulletWalls;

  let bestDirect = null;
  for (let i = 0; i < aliveEnemies.length; i++) {
    const res = directFireAngle(state, aliveEnemies[i], walls);
    if (res && (!bestDirect || res.score > bestDirect.score)) {
      bestDirect = res;
    }
  }

  if (bestDirect) return bestDirect;

  if (state.frame - mem.fireSearchFrame < 12 && mem.fireSearchResult) {
    return mem.fireSearchResult;
  }

  const result = searchBounceAngles(state, aliveEnemies, walls);
  mem.fireSearchFrame = state.frame;
  mem.fireSearchResult = result;
  return result;
}

// ============ 目标与卡死 ============
function selectTarget(state, enemies) {
  let best = enemies[0];
  let bestScore = Infinity;

  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    const d = dist(state.you.x, state.you.y, e.x, e.y);
    const clear = !segmentBlocked(
      state.you.x + Math.cos(Math.atan2(e.y - state.you.y, e.x - state.you.x)) * 16,
      state.you.y + Math.sin(Math.atan2(e.y - state.you.y, e.x - state.you.x)) * 16,
      e.x,
      e.y,
      roundData.bulletWalls,
    );

    const score = d - (clear ? 120 : 0);
    if (score < bestScore) {
      bestScore = score;
      best = e;
    }
  }

  return best;
}

function updateStuck(state) {
  if (state.frame - mem.stuckCheckFrame >= 60) {
    const prev = mem.stuckCheckPos;
    if (prev) {
      const d = dist(state.you.x, state.you.y, prev.x, prev.y);
      if (d < 13) {
        mem.stuckFrames = (mem.stuckFrames || 0) + 1;
      } else {
        mem.stuckFrames = 0;
      }
    }

    mem.stuckCheckFrame = state.frame;
    mem.stuckCheckPos = { x: state.you.x, y: state.you.y };
  }

  if (mem.stuckFrames > 0 && state.frame - mem.lastStuckPathFrame > 12) {
    mem.lastPathFrame = -9999;
    mem.path = [];
    mem.lastStuckPathFrame = state.frame;
  }
}

function resetRound(state) {
  mem.round = state.round;
  mem.enemyPrev = {};
  mem.enemyV = {};
  mem.path = [];
  mem.pathIndex = 0;
  mem.pathTargetId = null;
  mem.pathGoalPos = null;
  mem.lastPathFrame = -9999;
  mem.lastActionKey = null;
  mem.lastFireFrame = -9999;
  mem.stuckCheckFrame = state.frame;
  mem.stuckCheckPos = { x: state.you.x, y: state.you.y };
  mem.stuckFrames = 0;
  mem.lastStuckPathFrame = -9999;
  mem.fireSearchFrame = -9999;
  mem.fireSearchResult = null;

  roundData.round = state.round;
  roundData.tankWalls = expandWalls(state.arena.walls, state.env.tankR);
  roundData.bulletWalls = expandWalls(state.arena.walls, 2.5);
  roundData.graph = buildGraph(state, roundData.tankWalls);
}

// ============ 主函数 ============
function ai(state) {
  if (!state.you || !state.you.alive) return { up: false, down: false, left: false, right: false, fire: false };

  if (mem.round !== state.round) {
    resetRound(state);
  }

  updateEnemyVelocities(state);

  const enemies = state.tanks.filter(t => !t.isYou && t.alive);
  if (enemies.length === 0) {
    return { up: false, down: false, left: false, right: false, fire: false };
  }

  updateStuck(state);

  const target = selectTarget(state, enemies);

  const needPath =
    mem.path.length === 0 ||
    mem.pathTargetId !== target.id ||
    state.frame - mem.lastPathFrame > 18 ||
    mem.stuckFrames > 0 ||
    (mem.pathGoalPos && dist(target.x, target.y, mem.pathGoalPos.x, mem.pathGoalPos.y) > 60);

  if (needPath) {
    mem.path = findPath(state, { x: state.you.x, y: state.you.y }, { x: target.x, y: target.y });
    mem.pathTargetId = target.id;
    mem.pathGoalPos = { x: target.x, y: target.y };
    mem.lastPathFrame = state.frame;
    mem.pathIndex = 0;
  }

  while (
    mem.pathIndex < mem.path.length - 1 &&
    dist(state.you.x, state.you.y, mem.path[mem.pathIndex].x, mem.path[mem.pathIndex].y) < 20
  ) {
    mem.pathIndex++;
  }

  while (
    mem.pathIndex < mem.path.length - 1 &&
    !segmentBlocked(
      state.you.x,
      state.you.y,
      mem.path[mem.pathIndex + 1].x,
      mem.path[mem.pathIndex + 1].y,
      roundData.tankWalls,
    )
  ) {
    mem.pathIndex++;
  }

  let targetPoint = mem.path[mem.pathIndex];
  if (!targetPoint) targetPoint = { x: target.x, y: target.y };

  const dangerByFrame = computeBulletDanger(state);
  const moveAction = chooseMoveAction(state, targetPoint, enemies, dangerByFrame);

  const firePlan = computeFirePlan(state, enemies);

  let up = moveAction.up;
  let down = moveAction.down;
  let left = moveAction.left;
  let right = moveAction.right;
  let fire = false;

  if (firePlan && !immediateDanger(dangerByFrame, state.you.x, state.you.y)) {
    const diff = normAngle(firePlan.angle - state.you.angle);

    if (Math.abs(diff) < 0.14) {
      up = false;
      down = false;
      left = false;
      right = false;
      fire = true;
      mem.lastFireFrame = state.frame;
    } else {
      up = false;
      down = false;
      left = diff < 0;
      right = diff > 0;
      fire = false;
    }
  }

  return { up, down, left, right, fire };
}
