let tankTroubleMemory;

function ai(state) {
  const idle = { forward: false, backward: false, left: false, right: false, fire: false };
  const me = state.you;
  if (!me.alive) return idle;

  const enemy = state.tanks.find(tank => tank.alive && !tank.isYou && tank.id !== me.id);
  const { frame, env, arena } = state;
  const { tankR, bspd, vmax, acc, fric, turn, bmax, fcool, selfSafe, aiEvery } = env;
  const tau = 2 * Math.PI;
  const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
  const angleDiff = (a, b) => {
    let difference = (a - b) % tau;
    if (difference > Math.PI) difference -= tau;
    if (difference < -Math.PI) difference += tau;
    return difference;
  };

  if (!tankTroubleMemory || tankTroubleMemory.round !== state.round ||
      frame < tankTroubleMemory.frame) {
    const walls = arena.walls.map(({ x, y, w, h }) => ({
      x, y, right: x + w, bottom: y + h
    }));
    const binSize = arena.cell / 2;
    const binCols = Math.ceil(arena.width / binSize);
    const binRows = Math.ceil(arena.height / binSize);
    const bins = Array.from({ length: binCols * binRows }, () => []);
    const padding = tankR + 6;

    for (const wall of walls) {
      const left = clamp(Math.floor((wall.x - padding) / binSize), 0, binCols - 1);
      const right = clamp(Math.floor((wall.right + padding) / binSize), 0, binCols - 1);
      const top = clamp(Math.floor((wall.y - padding) / binSize), 0, binRows - 1);
      const bottom = clamp(Math.floor((wall.bottom + padding) / binSize), 0, binRows - 1);
      for (let y = top; y <= bottom; y++) {
        for (let x = left; x <= right; x++) bins[y * binCols + x].push(wall);
      }
    }

    const cols = Math.round(arena.width / arena.cell);
    const rows = Math.round(arena.height / arena.cell);
    const nodes = Array.from({ length: cols * rows }, (_, i) => ({
      x: (i % cols + 0.5) * arena.cell,
      y: (Math.floor(i / cols) + 0.5) * arena.cell,
      neighbors: []
    }));

    tankTroubleMemory = {
      round: state.round, frame, walls, bins, binSize, binCols, binRows,
      cols, rows, nodes, ownBullets: [], nextFire: frame,
      enemy: null, bank: null
    };

    for (let i = 0; i < nodes.length; i++) {
      const node = nodes[i];
      for (const j of [i % cols + 1 < cols ? i + 1 : -1, i + cols]) {
        if (j < 0 || j >= nodes.length) continue;
        const next = nodes[j];
        if (lineClear(node.x, node.y, next.x, next.y, tankR + 1)) {
          node.neighbors.push(j);
          next.neighbors.push(i);
        }
      }
    }
  }

  const memory = tankTroubleMemory;
  const elapsed = frame - memory.frame;
  memory.frame = frame;

  function lineClear(x, y, endX, endY, radius) {
    const dx = endX - x;
    const dy = endY - y;
    const lowX = Math.min(x, endX);
    const highX = Math.max(x, endX);
    const lowY = Math.min(y, endY);
    const highY = Math.max(y, endY);

    for (const wall of tankTroubleMemory.walls) {
      const left = wall.x - radius;
      const right = wall.right + radius;
      const top = wall.y - radius;
      const bottom = wall.bottom + radius;
      if (highX < left || lowX > right || highY < top || lowY > bottom) continue;

      let enter = 0;
      let exit = 1;
      if (dx !== 0) {
        const a = (left - x) / dx;
        const b = (right - x) / dx;
        enter = Math.max(enter, Math.min(a, b));
        exit = Math.min(exit, Math.max(a, b));
      }
      if (dy !== 0) {
        const a = (top - y) / dy;
        const b = (bottom - y) / dy;
        enter = Math.max(enter, Math.min(a, b));
        exit = Math.min(exit, Math.max(a, b));
      }
      if (enter <= exit) return false;
    }
    return true;
  }

  function wallsAt(x, y) {
    const col = clamp(Math.floor(x / memory.binSize), 0, memory.binCols - 1);
    const row = clamp(Math.floor(y / memory.binSize), 0, memory.binRows - 1);
    return memory.bins[row * memory.binCols + col];
  }

  function advance(body, scale, radius, restitution) {
    body.x += body.vx * scale;
    body.y += body.vy * scale;
    for (let pass = 0; pass < 2; pass++) {
      let collided = false;
      for (const wall of wallsAt(body.x, body.y)) {
        if (body.x <= wall.x - radius || body.x >= wall.right + radius ||
            body.y <= wall.y - radius || body.y >= wall.bottom + radius) continue;

        let nx = body.x - clamp(body.x, wall.x, wall.right);
        let ny = body.y - clamp(body.y, wall.y, wall.bottom);
        const squared = nx * nx + ny * ny;
        if (squared >= radius * radius) continue;

        let depth;
        if (squared > 1e-10) {
          const distance = Math.sqrt(squared);
          nx /= distance;
          ny /= distance;
          depth = radius - distance;
        } else {
          const left = body.x - wall.x;
          const right = wall.right - body.x;
          const top = body.y - wall.y;
          const bottom = wall.bottom - body.y;
          const closest = Math.min(left, right, top, bottom);
          nx = closest === left ? -1 : closest === right ? 1 : 0;
          ny = nx !== 0 ? 0 : closest === top ? -1 : 1;
          depth = radius + closest;
        }

        body.x += nx * (depth + 0.001);
        body.y += ny * (depth + 0.001);
        const inward = body.vx * nx + body.vy * ny;
        if (inward < 0) {
          body.vx -= (1 + restitution) * inward * nx;
          body.vy -= (1 + restitution) * inward * ny;
        }
        collided = true;
      }
      if (!collided) break;
    }
  }

  function stepTank(body, throttle, steering) {
    body.angle += steering * turn;
    body.vx *= fric;
    body.vy *= fric;
    if (throttle !== 0) {
      body.vx += Math.cos(body.angle) * acc * fric * throttle;
      body.vy += Math.sin(body.angle) * acc * fric * throttle;
    }
    const speedSquared = body.vx * body.vx + body.vy * body.vy;
    if (speedSquared > vmax * vmax) {
      const scale = vmax / Math.sqrt(speedSquared);
      body.vx *= scale;
      body.vy *= scale;
    }
    advance(body, 1, tankR, 0.2);
  }

  const actions = [];
  for (const throttle of [0, 1, -1]) {
    for (const steering of [0, -1, 1]) actions.push({ throttle, steering });
  }

  const depth = 7;
  const horizon = depth * aiEvery;
  const threatStride = (horizon + 1) * 2;
  const threatPositions = new Float32Array(state.bullets.length * threatStride);
  const ownBullets = [];
  const matched = new Set();

  for (let i = 0; i < state.bullets.length; i++) {
    const bullet = state.bullets[i];
    const shot = { x: bullet.x, y: bullet.y, vx: bullet.vx, vy: bullet.vy };
    const own = bullet.owner === me.id;
    let age = selfSafe + 1;

    if (own) {
      let best = 36;
      let match = -1;
      if (elapsed === aiEvery) {
        for (let j = 0; j < memory.ownBullets.length; j++) {
          if (matched.has(j)) continue;
          const old = memory.ownBullets[j];
          const dx = shot.x - old.x;
          const dy = shot.y - old.y;
          const dvx = shot.vx - old.vx;
          const dvy = shot.vy - old.vy;
          const error = dx * dx + dy * dy + 2 * (dvx * dvx + dvy * dvy);
          if (error < best) {
            best = error;
            match = j;
          }
        }
      }
      if (match >= 0) {
        matched.add(match);
        age = memory.ownBullets[match].age + elapsed;
      } else if (elapsed === aiEvery && memory.lastFireFrame === frame - elapsed) {
        age = elapsed;
      }
    }

    const offset = i * threatStride;
    for (let t = 1; t <= horizon; t++) {
      for (let substep = 0; substep < 3; substep++) advance(shot, 1 / 3, 2.5, 1);
      if (own && t === aiEvery) ownBullets.push({ ...shot, age });
      threatPositions[offset + t * 2] = own && age + t <= selfSafe ? -10000 : shot.x;
      threatPositions[offset + t * 2 + 1] = shot.y;
    }
  }
  memory.ownBullets = ownBullets;

  let enemyVx = 0;
  let enemyVy = 0;
  let enemyTurn = 0;
  if (enemy) {
    const previous = memory.enemy;
    if (previous && previous.id === enemy.id && elapsed > 0) {
      const dx = (enemy.x - previous.x) / elapsed;
      const dy = (enemy.y - previous.y) / elapsed;
      enemyVx = 0.82 * dx + 0.18 * previous.vx;
      enemyVy = 0.82 * dy + 0.18 * previous.vy;
      enemyTurn = clamp(angleDiff(enemy.angle, previous.angle) / elapsed, -turn, turn);
      const speed = Math.hypot(enemyVx, enemyVy);
      if (speed > vmax) {
        enemyVx *= vmax / speed;
        enemyVy *= vmax / speed;
      }
    }
    memory.enemy = { id: enemy.id, x: enemy.x, y: enemy.y, vx: enemyVx, vy: enemyVy };
  }

  const predictionHorizon = 132;
  const predictionStride = 10;
  const prediction = new Float32Array((predictionHorizon + 1) * predictionStride);
  const weights = [0.30, 0.34, 0.14, 0.14, 0.08];

  if (enemy) {
    const along = enemyVx * Math.cos(enemy.angle) + enemyVy * Math.sin(enemy.angle);
    const drive = clamp(along * (1 - fric) / (acc * fric), -1, 1);
    const states = Array.from({ length: 5 }, () => ({
      x: enemy.x, y: enemy.y, angle: enemy.angle, vx: enemyVx, vy: enemyVy
    }));
    const branchDrive = Math.abs(drive) > 0.25 ? Math.sign(drive) : 1;
    for (let t = 0; t <= predictionHorizon; t++) {
      for (let i = 0; i < states.length; i++) {
        const body = states[i];
        const index = t * predictionStride + i * 2;
        prediction[index] = body.x;
        prediction[index + 1] = body.y;
        if (i === 0) {
          stepTank(body, 0, 0);
        } else if (i === 1) {
          stepTank(body, drive, t < 14 ? enemyTurn / turn : 0);
        } else if (i === 4) {
          stepTank(body, t < 6 ? drive : -branchDrive, t < 6 ? enemyTurn / turn : 0);
        } else {
          const steer = t < 6 ? enemyTurn / turn : t < 27 ? (i === 2 ? -1 : 1) : 0;
          stepTank(body, t < 6 ? drive : branchDrive, steer);
        }
      }
    }
  }

  const enemyDistance = enemy ? Math.hypot(enemy.x - me.x, enemy.y - me.y) : Infinity;
  const direct = enemy && lineClear(me.x, me.y, enemy.x, enemy.y, tankR + 1);
  let target = enemy || me;
  let routeLength = Infinity;
  if (enemy) {
    const cellIndex = (x, y) =>
      clamp(Math.floor(y / arena.cell), 0, memory.rows - 1) * memory.cols +
      clamp(Math.floor(x / arena.cell), 0, memory.cols - 1);
    const goal = cellIndex(enemy.x, enemy.y);
    const start = cellIndex(me.x, me.y);
    const distances = new Int16Array(memory.nodes.length);
    distances.fill(-1);
    distances[goal] = 0;
    const queue = [goal];
    for (let i = 0; i < queue.length; i++) {
      const node = queue[i];
      for (const next of memory.nodes[node].neighbors) {
        if (distances[next] >= 0) continue;
        distances[next] = distances[node] + 1;
        queue.push(next);
      }
    }

    if (direct) {
      routeLength = enemyDistance;
    } else {
      target = memory.nodes[start];
      let best = Infinity;
      for (let i = 0; i < memory.nodes.length; i++) {
        if (distances[i] < 0) continue;
        const node = memory.nodes[i];
        const approach = Math.hypot(node.x - me.x, node.y - me.y);
        const cost = approach + distances[i] * arena.cell + (i === start ? 4 : 0);
        if (cost >= best || !lineClear(me.x, me.y, node.x, node.y, tankR + 1)) continue;
        best = cost;
        target = node;
      }
      routeLength = best;
    }
  }

  function launch(body, heading) {
    const cos = Math.cos(heading);
    const sin = Math.sin(heading);
    let muzzle = 12;

    // 炮口沿车头回缩。发射时刻和角落反弹以协议给出的离散物理估算。
    for (let length = 2; length <= 12; length++) {
      const x = body.x + cos * length;
      const y = body.y + sin * length;
      let blocked = false;
      for (const wall of wallsAt(x, y)) {
        const dx = x - clamp(x, wall.x, wall.right);
        const dy = y - clamp(y, wall.y, wall.bottom);
        if (dx * dx + dy * dy <= 2.5 * 2.5) {
          blocked = true;
          break;
        }
      }
      if (blocked) {
        muzzle = length - 1;
        break;
      }
    }

    return {
      x: body.x + cos * muzzle, y: body.y + sin * muzzle,
      vx: cos * bspd + body.vx * 0.35, vy: sin * bspd + body.vy * 0.35
    };
  }

  function traceShot(body, heading, delay, duration, ownPath) {
    const shot = launch(body, heading);
    const quality = [0, 0, 0, 0, 0];
    let near = Infinity;
    let danger = 0;

    for (let t = 1; t <= duration; t++) {
      const time = delay + t - 1;
      const index = time * predictionStride;
      const checkSelf = t >= selfSafe && t <= (ownPath ? ownPath.length - delay + 1 : 38);
      const ourPosition = checkSelf ? (ownPath ? ownPath[time] : body) : null;
      for (let substep = 0; substep < 3; substep++) {
        advance(shot, 1 / 3, 2.5, 1);
        if (ourPosition) {
          const dx = shot.x - ourPosition.x;
          const dy = shot.y - ourPosition.y;
          const squared = dx * dx + dy * dy;
          const clearance = ownPath ? (t <= 35 ? 16 : 14) : 15;
          if (squared < clearance * clearance) {
            if (t <= 36 || squared < 13 * 13) return -1;
            danger = Math.max(danger, 0.22);
          }
        }
      }

      const discount = 1 / (1 + 0.013 * t + 0.00008 * t * t);
      for (let i = 0; i < weights.length; i++) {
        const dx = shot.x - prediction[index + i * 2];
        const dy = shot.y - prediction[index + i * 2 + 1];
        const squared = dx * dx + dy * dy;
        if (squared > 24 * 24) continue;
        const fit = squared <= 10 * 10 ? 1 : squared <= 13 * 13 ? 0.78 :
          squared <= 17 * 17 ? 0.36 : 0.10;
        if (i < 2 && squared <= 13 * 13) near = Math.min(near, t);
        quality[i] = Math.max(quality[i], discount * fit);
      }
    }

    let value = 0;
    for (let i = 0; i < quality.length; i++) value += weights[i] * quality[i];
    if (near <= 23) value += 0.12 * (1 - near / 30);
    return value - danger;
  }

  let aimAngle = me.angle;
  let aimWeight = 0;
  if (enemy) {
    const lead = Math.min(55, Math.max(1, Math.round((enemyDistance - 12) / bspd)));
    const index = lead * predictionStride;
    const leadX = 0.4 * prediction[index] + 0.6 * prediction[index + 2];
    const leadY = 0.4 * prediction[index + 1] + 0.6 * prediction[index + 3];
    aimAngle = Math.atan2(leadY - me.y - 0.35 * me.vy * lead,
                          leadX - me.x - 0.35 * me.vx * lead);
    const clearShot = lineClear(me.x, me.y, leadX, leadY, 3);
    if (clearShot && enemyDistance < 290) aimWeight = enemyDistance < 150 ? 10 : 6;

    if (!clearShot && enemyDistance < 285 && routeLength < 430) {
      if (!memory.bank || frame - memory.bank.frame >= 3 * aiEvery) {
        let best = 0.145;
        let heading = null;
        const samples = 24;
        for (let i = 0; i < samples + 3; i++) {
          const angle = i < samples ? aimAngle + (i - samples / 2) * tau / samples :
            me.angle + (i - samples - 1) * turn * aiEvery;
          const value = traceShot(me, angle, 1, 102, null) -
            0.027 * Math.abs(angleDiff(angle, me.angle));
          if (value > best) {
            best = value;
            heading = angle;
          }
        }
        memory.bank = { frame, heading };
      }
      if (memory.bank.heading !== null) {
        aimAngle = memory.bank.heading;
        aimWeight = routeLength < 235 ? 7 : 4;
      }
    } else {
      memory.bank = null;
    }
  }

  function bulletCost(body, t) {
    let risk = 0;
    for (let i = 0; i < threatPositions.length; i += threatStride) {
      const index = i + t * 2;
      const dx = body.x - threatPositions[index];
      if (dx <= -31 || dx >= 31) continue;
      const dy = body.y - threatPositions[index + 1];
      const squared = dx * dx + dy * dy;
      if (squared < 31 * 31) {
        if (squared < 13 * 13) {
          risk += 145 + (169 - squared) * 0.18;
        } else if (squared < 19 * 19) {
          risk += 1.8 + (361 - squared) * 0.054;
        } else {
          risk += (961 - squared) * 0.003;
        }
      }
    }
    return risk / (1 + 0.055 * t);
  }

  function positionCost(body) {
    if (!enemy) return 0.5 * Math.hypot(body.vx, body.vy);

    const dx = target.x - body.x;
    const dy = target.y - body.y;
    const distance = Math.hypot(dx, dy);
    const bearing = Math.atan2(dy, dx);
    const facing = Math.abs(angleDiff(bearing, body.angle));
    const travelAngle = Math.min(facing, Math.PI - facing + 0.24);
    let cost;
    if (direct) {
      const range = me.bullets >= bmax ? 105 : frame > 2150 ? 58 : 79;
      cost = 0.78 * Math.max(0, distance - range) +
        0.48 * Math.max(0, range - distance) +
        1.4 * Math.max(0, 40 - distance);
      if (distance > range + 35) cost += 2.5 * travelAngle;
      if (distance < 190 && distance > 18) {
        const pointedAtUs = Math.abs(angleDiff(bearing + Math.PI, enemy.angle));
        cost += Math.max(0, 0.30 - pointedAtUs) * (21 - distance * 0.075);
      }
    } else {
      cost = 0.94 * distance + Math.min(1, distance / 24) * 6.6 * travelAngle;
    }

    return cost + aimWeight * Math.abs(angleDiff(body.angle, aimAngle));
  }

  let beam = [{
    x: me.x, y: me.y, angle: me.angle, vx: me.vx, vy: me.vy,
    risk: 0, effort: 0, root: -1, action: -1, parent: null, score: 0
  }];

  for (let level = 0; level < depth; level++) {
    const candidates = [];
    for (const parent of beam) {
      for (let i = 0; i < actions.length; i++) {
        const action = actions[i];
        const body = {
          x: parent.x, y: parent.y, angle: parent.angle, vx: parent.vx, vy: parent.vy,
          risk: parent.risk, effort: parent.effort, parent, action: i,
          root: level === 0 ? i : parent.root, score: 0
        };

        for (let j = 1; j <= aiEvery; j++) {
          const x = body.x;
          const y = body.y;
          const oldSpeed = Math.hypot(body.vx, body.vy);
          stepTank(body, action.throttle, action.steering);
          body.risk += bulletCost(body, level * aiEvery + j);
          if (action.throttle && oldSpeed > 0.65 &&
              Math.hypot(body.x - x, body.y - y) < oldSpeed * 0.48) {
            body.effort += 0.42;
          }
        }
        if (action.steering) body.effort += 0.19;
        if (action.throttle) body.effort += 0.12;
        if (parent.action >= 0 && parent.action !== i) body.effort += 0.18;
        body.score = body.risk + body.effort + positionCost(body);
        candidates.push(body);
      }
    }

    candidates.sort((a, b) => a.score - b.score);
    const counts = new Uint8Array(actions.length);
    beam = [];
    for (const candidate of candidates) {
      if (counts[candidate.root] >= 3) continue;
      beam.push(candidate);
      counts[candidate.root]++;
      if (beam.length >= 12) break;
    }
  }

  let selected = beam[0];
  let fire = false;
  const fireStep = Math.max(1, memory.nextFire - frame + 1);
  if (enemy && me.bullets < bmax && fireStep <= aiEvery && enemyDistance < 365) {
    const checked = new Set();
    let bestScore = selected.score;
    const threshold = enemyDistance < 105 ? 0.107 :
      me.bullets < 2 ? (frame > 2050 ? 0.112 : 0.148) : 0.208;

    for (const candidate of beam) {
      if (checked.has(candidate.root) || candidate.score > beam[0].score + 22 ||
          candidate.risk > beam[0].risk + 14) continue;
      checked.add(candidate.root);

      const sequence = [];
      for (let node = candidate; node.parent; node = node.parent) sequence.push(node.action);
      sequence.reverse();

      // 每条射击候选沿用实际选择的移动序列，之后用缓慢转向和滑行外推。
      const path = [{ x: me.x, y: me.y, angle: me.angle, vx: me.vx, vy: me.vy }];
      const body = { ...path[0] };
      for (let t = 1; t <= 66; t++) {
        if (t <= horizon) {
          const action = actions[sequence[Math.floor((t - 1) / aiEvery)]];
          stepTank(body, action.throttle, action.steering);
        } else {
          const heading = Math.atan2(target.y - body.y, target.x - body.x);
          const delta = angleDiff(heading, body.angle);
          const remaining = Math.hypot(target.x - body.x, target.y - body.y);
          const drive = remaining > (direct ? 91 : 20) && Math.abs(delta) < 0.85 ? 0.65 : 0;
          stepTank(body, drive, clamp(delta / turn, -0.65, 0.65));
        }
        path.push({ ...body });
      }

      const release = path[fireStep];
      const duration = Math.min(predictionHorizon - fireStep + 1,
        Math.max(78, Math.ceil(enemyDistance / bspd) + 47));
      const quality = traceShot(release, release.angle, fireStep, duration, path);
      if (quality < threshold) continue;

      // 积分顺序未公开，另检相邻的出膛姿态以筛掉贴墙的脆弱解。
      const alternate = fireStep < aiEvery ? fireStep + 1 : fireStep - 1;
      const alternative = path[alternate];
      const alternateQuality = traceShot(alternative, alternative.angle, alternate,
        duration, path);
      if (alternateQuality < 0) continue;

      const value = 0.78 * quality + 0.22 * Math.min(quality, alternateQuality);
      if (value < threshold) continue;
      const score = candidate.score - Math.min(28, 6 + (value - threshold) * 58);
      if (score < bestScore) {
        bestScore = score;
        selected = candidate;
        fire = true;
      }
    }
  }

  if (fire) {
    memory.lastFireFrame = frame;
    memory.nextFire = frame + fireStep - 1 + fcool;
  }

  const action = actions[selected.root];
  return {
    forward: action.throttle === 1,
    backward: action.throttle === -1,
    left: action.steering === -1,
    right: action.steering === 1,
    fire
  };
}
