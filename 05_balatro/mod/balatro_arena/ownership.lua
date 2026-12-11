local ownership = {mode = 'ai', epoch = 0, allowed = false}

function ownership.reset(allowed)
    ownership.mode, ownership.allowed = 'ai', allowed
    ownership.epoch = ownership.epoch + 1
end

function ownership.release_inputs()
    local controller = G.CONTROLLER
    if not controller then return end
    controller.L_cursor_queue = nil
    if controller.dragging.target then
        local card = controller.dragging.target
        if card.stop_drag then card:stop_drag() end
        if card.states and card.states.drag then card.states.drag.is = false end
        controller.dragging.target = nil
    end
    controller.cursor_down.target = nil
    controller.cursor_up.target = nil
    controller.cursor_down.handled, controller.cursor_up.handled = true, true
    controller.is_cursor_down = false
    controller.clicked.target, controller.released_on.target = nil, nil
    controller.clicked.handled, controller.released_on.handled = true, true
    controller.dragging.prev_target, controller.dragging.handled = nil, true
    controller.held_keys, controller.held_buttons = {}, {}
    controller.pressed_keys, controller.pressed_buttons = {}, {}
    controller.released_keys, controller.released_buttons = {}, {}
    controller:set_HID_flags('mouse')
end

function ownership.request(enabled)
    assert(type(enabled) == 'boolean', 'expected boolean takeover.enabled')
    if enabled then
        assert(ownership.allowed, 'human takeover is disabled')
        if ownership.mode == 'ai' or ownership.mode == 'exiting' then
            ownership.mode = 'entering'
        end
    elseif ownership.mode == 'human_takeover' or ownership.mode == 'entering' then
        ownership.mode = 'exiting'
        ownership.release_inputs()
        -- A human may return control while inspecting a native pause/deck overlay.
        if G.OVERLAY_MENU and G.OVERLAY_MENU ~= G.ARENA_WIN_OVERLAY and
            G.STATE ~= G.STATES.GAME_OVER then
            G.FUNCS.exit_overlay_menu()
        end
    end
end

function ownership.update(boundary)
    if not boundary then return false end
    if ownership.mode == 'entering' then
        ownership.mode = 'human_takeover'
    elseif ownership.mode == 'exiting' then
        ownership.mode = 'ai'
    else
        return false
    end
    ownership.epoch = ownership.epoch + 1
    return true
end

function ownership.blocks(headless)
    return headless or ownership.mode ~= 'human_takeover'
end

return ownership
