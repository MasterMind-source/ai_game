function ai(state) {
  const t0 = aiNow();
  if (!state || !state.you || !state.arena || !state.env) return aiFinish(t0, aiEmpty(), state ? state.frame : 0);

  if (state.round !== AI_MEM.round || state.frame < AI_MEM.lastFrame) aiResetRound(state);

  const env = state.env;
  const me = state.you;
  let dt = state.frame - AI_MEM.lastFrame;
  if (!isFinite(dt) || dt <= 0) dt = env.aiEvery || 4;
  dt = Math.max(1, Math.min(30, dt));

  if (!me.alive) {
    AI_MEM.lastFrame = state.frame;
    return aiFinish(t0, aiEmpty(), state.frame);
  }

  const walls = state.arena.walls || [];
  aiUpdateEnemyHist(state, dt);
  aiUpdateBulletTracks(state, dt);

  const enemies = [];
  for (let i = 0; i < state.tanks.length; i++) {
    const t = state.tanks[i];
    if (!t.isYou && t.alive && t.id !== me.id) enemies.push(t);
  }

  const target = aiChooseTarget(state, enemies, walls);
  if (!target) AI_MEM.targetId = null;
  else if (target.id !== AI_MEM.targetId) {
    AI_MEM.targetId = target.id;
    AI_MEM.forceRepath = true;
  }

  const stuck = aiUpdateStuck(state);
  const graph = aiGetGraph(state);
  const danger = aiBuildDanger(state, walls, env, 20);
  const aim = aiGetAim(state, enemies, target, walls, env);
  const path = aiGetPath(state, graph, target);
  const waypoint = aiChooseWaypoint(state, graph, path, target, walls, env);

  const move = aiChooseMovement(state, enemies, target, aim, waypoint, danger, walls, env);

  let fire = false;
  if (target && enemies.length > 0) {
    const diff = Math.abs(aiAngleDiff(me.angle, aim.angle));
    const tol = Math.max(0.16, env.turn * (env.aiEvery || 4) * 0.78);
    const cool = state.frame - AI_MEM.lastAcceptedFireFrame;
    const bullets = me.bullets || 0;
    const reserve = env.bmax - 1;
    let ammoOk = bullets < env.bmax;
    if (ammoOk && bullets >= reserve && aim.score < 70) ammoOk = false;
    fire = ammoOk && cool >= env.fcool && isFinite(aim.score) && aim.score > 25 && diff <= tol;
  }

  const action = {
    up: !!move.up,
    down: !!move.down,
    left: !!move.left,
    right: !!move.right,
    fire: fire
  };

  AI_MEM.lastAction = action;
  AI_MEM.pendingFire = fire ? state.frame : null;
  AI_MEM.lastFrame = state.frame;
  AI_MEM.forceRepath = false;

  return aiFinish(t0, action, state.frame);
}

const AI_KEYS = ["up", "down", "left", "right"];
let AI_MEM = { round: -1, lastFrame: 0, slowStreak: 0 };

function aiEmpty() {
  return { up: false, down: false, left: false, right: false, fire: false };
}

function aiNow() {
  if (typeof performance !== "undefined" && performance && typeof performance.now === "function") return performance.now();
  return Date.now();
}

function aiFinish(t0, action, frame) {
  const ms = aiNow() - t0;
  if (ms > 50) {
    const s = (AI_MEM.slowStreak || 0) + 1;
    if (s >= 3) {
      AI_MEM.slowStreak = 0;
      AI_MEM.lastAction = aiEmpty();
      AI_MEM.pendingFire = null;
      return aiEmpty();
    }
    AI_MEM.slowStreak = s;
  } else {
    AI_MEM.slowStreak = 0;
  }
  if (AI_MEM.pendingFire !== null && AI_MEM.pendingFire !== undefined) {
    AI_MEM.lastCommandFireFrame = AI_MEM.pendingFire;
    AI_MEM.pendingFire = null;
  }
  return action;
}

function aiResetRound(state) {
  const oldStreak = AI_MEM && AI_MEM.slowStreak ? AI_MEM.slowStreak : 0;
  AI_MEM = {
    round: state.round,
    lastFrame: state.frame,
    slowStreak: oldStreak,
    pendingFire: null,
    enemyHist: {},
    bulletTracks: [],
    prevYourBullets: (state.you && state.you.bullets) || 0,
    lastAction: aiEmpty(),
    lastCommandFireFrame: -1e9,
    lastAcceptedFireFrame: -1e9,
    graph: null,
    pathCache: null,
    aimCache: null,
    posHistory: [],
    stuckUntil: -1,
    stuckCooldown: -1,
    orbitSign: 1,
    orbitFlipFrame: state.frame,
    targetId: null,
    forceRepath: true
  };
}

function aiClamp(v, a, b) {
  return v < a ? a : v > b ? b : v;
}

function aiDist(a, b) {
  return Math.hypot(a.x - b.x, a.y - b.y);
}

function aiAngleDiff(a, b) {
  let d = a - b;
  while (d > Math.PI) d -= Math.PI * 2;
  while (d < -Math.PI) d += Math.PI * 2;
  return d;
}

function aiUpdateEnemyHist(state, dt) {
  const hist = AI_MEM.enemyHist;
  const env = state.env;
  const maxV = env.vmax * 1.35;
  for (let i = 0; i < state.tanks.length; i++) {
    const t = state.tanks[i];
    if (t.isYou || !t.alive || t.id === state.you.id) {
      delete hist[t.id];
      continue;
    }
    const h = hist[t.id];
    if (!h || t.frame < h.frame || Math.abs(t.x - h.x) > maxV * dt * 3 || Math.abs(t.y - h.y) > maxV * dt * 3) {
      hist[t.id] = { frame: state.frame, x: t.x, y: t.y, vx: 0, vy: 0 };
    } else {
      const vx = aiClamp((t.x - h.x) / dt, -maxV, maxV);
      const vy = aiClamp((t.y - h.y) / dt, -maxV, maxV);
      hist[t.id] = {
        frame: state.frame,
        x: t.x,
        y: t.y,
        vx: h.vx * 0.35 + vx * 0.65,
        vy: h.vy * 0.35 + vy * 0.65
      };
    }
  }
}

function aiMirrorPoint(x, y, arena, r) {
  const minX = r;
  const maxX = arena.width - r;
  const minY = r;
  const maxY = arena.height - r;
  const sx = maxX - minX;
  const sy = maxY - minY;
  if (sx > 0) {
    let u = (x - minX) % (sx * 2);
    if (u < 0) u += sx * 2;
    x = minX + (u > sx ? sx * 2 - u : u);
  }
  if (sy > 0) {
    let u = (y - minY) % (sy * 2);
    if (u < 0) u += sy * 2;
    y = minY + (u > sy ? sy * 2 - u : u);
  }
  return { x: x, y: y };
}

function aiUpdateBulletTracks(state, dt) {
  const env = state.env;
  const me = state.you;
  const tracks = AI_MEM.bulletTracks || [];
  const bullets = state.bullets || [];

  for (let i = 0; i < tracks.length; i++) tracks[i].matched = false;

  const inc = (me.bullets || 0) - (AI_MEM.prevYourBullets || 0);
  if (inc > 0) {
    let guess = state.frame - dt;
    if (state.frame - AI_MEM.lastCommandFireFrame <= dt + (env.aiEvery || 4) + 2) guess = AI_MEM.lastCommandFireFrame;
    if (guess > AI_MEM.lastAcceptedFireFrame) AI_MEM.lastAcceptedFireFrame = guess;
  }

  for (let i = 0; i < bullets.length; i++) {
    const b = bullets[i];
    let best = null;
    let bestCost = 1e9;
    for (let j = 0; j < tracks.length; j++) {
      const tr = tracks[j];
      if (tr.matched || tr.owner !== b.owner) continue;
      const p = aiMirrorPoint(tr.x + tr.vx * dt, tr.y + tr.vy * dt, state.arena, 2.5);
      const dc = Math.hypot(b.x - p.x, b.y - p.y);
      const dv = Math.hypot((b.vx || 0) - tr.vx, (b.vy || 0) - tr.vy) * 2;
      const cost = dc + dv;
      if (cost < bestCost) {
        bestCost = cost;
        best = tr;
      }
    }

    if (best && bestCost < 140) {
      best.matched = true;
      best.x = b.x;
      best.y = b.y;
      best.vx = b.vx || 0;
      best.vy = b.vy || 0;
      b.__aiAge = state.frame - best.born;
    } else {
      const recentFire = state.frame - AI_MEM.lastCommandFireFrame <= dt + (env.aiEvery || 4) + 2;
      let born = state.frame - dt;
      if (b.owner === me.id && !inc && !recentFire) born = state.frame - (env.aiEvery || 4) * 5;
      tracks.push({
        owner: b.owner,
        x: b.x,
        y: b.y,
        vx: b.vx || 0,
        vy: b.vy || 0,
        born: born,
        matched: true
      });
      b.__aiAge = state.frame - born;
      if (b.owner === me.id && (inc || recentFire)) {
        const g = recentFire ? AI_MEM.lastCommandFireFrame : state.frame - dt;
        if (g > AI_MEM.lastAcceptedFireFrame) AI_MEM.lastAcceptedFireFrame = g;
      }
    }
  }

  AI_MEM.bulletTracks = tracks.filter(function (tr) {
    return tr.matched && state.frame - tr.born < env.blife + 30;
  });
  AI_MEM.prevYourBullets = me.bullets || 0;
}

function aiGetGraph(state) {
  if (AI_MEM.graph) return AI_MEM.graph;
  AI_MEM.graph = aiBuildGraph(state);
  return AI_MEM.graph;
}

function aiBuildGraph(state) {
  const env = state.env;
  const arena = state.arena;
  const walls = arena.walls || [];
  const cell = env.cell;
  const cols = Math.max(1, Math.round(arena.width / cell));
  const rows = Math.max(1, Math.round(arena.height / cell));
  const n = cols * rows;
  const nodes = [];
  const blocked = [];

  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const i = r * cols + c;
      const node = { i: i, c: c, r: r, x: (c + 0.5) * cell, y: (r + 0.5) * cell };
      nodes.push(node);
      blocked[i] = aiPointHitsWall(node.x, node.y, walls, env.tankR + 1);
    }
  }

  const adj = [];
  for (let i = 0; i < n; i++) adj.push([]);
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const i = r * cols + c;
      if (blocked[i]) continue;
      if (c + 1 < cols) {
        const j = r * cols + c + 1;
        if (!blocked[j] && !aiSegBlocked(nodes[i].x, nodes[i].y, nodes[j].x, nodes[j].y, walls, env.tankR + 1.5)) {
          adj[i].push(j);
          adj[j].push(i);
        }
      }
      if (r + 1 < rows) {
        const j = (r + 1) * cols + c;
        if (!blocked[j] && !aiSegBlocked(nodes[i].x, nodes[i].y, nodes[j].x, nodes[j].y, walls, env.tankR + 1.5)) {
          adj[i].push(j);
          adj[j].push(i);
        }
      }
    }
  }

  return { cols: cols, rows: rows, cell: cell, nodes: nodes, adj: adj, blocked: blocked };
}

function aiCellOf(x, y, graph, arena) {
  const c = aiClamp(Math.floor(x / graph.cell), 0, graph.cols - 1);
  const r = aiClamp(Math.floor(y / graph.cell), 0, graph.rows - 1);
  return { c: c, r: r, i: r * graph.cols + c };
}

function aiAStar(graph, start, goal) {
  const n = graph.nodes.length;
  if (start === goal) return [start];
  const g = new Array(n).fill(Infinity);
  const f = new Array(n).fill(Infinity);
  const parent = new Array(n).fill(-1);
  const closed = new Array(n).fill(false);
  const open = [start];

  function h(i) {
    const a = graph.nodes[i];
    const b = graph.nodes[goal];
    return Math.abs(a.c - b.c) + Math.abs(a.r - b.r);
  }

  g[start] = 0;
  f[start] = h(start);
  let found = -1;
  let best = start;
  let bestH = h(start);

  let guard = 0;
  while (open.length && guard++ < n * 8) {
    let pick = 0;
    for (let k = 1; k < open.length; k++) if (f[open[k]] < f[open[pick]]) pick = k;
    const cur = open.splice(pick, 1)[0];
    if (closed[cur]) continue;
    closed[cur] = true;
    const hc = h(cur);
    if (hc < bestH) {
      bestH = hc;
      best = cur;
    }
    if (cur === goal) {
      found = cur;
      break;
    }
    const nb = graph.adj[cur];
    for (let k = 0; k < nb.length; k++) {
      const v = nb[k];
      if (closed[v]) continue;
      const ng = g[cur] + 1;
      if (ng < g[v]) {
        g[v] = ng;
        f[v] = ng + h(v);
        parent[v] = cur;
        if (open.indexOf(v) < 0) open.push(v);
      }
    }
  }

  let end = found >= 0 ? found : best;
  const path = [];
  let guard2 = 0;
  while (end >= 0 && guard2++ < n) {
    path.push(end);
    if (end === start) break;
    end = parent[end];
  }
  path.reverse();
  return path.length ? path : [start];
}

function aiGetPath(state, graph, target) {
  if (!graph || !target || !target.alive) return null;
  const me = state.you;
  const sc = aiCellOf(me.x, me.y, graph, state.arena);
  const gc = aiCellOf(target.x, target.y, graph, state.arena);
  const key = sc.i + ":" + gc.i;
  const cache = AI_MEM.pathCache;
  const stale = !cache || cache.key !== key || cache.targetId !== target.id || state.frame - cache.frame >= 16 || AI_MEM.forceRepath;
  if (stale) {
    const path = aiAStar(graph, sc.i, gc.i);
    AI_MEM.pathCache = { frame: state.frame, key: key, targetId: target.id, path: path };
  }
  return AI_MEM.pathCache.path;
}

function aiChooseWaypoint(state, graph, path, target, walls, env) {
  const me = state.you;
  if (!graph || !path || !path.length || !target) return { x: me.x, y: me.y };

  let idx = 0;
  for (let i = path.length - 1; i >= 1; i--) {
    const node = graph.nodes[path[i]];
    if (node && aiSegClear(me.x, me.y, node.x, node.y, walls, env.tankR + 1.5)) {
      idx = i;
      break;
    }
  }
  let wp = graph.nodes[path[idx]] || { x: me.x, y: me.y };

  if (aiSegClear(me.x, me.y, target.x, target.y, walls, env.tankR + 1.2)) {
    const d = aiDist(me, target);
    if (d < 185) {
      if (state.frame - AI_MEM.orbitFlipFrame > 110) {
        AI_MEM.orbitSign *= -1;
        AI_MEM.orbitFlipFrame = state.frame;
      }
      let rx = me.x - target.x;
      let ry = me.y - target.y;
      let rl = Math.hypot(rx, ry);
      if (rl < 0.01) {
        rx = Math.cos(target.angle || 0);
        ry = Math.sin(target.angle || 0);
        rl = 1;
      }
      rx /= rl;
      ry /= rl;
      const px = -ry * AI_MEM.orbitSign;
      const py = rx * AI_MEM.orbitSign;
      let tx = target.x + rx * 145 + px * 55;
      let ty = target.y + ry * 145 + py * 55;
      const m = aiMirrorPoint(tx, ty, state.arena, env.tankR + 2);
      tx = m.x;
      ty = m.y;
      if (aiSegClear(me.x, me.y, tx, ty, walls, env.tankR + 1.5)) {
        wp = { x: tx, y: ty };
      } else {
        tx = me.x + px * 55;
        ty = me.y + py * 55;
        const m2 = aiMirrorPoint(tx, ty, state.arena, env.tankR + 2);
        if (aiSegClear(me.x, me.y, m2.x, m2.y, walls, env.tankR + 1.5)) wp = m2;
      }
    } else if (d > 260) {
      wp = { x: target.x, y: target.y };
    }
  }

  if (aiDist(me, wp) < 8 && idx + 1 < path.length) {
    const nxt = graph.nodes[path[idx + 1]];
    if (nxt) wp = { x: nxt.x, y: nxt.y };
  }

  return wp;
}

function aiUpdateStuck(state) {
  const me = state.you;
  const h = AI_MEM.posHistory;
  h.push({ frame: state.frame, x: me.x, y: me.y });
  while (h.length > 2 && state.frame - h[0].frame > 70) h.shift();
  let stuck = false;
  if (h.length > 1 && state.frame - h[0].frame >= 50 && state.frame > AI_MEM.stuckCooldown) {
    const net = Math.hypot(me.x - h[0].x, me.y - h[0].y);
    if (net < 13) {
      stuck = true;
      AI_MEM.stuckUntil = state.frame + 16;
      AI_MEM.stuckCooldown = state.frame + 28;
      AI_MEM.forceRepath = true;
    }
  }
  return stuck || state.frame < AI_MEM.stuckUntil;
}

function aiChooseTarget(state, enemies, walls) {
  if (!enemies.length) return null;
  const me = state.you;
  const env = state.env;
  let best = null;
  let bestScore = -Infinity;
  for (let i = 0; i < enemies.length; i++) {
    const t = enemies[i];
    let score = -aiDist(me, t) * 0.018;
    if (aiSegClear(me.x, me.y, t.x, t.y, walls, env.tankR + 1.2)) score += 4;
    let incoming = 0;
    const bullets = state.bullets || [];
    for (let j = 0; j < bullets.length; j++) {
      if (bullets[j].owner === t.id && Math.hypot(bullets[j].x - me.x, bullets[j].y - me.y) < 220) incoming++;
    }
    score += Math.min(3, incoming * 0.5);
    if (t.id === AI_MEM.targetId) score += 5;
    if (score > bestScore) {
      bestScore = score;
      best = t;
    }
  }
  return best;
}

function aiPredictEnemy(t, h, frames, arena, env) {
  const vx = h ? h.vx : 0;
  const vy = h ? h.vy : 0;
  return aiMirrorPoint(t.x + vx * frames, t.y + vy * frames, arena, env.tankR);
}

function aiGetAim(state, enemies, target, walls, env) {
  const me = state.you;
  if (!target || !enemies.length) return { angle: me.angle, score: -1e9, targetId: null };

  const key = target.id + ":" + enemies.length;
  const cache = AI_MEM.aimCache;
  const needCoarse = !cache || state.frame - cache.coarseFrame >= 16 || cache.targetId !== target.id || cache.key !== key;

  let best;
  if (needCoarse) {
    const angles = [];
    for (let i = 0; i < 28; i++) angles.push(i * Math.PI * 2 / 28);
    angles.push(me.angle);
    for (let i = 0; i < enemies.length; i++) {
      const e = enemies[i];
      angles.push(Math.atan2(e.y - me.y, e.x - me.x));
      const p = aiPredictEnemy(e, AI_MEM.enemyHist[e.id], 18, state.arena, env);
      angles.push(Math.atan2(p.y - me.y, p.x - me.x));
    }
    best = { angle: me.angle, score: -1e9, targetId: target.id };
    for (let i = 0; i < angles.length; i++) {
      const s = aiScoreShot(state, angles[i], enemies, target, walls, env, 120);
      if (s > best.score) best = { angle: angles[i], score: s, targetId: target.id };
    }
    AI_MEM.aimCache = { coarseFrame: state.frame, targetId: target.id, key: key, best: best };
  } else {
    best = cache.best;
  }

  let refined = best;
  const centers = [best.angle, me.angle];
  const deltas = [-0.18, -0.09, 0, 0.09, 0.18];
  for (let c = 0; c < centers.length; c++) {
    for (let d = 0; d < deltas.length; d++) {
      const a = centers[c] + deltas[d];
      const s = aiScoreShot(state, a, enemies, target, walls, env, 100);
      if (s > refined.score) refined = { angle: a, score: s, targetId: target.id };
    }
  }
  AI_MEM.aimCache.best = refined;
  return refined;
}

function aiScoreShot(state, angle, enemies, target, walls, env, horizon) {
  const me = state.you;
  const p = aiMuzzlePoint(state, angle, walls, env);
  const bvx = Math.cos(angle) * env.bspd + (me.vx || 0) * 0.35;
  const bvy = Math.sin(angle) * env.bspd + (me.vy || 0) * 0.35;
  const tr = aiTraceBullet(p.x, p.y, bvx, bvy, horizon, walls, 2.5);
  let score = 0;
  let hits = 0;

  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    const h = AI_MEM.enemyHist[e.id];
    let minD = 1e9;
    let hitF = -1;
    for (let f = 2; f <= horizon; f++) {
      const ep = aiPredictEnemy(e, h, f, state.arena, env);
      const bp = tr[f];
      if (!bp) break;
      const d = Math.hypot(bp.x - ep.x, bp.y - ep.y);
      if (d < minD) minD = d;
      if (d < 12) {
        hitF = f;
        break;
      }
    }
    if (hitF > 0) {
      let v = 100 - hitF * 0.28;
      if (target && e.id === target.id) v += 30;
      score += v;
      hits++;
    } else if (minD < 22) {
      score += (22 - minD) * 0.5;
    }
  }

  let sx = me.x;
  let sy = me.y;
  let svx = me.vx || 0;
  let svy = me.vy || 0;
  const maxS = env.vmax;
  for (let f = 1; f <= horizon; f++) {
    svx *= env.fric;
    svy *= env.fric;
    const sp = Math.hypot(svx, svy);
    if (sp > maxS) {
      svx *= maxS / sp;
      svy *= maxS / sp;
    }
    sx += svx;
    sy += svy;
    const q = aiMirrorPoint(sx, sy, state.arena, env.tankR);
    sx = q.x;
    sy = q.y;
    if (f >= env.selfSafe && tr[f]) {
      if (Math.hypot(tr[f].x - sx, tr[f].y - sy) < env.tankR + 6) {
        score -= 180;
        break;
      }
    }
  }

  if (hits >= 2) score += 15;
  return score;
}

function aiMuzzlePoint(state, angle, walls, env) {
  const me = state.you;
  const len = env.tankR + 3;
  for (let k = len; k >= 0; k -= 2) {
    const x = me.x + Math.cos(angle) * k;
    const y = me.y + Math.sin(angle) * k;
    if (!aiPointHitsWall(x, y, walls, 2.5) && aiSegClear(me.x, me.y, x, y, walls, 2.5)) return { x: x, y: y };
  }
  return { x: me.x, y: me.y };
}

function aiBuildDanger(state, walls, env, horizon) {
  const samples = [];
  for (let i = 0; i <= horizon; i++) samples.push([]);
  const bullets = state.bullets || [];
  const me = state.you;
  for (let i = 0; i < bullets.length; i++) {
    const b = bullets[i];
    const age = b.__aiAge !== undefined ? b.__aiAge : 1e9;
    if (b.owner === me.id && age < env.selfSafe) continue;
    const tr = aiTraceBullet(b.x, b.y, b.vx || 0, b.vy || 0, horizon, walls, 2.5);
    for (let f = 1; f <= horizon; f++) {
      if (!tr[f]) continue;
      samples[f].push({ x: tr[f].x, y: tr[f].y, owner: b.owner });
    }
  }
  return samples;
}

function aiChooseMovement(state, enemies, target, aim, waypoint, danger, walls, env) {
  const me = state.you;
  const d0 = aiDist(me, waypoint);
  let dirx = 0;
  let diry = 0;
  if (d0 > 1) {
    dirx = (waypoint.x - me.x) / d0;
    diry = (waypoint.y - me.y) / d0;
  }
  let desiredAngle = null;
  if (target && aim && isFinite(aim.score) && aim.score > -100) desiredAngle = aim.angle;
  else if (target) desiredAngle = Math.atan2(target.y - me.y, target.x - me.x);

  const candidates = [
    { up: true },
    { down: true },
    { up: true, left: true },
    { up: true, right: true },
    { down: true, left: true },
    { down: true, right: true },
    { left: true },
    { right: true },
    {}
  ];

  const stuck = state.frame < AI_MEM.stuckUntil;
  const simOthers = [];
  for (let i = 0; i < enemies.length; i++) simOthers.push(enemies[i]);

  const total = Math.max(16, (env.aiEvery || 4) + 14);
  let best = candidates[candidates.length - 1];
  let bestScore = -Infinity;

  for (let i = 0; i < candidates.length; i++) {
    const cand = candidates[i];
    const pos = aiSimulateAction(state, env, walls, simOthers, cand, total, env.aiEvery || 4);
    const fin = pos[pos.length - 1];
    const d1 = Math.hypot(fin.x - waypoint.x, fin.y - waypoint.y);
    const dx = fin.x - me.x;
    const dy = fin.y - me.y;
    const speed = Math.hypot(fin.vx, fin.vy);

    let score = 0;
    if (d0 > 4) {
      score += (d0 - d1) * 0.30;
      score += (dx * dirx + dy * diry) * 0.16;
      if (speed < 0.15) score -= 1.5;
    }

    if (desiredAngle !== null) {
      const da = Math.abs(aiAngleDiff(fin.angle, desiredAngle));
      score -= da * (stuck ? 0.4 : 1.8);
    }

    score -= aiDangerPenalty(pos, danger, env, me.id);
    score -= aiActionCost(cand, AI_MEM.lastAction) * (stuck ? 0.6 : 1.2);

    if (stuck) score += Math.hypot(dx, dy) * 0.35;
    if (target && Math.hypot(fin.x - target.x, fin.y - target.y) < env.tankR * 2 + 5) score -= 4;

    if (score > bestScore) {
      bestScore = score;
      best = cand;
    }
  }

  return best;
}

function aiSimulateAction(state, env, walls, others, action, totalFrames, hold) {
  const me = state.you;
  const sim = { x: me.x, y: me.y, angle: me.angle, vx: me.vx || 0, vy: me.vy || 0 };
  const pos = [{ x: sim.x, y: sim.y, angle: sim.angle, vx: sim.vx, vy: sim.vy }];
  const idle = {};
  for (let f = 1; f <= totalFrames; f++) {
    aiStepTank(sim, f <= hold ? action : idle, walls, others, env, state.arena);
    pos.push({ x: sim.x, y: sim.y, angle: sim.angle, vx: sim.vx, vy: sim.vy });
  }
  return pos;
}

function aiStepTank(s, action, walls, others, env, arena) {
  if (action.left) s.angle -= env.turn;
  if (action.right) s.angle += env.turn;

  const ax = Math.cos(s.angle);
  const ay = Math.sin(s.angle);
  if (action.up) {
    s.vx += env.acc * ax;
    s.vy += env.acc * ay;
  }
  if (action.down) {
    s.vx -= env.acc * ax;
    s.vy -= env.acc * ay;
  }

  s.vx *= env.fric;
  s.vy *= env.fric;
  const sp = Math.hypot(s.vx, s.vy);
  if (sp > env.vmax) {
    s.vx *= env.vmax / sp;
    s.vy *= env.vmax / sp;
  }

  s.x += s.vx;
  s.y += s.vy;

  for (let pass = 0; pass < 2; pass++) {
    for (let i = 0; i < walls.length; i++) aiResolveCircleRect(s, walls[i], env.tankR, 0.2);
  }

  for (let i = 0; i < others.length; i++) {
    const o = others[i];
    if (!o || !o.alive || o.isYou) continue;
    let dx = s.x - o.x;
    let dy = s.y - o.y;
    let d = Math.hypot(dx, dy);
    const minD = env.tankR * 2;
    if (d < minD) {
      if (d < 0.001) {
        dx = Math.cos(s.angle);
        dy = Math.sin(s.angle);
        d = 1;
      }
      const nx = dx / d;
      const ny = dy / d;
      const pen = minD - d;
      s.x += nx * pen;
      s.y += ny * pen;
      const dot = s.vx * nx + s.vy * ny;
      if (dot < 0) {
        s.vx -= 1.2 * dot * nx;
        s.vy -= 1.2 * dot * ny;
      }
    }
  }

  const q = aiMirrorPoint(s.x, s.y, arena, env.tankR);
  s.x = q.x;
  s.y = q.y;
}

function aiDangerPenalty(positions, danger, env, ownerId) {
  let pen = 0;
  const rad = env.tankR + 6;
  const r2 = rad * rad;
  for (let f = 1; f < positions.length; f++) {
    const p = positions[f];
    const list = danger[f] || [];
    for (let i = 0; i < list.length; i++) {
      const b = list[i];
      const dx = p.x - b.x;
      const dy = p.y - b.y;
      if (dx * dx + dy * dy < r2) {
        const w = f <= (env.aiEvery || 4) ? 55 : 30;
        pen += b.owner === ownerId ? w * 0.65 : w;
      }
    }
  }
  return pen;
}

function aiActionCost(a, b) {
  let cost = 0;
  for (let i = 0; i < AI_KEYS.length; i++) {
    const k = AI_KEYS[i];
    if (!!a[k] !== !!(b && b[k])) cost += 1;
  }
  if (a.up && b && b.down) cost += 4;
  if (a.down && b && b.up) cost += 4;
  if (a.left && b && b.right) cost += 2;
  if (a.right && b && b.left) cost += 2;
  return cost;
}

function aiPointHitsWall(x, y, walls, r) {
  const r2 = r * r;
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    const nx = aiClamp(x, w.x, w.x + w.w);
    const ny = aiClamp(y, w.y, w.y + w.h);
    const dx = x - nx;
    const dy = y - ny;
    if (dx * dx + dy * dy < r2) return true;
  }
  return false;
}

function aiSegBlocked(x1, y1, x2, y2, walls, pad) {
  for (let i = 0; i < walls.length; i++) {
    if (aiSegIntersectsRect(x1, y1, x2, y2, walls[i], pad)) return true;
  }
  return false;
}

function aiSegClear(x1, y1, x2, y2, walls, pad) {
  return !aiSegBlocked(x1, y1, x2, y2, walls, pad);
}

function aiSegIntersectsRect(x1, y1, x2, y2, r, pad) {
  const minX = r.x - pad;
  const maxX = r.x + r.w + pad;
  const minY = r.y - pad;
  const maxY = r.y + r.h + pad;
  const dx = x2 - x1;
  const dy = y2 - y1;
  let t0 = 0;
  let t1 = 1;

  if (Math.abs(dx) < 1e-9) {
    if (x1 < minX || x1 > maxX) return false;
  } else {
    let a = (minX - x1) / dx;
    let b = (maxX - x1) / dx;
    if (a > b) {
      const tmp = a;
      a = b;
      b = tmp;
    }
    if (a > t0) t0 = a;
    if (b < t1) t1 = b;
    if (t0 > t1) return false;
  }

  if (Math.abs(dy) < 1e-9) {
    if (y1 < minY || y1 > maxY) return false;
  } else {
    let a = (minY - y1) / dy;
    let b = (maxY - y1) / dy;
    if (a > b) {
      const tmp = a;
      a = b;
      b = tmp;
    }
    if (a > t0) t0 = a;
    if (b < t1) t1 = b;
    if (t0 > t1) return false;
  }

  return true;
}

function aiResolveCircleRect(s, r, radius, restitution) {
  const nx0 = aiClamp(s.x, r.x, r.x + r.w);
  const ny0 = aiClamp(s.y, r.y, r.y + r.h);
  let dx = s.x - nx0;
  let dy = s.y - ny0;
  let d2 = dx * dx + dy * dy;
  if (d2 >= radius * radius) return;

  let nx;
  let ny;
  let pen;
  if (d2 > 1e-9) {
    const d = Math.sqrt(d2);
    nx = dx / d;
    ny = dy / d;
    pen = radius - d;
  } else {
    const left = s.x - r.x;
    const right = r.x + r.w - s.x;
    const top = s.y - r.y;
    const bottom = r.y + r.h - s.y;
    const m = Math.min(left, right, top, bottom);
    if (m === left) {
      nx = -1;
      ny = 0;
    } else if (m === right) {
      nx = 1;
      ny = 0;
    } else if (m === top) {
      nx = 0;
      ny = -1;
    } else {
      nx = 0;
      ny = 1;
    }
    pen = m + radius;
  }

  s.x += nx * pen;
  s.y += ny * pen;
  const dot = s.vx * nx + s.vy * ny;
  if (dot < 0) {
    s.vx -= (1 + restitution) * dot * nx;
    s.vy -= (1 + restitution) * dot * ny;
  }
}

function aiRayHitRect(x, y, dx, dy, r, pad) {
  const minX = r.x - pad;
  const maxX = r.x + r.w + pad;
  const minY = r.y - pad;
  const maxY = r.y + r.h + pad;
  let tEnter = 0;
  let tExit = 1;
  let nx = 0;
  let ny = 0;

  if (Math.abs(dx) < 1e-9) {
    if (x < minX || x > maxX) return null;
  } else {
    let enter;
    let exit;
    let en;
    if (dx > 0) {
      enter = (minX - x) / dx;
      exit = (maxX - x) / dx;
      en = -1;
    } else {
      enter = (maxX - x) / dx;
      exit = (minX - x) / dx;
      en = 1;
    }
    if (enter > tEnter) {
      tEnter = enter;
      nx = en;
      ny = 0;
    }
    if (exit < tExit) tExit = exit;
    if (tEnter > tExit) return null;
  }

  if (Math.abs(dy) < 1e-9) {
    if (y < minY || y > maxY) return null;
  } else {
    let enter;
    let exit;
    let en;
    if (dy > 0) {
      enter = (minY - y) / dy;
      exit = (maxY - y) / dy;
      en = -1;
    } else {
      enter = (maxY - y) / dy;
      exit = (minY - y) / dy;
      en = 1;
    }
    if (enter > tEnter) {
      tEnter = enter;
      nx = 0;
      ny = en;
    }
    if (exit < tExit) tExit = exit;
    if (tEnter > tExit) return null;
  }

  if (tEnter < 0 || tEnter > 1) return null;
  return { t: tEnter, nx: nx, ny: ny };
}

function aiEarliestBulletHit(x, y, dx, dy, walls, pad) {
  let best = null;
  for (let i = 0; i < walls.length; i++) {
    const h = aiRayHitRect(x, y, dx, dy, walls[i], pad);
    if (h && (!best || h.t < best.t)) best = h;
  }
  return best;
}

function aiTraceBullet(x, y, vx, vy, frames, walls, radius) {
  const samples = [];
  samples.push({ x: x, y: y });
  let cx = x;
  let cy = y;
  let cvx = vx;
  let cvy = vy;

  for (let f = 1; f <= frames; f++) {
    for (let sub = 0; sub < 3; sub++) {
      let rem = 1 / 3;
      let guard = 0;
      while (rem > 1e-6 && guard++ < 4) {
        const dx = cvx * rem;
        const dy = cvy * rem;
        const hit = aiEarliestBulletHit(cx, cy, dx, dy, walls, radius);
        if (!hit) {
          cx += dx;
          cy += dy;
          rem = 0;
        } else {
          const used = rem * hit.t;
          cx += dx * hit.t;
          cy += dy * hit.t;
          rem -= used;
          const dot = cvx * hit.nx + cvy * hit.ny;
          if (dot < 0) {
            cvx -= 2 * dot * hit.nx;
            cvy -= 2 * dot * hit.ny;
          }
          cx += hit.nx * 0.05;
          cy += hit.ny * 0.05;
        }
      }
    }
    samples.push({ x: cx, y: cy });
  }
  return samples;
}
