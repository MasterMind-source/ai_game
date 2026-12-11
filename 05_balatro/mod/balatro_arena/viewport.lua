local viewport = {}
local layout
local canvas_w, canvas_h, canvas_dpi
local pointer_outside, last_x, last_y

local function rect(x, y, w, h)
    return {x = x, y = y, w = w, h = h}
end

function viewport.apply_layout(win_w, win_h, mode)
    mode = mode or (layout and layout.mode) or 'split'
    assert(mode == 'split' or mode == 'fullscreen', 'invalid layout mode')
    win_w, win_h = math.max(1, win_w), math.max(1, win_h)
    local scale = math.min(win_w / 1920, win_h / 1080)
    local w = mode == 'split' and 1472 * scale or win_w
    local h = mode == 'split' and 828 * scale or win_h
    layout = {
        mode = mode, window = {w = win_w, h = win_h},
        gameRect = rect(0, 0, w, h),
        rightRect = rect(w, 0, win_w - w, win_h),
        bottomRect = rect(0, h, w, win_h - h),
    }
    if G.CANVAS then
        -- Keep the native room in one logical coordinate space across presentation changes.
        if not canvas_w then
            canvas_w, canvas_h = G.CANVAS:getDimensions()
            canvas_dpi = G.CANVAS:getDPIScale()
        end
        local dpi = love.graphics.getDPIScale()
        if dpi ~= canvas_dpi then
            G.CANVAS = love.graphics.newCanvas(canvas_w, canvas_h,
                {type = '2d', readable = true, dpiscale = dpi})
            G.CANVAS:setFilter('linear', 'linear')
            canvas_dpi = dpi
        end
    end
    return layout
end

function viewport.get_layout()
    return layout
end

function viewport.contains(r, x, y)
    return x >= r.x and y >= r.y and x < r.x + r.w and y < r.y + r.h
end

function viewport.window_to_canvas(x, y)
    local r = layout.gameRect
    return (x - r.x) * canvas_w / r.w, (y - r.y) * canvas_h / r.h
end

function viewport.canvas_to_window(x, y)
    local r = layout.gameRect
    return r.x + x * r.w / canvas_w, r.y + y * r.h / canvas_h
end

function viewport.canvas_to_tile(x, y)
    local scale = G.TILESIZE * G.TILESCALE
    return x / scale, y / scale
end

function viewport.tile_to_canvas(x, y)
    local scale = G.TILESIZE * G.TILESCALE
    return x * scale, y * scale
end

function viewport.game_contains(x, y)
    return not layout or viewport.contains(layout.gameRect, x, y)
end

function viewport.poll_cursor()
    local x, y = love.mouse.getPosition()
    if not canvas_w then return x, y end
    pointer_outside = not viewport.game_contains(x, y)
    if not pointer_outside then last_x, last_y = viewport.window_to_canvas(x, y) end
    return last_x or canvas_w / 2, last_y or canvas_h / 2
end

function viewport.pointer_outside()
    return pointer_outside
end

function viewport.shader_cursor()
    if G.video_control then return {canvas_w / 2, canvas_h / 2} end
    local cursor = G.ARGS.eased_cursor_pos
    return {cursor.sx, cursor.sy}
end

function viewport.blit(canvas)
    local r = layout.gameRect
    love.graphics.setScissor(r.x, r.y, r.w, r.h)
    love.graphics.draw(canvas, r.x, r.y, 0, r.w / canvas_w, r.h / canvas_h)
    love.graphics.setScissor()
end

return viewport
