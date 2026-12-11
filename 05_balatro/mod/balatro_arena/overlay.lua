local state = require('balatro_arena.state')
local viewport = require('balatro_arena.viewport')
local overlay = {}
local badge_font

local function palette_for(kind)
    if kind == 'play_hand' then
        return {0.502, 0.851, 0.933, 1}, {0.525, 0.886, 0.725, 0.22}, '出'
    elseif kind == 'discard_hand' then
        return {1.000, 0.643, 0.682, 1}, {1.000, 0.643, 0.682, 0.20}, '弃'
    end
    return {0.949, 0.769, 0.514, 1}, {0.949, 0.769, 0.514, 0.20}, nil
end

local function fmt_score(value)
    if type(value) ~= 'number' then return nil end
    if value >= 1e6 then return string.format('%.2fM', value / 1e6) end
    if value >= 1e4 then return string.format('%.1fK', value / 1e3) end
    return tostring(math.floor(value + 0.5))
end

function overlay.draw(preview)
    if type(preview) ~= 'table' or type(preview.targetUids) ~= 'table' then return end
    local order = {}
    for idx, uid in ipairs(preview.targetUids) do order[uid] = idx end
    local stroke, fill, tag = palette_for(preview.kind)
    love.graphics.push('all')
    badge_font = badge_font or love.graphics.newFont('resources/fonts/NotoSansSC-Bold.ttf', 14)
    love.graphics.setFont(badge_font)

    local min_x, max_x, min_y = math.huge, -math.huge, math.huge
    local drawn = 0
    for card, uid in pairs(state.uids) do
        local idx = order[uid]
        if idx and card.area and card.VT then
            local r = card.VT
            local ox = (card.container and card.container.T and card.container.T.x) or (G.ROOM and G.ROOM.T and G.ROOM.T.x) or 0
            local oy = (card.container and card.container.T and card.container.T.y) or (G.ROOM and G.ROOM.T and G.ROOM.T.y) or 0
            local x, y = viewport.tile_to_canvas(r.x + ox, r.y + oy)
            local w, h = viewport.tile_to_canvas(r.w, r.h)
            drawn = drawn + 1
            min_x = math.min(min_x, x)
            max_x = math.max(max_x, x + w)
            min_y = math.min(min_y, y)

            -- Soft outer glow + crisp inner border
            love.graphics.setColor(fill)
            love.graphics.rectangle('fill', x - 3, y - 3, w + 6, h + 6, 8, 8)
            love.graphics.setColor(stroke[1], stroke[2], stroke[3], 0.35)
            love.graphics.setLineWidth(5)
            love.graphics.rectangle('line', x - 3, y - 3, w + 6, h + 6, 8, 8)
            love.graphics.setColor(stroke)
            love.graphics.setLineWidth(2.5)
            love.graphics.rectangle('line', x, y, w, h, 6, 6)

            -- Order / tag badge on top-left corner
            local badge_txt = tag and (tag .. tostring(idx)) or tostring(idx)
            local bw = math.max(24, badge_font:getWidth(badge_txt) + 10)
            local bh = badge_font:getHeight() + 4
            love.graphics.setColor(0.047, 0.063, 0.090, 0.92)
            love.graphics.rectangle('fill', x + 4, y + 4, bw, bh, 4, 4)
            love.graphics.setColor(stroke)
            love.graphics.setLineWidth(1.5)
            love.graphics.rectangle('line', x + 4, y + 4, bw, bh, 4, 4)
            love.graphics.print(badge_txt, x + 9, y + 6)
        end
    end

    -- Floating preview banner above highlighted cards
    if drawn > 0 then
        local label = tostring(preview.description or '动作预演')
        local score_txt = fmt_score(preview.projectedScore)
        if score_txt then label = label .. '  ·  预计 ' .. score_txt .. ' 分' end
        local pw = badge_font:getWidth(label) + 22
        local ph = badge_font:getHeight() + 10
        local cx = (min_x + max_x) * 0.5 - pw * 0.5
        local cy = math.max(8, min_y - ph - 10)
        love.graphics.setColor(0.047, 0.063, 0.090, 0.92)
        love.graphics.rectangle('fill', cx, cy, pw, ph, 6, 6)
        love.graphics.setColor(stroke)
        love.graphics.setLineWidth(1.5)
        love.graphics.rectangle('line', cx, cy, pw, ph, 6, 6)
        love.graphics.setColor(0.92, 0.95, 0.98, 1)
        love.graphics.print(label, cx + 11, cy + 5)
    end
    love.graphics.pop()
end

return overlay
