var _ttG = globalThis;
var _ttM = _ttG.__TT_AI_MEM_V1 || (_ttG.__TT_AI_MEM_V1 = {
  round: -1,
  lastFrame: -1,
  graph: null,
  enemyVel: {},
  targetId: null,
  path: [],
  pathFrame: -999,
  pathStart: -1,
  pathGoal: -1,
  forcePath: false,
  shotCache: { frame: -999, sig: "", plan: null, targetId: null },
  ownShots: [],
  lastFire: -999,
  lastAct: "",
  lastTurn: "",
  stuckRef: null,
  stuckSeq: 0,
  orbitSign: 1
});

var _ttEmptyAction = {};
var _ttBulletR = 2.5;

function _ttClamp(v, a, b) { return v < a ? a : (v > b ? b : v); }
function _ttDist(ax, ay, bx, by) { var dx = ax - bx, dy = ay - by; return Math.sqrt(dx * dx + dy * dy); }
function _ttDist2(ax, ay, bx, by) { var dx = ax - bx, dy = ay - by; return dx * dx + dy * dy; }

function _ttAngleNorm(a) {
  var t = Math.PI * 2;
  a %= t;
  if (a > Math.PI) a -= t;
  else if (a < -Math.PI) a += t;
  return a;
}

function _ttAngDiff(a, b) { return _ttAngleNorm(a - b); }

function _ttPointSegDistSq(px, py, x1, y1, x2, y2) {
  var dx = x2 - x1, dy = y2 - y1;
  var l2 = dx * dx + dy * dy;
  if (l2 < 1e-12) return _ttDist2(px, py, x1, y1);
  var t = _ttClamp(((px - x1) * dx + (py - y1) * dy) / l2, 0, 1);
  var qx = x1 + dx * t, qy = y1 + dy * t;
  return _ttDist2(px, py, qx, qy);
}

function _ttSegRectHit(x1, y1, x2, y2, w, r) {
  var minX = w.x - r, maxX = w.x + w.w + r;
  var minY = w.y - r, maxY = w.y + w.h + r;
  if (x1 >= minX && x1 <= maxX && y1 >= minY && y1 <= maxY) return true;
  if (x2 >= minX && x2 <= maxX && y2 >= minY && y2 <= maxY) return true;
  var dx = x2 - x1, dy = y2 - y1;
  var t0 = 0, t1 = 1, ta, tb, tmp;
  if (Math.abs(dx) < 1e-12) {
    if (x1 < minX || x1 > maxX) return false;
  } else {
    ta = (minX - x1) / dx;
    tb = (maxX - x1) / dx;
    if (ta > tb) { tmp = ta; ta = tb; tb = tmp; }
    if (ta > t0) t0 = ta;
    if (tb < t1) t1 = tb;
    if (t0 > t1) return false;
  }
  if (Math.abs(dy) < 1e-12) {
    if (y1 < minY || y1 > maxY) return false;
  } else {
    ta = (minY - y1) / dy;
    tb = (maxY - y1) / dy;
    if (ta > tb) { tmp = ta; ta = tb; tb = tmp; }
    if (ta > t0) t0 = ta;
    if (tb < t1) t1 = tb;
    if (t0 > t1) return false;
  }
  return t0 <= t1;
}

function _ttLineClear(walls, x1, y1, x2, y2, r) {
  for (var i = 0; i < walls.length; i++) {
    if (_ttSegRectHit(x1, y1, x2, y2, walls[i], r)) return false;
  }
  return true;
}

function _ttPointInWall(x, y, w, r) {
  return x >= w.x - r && x <= w.x + w.w + r && y >= w.y - r && y <= w.y + w.h + r;
}

function _ttWallDistance(x, y, walls) {
  var best = 1e9;
  for (var i = 0; i < walls.length; i++) {
    var w = walls[i];
    var cx = _ttClamp(x, w.x, w.x + w.w);
    var cy = _ttClamp(y, w.y, w.y + w.h);
    var d = _ttDist(x, y, cx, cy);
    if (d < best) best = d;
  }
  return best;
}

function _ttResolveTankWalls(s, walls, r) {
  var collided = false;
  for (var pass = 0; pass < 2; pass++) {
    var any = false;
    for (var i = 0; i < walls.length; i++) {
      var w = walls[i];
      var cx = _ttClamp(s.x, w.x, w.x + w.w);
      var cy = _ttClamp(s.y, w.y, w.y + w.h);
      var dx = s.x - cx, dy = s.y - cy;
      var d2 = dx * dx + dy * dy;
      if (d2 >= r * r) continue;
      any = true;
      collided = true;
      var nx, ny, pen;
      if (d2 > 1e-10) {
        var d = Math.sqrt(d2);
        nx = dx / d;
        ny = dy / d;
        pen = r - d;
      } else {
        var dl = s.x - w.x;
        var dr = w.x + w.w - s.x;
        var dt = s.y - w.y;
        var db = w.y + w.h - s.y;
        var m = Math.min(dl, dr, dt, db);
        if (m === dl) { nx = -1; ny = 0; pen = dl + r; }
        else if (m === dr) { nx = 1; ny = 0; pen = dr + r; }
        else if (m === dt) { nx = 0; ny = -1; pen = dt + r; }
        else { nx = 0; ny = 1; pen = db + r; }
      }
      s.x += nx * pen;
      s.y += ny * pen;
      var vn = s.vx * nx + s.vy * ny;
      if (vn < 0) {
        s.vx -= 1.2 * vn * nx;
        s.vy -= 1.2 * vn * ny;
      }
    }
    if (!any) break;
  }
  return collided;
}

function _ttResolveBulletWalls(b, walls, r) {
  for (var pass = 0; pass < 2; pass++) {
    var any = false;
    for (var i = 0; i < walls.length; i++) {
      var w = walls[i];
      var minX = w.x - r, maxX = w.x + w.w + r;
      var minY = w.y - r, maxY = w.y + w.h + r;
      if (!(b.x > minX && b.x < maxX && b.y > minY && b.y < maxY)) continue;
      any = true;
      var dl = b.x - minX, dr = maxX - b.x;
      var dt = b.y - minY, db = maxY - b.y;
      var m = Math.min(dl, dr, dt, db);
      if (m === dl) {
        b.x = minX;
        if (b.vx > 0) b.vx = -b.vx;
      } else if (m === dr) {
        b.x = maxX;
        if (b.vx < 0) b.vx = -b.vx;
      } else if (m === dt) {
        b.y = minY;
        if (b.vy > 0) b.vy = -b.vy;
      } else {
        b.y = maxY;
        if (b.vy < 0) b.vy = -b.vy;
      }
    }
    if (!any) break;
  }
}

function _ttAdvanceBulletSub(b, walls, r) {
  b.x += b.vx / 3;
  b.y += b.vy / 3;
  _ttResolveBulletWalls(b, walls, r);
}

function _ttTankStep(s, action, env, walls) {
  if (action.left) s.angle -= env.turn;
  if (action.right) s.angle += env.turn;
  s.angle = _ttAngleNorm(s.angle);
  var ca = Math.cos(s.angle), sa = Math.sin(s.angle);
  if (action.up) {
    s.vx += ca * env.acc;
    s.vy += sa * env.acc;
  }
  if (action.down) {
    s.vx -= ca * env.acc;
    s.vy -= sa * env.acc;
  }
  s.vx *= env.fric;
  s.vy *= env.fric;
  var sp2 = s.vx * s.vx + s.vy * s.vy;
  var vmax2 = env.vmax * env.vmax;
  if (sp2 > vmax2) {
    var k = env.vmax / Math.sqrt(sp2);
    s.vx *= k;
    s.vy *= k;
  }
  s.x += s.vx;
  s.y += s.vy;
  return _ttResolveTankWalls(s, walls, env.tankR);
}

function _ttBuildTankPath(state, env, action, horizon) {
  var you = state.you;
  var walls = state.arena.walls;
  var s = {
    x: you.x,
    y: you.y,
    vx: you.vx || 0,
    vy: you.vy || 0,
    angle: you.angle
  };
  var pts = [{ x: s.x, y: s.y }];
  for (var f = 1; f <= horizon; f++) {
    _ttTankStep(s, f <= 4 ? action : _ttEmptyAction, env, walls);
    pts.push({ x: s.x, y: s.y });
  }
  return {
    pts: pts,
    final: { x: s.x, y: s.y, vx: s.vx, vy: s.vy, angle: s.angle }
  };
}

function _ttTankAt(pts, k) {
  if (k <= 0) return pts[0];
  if (k >= pts.length * 3 - 3) return pts[pts.length - 1];
  var f = Math.floor(k / 3);
  var rem = k % 3;
  if (rem === 0 || f >= pts.length - 1) return pts[f];
  var a = rem / 3;
  var p0 = pts[f], p1 = pts[f + 1];
  return { x: p0.x + (p1.x - p0.x) * a, y: p0.y + (p1.y - p0.y) * a };
}

function _ttResetMemory(mem, state) {
  mem.round = state.round;
  mem.lastFrame = state.frame;
  mem.graph = null;
  mem.enemyVel = {};
  mem.targetId = null;
  mem.path = [];
  mem.pathFrame = -999;
  mem.pathStart = -1;
  mem.pathGoal = -1;
  mem.forcePath = false;
  mem.shotCache = { frame: -999, sig: "", plan: null, targetId: null };
  mem.ownShots = [];
  mem.lastFire = -999;
  mem.lastAct = "";
  mem.lastTurn = "";
  mem.stuckRef = { frame: state.frame, x: state.you.x, y: state.you.y };
  mem.stuckSeq = 0;
}

function _ttEnsureGraph(state) {
  var env = state.env, arena = state.arena;
  var g = _ttM.graph;
  if (!g || g.round !== state.round || g.cell !== env.cell || g.width !== arena.width || g.height !== arena.height) {
    g = _ttBuildGraph(state);
    _ttM.graph = g;
  }
  return g;
}

function _ttBuildGraph(state) {
  var env = state.env, arena = state.arena, walls = arena.walls;
  var cell = env.cell;
  var cols = Math.max(1, Math.ceil(arena.width / cell));
  var rows = Math.max(1, Math.ceil(arena.height / cell));
  var n = cols * rows;
  var centers = new Array(n);
  var passable = new Array(n);
  var adj = new Array(n);
  var margin = env.tankR + 2.5;
  var i, x, y, idx, w;

  for (y = 0; y < rows; y++) {
    for (x = 0; x < cols; x++) {
      idx = y * cols + x;
      centers[idx] = {
        x: _ttClamp((x + 0.5) * cell, 1, arena.width - 1),
        y: _ttClamp((y + 0.5) * cell, 1, arena.height - 1)
      };
      passable[idx] = true;
      for (w = 0; w < walls.length; w++) {
        if (_ttPointInWall(centers[idx].x, centers[idx].y, walls[w], env.tankR + 1)) {
          passable[idx] = false;
          break;
        }
      }
      adj[idx] = [];
    }
  }

  for (y = 0; y < rows; y++) {
    for (x = 0; x < cols; x++) {
      idx = y * cols + x;
      if (!passable[idx]) continue;
      if (x + 1 < cols) {
        var r = idx + 1;
        if (passable[r] && _ttLineClear(walls, centers[idx].x, centers[idx].y, centers[r].x, centers[r].y, margin)) {
          adj[idx].push(r);
          adj[r].push(idx);
        }
      }
      if (y + 1 < rows) {
        var d = idx + cols;
        if (passable[d] && _ttLineClear(walls, centers[idx].x, centers[idx].y, centers[d].x, centers[d].y, margin)) {
          adj[idx].push(d);
          adj[d].push(idx);
        }
      }
    }
  }

  return {
    round: state.round,
    width: arena.width,
    height: arena.height,
    cell: cell,
    cols: cols,
    rows: rows,
    centers: centers,
    passable: passable,
    adj: adj
  };
}

function _ttNearestNode(g, x, y) {
  var cx = _ttClamp(Math.floor(x / g.cell), 0, g.cols - 1);
  var cy = _ttClamp(Math.floor(y / g.cell), 0, g.rows - 1);
  var idx = cy * g.cols + cx;
  if (g.passable[idx]) return idx;
  var best = -1, bestD = Infinity;
  for (var i = 0; i < g.centers.length; i++) {
    if (!g.passable[i]) continue;
    var d = _ttDist2(x, y, g.centers[i].x, g.centers[i].y);
    if (d < bestD) { bestD = d; best = i; }
  }
  return best >= 0 ? best : idx;
}

function _ttBFSPath(g, start, goal) {
  if (start < 0 || goal < 0 || start >= g.centers.length || goal >= g.centers.length) return null;
  if (start === goal) return [start];
  var n = g.centers.length;
  var prev = new Int32Array(n);
  prev.fill(-1);
  var q = [start];
  var head = 0;
  prev[start] = start;
  while (head < q.length) {
    var cur = q[head++];
    var list = g.adj[cur];
    for (var i = 0; i < list.length; i++) {
      var nx = list[i];
      if (prev[nx] !== -1) continue;
      prev[nx] = cur;
      if (nx === goal) {
        var path = [goal];
        var p = goal;
        while (p !== start) {
          p = prev[p];
          if (p < 0) return null;
          path.push(p);
        }
        path.reverse();
        return path;
      }
      q.push(nx);
    }
  }
  return null;
}

function _ttUpdateEnemyVelocities(state, env, mem) {
  var alive = {};
  var tanks = state.tanks;
  for (var i = 0; i < tanks.length; i++) {
    var t = tanks[i];
    if (t.isYou || !t.alive) continue;
    alive[t.id] = true;
    var rec = mem.enemyVel[t.id];
    var dt = rec ? state.frame - rec.frame : 0;
    if (!rec || !rec.alive || dt <= 0 || dt > 12 || _ttDist(t.x, t.y, rec.x, rec.y) > 120) {
      mem.enemyVel[t.id] = {
        frame: state.frame,
        x: t.x,
        y: t.y,
        vx: 0,
        vy: 0,
        alive: true
      };
      continue;
    }
    var nvx = (t.x - rec.x) / dt;
    var nvy = (t.y - rec.y) / dt;
    var lim = env.vmax * 1.5;
    nvx = _ttClamp(nvx, -lim, lim);
    nvy = _ttClamp(nvy, -lim, lim);
    rec.vx = rec.vx * 0.45 + nvx * 0.55;
    rec.vy = rec.vy * 0.45 + nvy * 0.55;
    rec.frame = state.frame;
    rec.x = t.x;
    rec.y = t.y;
    rec.alive = true;
  }
  for (var id in mem.enemyVel) {
    if (!alive[id]) delete mem.enemyVel[id];
  }
}

function _ttBuildEnemies(state, mem) {
  var out = [];
  for (var i = 0; i < state.tanks.length; i++) {
    var t = state.tanks[i];
    if (t.isYou || !t.alive) continue;
    var v = mem.enemyVel[t.id] || { vx: 0, vy: 0 };
    out.push({
      id: t.id,
      x: t.x,
      y: t.y,
      angle: t.angle,
      vx: v.vx || 0,
      vy: v.vy || 0
    });
  }
  return out;
}

function _ttChooseTarget(state, env, g, enemies, myCell, mem) {
  if (!enemies.length) return null;
  var walls = state.arena.walls;
  var you = state.you;
  var best = null, bestScore = Infinity;
  for (var i = 0; i < enemies.length; i++) {
    var e = enemies[i];
    var ec = _ttNearestNode(g, e.x, e.y);
    var path = _ttBFSPath(g, myCell, ec);
    var steps = path ? path.length - 1 : 99;
    var eu = _ttDist(you.x, you.y, e.x, e.y);
    var los = _ttLineClear(walls, you.x, you.y, e.x, e.y, _ttBulletR + 0.4);
    var score = eu + steps * 22 - (los ? 70 : 0);
    var toMe = Math.atan2(you.y - e.y, you.x - e.x);
    var aimAtMe = Math.abs(_ttAngDiff(e.angle, toMe));
    if (aimAtMe < 0.35) score -= 18 * (1 - aimAtMe / 0.35);
    if (e.id === mem.targetId) score -= 70;
    if (mem.shotCache && e.id === mem.shotCache.targetId) score -= 18;
    if (score < bestScore) { bestScore = score; best = e; }
  }
  return best;
}

function _ttPredPos(e, t, arena) {
  var r = 3;
  var x = e.x + (e.vx || 0) * t;
  var y = e.y + (e.vy || 0) * t;
  if (x < r) x = r;
  else if (x > arena.width - r) x = arena.width - r;
  if (y < r) y = r;
  else if (y > arena.height - r) y = arena.height - r;
  return { x: x, y: y };
}

function _ttAimAngle(you, target, vel, env) {
  var speed = env.bspd;
  var t = _ttDist(you.x, you.y, target.x, target.y) / speed;
  var px = target.x, py = target.y;
  for (var i = 0; i < 3; i++) {
    px = target.x + (vel ? vel.vx || 0 : 0) * t;
    py = target.y + (vel ? vel.vy || 0 : 0) * t;
    t = _ttDist(you.x, you.y, px, py) / speed;
  }
  return Math.atan2(py - you.y, px - you.x);
}

function _ttSimulateShot(state, env, angle, enemies, targetId, horizon) {
  var you = state.you;
  var arena = state.arena;
  var walls = arena.walls;
  var b = {
    x: you.x,
    y: you.y,
    vx: Math.cos(angle) * env.bspd + (you.vx || 0) * 0.35,
    vy: Math.sin(angle) * env.bspd + (you.vy || 0) * 0.35
  };
  var hitR = env.tankR + 3;
  for (var f = 1; f <= horizon; f++) {
    for (var s = 0; s < 3; s++) {
      var px = b.x, py = b.y;
      _ttAdvanceBulletSub(b, walls, _ttBulletR);
      var t = f - 1 + (s + 1) / 3;
      for (var i = 0; i < enemies.length; i++) {
        var e = enemies[i];
        var p = _ttPredPos(e, t, arena);
        if (_ttPointSegDistSq(p.x, p.y, px, py, b.x, b.y) <= hitR * hitR) {
          var score = 100 - t * 0.16;
          if (e.id === targetId) score += 50;
          else score += 8;
          score += (1 - Math.abs(_ttAngDiff(angle, you.angle)) / Math.PI) * 8;
          if (t < 12) score += 8;
          return { angle: _ttAngleNorm(angle), score: score, age: t, targetId: e.id };
        }
      }
      if (t >= env.selfSafe) {
        if (_ttPointSegDistSq(you.x, you.y, px, py, b.x, b.y) <= hitR * hitR) return null;
      }
    }
  }
  return null;
}

function _ttComputeShotPlan(state, env, enemies, targetId) {
  if (!enemies.length) return null;
  var horizon = _ttClamp(Math.floor(env.blife * 0.23), 100, 160);
  var target = null;
  for (var i = 0; i < enemies.length; i++) {
    if (enemies[i].id === targetId) { target = enemies[i]; break; }
  }
  var angles = [];
  if (target) {
    angles.push(_ttAimAngle(state.you, target, { vx: target.vx, vy: target.vy }, env));
  }
  angles.push(state.you.angle);
  var step = Math.PI * 2 / 32;
  for (var a = 0; a < 32; a++) angles.push(a * step);

  var cands = [];
  function consider(ang) {
    var r = _ttSimulateShot(state, env, ang, enemies, targetId, horizon);
    if (r) cands.push(r);
  }
  for (var j = 0; j < angles.length; j++) consider(angles[j]);

  if (!cands.length) return null;
  cands.sort(function (x, y) { return y.score - x.score; });

  var refined = [];
  var top = Math.min(3, cands.length);
  var offs = [-step * 0.5, -step * 0.25, 0, step * 0.25, step * 0.5];
  for (var k = 0; k < top; k++) {
    for (var q = 0; q < offs.length; q++) considerRefine(cands[k].angle + offs[q]);
  }
  function considerRefine(ang) {
    var r = _ttSimulateShot(state, env, ang, enemies, targetId, horizon);
    if (r) refined.push(r);
  }

  var all = cands.concat(refined);
  all.sort(function (x, y) { return y.score - x.score; });
  return all[0] || null;
}

function _ttUpdateOwnBulletAges(mem, state, env) {
  var you = state.you;
  var walls = state.arena.walls;
  var bullets = state.bullets;
  var ages = new Array(bullets.length);
  for (var i = 0; i < bullets.length; i++) ages[i] = 999;
  var claimed = {};

  for (var bi = 0; bi < bullets.length; bi++) {
    var b = bullets[bi];
    if (b.owner !== you.id) continue;
    var bestJ = -1, bestD = Infinity, bestAge = 999;
    for (var j = 0; j < mem.ownShots.length; j++) {
      if (claimed[j]) continue;
      var sh = mem.ownShots[j];
      var dt = state.frame - sh.frame;
      if (dt < 1 || dt > 60) continue;
      var p = { x: sh.x, y: sh.y, vx: sh.vx, vy: sh.vy };
      for (var f = 0; f < dt; f++) {
        for (var s = 0; s < 3; s++) _ttAdvanceBulletSub(p, walls, _ttBulletR);
      }
      var d = _ttDist(p.x, p.y, b.x, b.y);
      if (d < 20 && d < bestD) { bestD = d; bestJ = j; bestAge = dt; }
    }
    if (bestJ >= 0) { claimed[bestJ] = true; ages[bi] = bestAge; }
  }

  var keep = [];
  for (var k = 0; k < mem.ownShots.length; k++) {
    var age = state.frame - mem.ownShots[k].frame;
    if (age < 520 && !(claimed[k] && age > env.selfSafe + 8)) keep.push(mem.ownShots[k]);
  }
  if (keep.length > 80) keep.splice(0, keep.length - 80);
  mem.ownShots = keep;
  return ages;
}

function _ttAdvanceTrail(tr) {
  for (var i = 0; i < tr.pts.length - 1; i++) {
    // positions are filled at build time
  }
}

function _ttBuildBulletTrails(state, env, enemies, ownAges, mem) {
  var you = state.you;
  var arena = state.arena;
  var walls = arena.walls;
  var horizon = 28;
  var steps = horizon * 3;
  var trails = [];

  for (var i = 0; i < state.bullets.length; i++) {
    var b = state.bullets[i];
    var p = { x: b.x, y: b.y, vx: b.vx, vy: b.vy };
    var pts = [{ x: p.x, y: p.y }];
    for (var k = 0; k < steps; k++) {
      _ttAdvanceBulletSub(p, walls, _ttBulletR);
      pts.push({ x: p.x, y: p.y });
    }
    trails.push({
      pts: pts,
      owner: b.owner,
      age: ownAges[i] !== undefined ? ownAges[i] : 999,
      weight: 1
    });
  }

  for (var e = 0; e < enemies.length; e++) {
    var en = enemies[e];
    var d = _ttDist(you.x, you.y, en.x, en.y);
    if (d > 420) continue;
    if (!_ttLineClear(walls, en.x, en.y, you.x, you.y, _ttBulletR + 0.5)) continue;
    var toMe = Math.atan2(you.y - en.y, you.x - en.x);
    var diff = Math.abs(_ttAngDiff(en.angle, toMe));
    if (diff > 0.45 && d > 140) continue;
    var vp = {
      x: en.x,
      y: en.y,
      vx: Math.cos(en.angle) * env.bspd + en.vx * 0.35,
      vy: Math.sin(en.angle) * env.bspd + en.vy * 0.35
    };
    var pts2 = [{ x: vp.x, y: vp.y }];
    for (var kk = 0; kk < steps; kk++) {
      _ttAdvanceBulletSub(vp, walls, _ttBulletR);
      pts2.push({ x: vp.x, y: vp.y });
    }
    trails.push({
      pts: pts2,
      owner: en.id,
      age: 0,
      weight: diff < 0.22 ? 0.5 : 0.32
    });
  }

  return trails;
}

function _ttDangerForPath(trails, tankPts, env, selfId) {
  var hitR = env.tankR + 3;
  var nearR = hitR + 14;
  var danger = 0;
  for (var ti = 0; ti < trails.length; ti++) {
    var tr = trails[ti];
    var pts = tr.pts;
    var w = tr.weight;
    for (var k = 1; k < pts.length; k++) {
      var t = k / 3;
      if (tr.owner === selfId && tr.age + t < env.selfSafe) continue;
      var p0 = _ttTankAt(tankPts, k - 1);
      var p1 = _ttTankAt(tankPts, k);
      var ax = pts[k - 1].x - p0.x;
      var ay = pts[k - 1].y - p0.y;
      var bx = pts[k].x - p1.x;
      var by = pts[k].y - p1.y;
      var d2 = _ttPointSegDistSq(0, 0, ax, ay, bx, by);
      if (d2 <= hitR * hitR) danger += 4 * w;
      else if (d2 <= nearR * nearR) {
        var d = Math.sqrt(d2);
        danger += (1 - (d - hitR) / (nearR - hitR)) * 0.055 * w;
      }
    }
  }
  return Math.min(8, danger);
}

function _ttUpdateStuck(mem, state) {
  if (!mem.stuckRef) mem.stuckRef = { frame: state.frame, x: state.you.x, y: state.you.y };
  var dt = state.frame - mem.stuckRef.frame;
  if (dt < 60) return;
  var move = _ttDist(state.you.x, state.you.y, mem.stuckRef.x, mem.stuckRef.y);
  if (move < 12) {
    mem.stuckSeq++;
    mem.forcePath = true;
    mem.orbitSign = -mem.orbitSign;
  } else {
    mem.stuckSeq = 0;
  }
  mem.stuckRef = { frame: state.frame, x: state.you.x, y: state.you.y };
}

function _ttPickWaypoint(state, env, g, target, path, mem) {
  var you = state.you;
  var walls = state.arena.walls;
  var wp = null;

  if (path && path.length > 1) {
    for (var i = path.length - 1; i >= 1; i--) {
      var c = g.centers[path[i]];
      if (_ttLineClear(walls, you.x, you.y, c.x, c.y, env.tankR + 1)) {
        wp = { x: c.x, y: c.y };
        break;
      }
    }
    if (!wp) {
      var c2 = g.centers[path[1]];
      wp = { x: c2.x, y: c2.y };
    }
  } else if (target) {
    var d = _ttDist(you.x, you.y, target.x, target.y);
    if (d > 110 && _ttLineClear(walls, you.x, you.y, target.x, target.y, env.tankR + 1)) {
      wp = { x: target.x, y: target.y };
    } else {
      var base = Math.atan2(you.y - target.y, you.x - target.x);
      var ang = base + mem.orbitSign * 1.15;
      var cand = {
        x: target.x + Math.cos(ang) * 120,
        y: target.y + Math.sin(ang) * 120
      };
      cand.x = _ttClamp(cand.x, env.tankR + 4, state.arena.width - env.tankR - 4);
      cand.y = _ttClamp(cand.y, env.tankR + 4, state.arena.height - env.tankR - 4);
      var ok = true;
      for (var w = 0; w < walls.length; w++) {
        if (_ttPointInWall(cand.x, cand.y, walls[w], env.tankR + 2)) { ok = false; break; }
      }
      if (ok && _ttLineClear(walls, you.x, you.y, cand.x, cand.y, env.tankR + 1)) wp = cand;
      else wp = { x: target.x, y: target.y };
    }
  } else {
    var mid = Math.floor(g.rows / 2) * g.cols + Math.floor(g.cols / 2);
    wp = { x: g.centers[mid].x, y: g.centers[mid].y };
  }
  return wp;
}

function _ttActSig(a) {
  return (a.up ? "u" : "") + (a.down ? "d" : "") + (a.left ? "l" : "") + (a.right ? "r" : "");
}

function ai(state) {
  var env = state.env;
  var walls = state.arena.walls;
  var you = state.you;
  var frame = state.frame;

  if (!you || !you.alive) {
    return { up: false, down: false, left: false, right: false, fire: false };
  }

  if (_ttM.round !== state.round || frame < _ttM.lastFrame) _ttResetMemory(_ttM, state);
  _ttM.lastFrame = frame;

  var graph = _ttEnsureGraph(state);
  _ttUpdateEnemyVelocities(state, env, _ttM);
  var enemies = _ttBuildEnemies(state, _ttM);
  _ttUpdateStuck(_ttM, state);

  var myCell = _ttNearestNode(graph, you.x, you.y);
  var target = _ttChooseTarget(state, env, graph, enemies, myCell, _ttM);

  if (target && _ttM.targetId !== target.id) {
    _ttM.forcePath = true;
    _ttM.shotCache.frame = -999;
  }
  _ttM.targetId = target ? target.id : null;

  var shotPlan = null;
  if (target) {
    var sig = "";
    for (var si = 0; si < enemies.length; si++) sig += enemies[si].id + ",";
    sig += "@" + target.id;
    if (!_ttM.shotCache || _ttM.shotCache.frame === undefined || frame - _ttM.shotCache.frame >= 16 || _ttM.shotCache.sig !== sig) {
      shotPlan = _ttComputeShotPlan(state, env, enemies, target.id);
      _ttM.shotCache = { frame: frame, sig: sig, plan: shotPlan, targetId: target.id };
    } else {
      shotPlan = _ttM.shotCache.plan;
    }
  }

  var goalCell;
  if (target) goalCell = _ttNearestNode(graph, target.x, target.y);
  else goalCell = Math.floor(graph.rows / 2) * graph.cols + Math.floor(graph.cols / 2);

  if (_ttM.forcePath || frame - _ttM.pathFrame >= 16 || myCell !== _ttM.pathStart || goalCell !== _ttM.pathGoal || !_ttM.path || !_ttM.path.length) {
    _ttM.path = _ttBFSPath(graph, myCell, goalCell) || [myCell];
    _ttM.pathFrame = frame;
    _ttM.pathStart = myCell;
    _ttM.pathGoal = goalCell;
    _ttM.forcePath = false;
  }

  var waypoint = _ttPickWaypoint(state, env, graph, target, _ttM.path, _ttM);

  var aimAngle = you.angle;
  var directLOS = false;
  var targetDist = Infinity;
  if (target) {
    targetDist = _ttDist(you.x, you.y, target.x, target.y);
    directLOS = _ttLineClear(walls, you.x, you.y, target.x, target.y, _ttBulletR + 0.4);
    var tv = _ttM.enemyVel[target.id] || { vx: 0, vy: 0 };
    var goodShot = shotPlan && shotPlan.score >= 78;
    aimAngle = goodShot ? shotPlan.angle : _ttAimAngle(you, target, tv, env);
  }

  var ownAges = _ttUpdateOwnBulletAges(_ttM, state, env);
  var trails = _ttBuildBulletTrails(state, env, enemies, ownAges, _ttM);

  var actions = [
    { up: true, down: false, left: false, right: false },
    { up: true, down: false, left: true, right: false },
    { up: true, down: false, left: false, right: true },
    { up: false, down: true, left: false, right: false },
    { up: false, down: true, left: true, right: false },
    { up: false, down: true, left: false, right: true },
    { up: false, down: false, left: true, right: false },
    { up: false, down: false, left: false, right: true },
    { up: false, down: false, left: false, right: false }
  ];

  var canFireAmmo = (you.bullets || 0) < env.bmax;
  var canFireCool = frame - _ttM.lastFire >= env.fcool;
  var aimW = target ? (_ttM.shotCache.plan && _ttM.shotCache.plan.score >= 78 ? 12 : (directLOS ? 7 : 4)) : 0.2;
  var wpBefore = waypoint ? _ttDist(you.x, you.y, waypoint.x, waypoint.y) : 0;
  var bestAct = actions[0];
  var bestScore = -1e18;
  var bestAimErr = 0;
  var bestFinal = null;

  for (var ai = 0; ai < actions.length; ai++) {
    var a = actions[ai];
    var simRes = _ttBuildTankPath(state, env, a, 28);
    var fin = simRes.final;
    var pts = simRes.pts;
    var score = 0;

    var danger = _ttDangerForPath(trails, pts, env, you.id);
    score -= danger * 18;

    if (waypoint) {
      var wpAfter = _ttDist(fin.x, fin.y, waypoint.x, waypoint.y);
      score += (wpBefore - wpAfter) * 1.25;
    }

    if (target) {
      var dAfter = _ttDist(fin.x, fin.y, target.x, target.y);
      var losAfter = _ttLineClear(walls, fin.x, fin.y, target.x, target.y, _ttBulletR + 0.4);
      if (losAfter) score -= Math.abs(dAfter - 150) * 0.012;
      else score -= dAfter * 0.004;
      for (var ei = 0; ei < enemies.length; ei++) {
        var en = enemies[ei];
        var ex = en.x + en.vx * 4;
        var ey = en.y + en.vy * 4;
        var ed = _ttDist(fin.x, fin.y, ex, ey);
        if (ed < 24) score -= (24 - ed) * 1.4;
      }
    }

    var aimErr = Math.abs(_ttAngDiff(fin.angle, aimAngle));
    var effectiveErr = Math.max(0, aimErr - 0.14);
    score -= effectiveErr * aimW;
    if (aimErr < 0.14 && (a.left || a.right)) score -= 0.35;
    if (aimW >= 10 && aimErr < 0.17) score += 1.5;

    var wd = _ttWallDistance(fin.x, fin.y, walls);
    var wallPen = Math.max(0, env.tankR + 5 - wd);
    score -= wallPen * 0.8;

    var net = _ttDist(fin.x, fin.y, you.x, you.y);
    if ((a.up || a.down) && net < 1) score -= (_ttM.stuckSeq > 0 ? 5 : 2);

    var sig = _ttActSig(a);
    if (sig !== _ttM.lastAct) score -= 0.9;
    if (_ttM.stuckSeq > 0) {
      if (a.left && _ttM.lastTurn === "left") score -= 1.3;
      if (a.right && _ttM.lastTurn === "right") score -= 1.3;
    }
    if (!a.up && !a.down && !(canFireAmmo && canFireCool && aimW >= 10)) score -= 1.1;

    if (score > bestScore) {
      bestScore = score;
      bestAct = a;
      bestAimErr = aimErr;
      bestFinal = fin;
    }
  }

  _ttM.lastAct = _ttActSig(bestAct);
  if (bestAct.left) _ttM.lastTurn = "left";
  else if (bestAct.right) _ttM.lastTurn = "right";

  var fire = false;
  if (target && canFireAmmo && canFireCool) {
    var plan = _ttM.shotCache.plan;
    var usePlan = plan && plan.score >= 82;
    var fireAngle = usePlan ? plan.angle : aimAngle;
    var curDiff = Math.abs(_ttAngDiff(fireAngle, you.angle));
    var fireTol = 0.18;
    var confidence = usePlan;
    var closeShot = targetDist < 95 && directLOS && curDiff < 0.22;
    var safeOpportunity = directLOS && targetDist < 260 && curDiff <= 0.16 && (you.bullets || 0) <= 3;

    if (curDiff <= fireTol && bestAimErr <= 0.30 && (confidence || closeShot || safeOpportunity)) {
      fire = true;
    }
  }

  if (fire) {
    _ttM.lastFire = frame;
    var fa = you.angle;
    _ttM.ownShots.push({
      frame: frame,
      x: you.x,
      y: you.y,
      vx: Math.cos(fa) * env.bspd + (you.vx || 0) * 0.35,
      vy: Math.sin(fa) * env.bspd + (you.vy || 0) * 0.35
    });
    if (_ttM.ownShots.length > 80) _ttM.ownShots.splice(0, _ttM.ownShots.length - 80);
  }

  return {
    up: !!bestAct.up,
    down: !!bestAct.down,
    left: !!bestAct.left,
    right: !!bestAct.right,
    fire: fire
  };
}
