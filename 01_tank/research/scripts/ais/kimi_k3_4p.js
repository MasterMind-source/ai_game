const TAU = Math.PI * 2;
let mem = { round: -1 };

function normAng(a) {
  while (a > Math.PI) a -= TAU;
  while (a < -Math.PI) a += TAU;
  return a;
}

function angDelta(a, b) {
  return normAng(a - b);
}

function circleHitsWall(x, y, r, walls) {
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    const cx = x < w.x ? w.x : (x > w.x + w.w ? w.x + w.w : x);
    const cy = y < w.y ? w.y : (y > w.y + w.h ? w.y + w.h : y);
    const dx = x - cx;
    const dy = y - cy;
    if (dx * dx + dy * dy < r * r - 1e-9) return true;
  }
  return false;
}

function segmentClear(x1, y1, x2, y2, r, walls) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const len = Math.hypot(dx, dy);
  const steps = Math.max(1, Math.ceil(len / 3));
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    if (circleHitsWall(x1 + dx * t, y1 + dy * t, r, walls)) return false;
  }
  return true;
}

function resolveCircleWalls(x, y, vx, vy, r, walls) {
  let collided = false;
  for (let iter = 0; iter < 2; iter++) {
    let any = false;
    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      const cx = x < w.x ? w.x : (x > w.x + w.w ? w.x + w.w : x);
      const cy = y < w.y ? w.y : (y > w.y + w.h ? w.y + w.h : y);
      let dx = x - cx;
      let dy = y - cy;
      const d2 = dx * dx + dy * dy;
      if (d2 < r * r) {
        let nx, ny, pen;
        if (d2 > 1e-9) {
          const d = Math.sqrt(d2);
          nx = dx / d;
          ny = dy / d;
          pen = r - d;
        } else {
          const dl = x - w.x;
          const dr = w.x + w.w - x;
          const dt = y - w.y;
          const db = w.y + w.h - y;
          let m = dl;
          nx = -1; ny = 0; pen = r + dl;
          if (dr < m) { m = dr; nx = 1; ny = 0; pen = r + dr; }
          if (dt < m) { m = dt; nx = 0; ny = -1; pen = r + dt; }
          if (db < m) { m = db; nx = 0; ny = 1; pen = r + db; }
        }
        x += nx * (pen + 0.01);
        y += ny * (pen + 0.01);
        const vn = vx * nx + vy * ny;
        if (vn < 0) {
          vx -= 1.2 * vn * nx;
          vy -= 1.2 * vn * ny;
        }
        any = true;
        collided = true;
      }
    }
    if (!any) break;
  }
  return { x, y, vx, vy, collided };
}

function bounceBullet(x, y, vx, vy, walls) {
  const r = 2.5;
  for (let iter = 0; iter < 2; iter++) {
    let any = false;
    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      const cx = x < w.x ? w.x : (x > w.x + w.w ? w.x + w.w : x);
      const cy = y < w.y ? w.y : (y > w.y + w.h ? w.y + w.h : y);
      let dx = x - cx;
      let dy = y - cy;
      const d2 = dx * dx + dy * dy;
      if (d2 < r * r) {
        let nx, ny, pen;
        if (d2 > 1e-9) {
          const d = Math.sqrt(d2);
          nx = dx / d;
          ny = dy / d;
          pen = r - d;
        } else {
          const dl = x - w.x;
          const dr = w.x + w.w - x;
          const dt = y - w.y;
          const db = w.y + w.h - y;
          let m = dl;
          nx = -1; ny = 0; pen = r + dl;
          if (dr < m) { m = dr; nx = 1; ny = 0; pen = r + dr; }
          if (dt < m) { m = dt; nx = 0; ny = -1; pen = r + dt; }
          if (db < m) { m = db; nx = 0; ny = 1; pen = r + db; }
        }
        x += nx * (pen + 0.01);
        y += ny * (pen + 0.01);
        const vn = vx * nx + vy * ny;
        if (vn < 0) {
          vx -= 2 * vn * nx;
          vy -= 2 * vn * ny;
        }
        any = true;
      }
    }
    if (!any) break;
  }
  return { x, y, vx, vy };
}

function buildGraph(arena, env, walls) {
  const cell = env.cell;
  const gw = Math.max(1, Math.floor(arena.width / cell));
  const gh = Math.max(1, Math.floor(arena.height / cell));
  const nodes = [];
  for (let r = 0; r < gh; r++) {
    for (let c = 0; c < gw; c++) {
      const x = (c + 0.5) * cell;
      const y = (r + 0.5) * cell;
      nodes.push({
        x, y, c, r,
        blocked: circleHitsWall(x, y, env.tankR + 1, walls)
      });
    }
  }
  const edges = Array.from({ length: nodes.length }, () => []);
  const dirs = [[1, 0], [0, 1]];
  for (let r = 0; r < gh; r++) {
    for (let c = 0; c < gw; c++) {
      const i = r * gw + c;
      if (nodes[i].blocked) continue;
      for (let k = 0; k < dirs.length; k++) {
        const nc = c + dirs[k][0];
        const nr = r + dirs[k][1];
        if (nc < 0 || nc >= gw || nr < 0 || nr >= gh) continue;
        const j = nr * gw + nc;
        if (nodes[j].blocked) continue;
        if (segmentClear(nodes[i].x, nodes[i].y, nodes[j].x, nodes[j].y, env.tankR + 2, walls)) {
          edges[i].push(j);
          edges[j].push(i);
        }
      }
    }
  }
  return { gw, gh, cell, nodes, edges };
}

function nearestNodeIndex(px, py, graph, walls, radius) {
  let best = -1;
  let bestD = 1e18;
  let clear = -1;
  let clearD = 1e18;
  for (let i = 0; i < graph.nodes.length; i++) {
    const nd = graph.nodes[i];
    if (nd.blocked) continue;
    const dx = px - nd.x;
    const dy = py - nd.y;
    const d2 = dx * dx + dy * dy;
    if (d2 < bestD) {
      bestD = d2;
      best = i;
    }
    if (d2 < clearD && segmentClear(px, py, nd.x, nd.y, radius, walls)) {
      clearD = d2;
      clear = i;
    }
  }
  return clear >= 0 ? clear : best;
}

function findPath(from, to, graph, walls, env) {
  if (!to) return [];
  const s = nearestNodeIndex(from.x, from.y, graph, walls, env.tankR - 0.5);
  const g = nearestNodeIndex(to.x, to.y, graph, walls, env.tankR - 0.5);
  if (s < 0 || g < 0) return [];

  const n = graph.nodes.length;
  const prev = new Int16Array(n);
  prev.fill(-1);
  const q = [s];
  prev[s] = s;

  for (let qi = 0; qi < q.length; qi++) {
    const u = q[qi];
    if (u === g) break;
    const es = graph.edges[u];
    for (let k = 0; k < es.length; k++) {
      const v = es[k];
      if (prev[v] === -1) {
        prev[v] = u;
        q.push(v);
      }
    }
  }

  if (prev[g] === -1) return [];

  const route = [];
  let u = g;
  while (u !== s) {
    route.push(graph.nodes[u]);
    u = prev[u];
    if (u < 0) break;
  }
  route.push(graph.nodes[s]);
  route.reverse();

  const pts = [];
  let cx = from.x;
  let cy = from.y;
  let i = 0;
  while (i < route.length) {
    let j = route.length - 1;
    while (j > i && !segmentClear(cx, cy, route[j].x, route[j].y, env.tankR + 1, walls)) j--;
    pts.push({ x: route[j].x, y: route[j].y });
    cx = route[j].x;
    cy = route[j].y;
    i = j + 1;
  }

  if (pts.length && segmentClear(pts[pts.length - 1].x, pts[pts.length - 1].y, to.x, to.y, env.tankR + 1, walls)) {
    pts.push({ x: to.x, y: to.y });
  }
  return pts;
}

function predictBullet(b, frames, walls) {
  let x = b.x;
  let y = b.y;
  let vx = b.vx;
  let vy = b.vy;
  const arr = [{ x, y }];
  for (let f = 0; f < frames; f++) {
    for (let s = 0; s < 3; s++) {
      x += vx / 3;
      y += vy / 3;
      const r = bounceBullet(x, y, vx, vy, walls);
      x = r.x; y = r.y; vx = r.vx; vy = r.vy;
    }
    arr.push({ x, y });
  }
  return arr;
}

function simulateTank(you, act, frames, walls, env) {
  let x = you.x;
  let y = you.y;
  let angle = you.angle;
  let vx = you.vx || 0;
  let vy = you.vy || 0;
  let collisions = 0;
  let collisions4 = 0;
  const states = [{ x, y, angle, vx, vy }];

  for (let f = 1; f <= frames; f++) {
    if (act.left) angle -= env.turn;
    if (act.right) angle += env.turn;
    angle = normAng(angle);

    let ax = 0;
    let ay = 0;
    if (act.up) {
      ax += Math.cos(angle) * env.acc;
      ay += Math.sin(angle) * env.acc;
    }
    if (act.down) {
      ax -= Math.cos(angle) * env.acc;
      ay -= Math.sin(angle) * env.acc;
    }

    vx = (vx + ax) * env.fric;
    vy = (vy + ay) * env.fric;
    const sp = Math.hypot(vx, vy);
    if (sp > env.vmax) {
      vx *= env.vmax / sp;
      vy *= env.vmax / sp;
    }

    x += vx;
    y += vy;
    const res = resolveCircleWalls(x, y, vx, vy, env.tankR, walls);
    x = res.x; y = res.y; vx = res.vx; vy = res.vy;
    if (res.collided) {
      collisions++;
      if (f <= 4) collisions4++;
    }
    states.push({ x, y, angle, vx, vy });
  }

  return { states, collisions, collisions4 };
}

function simulateShot(you, angle, enemies, walls, env, maxFrames) {
  const dirx = Math.cos(angle);
  const diry = Math.sin(angle);

  let sx = you.x;
  let sy = you.y;
  let spawned = false;
  for (let d = env.tankR; d <= env.tankR + 5; d += 1) {
    const px = you.x + dirx * d;
    const py = you.y + diry * d;
    if (!circleHitsWall(px, py, 2.6, walls)) {
      sx = px;
      sy = py;
      spawned = true;
      break;
    }
  }
  if (!spawned) {
    return {
      invalid: true, angle, hit: false, targetId: null,
      hitFrame: 0, hitDist: 0, minDist: 1e9, minFrame: 0, selfHitFrame: 0
    };
  }

  let x = sx;
  let y = sy;
  let vx = dirx * env.bspd + (you.vx || 0) * 0.35;
  let vy = diry * env.bspd + (you.vy || 0) * 0.35;

  let minDist = 1e9;
  let minFrame = 0;
  let hit = null;
  let selfHitFrame = 0;

  for (let f = 0; f < maxFrames && !hit && !selfHitFrame; f++) {
    for (let s = 0; s < 3; s++) {
      x += vx / 3;
      y += vy / 3;
      const br = bounceBullet(x, y, vx, vy, walls);
      x = br.x; y = br.y; vx = br.vx; vy = br.vy;

      const t = f + (s + 1) / 3;

      for (let ei = 0; ei < enemies.length; ei++) {
        const e = enemies[ei];
        const ex = e.x + e.vx * t;
        const ey = e.y + e.vy * t;
        const dx = x - ex;
        const dy = y - ey;
        const d2 = dx * dx + dy * dy;
        if (d2 < 144) {
          hit = { id: e.id, frame: t, dist: Math.sqrt(d2) };
          break;
        }
        if (d2 < minDist * minDist) {
          minDist = Math.sqrt(d2);
          minFrame = t;
        }
      }
      if (hit) break;

      if (t > env.selfSafe) {
        const px = you.x + (you.vx || 0) * t * 0.8;
        const py = you.y + (you.vy || 0) * t * 0.8;
        const dx = x - px;
        const dy = y - py;
        if (dx * dx + dy * dy < 144) {
          selfHitFrame = t;
          break;
        }
      }
    }

    if (x < -80 || x > 820 || y < -80 || y > 560) break;
  }

  return {
    invalid: false,
    angle,
    hit: !!hit,
    targetId: hit ? hit.id : null,
    hitFrame: hit ? hit.frame : 0,
    hitDist: hit ? hit.dist : 0,
    minDist,
    minFrame,
    selfHitFrame
  };
}

function computeFireSolution(you, enemies, walls, env, targetId) {
  if (!enemies.length) return null;

  const cands = [];
  for (let i = 0; i < 40; i++) cands.push(i * TAU / 40);

  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    let t = Math.hypot(e.x - you.x, e.y - you.y) / env.bspd;
    let px = e.x + e.vx * t;
    let py = e.y + e.vy * t;
    for (let k = 0; k < 3; k++) {
      t = Math.hypot(px - you.x, py - you.y) / env.bspd;
      px = e.x + e.vx * t;
      py = e.y + e.vy * t;
    }
    const base = Math.atan2(py - you.y, px - you.x);
    cands.push(base, base + 0.05, base - 0.05, base + 0.10, base - 0.10);
  }

  cands.push(you.angle, you.angle + 0.08, you.angle - 0.08);

  let best = null;
  let bestScore = -1e18;

  function test(a) {
    const res = simulateShot(you, a, enemies, walls, env, 140);
    if (res.invalid) return;
    let sc;
    if (res.hit) {
      sc = 1200 - res.hitFrame * 2.8 - res.hitDist * 2;
      if (res.targetId === targetId) sc += 60;
    } else {
      sc = 350 - res.minDist * 6.5 - res.minFrame * 0.8;
      if (res.minDist > 25) sc -= (res.minDist - 25) * 5;
    }
    if (res.selfHitFrame) {
      sc -= 500 + Math.max(0, 140 - res.selfHitFrame) * 5;
    }
    sc -= Math.abs(angDelta(a, you.angle)) * 10;
    if (sc > bestScore) {
      bestScore = sc;
      best = res;
    }
  }

  for (let i = 0; i < cands.length; i++) test(cands[i]);

  if (best) {
    const bAngle = best.angle;
    for (let k = -6; k <= 6; k++) {
      test(normAng(bAngle + k * 0.02));
    }
  }

  return best;
}

function chooseEscapeAngle(you, enemies, walls, env) {
  let best = you.angle;
  let bestScore = -1e18;

  for (let i = 0; i < 24; i++) {
    const a = i * TAU / 24;
    const ca = Math.cos(a);
    const sa = Math.sin(a);
    let clear = 0;
    for (let d = 8; d <= 120; d += 6) {
      if (circleHitsWall(you.x + ca * d, you.y + sa * d, env.tankR, walls)) break;
      clear = d;
    }
    let sc = clear;
    for (let ei = 0; ei < enemies.length; ei++) {
      const e = enemies[ei];
      const ed = Math.hypot(e.x - you.x, e.y - you.y);
      if (ed < 240) {
        const ea = Math.atan2(e.y - you.y, e.x - you.x);
        if (Math.abs(angDelta(a, ea)) < 0.5) sc -= 35;
      }
    }
    sc -= Math.abs(angDelta(a, you.angle)) * 10;
    if (sc > bestScore) {
      bestScore = sc;
      best = a;
    }
  }
  return best;
}

function sameAction(a, b) {
  return !!a && !!b &&
    a.up === b.up &&
    a.down === b.down &&
    a.left === b.left &&
    a.right === b.right;
}

function ai(state) {
  const you = state.you;
  const env = state.env;
  const walls = state.arena.walls;

  if (!you || !you.alive) {
    return { up: false, down: false, left: false, right: false, fire: false };
  }

  if (mem.round !== state.round) {
    mem = {
      round: state.round,
      enemyHist: {},
      path: [],
      pathIdx: 0,
      pathFrame: -999,
      pathTargetId: null,
      targetId: null,
      targetCell: -1,
      nextFireFrame: 0,
      lastBulletCount: you.bullets,
      lastAction: { up: false, down: false, left: false, right: false },
      progressFrame: state.frame,
      progressX: you.x,
      progressY: you.y,
      escapeUntil: 0,
      escapeAngle: you.angle,
      graph: buildGraph(state.arena, env, walls)
    };
  }
  if (!mem.graph) {
    mem.graph = buildGraph(state.arena, env, walls);
  }

  const enemies = [];
  const newHist = {};

  for (let i = 0; i < state.tanks.length; i++) {
    const t = state.tanks[i];
    if (!t || t.isYou || !t.alive) continue;

    const prev = mem.enemyHist[t.id];
    let vx = 0;
    let vy = 0;
    if (prev) {
      const dt = state.frame - prev.f;
      if (dt > 0 && dt <= 20) {
        let nvx = (t.x - prev.x) / dt;
        let nvy = (t.y - prev.y) / dt;
        if (typeof prev.vx === 'number' && typeof prev.vy === 'number') {
          nvx = prev.vx * 0.35 + nvx * 0.65;
          nvy = prev.vy * 0.35 + nvy * 0.65;
        }
        vx = nvx;
        vy = nvy;
      }
    }

    const sp = Math.hypot(vx, vy);
    if (sp > env.vmax && sp > 1e-9) {
      vx *= env.vmax / sp;
      vy *= env.vmax / sp;
    }

    enemies.push({
      id: t.id,
      x: t.x,
      y: t.y,
      angle: t.angle,
      alive: true,
      vx,
      vy
    });
  }

  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    newHist[e.id] = { x: e.x, y: e.y, f: state.frame, vx: e.vx, vy: e.vy };
  }
  mem.enemyHist = newHist;

  let target = null;
  let bestTargetScore = 1e18;

  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    const d = Math.hypot(e.x - you.x, e.y - you.y);
    let sc = d;

    if (segmentClear(e.x, e.y, you.x, you.y, 6, walls)) {
      const ea = Math.atan2(you.y - e.y, you.x - e.x);
      if (Math.abs(angDelta(e.angle, ea)) < 0.35) sc -= 60;
    }
    if (e.id === mem.targetId) sc -= 120;

    if (sc < bestTargetScore) {
      bestTargetScore = sc;
      target = e;
    }
  }

  if (target) mem.targetId = target.id;

  const sol = computeFireSolution(you, enemies, walls, env, mem.targetId);
  const targetDist = target ? Math.hypot(target.x - you.x, target.y - you.y) : 9999;
  const direct = target
    ? segmentClear(you.x, you.y, target.x, target.y, env.tankR, walls)
    : false;

  const hasAim = !!(sol && !sol.invalid &&
    ((sol.hit && sol.hitFrame < 140) || (sol.minDist < 17)));

  if (state.frame >= mem.escapeUntil) {
    if (state.frame - mem.progressFrame >= 60) {
      const moved = Math.hypot(you.x - mem.progressX, you.y - mem.progressY);
      const aimHold = hasAim && targetDist < 280;
      if (moved < 12 && !aimHold) {
        mem.escapeUntil = state.frame + 30;
        mem.escapeAngle = chooseEscapeAngle(you, enemies, walls, env);
        mem.path = [];
        mem.pathIdx = 0;
        mem.pathFrame = state.frame;
      }
      mem.progressFrame = state.frame;
      mem.progressX = you.x;
      mem.progressY = you.y;
    }
  }

  let targetCell = -1;
  if (target) {
    let tc = Math.floor(target.x / env.cell);
    let tr = Math.floor(target.y / env.cell);
    if (tc < 0) tc = 0;
    if (tc >= mem.graph.gw) tc = mem.graph.gw - 1;
    if (tr < 0) tr = 0;
    if (tr >= mem.graph.gh) tr = mem.graph.gh - 1;
    targetCell = tr * mem.graph.gw + tc;
  }

  const needPath = !!target && (
    !mem.path.length ||
    state.frame - mem.pathFrame > 16 ||
    targetCell !== mem.targetCell ||
    target.id !== mem.pathTargetId
  );

  if (needPath) {
    mem.path = findPath(you, target, mem.graph, walls, env);
    mem.pathIdx = 0;
    mem.pathFrame = state.frame;
    mem.targetCell = targetCell;
    mem.pathTargetId = target.id;
  }

  while (
    mem.path.length &&
    mem.pathIdx < mem.path.length - 1 &&
    Math.hypot(you.x - mem.path[mem.pathIdx].x, you.y - mem.path[mem.pathIdx].y) < 18
  ) {
    mem.pathIdx++;
  }

  if (
    mem.path.length &&
    Math.hypot(you.x - mem.path[mem.path.length - 1].x, you.y - mem.path[mem.path.length - 1].y) < 12
  ) {
    mem.path = [];
    mem.pathIdx = 0;
  }

  const escaping = state.frame < mem.escapeUntil;
  const wp = mem.path.length
    ? mem.path[Math.min(mem.pathIdx, mem.path.length - 1)]
    : target;

  let pathAngle = you.angle;
  if (wp) pathAngle = Math.atan2(wp.y - you.y, wp.x - you.x);

  let aimAngle = null;
  let aimW = 0;
  let pathW = 45;

  if (escaping) {
    aimAngle = mem.escapeAngle;
    aimW = 80;
    pathW = 8;
  } else if (hasAim) {
    aimAngle = sol.angle;
    if (direct) {
      aimW = 60;
      pathW = 14;
    } else {
      aimW = 40;
      pathW = 35;
    }
  } else if (!target && !mem.path.length) {
    pathW = 0;
  }

  const bulletTracks = [];
  for (let i = 0; i < state.bullets.length; i++) {
    const b = state.bullets[i];
    const d = Math.hypot(b.x - you.x, b.y - you.y);
    if (d > 180) continue;
    bulletTracks.push({
      arr: predictBullet(b, 12, walls),
      weight: b.owner === you.id ? 0.15 : 1.0
    });
  }

  const actions = [
    { up: false, down: false, left: false, right: false },
    { up: true, down: false, left: false, right: false },
    { up: false, down: true, left: false, right: false },
    { up: true, down: false, left: true, right: false },
    { up: true, down: false, left: false, right: true },
    { up: false, down: true, left: true, right: false },
    { up: false, down: true, left: false, right: true },
    { up: false, down: false, left: true, right: false },
    { up: false, down: false, left: false, right: true }
  ];

  let bestAction = actions[0];
  let bestActionScore = -1e18;

  for (let ai2 = 0; ai2 < actions.length; ai2++) {
    const act = actions[ai2];
    const sim = simulateTank(you, act, 12, walls, env);
    const s4 = sim.states[Math.min(4, sim.states.length - 1)];

    let sc = 0;

    if (aimAngle !== null) {
      sc -= Math.abs(angDelta(s4.angle, aimAngle)) * aimW;
    }
    sc -= Math.abs(angDelta(s4.angle, pathAngle)) * pathW;

    if (escaping) {
      sc += Math.hypot(s4.x - you.x, s4.y - you.y) * 1.0;
      sc -= Math.abs(angDelta(s4.angle, mem.escapeAngle)) * 80;
    } else if (hasAim && direct && target) {
      const dcur = Math.hypot(you.x - target.x, you.y - target.y);
      const dfin = Math.hypot(s4.x - target.x, s4.y - target.y);
      const pref = 170;
      sc -= Math.abs(dfin - pref) * 0.45;
      if (dcur > pref) sc += (dcur - dfin) * 0.8;
      else sc += (dfin - dcur) * 0.8;
      if (dfin < 65) sc -= (65 - dfin) * 3;
    } else if (target) {
      if (wp) {
        const curWp = Math.hypot(you.x - wp.x, you.y - wp.y);
        const finWp = Math.hypot(s4.x - wp.x, s4.y - wp.y);
        sc += (curWp - finWp) * 1.1;
      }
      const dfin = Math.hypot(s4.x - target.x, s4.y - target.y);
      if (dfin < 55) sc -= (55 - dfin) * 2.0;
    } else {
      sc += Math.hypot(s4.x - you.x, s4.y - you.y) * 0.03;
    }

    sc -= sim.collisions4 * 250;
    if (circleHitsWall(s4.x, s4.y, env.tankR - 0.5, walls)) sc -= 800;

    for (let bi = 0; bi < bulletTracks.length; bi++) {
      const tr = bulletTracks[bi];
      const arr = tr.arr;
      const lim = Math.min(sim.states.length, arr.length);
      for (let fi = 1; fi < lim && fi <= 12; fi++) {
        const p = sim.states[fi];
        const bp = arr[fi];
        const dx = p.x - bp.x;
        const dy = p.y - bp.y;
        const d2 = dx * dx + dy * dy;
        if (d2 < 225) {
          const d = Math.sqrt(d2);
          sc -= (15 - d) * 35 * tr.weight;
          sc -= (12 - fi) * 8 * tr.weight;
        }
      }
    }

    if (target) {
      for (let ei = 0; ei < enemies.length; ei++) {
        const e = enemies[ei];
        const df = Math.hypot(s4.x - e.x, s4.y - e.y);
        if (df < 55) sc -= (55 - df) * 1.5;

        if (df < 360 && segmentClear(e.x, e.y, s4.x, s4.y, 4, walls)) {
          const ea = Math.atan2(s4.y - e.y, s4.x - e.x);
          const diff = Math.abs(angDelta(e.angle, ea));
          if (diff < 0.30) {
            sc -= (0.30 - diff) * 90 * (1 - df / 420);
          }
        }
      }
    }

    if (sameAction(act, mem.lastAction)) sc += 3;
    else sc -= 1;

    if (!act.up && !act.down) sc -= 1;

    if (sc > bestActionScore) {
      bestActionScore = sc;
      bestAction = act;
    }
  }

  let fired = false;

  if (
    !escaping &&
    sol &&
    !sol.invalid &&
    sol.hit &&
    sol.hitFrame < 130 &&
    you.bullets < env.bmax &&
    state.frame >= mem.nextFireFrame
  ) {
    const diffAim = Math.abs(angDelta(you.angle, sol.angle));
    let tol = sol.hitFrame < 30 ? 0.18 : 0.12;
    if (targetDist < 150) tol = Math.max(tol, 0.16);

    if (diffAim <= tol) {
      fired = true;
      mem.nextFireFrame = state.frame + env.fcool;
    }
  }

  const out = {
    up: !!bestAction.up,
    down: !!bestAction.down,
    left: !!bestAction.left,
    right: !!bestAction.right,
    fire: fired
  };

  if (fired) {
    out.left = false;
    out.right = false;
  }

  mem.lastAction = { up: out.up, down: out.down, left: out.left, right: out.right };
  mem.lastBulletCount = you.bullets;

  return out;
}
