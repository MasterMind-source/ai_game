let tankTroubleMemory;

function ai(state) {
  const you = state.you;
  const env = state.env;
  const enemy = state.tanks.find(tank => tank.alive && !tank.isYou && tank.id !== you.id);
  const idle = { forward: false, backward: false, left: false, right: false, fire: false };
  if (!you.alive) return idle;

  const frame = state.frame;
  const block = env.aiEvery;
  const planFrames = block * 4;
  const dangerFrames = planFrames + 8;
  const shotFrames = 116;
  const hitRadius = 12;
  const bulletRadius = 2.5;
  const pi = Math.PI;
  const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
  const angleDelta = (a, b) => {
    let d = (a - b) % (2 * pi);
    if (d > pi) d -= 2 * pi;
    if (d < -pi) d += 2 * pi;
    return d;
  };

  if (!tankTroubleMemory ||
      tankTroubleMemory.round !== state.round ||
      frame < tankTroubleMemory.frame) {
    tankTroubleMemory = makeRound();
  }
  const memory = tankTroubleMemory;
  const previousFrame = memory.frame;
  const elapsed = frame - previousFrame;
  memory.frame = frame;

  function makeRound() {
    const { width, height, cell, walls } = state.arena;
    const binSize = cell / 2;
    const binCols = Math.ceil(width / binSize);
    const binRows = Math.ceil(height / binSize);
    const bins = Array.from({ length: binCols * binRows }, () => []);
    const rects = walls.map(w => ({ x: w.x, y: w.y, right: w.x + w.w, bottom: w.y + w.h }));

    for (const w of rects) {
      const left = clamp(Math.floor((w.x - 12) / binSize), 0, binCols - 1);
      const right = clamp(Math.floor((w.right + 12) / binSize), 0, binCols - 1);
      const top = clamp(Math.floor((w.y - 12) / binSize), 0, binRows - 1);
      const bottom = clamp(Math.floor((w.bottom + 12) / binSize), 0, binRows - 1);
      for (let y = top; y <= bottom; y++) {
        for (let x = left; x <= right; x++) bins[y * binCols + x].push(w);
      }
    }

    const cols = Math.round(width / cell);
    const rows = Math.round(height / cell);
    const points = Array.from({ length: cols * rows }, (_, i) => ({
      x: (i % cols + 0.5) * cell,
      y: (Math.floor(i / cols) + 0.5) * cell,
      neighbors: []
    }));
    for (let i = 0; i < points.length; i++) {
      if (i % cols + 1 < cols) join(i, i + 1);
      if (i + cols < points.length) join(i, i + cols);
    }

    function join(i, j) {
      const a = points[i];
      const b = points[j];
      if (clearSegment(a.x, a.y, b.x, b.y, env.tankR + 1, rects)) {
        a.neighbors.push(j);
        b.neighbors.push(i);
      }
    }

    return {
      round: state.round, frame: 0, rects, bins, binSize, binCols, binRows,
      cell, cols, rows, points, tracks: [], opponent: null,
      lastFire: -Infinity, lastTurn: 0, side: 1, sideUntil: 0
    };
  }

  function clearSegment(x, y, endX, endY, radius, walls) {
    const dx = endX - x;
    const dy = endY - y;
    const minX = Math.min(x, endX);
    const maxX = Math.max(x, endX);
    const minY = Math.min(y, endY);
    const maxY = Math.max(y, endY);
    for (const w of walls) {
      const l = w.x - radius, r = w.right + radius;
      const t = w.y - radius, b = w.bottom + radius;
      if (maxX < l || minX > r || maxY < t || minY > b) continue;
      let enter = 0, exit = 1;
      if (dx !== 0) {
        const a = (l - x) / dx, z = (r - x) / dx;
        enter = Math.max(enter, Math.min(a, z));
        exit = Math.min(exit, Math.max(a, z));
      }
      if (dy !== 0) {
        const a = (t - y) / dy, z = (b - y) / dy;
        enter = Math.max(enter, Math.min(a, z));
        exit = Math.min(exit, Math.max(a, z));
      }
      if (enter <= exit) return false;
    }
    return true;
  }

  function nearby(x, y) {
    const col = clamp(Math.floor(x / memory.binSize), 0, memory.binCols - 1);
    const row = clamp(Math.floor(y / memory.binSize), 0, memory.binRows - 1);
    return memory.bins[row * memory.binCols + col];
  }

  function resolve(body, radius, restitution) {
    const walls = nearby(body.x, body.y);
    const rr = radius * radius;
    let contacts = 0;
    for (let i = 0; i < walls.length; i++) {
      const w = walls[i];
      let nx = body.x - clamp(body.x, w.x, w.right);
      let ny = body.y - clamp(body.y, w.y, w.bottom);
      const d2 = nx * nx + ny * ny;
      if (d2 >= rr) continue;
      let depth;
      if (d2 > 1e-10) {
        const d = Math.sqrt(d2);
        nx /= d;
        ny /= d;
        depth = radius - d;
      } else {
        const left = body.x - w.x, right = w.right - body.x;
        const top = body.y - w.y, bottom = w.bottom - body.y;
        const nearest = Math.min(left, right, top, bottom);
        nx = nearest === left ? -1 : nearest === right ? 1 : 0;
        ny = nx !== 0 ? 0 : nearest === top ? -1 : 1;
        depth = radius + nearest;
      }
      body.x += nx * (depth + 0.0001);
      body.y += ny * (depth + 0.0001);
      const inward = body.vx * nx + body.vy * ny;
      if (inward < 0) {
        body.vx -= (1 + restitution) * inward * nx;
        body.vy -= (1 + restitution) * inward * ny;
        contacts++;
      }
    }
    return contacts;
  }

  // 按给出的参数近似引擎更新顺序，下一次决策用实测位置校正。
  function stepTank(body, drive, turn) {
    body.angle += turn * env.turn;
    if (drive) {
      body.vx += drive * env.acc * Math.cos(body.angle);
      body.vy += drive * env.acc * Math.sin(body.angle);
    }
    body.vx *= env.fric;
    body.vy *= env.fric;
    const speed2 = body.vx * body.vx + body.vy * body.vy;
    if (speed2 > env.vmax * env.vmax) {
      const scale = env.vmax / Math.sqrt(speed2);
      body.vx *= scale;
      body.vy *= scale;
    }
    body.x += body.vx;
    body.y += body.vy;
    return resolve(body, env.tankR, 0.2);
  }

  function copyPose(body) {
    return { x: body.x, y: body.y, angle: body.angle, vx: body.vx, vy: body.vy };
  }

  function stepBullet(body) {
    let bounces = 0;
    for (let j = 0; j < 3; j++) {
      body.x += body.vx / 3;
      body.y += body.vy / 3;
      bounces += resolve(body, bulletRadius, 1);
    }
    return bounces;
  }

  function forecastBullets() {
    const result = [];
    const nextTracks = [];
    const used = new Uint8Array(memory.tracks.length);
    for (const bullet of state.bullets) {
      let match = -1;
      let matchCost = 100;
      for (let j = 0; j < memory.tracks.length; j++) {
        const old = memory.tracks[j];
        if (used[j] || old.owner !== bullet.owner || elapsed !== block) continue;
        const dx = bullet.x - old.x, dy = bullet.y - old.y;
        const dvx = bullet.vx - old.vx, dvy = bullet.vy - old.vy;
        const cost = dx * dx + dy * dy + 2 * (dvx * dvx + dvy * dvy);
        if (cost < matchCost) {
          matchCost = cost;
          match = j;
        }
      }
      const own = bullet.owner === you.id;
      let born = null;
      if (match >= 0) {
        used[match] = 1;
        born = memory.tracks[match].born;
      } else if (own && memory.lastFire === previousFrame && elapsed === block) {
        born = previousFrame;
      }
      const body = { x: bullet.x, y: bullet.y, vx: bullet.vx, vy: bullet.vy };
      const path = new Float64Array(2 * (dangerFrames + 1));
      const first = own && born !== null ? Math.max(1, born + env.selfSafe + 1 - frame) : 1;
      const end = born === null ? dangerFrames :
        Math.min(dangerFrames, born + env.blife + block - frame);
      path[0] = body.x;
      path[1] = body.y;
      for (let t = 1; t <= Math.max(block, end); t++) {
        stepBullet(body);
        path[2 * t] = body.x;
        path[2 * t + 1] = body.y;
        if (t === block) {
          nextTracks.push({
            owner: bullet.owner, born, x: body.x, y: body.y, vx: body.vx, vy: body.vy
          });
        }
      }
      if (first <= end) result.push({ path, first, end });
    }
    memory.tracks = nextTracks;
    return result;
  }

  const threats = forecastBullets();
  const activeThreats = Array.from({ length: dangerFrames + 1 }, () => []);
  for (const threat of threats) {
    for (let t = threat.first; t <= threat.end; t++) {
      const x = threat.path[t * 2], y = threat.path[t * 2 + 1];
      const reach = env.vmax * t + 30;
      if (Math.abs(x - you.x) <= reach && Math.abs(y - you.y) <= reach) {
        activeThreats[t].push(x, y);
      }
    }
  }

  function danger(x, y, t) {
    const positions = activeThreats[t];
    let risk = 0;
    for (let i = 0; i < positions.length; i += 2) {
      const dx = x - positions[i], dy = y - positions[i + 1];
      const d2 = dx * dx + dy * dy;
      if (d2 >= 28 * 28) continue;
      const d = Math.sqrt(d2);
      const soft = (28 - d) / 16;
      const uncertainty = Math.max(0, 15 - d);
      risk += 1.6 * soft * soft + 2.7 * uncertainty * uncertainty;
      if (d < hitRadius + 0.6) risk += 100;
    }
    return risk;
  }

  let enemyDistance = Infinity;
  let visible = false;
  let opponentPaths = [];
  let aim = null;
  let goal = { x: you.x, y: you.y };
  let close = false;

  if (enemy) {
    enemyDistance = Math.hypot(enemy.x - you.x, enemy.y - you.y);
    visible = clearSegment(you.x, you.y, enemy.x, enemy.y, bulletRadius, memory.rects);
    opponentPaths = predictOpponent();
    goal = navigate();
    if (enemyDistance < 325) aim = chooseAim();
  }

  function predictOpponent() {
    const old = memory.opponent;
    let vx = 0, vy = 0, turn = 0;
    if (old && old.id === enemy.id && elapsed > 0 && elapsed <= 2 * block) {
      const rawX = (enemy.x - old.x) / elapsed;
      const rawY = (enemy.y - old.y) / elapsed;
      vx = 0.78 * rawX + 0.22 * old.vx;
      vy = 0.78 * rawY + 0.22 * old.vy;
      const speed = Math.hypot(vx, vy);
      if (speed > env.vmax) {
        vx *= env.vmax / speed;
        vy *= env.vmax / speed;
      }
      turn = clamp(angleDelta(enemy.angle, old.angle) / (elapsed * env.turn), -1, 1);
    }
    memory.opponent = { id: enemy.id, x: enemy.x, y: enemy.y, angle: enemy.angle, vx, vy };

    const speed = Math.hypot(vx, vy);
    const along = vx * Math.cos(enemy.angle) + vy * Math.sin(enemy.angle);
    const drive = speed > 0.24 && Math.abs(along) > speed * 0.48 ?
      Math.sign(along) * clamp(speed / 1.6, 0.35, 1) : 0;
    const models = [
      { weight: 0.31, drive, turn: turn * 0.35, duration: 34 },
      { weight: 0.25, drive, turn: turn * 0.85, duration: 20 },
      { weight: 0.18, drive: 0, turn: 0, duration: 0 },
      { weight: 0.13, drive: drive || 0.8, turn: -0.6, duration: 20 },
      { weight: 0.13, drive: drive || 0.8, turn: 0.6, duration: 20 }
    ];
    return models.map(model => {
      const body = { x: enemy.x, y: enemy.y, angle: enemy.angle, vx, vy };
      const path = new Float64Array(2 * (shotFrames + 25));
      path[0] = body.x;
      path[1] = body.y;
      for (let t = 1; t < path.length / 2; t++) {
        stepTank(body, t <= model.duration ? model.drive : 0, t <= 18 ? model.turn : 0);
        path[t * 2] = body.x;
        path[t * 2 + 1] = body.y;
      }
      return { weight: model.weight, path };
    });
  }

  function navigate() {
    const direct = clearSegment(you.x, you.y, enemy.x, enemy.y, env.tankR + 2, memory.rects);
    if (direct) {
      if (enemyDistance >= 150 || enemyDistance < 1) return { x: enemy.x, y: enemy.y };
      close = true;
      const ux = (enemy.x - you.x) / enemyDistance;
      const uy = (enemy.y - you.y) / enemyDistance;
      const radial = clamp((enemyDistance - 86) * 0.85, -35, 47);
      const options = [1, -1].map(side => ({
        side,
        x: you.x + ux * radial - uy * side * 33,
        y: you.y + uy * radial + ux * side * 33
      }));
      const valid = options.filter(p =>
        clearSegment(you.x, you.y, p.x, p.y, env.tankR + 3, memory.rects));
      if (valid.length) {
        if (frame >= memory.sideUntil || !valid.some(p => p.side === memory.side)) {
          const movement = you.vx * -uy + you.vy * ux;
          memory.side = valid.length === 1 ? valid[0].side :
            Math.abs(movement) > 0.3 ? Math.sign(movement) :
              Math.sign(Math.sin(you.angle) * ux - Math.cos(you.angle) * uy) || 1;
          memory.sideUntil = frame + 72;
        }
        return valid.find(p => p.side === memory.side) || valid[0];
      }
      return { x: you.x + ux * radial, y: you.y + uy * radial };
    }

    const cellIndex = (x, y) =>
      clamp(Math.floor(y / memory.cell), 0, memory.rows - 1) * memory.cols +
      clamp(Math.floor(x / memory.cell), 0, memory.cols - 1);
    const start = cellIndex(you.x, you.y);
    const target = cellIndex(enemy.x, enemy.y);
    const next = new Int16Array(memory.points.length);
    next.fill(-1);
    next[target] = target;
    const queue = [target];
    for (let i = 0; i < queue.length && next[start] < 0; i++) {
      const cell = queue[i];
      for (const neighbor of memory.points[cell].neighbors) {
        if (next[neighbor] !== -1) continue;
        next[neighbor] = cell;
        queue.push(neighbor);
      }
    }
    let waypoint = memory.points[start];
    let current = start;
    for (let i = 0; i < 4 && next[current] >= 0 && next[current] !== current; i++) {
      current = next[current];
      const point = memory.points[current];
      if (!clearSegment(you.x, you.y, point.x, point.y, env.tankR + 2, memory.rects)) break;
      waypoint = point;
    }
    return waypoint;
  }

  function launch(pose) {
    const dx = Math.cos(pose.angle), dy = Math.sin(pose.angle);
    let muzzle = 12;
    // 炮口回缩量按墙面和子弹半径估算。
    if (!clearSegment(pose.x, pose.y, pose.x + dx * muzzle, pose.y + dy * muzzle,
      bulletRadius, nearby(pose.x + dx * 6, pose.y + dy * 6))) {
      while (muzzle > 2 && !clearSegment(
        pose.x, pose.y, pose.x + dx * muzzle, pose.y + dy * muzzle,
        bulletRadius, nearby(pose.x + dx * (muzzle / 2), pose.y + dy * (muzzle / 2))
      )) muzzle--;
    }
    return {
      x: pose.x + dx * muzzle, y: pose.y + dy * muzzle,
      vx: env.bspd * dx + 0.35 * pose.vx, vy: env.bspd * dy + 0.35 * pose.vy
    };
  }

  function traceShot(pose, delay, continuation) {
    const bullet = launch(pose);
    const best = [0, 0, 0, 0, 0];
    let bounces = 0;
    let selfRisk = 0;
    let reliableHit = 0;
    const escape = continuation && copyPose(continuation.end.body);
    for (let t = 1; t <= shotFrames; t++) {
      bounces += stepBullet(bullet);
      const time = t + delay;
      const discount = 1 / (1 + 0.018 * time + 0.24 * bounces);
      for (let j = 0; j < opponentPaths.length; j++) {
        const path = opponentPaths[j].path;
        const dx = bullet.x - path[2 * time], dy = bullet.y - path[2 * time + 1];
        const d2 = dx * dx + dy * dy;
        if (d2 >= 21 * 21) continue;
        const d = Math.sqrt(d2);
        const quality = d < hitRadius ?
          (0.77 + 0.23 * (1 - d / hitRadius)) * discount :
          0.38 * (21 - d) / (21 - hitRadius) * discount;
        if (quality > best[j]) best[j] = quality;
        if (d < hitRadius - 1.2 && j < 3) reliableHit = Math.max(reliableHit, discount);
      }

      if (escape && time > planFrames) stepTank(escape, 0, 0);
      if (t <= env.selfSafe) continue;
      if (continuation) {
        const x = time <= planFrames ? continuation.x[time] : escape.x;
        const y = time <= planFrames ? continuation.y[time] : escape.y;
        const dx = bullet.x - x, dy = bullet.y - y;
        const d2 = dx * dx + dy * dy;
        if (d2 < 26 * 26) {
          const d = Math.sqrt(d2);
          const soon = time - planFrames;
          if (d < 16 && soon <= 13) return { value: 0, reliableHit: 0, unsafe: true };
          const lead = Math.max(0, soon - 6);
          selfRisk = Math.max(selfRisk, (26 - d) / (26 + 2.3 * lead));
        }
      } else if (t <= 44) {
        const dx = bullet.x - pose.x, dy = bullet.y - pose.y;
        if (dx * dx + dy * dy < 17 * 17) selfRisk = Math.max(selfRisk, 0.29);
      }
    }
    let value = 0;
    for (let j = 0; j < best.length; j++) value += best[j] * opponentPaths[j].weight;
    return { value: value - 0.46 * selfRisk, reliableHit, unsafe: false };
  }

  function chooseAim() {
    let best = null;
    const offsets = [0, -1, 1, -2, 2, -3, 3, -4, 4, -5, 5, -6, 6];
    for (const offset of offsets) {
      const pose = copyPose(you);
      const delay = Math.abs(offset) * 3;
      for (let t = 0; t < delay; t++) stepTank(pose, 0, Math.sign(offset) * 0.8);
      const shot = traceShot(pose, delay, null);
      const merit = shot.value - Math.abs(offset) * 0.012;
      if (!best || merit > best.merit) best = { angle: pose.angle, merit, value: shot.value };
    }

    if (visible) {
      const flight = clamp(Math.round((enemyDistance - 12) / env.bspd), 1, 90);
      const path = opponentPaths[0].path;
      const bearing = Math.atan2(path[flight * 2 + 1] - you.y, path[flight * 2] - you.x);
      const error = angleDelta(bearing, you.angle);
      const delay = Math.min(24, Math.ceil(Math.abs(error) / env.turn));
      const pose = copyPose(you);
      for (let t = 0; t < delay; t++) stepTank(pose, 0, Math.sign(error));
      pose.angle = bearing;
      const shot = traceShot(pose, delay, null);
      const merit = shot.value - Math.abs(error) * 0.055;
      if (merit > best.merit) best = { angle: bearing, merit, value: shot.value };
    }
    return best && best.merit > (visible ? 0.075 : 0.12) ? best : null;
  }

  const goalDistance = Math.hypot(goal.x - you.x, goal.y - you.y);
  const ammo = Math.max(0, env.bmax - you.bullets);
  const canFire = enemy && ammo > 0 && frame - memory.lastFire >= env.fcool + 2;
  const aimWeight = aim ?
    (visible ? 17 : 10) * clamp(aim.merit * 2.8, 0.35, 1) * (ammo ? 1 : 0.55) : 0;

  function rank(node, depth) {
    const body = node.body;
    const dx = goal.x - body.x, dy = goal.y - body.y;
    const distance = Math.hypot(dx, dy);
    let score = (goalDistance - distance) * (close ? 0.53 : 0.88);
    if (enemy && distance > 9) {
      const direction = Math.atan2(dy, dx);
      const headingError = Math.abs(angleDelta(direction, body.angle));
      const drivingError = Math.min(headingError, pi - headingError + 0.24);
      score -= drivingError * (close ? 1.8 : 5.5);
      score += (body.vx * dx + body.vy * dy) / distance * (close ? 0.8 : 1.5);
    }
    if (aim) {
      const error = Math.abs(angleDelta(aim.angle, body.angle));
      score += aimWeight * (1 - Math.min(1.5, error) / 1.5);
      if (error < 0.12) score += 1.4 * (1 - error / 0.12);
    }

    if (enemy && visible && enemyDistance < 190) {
      const path = opponentPaths[0].path;
      const ex = body.x - path[2 * depth], ey = body.y - path[2 * depth + 1];
      const range = Math.hypot(ex, ey);
      if (range < 48) score -= (48 - range) * 0.55;
      const facing = Math.abs(angleDelta(Math.atan2(ey, ex), enemy.angle));
      if (facing < 0.23) {
        const lateral = Math.abs(body.vx * Math.sin(enemy.angle) - body.vy * Math.cos(enemy.angle));
        score -= (1 - facing / 0.23) * Math.max(0, 5 - 2.8 * lateral);
      }
    }
    return score - node.risk - 0.55 * node.contacts - node.switchCost;
  }

  const actions = [];
  for (const drive of [0, 1, -1]) {
    for (const turn of [0, -1, 1]) actions.push({ drive, turn });
  }
  const initial = {
    body: copyPose(you), risk: 0, contacts: 0, switchCost: 0,
    action: { drive: 0, turn: memory.lastTurn }, previous: null
  };

  function extend(node, action, start) {
    const body = copyPose(node.body);
    const x = new Float64Array(block);
    const y = new Float64Array(block);
    let risk = node.risk;
    let contacts = node.contacts;
    let firstPose;
    for (let k = 0; k < block; k++) {
      contacts += stepTank(body, action.drive, action.turn);
      if (start === 0 && k === 0) firstPose = copyPose(body);
      x[k] = body.x;
      y[k] = body.y;
      const time = start + k + 1;
      risk += danger(body.x, body.y, time) * (1 - 0.018 * time);
    }
    const switchCost = node.switchCost +
      (action.turn * node.action.turn < 0 ? 0.8 : 0) +
      (start && action.drive * node.action.drive < 0 ? 0.3 : 0);
    const child = { body, risk, contacts, switchCost, action, previous: node, x, y, firstPose };
    child.score = rank(child, start + block);
    return child;
  }

  function collectPath(end) {
    const x = new Float64Array(planFrames + 1);
    const y = new Float64Array(planFrames + 1);
    let node = end;
    let offset = planFrames - block + 1;
    while (node.previous) {
      x.set(node.x, offset);
      y.set(node.y, offset);
      node = node.previous;
      offset -= block;
    }
    x[0] = you.x;
    y[0] = you.y;
    return { x, y, end };
  }

  let chosen = actions[0];
  let fire = false;
  let bestScore = -Infinity;
  for (const action of actions) {
    const root = extend(initial, action, 0);
    let beam = [root];
    for (let start = block; start < planFrames; start += block) {
      let first = null, second = null;
      for (const node of beam) {
        for (const nextAction of actions) {
          const candidate = extend(node, nextAction, start);
          if (start + block === planFrames) {
            const coast = copyPose(candidate.body);
            for (let t = planFrames + 1; t <= dangerFrames; t++) {
              stepTank(coast, 0, 0);
              const risk = danger(coast.x, coast.y, t);
              candidate.score -= Math.min(26, risk) * (0.32 - 0.024 * (t - planFrames));
            }
          }
          if (!first || candidate.score > first.score) {
            second = first;
            first = candidate;
          } else if (!second || candidate.score > second.score) {
            second = candidate;
          }
        }
      }
      beam = second ? [first, second] : [first];
    }

    for (const end of beam) {
      let score = end.score;
      let shoot = false;
      if (canFire && enemyDistance < 350 && end.risk < 75) {
        const continuation = collectPath(end);
        const shot = traceShot(root.firstPose, 1, continuation);
        const threshold = ammo === 1 ? 0.27 : ammo === 2 ? 0.20 : 0.145;
        if (!shot.unsafe && shot.value >= threshold &&
            (shot.reliableHit >= 0.24 || shot.value >= threshold + 0.09)) {
          shoot = true;
          score += 5 + 29 * (shot.value - threshold) + 5 * shot.reliableHit;
        }
      }
      if (score > bestScore) {
        bestScore = score;
        chosen = action;
        fire = shoot;
      }
    }
  }

  if (fire) memory.lastFire = frame;
  memory.lastTurn = chosen.turn;
  return {
    forward: chosen.drive > 0,
    backward: chosen.drive < 0,
    left: chosen.turn < 0,
    right: chosen.turn > 0,
    fire
  };
}
