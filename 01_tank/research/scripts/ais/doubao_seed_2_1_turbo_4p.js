function ai(state) {
    // 顶层跨帧记忆
    let lastRound = -1;
    let grid = null;
    let gridCols = 0;
    let gridRows = 0;
    let enemyHistory = new Map(); // id -> {x, y, frame, vx, vy}
    let pathCache = null;
    let pathTargetKey = null;
    let lastPathFrame = 0;
    let stuckCheck = { x: 0, y: 0, frame: 0, stuck: false };
    let fireCooldown = 0;
    let trajectoryCache = null;
    let lastTrajFrame = 0;
    let currentWaypoint = null;
    let lastMoveDecision = { up: false, down: false, left: false, right: false };
    let decisionStability = 0;
    let lastTargetId = null;
    
    const { you, tanks, bullets, arena, env, frame, round } = state;
    
    if (!you.alive) return { up: false, down: false, left: false, right: false, fire: false };
    
    // 换轮重置
    if (round !== lastRound) {
        lastRound = round;
        grid = null;
        gridCols = 0;
        gridRows = 0;
        enemyHistory.clear();
        pathCache = null;
        pathTargetKey = null;
        lastPathFrame = 0;
        stuckCheck = { x: you.x, y: you.y, frame: frame, stuck: false };
        fireCooldown = 0;
        trajectoryCache = null;
        lastTrajFrame = 0;
        currentWaypoint = null;
        lastMoveDecision = { up: false, down: false, left: false, right: false };
        decisionStability = 0;
        lastTargetId = null;
    }
    
    // 更新开火冷却
    if (fireCooldown > 0) {
        fireCooldown = Math.max(0, fireCooldown - 4);
    }
    
    // 构建寻路网格（每个格子是 env.cell 大小）
    if (!grid) {
        gridCols = Math.floor(arena.width / env.cell);
        gridRows = Math.floor(arena.height / env.cell);
        grid = [];
        
        for (let gy = 0; gy < gridRows; gy++) {
            grid[gy] = [];
            for (let gx = 0; gx < gridCols; gx++) {
                const cx = gx * env.cell + env.cell / 2;
                const cy = gy * env.cell + env.cell / 2;
                // 检查格子中心是否可通行（坦克半径9px + 余量）
                const r = env.tankR + 2;
                let passable = true;
                
                for (const wall of arena.walls) {
                    const closestX = Math.max(wall.x, Math.min(cx, wall.x + wall.w));
                    const closestY = Math.max(wall.y, Math.min(cy, wall.y + wall.h));
                    const dx = cx - closestX;
                    const dy = cy - closestY;
                    if (dx * dx + dy * dy < r * r) {
                        passable = false;
                        break;
                    }
                }
                
                grid[gy][gx] = {
                    x: cx,
                    y: cy,
                    passable: passable,
                    neighbors: []
                };
            }
        }
        
        // 建立邻居关系，检查格子间的边是否可通行
        for (let gy = 0; gy < gridRows; gy++) {
            for (let gx = 0; gx < gridCols; gx++) {
                if (!grid[gy][gx].passable) continue;
                const dirs = [[1, 0], [-1, 0], [0, 1], [0, -1]];
                for (const [dx, dy] of dirs) {
                    const nx = gx + dx;
                    const ny = gy + dy;
                    if (nx < 0 || nx >= gridCols || ny < 0 || ny >= gridRows) continue;
                    if (!grid[ny][nx].passable) continue;
                    
                    // 检查两个格子中心连线是否可通行（扫掠坦克半径）
                    const x1 = grid[gy][gx].x;
                    const y1 = grid[gy][gx].y;
                    const x2 = grid[ny][nx].x;
                    const y2 = grid[ny][nx].y;
                    
                    if (isLinePassable(x1, y1, x2, y2, env.tankR + 1, arena.walls)) {
                        grid[gy][gx].neighbors.push({ gx: nx, gy: ny });
                    }
                }
            }
        }
    }
    
    // 更新敌人历史和速度估计
    const aliveEnemies = tanks.filter(t => !t.isYou && t.alive);
    const currentEnemyIds = new Set(aliveEnemies.map(t => t.id));
    
    // 清理死亡敌人的历史
    for (const id of enemyHistory.keys()) {
        if (!currentEnemyIds.has(id)) {
            enemyHistory.delete(id);
        }
    }
    
    for (const enemy of aliveEnemies) {
        const prev = enemyHistory.get(enemy.id);
        if (prev) {
            const dt = frame - prev.frame;
            if (dt > 0) {
                const vx = (enemy.x - prev.x) / dt;
                const vy = (enemy.y - prev.y) / dt;
                enemyHistory.set(enemy.id, { 
                    x: enemy.x, 
                    y: enemy.y, 
                    frame: frame, 
                    vx: vx * 0.6 + prev.vx * 0.4, 
                    vy: vy * 0.6 + prev.vy * 0.4 
                });
            }
        } else {
            enemyHistory.set(enemy.id, { x: enemy.x, y: enemy.y, frame: frame, vx: 0, vy: 0 });
        }
    }
    
    // 选择目标（最近的敌人）
    let target = null;
    let minDist = Infinity;
    for (const enemy of aliveEnemies) {
        const dx = enemy.x - you.x;
        const dy = enemy.y - you.y;
        const dist = dx * dx + dy * dy;
        if (dist < minDist) {
            minDist = dist;
            target = enemy;
        }
    }
    
    // 卡死检测
    if (frame - stuckCheck.frame >= 60) {
        const dx = you.x - stuckCheck.x;
        const dy = you.y - stuckCheck.y;
        const dist = Math.sqrt(dx * dx + dy * dy);
        stuckCheck.stuck = dist < 12;
        stuckCheck.x = you.x;
        stuckCheck.y = you.y;
        stuckCheck.frame = frame;
        
        if (stuckCheck.stuck) {
            pathCache = null;
            currentWaypoint = null;
        }
    }
    
    // 子弹威胁检测
    let dangerousBullets = [];
    const myR = 12; // 命中半径
    
    for (const bullet of bullets) {
        if (bullet.owner === you.id) continue; // 自己的子弹暂时不考虑（前20帧安全）
        
        // 简单预测子弹未来120帧的轨迹，看是否会接近自己
        let bx = bullet.x;
        let by = bullet.y;
        let bvx = bullet.vx;
        let bvy = bullet.vy;
        
        for (let t = 1; t <= 80; t += 2) {
            // 预测位置（简化：不考虑反弹，先直线预测）
            const px = bx + bvx * t;
            const py = by + bvy * t;
            
            // 计算与我的当前位置的距离（考虑我可能移动）
            // 先假设我不动，保守估计
            const dx = px - you.x;
            const dy = py - you.y;
            const dist = Math.sqrt(dx * dx + dy * dy);
            
            if (dist < myR + 20) {
                dangerousBullets.push({ bullet, timeToHit: t, dist: dist });
                break;
            }
            
            // 如果子弹出界了就不用考虑了
            if (px < 0 || px > arena.width || py < 0 || py > arena.height) break;
        }
    }
    
    // 按威胁程度排序（时间越近越危险）
    dangerousBullets.sort((a, b) => a.timeToHit - b.timeToHit);
    
    // 计算坦克所在格子
    const myGX = Math.floor(you.x / env.cell);
    const myGY = Math.floor(you.y / env.cell);
    
    // 寻路到目标附近
    let path = null;
    
    if (target) {
        const targetGX = Math.floor(target.x / env.cell);
        const targetGY = Math.floor(target.y / env.cell);
        const targetKey = `${myGX},${myGY}->${targetGX},${targetGY}`;
        
        // 每16帧或目标变化时重算路径
        if (pathCache && pathTargetKey === targetKey && frame - lastPathFrame < 16 && !stuckCheck.stuck) {
            path = pathCache;
        } else {
            // BFS寻路
            path = bfsPath(myGX, myGY, targetGX, targetGY, grid, gridCols, gridRows);
            if (path) {
                pathCache = path;
                pathTargetKey = targetKey;
                lastPathFrame = frame;
            }
        }
    }
    
    // 简化路径（视线可达的点合并）
    let simplifiedPath = [];
    if (path && path.length > 0) {
        simplifiedPath = [path[0]];
        let lastIdx = 0;
        
        for (let i = path.length - 1; i > lastIdx; i--) {
            const p1 = simplifiedPath[simplifiedPath.length - 1];
            const p2 = path[i];
            if (isLinePassable(p1.x, p1.y, p2.x, p2.y, env.tankR + 3, arena.walls)) {
                simplifiedPath.push(p2);
                lastIdx = i;
                break;
            }
        }
        
        // 如果没找到远的，就找下一个
        if (simplifiedPath.length === 1 && path.length > 1) {
            simplifiedPath.push(path[1]);
        }
    }
    
    // 决定当前航点
    if (simplifiedPath.length > 1) {
        // 检查是否到达当前航点附近
        if (!currentWaypoint) {
            currentWaypoint = simplifiedPath[1];
        } else {
            const dx = you.x - currentWaypoint.x;
            const dy = you.y - currentWaypoint.y;
            if (Math.sqrt(dx * dx + dy * dy) < env.cell * 0.4) {
                // 到达，取下一个
                const idx = simplifiedPath.findIndex(p => 
                    Math.abs(p.x - currentWaypoint.x) < 1 && Math.abs(p.y - currentWaypoint.y) < 1
                );
                if (idx >= 0 && idx < simplifiedPath.length - 1) {
                    currentWaypoint = simplifiedPath[idx + 1];
                } else if (simplifiedPath.length > 1) {
                    currentWaypoint = simplifiedPath[1];
                }
            }
        }
    } else if (target) {
        // 没有路径，直接朝目标（可能在同一格）
        currentWaypoint = { x: target.x, y: target.y };
    }
    
    // 计算移动控制
    let move = { up: false, down: false, left: false, right: false };
    
    if (dangerousBullets.length > 0 && dangerousBullets[0].timeToHit < 40) {
        // 紧急躲弹：向垂直于子弹方向移动
        const bullet = dangerousBullets[0].bullet;
        const bAngle = Math.atan2(bullet.vy, bullet.vx);
        // 垂直方向
        const perpAngle1 = bAngle + Math.PI / 2;
        const perpAngle2 = bAngle - Math.PI / 2;
        
        // 选择离墙远的方向
        const p1x = you.x + Math.cos(perpAngle1) * 30;
        const p1y = you.y + Math.sin(perpAngle1) * 30;
        const p2x = you.x + Math.cos(perpAngle2) * 30;
        const p2y = you.y + Math.sin(perpAngle2) * 30;
        
        let targetAngle = perpAngle1;
        let d1 = distToNearestWall(p1x, p1y, arena.walls);
        let d2 = distToNearestWall(p2x, p2y, arena.walls);
        
        if (d2 > d1) {
            targetAngle = perpAngle2;
        }
        
        // 转向并前进
        const angleDiff = normalizeAngle(targetAngle - you.angle);
        if (Math.abs(angleDiff) > 0.15) {
            if (angleDiff > 0) {
                move.right = true;
            } else {
                move.left = true;
            }
        }
        move.up = true;
        
    } else if (currentWaypoint && target) {
        // 正常寻路移动
        const dx = currentWaypoint.x - you.x;
        const dy = currentWaypoint.y - you.y;
        const targetAngle = Math.atan2(dy, dx);
        let angleDiff = normalizeAngle(targetAngle - you.angle);
        
        const distToWaypoint = Math.sqrt(dx * dx + dy * dy);
        
        // 如果距离近且角度差大，考虑倒车或转向
        if (Math.abs(angleDiff) > Math.PI * 0.6 && distToWaypoint < env.cell * 0.8) {
            // 角度差太大，倒车可能更快
            const reverseAngle = normalizeAngle(targetAngle - you.angle + Math.PI);
            if (Math.abs(reverseAngle) < Math.abs(angleDiff)) {
                angleDiff = reverseAngle;
                if (Math.abs(angleDiff) > 0.15) {
                    if (angleDiff > 0) {
                        move.right = true;
                    } else {
                        move.left = true;
                    }
                }
                move.down = true;
            } else {
                if (Math.abs(angleDiff) > 0.15) {
                    if (angleDiff > 0) {
                        move.right = true;
                    } else {
                        move.left = true;
                    }
                }
                move.up = true;
            }
        } else {
            if (Math.abs(angleDiff) > 0.15) {
                if (angleDiff > 0) {
                    move.right = true;
                } else {
                    move.left = true;
                }
            }
            // 角度差不大时前进
            if (Math.abs(angleDiff) < Math.PI * 0.4) {
                move.up = true;
            }
        }
        
        // 卡死处理
        if (stuckCheck.stuck) {
            // 随机倒车转向
            move.up = false;
            move.down = true;
            if (Math.random() > 0.5) {
                move.left = true;
                move.right = false;
            } else {
                move.right = true;
                move.left = false;
            }
        }
    }
    
    // 决策稳定性：避免频繁切换
    const decisionDiff = 
        (move.up !== lastMoveDecision.up ? 1 : 0) +
        (move.down !== lastMoveDecision.down ? 1 : 0) +
        (move.left !== lastMoveDecision.left ? 1 : 0) +
        (move.right !== lastMoveDecision.right ? 1 : 0);
    
    if (decisionDiff >= 3 && decisionStability < 2) {
        // 变化太大，保持上一次决策
        move = { ...lastMoveDecision };
        decisionStability++;
    } else {
        decisionStability = 0;
        lastMoveDecision = { ...move };
    }
    
    // 瞄准与开火
    let fire = false;
    let aimAngle = you.angle;
    
    if (target && you.bullets < env.bmax && fireCooldown <= 0) {
        // 计算最佳射击角度（考虑反弹）
        const bestAngle = calculateBestShot(you, target, enemyHistory.get(target.id), arena, env);
        
        if (bestAngle !== null) {
            aimAngle = bestAngle;
            const angleDiff = Math.abs(normalizeAngle(aimAngle - you.angle));
            
            // 角度足够准就开火
            if (angleDiff < 0.12) {
                fire = true;
                fireCooldown = env.fcool;
            } else {
                // 调整瞄准
                const diff = normalizeAngle(aimAngle - you.angle);
                if (diff > 0) {
                    move.right = true;
                    move.left = false;
                } else {
                    move.left = true;
                    move.right = false;
                }
                // 瞄准时可以继续移动但慢点
                // move.up = move.up && Math.abs(diff) < Math.PI * 0.3;
            }
        }
    }
    
    return {
        up: move.up,
        down: move.down,
        left: move.left,
        right: move.right,
        fire: fire
    };
    
    // ===== 工具函数 =====
    
    function normalizeAngle(angle) {
        while (angle > Math.PI) angle -= Math.PI * 2;
        while (angle < -Math.PI) angle += Math.PI * 2;
        return angle;
    }
    
    function isLinePassable(x1, y1, x2, y2, r, walls) {
        // 线段扫掠碰撞检测：检查圆从(x1,y1)移动到(x2,y2)是否与墙碰撞
        const steps = Math.ceil(Math.sqrt((x2-x1)**2 + (y2-y1)**2) / 8);
        for (let i = 0; i <= steps; i++) {
            const t = i / steps;
            const px = x1 + (x2 - x1) * t;
            const py = y1 + (y2 - y1) * t;
            
            for (const wall of walls) {
                const closestX = Math.max(wall.x, Math.min(px, wall.x + wall.w));
                const closestY = Math.max(wall.y, Math.min(py, wall.y + wall.h));
                const dx = px - closestX;
                const dy = py - closestY;
                if (dx * dx + dy * dy < r * r) {
                    return false;
                }
            }
        }
        return true;
    }
    
    function distToNearestWall(x, y, walls) {
        let minDist = Infinity;
        for (const wall of walls) {
            const closestX = Math.max(wall.x, Math.min(x, wall.x + wall.w));
            const closestY = Math.max(wall.y, Math.min(y, wall.y + wall.h));
            const dx = x - closestX;
            const dy = y - closestY;
            const dist = Math.sqrt(dx * dx + dy * dy);
            if (dist < minDist) minDist = dist;
        }
        // 边界也算
        minDist = Math.min(minDist, x, y, arena.width - x, arena.height - y);
        return minDist;
    }
    
    function bfsPath(startGX, startGY, endGX, endGY, grid, cols, rows) {
        if (startGX < 0 || startGX >= cols || startGY < 0 || startGY >= rows) return null;
        if (endGX < 0 || endGX >= cols || endGY < 0 || endGY >= rows) return null;
        if (!grid[startGY][startGX].passable || !grid[endGY][endGX].passable) return null;
        
        if (startGX === endGX && startGY === endGY) {
            return [{ x: grid[startGY][startGX].x, y: grid[startGY][startGX].y, gx: startGX, gy: startGY }];
        }
        
        const visited = new Set();
        const queue = [{ gx: startGX, gy: startGY, path: [] }];
        visited.add(`${startGX},${startGY}`);
        
        const maxIter = cols * rows;
        let iter = 0;
        
        while (queue.length > 0 && iter < maxIter) {
            iter++;
            const current = queue.shift();
            const cell = grid[current.gy][current.gx];
            
            for (const neighbor of cell.neighbors) {
                const key = `${neighbor.gx},${neighbor.gy}`;
                if (visited.has(key)) continue;
                visited.add(key);
                
                const newPath = [...current.path, { gx: current.gx, gy: current.gy, x: cell.x, y: cell.y }];
                
                if (neighbor.gx === endGX && neighbor.gy === endGY) {
                    const endCell = grid[neighbor.gy][neighbor.gx];
                    newPath.push({ gx: neighbor.gx, gy: neighbor.gy, x: endCell.x, y: endCell.y });
                    return newPath;
                }
                
                queue.push({ gx: neighbor.gx, gy: neighbor.gy, path: newPath });
            }
        }
        
        return null;
    }
    
    function calculateBestShot(you, target, targetVel, arena, env) {
        // 多方向弹道预测，找能命中的角度
        const bulletSpeed = env.bspd;
        const tankSpeedContrib = 0.35;
        
        // 粗扫24个方向
        const numRough = 24;
        let bestAngle = null;
        let bestScore = -Infinity;
        
        for (let i = 0; i < numRough; i++) {
            const angle = (i / numRough) * Math.PI * 2;
            const score = simulateShot(angle, you, target, targetVel, arena, env, 120);
            if (score > bestScore) {
                bestScore = score;
                bestAngle = angle;
            }
        }
        
        // 细化最佳角度附近
        if (bestAngle !== null) {
            const fineStep = 0.05;
            for (let d = -2; d <= 2; d++) {
                if (d === 0) continue;
                const angle = bestAngle + d * fineStep;
                const score = simulateShot(angle, you, target, targetVel, arena, env, 120);
                if (score > bestScore) {
                    bestScore = score;
                    bestAngle = angle;
                }
            }
        }
        
        // 只有分数足够高才返回
        if (bestScore > 0.5) {
            return bestAngle;
        }
        return null;
    }
    
    function simulateShot(angle, you, target, targetVel, arena, env, maxFrames) {
        // 计算子弹初速度
        const tankVX = you.vx || 0;
        const tankVY = you.vy || 0;
        let bvx = Math.cos(angle) * env.bspd + tankVX * 0.35;
        let bvy = Math.sin(angle) * env.bspd + tankVY * 0.35;
        
        let bx = you.x + Math.cos(angle) * 12; // 炮口位置
        let by = you.y + Math.sin(angle) * 12;
        
        // 目标预测位置
        let tx = target.x;
        let ty = target.y;
        let tvx = targetVel ? targetVel.vx : 0;
        let tvy = targetVel ? targetVel.vy : 0;
        
        const bulletR = 2.5;
        const hitR = 12;
        
        let minDist = Infinity;
        let hitFrame = -1;
        
        for (let t = 1; t <= maxFrames; t++) {
            // 移动子弹（每帧3子步，简化为每帧一次，但用较小步长检测）
            const substeps = 2;
            const stepVX = bvx / substeps;
            const stepVY = bvy / substeps;
            
            for (let s = 0; s < substeps; s++) {
                bx += stepVX;
                by += stepVY;
                
                // 墙碰撞检测与反弹
                for (const wall of arena.walls) {
                    if (bx > wall.x - bulletR && bx < wall.x + wall.w + bulletR &&
                        by > wall.y - bulletR && by < wall.y + wall.h + bulletR) {
                        
                        // 判断从哪个面进入
                        const prevBX = bx - stepVX;
                        const prevBY = by - stepVY;
                        
                        const fromLeft = prevBX <= wall.x - bulletR;
                        const fromRight = prevBX >= wall.x + wall.w + bulletR;
                        const fromTop = prevBY <= wall.y - bulletR;
                        const fromBottom = prevBY >= wall.y + wall.h + bulletR;
                        
                        if (fromLeft || fromRight) {
                            bvx = -bvx;
                            bx = prevBX;
                        }
                        if (fromTop || fromBottom) {
                            bvy = -bvy;
                            by = prevBY;
                        }
                        break;
                    }
                }
                
                // 边界反弹
                if (bx < bulletR) { bx = bulletR; bvx = -bvx; }
                if (bx > arena.width - bulletR) { bx = arena.width - bulletR; bvx = -bvx; }
                if (by < bulletR) { by = bulletR; bvy = -bvy; }
                if (by > arena.height - bulletR) { by = arena.height - bulletR; bvy = -bvy; }
            }
            
            // 更新目标位置（简单线性预测）
            tx += tvx;
            ty += tvy;
            
            // 限制目标在场地内
            tx = Math.max(20, Math.min(arena.width - 20, tx));
            ty = Math.max(20, Math.min(arena.height - 20, ty));
            
            // 计算距离
            const dx = bx - tx;
            const dy = by - ty;
            const dist = Math.sqrt(dx * dx + dy * dy);
            
            if (dist < hitR) {
                // 命中！返回高分（越早命中分越高）
                return 2 + (maxFrames - t) / maxFrames;
            }
            
            if (dist < minDist) {
                minDist = dist;
                hitFrame = t;
            }
        }
        
        // 没命中，根据最近距离给分
        if (minDist < 50) {
            return 0.5 + (50 - minDist) / 100;
        }
        return 0;
    }
}
