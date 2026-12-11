local socket = require('socket')
local json = require('balatro_arena.json')
local lobby = {active = os.getenv('BALATRO_ARENA_MODE') == 'lobby'}

local base = os.getenv('BALATRO_ARENA_API_URL') or ''
local focused = os.getenv('BALATRO_ARENA_FOCUS_RUN')
local port = tonumber(base:match('^http://127%.0%.0%.1:(%d+)$'))
assert(not lobby.active or port and port > 0 and port <= 65535, 'lobby requires a loopback API URL')

local C = {
    bg = {0.035, 0.047, 0.067, 1},       -- #090c11
    surface = {0.067, 0.090, 0.125, 1},  -- #111720
    inset = {0.047, 0.071, 0.102, 1},    -- #0c121a
    btn = {0.098, 0.129, 0.173, 1},      -- #19212c
    btn_hover = {0.145, 0.204, 0.286, 1},
    btn_active = {0.086, 0.173, 0.216, 1},
    line = {0.157, 0.204, 0.267, 1},     -- #283444
    line_hi = {0.388, 0.490, 0.616, 1},
    text = {0.898, 0.922, 0.957, 1},     -- #e5ebf4
    muted = {0.635, 0.698, 0.776, 1},    -- #a2b2c6
    cyan = {0.502, 0.851, 0.933, 1},     -- #80d9ee
    green = {0.525, 0.886, 0.725, 1},    -- #86e2b9
    amber = {0.949, 0.769, 0.514, 1},    -- #f2c483
    red = {1.000, 0.643, 0.682, 1},      -- #ffa4ae
}

local DECKS = {
    {'b_red', '红牌组'}, {'b_blue', '蓝牌组'}, {'b_yellow', '黄牌组'}, {'b_green', '绿牌组'},
    {'b_black', '黑牌组'}, {'b_magic', '魔术牌组'}, {'b_nebula', '星云牌组'}, {'b_ghost', '幽灵牌组'},
    {'b_checkered', '方格牌组'}, {'b_plasma', '等离子牌组'},
}
local SPEEDS = {1, 2, 4}
local PACES = {
    {'human', '拟人'}, {'brisk', '紧凑'}, {'slow', '慢放'}, {'instant', '瞬时'},
}

local agents, runs, tournaments, healthy, next_poll
local selected = 1
local deck_idx = 1
local stake = 1
local speed_idx = 1
local pace_idx = 1
local foreground_run = true
local allow_takeover = true
local seed_text = 'ARENA01'
local editing_seed = false
local tourney_concurrency = 2
local status_msg = ''
local history_scroll = 0
local hitboxes = {}
local fonts = {}

local function get_font(size)
    local s = math.max(10, math.floor(size + 0.5))
    if not fonts[s] then
        fonts[s] = love.graphics.newFont('resources/fonts/NotoSansSC-Bold.ttf', s)
    end
    return fonts[s]
end

local function contains(r, x, y)
    return x >= r.x and y >= r.y and x < r.x + r.w and y < r.y + r.h
end

local function request(path, payload)
    local conn = socket.tcp()
    if not conn then return nil, 'socket unavailable' end
    conn:settimeout(0.35, 't')
    local ok, result = pcall(function()
        assert(conn:connect('127.0.0.1', port))
        local body = payload and json.encode(payload) or ''
        local method = payload and 'POST' or 'GET'
        assert(conn:send(method .. ' ' .. path .. ' HTTP/1.1\r\nHost: 127.0.0.1\r\n' ..
            'Connection: close\r\nContent-Type: application/json\r\nContent-Length: ' ..
            #body .. '\r\n\r\n' .. body))
        local status = assert(conn:receive('*l'))
        assert(status:match('^HTTP/1%.[01] 2%d%d '), status)
        local length
        for _ = 1, 32 do
            local header = assert(conn:receive('*l'))
            if header == '' then break end
            length = tonumber(header:lower():match('^content%-length:%s*(%d+)$')) or length
        end
        assert(length and length <= 1024 * 1024)
        return json.decode(assert(conn:receive(length)))
    end)
    conn:close()
    if ok then return result end
    return nil, tostring(result)
end

local function start_selected_run()
    if not agents or not agents[selected] then return end
    local payload = {
        agent = agents[selected].id,
        deck = DECKS[deck_idx][1],
        stake = stake,
        speed = SPEEDS[speed_idx],
        pace = PACES[pace_idx][1],
        foreground = foreground_run,
        allow_human_takeover = allow_takeover,
    }
    if seed_text ~= '' then payload.seed = seed_text end
    local res, err = request('/api/runs', payload)
    if res then
        status_msg = '已发起对局: ' .. tostring(res.id or '')
        next_poll = nil
    else
        status_msg = '启动失败: ' .. tostring(err)
    end
end

local function start_tournament()
    if not agents or #agents == 0 then return end
    local ids = {}
    for _, a in ipairs(agents) do ids[#ids + 1] = a.id end
    local seed_val = seed_text ~= '' and seed_text or 'ARENA01'
    local res, err = request('/api/tournaments', {
        seed = seed_val,
        agents = ids,
        deck = DECKS[deck_idx][1],
        stake = stake,
        concurrency = tourney_concurrency,
    })
    if res then
        status_msg = '已启动同种子锦标赛: ' .. tostring(res.id or '')
        next_poll = nil
    else
        status_msg = '锦标赛启动失败: ' .. tostring(err)
    end
end

local function start_replay(trace_path, fg)
    local res, err = request('/api/replays', {
        trace = trace_path,
        pace = fg and PACES[pace_idx][1] or 'instant',
        foreground = fg,
    })
    if res then
        status_msg = '已发起严格回放: ' .. tostring(res.id or '')
        next_poll = nil
    else
        status_msg = '回放失败: ' .. tostring(err)
    end
end

local function randomize_seed()
    -- Deterministic visual-time seed using an LCG (does not touch global PRNG)
    local chars = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
    local t = math.floor(love.timer.getTime() * 100000)
    local out = {}
    for i = 1, 7 do
        t = (t * 1103515245 + 12345 + i * 97) % 2147483647
        local idx = (t % #chars) + 1
        out[i] = chars:sub(idx, idx)
    end
    seed_text = table.concat(out)
end

function lobby.update()
    local now = love.timer.getTime()
    if next_poll and now < next_poll then return end
    next_poll = now + 1.5
    healthy = request('/api/health')
    if healthy then
        agents = request('/api/agents')
        runs = request('/api/runs')
        tournaments = request('/api/tournaments')
    end
end

function lobby.input(event, a, b, c)
    if event == 'wheelmoved' then
        history_scroll = math.max(0, history_scroll - (b or 0) * 32)
        return
    end
    if event == 'textinput' and editing_seed then
        local ch = tostring(a or ''):upper():gsub('[^A-Z0-9]', '')
        if ch ~= '' and #seed_text < 8 then
            seed_text = (seed_text .. ch):sub(1, 8)
        end
        return
    end
    if event == 'mousepressed' and c == 1 then
        editing_seed = false
        for i = #hitboxes, 1, -1 do
            local box = hitboxes[i]
            if contains(box, a, b) then
                box.on_click()
                return
            end
        end
        return
    end
    if event == 'gamepadpressed' and b == 'a' then event, a = 'keypressed', 'return' end
    if event ~= 'keypressed' then return end
    if editing_seed then
        if a == 'backspace' then
            seed_text = seed_text:sub(1, math.max(0, #seed_text - 1))
            return
        elseif a == 'escape' or a == 'return' then
            editing_seed = false
            return
        end
    end
    if not agents or #agents == 0 then return end
    if a == 'up' then selected = math.max(1, selected - 1) end
    if a == 'down' then selected = math.min(#agents, selected + 1) end
    if a == 'return' then start_selected_run() end
end

local function box_draw(x, y, w, h, fill, border)
    love.graphics.setColor(fill or C.surface)
    love.graphics.rectangle('fill', x, y, w, h, 5, 5)
    love.graphics.setColor(border or C.line)
    love.graphics.setLineWidth(1)
    love.graphics.rectangle('line', x + 0.5, y + 0.5, math.max(1, w - 1), math.max(1, h - 1), 5, 5)
end

local function button_draw(x, y, w, h, label, active, accent, on_click, font, mx, my)
    local rect = {x = x, y = y, w = w, h = h, on_click = on_click}
    hitboxes[#hitboxes + 1] = rect
    local hovered = contains(rect, mx, my)
    local fill = active and C.btn_active or (hovered and C.btn_hover or C.btn)
    local border = active and C.cyan or (accent and C.cyan or (hovered and C.line_hi or C.line))
    box_draw(x, y, w, h, fill, border)
    love.graphics.setFont(font)
    love.graphics.setColor(active and C.cyan or (accent and C.cyan or C.text))
    local ty = y + math.floor((h - font:getHeight()) / 2)
    pcall(love.graphics.printf, label, x + 4, ty, math.max(1, w - 8), 'center')
end

function lobby.draw()
    love.graphics.push('all')
    hitboxes = {}
    local win_w, win_h = love.graphics.getDimensions()
    local s = math.max(0.55, math.min(win_w / 1920, win_h / 1080))
    local mx, my = love.mouse.getPosition()
    local pad = math.floor(20 * s)
    local gap = math.floor(16 * s)
    local f_h1 = get_font(22 * s)
    local f_h2 = get_font(15 * s)
    local f_body = get_font(13 * s)
    local f_small = get_font(12 * s)

    love.graphics.clear(C.bg[1], C.bg[2], C.bg[3], 1)

    -- Top Header Bar
    local hdr_h = math.floor(64 * s)
    box_draw(pad, pad, win_w - pad * 2, hdr_h, C.surface, C.line)
    love.graphics.setFont(f_h1)
    love.graphics.setColor(C.cyan)
    love.graphics.print('BALATRO ARENA · 小丑牌 AI 模拟控制台', pad + 18, pad + math.floor(17 * s))

    love.graphics.setFont(f_small)
    local conn_txt = healthy and '本机服务在线' or '正在连接本机服务...'
    local conn_col = healthy and C.green or C.amber
    local cw = f_small:getWidth(conn_txt) + 18
    box_draw(win_w - pad - cw - 16, pad + math.floor(18 * s), cw, math.floor(28 * s), C.inset, conn_col)
    love.graphics.setColor(conn_col)
    love.graphics.print(conn_txt, win_w - pad - cw - 7, pad + math.floor(23 * s))

    if status_msg ~= '' then
        love.graphics.setColor(C.amber)
        pcall(love.graphics.printf, status_msg, pad + math.floor(460 * s), pad + math.floor(23 * s),
            math.max(80, win_w - pad * 2 - cw - math.floor(500 * s)), 'right')
    end

    -- 3-Column Body
    local top_y = pad + hdr_h + gap
    local body_h = math.max(120, win_h - top_y - pad)
    local col_w = math.floor((win_w - pad * 2 - gap * 2) / 3)
    local c1x = pad
    local c2x = c1x + col_w + gap
    local c3x = c2x + col_w + gap

    -- ================= COLUMN 1: SINGLE RUN =================
    box_draw(c1x, top_y, col_w, body_h, C.surface, C.line)
    local x1 = c1x + math.floor(16 * s)
    local w1 = col_w - math.floor(32 * s)
    local y1 = top_y + math.floor(14 * s)
    love.graphics.setFont(f_h2)
    love.graphics.setColor(C.cyan)
    love.graphics.print('单局模拟配置', x1, y1)
    y1 = y1 + math.floor(30 * s)

    -- Algorithm list
    love.graphics.setFont(f_small)
    love.graphics.setColor(C.muted)
    love.graphics.print('选择算法选手（↑↓ / 点击选择，Enter 开局）', x1, y1)
    y1 = y1 + math.floor(22 * s)
    for i, agent in ipairs(agents or {}) do
        local ah = math.floor(52 * s)
        local is_sel = (i == selected)
        local rect = {x = x1, y = y1, w = w1, h = ah, on_click = function() selected = i end}
        hitboxes[#hitboxes + 1] = rect
        local hov = contains(rect, mx, my)
        box_draw(x1, y1, w1, ah, is_sel and C.btn_active or (hov and C.btn_hover or C.inset),
            is_sel and C.cyan or C.line)
        love.graphics.setFont(f_body)
        love.graphics.setColor(is_sel and C.cyan or C.text)
        love.graphics.print(tostring(agent.display_name or agent.id), x1 + 10, y1 + 7)
        love.graphics.setFont(f_small)
        love.graphics.setColor(C.muted)
        pcall(love.graphics.printf, tostring(agent.description or agent.id), x1 + 10,
            y1 + math.floor(28 * s), w1 - 20)
        y1 = y1 + ah + math.floor(8 * s)
    end

    -- Deck & Stake
    y1 = y1 + math.floor(8 * s)
    local bh = math.floor(32 * s)
    button_draw(x1, y1, math.floor(w1 * 0.62), bh, '牌组: ' .. DECKS[deck_idx][2], false, false,
        function() deck_idx = (deck_idx % #DECKS) + 1 end, f_small, mx, my)
    button_draw(x1 + math.floor(w1 * 0.65), y1, w1 - math.floor(w1 * 0.65), bh,
        '注码: Stake ' .. stake, false, false,
        function() stake = (stake % 8) + 1 end, f_small, mx, my)
    y1 = y1 + bh + math.floor(10 * s)

    -- Seed input + Random
    local seed_w = math.floor(w1 * 0.72)
    local seed_rect = {x = x1, y = y1, w = seed_w, h = bh, on_click = function() editing_seed = true end}
    hitboxes[#hitboxes + 1] = seed_rect
    box_draw(x1, y1, seed_w, bh, C.inset, editing_seed and C.cyan or C.line)
    love.graphics.setFont(f_small)
    love.graphics.setColor(C.muted)
    love.graphics.print('种子:', x1 + 10, y1 + math.floor(7 * s))
    love.graphics.setColor(C.text)
    love.graphics.print(seed_text .. (editing_seed and '_' or ''), x1 + math.floor(54 * s), y1 + math.floor(7 * s))
    button_draw(x1 + seed_w + 8, y1, w1 - seed_w - 8, bh, '随机种子', false, false,
        randomize_seed, f_small, mx, my)
    y1 = y1 + bh + math.floor(10 * s)

    -- Speed & Pacing
    button_draw(x1, y1, math.floor(w1 * 0.48), bh, '倍速: ' .. SPEEDS[speed_idx] .. 'x', false, false,
        function() speed_idx = (speed_idx % #SPEEDS) + 1 end, f_small, mx, my)
    button_draw(x1 + math.floor(w1 * 0.52), y1, w1 - math.floor(w1 * 0.52), bh,
        '节奏: ' .. PACES[pace_idx][2], false, false,
        function() pace_idx = (pace_idx % #PACES) + 1 end, f_small, mx, my)
    y1 = y1 + bh + math.floor(10 * s)

    -- Mode & Takeover
    button_draw(x1, y1, math.floor(w1 * 0.48), bh,
        foreground_run and '模式: 分屏观战' or '模式: 无头后台', foreground_run, false,
        function() foreground_run = not foreground_run end, f_small, mx, my)
    button_draw(x1 + math.floor(w1 * 0.52), y1, w1 - math.floor(w1 * 0.52), bh,
        allow_takeover and '人工接管: 开启' or '人工接管: 锁定', allow_takeover, false,
        function() allow_takeover = not allow_takeover end, f_small, mx, my)
    y1 = y1 + bh + math.floor(16 * s)

    button_draw(x1, y1, w1, math.floor(42 * s), '开始单局模拟  (Enter)', true, true,
        start_selected_run, f_h2, mx, my)

    -- ================= COLUMN 2: SAME-SEED TOURNAMENT =================
    box_draw(c2x, top_y, col_w, body_h, C.surface, C.line)
    local x2 = c2x + math.floor(16 * s)
    local w2 = col_w - math.floor(32 * s)
    local y2 = top_y + math.floor(14 * s)
    love.graphics.setFont(f_h2)
    love.graphics.setColor(C.cyan)
    love.graphics.print('同种子算法锦标赛', x2, y2)
    y2 = y2 + math.floor(30 * s)

    love.graphics.setFont(f_small)
    love.graphics.setColor(C.muted)
    pcall(love.graphics.printf,
        ('使用相同种子 (%s)、牌组 (%s) 与注码 (Stake %d)，并发评测全部已注册算法。'):format(
            seed_text ~= '' and seed_text or 'ARENA01', DECKS[deck_idx][2], stake),
        x2, y2, w2)
    y2 = y2 + math.floor(44 * s)

    button_draw(x2, y2, math.floor(w2 * 0.42), bh, '并发数: ' .. tourney_concurrency, false, false,
        function() tourney_concurrency = (tourney_concurrency % 3) + 1 end, f_small, mx, my)
    button_draw(x2 + math.floor(w2 * 0.45), y2, w2 - math.floor(w2 * 0.45), bh,
        '启动同种子锦标赛', true, true, start_tournament, f_small, mx, my)
    y2 = y2 + bh + math.floor(18 * s)

    love.graphics.setFont(f_body)
    love.graphics.setColor(C.text)
    love.graphics.print('最近赛事与榜单 (' .. #(tournaments or {}) .. ')', x2, y2)
    y2 = y2 + math.floor(26 * s)

    for idx, tr in ipairs(tournaments or {}) do
        if idx > 4 or y2 + 90 > top_y + body_h then break end
        local ranks = type(tr.report) == 'table' and tr.report.rankings or tr.rankings or {}
        local th = math.floor((42 + math.min(3, #ranks) * 20) * s)
        box_draw(x2, y2, w2, th, C.inset, C.line)
        love.graphics.setFont(f_small)
        love.graphics.setColor(C.cyan)
        love.graphics.print(('种子 %s · %s'):format(tostring(tr.seed or '-'), tostring(tr.status or '-')),
            x2 + 10, y2 + 8)
        for ri = 1, math.min(3, #ranks) do
            local r = ranks[ri]
            local ry = y2 + math.floor((30 + (ri - 1) * 19) * s)
            love.graphics.setColor(ri == 1 and C.amber or C.text)
            love.graphics.print(('#%d  %s'):format(ri, tostring(r.agent or '-')), x2 + 12, ry)
            love.graphics.setColor(C.green)
            pcall(love.graphics.printf,
                ('底注 %s · %s'):format(tostring(r.ante_reached or '-'), tostring(r.outcome or r.status or '-')),
                x2 + w2 * 0.45, ry, w2 * 0.52, 'right')
        end
        y2 = y2 + th + math.floor(10 * s)
    end

    -- ================= COLUMN 3: PERSISTENT RUN HISTORY =================
    box_draw(c3x, top_y, col_w, body_h, C.surface, C.line)
    local x3 = c3x + math.floor(16 * s)
    local w3 = col_w - math.floor(32 * s)
    local y3 = top_y + math.floor(14 * s)
    love.graphics.setFont(f_h2)
    love.graphics.setColor(C.cyan)
    love.graphics.print('历史对局与严格回放 (' .. #(runs or {}) .. ')', x3, y3)
    y3 = y3 + math.floor(32 * s)

    love.graphics.setScissor(c3x + 6, y3, col_w - 12, math.max(10, top_y + body_h - y3 - 10))
    local hy = y3 - history_scroll
    for _, run in ipairs(runs or {}) do
        local rh = math.floor(84 * s)
        local is_focus = (run.id == focused)
        box_draw(x3, hy, w3, rh, is_focus and C.btn_active or C.inset, is_focus and C.cyan or C.line)
        love.graphics.setFont(f_body)
        love.graphics.setColor(is_focus and C.cyan or C.text)
        love.graphics.print(('%s · 种子 %s'):format(tostring(run.agent or '-'), tostring(run.seed or '-')),
            x3 + 10, hy + 7)
        love.graphics.setFont(f_small)
        local st = tostring(run.outcome or run.status or '-')
        local st_col = st == 'victory' and C.green or (st == 'failed' and C.red or C.amber)
        love.graphics.setColor(st_col)
        pcall(love.graphics.printf, st, x3 + w3 - 110, hy + 8, 100, 'right')

        love.graphics.setColor(C.muted)
        local summary_line = ('状态 %s · 底注 %s · 步数 %s'):format(
            tostring(run.status or '-'),
            tostring(run.ante_reached or (run.summary and run.summary.ante) or '-'),
            tostring(run.decisions or '-'))
        love.graphics.print(summary_line, x3 + 10, hy + math.floor(30 * s))

        if type(run.trace) == 'string' and run.trace ~= '' and run.status ~= 'running' then
            local trace_name = run.trace:match('[^/\\]+$') or run.trace
            local rbh = math.floor(24 * s)
            local rby = hy + rh - rbh - 6
            button_draw(x3 + 10, rby, math.floor(w3 * 0.44), rbh, '分屏回放', false, false,
                function() start_replay(trace_name, true) end, f_small, mx, my)
            button_draw(x3 + math.floor(w3 * 0.49), rby, math.floor(w3 * 0.44), rbh, '无头核验回放', false, false,
                function() start_replay(trace_name, false) end, f_small, mx, my)
        end
        hy = hy + rh + math.floor(8 * s)
    end
    love.graphics.pop()
end

return lobby
