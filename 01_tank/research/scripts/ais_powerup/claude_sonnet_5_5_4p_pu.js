/* =========================================================================
   坦克动荡 V2（道具混战）对战 AI
   15Hz 决策 / 每次动作 4 物理帧 / 同步返回
   ========================================================================= */

var TAU = Math.PI * 2;

function normAng(a) { a = (a + Math.PI) % TAU; if (a < 0) a += TAU; return a - Math.PI; }
function d2(ax, ay, bx, by) { var dx = ax - bx, dy = ay - by; return dx * dx + dy * dy; }
function clampv(v, a, b) { return v < a ? a : (v > b ? b : v); }
function NOOP() { return { up: false, down: false, left: false, right: false, fire: false }; }

/* ------------------------------------------------------------------ *
 *  基础几何 / 碰撞
 * ------------------------------------------------------------------ */

function hitW(walls, x, y, r) {
  var r2 = r * r;
  for (var i = 0; i < walls.length; i++) {
    var w = walls[i];
    var dx = x < w.x ? w.x - x : (x > w.x + w.w ? x - w.x - w.w : 0);
    var dy = y < w.y ? w.y - y : (y > w.y + w.h ? y - w.y - w.h : 0);
    if (dx * dx + dy * dy < r2) return true;
  }
  return false;
}

/* 射线 vs 轴对齐矩形（膨胀后），返回最近入射点与法向 */
function rayAABB(px, py, dx, dy, x0, y0, x1, y1, maxT) {
  var tmin = -Infinity, tmax = Infinity, nx = 0, ny = 0;
  if (dx > 1e-9 || dx < -1e-9) {
    var t1 = (x0 - px) / dx, t2 = (x1 - px) / dx;
    if (t1 > t2) { var tt = t1; t1 = t2; t2 = tt; }
    if (t1 > tmin) { tmin = t1; nx = dx > 0 ? -1 : 1; ny = 0; }
    if (t2 < tmax) tmax = t2;
    if (tmin > tmax) return null;
  } else {
    if (px < x0 || px > x1) return null;
  }
  if (dy > 1e-9 || dy < -1e-9) {
    var s1 = (y0 - py) / dy, s2 = (y1 - py) / dy;
    if (s1 > s2) { var ss = s1; s1 = s2; s2 = ss; }
    if (s1 > tmin) { tmin = s1; nx = 0; ny = dy > 0 ? -1 : 1; }
    if (s2 < tmax) tmax = s2;
    if (tmin > tmax) return null;
  } else {
    if (py < y0 || py > y1) return null;
  }
  if (tmax < 0) return null;
  if (tmin < 0) return null;            // 起点已在盒内，忽略
  if (tmin > maxT) return null;
  return { t: tmin, nx: nx, ny: ny };
}

/* 弹道追踪：镜面反弹 + 首次坦克命中
   o = { maxBounces, maxRange, radius, hitR, tanks, selfId, allowSelf(bounce, absDist) } */
function traceShot(walls, ox, oy, ang, o) {
  var res = { hitId: null, dist: Infinity, bounce: 0 };
  var px = ox, py = oy;
  var dx = Math.cos(ang), dy = Math.sin(ang);
  var remain = o.maxRange || 1000;
  var traveled = 0;
  var rad = o.radius || 0;
  var hitR = o.hitR || 12;
  var tanks = o.tanks;
  var maxB = o.maxBounces || 0;
  var selfId = o.selfId;
  var allow = o.allowSelf;

  for (var b = 0; b <= maxB; b++) {
    var tWall = remain, nx = 0, ny = 0, wh = false;
    for (var i = 0; i < walls.length; i++) {
      var w = walls[i];
      var h = rayAABB(px, py, dx, dy,
        w.x - rad, w.y - rad, w.x + w.w + rad, w.y + w.h + rad, tWall);
      if (h && h.t > 0.05 && h.t < tWall) { tWall = h.t; nx = h.nx; ny = h.ny; wh = true; }
    }

    var bestT = Infinity, bestId = null;
    for (var k = 0; k < tanks.length; k++) {
      var tk = tanks[k];
      if (!tk || !tk.alive) continue;
      var rx = tk.x - px, ry = tk.y - py;
      var tProj = rx * dx + ry * dy;
      if (tProj < -hitR || tProj > tWall + hitR) continue;
      var perp = Math.abs(rx * dy - ry * dx);
      if (perp > hitR) continue;
      var back = Math.sqrt(Math.max(0, hitR * hitR - perp * perp));
      var tHit = tProj - back;
      if (tHit < 0) tHit = 0;
      if (tHit > tWall) continue;
      if (tHit < bestT) {
        if (selfId && tk.id === selfId && allow && !allow(b, traveled + tHit)) continue;
        bestT = tHit; bestId = tk.id;
      }
    }

    if (bestId !== null) { res.hitId = bestId; res.dist = traveled + bestT; res.bounce = b; return res; }
    if (!wh) break;

    px += dx * tWall; py += dy * tWall;
    traveled += tWall; remain -= tWall;
    if (remain <= 1) break;
    if (nx) dx = -dx;
    if (ny) dy = -dy;
    px += nx * 0.06; py += ny * 0.06;
  }
  return res;
}

/* ------------------------------------------------------------------ *
 *  地图 / 寻路（每轮缓存一次）
 * ------------------------------------------------------------------ */

function buildMap(state) {
  var walls = (state.arena && state.arena.walls) || [];
  var W = state.arena.width, H = state.arena.height;
  var R = ((state.env && state.env.tankR) || 9) + 2;
  var F = 4;
  var fw = Math.ceil(W / F) + 1, fh = Math.ceil(H / F) + 1;
  var fine = new Uint8Array(fw * fh);

  for (var wi = 0; wi < walls.length; wi++) {
    var w = walls[wi];
    var x0 = Math.max(0, Math.floor((w.x - R) / F));
    var x1 = Math.min(fw - 1, Math.ceil((w.x + w.w + R) / F));
    var y0 = Math.max(0, Math.floor((w.y - R) / F));
    var y1 = Math.min(fh - 1, Math.ceil((w.y + w.h + R) / F));
    for (var j = y0; j <= y1; j++) {
      var cy = (j + 0.5) * F;
      for (var i = x0; i <= x1; i++) {
        var cx = (i + 0.5) * F;
        var ddx = cx < w.x ? w.x - cx : (cx > w.x + w.w ? cx - w.x - w.w : 0);
        var ddy = cy < w.y ? w.y - cy : (cy > w.y + w.h ? cy - w.y - w.h : 0);
        if (ddx * ddx + ddy * ddy < R * R) fine[j * fw + i] = 1;
      }
    }
  }
  /* 场地边界 */
  for (var jj = 0; jj < fh; jj++) {
    var ccy = (jj + 0.5) * F;
    for (var ii = 0; ii < fw; ii++) {
      var ccx = (ii + 0.5) * F;
      if (ccx < R || ccy < R || ccx > W - R || ccy > H - R) fine[jj * fw + ii] = 1;
    }
  }

  function freePt(x, y) {
    var i = Math.floor(x / F), j = Math.floor(y / F);
    if (i < 0 || j < 0 || i >= fw || j >= fh) return false;
    return fine[j * fw + i] === 0;
  }
  function segFree(x0, y0, x1, y1) {
    var dx = x1 - x0, dy = y1 - y0;
    var len = Math.sqrt(dx * dx + dy * dy);
    if (len < 1) return freePt(x0, y0);
    var n = Math.max(2, Math.ceil(len / (F * 0.9)));
    for (var s = 1; s < n; s++) {
      var t = s / n;
      if (!freePt(x0 + dx * t, y0 + dy * t)) return false;
    }
    return true;
  }

  var cell = Math.max(16, Math.round(((state.env && state.env.cell) || 80) / 4));
  var cols = Math.max(1, Math.ceil(W / cell));
  var rows = Math.max(1, Math.ceil(H / cell));
  var blocked = new Uint8Array(cols * rows);

  for (var r2 = 0; r2 < rows; r2++) {
    for (var c2 = 0; c2 < cols; c2++) {
      var mx = (c2 + 0.5) * cell, my = (r2 + 0.5) * cell;
      var q = cell * 0.3;
      var ok = freePt(mx, my) &&
        freePt(mx - q, my - q) && freePt(mx + q, my - q) &&
        freePt(mx - q, my + q) && freePt(mx + q, my + q);
      if (!ok) blocked[r2 * cols + c2] = 1;
    }
  }

  var edges = new Uint8Array(cols * rows * 4); /* 0:+x 1:+y */
  for (var r3 = 0; r3 < rows; r3++) {
    for (var c3 = 0; c3 < cols; c3++) {
      var idx = r3 * cols + c3;
      if (blocked[idx]) continue;
      var cx3 = (c3 + 0.5) * cell, cy3 = (r3 + 0.5) * cell;
      if (c3 + 1 < cols && !blocked[idx + 1]) {
        if (segFree(cx3, cy3, cx3 + cell, cy3)) edges[idx * 4 + 0] = 1;
      }
      if (r3 + 1 < rows && !blocked[idx + cols]) {
        if (segFree(cx3, cy3, cx3, cy3 + cell)) edges[idx * 4 + 1] = 1;
      }
    }
  }

  return {
    F: F, fw: fw, fh: fh, fine: fine,
    cell: cell, cols: cols, rows: rows,
    blocked: blocked, edges: edges,
    W: W, H: H,
    freePt: freePt, segFree: segFree
  };
}

function bfsFrom(M, si, sj) {
  var n = M.cols * M.rows;
  var dist = new Int16Array(n);
  for (var i = 0; i < n; i++) dist[i] = -1;
  if (si < 0 || sj < 0 || si >= M.cols || sj >= M.rows) return dist;
  var s = sj * M.cols + si;
  if (M.blocked[s]) return dist;

  var q = new Int32Array(n);
  var head = 0, tail = 0;
  dist[s] = 0; q[tail++] = s;

  while (head < tail) {
    var c = q[head++];
    var ci = c % M.cols, cj = (c - ci) / M.cols;
    var d = dist[c] + 1;
    if (ci + 1 < M.cols && M.edges[c * 4] && dist[c + 1] < 0) { dist[c + 1] = d; q[tail++] = c + 1; }
    if (ci - 1 >= 0 && M.edges[(c - 1) * 4] && dist[c - 1] < 0) { dist[c - 1] = d; q[tail++] = c - 1; }
    if (cj + 1 < M.rows && M.edges[c * 4 + 1] && dist[c + M.cols] < 0) { dist[c + M.cols] = d; q[tail++] = c + M.cols; }
    if (cj - 1 >= 0 && M.edges[(c - M.cols) * 4 + 1] && dist[c - M.cols] < 0) { dist[c - M.cols] = d; q[tail++] = c - M.cols; }
  }
  return dist;
}

function cellOf(M, x, y) {
  return [clampv(Math.floor(x / M.cell), 0, M.cols - 1),
          clampv(Math.floor(y / M.cell), 0, M.rows - 1)];
}

function nearestFree(M, x, y) {
  var c = cellOf(M, x, y), i0 = c[0], j0 = c[1];
  if (!M.blocked[j0 * M.cols + i0]) return [i0, j0];
  for (var r = 1; r <= 8; r++) {
    for (var dj = -r; dj <= r; dj++) {
      for (var di = -r; di <= r; di++) {
        if (Math.abs(di) !== r && Math.abs(dj) !== r) continue;
        var i = i0 + di, j = j0 + dj;
        if (i < 0 || j < 0 || i >= M.cols || j >= M.rows) continue;
        if (!M.blocked[j * M.cols + i]) return [i, j];
      }
    }
  }
  return [i0, j0];
}

function extractPath(M, dist, si, sj, gi, gj) {
  var cells = [];
  var ci = gi, cj = gj, guard = 0;
  while ((ci !== si || cj !== sj) && guard++ < 3000) {
    var c = cj * M.cols + ci;
    var d = dist[c];
    if (d <= 0) return cells.length ? cells.reverse() : null;
    cells.push([ci, cj]);
    var nd = d - 1, bi = -1, bj = -1;
    if (ci + 1 < M.cols && M.edges[c * 4] && dist[c + 1] === nd) { bi = ci + 1; bj = cj; }
    else if (ci - 1 >= 0 && M.edges[(c - 1) * 4] && dist[c - 1] === nd) { bi = ci - 1; bj = cj; }
    else if (cj + 1 < M.rows && M.edges[c * 4 + 1] && dist[c + M.cols] === nd) { bi = ci; bj = cj + 1; }
    else if (cj - 1 >= 0 && M.edges[(c - M.cols) * 4 + 1] && dist[c - M.cols] === nd) { bi = ci; bj = cj - 1; }
    if (bi < 0) break;
    ci = bi; cj = bj;
  }
  cells.reverse();
  return cells;
}

/* ------------------------------------------------------------------ *
 *  全局记忆
 * ------------------------------------------------------------------ */

var MEM = null;

function newMem() {
  return {
    round: -1,
    map: null,
    enemyHist: {},
    posHist: [],
    stuckCount: 0,
    unstuckUntil: -9999,
    unstuckDir: 1,
    field: null,
    fieldKey: -1,
    fieldFrame: -9999,
    aimCache: null,
    aimFrame: -9999,
    lastFire: -9999,
    lastAction: null,
    detonateUntil: -9999
  };
}

function updateEnemyHist(state) {
  var f = state.frame;
  var tanks = state.tanks || [];
  for (var i = 0; i < tanks.length; i++) {
    var t = tanks[i];
    if (!t || t.isYou || !t.alive) continue;
    var h = MEM.enemyHist[t.id];
    if (!h) {
      MEM.enemyHist[t.id] = { x: t.x, y: t.y, f: f, vx: 0, vy: 0 };
    } else {
      var dt = f - h.f;
      if (dt > 0 && dt <= 40) {
        var vx = (t.x - h.x) / dt, vy = (t.y - h.y) / dt;
        var sp = Math.sqrt(vx * vx + vy * vy);
        var mx = ((state.env && state.env.vmax) || 2.4) * 1.1;
        if (sp > mx && sp > 1e-6) { vx = vx / sp * mx; vy = vy / sp * mx; }
        h.vx = h.vx * 0.45 + vx * 0.55;
        h.vy = h.vy * 0.45 + vy * 0.55;
        h.x = t.x; h.y = t.y; h.f = f;
      } else {
        h.x = t.x; h.y = t.y; h.f = f; h.vx = 0; h.vy = 0;
      }
    }
  }
  for (var id in MEM.enemyHist) {
    var alive = false;
    for (var k = 0; k < tanks.length; k++) {
      if (tanks[k] && tanks[k].id === id && tanks[k].alive) { alive = true; break; }
    }
    if (!alive) delete MEM.enemyHist[id];
  }
}

function makeCtx(state) {
  var tanks = [];
  var arr = state.tanks || [];
  for (var i = 0; i < arr.length; i++) {
    var t = arr[i];
    if (t && t.alive) tanks.push(t);
  }
  return { walls: (state.arena && state.arena.walls) || [], tanks: tanks, me: state.you };
}

/* ------------------------------------------------------------------ *
 *  弹体预测
 * ------------------------------------------------------------------ */

function simBullet(b, walls, frames) {
  var pts = new Float32Array(frames * 2);
  var x = b.x, y = b.y, vx = b.vx, vy = b.vy;
  var r = b.r || 3;
  for (var t = 0; t < frames; t++) {
    var nx = x + vx, ny = y + vy;
    if (hitW(walls, nx, y, r)) { vx = -vx; nx = x; }
    if (hitW(walls, nx, ny, r)) { vy = -vy; ny = y; }
    x = nx; y = ny;
    pts[t * 2] = x; pts[t * 2 + 1] = y;
  }
  return pts;
}

/* 威胁评估 + 逃逸方向 */
function threatEval(state, M) {
  var me = state.you, walls = (state.arena && state.arena.walls) || [];
  var H = 44;
  var list = [];
  var bullets = state.bullets || [];

  for (var i = 0; i < bullets.length; i++) {
    var b = bullets[i];
    if (!b) continue;
    if (b.life && b.age > b.life + 2) continue;
    var dd = d2(b.x, b.y, me.x, me.y);
    var pursuing = (b.kind === 'homing' && b.targetId === me.id && b.age >= 36);
    if (dd > 330 * 330 && !pursuing) continue;
    list.push({ b: b, pts: simBullet(b, walls, H) });
  }
  if (!list.length) return { danger: 0, angle: me.angle, t: 999 };

  var t0 = 1e9;
  for (i = 0; i < list.length; i++) {
    var rr = 9 + (list[i].b.r || 3) + 1.0;
    for (var t = 0; t < H; t++) {
      if (d2(list[i].pts[t * 2], list[i].pts[t * 2 + 1], me.x, me.y) < rr * rr) {
        if (t < t0) t0 = t;
        break;
      }
    }
  }
  if (t0 > 42) return { danger: 0, angle: me.angle, t: t0 };

  var spd = 1.8;
  var bestA = null, bestS = -1;
  for (var k = 0; k < 16; k++) {
    var a = k * TAU / 16;
    var ux = Math.cos(a), uy = Math.sin(a);
    if (!M.segFree(me.x, me.y, me.x + ux * 52, me.y + uy * 52)) continue;
    var s = 1e9;
    for (i = 0; i < list.length; i++) {
      var r2 = 9 + (list[i].b.r || 3) + 0.6;
      for (t = 1; t < H; t++) {
        var px = me.x + ux * spd * t, py = me.y + uy * spd * t;
        if (d2(list[i].pts[t * 2], list[i].pts[t * 2 + 1], px, py) < r2 * r2) {
          if (t < s) s = t;
          break;
        }
      }
    }
    if (s > bestS ||
        (s === bestS && bestA !== null &&
         Math.abs(normAng(a - me.angle)) < Math.abs(normAng(bestA - me.angle)))) {
      bestS = s; bestA = a;
    }
  }
  if (bestA === null) bestA = me.angle;
  if (bestS < t0 + 3) return { danger: 0, angle: me.angle, t: t0 };

  return { danger: t0 < 24 ? 2 : 1, angle: bestA, t: t0, score: bestS };
}

/* ------------------------------------------------------------------ *
 *  射击配置
 * ------------------------------------------------------------------ */

function makeSelfRule(cfg) {
  if (cfg.selfBounce) return function (b) { return b >= cfg.selfBounce; };
  var sd = cfg.selfDist || 90;
  return function (b, d) { return d > sd; };
}

function makeCfg(state, me) {
  var env = state.env || {};
  var pw = env.powerups || {};
  var cfg;
  if (!me.weapon) {
    cfg = { type: 'normal', maxBounces: 3, maxRange: 1000, radius: 2.5, hitR: 12,
            selfDist: 88, n: 48, cd: 12 };
  } else if (me.weapon.type === 'laser') {
    cfg = { type: 'laser', maxBounces: pw.laserMaxBounces || 4,
            maxRange: pw.laserMaxRange || 900, radius: 0,
            hitR: pw.laserHitDist || 11, selfBounce: 1, n: 60, cd: 11 };
  } else if (me.weapon.type === 'shotgun') {
    cfg = { type: 'shotgun', maxBounces: 2, maxRange: 600, radius: 2.5, hitR: 11.5,
            selfDist: (pw.shotgunSpeed || 4.2) * (pw.shotgunSelfSafe || 16) + 6,
            offsets: pw.shotgunSpread || [-0.24, -0.12, 0, 0.12, 0.24],
            n: 24, cd: (pw.shotgunCooldown || 16) + 1 };
  } else if (me.weapon.type === 'frag') {
    cfg = { type: 'frag', maxBounces: 3, maxRange: 900, radius: 4, hitR: 13,
            selfDist: 82, n: 40, cd: 11 };
  } else if (me.weapon.type === 'homing') {
    cfg = { type: 'homing', maxBounces: 0, maxRange: 280, radius: 3.5, hitR: 12.5,
            selfDist: 120, n: 36, cd: 11 };
  } else {
    cfg = { type: 'normal', maxBounces: 3, maxRange: 1000, radius: 2.5, hitR: 12,
            selfDist: 88, n: 48, cd: 12 };
  }
  cfg.selfRule = makeSelfRule(cfg);
  return cfg;
}

/* 单角度评分（散弹按多弹丸累计） */
function shotScore(state, ctx, cfg, ang) {
  var me = ctx.me;
  var offs = cfg.offsets || [0];
  var total = 0;
  for (var k = 0; k < offs.length; k++) {
    var r = traceShot(ctx.walls, me.x, me.y, ang + offs[k], {
      maxBounces: cfg.maxBounces, maxRange: cfg.maxRange,
      radius: cfg.radius, hitR: cfg.hitR, tanks: ctx.tanks,
      selfId: me.id, allowSelf: cfg.selfRule
    });
    if (r.hitId === null) continue;
    if (r.hitId === me.id) { total -= 2.5; continue; }
    total += 1.0;
    total += Math.max(0, 70 - r.dist * 0.06) * 0.02;
    if (r.bounce === 0) total += 0.55;
    if (r.bounce <= 1) total += 0.2;
  }
  return total;
}

function bestAim(state, ctx, cfg, curAng) {
  var best = null, bestScore = 1e-6;
  var N = cfg.n || 48;
  for (var i = 0; i < N; i++) {
    var a = i * TAU / N;
    var s = shotScore(state, ctx, cfg, a);
    if (s > bestScore + 1e-6) { bestScore = s; best = a; }
    else if (s > 1e-6 && best !== null && Math.abs(s - bestScore) <= 1e-6) {
      if (Math.abs(normAng(a - curAng)) < Math.abs(normAng(best - curAng))) { best = a; }
    }
  }
  if (best === null) return null;

  /* 局部细化 */
  var cand = [0.045, -0.045, 0.09, -0.09, 0.14, -0.14];
  for (var j = 0; j < cand.length; j++) {
    var b = best + cand[j];
    var sb = shotScore(state, ctx, cfg, b);
    if (sb > bestScore + 1e-6) { bestScore = sb; best = b; }
  }
  return { angle: best, score: bestScore };
}

function canFire(state, me, cfg) {
  if (state.frame - MEM.lastFire < (cfg.cd || 12)) return false;
  if (cfg.type === 'normal') {
    if ((me.bullets || 0) >= ((state.env && state.env.bmax) || 5)) return false;
  }
  return true;
}

/* 当前朝向上的即时开火判定 */
function freeFire(state, ctx, cfg, me) {
  if (!canFire(state, me, cfg)) return false;
  var offs = cfg.offsets || [0];
  var any = false;
  for (var k = 0; k < offs.length; k++) {
    var r = traceShot(ctx.walls, me.x, me.y, me.angle + offs[k], {
      maxBounces: cfg.maxBounces, maxRange: cfg.maxRange,
      radius: cfg.radius, hitR: cfg.hitR, tanks: ctx.tanks,
      selfId: me.id, allowSelf: cfg.selfRule
    });
    if (r.hitId === null) continue;
    if (r.hitId === me.id) return false;
    any = true;
  }
  return any;
}

/* 破片弹手动引爆判定 */
function shouldDetonate(state, me) {
  if (!me.weapon || me.weapon.type !== 'frag' || !me.weapon.armed) return false;
  if (me.weapon.armAge < 9) return false;
  var frag = null, i;
  var bl = state.bullets || [];
  for (i = 0; i < bl.length; i++) {
    if (bl[i] && bl[i].owner === me.id && bl[i].kind === 'frag') { frag = bl[i]; break; }
  }
  if (!frag) return false;
  var dme = Math.sqrt(d2(frag.x, frag.y, me.x, me.y));
  if (dme < 125) return false;
  var best = 1e9;
  for (i = 0; i < state.tanks.length; i++) {
    var t = state.tanks[i];
    if (!t || !t.alive || t.isYou) continue;
    var dd = Math.sqrt(d2(frag.x, frag.y, t.x, t.y));
    if (dd < best) best = dd;
  }
  return best < 52 && best + 70 < dme;
}

/* ------------------------------------------------------------------ *
 *  运动控制
 * ------------------------------------------------------------------ */

function applySteer(act, me, walls, targetAng, dz, revThresh, noMove) {
  var da = normAng(targetAng - me.angle);
  var rev = Math.abs(da) > (revThresh || 2.15);
  if (rev) {
    var bx = me.x - Math.cos(me.angle) * 26;
    var by = me.y - Math.sin(me.angle) * 26;
    if (hitW(walls, bx, by, 9.6)) rev = false;
  }
  var turnDa = rev ? normAng(da - Math.PI) : da;
  if (Math.abs(turnDa) > dz) {
    if (turnDa > 0) act.right = true; else act.left = true;
  }
  if (noMove) return;
  if (rev) { act.down = true; act.up = false; }
  else { act.up = true; act.down = false; }
}

/* ------------------------------------------------------------------ *
 *  目标选择
 * ------------------------------------------------------------------ */

function pickGoal(state, M, field) {
  var me = state.you;
  var enemies = [], i;
  var arr = state.tanks || [];
  for (i = 0; i < arr.length; i++) {
    var t = arr[i];
    if (t && t.alive && !t.isYou) enemies.push(t);
  }

  var best = null, bestScore = -1e9;
  var pickups = state.pickups || [];
  if (!me.weapon && state.env && state.env.powerupsEnabled) {
    for (i = 0; i < pickups.length; i++) {
      var p = pickups[i];
      if (!p) continue;
      var pc = cellOf(M, p.x, p.y);
      var pd = field[pc[1] * M.cols + pc[0]];
      if (pd < 0) pd = 20;
      var val = (p.type === 'shield') ? 300 : 250;
      if (p.type === 'laser') val += 25;
      var sc = val - pd * 13 - Math.sqrt(d2(p.x, p.y, me.x, me.y)) * 0.22;
      if (sc > bestScore) { bestScore = sc; best = { kind: 'pickup', x: p.x, y: p.y }; }
    }
  }

  if (!best || bestScore < 0) {
    var near = null, nd = 1e9;
    for (i = 0; i < enemies.length; i++) {
      var e = enemies[i];
      var ec = cellOf(M, e.x, e.y);
      var ed = field[ec[1] * M.cols + ec[0]];
      if (ed < 0) ed = Math.sqrt(d2(e.x, e.y, me.x, me.y)) / M.cell;
      if (ed < nd) { nd = ed; near = e; }
    }
    if (near) {
      var dd = Math.sqrt(d2(near.x, near.y, me.x, me.y));
      if (dd > 170) best = { kind: 'enemy', x: near.x, y: near.y };
      else best = { kind: 'hold', x: near.x, y: near.y };
    }
  }
  return best;
}

function navTarget(state, M, field, goal, me) {
  if (!goal || goal.kind === 'hold') return null;
  if (M.segFree(me.x, me.y, goal.x, goal.y)) {
    if (d2(me.x, me.y, goal.x, goal.y) < 20 * 20) return null;
    return { x: goal.x, y: goal.y };
  }
  var gc = nearestFree(M, goal.x, goal.y);
  var sc = nearestFree(M, me.x, me.y);
  var path = extractPath(M, field, sc[0], sc[1], gc[0], gc[1]);
  if (!path || !path.length) return { x: goal.x, y: goal.y };

  var tx = goal.x, ty = goal.y;
  for (var i = 0; i < path.length; i++) {
    var cx = (path[i][0] + 0.5) * M.cell, cy = (path[i][1] + 0.5) * M.cell;
    if (!M.segFree(me.x, me.y, cx, cy)) {
      if (i > 0) { tx = (path[i - 1][0] + 0.5) * M.cell; ty = (path[i - 1][1] + 0.5) * M.cell; }
      else { tx = cx; ty = cy; }
      return { x: tx, y: ty };
    }
  }
  return { x: goal.x, y: goal.y };
}

function getField(state, M, me) {
  var c = nearestFree(M, me.x, me.y);
  var key = c[1] * M.cols + c[0];
  if (!MEM.field || MEM.fieldKey !== key || state.frame - MEM.fieldFrame >= 10 ||
      state.frame < MEM.fieldFrame) {
    MEM.field = bfsFrom(M, c[0], c[1]);
    MEM.fieldKey = key;
    MEM.fieldFrame = state.frame;
  }
  return MEM.field;
}

/* ------------------------------------------------------------------ *
 *  主逻辑
 * ------------------------------------------------------------------ */

function aiCore(state) {
  var me = state.you;
  if (!me || !me.alive) return NOOP();
  var frame = state.frame;

  if (!MEM || MEM.round !== state.round) { MEM = newMem(); MEM.round = state.round; }
  if (!MEM.map) MEM.map = buildMap(state);
  var M = MEM.map;
  var walls = (state.arena && state.arena.walls) || [];

  updateEnemyHist(state);

  /* ---- 卡死检测 ---- */
  MEM.posHist.push({ f: frame, x: me.x, y: me.y });
  while (MEM.posHist.length > 2 && frame - MEM.posHist[0].f > 80) MEM.posHist.shift();

  var stuckNow = false;
  if (MEM.posHist.length > 4) {
    var h0 = MEM.posHist[0];
    if (frame - h0.f >= 52 && d2(h0.x, h0.y, me.x, me.y) < 13 * 13) stuckNow = true;
  }
  if (stuckNow && frame > MEM.unstuckUntil + 24) {
    MEM.stuckCount++;
    if (MEM.stuckCount >= 2) {
      MEM.unstuckUntil = frame + 40;
      MEM.unstuckDir = (MEM.stuckCount % 2 === 0) ? 1 : -1;
      MEM.fieldFrame = -9999;
      MEM.aimFrame = -9999;
      MEM.stuckCount = 0;
      MEM.posHist.length = 0;
      MEM.posHist.push({ f: frame, x: me.x, y: me.y });
    }
  } else if (!stuckNow) {
    MEM.stuckCount = Math.max(0, MEM.stuckCount - 0.5);
  }

  var ctx = makeCtx(state);
  var cfg = makeCfg(state, me);
  var act = NOOP();

  /* ---- 破片弹引爆分支（优先级最高，杜绝误爆） ---- */
  if (me.weapon && me.weapon.type === 'frag' && me.weapon.armed) {
    if (shouldDetonate(state, me)) { act.fire = true; MEM.lastFire = frame; }
    var fdef = navTarget(state, M, getField(state, M, me),
                         pickGoal(state, M, getField(state, M, me)), me);
    if (fdef) {
      applySteer(act, me, walls, Math.atan2(fdef.y - me.y, fdef.x - me.x), 0.16, 2.3, false);
    } else if (MEM.unstuckUntil > frame) {
      act.down = true;
      if (MEM.unstuckDir > 0) act.right = true; else act.left = true;
    }
    return act;
  }

  /* ---- 卡死脱困 ---- */
  if (frame < MEM.unstuckUntil) {
    act.down = true;
    if (MEM.unstuckDir > 0) act.right = true; else act.left = true;
    return act;
  }

  /* ---- 威胁评估 ---- */
  var threat = threatEval(state, M);

  /* ---- 瞄准缓存 ---- */
  var aimAng = null;
  if (!MEM.aimCache || frame - MEM.aimFrame >= 6 || frame < MEM.aimFrame) {
    MEM.aimCache = bestAim(state, ctx, cfg, me.angle);
    MEM.aimFrame = frame;
  }
  if (MEM.aimCache) aimAng = MEM.aimCache.angle;

  /* ---- 紧急躲弹 ---- */
  if (threat.danger >= 2) {
    applySteer(act, me, walls, threat.angle, 0.18, 2.9, false);
    if (freeFire(state, ctx, cfg, me)) { act.fire = true; MEM.lastFire = frame; }
    return act;
  }

  /* ---- 开火 ---- */
  if (aimAng !== null && threat.danger === 0) {
    if (Math.abs(normAng(aimAng - me.angle)) <= 0.14) {
      if (freeFire(state, ctx, cfg, me)) { act.fire = true; MEM.lastFire = frame; }
    }
  } else if (aimAng === null && freeFire(state, ctx, cfg, me)) {
    act.fire = true; MEM.lastFire = frame;
  }

  /* ---- 移动 ---- */
  var field = getField(state, M, me);
  var goal = pickGoal(state, M, field);
  var nav = navTarget(state, M, field, goal, me);

  var heading;
  if (threat.danger === 1) {
    heading = threat.angle;
  } else if (aimAng !== null) {
    heading = aimAng;
  } else if (nav) {
    heading = Math.atan2(nav.y - me.y, nav.x - me.x);
  } else {
    heading = me.angle;
  }

  applySteer(act, me, walls, heading, 0.11, 2.2, false);

  /* 近距离保持间距：面向目标但倒车拉开 */
  if (threat.danger === 0) {
    var nd = 1e9;
    for (var i = 0; i < ctx.tanks.length; i++) {
      var t = ctx.tanks[i];
      if (!t || t.isYou) continue;
      var dd = d2(t.x, t.y, me.x, me.y);
      if (dd < nd) nd = dd;
    }
    if (nd < 105 * 105 && !me.weapon) {
      var bx = me.x - Math.cos(me.angle) * 24;
      var by = me.y - Math.sin(me.angle) * 24;
      if (!hitW(walls, bx, by, 9.6)) { act.down = true; act.up = false; }
    }
  }

  return act;
}

/* ------------------------------------------------------------------ *
 *  对外入口
 * ------------------------------------------------------------------ */

function ai(state) {
  try {
    return aiCore(state);
  } catch (e) {
    try { if (MEM) MEM.lastFire = -9999; } catch (_) { }
    return NOOP();
  }
}
