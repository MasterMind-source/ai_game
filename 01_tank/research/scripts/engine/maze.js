/**
 * Deterministic DFS Maze Generator with loop creation (~12% internal walls opened).
 * Supports narrow (cell=40) and wide (cell=80) configurations on 720x480 arena.
 * Pure ES Module — Browser & Node.js compatible.
 */

import { createPRNG } from './prng.js';

export const DEFAULT_ARENA = Object.freeze({
  width: 720,
  height: 480,
  wallThick: 4,
  openRatio: 0.18,
});

/**
 * Generate a connected DFS maze with ~12% internal walls randomly opened for loops.
 *
 * @param {object} options
 * @param {number} [options.width=720]
 * @param {number} [options.height=480]
 * @param {number} [options.cell=40]       40 (narrow) or 80 (wide)
 * @param {number} [options.wallThick=4]
 * @param {number} [options.openRatio=0.12]
 * @param {import('./prng.js').PRNG|number|string} [options.prng]
 * @returns {{
 *   width: number,
 *   height: number,
 *   cell: number,
 *   wallThick: number,
 *   cols: number,
 *   rows: number,
 *   walls: Array<{x:number, y:number, w:number, h:number}>,
 *   grid: { vWalls: boolean[][], hWalls: boolean[][] },
 *   stats: { internalInitial: number, internalRemovedByLoop: number, wallRectCount: number }
 * }}
 */
export function generateMaze(options = {}) {
  const width = options.width ?? DEFAULT_ARENA.width;
  const height = options.height ?? DEFAULT_ARENA.height;
  const cell = options.cell ?? 80;
  const wallThick = options.wallThick ?? DEFAULT_ARENA.wallThick;
  const openRatio = options.openRatio ?? DEFAULT_ARENA.openRatio;
  const rng =
    options.prng && typeof options.prng.next === 'function'
      ? options.prng
      : createPRNG(options.seed ?? 1);

  const cols = Math.floor(width / cell);
  const rows = Math.floor(height / cell);

  // vWalls[r][c]: vertical wall between (c, r) and (c + 1, r), c in [0, cols - 2]
  const vWalls = Array.from({ length: rows }, () =>
    Array.from({ length: Math.max(0, cols - 1) }, () => true)
  );
  // hWalls[r][c]: horizontal wall between (c, r) and (c, r + 1), r in [0, rows - 2]
  const hWalls = Array.from({ length: Math.max(0, rows - 1) }, () =>
    Array.from({ length: cols }, () => true)
  );

  const visited = Array.from({ length: rows }, () =>
    Array.from({ length: cols }, () => false)
  );

  // Iterative DFS (recursive backtracker) -> guaranteed 100% connected spanning tree
  const startC = rng.int(0, cols - 1);
  const startR = rng.int(0, rows - 1);
  const stack = [[startC, startR]];
  visited[startR][startC] = true;

  const dirs = [
    [1, 0],
    [-1, 0],
    [0, 1],
    [0, -1],
  ];

  while (stack.length > 0) {
    const [c, r] = stack[stack.length - 1];
    const neighbors = [];
    for (let i = 0; i < 4; i++) {
      const nc = c + dirs[i][0];
      const nr = r + dirs[i][1];
      if (nc >= 0 && nc < cols && nr >= 0 && nr < rows && !visited[nr][nc]) {
        neighbors.push([nc, nr]);
      }
    }
    if (neighbors.length === 0) {
      stack.pop();
      continue;
    }
    const [nc, nr] = rng.pick(neighbors);
    if (nc === c + 1) vWalls[r][c] = false;
    else if (nc === c - 1) vWalls[r][nc] = false;
    else if (nr === r + 1) hWalls[r][c] = false;
    else if (nr === r - 1) hWalls[nr][c] = false;

    visited[nr][nc] = true;
    stack.push([nc, nr]);
  }

  // Collect remaining internal walls and knock down ~12% to introduce tactical loops
  const remaining = [];
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols - 1; c++) {
      if (vWalls[r][c]) remaining.push(['v', r, c]);
    }
  }
  for (let r = 0; r < rows - 1; r++) {
    for (let c = 0; c < cols; c++) {
      if (hWalls[r][c]) remaining.push(['h', r, c]);
    }
  }

  rng.shuffle(remaining);
  const removeCount = Math.round(remaining.length * openRatio);
  for (let i = 0; i < removeCount; i++) {
    const [kind, r, c] = remaining[i];
    if (kind === 'v') vWalls[r][c] = false;
    else hWalls[r][c] = false;
  }

  // Build clean merged wall rectangles (outer boundary + collinear internal runs)
  const T = wallThick;
  const halfT = T / 2;
  const walls = [
    { x: 0, y: 0, w: width, h: T },              // Top boundary
    { x: 0, y: height - T, w: width, h: T },     // Bottom boundary
    { x: 0, y: 0, w: T, h: height },             // Left boundary
    { x: width - T, y: 0, w: T, h: height },     // Right boundary
  ];

  // Merge contiguous horizontal internal walls
  for (let r = 0; r < rows - 1; r++) {
    let c = 0;
    while (c < cols) {
      if (!hWalls[r][c]) {
        c++;
        continue;
      }
      const cStart = c;
      while (c < cols && hWalls[r][c]) c++;
      const cEnd = c - 1;
      const x1 = Math.max(0, cStart * cell - halfT);
      const x2 = Math.min(width, (cEnd + 1) * cell + halfT);
      const y = (r + 1) * cell - halfT;
      walls.push({ x: x1, y, w: x2 - x1, h: T });
    }
  }

  // Merge contiguous vertical internal walls
  for (let c = 0; c < cols - 1; c++) {
    let r = 0;
    while (r < rows) {
      if (!vWalls[r][c]) {
        r++;
        continue;
      }
      const rStart = r;
      while (r < rows && vWalls[r][c]) r++;
      const rEnd = r - 1;
      const y1 = Math.max(0, rStart * cell - halfT);
      const y2 = Math.min(height, (rEnd + 1) * cell + halfT);
      const x = (c + 1) * cell - halfT;
      walls.push({ x, y: y1, w: T, h: y2 - y1 });
    }
  }

  return {
    width,
    height,
    cell,
    wallThick: T,
    cols,
    rows,
    walls,
    grid: { vWalls, hWalls },
    stats: {
      internalInitial: remaining.length,
      internalRemovedByLoop: removeCount,
      wallRectCount: walls.length,
    },
  };
}

/**
 * Generate safe, well-separated spawn positions at cell centers.
 *
 * @param {ReturnType<typeof generateMaze>} maze
 * @param {number} count
 * @param {import('./prng.js').PRNG} rng
 * @returns {Array<{x:number, y:number, angle:number, cellX:number, cellY:number}>}
 */
export function generateSpawnPoints(maze, count, rng) {
  const { cols, rows, cell } = maze;
  const allCells = [];
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      allCells.push({
        cellX: c,
        cellY: r,
        x: (c + 0.5) * cell,
        y: (r + 0.5) * cell,
      });
    }
  }

  // Start with strong minimum separation and relax only if map is crowded
  let minDist = Math.max(cell * 3.2, 200);
  let chosen = [];

  for (let attempt = 0; attempt < 25; attempt++) {
    const candidates = allCells.slice();
    rng.shuffle(candidates);
    chosen = [];

    for (const cand of candidates) {
      let ok = true;
      for (const prev of chosen) {
        const d = Math.hypot(cand.x - prev.x, cand.y - prev.y);
        if (d < minDist) {
          ok = false;
          break;
        }
      }
      if (ok) {
        chosen.push(cand);
        if (chosen.length === count) break;
      }
    }
    if (chosen.length === count) break;
    minDist *= 0.85;
  }

  // Final safety fallback if count > relaxed capacity
  if (chosen.length < count) {
    for (const cand of allCells) {
      if (!chosen.includes(cand)) {
        chosen.push(cand);
        if (chosen.length === count) break;
      }
    }
  }

  return chosen.map((pt) => ({
    x: pt.x,
    y: pt.y,
    cellX: pt.cellX,
    cellY: pt.cellY,
    angle: rng.float(-Math.PI, Math.PI),
  }));
}

/**
 * Single-source BFS over `maze.grid` (vWalls / hWalls) from (startCol, startRow).
 * Pure read-only helper used by homing missiles and pathfinding consumers.
 *
 * @param {ReturnType<typeof generateMaze>} maze
 * @param {number} startCol
 * @param {number} startRow
 * @returns {{ cols: number, rows: number, startIdx: number, dist: Int32Array, parent: Int32Array }}
 */
export function bfsMazeGrid(maze, startCol, startRow) {
  const { cols, rows, grid } = maze;
  const { vWalls, hWalls } = grid;
  const sc = Math.max(0, Math.min(cols - 1, startCol | 0));
  const sr = Math.max(0, Math.min(rows - 1, startRow | 0));

  const total = cols * rows;
  const dist = new Int32Array(total).fill(-1);
  const parent = new Int32Array(total).fill(-1);
  const queue = new Int32Array(total);

  const startIdx = sr * cols + sc;
  dist[startIdx] = 0;
  parent[startIdx] = startIdx;

  let head = 0;
  let tail = 0;
  queue[tail++] = startIdx;

  while (head < tail) {
    const cur = queue[head++];
    const c = cur % cols;
    const r = (cur - c) / cols;
    const nextDist = dist[cur] + 1;

    // Right
    if (c + 1 < cols && !vWalls[r][c]) {
      const nIdx = cur + 1;
      if (dist[nIdx] === -1) {
        dist[nIdx] = nextDist;
        parent[nIdx] = cur;
        queue[tail++] = nIdx;
      }
    }
    // Left
    if (c > 0 && !vWalls[r][c - 1]) {
      const nIdx = cur - 1;
      if (dist[nIdx] === -1) {
        dist[nIdx] = nextDist;
        parent[nIdx] = cur;
        queue[tail++] = nIdx;
      }
    }
    // Down
    if (r + 1 < rows && !hWalls[r][c]) {
      const nIdx = cur + cols;
      if (dist[nIdx] === -1) {
        dist[nIdx] = nextDist;
        parent[nIdx] = cur;
        queue[tail++] = nIdx;
      }
    }
    // Up
    if (r > 0 && !hWalls[r - 1][c]) {
      const nIdx = cur - cols;
      if (dist[nIdx] === -1) {
        dist[nIdx] = nextDist;
        parent[nIdx] = cur;
        queue[tail++] = nIdx;
      }
    }
  }

  return { cols, rows, startIdx, dist, parent };
}

/**
 * Trace back from (targetCol, targetRow) to the first neighbor cell after startIdx.
 * Returns null if unreachable or already at the target cell.
 */
export function getMazeNextStepCell(bfs, targetCol, targetRow) {
  const { cols, rows, startIdx, dist, parent } = bfs;
  const tc = Math.max(0, Math.min(cols - 1, targetCol | 0));
  const tr = Math.max(0, Math.min(rows - 1, targetRow | 0));
  const targetIdx = tr * cols + tc;

  if (targetIdx === startIdx || dist[targetIdx] < 0) return null;

  let cur = targetIdx;
  while (parent[cur] !== startIdx && parent[cur] !== -1 && parent[cur] !== cur) {
    cur = parent[cur];
  }
  if (parent[cur] !== startIdx) return null;

  const col = cur % cols;
  const row = (cur - col) / cols;
  return { col, row, steps: dist[targetIdx] };
}
