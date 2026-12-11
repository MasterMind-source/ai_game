/**
 * Baseline Patrol AI (Smoke-test reference bot #1)
 * Strategy:
 * - Uses 3 forward whisker raycasts to wander and avoid walls
 * - Unstucks automatically if speed stays low
 * - Fires when an enemy is in clear direct line-of-sight and safe muzzle distance
 */

let lastRound = -1;
let turnBias = 1;
let stuckTicks = 0;

function angleDiff(target, current) {
  let d = target - current;
  while (d > Math.PI) d -= Math.PI * 2;
  while (d <= -Math.PI) d += Math.PI * 2;
  return d;
}

function segmentHitsWall(x1, y1, x2, y2, walls, pad) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    const minX = w.x - pad;
    const maxX = w.x + w.w + pad;
    const minY = w.y - pad;
    const maxY = w.y + w.h + pad;

    let txMin, txMax;
    if (Math.abs(dx) < 1e-9) {
      if (x1 <= minX || x1 >= maxX) continue;
      txMin = -Infinity;
      txMax = Infinity;
    } else {
      const t1 = (minX - x1) / dx;
      const t2 = (maxX - x1) / dx;
      txMin = Math.min(t1, t2);
      txMax = Math.max(t1, t2);
    }

    let tyMin, tyMax;
    if (Math.abs(dy) < 1e-9) {
      if (y1 <= minY || y1 >= maxY) continue;
      tyMin = -Infinity;
      tyMax = Infinity;
    } else {
      const t1 = (minY - y1) / dy;
      const t2 = (maxY - y1) / dy;
      tyMin = Math.min(t1, t2);
      tyMax = Math.max(t1, t2);
    }

    const tEnter = Math.max(txMin, tyMin);
    const tExit = Math.min(txMax, tyMax);
    if (tEnter <= tExit && tExit > 0 && tEnter >= 0 && tEnter <= 1) {
      return true;
    }
  }
  return false;
}

function rayDistance(ox, oy, angle, maxDist, walls, pad) {
  const dx = Math.cos(angle) * maxDist;
  const dy = Math.sin(angle) * maxDist;
  let bestT = 1;
  for (let i = 0; i < walls.length; i++) {
    const w = walls[i];
    const minX = w.x - pad;
    const maxX = w.x + w.w + pad;
    const minY = w.y - pad;
    const maxY = w.y + w.h + pad;

    let txMin, txMax;
    if (Math.abs(dx) < 1e-9) {
      if (ox <= minX || ox >= maxX) continue;
      txMin = -Infinity;
      txMax = Infinity;
    } else {
      const t1 = (minX - ox) / dx;
      const t2 = (maxX - ox) / dx;
      txMin = Math.min(t1, t2);
      txMax = Math.max(t1, t2);
    }

    let tyMin, tyMax;
    if (Math.abs(dy) < 1e-9) {
      if (oy <= minY || oy >= maxY) continue;
      tyMin = -Infinity;
      tyMax = Infinity;
    } else {
      const t1 = (minY - oy) / dy;
      const t2 = (maxY - oy) / dy;
      tyMin = Math.min(t1, t2);
      tyMax = Math.max(t1, t2);
    }

    const tEnter = Math.max(txMin, tyMin);
    const tExit = Math.min(txMax, tyMax);
    if (tEnter <= tExit && tExit > 0 && tEnter >= 0 && tEnter < bestT) {
      bestT = tEnter;
    }
  }
  return bestT * maxDist;
}

function ai(state) {
  const { you, tanks, arena, env, round, frame } = state;
  if (!you.alive) {
    return { forward: false, backward: false, left: false, right: false, fire: false };
  }

  if (round !== lastRound) {
    lastRound = round;
    turnBias = (round % 2 === 0) ? 1 : -1;
    stuckTicks = 0;
  }

  const walls = arena.walls;
  const enemies = tanks.filter((t) => !t.isYou && t.alive);
  let target = null;
  let bestEnemyDist = Infinity;
  for (let i = 0; i < enemies.length; i++) {
    const e = enemies[i];
    const d = Math.hypot(e.x - you.x, e.y - you.y);
    if (d < bestEnemyDist) {
      bestEnemyDist = d;
      target = e;
    }
  }

  // Check direct line of sight to nearest enemy
  let hasLOS = false;
  let aimErr = Math.PI;
  if (target) {
    hasLOS = !segmentHitsWall(you.x, you.y, target.x, target.y, walls, 3.0);
    const desired = Math.atan2(target.y - you.y, target.x - you.x);
    aimErr = angleDiff(desired, you.angle);
  }

  // Forward whisker sensors for wall avoidance
  const lookDist = env.cell * 1.4;
  const distFront = rayDistance(you.x, you.y, you.angle, lookDist, walls, env.tankR * 0.7);
  const distLeft = rayDistance(you.x, you.y, you.angle - 0.65, lookDist, walls, env.tankR * 0.7);
  const distRight = rayDistance(you.x, you.y, you.angle + 0.65, lookDist, walls, env.tankR * 0.7);

  const speed = Math.hypot(you.vx, you.vy);
  if (speed < 0.25) stuckTicks += 1;
  else stuckTicks = 0;

  let forward = true;
  let backward = false;
  let left = false;
  let right = false;
  let fire = false;

  if (hasLOS && target) {
    // Turn toward enemy when visible
    if (aimErr < -0.06) left = true;
    else if (aimErr > 0.06) right = true;

    // Keep moderate distance while shooting
    if (bestEnemyDist < env.cell * 1.1) {
      forward = false;
      backward = true;
    } else if (distFront < env.cell * 0.55) {
      forward = false;
    }

    // Fire when aligned and not firing point-blank into a wall
    const wallAhead = rayDistance(you.x, you.y, you.angle, 28, walls, 2.5);
    if (Math.abs(aimErr) < 0.14 && wallAhead > 22 && you.bullets < env.bmax) {
      fire = true;
    }
  } else {
    // Wall-following patrol
    if (stuckTicks > 6) {
      forward = false;
      backward = true;
      if (turnBias > 0) right = true;
      else left = true;
      if (stuckTicks > 12) {
        turnBias = -turnBias;
        stuckTicks = 0;
      }
    } else if (distFront < env.cell * 0.65) {
      forward = distFront > env.cell * 0.32;
      if (distLeft > distRight + 4) left = true;
      else if (distRight > distLeft + 4) right = true;
      else if (turnBias > 0) right = true;
      else left = true;
    } else {
      // Gentle steering toward more open space
      if (distLeft > distRight + 14) left = true;
      else if (distRight > distLeft + 14) right = true;
      else if ((frame >> 6) % 5 === 0) {
        if (turnBias > 0) right = true;
        else left = true;
      }
    }
  }

  return { forward, backward, left, right, fire };
}
