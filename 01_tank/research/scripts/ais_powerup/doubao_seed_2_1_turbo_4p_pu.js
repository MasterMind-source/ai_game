function ai(state) {
  const PI = Math.PI;
  const TWO_PI = PI * 2;

  // 顶层记忆变量
  let lastRound = -1;
  let bfsData = null;
  let gridGraph = null;
  let enemyHistory = new Map();
  let currentPath = [];
  let lastTargetKey = null;
  let stuck = { x: 0, y: 0, frame: 0 };
  let nextFireFrame = 0;

  // 工具函数
  function normalizeAngle(a) {
    while (a > PI) a -= TWO_PI;
    while (a < -PI) a += TWO_PI;
    return a;
  }

  function dist(x1, y1, x2, y2) {
    return Math.hypot(x2 - x1, y2 - y1);
  }

  function pointToSegmentDist(px, py, x1, y1, x2, y2) {
    const dx = x2 - x1, dy = y2 - y1;
    const lenSq = dx * dx + dy * dy;
    if (lenSq === 0) return Math.hypot(px - x1, py - y1);
    let t = ((px - x1) * dx + (py - y1) * dy) / lenSq;
    t = Math.max(0, Math.min(1, t));
    return Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy));
  }

  function segmentRectIntersect(x1, y1, x2, y2, rx, ry, rw, rh) {
    if ((x1 < rx && x2 < rx) || (x1 > rx + rw && x2 > rx + rw) ||
        (y1 < ry && y2 < ry) || (y1 > ry + rh && y2 > ry + rh)) {
      return false;
    }
    const pointInRect = (x, y) => x >= rx && x <= rx + rw && y >= ry && y <= ry + rh;
    if (pointInRect(x1, y1) || pointInRect(x2, y2)) return true;

    const edges = [
      [rx, ry, rx + rw, ry],
      [rx, ry + rh, rx + rw, ry + rh],
      [rx, ry, rx, ry + rh],
      [rx + rw, ry, rx + rw, ry + rh]
    ];

    for (const [ex1, ey1, ex2, ey2] of edges) {
      const d1x = x2 - x1, d1y = y2 - y1;
      const d2x = ex2 - ex1, d2y = ey2 - ey1;
      const denom = d1x * d2y - d1y * d2x;
      if (denom === 0) continue;
      const t = ((ex1 - x1) * d2y - (ey1 - y1) * d2x) / denom;
      const s = ((ex1 - x1) * d1y - (ey1 - y1) * d1x) / denom;
      if (t >= 0 && t <= 1 && s >= 0 && s <= 1) return true;
    }
    return false;
  }

  function rayRectIntersect(ox, oy, dx, dy, rx, ry, rw, rh) {
    let tmin = -Infinity, tmax = Infinity;
    let nxMin = 0, nyMin = 0;

    if (Math.abs(dx) < 1e-9) {
      if (ox < rx || ox > rx + rw) return null;
    } else {
      let t1 = (rx - ox) / dx;
      let t2 = (rx + rw - ox) / dx;
      let nx = -1;
      if (t1 > t2) { [t1, t2] = [t2, t1]; nx = 1; }
      if (t1 > tmin) { tmin = t1; nxMin = nx; nyMin = 0; }
      if (t2 < tmax) tmax = t2;
      if (tmin > tmax) return null;
    }

    if (Math.abs(dy) < 1e-9) {
      if (oy < ry || oy > ry + rh) return null;
    } else {
      let t1 = (ry - oy) / dy;
      let t2 = (ry + rh - oy) / dy;
      let ny = -1;
      if (t1 > t2) { [t1, t2] = [t2, t1]; ny = 1; }
      if (t1 > tmin) { tmin = t1; nxMin = 0; nyMin = ny; }
      if (t2 < tmax) tmax = t2;
      if (tmin > tmax) return null;
    }

    if (tmin < 0) return null;
    return {
      t: tmin,
      x: ox + dx * tmin,
      y: oy + dy * tmin,
      nx: nxMin,
      ny: nyMin
    };
  }

  function isSegmentPassable(x1, y1, x2, y2, walls, margin) {
    for (const w of walls) {
      const rx = w.x - margin;
      const ry = w.y - margin;
      const rw = w.w + margin * 2;
      const rh = w.h + margin * 2;
      if (segmentRectIntersect(x1, y1, x2, y2, rx, ry, rw, rh)) {
        return false;
      }
    }
    return true;
  }

  function buildGridGraph(cols, rows, cell, walls, margin) {
    const graph = new Map();
    for (let gx = 0; gx < cols; gx++) {
      for (let gy = 0; gy < rows; gy++) {
        const key = gx * 100 + gy;
        const cx = gx * cell + cell / 2;
        const cy = gy * cell + cell / 2;
        let centerBlocked = false;
        for (const w of walls) {
          if (cx >= w.x - margin && cx <= w.x + w.w + margin &&
              cy >= w.y - margin && cy <= w.y + w.h + margin) {
            centerBlocked = true;
            break;
          }
        }
        if (centerBlocked) {
          graph.set(key, []);
          continue;
        }
        const neighbors = [];
        const dirs = [[1, 0], [-1, 0], [0, 1], [0, -1]];
        for (const [dx, dy] of dirs) {
          const ngx = gx + dx, ngy = gy + dy;
          if (ngx < 0 || ngx >= cols || ngy < 0 || ngy >= rows) continue;
          const ncx = ngx * cell + cell / 2;
          const ncy = ngy * cell + cell / 2;
          if (isSegmentPassable(cx, cy, ncx, ncy, walls, margin)) {
            neighbors.push(ngx * 100 + ngy);
          }
        }
        graph.set(key, neighbors);
      }
    }
    return graph;
  }

  function keyToIdx(key, cols) {
    const gx = Math.floor(key / 100);
    const gy = key % 100;
    return gy * cols + gx;
  }

  function bfs(startKey, graph, cols, rows) {
    const total = cols * rows;
    const dist = new Uint16Array(total).fill(65535);
    const parent = new Uint16Array(total).fill(65535);
    const queue = [];
    let head = 0;

    const startIdx = keyToIdx(startKey, cols);
    dist[startIdx] = 0;
    queue.push(startKey);

    while (head < queue.length) {
      const curKey = queue[head++];
      const curIdx = keyToIdx(curKey, cols);
      const neighbors = graph.get(curKey) || [];
      for (const nKey of neighbors) {
        const nIdx = keyToIdx(nKey, cols);
        if (dist[nIdx] === 65535) {
          dist[nIdx] = dist[curIdx] + 1;
          parent[nIdx] = curKey;
          queue.push(nKey);
        }
      }
    }
    return { dist, parent };
  }

  function getPath(startKey, targetKey, bfsRes, cols, cell) {
    const startIdx = keyToIdx(startKey, cols);
    const targetIdx = keyToIdx(targetKey, cols);
    if (bfsRes.dist[targetIdx] === 65535) return null;

    const path = [];
    let curKey = targetKey;
    while (curKey !== startKey) {
      const gx = Math.floor(curKey / 100);
      const gy = curKey % 100;
      path.push({ x: gx * cell + cell / 2, y: gy * cell + cell / 2 });
      const curIdx = keyToIdx(curKey, cols);
      curKey = bfsRes.parent[curIdx];
      if (curKey === 65535) break;
    }
    path.reverse();
    return path;
  }

  function optimizePath(path, walls, margin) {
    if (path.length <= 2) return path;
    const optimized = [path[0]];
    let i = 0;
    while (i < path.length - 1) {
      let j = path.length - 1;
      while (j > i + 1) {
        if (isSegmentPassable(path[i].x, path[i].y, path[j].x, path[j].y, walls, margin)) {
          break;
        }
        j--;
      }
      optimized.push(path[j]);
      i = j;
    }
    return optimized;
  }

  function predictBullet(bullet, walls, maxFrames, maxBounces) {
    const segments = [];
    let x = bullet.x, y = bullet.y;
    let vx = bullet.vx, vy = bullet.vy;
    let remaining = maxFrames;
    let bounces = 0;
    let tStart = 0;
    const r = bullet.r;

    while (remaining > 0 && bounces <= maxBounces) {
      let nearestHit = null;
      let nearestT = remaining;

      for (const w of walls) {
        const rx = w.x - r;
        const ry = w.y - r;
        const rw = w.w + 2 * r;
        const rh = w.h + 2 * r;

        const dx = vx, dy = vy;
        let tmin = -Infinity, tmax = Infinity;

        if (Math.abs(dx) < 1e-9) {
          if (x < rx || x > rx + rw) continue;
        } else {
          let t1 = (rx - x) / dx;
          let t2 = (rx + rw - x) / dx;
          if (t1 > t2) [t1, t2] = [t2, t1];
          if (t1 > tmin) tmin = t1;
          if (t2 < tmax) tmax = t2;
          if (tmin > tmax) continue;
        }

        if (Math.abs(dy) < 1e-9) {
          if (y < ry || y > ry + rh) continue;
        } else {
          let t1 = (ry - y) / dy;
          let t2 = (ry + rh - y) / dy;
          if (t1 > t2) [t1, t2] = [t2, t1];
          if (t1 > tmin) tmin = t1;
          if (t2 < tmax) tmax = t2;
          if (tmin > tmax) continue;
        }

        if (tmin > 0.01 && tmin < nearestT) {
          nearestT = tmin;
          const hitX = x + vx * tmin;
          const hitY = y + vy * tmin;
          let nx = 0, ny = 0;
          if (Math.abs(hitX - w.x) < r + 0.1) nx = -1;
          else if (Math.abs(hitX - (w.x + w.w)) < r + 0.1) nx = 1;
          else if (Math.abs(hitY - w.y) < r + 0.1) ny = -1;
          else if (Math.abs(hitY - (w.y + w.h)) < r + 0.1) ny = 1;
          nearestHit = { t: tmin, x: hitX, y: hitY, nx, ny };
        }
      }

      const tEnd = tStart + nearestT;
      const endX = x + vx * nearestT;
      const endY = y + vy * nearestT;
      segments.push({ x1: x, y1: y, x2: endX, y2: endY, t1: tStart, t2: tEnd });

      if (!nearestHit) break;

      if (nearestHit.nx !== 0) vx = -vx;
      if (nearestHit.ny !== 0) vy = -vy;

      x = nearestHit.x + nearestHit.nx * 0.1;
      y = nearestHit.y + nearestHit.ny * 0.1;
      remaining -= nearestT;
      tStart = tEnd;
      bounces++;
    }
    return segments;
  }

  function simulateLaser(you, tanks, walls, maxBounces, maxRange, hitDist) {
    let ox = you.x, oy = you.y;
    let dx = Math.cos(you.angle), dy = Math.sin(you.angle);
    let remainingRange = maxRange;
    let bounces = 0;
    let firstHit = null;
    let firstHitDist = Infinity;

    while (remainingRange > 0 && bounces <= maxBounces) {
      let nearestWall = null;
      let nearestWallT = remainingRange;

      for (const w of walls) {
        const hit = rayRectIntersect(ox, oy, dx, dy, w.x, w.y, w.w, w.h);
        if (hit && hit.t < nearestWallT) {
          nearestWallT = hit.t;
          nearestWall = hit;
        }
      }

      for (const t of tanks) {
        if (!t.alive) continue;
        if (bounces === 0 && t.isYou) continue;
        const tx = t.x - ox, ty = t.y - oy;
        const tProj = tx * dx + ty * dy;
        if (tProj < 0 || tProj > nearestWallT) continue;
        const perpDist = Math.abs(tx * dy - ty * dx);
        if (perpDist < hitDist && tProj < firstHitDist) {
          firstHitDist = tProj;
          firstHit = t;
        }
      }

      if (firstHit) return firstHit;
      if (!nearestWall || nearestWallT >= remainingRange) break;

      const nx = nearestWall.nx, ny = nearestWall.ny;
      const dot = dx * nx + dy * ny;
      dx = dx - 2 * dot * nx;
      dy = dy - 2 * dot * ny;

      ox = nearestWall.x + nx * 0.1;
      oy = nearestWall.y + ny * 0.1;
      remainingRange -= nearestWallT;
      bounces++;
    }
    return firstHit;
  }

  function calculateLeadAngle(sx, sy, ex, ey, evx, evy, bulletSpeed) {
    const dx = ex - sx, dy = ey - sy;
    const a = evx * evx + evy * evy - bulletSpeed * bulletSpeed;
    const b = 2 * (dx * evx + dy * evy);
    const c = dx * dx + dy * dy;

    if (Math.abs(a) < 1e-9) {
      if (Math.abs(b) < 1e-9) return null;
      const t = -c / b;
      if (t <= 0) return null;
      return Math.atan2(ey + evy * t - sy, ex + evx * t - sx);
    }

    const disc = b * b - 4 * a * c;
    if (disc < 0) return null;
    const sqrtDisc = Math.sqrt(disc);
    const t1 = (-b - sqrtDisc) / (2 * a);
    const t2 = (-b + sqrtDisc) / (2 * a);

    let t = null;
    if (t1 > 0 && t2 > 0) t = Math.min(t1, t2);
    else if (t1 > 0) t = t1;
    else if (t2 > 0) t = t2;
    if (!t) return null;

    return Math.atan2(ey + evy * t - sy, ex + evx * t - sx);
  }

  // 主逻辑
  const frame = state.frame;
  const round = state.round;
  const you = state.you;
  const env = state.env;
  const arena = state.arena;
  const walls = arena.walls;
  const tanks = state.tanks;
  const bullets = state.bullets;
  const pickups = state.pickups;
  const tankR = env.tankR;
  const powerups = env.powerups;

  // 换轮重置
  if (round !== lastRound) {
    lastRound = round;
    bfsData = null;
    gridGraph = null;
    enemyHistory.clear();
    currentPath = [];
    lastTargetKey = null;
    stuck = { x: you.x, y: you.y, frame: frame };
    nextFireFrame = 0;
  }

  const action = { up: false, down: false, left: false, right: false, fire: false };
  if (!you.alive) return action;

  const cell = env.cell;
  const cols = Math.floor(arena.width / cell);
  const rows = Math.floor(arena.height / cell);

  if (!gridGraph) {
    gridGraph = buildGridGraph(cols, rows, cell, walls, tankR);
  }

  const myGx = Math.floor(you.x / cell);
  const myGy = Math.floor(you.y / cell);
  const myKey = myGx * 100 + myGy;

  // 卡死检测
  if (frame - stuck.frame >= 60) {
    const d = dist(you.x, you.y, stuck.x, stuck.y);
    if (d < 12) {
      currentPath = [];
      lastTargetKey = null;
      action.down = true;
      action.left = true;
    }
    stuck.x = you.x;
    stuck.y = you.y;
    stuck.frame = frame;
  }

  // 敌人速度估算
  const enemies = tanks.filter(t => !t.isYou && t.alive);
  const aliveIds = new Set(enemies.map(t => t.id));
  for (const id of enemyHistory.keys()) {
    if (!aliveIds.has(id)) enemyHistory.delete(id);
  }
  for (const t of enemies) {
    const hist = enemyHistory.get(t.id);
    let vx = 0, vy = 0;
    if (hist && frame > hist.frame) {
      const dt = frame - hist.frame;
      vx = (t.x - hist.x) / dt;
      vy = (t.y - hist.y) / dt;
    }
    enemyHistory.set(t.id, { x: t.x, y: t.y, frame: frame, vx, vy });
  }

  // 威胁检测
  let maxDanger = 0;
  let nearestHitTime = Infinity;
  let dangerDir = 0;

  const maxPredictFrames = 60;
  const maxBounces = 2;

  for (const b of bullets) {
    let isSafe = false;
    if (b.owner === you.id) {
      if (b.kind === 'normal' && b.age < env.selfSafe) isSafe = true;
      else if (b.kind === 'frag' && b.age < env.selfSafe) isSafe = true;
      else if (b.kind === 'shotgun' && b.age < powerups.shotgunSelfSafe) isSafe = true;
      else if (b.kind === 'homing' && b.age < powerups.homingArmAge) isSafe = true;
    }
    if (isSafe) continue;

    const segments = predictBullet(b, walls, maxPredictFrames, maxBounces);
    let hitTime = Infinity;

    for (const seg of segments) {
      const d = pointToSegmentDist(you.x, you.y, seg.x1, seg.y1, seg.x2, seg.y2);
      if (d < tankR + b.r + 2) {
        const dx = seg.x2 - seg.x1, dy = seg.y2 - seg.y1;
        const lenSq = dx * dx + dy * dy;
        let t = 0;
        if (lenSq > 0) {
          t = ((you.x - seg.x1) * dx + (you.y - seg.y1) * dy) / lenSq;
          t = Math.max(0, Math.min(1, t));
        }
        const time = seg.t1 + t * (seg.t2 - seg.t1);
        if (time < hitTime) hitTime = time;
      }
    }

    if (hitTime < nearestHitTime) {
      nearestHitTime = hitTime;
      dangerDir = Math.atan2(b.vy, b.vx) + PI;
    }

    let level = 0;
    if (b.kind === 'homing' && b.targetId === you.id) level = 4;
    else if (b.kind === 'shrapnel') level = 3;
    else if (b.kind === 'shotgun') level = 2;
    else level = 1;

    if (hitTime < 30) level = Math.min(4, level + 1);
    if (hitTime < 15) level = Math.min(4, level + 1);
    if (level > maxDanger) maxDanger = level;
  }

  // 躲弹逻辑
  let needDodge = maxDanger >= 2 && nearestHitTime < 45;
  let targetAngle = you.angle;
  let moveForward = true;

  if (needDodge) {
    const leftDir = normalizeAngle(dangerDir + PI / 2);
    const rightDir = normalizeAngle(dangerDir - PI / 2);
    const checkDist = 60;

    const checkDir = (dir) => {
      const tx = you.x + Math.cos(dir) * checkDist;
      const ty = you.y + Math.sin(dir) * checkDist;
      if (tx < tankR || tx > arena.width - tankR || ty < tankR || ty > arena.height - tankR) return false;
      return isSegmentPassable(you.x, you.y, tx, ty, walls, tankR);
    };

    const leftOk = checkDir(leftDir);
    const rightOk = checkDir(rightDir);

    if (leftOk && rightOk) targetAngle = leftDir;
    else if (leftOk) targetAngle = leftDir;
    else if (rightOk) targetAngle = rightDir;
    else {
      const fOk = checkDir(you.angle);
      const bOk = checkDir(normalizeAngle(you.angle + PI));
      if (fOk) targetAngle = you.angle;
      else if (bOk) targetAngle = normalizeAngle(you.angle + PI);
      else targetAngle = leftDir;
    }

    const angleDiff = normalizeAngle(targetAngle - you.angle);
    if (Math.abs(angleDiff) > 0.15) {
      action.right = angleDiff > 0;
      action.left = angleDiff < 0;
    }
    action.up = true;

    if (maxDanger >= 3) return action;
  }

  // 武器与攻击逻辑
  const weapon = you.weapon;
  let wantFire = false;
  let aimAngle = null;

  let nearestEnemy = null;
  let nearestEnemyDist = Infinity;
  let nearestEnemyVx = 0, nearestEnemyVy = 0;
  for (const t of enemies) {
    const d = dist(you.x, you.y, t.x, t.y);
    if (d < nearestEnemyDist) {
      nearestEnemyDist = d;
      nearestEnemy = t;
      const hist = enemyHistory.get(t.id);
      nearestEnemyVx = hist ? hist.vx : 0;
      nearestEnemyVy = hist ? hist.vy : 0;
    }
  }

  if (weapon) {
    if (weapon.type === 'laser') {
      if (frame >= nextFireFrame) {
        const hit = simulateLaser(you, tanks, walls, powerups.laserMaxBounces, powerups.laserMaxRange, powerups.laserHitDist);
        if (hit && !hit.isYou) wantFire = true;
      }
    } else if (weapon.type === 'frag') {
      if (!weapon.armed) {
        if (frame >= nextFireFrame && nearestEnemy) {
          const bulletSpeed = powerups.fragSpeed + 0.35 * Math.hypot(you.vx, you.vy);
          const leadAngle = calculateLeadAngle(you.x, you.y, nearestEnemy.x, nearestEnemy.y, nearestEnemyVx, nearestEnemyVy, bulletSpeed);
          if (leadAngle !== null) {
            aimAngle = leadAngle;
            const diff = normalizeAngle(leadAngle - you.angle);
            if (Math.abs(diff) < 0.2) wantFire = true;
          }
        }
      } else {
        let fragBullet = null;
        for (const b of bullets) {
          if (b.owner === you.id && b.kind === 'frag') {
            fragBullet = b;
            break;
          }
        }
        if (fragBullet && weapon.armAge >= powerups.fragDetonateMinAge) {
          const distToMe = dist(you.x, you.y, fragBullet.x, fragBullet.y);
          let minEnemyDist = Infinity;
          for (const t of enemies) {
            minEnemyDist = Math.min(minEnemyDist, dist(fragBullet.x, fragBullet.y, t.x, t.y));
          }
          if (distToMe > 60 && (minEnemyDist < 50 || fragBullet.life - fragBullet.age < 20)) {
            wantFire = true;
          }
        }
        wantFire = wantFire && !!fragBullet;
      }
    } else if (weapon.type === 'homing') {
      if (frame >= nextFireFrame && nearestEnemy) {
        const targetA = Math.atan2(nearestEnemy.y - you.y, nearestEnemy.x - you.x);
        const diff = normalizeAngle(targetA - you.angle);
        if (Math.abs(diff) < 0.3) wantFire = true;
        else aimAngle = targetA;
      }
    } else if (weapon.type === 'shotgun') {
      if (frame >= nextFireFrame && nearestEnemy && nearestEnemyDist < 180) {
        const leadAngle = calculateLeadAngle(you.x, you.y, nearestEnemy.x, nearestEnemy.y, nearestEnemyVx, nearestEnemyVy, powerups.shotgunSpeed);
        if (leadAngle !== null) {
          aimAngle = leadAngle;
          const diff = normalizeAngle(leadAngle - you.angle);
          if (Math.abs(diff) < 0.25) {
            const checkX = you.x + Math.cos(you.angle) * 50;
            const checkY = you.y + Math.sin(you.angle) * 50;
            const hasNearWall = !isSegmentPassable(you.x, you.y, checkX, checkY, walls, tankR);
            if (!hasNearWall || nearestEnemyDist < 80) wantFire = true;
          }
        }
      }
    }
  } else {
    if (frame >= nextFireFrame && you.bullets < env.bmax && nearestEnemy) {
      const bulletSpeed = env.bspd + 0.35 * Math.hypot(you.vx, you.vy);
      const leadAngle = calculateLeadAngle(you.x, you.y, nearestEnemy.x, nearestEnemy.y, nearestEnemyVx, nearestEnemyVy, bulletSpeed);
      if (leadAngle !== null) {
        aimAngle = leadAngle;
        const diff = normalizeAngle(leadAngle - you.angle);
        if (Math.abs(diff) < 0.15) {
          let blocked = false;
          const dx = Math.cos(leadAngle), dy = Math.sin(leadAngle);
          for (const w of walls) {
            const hit = rayRectIntersect(you.x, you.y, dx, dy, w.x, w.y, w.w, w.h);
            if (hit && hit.t < nearestEnemyDist - 10) {
              blocked = true;
              break;
            }
          }
          if (!blocked) wantFire = true;
        }
      }
    }
  }

  if (wantFire) {
    action.fire = true;
    if (weapon) {
      if (weapon.type === 'shotgun') nextFireFrame = frame + powerups.shotgunCooldown;
      else if (weapon.type === 'frag' && !weapon.armed) nextFireFrame = frame + env.fcool;
      else if (weapon.type === 'laser' || weapon.type === 'homing') nextFireFrame = frame + env.fcool;
    } else {
      nextFireFrame = frame + env.fcool;
    }
  }

  // 移动寻路
  if (!needDodge) {
    let targetPos = null;
    let targetKey = null;

    if (nearestEnemy) {
      targetPos = { x: nearestEnemy.x, y: nearestEnemy.y };
      const tgx = Math.floor(nearestEnemy.x / cell);
      const tgy = Math.floor(nearestEnemy.y / cell);
      targetKey = tgx * 100 + tgy;
    } else {
      let bestPickup = null;
      let bestPickupDist = Infinity;
      for (const p of pickups) {
        const canPickup = (p.type === 'shield' && you.shield <= 0) || (!weapon && p.type !== 'shield');
        if (!canPickup) continue;
        const d = dist(you.x, you.y, p.x, p.y);
        if (d < bestPickupDist) {
          bestPickupDist = d;
          bestPickup = p;
        }
      }
      if (bestPickup) {
        targetPos = { x: bestPickup.x, y: bestPickup.y };
        const tgx = Math.floor(bestPickup.x / cell);
        const tgy = Math.floor(bestPickup.y / cell);
        targetKey = tgx * 100 + tgy;
      }
    }

    if (targetPos && targetKey !== undefined) {
      if (targetKey !== lastTargetKey || currentPath.length === 0) {
        const bfsRes = bfs(myKey, gridGraph, cols, rows);
        bfsData = bfsRes;
        const path = getPath(myKey, targetKey, bfsRes, cols, cell);
        if (path) {
          currentPath = optimizePath([{x: you.x, y: you.y}, ...path], walls, tankR);
          if (currentPath.length > 0 && dist(currentPath[0].x, currentPath[0].y, you.x, you.y) < 10) {
            currentPath.shift();
          }
          lastTargetKey = targetKey;
        } else {
          currentPath = [];
        }
      }

      if (aimAngle !== null && Math.abs(normalizeAngle(aimAngle - you.angle)) > 0.15) {
        targetAngle = aimAngle;
        moveForward = false;
      } else if (currentPath.length > 0) {
        const wp = currentPath[0];
        if (dist(you.x, you.y, wp.x, wp.y) < cell * 0.3) {
          currentPath.shift();
          if (currentPath.length > 0) {
            const nextWp = currentPath[0];
            targetAngle = Math.atan2(nextWp.y - you.y, nextWp.x - you.x);
            moveForward = true;
          }
        } else {
          targetAngle = Math.atan2(wp.y - you.y, wp.x - you.x);
          moveForward = true;
        }
      } else if (nearestEnemy) {
        targetAngle = Math.atan2(nearestEnemy.y - you.y, nearestEnemy.x - you.x);
        moveForward = true;
      }

      const angleDiff = normalizeAngle(targetAngle - you.angle);
      if (Math.abs(angleDiff) > 0.15) {
        action.right = angleDiff > 0;
        action.left = angleDiff < 0;
        if (Math.abs(angleDiff) > PI / 3) moveForward = false;
      }

      if (moveForward && !(action.left || action.right)) {
        action.up = true;
      } else if (moveForward) {
        action.up = true;
      }
    }
  }

  // 防撞墙
  if (action.up) {
    const checkDist = 15;
    const cx = you.x + Math.cos(you.angle) * checkDist;
    const cy = you.y + Math.sin(you.angle) * checkDist;
    if (cx < tankR || cx > arena.width - tankR || cy < tankR || cy > arena.height - tankR) {
      action.up = false;
    } else if (!isSegmentPassable(you.x, you.y, cx, cy, walls, tankR)) {
      action.up = false;
      action.left = true;
    }
  }

  return action;
}
