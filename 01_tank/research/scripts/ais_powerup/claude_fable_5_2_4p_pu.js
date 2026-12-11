/* =====================================================================
   Tank Trouble V2 (PowerUp FFA) — AI
   ===================================================================== */

function _tt_nrm(a){ while (a > Math.PI) a -= Math.PI * 2; while (a < -Math.PI) a += Math.PI * 2; return a; }

function _tt_pWallHit(px, py, r, w){
  if (px + r <= w.x || px - r >= w.x + w.w || py + r <= w.y || py - r >= w.y + w.h) return null;
  var rx = px < w.x ? w.x : (px > w.x + w.w ? w.x + w.w : px);
  var ry = py < w.y ? w.y : (py > w.y + w.h ? w.y + w.h : py);
  var dx = px - rx, dy = py - ry;
  var d2 = dx * dx + dy * dy;
  if (d2 >= r * r) return null;
  if (d2 > 1e-9){
    var d = Math.sqrt(d2);
    return { nx: dx / d, ny: dy / d, pen: r - d };
  }
  var l = px - w.x, rr = w.x + w.w - px, tp = py - w.y, bt = w.y + w.h - py;
  var m = Math.min(l, rr, tp, bt);
  if (m === l)  return { nx: -1, ny: 0, pen: r + l };
  if (m === rr) return { nx: 1,  ny: 0, pen: r + rr };
  if (m === tp) return { nx: 0, ny: -1, pen: r + tp };
  return { nx: 0, ny: 1, pen: r + bt };
}

function _tt_segBlocked(x1, y1, x2, y2, r, walls){
  var dx = x2 - x1, dy = y2 - y1;
  var d = Math.sqrt(dx * dx + dy * dy);
  var steps = Math.max(1, Math.ceil(d / 5));
  for (var i = 0; i <= steps; i++){
    var t = i / steps;
    var x = x1 + dx * t, y = y1 + dy * t;
    for (var k = 0; k < walls.length; k++){
      if (_tt_pWallHit(x, y, r, walls[k])) return true;
    }
  }
  return false;
}

function _tt_buildGrid(arena, cell){
  var cols = Math.max(1, Math.round(arena.width / cell));
  var rows = Math.max(1, Math.round(arena.height / cell));
  var walls = arena.walls || [];
  var n = cols * rows;
  var open = new Uint8Array(n);
  var R = 9;
  for (var j = 0; j < rows; j++){
    for (var i = 0; i < cols; i++){
      var cx = i * cell + cell / 2, cy = j * cell + cell / 2;
      var ok = !(cx - R < 0 || cy - R < 0 || cx + R > arena.width || cy + R > arena.height);
      if (ok){
        for (var k = 0; k < walls.length; k++){
          if (_tt_pWallHit(cx, cy, R, walls[k])) { ok = false; break; }
        }
      }
      open[j * cols + i] = ok ? 1 : 0;
    }
  }
  var nbr = new Array(n);
  for (var q = 0; q < n; q++) nbr[q] = [];
  var dirs = [[1, 0], [-1, 0], [0, 1], [0, -1]];
  for (var jj = 0; jj < rows; jj++){
    for (var ii = 0; ii < cols; ii++){
      var a = jj * cols + ii;
      if (!open[a]) continue;
      var ax = ii * cell + cell / 2, ay = jj * cell + cell / 2;
      for (var dI = 0; dI < 4; dI++){
        var ni = ii + dirs[dI][0], nj = jj + dirs[dI][1];
        if (ni < 0 || nj < 0 || ni >= cols || nj >= rows) continue;
        var b = nj * cols + ni;
        if (!open[b]) continue;
        var bx = ni * cell + cell / 2, by = nj * cell + cell / 2;
        if (!_tt_segBlocked(ax, ay, bx, by, R - 1, walls)) nbr[a].push(b);
      }
    }
  }
  return { cell: cell, cols: cols, rows: rows, n: n, open: open, nbr: nbr, walls: walls,
           w: arena.width, h: arena.height };
}

function _tt_cellIndex(g, x, y){
  var i = Math.floor(x / g.cell), j = Math.floor(y / g.cell);
  if (i < 0) i = 0; if (j < 0) j = 0;
  if (i > g.cols - 1) i = g.cols - 1;
  if (j > g.rows - 1) j = g.rows - 1;
  var idx = j * g.cols + i;
  if (g.open[idx]) return idx;
  for (var r = 1; r <= 3; r++){
    for (var dj = -r; dj <= r; dj++){
      for (var di = -r; di <= r; di++){
        if (Math.abs(di) !== r && Math.abs(dj) !== r) continue;
        var ni = i + di, nj = j + dj;
        if (ni < 0 || nj < 0 || ni >= g.cols || nj >= g.rows) continue;
        var t = nj * g.cols + ni;
        if (g.open[t]) return t;
      }
    }
  }
  return -1;
}

function _tt_bfs(g, src){
  var dist = new Int16Array(g.n);
  for (var i = 0; i < g.n; i++) dist[i] = -1;
  if (src < 0) return dist;
  var q = new Int32Array(g.n);
  var h = 0, t = 0;
  dist[src] = 0; q[t++] = src;
  while (h < t){
    var c = q[h++];
    var nb = g.nbr[c];
    for (var k = 0; k < nb.length; k++){
      var d = nb[k];
      if (dist[d] < 0){ dist[d] = dist[c] + 1; q[t++] = d; }
    }
  }
  return dist;
}

function _tt_buildPath(g, dist, start, goal){
  if (start < 0 || goal < 0 || dist[start] < 0) return null;
  var path = [start];
  var cur = start, guard = 0;
  while (cur !== goal && guard++ < 250){
    var best = -1, bd = dist[cur];
    var nb = g.nbr[cur];
    for (var k = 0; k < nb.length; k++){
      var d = dist[nb[k]];
      if (d >= 0 && d < bd){ bd = d; best = nb[k]; }
    }
    if (best < 0) break;
    cur = best; path.push(cur);
  }
  if (cur !== goal) return null;
  return path;
}

function _tt_trace(sx, sy, ang, opt){
  var walls = opt.walls, tanks = opt.tanks || [];
  var tankR = opt.tankR || 12;
  var maxB = opt.maxBounces == null ? 2 : opt.maxBounces;
  var maxD = opt.maxDist == null ? 800 : opt.maxDist;
  var wallR = opt.wallR == null ? 2.5 : opt.wallR;
  var selfX = opt.selfX, selfY = opt.selfY;
  var step = 3;
  var x = sx, y = sy;
  var vx = Math.cos(ang), vy = Math.sin(ang);
  var b = 0, dist = 0, guard = 0;
  while (dist < maxD && guard++ < 760){
    x += vx * step; y += vy * step; dist += step;
    var hit = null;
    for (var i = 0; i < walls.length; i++){
      var h = _tt_pWallHit(x, y, wallR, walls[i]);
      if (h){ hit = h; break; }
    }
    if (hit){
      b++;
      if (b > maxB) return { type: 'wall', id: null, dist: dist, x: x, y: y, bounces: b - 1 };
      var dot = vx * hit.nx + vy * hit.ny;
      vx -= 2 * dot * hit.nx; vy -= 2 * dot * hit.ny;
      var l = Math.sqrt(vx * vx + vy * vy) || 1; vx /= l; vy /= l;
      x += hit.nx * (hit.pen + 0.6); y += hit.ny * (hit.pen + 0.6);
      continue;
    }
    for (var t = 0; t < tanks.length; t++){
      var tk = tanks[t];
      var ddx = tk.x - x, ddy = tk.y - y;
      if (ddx * ddx + ddy * ddy < tankR * tankR)
        return { type: 'tank', id: tk.id, dist: dist, x: x, y: y, bounces: b };
    }
    if (selfX !== undefined && b >= 1 && dist > 40){
      var ssx = selfX - x, ssy = selfY - y;
      if (ssx * ssx + ssy * ssy < tankR * tankR)
        return { type: 'self', id: null, dist: dist, x: x, y: y, bounces: b };
    }
  }
  return { type: 'none', id: null, dist: dist, x: x, y: y, bounces: b };
}

function _tt_predict(b, walls, frames){
  var pts = [];
  var x = b.x, y = b.y, vx = b.vx, vy = b.vy;
  var r = b.r || 3;
  var left = (b.life | 0) - (b.age | 0);
  if (left < 0) left = 0;
  var n = Math.min(frames, left);
  for (var f = 0; f < n; f++){
    for (var s = 0; s < 2; s++){
      x += vx * 0.5; y += vy * 0.5;
      for (var i = 0; i < walls.length; i++){
        var h = _tt_pWallHit(x, y, r, walls[i]);
        if (h){
          var dot = vx * h.nx + vy * h.ny;
          vx -= 2 * dot * h.nx; vy -= 2 * dot * h.ny;
          var l = Math.sqrt(vx * vx + vy * vy) || 1; vx /= l; vy /= l;
          x += h.nx * (h.pen + 0.5); y += h.ny * (h.pen + 0.5);
          break;
        }
      }
    }
    pts.push(x, y);
  }
  return pts;
}

/* --------------------------- persistent memory --------------------------- */
var MEM = {
  round: -1,
  grid: null,
  path: null, pathGoal: -1, pathBuilt: -999, pathIdx: 1,
  hist: null,
  stuckRef: null, stuckN: 0, unstuckUntil: -1, unstuckSign: 1,
  lastFire: -999,
  decision: 0,
  bankAngle: null, bankTid: null, bankFrame: -999
};

function ai(state){
  var you = state.you, env = state.env, arena = state.arena;
  var PU = env.powerups || {};
  var now = state.frame | 0;

  if (MEM.round !== state.round){
    MEM.round = state.round;
    MEM.grid = null;
    MEM.path = null; MEM.pathGoal = -1; MEM.pathBuilt = -999; MEM.pathIdx = 1;
    MEM.hist = Object.create(null);
    MEM.stuckRef = null; MEM.stuckN = 0; MEM.unstuckUntil = -1; MEM.unstuckSign = 1;
    MEM.lastFire = -999;
    MEM.decision = 0;
    MEM.bankAngle = null; MEM.bankTid = null; MEM.bankFrame = -999;
  }
  MEM.decision++;

  var NOP = { up: false, down: false, left: false, right: false, fire: false };
  if (!you || !you.alive) return NOP;

  var walls = (arena && arena.walls) || [];
  var cellSz = env.cell || 80;
  if (!MEM.grid || MEM.grid.cell !== cellSz || MEM.grid.w !== arena.width || MEM.grid.h !== arena.height){
    MEM.grid = _tt_buildGrid(arena, cellSz);
  }
  var G = MEM.grid;

  var myCell = _tt_cellIndex(G, you.x, you.y);
  var distMe = _tt_bfs(G, myCell);

  /* ---------------- track enemy motion ---------------- */
  var hist = MEM.hist;
  if (!hist) hist = MEM.hist = Object.create(null);
  var foes = [];
  var aliveIds = Object.create(null);
  var ti, tk;
  for (ti = 0; ti < state.tanks.length; ti++){
    tk = state.tanks[ti];
    if (!tk) continue;
    if (tk.isYou) continue;
    if (!tk.alive) continue;
    aliveIds[tk.id] = 1;
    var hs = hist[tk.id];
    if (!hs) hs = hist[tk.id] = [];
    hs.push({ f: now, x: tk.x, y: tk.y });
    while (hs.length > 2 && now - hs[0].f > 40) hs.shift();
    var evx = 0, evy = 0;
    if (hs.length >= 2){
      var a0 = hs[0], a1 = hs[hs.length - 1];
      var df = a1.f - a0.f;
      if (df > 0){ evx = (a1.x - a0.x) / df; evy = (a1.y - a0.y) / df; }
    }
    var sp = Math.sqrt(evx * evx + evy * evy);
    if (sp > 3){ evx = evx * 3 / sp; evy = evy * 3 / sp; }
    var ec = _tt_cellIndex(G, tk.x, tk.y);
    var eDx = tk.x - you.x, eDy = tk.y - you.y;
    foes.push({
      id: tk.id, x: tk.x, y: tk.y, vx: evx, vy: evy, cell: ec,
      gd: (ec >= 0 ? distMe[ec] : 9999),
      ed: Math.sqrt(eDx * eDx + eDy * eDy)
    });
  }
  for (var hk in hist){ if (!aliveIds[hk]) delete hist[hk]; }

  if (foes.length === 0) return NOP;

  /* ---------------- pick primary target ---------------- */
  var tgt = foes[0], bestScore = 1e9;
  for (var fi = 0; fi < foes.length; fi++){
    var f = foes[fi];
    var sc = f.ed + 34 * f.gd;
    if (sc < bestScore){ bestScore = sc; tgt = f; }
  }

  /* ---------------- bullet prediction / threat ---------------- */
  var HOR = 26;
  var bpaths = [];
  var bl = state.bullets || [];
  var maxB = Math.min(bl.length, 16);
  for (var bi = 0; bi < maxB; bi++){
    var bb = bl[bi];
    var pts = _tt_predict(bb, walls, HOR);
    if (pts.length >= 4){
      var mind = 1e9;
      for (var pi = 0; pi < pts.length; pi += 2){
        var ddx = pts[pi] - you.x, ddy = pts[pi + 1] - you.y;
        var dd = ddx * ddx + ddy * ddy;
        if (dd < mind) mind = dd;
      }
      bpaths.push({ pts: pts, r: bb.r || 3, mind: Math.sqrt(mind) });
    }
  }
  for (var q = 0; q < foes.length; q++){
    var fo = foes[q];
    /* nothing */
  }

  /* ---------------- goal selection ---------------- */
  var goalCell = -1, goalX = 0, goalY = 0, hasGoalXY = false, goalType = '';

  /* 1) escape own homing missile */
  var homingMine = null;
  for (var hi = 0; hi < bl.length; hi++){
    if (bl[hi].kind === 'homing' && bl[hi].owner === you.id && (bl[hi].age | 0) >= 20){ homingMine = bl[hi]; break; }
  }
  if (homingMine && myCell >= 0){
    var mcell = _tt_cellIndex(G, homingMine.x, homingMine.y);
    if (mcell >= 0){
      var dM = _tt_bfs(G, mcell);
      var myd = dM[myCell];
      var emin = 1e9, k2;
      for (k2 = 0; k2 < foes.length; k2++){
        var fc = foes[k2].cell;
        if (fc >= 0 && dM[fc] >= 0 && dM[fc] < emin) emin = dM[fc];
      }
      if (myd >= 0 && myd <= emin + 1){
        var bestC = -1, bestD = -1;
        for (k2 = 0; k2 < G.n; k2++){
          if (dM[k2] > bestD){ bestD = dM[k2]; bestC = k2; }
        }
        if (bestC >= 0){ goalCell = bestC; goalType = 'flee'; }
      }
    }
  }

  /* 2) power-ups */
  var pickups = state.pickups || [];
  if (goalCell < 0 && PU.enabled !== false && pickups.length && MEM.decision % 2 === 0){
    var bestPD = 1e9, bestPC = -1, bestPX = 0, bestPY = 0;
    for (var pj = 0; pj < pickups.length; pj++){
      var pk = pickups[pj];
      if (pk.type === 'shield'){ if ((you.shield | 0) > 0) continue; }
      else { if (you.weapon !== null && you.weapon !== undefined) continue; }
      var pc = _tt_cellIndex(G, pk.x, pk.y);
      if (pc < 0) continue;
      var pd = distMe[pc];
      if (pd < 0) pd = 60 + Math.sqrt((pk.x - you.x) * (pk.x - you.x) + (pk.y - you.y) * (pk.y - you.y)) / 40;
      if (pd < bestPD){ bestPD = pd; bestPC = pc; bestPX = pk.x; bestPY = pk.y; }
    }
    if (bestPC >= 0 && bestPD <= 18){
      goalCell = bestPC; goalX = bestPX; goalY = bestPY; hasGoalXY = true; goalType = 'pickup';
    }
  }

  /* 3) hunt */
  if (goalCell < 0){
    goalCell = (tgt.cell >= 0 ? tgt.cell : myCell);
    goalX = tgt.x; goalY = tgt.y; hasGoalXY = true; goalType = 'enemy';
  }

  /* ---------------- path ---------------- */
  if (goalCell >= 0 && (MEM.pathGoal !== goalCell || !MEM.path || now - MEM.pathBuilt > 96)){
    var dG = _tt_bfs(G, goalCell);
    MEM.path = _tt_buildPath(G, dG, myCell, goalCell);
    MEM.pathGoal = goalCell; MEM.pathBuilt = now; MEM.pathIdx = 1;
  }

  var wx = goalX, wy = goalY, hasWp = hasGoalXY;
  var path = MEM.path;
  if (path && path.length > 1){
    var idx = MEM.pathIdx;
    if (idx < 1) idx = 1;
    if (idx > path.length - 1) idx = path.length - 1;
    for (var guard1 = 0; guard1 < 4 && idx < path.length - 1; guard1++){
      var cc = path[idx];
      var cwxp = (cc % G.cols) * G.cell + G.cell / 2;
      var cwyp = Math.floor(cc / G.cols) * G.cell + G.cell / 2;
      var ddx2 = cwxp - you.x, ddy2 = cwyp - you.y;
      if (ddx2 * ddx2 + ddy2 * ddy2 < 26 * 26) idx++; else break;
    }
    var pick = -1;
    var maxSkip = Math.min(path.length - 1, idx + 3);
    for (var kk = maxSkip; kk >= idx; kk--){
      var c2 = path[kk];
      var cwx = (c2 % G.cols) * G.cell + G.cell / 2;
      var cwy = Math.floor(c2 / G.cols) * G.cell + G.cell / 2;
      if (!_tt_segBlocked(you.x, you.y, cwx, cwy, 8, walls)){ pick = kk; break; }
    }
    if (pick < 0) pick = idx;
    MEM.pathIdx = pick;
    var cc2 = path[pick];
    wx = (cc2 % G.cols) * G.cell + G.cell / 2;
    wy = Math.floor(cc2 / G.cols) * G.cell + G.cell / 2;
    hasWp = true;
  } else if (goalCell >= 0 && !hasWp){
    wx = (goalCell % G.cols) * G.cell + G.cell / 2;
    wy = Math.floor(goalCell / G.cols) * G.cell + G.cell / 2;
    hasWp = true;
  }

  /* ---------------- aiming ---------------- */
  var wpn = you.weapon || null;
  var wtype = wpn ? wpn.type : null;
  var tgtArr = [];
  for (var ai2 = 0; ai2 < foes.length; ai2++) tgtArr.push({ id: foes[ai2].id, x: foes[ai2].x, y: foes[ai2].y });

  var aimAng = you.angle, aimOk = false, aimTid = null;
  var isLaser = (wtype === 'laser');
  var shotTankR = isLaser ? 11 : (wtype === 'frag' ? 13 : (wtype === 'shotgun' ? 11.5 : (wtype === 'homing' ? 12.5 : 12)));
  var shotWallR = isLaser ? 0.6 : 2.5;
  var shotBounces = isLaser ? 4 : 2;
  var shotDist = isLaser ? 900 : 700;

  var rawBspd = isLaser ? 40 : (wtype === 'shotgun' ? 4.2 : (wtype === 'frag' ? 3.0 : (wtype === 'homing' ? 2.9 : 3.4)));

  if (tgt){
    var ang = Math.atan2(tgt.y - you.y, tgt.x - you.x);
    if (!isLaser){
      for (var it = 0; it < 3; it++){
        var mx = you.x + Math.cos(ang) * 12, my = you.y + Math.sin(ang) * 12;
        var distT = Math.sqrt((tgt.x - mx) * (tgt.x - mx) + (tgt.y - my) * (tgt.y - my));
        var tf = distT / rawBspd;
        if (tf > 70) tf = 70;
        ang = Math.atan2(tgt.y + tgt.vy * tf - my, tgt.x + tgt.vx * tf - mx);
      }
    }
    var opt = {
      walls: walls, tanks: tgtArr, tankR: shotTankR,
      maxBounces: shotBounces, maxDist: shotDist, wallR: shotWallR,
      selfX: you.x, selfY: you.y
    };
    var tr = _tt_trace(you.x + Math.cos(ang) * 12, you.y + Math.sin(ang) * 12, ang, opt);
    if (tr.type === 'tank'){ aimAng = ang; aimOk = true; aimTid = tr.id; }
    else {
      /* bank-shot scan (limited frequency) */
      var needScan = (MEM.bankAngle === null) || (now - MEM.bankFrame > 90);
      if (needScan && MEM.decision % 6 === 0){
        MEM.bankFrame = now;
        var N = isLaser ? 24 : 18;
        var found = false;
        for (var sN = 0; sN < N; sN++){
          var aa = (sN / N) * Math.PI * 2 - Math.PI;
          var r2 = _tt_trace(you.x + Math.cos(aa) * 12, you.y + Math.sin(aa) * 12, aa, opt);
          if (r2.type === 'tank'){
            MEM.bankAngle = aa; MEM.bankTid = r2.id; found = true; break;
          }
        }
        if (!found){ MEM.bankAngle = null; MEM.bankTid = null; }
      }
      if (MEM.bankAngle !== null){
        var ba = MEM.bankAngle;
        var trb = _tt_trace(you.x + Math.cos(ba) * 12, you.y + Math.sin(ba) * 12, ba, opt);
        if (trb.type === 'tank'){ aimAng = ba; aimOk = true; aimTid = trb.id; }
        else { MEM.bankAngle = null; }
      }
      if (!aimOk) aimAng = ang;
    }
  }

  /* ---------------- fire decision ---------------- */
  var fire = false;
  var tgtDist = tgt ? tgt.ed : 9999;
  var aimErr = Math.abs(_tt_nrm(you.angle - aimAng));

  if (wtype === 'frag' && wpn && wpn.armed){
    fire = false;
    var mother = null;
    for (var mbi = 0; mbi < bl.length; mbi++){
      if (bl[mbi].id === wpn.projectileId){ mother = bl[mbi]; break; }
    }
    if (mother && (wpn.armAge | 0) >= 8){
      var selfDx = mother.x - you.x, selfDy = mother.y - you.y;
      var selfD = Math.sqrt(selfDx * selfDx + selfDy * selfDy);
      var nearE = 1e9;
      for (var ei = 0; ei < foes.length; ei++){
        var ex = mother.x - foes[ei].x, ey = mother.y - foes[ei].y;
        var ee = Math.sqrt(ex * ex + ey * ey);
        if (ee < nearE) nearE = ee;
      }
      if (nearE < 62 && selfD > 72) fire = true;
    }
  } else if (aimOk && aimErr < 0.07){
    if (wtype === null || wtype === undefined){
      if ((you.bullets | 0) < 5 && (now - MEM.lastFire) >= 10) fire = true;
    } else if (wtype === 'laser'){
      fire = true;
    } else if (wtype === 'shotgun'){
      if (tgt && tgtDist < 240) fire = true;
    } else if (wtype === 'homing'){
      if (tgt && tgtDist < 200) fire = true;
    } else if (wtype === 'frag'){
      if (!wpn.armed && tgt && tgtDist < 300 && tgtDist > 55) fire = true;
    }
  }
  if (fire) MEM.lastFire = now;

  /* ---------------- movement intent ---------------- */
  var faceTo = hasWp ? Math.atan2(wy - you.y, wx - you.x) : you.angle;
  if (aimOk && tgt && tgtDist < 430 && !(wtype === 'frag' && wpn && wpn.armed)){
    faceTo = aimAng;
  }

  var intent = { up: false, down: false, left: false, right: false };
  var dif = _tt_nrm(faceTo - you.angle);
  if (dif > 0.10) intent.right = true;
  else if (dif < -0.10) intent.left = true;
  if (Math.abs(dif) < 0.42) intent.up = true;
  if (goalType === 'enemy' && tgt && tgtDist < 118 && aimOk) intent.up = false;
  if (goalType === 'flee') intent.up = !!hasWp;

  /* ---------------- stuck detection ---------------- */
  if (!MEM.stuckRef) MEM.stuckRef = { f: now, x: you.x, y: you.y };
  else if (now - MEM.stuckRef.f >= 60){
    var sdx = you.x - MEM.stuckRef.x, sdy = you.y - MEM.stuckRef.y;
    if (Math.sqrt(sdx * sdx + sdy * sdy) < 12 && now > MEM.unstuckUntil){
      MEM.stuckN++;
      MEM.unstuckUntil = now + 28;
      MEM.unstuckSign = (MEM.stuckN % 2 === 0) ? 1 : -1;
      MEM.path = null; MEM.pathBuilt = -999; MEM.pathIdx = 1;
    } else if (Math.sqrt(sdx * sdx + sdy * sdy) >= 12){
      MEM.stuckN = 0;
    }
    MEM.stuckRef = { f: now, x: you.x, y: you.y };
  }

  /* ---------------- action evaluation (dodge) ---------------- */
  function evalAct(act){
    var x = you.x, y = you.y, ang = you.angle, vx = you.vx, vy = you.vy;
    var score = 0;
    for (var s = 0; s < 6; s++){
      for (var fr = 0; fr < 4; fr++){
        if (act.left) ang -= 0.055;
        if (act.right) ang += 0.055;
        var ax = 0, ay = 0;
        if (act.up){ ax += Math.cos(ang) * 0.22; ay += Math.sin(ang) * 0.22; }
        if (act.down){ ax -= Math.cos(ang) * 0.22 * 1.45; ay -= Math.sin(ang) * 0.22 * 1.45; }
        vx = (vx + ax) * 0.9; vy = (vy + ay) * 0.9;
        var sp2 = Math.sqrt(vx * vx + vy * vy);
        if (sp2 > 2.4){ vx *= 2.4 / sp2; vy *= 2.4 / sp2; }
        var nx2 = x + vx, ny2 = y + vy;
        var blocked = false;
        for (var wi = 0; wi < walls.length; wi++){
          if (_tt_pWallHit(nx2, ny2, 9, walls[wi])){ blocked = true; break; }
        }
        if (blocked){ vx *= 0.05; vy *= 0.05; score += 1.2; }
        else { x = nx2; y = ny2; }
        var fi2 = s * 4 + fr;
        for (var bp2 = 0; bp2 < bpaths.length; bp2++){
          var bpp = bpaths[bp2];
          var idx2 = fi2 * 2;
          if (idx2 + 1 >= bpp.pts.length) continue;
          var bxx = bpp.pts[idx2] - x, byy = bpp.pts[idx2 + 1] - y;
          var safe = 9 + bpp.r + 2.5;
          var d2b = Math.sqrt(bxx * bxx + byy * byy);
          if (d2b < safe){
            var wgt = safe - d2b;
            score += wgt * wgt * 0.6 + 5;
          }
        }
      }
    }
    return score;
  }

  var CANDS = [
    intent,
    { up: true, down: false, left: true, right: false },
    { up: true, down: false, left: false, right: true },
    { up: false, down: true, left: true, right: false },
    { up: false, down: true, left: false, right: true },
    { up: false, down: true, left: false, right: false },
    { up: false, down: false, left: true, right: false },
    { up: false, down: false, left: false, right: true }
  ];

  var bestAct = intent, bestVal = evalAct(intent);
  if (bestVal > 0.4){
    for (var ci = 1; ci < CANDS.length; ci++){
      if (now < MEM.unstuckUntil) break;
      var v = evalAct(CANDS[ci]);
      if (v < bestVal - 0.01){ bestVal = v; bestAct = CANDS[ci]; }
    }
  }

  /* emergency unstuck escape */
  if (now < MEM.unstuckUntil){
    return {
      up: false, down: true,
      left: MEM.unstuckSign > 0,
      right: MEM.unstuckSign < 0,
      fire: false
    };
  }

  return {
    up: !!bestAct.up,
    down: !!bestAct.down,
    left: !!bestAct.left,
    right: !!bestAct.right,
    fire: !!fire
  };
}
