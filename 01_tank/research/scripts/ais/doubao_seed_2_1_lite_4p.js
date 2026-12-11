let mem = {
  round: -1,
  path: null,
  goalCell: null,
  lastPathFrame: -999,
  lastAimFrame: -999,
  aim: null,
  enemies: {},
  stuckStart: null,
  lastFire: -1000
};

function ai(state) {
  const env = state.env;
  const arena = state.arena;
  const cell = env.cell;
  const me = state.you;

  if (mem.round !== state.round) {
    mem.round = state.round;
    mem.path = null;
    mem.goalCell = null;
    mem.lastPathFrame = -999;
    mem.lastAimFrame = -999;
    mem.aim = null;
    mem.enemies = {};
    mem.stuckStart = null;
    mem.lastFire = -1000;
  }

  if (!me.alive) return {};

  const wrap = (a) => {
    while (a > Math.PI) a -= 2 * Math.PI;
    while (a < -Math.PI) a += 2 * Math.PI;
    return a;
  };

  const circleRect = (x, y, r, rx, ry, rw, rh) => {
    const cx = Math.max(rx, Math.min(x, rx + rw));
    const cy = Math.max(ry, Math.min(y, ry + rh));
    const dx = x - cx;
    const dy = y - cy;
    return dx * dx + dy * dy < r * r;
  };

  const free = (x, y, r) => {
    for (const w of arena.walls) {
      if (circleRect(x, y, r, w.x, w.y, w.w, w.h)) return false;
    }
    return true;
  };

  const lineClear = (x0, y0, x1, y1, r) => {
    const d = Math.hypot(x1 - x0, y1 - y0);
    const steps = Math.max(1, Math.ceil(d / 8));
    for (let i = 0; i <= steps; i++) {
      const t = i / steps;
      const x = x0 + (x1 - x0) * t;
      const y = y0 + (y1 - y0) * t;
      if (!free(x, y, r)) return false;
    }
    return true;
  };

  // Track enemy velocities using frame deltas.
  for (const t of state.tanks) {
    if (t.isYou) continue;
    if (!t.alive) {
      delete mem.enemies[t.id];
      continue;
    }
    const h = mem.enemies[t.id] || (mem.enemies[t.id] = {});
    if (h.frame && h.frame !== state.frame) {
      h.vx = (t.x - h.x) / (state.frame - h.frame);
      h.vy = (t.y - h.y) / (state.frame - h.frame);
    }
    h.x = t.x;
    h.y = t.y;
    h.frame = state.frame;
  }

  const enemies = state.tanks.filter((t) => !t.isYou && t.alive);
  let target = null;
  if (enemies.length) {
    let best = Infinity;
    for (const t of enemies) {
      const d = (t.x - me.x) * (t.x - me.x) + (t.y - me.y) * (t.y - me.y);
      if (d < best) {
        best = d;
        target = t;
      }
    }
  }

  // Stuck detection: every ~60 physical frames, if barely moved, drop path.
  if (!mem.stuckStart || state.frame - mem.stuckStart.frame > 60) {
    if (mem.stuckStart) {
      const dx = me.x - mem.stuckStart.x;
      const dy = me.y - mem.stuckStart.y;
      if (dx * dx + dy * dy < 144) mem.path = null;
    }
    mem.stuckStart = { x: me.x, y: me.y, frame: state.frame };
  }

  const cols = Math.floor(arena.width / cell);
  const rows = Math.floor(arena.height / cell);
  const myc = Math.max(0, Math.min(cols - 1, Math.floor(me.x / cell)));
  const myr = Math.max(0, Math.min(rows - 1, Math.floor(me.y / cell)));

  let goalCell = null;
  if (target) {
    const gc = Math.max(0, Math.min(cols - 1, Math.floor(target.x / cell)));
    const gr = Math.max(0, Math.min(rows - 1, Math.floor(target.y / cell)));
    goalCell = gc + gr * cols;
  }

  // BFS pathfinding on the 80px grid.
  if (!mem.path || state.frame - mem.lastPathFrame > 16 || mem.goalCell !== goalCell) {
    const grid = new Array(cols * rows).fill(true);
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        const x = c * cell + cell / 2;
        const y = r * cell + cell / 2;
        grid[r * cols + c] = free(x, y, 10);
      }
    }

    const start = myc + myr * cols;
    if (grid[start] && goalCell !== null && grid[goalCell]) {
      const prev = new Array(cols * rows).fill(-1);
      const q = [start];
      prev[start] = start;

      while (q.length) {
        const cur = q.shift();
        if (cur === goalCell) break;
        const cc = cur % cols;
        const cr = Math.floor(cur / cols);

        for (const dc of [-1, 1]) {
          const nc = cc + dc;
          if (nc < 0 || nc >= cols) continue;
          const ni = cr * cols + nc;
          if (!grid[ni] || prev[ni] !== -1) continue;
          const mx = (cc + nc) / 2 * cell + cell / 2;
          const my = cr * cell + cell / 2;
          if (!free(mx, my, 10)) continue;
          prev[ni] = cur;
          q.push(ni);
        }

        for (const dr of [-1, 1]) {
          const nr = cr + dr;
          if (nr < 0 || nr >= rows) continue;
          const ni = nr * cols + cc;
          if (!grid[ni] || prev[ni] !== -1) continue;
          const mx = cc * cell + cell / 2;
          const my = (cr + nr) / 2 * cell + cell / 2;
          if (!free(mx, my, 10)) continue;
          prev[ni] = cur;
          q.push(ni);
        }
      }

      if (prev[goalCell] !== -1) {
        const p = [];
        let cur = goalCell;
        while (cur !== start) {
          p.push(cur);
          cur = prev[cur];
        }
        p.push(start);
        p.reverse();
        mem.path = p;
      }
    }

    mem.lastPathFrame = state.frame;
    mem.goalCell = goalCell;
  }

  // Pick a visible waypoint along the path.
  let way = null;
  if (mem.path && mem.path.length) {
    while (mem.path.length > 1) {
      const c = mem.path[0];
      const x = (c % cols) * cell + cell / 2;
      const y = Math.floor(c / cols) * cell + cell / 2;
      if ((x - me.x) * (x - me.x) + (y - me.y) * (y - me.y) < 20 * 20) {
        mem.path.shift();
      } else break;
    }

    let choose = 0;
    for (let i = 0; i < mem.path.length; i++) {
      const c = mem.path[i];
      const x = (c % cols) * cell + cell / 2;
      const y = Math.floor(c / cols) * cell + cell / 2;
      if (lineClear(me.x, me.y, x, y, 10)) choose = i;
    }

    const c = mem.path[choose];
    way = {
      x: (c % cols) * cell + cell / 2,
      y: Math.floor(c / cols) * cell + cell / 2
    };
  }

  // Bullet simulation for aiming.
  const simulateShot = (sx, sy, ang, enemy) => {
    let x = sx;
    let y = sy;
    let vx = Math.cos(ang) * 3.4 + me.vx * 0.35;
    let vy = Math.sin(ang) * 3.4 + me.vy * 0.35;

    for (let f = 0; f < 140; f++) {
      for (let s = 0; s < 3; s++) {
        x += vx / 3;
        y += vy / 3;

        for (const w of arena.walls) {
          const rr = 2.5;
          if (circleRect(x, y, rr, w.x, w.y, w.w, w.h)) {
            const ox1 = x - (w.x - rr);
            const ox2 = w.x + w.w + rr - x;
            const oy1 = y - (w.y - rr);
            const oy2 = w.y + w.h + rr - y;
            const mx = Math.min(ox1, ox2);
            const my = Math.min(oy1, oy2);

            if (mx < my) {
              vx = -vx;
              if (ox1 < ox2) x = w.x - rr;
              else x = w.x + w.w + rr;
            } else {
              vy = -vy;
              if (oy1 < oy2) y = w.y - rr;
              else y = w.y + w.h + rr;
            }
          }
        }
      }

      if (f > 6) {
        const dx = x - enemy.x;
        const dy = y - enemy.y;
        if (dx * dx + dy * dy < 12 * 12) return { frames: f };
      }
    }
    return null;
  };

  // Cache aim angle periodically.
  if (target && state.frame - mem.lastAimFrame > 16) {
    const h = mem.enemies[target.id];
    const px = target.x + (h ? h.vx : 0) * 6;
    const py = target.y + (h ? h.vy : 0) * 6;
    const base = Math.atan2(py - me.y, px - me.x);
    let best = null;

    for (let k = 0; k < 36; k++) {
      const a = base + (k / 36) * Math.PI * 2 - Math.PI;
      const res = simulateShot(
        me.x + Math.cos(a) * 12,
        me.y + Math.sin(a) * 12,
        a,
        target
      );
      if (res && (!best || res.frames < best.frames)) {
        best = { angle: a, frames: res.frames };
      }
    }

    mem.aim = best;
    mem.lastAimFrame = state.frame;
  }

  let up = false;
  let down = false;
  let left = false;
  let right = false;
  let fire = false;

  // Choose desired heading: waypoint by default, aim when solution is close.
  let targetAngle = me.angle;
  if (way) {
    targetAngle = Math.atan2(way.y - me.y, way.x - me.x);
  } else if (mem.aim) {
    targetAngle = mem.aim.angle;
  }

  if (mem.aim && target) {
    const da = wrap(mem.aim.angle - me.angle);
    if (Math.abs(da) < 0.8) targetAngle = mem.aim.angle;
  }

  const diff = wrap(targetAngle - me.angle);
  if (diff > 0.13) right = true;
  else if (diff < -0.13) left = true;
  else up = true;

  // Fire only when aimed and respecting hard limits.
  if (mem.aim && target) {
    const da = wrap(mem.aim.angle - me.angle);
    if (
      Math.abs(da) < 0.16 &&
      me.bullets < 5 &&
      state.frame - mem.lastFire >= 10
    ) {
      fire = true;
      mem.lastFire = state.frame;
    }
  }

  // Simple dodge for incoming nearby bullets.
  for (const b of state.bullets) {
    if (b.owner === me.id) continue;
    const d = Math.hypot(b.x - me.x, b.y - me.y);
    if (d < 60) {
      const dx = me.x - b.x;
      const dy = me.y - b.y;
      const dot = b.vx * dx + b.vy * dy;
      if (dot > 0) {
        const pa = Math.atan2(b.vy, b.vx) + Math.PI / 2;
        const pd = wrap(pa - me.angle);
        if (pd > 0) {
          left = true;
          right = false;
        } else {
          right = true;
          left = false;
        }
        up = false;
        down = true;
        break;
      }
    }
  }

  return { up, down, left, right, fire };
}
