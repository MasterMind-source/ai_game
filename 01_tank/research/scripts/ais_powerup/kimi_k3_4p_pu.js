/* Tank Trouble V2 PowerUp AI — self-contained */
let MEM = {
  round: -1,
  gridKey: "",
  grid: null,
  hist: {},
  path: null, pathGoal: -1, pathIdx: 0, pathFrame: -999,
  sampleX: 0, sampleY: 0, sampleFrame: -999,
  stuck: 0, reverseUntil: 0,
  lastFire: -999, fragBlindUntil: -999,
  retreatUntil: 0
};

function _normA(a) { while (a > Math.PI) a -= Math.PI * 2; while (a < -Math.PI) a += Math.PI * 2; return a; }
function _d2(ax, ay, bx, by) { const dx = ax - bx, dy = ay - by; return dx * dx + dy * dy; }
function _d(ax, ay, bx, by) { return Math.sqrt(_d2(ax, ay, bx, by)); }

function _circleHitsWalls(x, y, r, walls) {
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    if (x + r <= w.x || x - r >= w.x + w.w || y + r <= w.y || y - r >= w.y + w.h) continue;
    const cx = x < w.x ? w.x : (x > w.x + w.w ? w.x + w.w : x);
    const cy = y < w.y ? w.y : (y > w.y + w.h ? w.y + w.h : y);
    const dx = x - cx, dy = y - cy;
    if (dx * dx + dy * dy < r * r) return true;
  }
  return false;
}

function _ptInWalls(x, y, walls) {
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    if (x >= w.x && x <= w.x + w.w && y >= w.y && y <= w.y + w.h) return true;
  }
  return false;
}

function _segHitsBox(x1, y1, x2, y2, bx, by, bw, bh) {
  let t0 = 0, t1 = 1;
  const dx = x2 - x1, dy = y2 - y1;
  const p = [-dx, dx, -dy, dy];
  const q = [x1 - bx, bx + bw - x1, y1 - by, by + bh - y1];
  for (let i = 0; i < 4; i++) {
    if (p[i] === 0) { if (q[i] < 0) return false; }
    else {
      const r = q[i] / p[i];
      if (p[i] < 0) { if (r > t1) return false; if (r > t0) t0 = r; }
      else { if (r < t0) return false; if (r < t1) t1 = r; }
    }
  }
  return true;
}

function _segHitsWalls(x1, y1, x2, y2, r, walls) {
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    if (_segHitsBox(x1, y1, x2, y2, w.x - r, w.y - r, w.w + 2 * r, w.h + 2 * r)) return true;
  }
  return false;
}

function _freeDir(x, y, dx, dy, dist, walls, r) {
  for (let s = 9; s <= dist; s += 9) {
    if (_circleHitsWalls(x + dx * s, y + dy * s, r, walls)) return false;
  }
  return true;
}

function _buildGrid(arena, env, walls) {
  const CELL = Math.max(16, Math.round((env.cell || 40) / 2));
  const gw = Math.max(1, Math.floor(arena.width / CELL));
  const gh = Math.max(1, Math.floor(arena.height / CELL));
  const n = gw * gh;
  const pass = new Uint8Array(n);
  const R = (env.tankR || 9) + 2;
  const cellX = function (i) { return i * CELL + CELL * 0.5; };
  const cellY = function (j) { return j * CELL + CELL * 0.5; };
  for (let j = 0; j < gh; j++) for (let i = 0; i < gw; i++) {
    pass[j * gw + i] = _circleHitsWalls(cellX(i), cellY(j), R, walls) ? 0 : 1;
  }
  const dxs = [1, 1, 0, -1, -1, -1, 0, 1];
  const dys = [0, -1, -1, -1, 0, 1, 1, 1];
  const link = new Uint8Array(n * 8);
  for (let j = 0; j < gh; j++) for (let i = 0; i < gw; i++) {
    const idx = j * gw + i;
    if (!pass[idx]) continue;
    for (let k = 0; k < 8; k++) {
      const ni = i + dxs[k], nj = j + dys[k];
      if (ni < 0 || nj < 0 || ni >= gw || nj >= gh) continue;
      const nidx = nj * gw + ni;
      if (!pass[nidx]) continue;
      if (k % 2 === 1) {
        const o1 = j * gw + ni, o2 = nj * gw + i;
        if (!pass[o1] || !pass[o2]) continue;
      }
      if (_segHitsWalls(cellX(i), cellY(j), cellX(ni), cellY(nj), R, walls)) continue;
      link[idx * 8 + k] = 1;
    }
  }
  return { CELL: CELL, gw: gw, gh: gh, n: n, pass: pass, link: link, dxs: dxs, dys: dys, cellX: cellX, cellY: cellY };
}

function _bfsGrid(G, start) {
  const n = G.n;
  const dist = new Int32Array(n).fill(-1);
  const par = new Int32Array(n).fill(-1);
  if (start < 0 || start >= n || !G.pass[start]) return { dist: dist, par: par };
  const q = new Int32Array(n);
  let head = 0, tail = 0;
  dist[start] = 0; q[tail++] = start;
  while (head < tail) {
    const cur = q[head++];
    const ci = cur % G.gw, cj = (cur / G.gw) | 0;
    const nd = dist[cur] + 1;
    for (let k = 0; k < 8; k++) {
      if (!G.link[cur * 8 + k]) continue;
      const ni = ci + G.dxs[k], nj = cj + G.dys[k];
      const nidx = nj * G.gw + ni;
      if (dist[nidx] !== -1) continue;
      dist[nidx] = nd; par[nidx] = cur; q[tail++] = nidx;
    }
  }
  return { dist: dist, par: par };
}

function _reconstruct(par, goal) {
  const path = [];
  let cur = goal, guard = 0;
  while (cur !== -1 && guard++ < 3000) { path.push(cur); cur = par[cur]; }
  path.reverse();
  return path;
}

function _snapCell(G, x, y) {
  let i = Math.floor(x / G.CELL), j = Math.floor(y / G.CELL);
  if (i < 0) i = 0; if (j < 0) j = 0;
  if (i >= G.gw) i = G.gw - 1; if (j >= G.gh) j = G.gh - 1;
  if (G.pass[j * G.gw + i]) return j * G.gw + i;
  for (let rad = 1; rad <= 4; rad++) {
    let best = -1, bd = 1e18;
    for (let dj = -rad; dj <= rad; dj++) for (let di = -rad; di <= rad; di++) {
      const ni = i + di, nj = j + dj;
      if (ni < 0 || nj < 0 || ni >= G.gw || nj >= G.gh) continue;
      const idx = nj * G.gw + ni;
      if (!G.pass[idx]) continue;
      const dd = _d2(G.cellX(ni), G.cellY(nj), x, y);
      if (dd < bd) { bd = dd; best = idx; }
    }
    if (best >= 0) return best;
  }
  return -1;
}

function _simBullet(b, tx, ty, frames, walls) {
  let x = b.x, y = b.y, vx = b.vx || 0, vy = b.vy || 0;
  const r = b.r || 3;
  let best = 1e18, bestT = 0, bx = x, by = y, bvx = vx, bvy = vy;
  const sub = 2;
  for (let f = 0; f < frames; f++) {
    for (let s = 0; s < sub; s++) {
      const nx = x + vx / sub, ny = y + vy / sub;
      const hx = _circleHitsWalls(nx, y, r, walls);
      const hy = _circleHitsWalls(x, ny, r, walls);
      if (hx && hy) { vx = -vx; vy = -vy; }
      else if (hx) { vx = -vx; }
      else if (hy) { vy = -vy; }
      else { x = nx; y = ny; }
    }
    const dd = _d2(x, y, tx, ty);
    if (dd < best) { best = dd; bestT = f; bx = x; by = y; bvx = vx; bvy = vy; }
    if (best < 9) break;
  }
  return { minD: Math.sqrt(best), t: bestT, bx: bx, by: by, bvx: bvx, bvy: bvy };
}

function _traceLaser(sx, sy, ang, walls, tanks, maxB, maxRange, hitDist) {
  let dx = Math.cos(ang), dy = Math.sin(ang);
  let x = sx + dx * 12, y = sy + dy * 12;
  let traveled = 0, bounces = 0, selfHit = false, hitId = null;
  const step = 1.2;
  const hd2 = hitDist * hitDist;
  for (let iter = 0; iter < 900; iter++) {
    if (traveled > maxRange || bounces > maxB) break;
    const nx = x + dx * step, ny = y + dy * step;
    const wx = _ptInWalls(nx, y, walls);
    const wy = _ptInWalls(x, ny, walls);
    if (wx && wy) { dx = -dx; dy = -dy; bounces++; continue; }
    if (wx) { dx = -dx; bounces++; continue; }
    if (wy) { dy = -dy; bounces++; continue; }
    x = nx; y = ny; traveled += step;
    for (let i = 0; i < tanks.length; i++) {
      const t = tanks[i];
      if (!t || !t.alive) continue;
      if (_d2(x, y, t.x, t.y) < hd2) {
        if (t.isYou) { if (bounces >= 1) selfHit = true; }
        else if (hitId === null) hitId = t.id;
      }
    }
    if (hitId !== null) break;
    if (selfHit) break;
  }
  return { selfHit: selfHit, hitId: hitId };
}

function _think(state, out) {
  const you = state.you;
  if (!you || you.alive === false) return;
  const env = state.env || {};
  const arena = state.arena || { width: 720, height: 480, walls: [] };
  const walls = arena.walls || [];
  const frame = state.frame || 0;
  const PU = (env.powerupsEnabled && env.powerups) ? env.powerups : null;
  const myR = env.tankR || 9;
  const px = you.x, py = you.y, ang = you.angle;

  /* ---------- round reset ---------- */
  if (MEM.round !== state.round) {
    MEM.round = state.round;
    MEM.hist = {};
    MEM.path = null; MEM.pathGoal = -1; MEM.pathIdx = 0; MEM.pathFrame = -999;
    MEM.sampleX = px; MEM.sampleY = py; MEM.sampleFrame = frame;
    MEM.stuck = 0; MEM.reverseUntil = 0;
    MEM.lastFire = -999; MEM.fragBlindUntil = -999;
    MEM.retreatUntil = 0;
  }

  /* ---------- grid ---------- */
  const gkey = state.round + "|" + arena.width + "|" + arena.height + "|" + walls.length + "|" + (env.cell || 40);
  if (MEM.gridKey !== gkey) {
    MEM.grid = _buildGrid(arena, env, walls);
    MEM.gridKey = gkey;
  }
  const G = MEM.grid;

  /* ---------- enemies ---------- */
  const enemies = [];
  const tanksArr = state.tanks || [];
  for (let i = 0; i < tanksArr.length; i++) {
    const t = tanksArr[i];
    if (!t || t.isYou || !t.alive) continue;
    let h = MEM.hist[t.id];
    if (!h) { h = { x: t.x, y: t.y, f: frame, vx: 0, vy: 0 }; MEM.hist[t.id] = h; }
    else {
      const dt = frame - h.f;
      if (dt > 0 && dt <= 30) { h.vx = (t.x - h.x) / dt; h.vy = (t.y - h.y) / dt; }
      else if (dt > 30) { h.vx = 0; h.vy = 0; }
      h.x = t.x; h.y = t.y; h.f = frame;
    }
    enemies.push({ t: t, vx: h.vx, vy: h.vy });
  }

  /* ---------- BFS from self ---------- */
  const startCell = _snapCell(G, px, py);
  let dist = null, par = null;
  if (startCell >= 0) { const r = _bfsGrid(G, startCell); dist = r.dist; par = r.par; }

  /* ---------- threat scan ---------- */
  const bl = state.bullets || [];
  const threats = [];
  let simCount = 0;
  for (let i = 0; i < bl.length && simCount < 8; i++) {
    const b = bl[i];
    if (b.owner === you.id && (b.age || 0) < 14) continue;
    const ddx = px - b.x, ddy = py - b.y;
    const dd = Math.hypot(ddx, ddy);
    if (dd > 240) continue;
    const br = b.r || 3;
    const hitR = myR + br;
    const sp = Math.hypot(b.vx, b.vy) || 1;
    const closing = (b.vx * ddx + b.vy * ddy) / sp;
    if (closing < -8 && dd > 70) continue;
    simCount++;
    const sim = _simBullet(b, px, py, 36, walls);
    if (sim.minD < hitR + 10 && sim.t <= 34) {
      threats.push({
        minD: sim.minD, t: sim.t, bx: sim.bx, by: sim.by, bvx: sim.bvx, bvy: sim.bvy,
        score: (hitR + 10 - sim.minD) / (sim.t + 3)
      });
    }
  }
  threats.sort(function (a, b) { return b.score - a.score; });

  let escapeX = null, escapeY = null;
  if (threats.length > 0) {
    const th = threats[0];
    const sp = Math.hypot(th.bvx, th.bvy) || 1;
    const ux = th.bvx / sp, uy = th.bvy / sp;
    let nx = -uy, ny = ux;
    const rx = px - th.bx, ry = py - th.by;
    if (nx * rx + ny * ry < 0) { nx = -nx; ny = -ny; }
    let ax = rx, ay = ry;
    const al = Math.hypot(ax, ay) || 1;
    ax /= al; ay /= al;
    let ex = nx * 0.85 + ax * 0.55, ey = ny * 0.85 + ay * 0.55;
    const el = Math.hypot(ex, ey) || 1;
    ex /= el; ey /= el;
    if (!_freeDir(px, py, ex, ey, 52, walls, myR)) {
      ex = -nx; ey = -ny;
      if (!_freeDir(px, py, ex, ey, 52, walls, myR)) { ex = -ux; ey = -uy; }
    }
    escapeX = px + ex * 72;
    escapeY = py + ey * 72;
  } else {
    /* homing missile locked on us */
    for (let i = 0; i < bl.length; i++) {
      const b = bl[i];
      if (b.kind !== 'homing' || b.owner === you.id) continue;
      if (b.targetId !== you.id) continue;
      const dd = _d(px, py, b.x, b.y);
      if (dd > 230) continue;
      let ex = (px - b.x) / (dd || 1), ey = (py - b.y) / (dd || 1);
      if (!_freeDir(px, py, ex, ey, 52, walls, myR)) {
        const sp = Math.hypot(b.vx, b.vy) || 1;
        ex = -(b.vy / sp); ey = (b.vx / sp);
        if (!_freeDir(px, py, ex, ey, 52, walls, myR)) { ex = -ex; ey = -ey; }
      }
      escapeX = px + ex * 72; escapeY = py + ey * 72;
      break;
    }
  }

  /* ---------- aim target ---------- */
  let bestT = null, bestScore = 1e18, bestVis = false;
  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    const d = _d(px, py, e.t.x, e.t.y);
    const vis = !_segHitsWalls(px, py, e.t.x, e.t.y, 3, walls);
    const sc = d + (vis ? 0 : 280);
    if (sc < bestScore) { bestScore = sc; bestT = e; bestVis = vis; }
  }
  let aimDist = 1e18, aimX = px, aimY = py, aimErr = Math.PI;
  if (bestT) {
    aimDist = _d(px, py, bestT.t.x, bestT.t.y);
    const lead = Math.min(18, aimDist / 3.2);
    aimX = bestT.t.x + bestT.vx * lead;
    aimY = bestT.t.y + bestT.vy * lead;
    aimErr = Math.abs(_normA(Math.atan2(aimY - py, aimX - px) - ang));
  }

  const muzzleX = px + Math.cos(ang) * 14, muzzleY = py + Math.sin(ang) * 14;
  const muzzleClear = !_segHitsWalls(muzzleX, muzzleY,
    muzzleX + Math.cos(ang) * 30, muzzleY + Math.sin(ang) * 30, 3.5, walls);
  const canShootMuzzle = muzzleClear || (bestT !== null && aimDist < 55);

  /* ---------- weapon / fire decision ---------- */
  const w = you.weapon || null;
  let fireNow = false;
  let weaponBusy = false;

  if (w && w.type === 'frag') {
    weaponBusy = true;
    if (w.armed === true) {
      let fb = null;
      for (let i = 0; i < bl.length; i++) {
        const b = bl[i];
        if (b.kind === 'frag' && b.owner === you.id) { fb = b; break; }
      }
      if (fb !== null && (w.armAge || 0) >= 8 && frame > MEM.fragBlindUntil) {
        const selfD = _d(fb.x, fb.y, px, py);
        let nearE = 1e18;
        for (let i = 0; i < enemies.length; i++) {
          const dd = _d(fb.x, fb.y, enemies[i].t.x, enemies[i].t.y);
          if (dd < nearE) nearE = dd;
        }
        if (nearE < 55 && selfD > 85 && nearE + 14 < selfD) fireNow = true;
      }
    } else {
      if (bestT !== null && bestVis && aimErr < 0.16 && aimDist > 32 && aimDist < 340 && canShootMuzzle) {
        fireNow = true;
        MEM.fragBlindUntil = frame + 26;
      }
    }
  } else if (w && w.type === 'laser') {
    weaponBusy = true;
    const res = _traceLaser(px, py, ang, walls, tanksArr,
      4, PU ? (PU.laserMaxRange || 900) : 900, PU ? (PU.laserHitDist || 11) : 11);
    if (res.hitId !== null && !res.selfHit) fireNow = true;
  } else if (w && w.type === 'homing') {
    weaponBusy = true;
    let ok = false;
    if (bestT !== null && bestVis && aimErr < 0.32 && aimDist > 40 && aimDist < 400 && canShootMuzzle) {
      if (dist) {
        const ec = _snapCell(G, bestT.t.x, bestT.t.y);
        if (ec >= 0 && dist[ec] >= 0 && dist[ec] <= 11) ok = true;
      } else ok = true;
    }
    if (ok) { fireNow = true; MEM.retreatUntil = frame + 90; }
  } else if (w && w.type === 'shotgun') {
    weaponBusy = true;
    if (bestT !== null && bestVis && aimErr < 0.18 && aimDist > 36 && aimDist < 250 && canShootMuzzle) {
      fireNow = true;
      MEM.retreatUntil = frame + 50;
    }
  }

  /* ---------- normal gun ---------- */
  if (!weaponBusy && w === null) {
    const nb = you.bullets || 0;
    if (nb < (env.bmax || 5) &&
        (frame - MEM.lastFire) >= 12 &&
        bestT !== null && bestVis &&
        aimErr < 0.10 && aimDist < 430 && canShootMuzzle) {
      fireNow = true;
      MEM.lastFire = frame;
    }
  }

  /* ---------- navigation goal ---------- */
  const enemyClose = bestT !== null && bestVis && aimDist < 240;
  let navPickup = null, navSteps = 1e18;
  if (PU && state.pickups && state.pickups.length && dist) {
    for (let i = 0; i < state.pickups.length; i++) {
      const p = state.pickups[i];
      if (!p) continue;
      if (w !== null && p.type !== 'shield') continue;
      if (p.type === 'shield' && (you.shield || 0) > 60) continue;
      const ci = _snapCell(G, p.x, p.y);
      if (ci < 0 || dist[ci] < 0) continue;
      const st = dist[ci] + _d(px, py, p.x, p.y) * 0.015;
      if (st < navSteps) { navSteps = st; navPickup = p; }
    }
  }

  const pickupPriority = enemyClose ? 2 : 12;
  let goalKind = 'none', navTX = px, navTY = py;

  if (escapeX !== null) {
    goalKind = 'escape'; navTX = escapeX; navTY = escapeY;
  } else if (navPickup && navSteps <= pickupPriority) {
    goalKind = 'pickup'; navTX = navPickup.x; navTY = navPickup.y;
  } else if (bestT !== null && bestVis && aimDist < 330) {
    goalKind = 'combat'; navTX = aimX; navTY = aimY;
  } else if (navPickup) {
    goalKind = 'pickup'; navTX = navPickup.x; navTY = navPickup.y;
  } else if (bestT !== null) {
    goalKind = 'combat'; navTX = bestT.t.x; navTY = bestT.t.y;
  }

  /* ---------- wall-following waypoint ---------- */
  let goalX = navTX, goalY = navTY, goalValid = false;
  if (goalKind === 'escape' || goalKind === 'combat') {
    goalX = navTX; goalY = navTY; goalValid = true;
    if (goalKind === 'combat' && aimDist < 62) goalValid = false;
  } else if (goalKind === 'pickup' && dist && startCell >= 0) {
    const gc = _snapCell(G, navTX, navTY);
    if (gc >= 0 && dist[gc] >= 0) {
      if (MEM.pathGoal !== gc || MEM.path === null || (frame - MEM.pathFrame) > 30) {
        MEM.path = _reconstruct(par, gc);
        MEM.pathGoal = gc; MEM.pathFrame = frame; MEM.pathIdx = 0;
      }
      const path = MEM.path;
      if (path && path.length > 0) {
        let idx = MEM.pathIdx | 0;
        if (idx >= path.length) idx = path.length - 1;
        while (idx < path.length - 1) {
          const c = path[idx];
          const cx = G.cellX(c % G.gw), cy = G.cellY((c / G.gw) | 0);
          if (_d2(px, py, cx, cy) < 256) idx++; else break;
        }
        let bestw = idx;
        const lim = Math.min(path.length - 1, idx + 6);
        for (let k = idx + 1; k <= lim; k++) {
          const c = path[k];
          const cx = G.cellX(c % G.gw), cy = G.cellY((c / G.gw) | 0);
          if (_segHitsWalls(px, py, cx, cy, myR + 2, walls)) break;
          bestw = k;
        }
        MEM.pathIdx = bestw;
        const c = path[bestw];
        goalX = G.cellX(c % G.gw); goalY = G.cellY((c / G.gw) | 0);
        goalValid = true;
        if (bestw === path.length - 1 && _d2(px, py, navTX, navTY) < 1600) { goalX = navTX; goalY = navTY; }
      } else { goalX = navTX; goalY = navTY; goalValid = true; }
    } else { goalX = navTX; goalY = navTY; goalValid = true; }
  }

  /* ---------- facing ---------- */
  let faceX = goalValid ? goalX : (bestT ? aimX : px + Math.cos(ang) * 100);
  let faceY = goalValid ? goalY : (bestT ? aimY : py + Math.sin(ang) * 100);
  if (goalKind === 'combat' && bestT !== null) { faceX = aimX; faceY = aimY; }

  const fdiff = _normA(Math.atan2(faceY - py, faceX - px) - ang);
  if (fdiff > 0.13) out.right = true;
  else if (fdiff < -0.13) out.left = true;

  /* ---------- throttle ---------- */
  const spd = Math.hypot(you.vx || 0, you.vy || 0);
  if (goalValid) {
    const gdx = goalX - px, gdy = goalY - py;
    const gdist = Math.hypot(gdx, gdy);
    const gdiff = _normA(Math.atan2(gdy, gdx) - ang);
    if (gdist > 14 && Math.abs(gdiff) < 0.9) {
      const look = 14 + spd * 7;
      const blocked = _circleHitsWalls(px + Math.cos(ang) * look, py + Math.sin(ang) * look, myR + 1, walls);
      if (blocked) out.down = true;
      else out.up = true;
    } else if (Math.abs(fdiff) > 1.0 && spd > 0.7) {
      out.down = true;
    }
    if (gdist < 26 && spd > 1.25) { out.up = false; out.down = true; }
  } else if (spd > 1.4) {
    out.down = true;
  }

  /* combat backoff */
  if (goalKind === 'combat' && aimDist < 58 && escapeX === null) {
    const behindFree = _freeDir(px, py, -Math.cos(ang), -Math.sin(ang), 30, walls, myR);
    if (behindFree) { out.up = false; out.down = true; }
  }

  /* ---------- stuck recovery ---------- */
  if (frame - MEM.sampleFrame >= 56) {
    const moved = _d(px, py, MEM.sampleX, MEM.sampleY);
    if (moved < 12) {
      MEM.stuck++; MEM.pathFrame = -999; MEM.pathGoal = -1;
      MEM.reverseUntil = frame + 24;
    } else MEM.stuck = 0;
    MEM.sampleX = px; MEM.sampleY = py; MEM.sampleFrame = frame;
  }
  if (frame < MEM.reverseUntil) {
    out.up = false;
    const behindFree = _freeDir(px, py, -Math.cos(ang), -Math.sin(ang), 34, walls, myR);
    out.down = behindFree;
    const lf = _freeDir(px, py, Math.cos(ang - Math.PI / 2), Math.sin(ang - Math.PI / 2), 34, walls, myR);
    const rt = _freeDir(px, py, Math.cos(ang + Math.PI / 2), Math.sin(ang + Math.PI / 2), 34, walls, myR);
    out.left = false; out.right = false;
    if (lf && !rt) out.left = true;
    else if (rt && !lf) out.right = true;
    else if (frame % 16 < 8) out.right = true;
    else out.left = true;
  }

  /* ---------- final fire gating ---------- */
  if (escapeX !== null) {
    if (!(w && w.type === 'laser' && fireNow)) fireNow = false;
  }
  if (fireNow && w && w.type === 'laser') { out.left = false; out.right = false; }
  if (fireNow && w && w.type === 'frag' && w.armed === true) { /* detonation: stop turning */ out.left = false; out.right = false; }

  out.fire = fireNow;
}

function ai(state) {
  const out = { up: false, down: false, left: false, right: false, fire: false };
  try { _think(state, out); } catch (e) { }
  return out;
}
