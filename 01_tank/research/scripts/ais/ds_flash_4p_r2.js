let __tt_mem = {
  round: -1,
  map: null,
  mapRound: -1,
  mapCell: 0,
  enemyHist: {},
  selfHist: [],
  prevMoving: false,
  lastFireFrame: -100000,
  recoverUntil: -1,
  recoverDir: 1,
  aim: null,
  path: null,
  pathFrame: -100000,
  pathTargetId: null,
  pathGoalX: 0,
  pathGoalY: 0
};

function ai(state) {
  const FAIL = { up: false, down: false, left: false, right: false, fire: false };
  try {
    if (!state || !state.you || !state.you.alive) return FAIL;

    const round = state.round | 0;
    if (__tt_mem.round !== round) {
      __tt_mem.round = round;
      __tt_mem.map = null;
      __tt_mem.mapRound = -1;
      __tt_mem.mapCell = 0;
      __tt_mem.enemyHist = {};
      __tt_mem.selfHist = [];
      __tt_mem.prevMoving = false;
      __tt_mem.lastFireFrame = -100000;
      __tt_mem.recoverUntil = -1;
      __tt_mem.recoverDir = 1;
      __tt_mem.aim = null;
      __tt_mem.path = null;
      __tt_mem.pathFrame = -100000;
      __tt_mem.pathTargetId = null;
      __tt_mem.pathGoalX = 0;
      __tt_mem.pathGoalY = 0;
    }

    const frame = state.frame | 0;
    const env = state.env;
    const arena = state.arena;
    const you = state.you;
    const R = env.tankR;

    if (!__tt_mem.map || __tt_mem.mapRound !== round || __tt_mem.mapCell !== env.cell) {
      ttBuildMap(state);
    }

    __tt_mem.selfHist.push({ f: frame, x: you.x, y: you.y });
    while (__tt_mem.selfHist.length && frame - __tt_mem.selfHist[0].f > 100) {
      __tt_mem.selfHist.shift();
    }

    const enemies = ttUpdateEnemies(state);

    let stuckNow = false;
    if (frame >= __tt_mem.recoverUntil && __tt_mem.prevMoving && __tt_mem.selfHist.length) {
      let old = null;
      for (let i = 0; i < __tt_mem.selfHist.length; i++) {
        if (frame - __tt_mem.selfHist[i].f >= 60) old = __tt_mem.selfHist[i];
        else break;
      }
      if (old && Math.hypot(you.x - old.x, you.y - old.y) < 12) stuckNow = true;
    }

    if (stuckNow) {
      __tt_mem.recoverUntil = frame + 16;
      __tt_mem.recoverDir = Math.random() < 0.5 ? -1 : 1;
      __tt_mem.path = null;
      __tt_mem.selfHist = [{ f: frame, x: you.x, y: you.y }];
    }

    if (frame < __tt_mem.recoverUntil) {
      const out = { up: false, down: true, left: false, right: false, fire: false };
      if (__tt_mem.recoverDir > 0) out.right = true;
      else out.left = true;
      __tt_mem.prevMoving = true;
      return out;
    }

    const aim = ttUpdateAim(state, enemies);

    let target = null;
    if (aim && aim.score > 0 && aim.targetId != null) {
      for (let i = 0; i < enemies.length; i++) {
        if (enemies[i].id === aim.targetId) {
          target = enemies[i];
          break;
        }
      }
    }
    if (!target && enemies.length) {
      let bestD = Infinity;
      for (let i = 0; i < enemies.length; i++) {
        if (enemies[i].dist < bestD) {
          bestD = enemies[i].dist;
          target = enemies[i];
        }
      }
    }

    const danger = ttBulletDanger(state, frame);

    let desiredAngle = null;
    let move = "stop";
    let evade = false;

    if (danger && danger.score > 0) {
      desiredAngle = danger.angle;
      move = "forward";
      evade = true;
    } else if (aim && aim.score > 0) {
      desiredAngle = aim.angle;
      if (target) {
        const dist = Math.hypot(target.x - you.x, target.y - you.y);
        const ad = Math.abs(ttNorm(aim.angle - you.angle));
        if (ad < 0.35) {
          if (dist > 210) move = "forward";
          else if (dist < 88) move = "back";
          else move = "stop";
        } else {
          move = "stop";
        }
      } else {
        move = "stop";
      }
    } else {
      if (target) {
        const dist = Math.hypot(target.x - you.x, target.y - you.y);
        let goalX = target.x;
        let goalY = target.y;

        if (dist < 105) {
          const dx = you.x - target.x;
          const dy = you.y - target.y;
          const len = Math.hypot(dx, dy) || 1;
          goalX = you.x + dx / len * 140;
          goalY = you.y + dy / len * 140;
          goalX = Math.max(30, Math.min(arena.width - 30, goalX));
          goalY = Math.max(30, Math.min(arena.height - 30, goalY));
        }

        const needPath =
          !__tt_mem.path ||
          frame - __tt_mem.pathFrame > 16 ||
          __tt_mem.pathTargetId !== target.id ||
          Math.hypot(__tt_mem.pathGoalX - goalX, __tt_mem.pathGoalY - goalY) > env.cell * 0.6 ||
          __tt_mem.path.round !== round;

        if (needPath) {
          __tt_mem.path = ttFindPath(state, you.x, you.y, goalX, goalY);
          __tt_mem.pathFrame = frame;
          __tt_mem.pathTargetId = target.id;
          __tt_mem.pathGoalX = goalX;
          __tt_mem.pathGoalY = goalY;
        }

        const wp = ttGetWaypoint(state);
        if (wp) {
          desiredAngle = Math.atan2(wp.y - you.y, wp.x - you.x);
          move = "forward";
          const dw = Math.hypot(wp.x - you.x, wp.y - you.y);
          if (dw < 10 && __tt_mem.path && __tt_mem.path.nodes && __tt_mem.path.nodes.length === 1) {
            move = "stop";
          }
        }
      }

      if (desiredAngle === null) {
        desiredAngle = you.angle;
        move = "stop";
      }
    }

    if (move === "forward") {
      const ax = you.x + Math.cos(you.angle) * (R + 9);
      const ay = you.y + Math.sin(you.angle) * (R + 9);
      if (!ttPointClear(ax, ay, R + 0.5, arena.walls, arena)) {
        move = "stop";
      }
    }

    let left = false;
    let right = false;
    let up = false;
    let down = false;

    if (desiredAngle !== null) {
      const diff = ttNorm(desiredAngle - you.angle);
      const dead = evade ? 0.10 : 0.14;

      if (diff > dead) right = true;
      else if (diff < -dead) left = true;

      if (move === "forward") {
        if (evade) {
          if (Math.abs(diff) < 1.6) up = true;
          else if (Math.abs(diff) > 2.0) down = true;
        } else {
          if (Math.abs(diff) < 1.85) up = true;
        }
      } else if (move === "back") {
        if (Math.abs(diff) < 1.15) down = true;
      } else if (move === "stop") {
        const vAlong = you.vx * Math.cos(you.angle) + you.vy * Math.sin(you.angle);
        if (!evade && Math.abs(diff) < 0.6 && vAlong > 1.4) down = true;
      }
    }

    let fire = false;
    const canFire = you.bullets < env.bmax && frame - __tt_mem.lastFireFrame >= env.fcool;

    if (canFire && enemies.length) {
      const sim = ttSimShot(state, you.angle, enemies, 110);
      if (sim.hit) {
        fire = true;
        __tt_mem.lastFireFrame = frame;
      }
    }

    __tt_mem.prevMoving = up || down;

    return { up: up, down: down, left: left, right: right, fire: fire };
  } catch (e) {
    return FAIL;
  }
}

function ttNorm(a) {
  while (a > Math.PI) a -= Math.PI * 2;
  while (a < -Math.PI) a += Math.PI * 2;
  return a;
}

function ttPointClear(x, y, r, walls, arena) {
  if (x < r || y < r || x > arena.width - r || y > arena.height - r) return false;
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    const cx = x < w.x ? w.x : (x > w.x + w.w ? w.x + w.w : x);
    const cy = y < w.y ? w.y : (y > w.y + w.h ? w.y + w.h : y);
    const dx = x - cx;
    const dy = y - cy;
    if (dx * dx + dy * dy < r * r - 1e-6) return false;
  }
  return true;
}

function ttSegmentClear(x1, y1, x2, y2, r, walls, arena) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const dist = Math.hypot(dx, dy);
  const steps = Math.max(2, Math.ceil(dist / 2));
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    if (!ttPointClear(x1 + dx * t, y1 + dy * t, r, walls, arena)) return false;
  }
  return true;
}

function ttBuildMap(state) {
  const arena = state.arena;
  const env = state.env;
  const walls = arena.walls;
  const R = env.tankR;
  const cell = env.cell;
  const cols = Math.floor((arena.width - 0.001) / cell);
  const rows = Math.floor((arena.height - 0.001) / cell);
  const nodes = [];
  const adj = [];

  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const x = (c + 0.5) * cell;
      const y = (r + 0.5) * cell;
      const pass = ttPointClear(x, y, R + 0.6, walls, arena);
      nodes.push({ c: c, r: r, x: x, y: y, pass: pass });
    }
  }

  for (let i = 0; i < nodes.length; i++) adj.push([]);

  const idx = (c, r) => r * cols + c;

  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const id = idx(c, r);
      if (!nodes[id].pass) continue;

      if (c + 1 < cols) {
        const id2 = idx(c + 1, r);
        if (nodes[id2].pass && ttSegmentClear(nodes[id].x, nodes[id].y, nodes[id2].x, nodes[id2].y, R + 0.3, walls, arena)) {
          adj[id].push(id2);
          adj[id2].push(id);
        }
      }

      if (r + 1 < rows) {
        const id2 = idx(c, r + 1);
        if (nodes[id2].pass && ttSegmentClear(nodes[id].x, nodes[id].y, nodes[id2].x, nodes[id2].y, R + 0.3, walls, arena)) {
          adj[id].push(id2);
          adj[id2].push(id);
        }
      }
    }
  }

  __tt_mem.map = {
    cols: cols,
    rows: rows,
    cell: cell,
    nodes: nodes,
    adj: adj,
    round: state.round
  };
  __tt_mem.mapRound = state.round;
  __tt_mem.mapCell = cell;
}

function ttNearestNode(map, x, y, walls, arena, R, requireClear) {
  let best = -1;
  let bestScore = Infinity;
  for (let i = 0; i < map.nodes.length; i++) {
    const n = map.nodes[i];
    if (!n.pass) continue;
    const d = Math.hypot(n.x - x, n.y - y);
    let score = d;
    if (requireClear) {
      if (!ttSegmentClear(x, y, n.x, n.y, R + 0.3, walls, arena)) score += 10000;
    }
    if (score < bestScore) {
      bestScore = score;
      best = i;
    }
  }
  return best;
}

function ttFindPath(state, sx, sy, tx, ty) {
  const map = __tt_mem.map;
  if (!map) return null;

  const R = state.env.tankR;
  const start = ttNearestNode(map, sx, sy, state.arena.walls, state.arena, R, true);
  const goal = ttNearestNode(map, tx, ty, state.arena.walls, state.arena, R, false);
  if (start < 0 || goal < 0) return null;

  const N = map.nodes.length;
  const dist = new Array(N).fill(Infinity);
  const fscore = new Array(N).fill(Infinity);
  const parent = new Array(N).fill(-1);
  const closed = new Array(N).fill(false);
  const open = [start];

  dist[start] = 0;
  fscore[start] = Math.hypot(map.nodes[start].x - map.nodes[goal].x, map.nodes[start].y - map.nodes[goal].y);

  let found = false;

  while (open.length) {
    let bi = 0;
    for (let i = 1; i < open.length; i++) {
      if (fscore[open[i]] < fscore[open[bi]]) bi = i;
    }

    const u = open.splice(bi, 1)[0];
    if (u === goal) {
      found = true;
      break;
    }
    if (closed[u]) continue;
    closed[u] = true;

    const adj = map.adj[u];
    for (let i = 0; i < adj.length; i++) {
      const v = adj[i];
      if (closed[v]) continue;

      const nd = dist[u] + Math.hypot(map.nodes[u].x - map.nodes[v].x, map.nodes[u].y - map.nodes[v].y);
      if (nd < dist[v] - 1e-9) {
        dist[v] = nd;
        parent[v] = u;
        fscore[v] = nd + Math.hypot(map.nodes[v].x - map.nodes[goal].x, map.nodes[v].y - map.nodes[goal].y);
        if (open.indexOf(v) < 0) open.push(v);
      }
    }
  }

  if (!found) return null;

  const ids = [];
  let cur = goal;
  while (cur !== -1) {
    ids.push(cur);
    if (cur === start) break;
    cur = parent[cur];
    if (ids.length > N + 2) return null;
  }

  if (ids[ids.length - 1] !== start) return null;
  ids.reverse();

  const nodes = [];
  for (let i = 0; i < ids.length; i++) {
    nodes.push({ x: map.nodes[ids[i]].x, y: map.nodes[ids[i]].y });
  }

  return { nodes: nodes, nodeIds: ids, round: state.round };
}

function ttGetWaypoint(state) {
  const p = __tt_mem.path;
  if (!p || !p.nodes || p.nodes.length === 0) return null;

  const you = state.you;
  const walls = state.arena.walls;
  const arena = state.arena;
  const R = state.env.tankR;
  let best = null;

  for (let i = p.nodes.length - 1; i >= 0; i--) {
    const n = p.nodes[i];
    if (ttSegmentClear(you.x, you.y, n.x, n.y, R + 0.2, walls, arena)) {
      best = n;
      break;
    }
  }

  if (!best) best = p.nodes[0];
  return best;
}

function ttUpdateEnemies(state) {
  const frame = state.frame;
  const env = state.env;
  const you = state.you;
  const arr = [];
  const hist = __tt_mem.enemyHist;

  for (let i = 0; i < state.tanks.length; i++) {
    const t = state.tanks[i];
    if (!t.alive || t.isYou || t.id === you.id) continue;

    let vx = 0;
    let vy = 0;
    const prev = hist[t.id];

    if (prev && frame > prev.f && frame - prev.f < 40) {
      const dt = frame - prev.f;
      vx = (t.x - prev.x) / dt;
      vy = (t.y - prev.y) / dt;
      const sp = Math.hypot(vx, vy);
      const max = env.vmax * 1.3;
      if (sp > max) {
        vx = vx * max / sp;
        vy = vy * max / sp;
      }
    }

    hist[t.id] = { f: frame, x: t.x, y: t.y };

    arr.push({
      id: t.id,
      x: t.x,
      y: t.y,
      vx: vx,
      vy: vy,
      dist: Math.hypot(t.x - you.x, t.y - you.y),
      angle: t.angle
    });
  }

  return arr;
}

function ttAdvanceBullet(state, x, y, vx, vy) {
  const br = 2.5;
  const walls = state.arena.walls;
  const arena = state.arena;

  x += vx;
  y += vy;

  if (x < br) {
    x = br;
    vx = Math.abs(vx);
  } else if (x > arena.width - br) {
    x = arena.width - br;
    vx = -Math.abs(vx);
  }

  if (y < br) {
    y = br;
    vy = Math.abs(vy);
  } else if (y > arena.height - br) {
    y = arena.height - br;
    vy = -Math.abs(vy);
  }

  for (let iter = 0; iter < 2; iter++) {
    let coll = false;

    for (let wi = 0; wi < walls.length; wi++) {
      const w = walls[wi];
      const cx = x < w.x ? w.x : (x > w.x + w.w ? w.x + w.w : x);
      const cy = y < w.y ? w.y : (y > w.y + w.h ? w.y + w.h : y);
      let dx = x - cx;
      let dy = y - cy;
      let d2 = dx * dx + dy * dy;

      if (d2 < br * br - 1e-6) {
        let d = Math.sqrt(d2);
        let nx = 0;
        let ny = 0;

        if (d > 1e-6) {
          nx = dx / d;
          ny = dy / d;
          x = cx + nx * (br + 0.01);
          y = cy + ny * (br + 0.01);
        } else {
          const left = x - w.x;
          const right = w.x + w.w - x;
          const top = y - w.y;
          const bot = w.y + w.h - y;
          const m = Math.min(left, right, top, bot);

          if (m === left) {
            nx = -1;
            ny = 0;
            x = w.x - br - 0.01;
          } else if (m === right) {
            nx = 1;
            ny = 0;
            x = w.x + w.w + br + 0.01;
          } else if (m === top) {
            nx = 0;
            ny = -1;
            y = w.y - br - 0.01;
          } else {
            nx = 0;
            ny = 1;
            y = w.y + w.h + br + 0.01;
          }
        }

        const dot = vx * nx + vy * ny;
        if (dot < 0) {
          vx -= 2 * dot * nx;
          vy -= 2 * dot * ny;
        }
        coll = true;
      }
    }

    if (!coll) break;
  }

  return { x: x, y: y, vx: vx, vy: vy };
}

function ttSimShot(state, angle, enemies, maxFrames) {
  const you = state.you;
  const env = state.env;
  const arena = state.arena;
  const walls = arena.walls;
  const br = 2.5;
  const bspd = env.bspd;

  const dx = Math.cos(angle);
  const dy = Math.sin(angle);

  let st = 12;
  for (; st >= 0; st -= 1) {
    const sx = you.x + dx * st;
    const sy = you.y + dy * st;
    if (ttPointClear(sx, sy, br, walls, arena)) break;
  }
  if (st < 0) st = 0;

  let x = you.x + dx * st;
  let y = you.y + dy * st;
  let vx = dx * bspd + you.vx * 0.35;
  let vy = dy * bspd + you.vy * 0.35;

  for (let f = 1; f <= maxFrames; f++) {
    const n = ttAdvanceBullet(state, x, y, vx, vy);
    x = n.x;
    y = n.y;
    vx = n.vx;
    vy = n.vy;

    for (let i = 0; i < enemies.length; i++) {
      const e = enemies[i];
      const ex = e.x + e.vx * f;
      const ey = e.y + e.vy * f;
      const ddx = x - ex;
      const ddy = y - ey;
      if (ddx * ddx + ddy * ddy < 144) {
        return { hit: { id: e.id, frame: f, x: ex, y: ey }, selfHit: null };
      }
    }

    if (f > 20) {
      const ddx = x - you.x;
      const ddy = y - you.y;
      if (ddx * ddx + ddy * ddy < 144) {
        return { hit: null, selfHit: f };
      }
    }
  }

  return { hit: null, selfHit: null };
}

function ttUpdateAim(state, enemies) {
  const frame = state.frame;
  const you = state.you;
  const cached = __tt_mem.aim;

  if (cached && frame - cached.frame >= 0 && frame - cached.frame < 12 && cached.round === state.round) {
    if (cached.score > 0) {
      let alive = false;
      for (let i = 0; i < enemies.length; i++) {
        if (enemies[i].id === cached.targetId) {
          alive = true;
          break;
        }
      }
      if (alive) return cached;
    } else {
      return cached;
    }
  }

  if (!enemies.length) {
    __tt_mem.aim = { frame: frame, round: state.round, angle: you.angle, score: -1, targetId: null };
    return __tt_mem.aim;
  }

  const angles = [];

  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    angles.push(Math.atan2(e.y - you.y, e.x - you.x));
  }

  const N = 32;
  for (let i = 0; i < N; i++) {
    angles.push(-Math.PI + (i + 0.5) * Math.PI * 2 / N);
  }

  let best = null;

  for (let ai = 0; ai < angles.length; ai++) {
    const angle = angles[ai];
    const sim = ttSimShot(state, angle, enemies, 110);
    if (!sim.hit) continue;

    let score = 1000 - sim.hit.frame * 3;

    for (let i = 0; i < enemies.length; i++) {
      if (enemies[i].id === sim.hit.id) {
        score += Math.max(0, 25 - enemies[i].dist * 0.08);
        break;
      }
    }

    const ad = Math.abs(ttNorm(angle - you.angle));
    score -= ad * 7;

    if (!best || score > best.score) {
      best = {
        frame: frame,
        round: state.round,
        angle: angle,
        score: score,
        targetId: sim.hit.id,
        hitFrame: sim.hit.frame
      };
    }
  }

  if (!best) {
    best = { frame: frame, round: state.round, angle: you.angle, score: -1, targetId: null };
  }

  __tt_mem.aim = best;
  return best;
}

function ttBulletDanger(state, frame) {
  const you = state.you;
  let best = null;

  for (let i = 0; i < state.bullets.length; i++) {
    const b = state.bullets[i];

    if (b.owner === you.id && frame - __tt_mem.lastFireFrame < 24) continue;

    let x = b.x;
    let y = b.y;
    let vx = b.vx;
    let vy = b.vy;
    let minD = Infinity;
    let minT = 0;
    let bx = x;
    let by = y;

    for (let f = 1; f <= 50; f++) {
      const n = ttAdvanceBullet(state, x, y, vx, vy);
      x = n.x;
      y = n.y;
      vx = n.vx;
      vy = n.vy;

      const d = Math.hypot(you.x - x, you.y - y);
      if (d < minD) {
        minD = d;
        minT = f;
        bx = x;
        by = y;
      }
    }

    if (minD < 24 && minT < 46) {
      let ex = you.x - bx;
      let ey = you.y - by;
      let len = Math.hypot(ex, ey);

      if (len < 1) {
        ex = -vy;
        ey = vx;
        len = Math.hypot(ex, ey) || 1;
      }

      ex /= len;
      ey /= len;

      if (!ttPointClear(you.x + ex * 35, you.y + ey * 35, 10, state.arena.walls, state.arena)) {
        ex = -ex;
        ey = -ey;
      }

      const score = (60 - minT) + (30 - minD);

      if (!best || score > best.score) {
        best = {
          score: score,
          angle: Math.atan2(ey, ex),
          minT: minT,
          minD: minD
        };
      }
    }
  }

  return best;
}
