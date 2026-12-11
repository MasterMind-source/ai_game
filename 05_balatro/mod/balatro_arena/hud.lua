local viewport = require('balatro_arena.viewport')
local protocol = require('balatro_arena.protocol')
local hud = {}

-- Dark Arena palette aligned with 04_sl2
local C = {
    bg = {0.035, 0.047, 0.067, 1},       -- #090c11
    panel = {0.047, 0.063, 0.090, 1},    -- #0c1017
    surface = {0.067, 0.090, 0.125, 1},  -- #111720
    inset = {0.047, 0.071, 0.102, 1},    -- #0c121a
    btn = {0.098, 0.129, 0.173, 1},      -- #19212c
    btn_hover = {0.145, 0.204, 0.286, 1},-- #253449
    btn_accent = {0.086, 0.173, 0.216, 1},
    line = {0.157, 0.204, 0.267, 1},     -- #283444
    line_hi = {0.388, 0.490, 0.616, 1},  -- #637d9d
    text = {0.898, 0.922, 0.957, 1},     -- #e5ebf4
    muted = {0.635, 0.698, 0.776, 1},    -- #a2b2c6
    cyan = {0.502, 0.851, 0.933, 1},     -- #80d9ee
    green = {0.525, 0.886, 0.725, 1},    -- #86e2b9
    amber = {0.949, 0.769, 0.514, 1},    -- #f2c483
    red = {1.000, 0.643, 0.682, 1},      -- #ffa4ae
}

local PHASE_NAMES = {
    BLIND_SELECT = '选择盲注', SELECTING_HAND = '出牌决策', ROUND_EVAL = '回合结算',
    SHOP = '商店阶段', TAROT_PACK = '秘术包', PLANET_PACK = '天体包',
    SPECTRAL_PACK = '幻灵包', STANDARD_PACK = '标准包', BUFFOON_PACK = '小丑包',
    WIN_OVERLAY = '通关弹窗', GAME_OVER = '对局结束', MENU = '主菜单',
}

local MODE_BADGES = {
    ai = {'AI 托管', C.green},
    entering = {'切入接管', C.amber},
    human_takeover = {'人工接管', C.cyan},
    exiting = {'交还 AI', C.amber},
}

local controls = {
    {'暂停', 'pause'}, {'继续', 'resume'}, {'单步', 'step'}, {'收起 F8', 'toggle_hud'},
    {'倍速', 'set_speed'}, {'节奏', 'set_pacing'}, {'接管', 'takeover'}, {'交还', 'handback'},
    {'结束返厅', 'abort', true},
}

local fonts = {}
local think_scroll = 0

local function get_font(size, numeric)
    local key = (numeric and 'm' or 'c') .. tostring(size)
    if not fonts[key] then
        local path = numeric and 'resources/fonts/m6x11plus.ttf'
            or 'resources/fonts/NotoSansSC-Bold.ttf'
        fonts[key] = love.graphics.newFont(path, math.max(9, math.floor(size + 0.5)))
    end
    return fonts[key]
end

local function scale_for(layout)
    return math.max(0.55, math.min(layout.window.w / 1920, layout.window.h / 1080))
end

local function fmt_num(value)
    if type(value) ~= 'number' then return '-' end
    if value >= 1e9 then return string.format('%.2fB', value / 1e9) end
    if value >= 1e6 then return string.format('%.2fM', value / 1e6) end
    if value >= 1e4 then return string.format('%.1fK', value / 1e3) end
    return tostring(math.floor(value + 0.5))
end

local function draw_card_box(x, y, w, h, fill, border)
    love.graphics.setColor(fill or C.surface)
    love.graphics.rectangle('fill', x, y, w, h, 4, 4)
    love.graphics.setColor(border or C.line)
    love.graphics.setLineWidth(1)
    love.graphics.rectangle('line', x + 0.5, y + 0.5, math.max(1, w - 1), math.max(1, h - 1), 4, 4)
end

local function draw_badge(x, y, text, color, f)
    local pad_x = 7
    local tw = f:getWidth(text)
    local th = f:getHeight()
    local bw, bh = tw + pad_x * 2, th + 5
    love.graphics.setColor(C.inset)
    love.graphics.rectangle('fill', x, y, bw, bh, 3, 3)
    love.graphics.setColor(color[1], color[2], color[3], 0.55)
    love.graphics.rectangle('line', x + 0.5, y + 0.5, bw - 1, bh - 1, 3, 3)
    love.graphics.setColor(color)
    love.graphics.print(text, x + pad_x, y + 2)
    return bw, bh
end

local function safe_printf(text, x, y, limit, align)
    if type(text) ~= 'string' or text == '' or limit <= 2 then return end
    pcall(love.graphics.printf, text, x, y, limit, align or 'left')
end

function hud.control_rects(layout)
    local r = layout.rightRect
    local s = scale_for(layout)
    local pad = math.floor(14 * s)
    local gap = math.max(4, math.floor(6 * s))
    local btn_h = math.max(20, math.floor(30 * s))
    local start_y = r.y + math.floor(150 * s)
    local inner_w = math.max(40, r.w - pad * 2)
    local col_w = (inner_w - gap * 3) / 4
    local buttons = {}
    for i = 1, 8 do
        local row = math.floor((i - 1) / 4)
        local col = (i - 1) % 4
        local control = controls[i]
        buttons[i] = {
            x = r.x + pad + col * (col_w + gap),
            y = start_y + row * (btn_h + gap),
            w = col_w,
            h = btn_h,
            label = control[1],
            command = control[2],
            danger = false,
        }
    end
    local abort_ctrl = controls[9]
    buttons[9] = {
        x = r.x + pad,
        y = start_y + 2 * (btn_h + gap),
        w = inner_w,
        h = math.max(18, math.floor(26 * s)),
        label = abort_ctrl[1],
        command = abort_ctrl[2],
        danger = true,
    }
    return buttons
end

function hud.toggle()
    local layout = viewport.get_layout()
    return viewport.apply_layout(layout.window.w, layout.window.h,
        layout.mode == 'split' and 'fullscreen' or 'split')
end

function hud.input(event, x, y, button)
    if event == 'wheelmoved' then
        local layout = viewport.get_layout()
        local mx, my = love.mouse.getPosition()
        if layout and layout.mode == 'split' and viewport.contains(layout.rightRect, mx, my) then
            think_scroll = math.max(0, think_scroll - (y or 0) * 28)
        end
        return
    end
    if event ~= 'mousepressed' or button ~= 1 then return end
    for _, r in ipairs(hud.control_rects(viewport.get_layout())) do
        if viewport.contains(r, x, y) then
            if r.command == 'toggle_hud' then
                hud.toggle()
            else
                protocol.hud_control(r.command)
            end
            return
        end
    end
end

function hud.draw_fullscreen_hint(layout)
    if not layout or layout.mode ~= 'fullscreen' then return end
    love.graphics.push('all')
    local s = scale_for(layout)
    local f = get_font(12 * s)
    love.graphics.setFont(f)
    local text = 'F8 展开控制台'
    local tw, th = f:getWidth(text), f:getHeight()
    local bw, bh = tw + 16, th + 8
    local x = layout.window.w - bw - 14
    local y = 12
    love.graphics.setColor(0.047, 0.063, 0.090, 0.65)
    love.graphics.rectangle('fill', x, y, bw, bh, 4, 4)
    love.graphics.setColor(C.line[1], C.line[2], C.line[3], 0.75)
    love.graphics.rectangle('line', x + 0.5, y + 0.5, bw - 1, bh - 1, 4, 4)
    love.graphics.setColor(C.muted)
    love.graphics.print(text, x + 8, y + 4)
    love.graphics.pop()
end

function hud.draw(layout, payload)
    love.graphics.push('all')
    local s = scale_for(layout)
    local f_title = get_font(15 * s)
    local f_head = get_font(13 * s)
    local f_body = get_font(12 * s)
    local f_small = get_font(11 * s)
    local pad = math.floor(14 * s)
    local gap = math.max(6, math.floor(10 * s))
    local right, bottom = layout.rightRect, layout.bottomRect
    local mx, my = love.mouse.getPosition()

    -- Panel backgrounds & crisp 1px separators
    love.graphics.setColor(C.panel)
    love.graphics.rectangle('fill', right.x, right.y, right.w, right.h)
    love.graphics.setColor(C.bg)
    love.graphics.rectangle('fill', bottom.x, bottom.y, bottom.w, bottom.h)
    love.graphics.setColor(C.line)
    love.graphics.setLineWidth(1)
    love.graphics.line(right.x + 0.5, right.y, right.x + 0.5, right.y + right.h)
    love.graphics.line(bottom.x, bottom.y + 0.5, bottom.x + bottom.w, bottom.y + 0.5)

    local build = type(payload and payload.build) == 'table' and payload.build or {}
    local tel = type(payload and payload.telemetry) == 'table' and payload.telemetry or {}
    local eval = type(payload and payload.evaluation) == 'table' and payload.evaluation or nil

    -- ================= RIGHT PANEL =================
    love.graphics.setScissor(right.x, right.y, math.max(1, right.w), math.max(1, right.h))
    local rx = right.x + pad
    local rw = math.max(40, right.w - pad * 2)
    local ry = right.y + pad

    -- 1. Header & Run Status Card
    local card_h = math.floor(126 * s)
    draw_card_box(rx, ry, rw, card_h, C.surface, C.line)
    love.graphics.setFont(f_title)
    love.graphics.setColor(C.cyan)
    love.graphics.print('BALATRO ARENA', rx + 10, ry + 8)

    local mode_info = MODE_BADGES[payload and payload.controlMode or 'ai'] or {'AI 托管', C.green}
    if payload and type(payload.outcome) == 'string' and payload.outcome ~= '' then
        mode_info = {'对局结束', C.muted}
    end
    love.graphics.setFont(f_small)
    local bw = f_small:getWidth(mode_info[1]) + 14
    draw_badge(rx + rw - bw - 10, ry + 7, mode_info[1], mode_info[2], f_small)

    love.graphics.setFont(f_body)
    love.graphics.setColor(C.text)
    local phase_cn = PHASE_NAMES[payload and payload.phase or ''] or (payload and payload.phase or '待命')
    local seed_str = (payload and payload.seed) or '-'
    safe_printf(('种子 %s   ·   %s'):format(seed_str, phase_cn), rx + 10, ry + math.floor(34 * s), rw - 20)

    love.graphics.setFont(f_small)
    love.graphics.setColor(C.muted)
    local deck_txt = type(tel.deck) == 'string' and tel.deck ~= '' and tel.deck or '红牌组'
    local meta_line = ('底注 %s   轮次 %s   资金 $%s   %s'):format(
        tostring(build.ante or '-'), tostring(build.round or '-'),
        tostring(build.dollars or '-'), deck_txt)
    safe_printf(meta_line, rx + 10, ry + math.floor(58 * s), rw - 20)

    -- Blind score progress bar
    local cur_chips = type(tel.currentChips) == 'number' and tel.currentChips or 0
    local tgt_chips = type(tel.blindChips) == 'number' and tel.blindChips or 0
    local bar_y = ry + math.floor(84 * s)
    local bar_h = math.max(10, math.floor(14 * s))
    love.graphics.setColor(C.inset)
    love.graphics.rectangle('fill', rx + 10, bar_y, rw - 20, bar_h, 3, 3)
    if tgt_chips > 0 then
        local ratio = math.max(0, math.min(1, cur_chips / tgt_chips))
        love.graphics.setColor(ratio >= 1 and C.green or C.cyan)
        love.graphics.rectangle('fill', rx + 10, bar_y, (rw - 20) * ratio, bar_h, 3, 3)
    end
    love.graphics.setColor(C.text)
    local blind_txt = tgt_chips > 0
        and ('%s  %s / %s'):format(tostring(tel.blindName or '盲注'), fmt_num(cur_chips), fmt_num(tgt_chips))
        or ('当前分 %s   手牌 %s   弃牌 %s'):format(fmt_num(cur_chips), tostring(tel.handsLeft or '-'), tostring(tel.discardsLeft or '-'))
    safe_printf(blind_txt, rx + 10, bar_y + bar_h + 3, rw - 20)

    -- 2. Control Strip
    local buttons = hud.control_rects(layout)
    love.graphics.setFont(f_small)
    local last_btn_bottom = ry + card_h + gap
    for _, b in ipairs(buttons) do
        local hovered = viewport.contains(b, mx, my)
        love.graphics.setColor(hovered and C.btn_hover or C.btn)
        love.graphics.rectangle('fill', b.x, b.y, b.w, b.h, 3, 3)
        love.graphics.setColor(hovered and C.line_hi or (b.danger and {0.5, 0.24, 0.28, 1} or C.line))
        love.graphics.rectangle('line', b.x + 0.5, b.y + 0.5, b.w - 1, b.h - 1, 3, 3)
        love.graphics.setColor(b.danger and C.red or C.text)
        local ty = b.y + math.floor((b.h - f_small:getHeight()) / 2)
        safe_printf(b.label, b.x + 2, ty, b.w - 4, 'center')
        last_btn_bottom = math.max(last_btn_bottom, b.y + b.h)
    end

    local cy = last_btn_bottom + gap

    -- 3. Optional Evaluation / Forecast Bar (auto-collapsed when absent)
    if eval and (type(eval.projectedScore) == 'number' or type(eval.winProb) == 'number') then
        local eh = math.floor(46 * s)
        draw_card_box(rx, cy, rw, eh, C.surface, C.line)
        love.graphics.setFont(f_small)
        love.graphics.setColor(C.muted)
        local eval_label = type(eval.winProb) == 'number'
            and ('胜率估值 %.1f%%'):format(eval.winProb * 100)
            or ('算法估分  %s / %s'):format(fmt_num(eval.projectedScore), fmt_num(eval.targetScore or tgt_chips))
        safe_printf(eval_label, rx + 10, cy + 6, rw - 76)
        local cov = tostring(eval.coverage or '')
        if cov ~= '' then
            local cov_col = cov == 'exact' and C.green or C.amber
            local cw = f_small:getWidth(cov) + 14
            draw_badge(rx + rw - cw - 8, cy + 4, cov, cov_col, f_small)
        end
        local py = cy + math.floor(28 * s)
        local ph = math.max(6, math.floor(8 * s))
        love.graphics.setColor(C.inset)
        love.graphics.rectangle('fill', rx + 10, py, rw - 20, ph, 2, 2)
        local ratio = 0
        if type(eval.winProb) == 'number' then
            ratio = math.max(0, math.min(1, eval.winProb))
        elseif type(eval.projectedScore) == 'number' and (eval.targetScore or tgt_chips) > 0 then
            ratio = math.max(0, math.min(1, eval.projectedScore / (eval.targetScore or tgt_chips)))
        end
        love.graphics.setColor(ratio >= 1 and C.green or C.amber)
        love.graphics.rectangle('fill', rx + 10, py, (rw - 20) * ratio, ph, 2, 2)
        cy = cy + eh + gap
    end

    -- 4. Same-Seed Leaderboard Card
    local lb = type(payload and payload.leaderboard) == 'table' and payload.leaderboard or {}
    local lb_rows = math.min(4, #lb)
    local lb_h = math.floor((34 + math.max(1, lb_rows) * 22) * s)
    if cy + lb_h + 60 < right.y + right.h then
        draw_card_box(rx, cy, rw, lb_h, C.surface, C.line)
        love.graphics.setFont(f_head)
        love.graphics.setColor(C.cyan)
        love.graphics.print('同种子榜单', rx + 10, cy + 7)
        love.graphics.setFont(f_small)
        if lb_rows == 0 then
            love.graphics.setColor(C.muted)
            love.graphics.print('暂无同种子对比记录', rx + 10, cy + math.floor(30 * s))
        else
            for i = 1, lb_rows do
                local row = lb[i]
                local row_y = cy + math.floor((28 + (i - 1) * 21) * s)
                love.graphics.setColor(i == 1 and C.amber or C.muted)
                love.graphics.print('#' .. i, rx + 10, row_y)
                love.graphics.setColor(C.text)
                local name = tostring(row.agent or row.id or '-')
                local stat = ('底注 %s · %s'):format(
                    tostring(row.ante_reached or row.ante or '-'),
                    tostring(row.outcome or row.status or '-'))
                safe_printf(name, rx + 36, row_y, rw * 0.48)
                love.graphics.setColor(C.green)
                safe_printf(stat, rx + rw * 0.52, row_y, rw * 0.45, 'right')
            end
        end
        cy = cy + lb_h + gap
    end

    -- 5. Live Thinking & Candidates Stream (scrollable)
    local rem_h = right.y + right.h - pad - cy
    if rem_h > 48 then
        draw_card_box(rx, cy, rw, rem_h, C.surface, C.line)
        love.graphics.setFont(f_head)
        love.graphics.setColor(C.cyan)
        love.graphics.print('实时思考流', rx + 10, cy + 7)
        love.graphics.setFont(f_small)
        if type(tel.latencyMs) == 'number' then
            love.graphics.setColor(C.muted)
            safe_printf(('%d ms'):format(tel.latencyMs), rx + rw - 76, cy + 8, 66, 'right')
        end
        local body_y = cy + math.floor(30 * s)
        local body_h = math.max(10, rem_h - math.floor(36 * s))
        love.graphics.setScissor(rx + 6, body_y, math.max(1, rw - 12), body_h)
        local ty = body_y - think_scroll

        -- Current summary highlight
        local summary = type(payload and payload.summary) == 'string' and payload.summary or '等待策略决策...'
        love.graphics.setFont(f_body)
        love.graphics.setColor(C.text)
        safe_printf(summary:sub(1, 240), rx + 10, ty, rw - 20)
        ty = ty + math.floor(38 * s)

        -- Top candidate actions
        local cands = type(payload and payload.topCandidates) == 'table' and payload.topCandidates or {}
        if #cands > 0 then
            love.graphics.setFont(f_small)
            love.graphics.setColor(C.muted)
            love.graphics.print('候选动作对比:', rx + 10, ty)
            ty = ty + math.floor(18 * s)
            for idx, cand in ipairs(cands) do
                if idx > 4 then break end
                local line = ('%d. %s  [%s]'):format(
                    idx, tostring(cand.label or '-'),
                    type(cand.score) == 'number' and string.format('%.1f', cand.score) or '-')
                love.graphics.setColor(idx == 1 and C.green or C.muted)
                safe_printf(line, rx + 14, ty, rw - 24)
                ty = ty + math.floor(18 * s)
            end
            ty = ty + math.floor(6 * s)
        end

        -- Thinking prose
        local thinking = type(payload and payload.thinking) == 'string' and payload.thinking or ''
        if thinking ~= '' then
            love.graphics.setFont(f_small)
            love.graphics.setColor(C.muted)
            safe_printf(thinking:sub(1, 900), rx + 10, ty, rw - 20)
        end
    end

    -- ================= BOTTOM PANEL =================
    love.graphics.setScissor(bottom.x, bottom.y, math.max(1, bottom.w), math.max(1, bottom.h))
    local bx = bottom.x + pad
    local by = bottom.y + math.floor(10 * s)
    local safe_bottom = math.floor(24 * s)
    local bh = math.max(36, bottom.h - math.floor(10 * s) - safe_bottom)
    local bw_total = math.max(80, bottom.w - pad * 2)
    local left_w = math.floor(bw_total * 0.54)
    local right_w = math.max(40, bw_total - left_w - gap)

    -- Left card: Decision & Action Log
    draw_card_box(bx, by, left_w, bh, C.surface, C.line)
    love.graphics.setFont(f_head)
    love.graphics.setColor(C.cyan)
    love.graphics.print('决策流水', bx + 10, by + 7)
    love.graphics.setFont(f_small)
    local summary = type(payload and payload.summary) == 'string' and payload.summary or '等待开局'
    love.graphics.setColor(C.text)
    safe_printf(summary:sub(1, 200), bx + 10, by + math.floor(29 * s), left_w - 20)
    local recent = type(payload and payload.recentActions) == 'table' and payload.recentActions or {}
    local row_y = by + math.floor(54 * s)
    for i = #recent, math.max(1, #recent - 4), -1 do
        if row_y + 16 > by + bh then break end
        local item = recent[i]
        local txt = ('#%s  %s · %s'):format(
            tostring(item.seq or '-'), tostring(item.label or '-'), tostring(item.summary or ''))
        love.graphics.setColor(i == #recent and C.green or C.muted)
        safe_printf(txt, bx + 10, row_y, left_w - 20)
        row_y = row_y + math.floor(20 * s)
    end

    -- Right card: Build & Economy Overview
    local rbx = bx + left_w + gap
    draw_card_box(rbx, by, right_w, bh, C.surface, C.line)
    love.graphics.setFont(f_head)
    love.graphics.setColor(C.cyan)
    love.graphics.print('构筑与经济速览', rbx + 10, by + 7)

    love.graphics.setFont(f_body)
    local kpi_y = by + math.floor(30 * s)
    local kpi = ('底注 %s   轮次 %s   金币 $%s   手牌 %s   弃牌 %s'):format(
        tostring(build.ante or '-'), tostring(build.round or '-'),
        tostring(build.dollars or '-'), tostring(tel.handsLeft or '-'),
        tostring(tel.discardsLeft or '-'))
    love.graphics.setColor(C.amber)
    safe_printf(kpi, rbx + 10, kpi_y, right_w - 20)

    local jokers = type(build.jokers) == 'table' and build.jokers or {}
    local vouchers = type(build.vouchers) == 'table' and build.vouchers or {}
    love.graphics.setFont(f_small)
    love.graphics.setColor(C.muted)
    local joker_txt = #jokers > 0
        and ('小丑牌 (%d): %s'):format(#jokers, table.concat(jokers, ', '))
        or '小丑牌 (0): 暂无'
    safe_printf(joker_txt:sub(1, 220), rbx + 10, by + math.floor(58 * s), right_w - 20)
    local voucher_txt = ('优惠券 (%d): %s'):format(
        #vouchers, #vouchers > 0 and table.concat(vouchers, ', ') or '暂无')
    safe_printf(voucher_txt:sub(1, 180), rbx + 10, by + math.floor(96 * s), right_w - 20)

    love.graphics.pop()
end

return hud
