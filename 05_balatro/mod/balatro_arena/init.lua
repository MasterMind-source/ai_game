local ffi = require('ffi')
local json = require('balatro_arena.json')
local protocol = require('balatro_arena.protocol')
local state = require('balatro_arena.state')
local actions = require('balatro_arena.actions')
local ownership = require('balatro_arena.ownership')
local viewport = require('balatro_arena.viewport')
local hud = require('balatro_arena.hud')
local overlay = require('balatro_arena.overlay')
local lobby = require('balatro_arena.lobby')
local arena = {lobby = lobby.active, viewport = viewport}
local toggle_key = os.getenv('BALATRO_ARENA_HUD_TOGGLE_KEY') or 'f8'
local preview_phase
local panel_press
local headless = os.getenv('BALATRO_ARENA_HEADLESS') == '1'
local save_dir, prng_probe, capabilities
local starting, faulted
local run_id, decision_seq, version = 0, 0, 0
local snapshot, pending, last_result, last_settlement
local tick = 0

local function invalidate()
    protocol.clear_preview()
    snapshot = nil
    version = version + 1
end

local function latch_fault(err)
    faulted = tostring(err)
    if pending then
        pending.result.status = 'faulted'
        pending.result.error = faulted
    end
    invalidate()
end

local function pid()
    if ffi.os == 'Windows' then
        ffi.cdef('unsigned long __stdcall GetCurrentProcessId(void);')
        return tonumber(ffi.C.GetCurrentProcessId())
    end
    ffi.cdef('int getpid(void);')
    return tonumber(ffi.C.getpid())
end

local function host_phase()
    if faulted then return 'faulted' end
    if run_id > 0 and state.outcome then return 'terminal' end
    if G.STAGE == G.STAGES.RUN and (not starting or not G.screenwipe) then
        return 'in_run'
    end
    if starting then return 'starting' end
    if G.STATE == G.STATES.MENU and not G.screenwipe then return 'menu' end
    return 'booting'
end

local function start_run(params)
    assert(host_phase() == 'menu' and not G.SETTINGS.paused and not G.OVERLAY_MENU,
        'start_run requires the main menu')
    local deck_key = params.deck
    if deck_key == nil then deck_key = 'b_red' end
    assert(type(deck_key) == 'string', 'invalid or locked deck')
    local deck = G.P_CENTERS[deck_key]
    assert(deck and deck.set == 'Back' and deck.unlocked and not deck.omit, 'invalid or locked deck')
    local stake = params.stake
    if stake == nil then stake = 1 end
    assert(type(stake) == 'number' and stake % 1 == 0 and
        stake >= 1 and stake <= #G.P_CENTER_POOLS.Stake, 'invalid stake')
    local seed = params.seed
    assert(seed == nil or (type(seed) == 'string' and #seed >= 1 and #seed <= 8 and
        seed:match('^[A-Z0-9]+$')), 'seed must contain 1–8 uppercase letters or digits')

    local challenge
    if params.challenge ~= nil then
        for _, candidate in ipairs(G.CHALLENGES) do
            if candidate.id == params.challenge then challenge = candidate; break end
        end
        assert(challenge, 'unknown challenge')
    end

    assert(params.allowHumanTakeover == nil or type(params.allowHumanTakeover) == 'boolean',
        'expected boolean allowHumanTakeover')
    run_id, decision_seq = run_id + 1, 0
    pending, last_result, last_settlement = nil, nil, nil
    actions.reset()
    state.reset()
    ownership.reset(params.allowHumanTakeover == true)
    G.ARENA_WIN_OVERLAY, G.ARENA_READY_SHOP = nil, nil
    G.SETTINGS.GAMESPEED = 1
    invalidate()
    starting = true
    local ok, err = pcall(function()
        G.GAME.viewed_back = Back(deck)
        G.FUNCS.start_run(nil, {seed = seed, stake = stake, challenge = challenge})
    end)
    if not ok then
        latch_fault(err)
        error(err, 0)
    end
    return {accepted = true, runId = run_id}
end

local function profile_info()
    local meta = STR_UNPACK(get_compressed('1/meta.jkr') or 'return {}')
    local counts = {}
    for _, set in ipairs({'Joker', 'Voucher', 'Back', 'Stake'}) do
        local count = {total = 0, unlocked = 0, inMeta = 0}
        for _, center in ipairs(G.P_CENTER_POOLS[set]) do
            count.total = count.total + 1
            if center.unlocked or (set == 'Stake' and G.PROFILES[1].all_unlocked) then
                count.unlocked = count.unlocked + 1
            end
            if meta.unlocked and meta.unlocked[center.key] then count.inMeta = count.inMeta + 1 end
        end
        counts[set] = count
    end
    return {language = G.SETTINGS.language, tutorialComplete = G.SETTINGS.tutorial_complete or false,
        allUnlocked = G.PROFILES[1].all_unlocked or false, centers = counts}
end

local function controls()
    return {runId = run_id, decisionSeq = decision_seq, observationVersion = version,
        ownershipEpoch = ownership.epoch, controlMode = ownership.mode,
        allowHumanTakeover = ownership.allowed, hudControlEvents = protocol.hud_events(),
        hostPhase = host_phase(), phase = state.phase(), outcome = state.outcome,
        canAct = snapshot ~= nil and not faulted and not state.outcome and
            ownership.mode == 'ai' and not pending, lastActionResult = last_result or json.null,
        fault = faulted}
end

local function expanded(result, observation)
    for key, value in pairs(observation or {}) do result[key] = value end
    for _, key in ipairs({'hand', 'jokers', 'consumeables', 'vouchersOwned', 'tags', 'legalActions'}) do
        result[key] = result[key] or json.array({})
    end
    for _, key in ipairs({'roundInfo', 'handLevels', 'deckPublic', 'actionScopes'}) do
        result[key] = result[key] or {}
    end
    result.shop, result.pack, result.audit = result.shop or json.null, result.pack or json.null,
        result.audit or json.null
    return result
end

local function observe(params)
    assert(params.controlOnly == nil or type(params.controlOnly) == 'boolean', 'invalid controlOnly')
    protocol.hud_ack(params.ackHudSeq)
    if params.settlementActionSeq ~= nil then
        assert(not params.controlOnly and last_settlement and
            last_settlement.lastActionResult.actionSeq == params.settlementActionSeq,
            'settlement snapshot unavailable')
        return last_settlement
    end
    local result = controls()
    if params.controlOnly then return result end
    if ownership.mode == 'human_takeover' and not faulted and state.is_decision_ready() then
        return expanded(result, state.snapshot(result.phase))
    end
    return expanded(result, snapshot)
end

local function boundary()
    return snapshot and not pending and not faulted and not state.outcome and
        ownership.mode == 'ai' and state.is_decision_ready()
end

local function submit(params)
    local seq = params.actionSeq
    assert(type(seq) == 'number' and seq > 0 and seq % 1 == 0 and seq <= 9007199254740991,
        'invalid actionSeq')
    assert(params.runId == run_id and run_id > 0, 'stale runId')
    for _, value in ipairs({params.ownershipEpoch or false, params.decisionSeq or false}) do
        assert(type(value) == 'number' and value % 1 == 0 and value > 0 and
            value <= 9007199254740991, 'invalid decision identity')
    end
    local receipt = actions.receipt(run_id, params.ownershipEpoch, params.decisionSeq, seq)
    if receipt then return receipt end
    assert(params.ownershipEpoch == ownership.epoch, 'stale ownershipEpoch')
    assert(params.decisionSeq == decision_seq, 'stale decisionSeq')
    assert(params.observationVersion == version, 'stale observationVersion')
    assert(boundary(), 'decision is not writable')
    local apply, settled = actions.prepare(params.action)
    local result = {status = 'accepted', actionSeq = seq, kind = params.action.kind,
        decisionSeq = decision_seq, ownershipEpoch = ownership.epoch, runId = run_id}
    actions.record(result)
    last_result = result
    pending = {result = result, settled = settled, tick = tick,
        deadline = love.timer.getTime() + 30}
    invalidate()
    local ok, detail = pcall(apply)
    if ok then result.detail = detail else latch_fault(detail) end
    return result
end

local function abandon()
    assert(run_id > 0 and G.STAGE == G.STAGES.RUN and not state.outcome and not faulted,
        'no active run to abandon')
    assert(not pending, 'wait for accepted action to settle')
    state.outcome = 'abandoned'
    invalidate()
    -- Keep the terminal run mounted for audit and close the isolated host after reading it.
    return {outcome = state.outcome}
end

local methods = {
    ping = function() return {pong = true} end,
    start_run = start_run,
    observe = observe,
    submit = submit,
    ['run.abandon'] = abandon,
    ['hud.push'] = function(params)
        local result = protocol.hud_push(params)
        local preview = params.actionPreview
        if type(preview) ~= 'table' or not boundary() or
            preview.runId ~= run_id or preview.ownershipEpoch ~= ownership.epoch or
            preview.observationVersion ~= version or preview.decisionSeq ~= decision_seq then
            params.actionPreview = nil
        end
        preview_phase = state.phase()
        return result
    end,
    ['layout.set'] = function(params)
        assert(params.mode == 'split' or params.mode == 'fullscreen', 'invalid layout mode')
        local l = viewport.get_layout()
        if l.mode ~= params.mode then ownership.release_inputs() end
        return viewport.apply_layout(l.window.w, l.window.h, params.mode)
    end,
    screenshot = protocol.screenshot,
    ['hud.ack'] = function(params)
        protocol.hud_ack(params.ackHudSeq)
        return {acked = params.ackHudSeq}
    end,
    quit = function() return {quitting = true} end,
}

function methods.info()
    local phase = lobby.active and 'lobby' or host_phase()
    local major, minor, revision = love.getVersion()
    local result = {hostPhase = phase, jitVersion = jit.version, saveDir = save_dir,
        loveVersion = table.concat({major, minor, revision}, '.'), gameVersion = G.VERSION,
        capabilities = capabilities, prngProbe = prng_probe,
        layoutState = viewport.get_layout(), profile = not lobby.active and profile_info() or nil}
    if phase == 'in_run' then
        result.deck = G.GAME.selected_back.effect.center.key
        result.stake = G.GAME.stake
        result.seed = G.GAME.pseudorandom.seed
        result.challenge = G.GAME.challenge
    end
    return result
end

methods['speed.set'] = function(params)
    assert(params.speed == 1 or params.speed == 2 or params.speed == 4, 'invalid speed')
    assert(boundary(), 'speed change requires an AI decision boundary')
    G.SETTINGS.GAMESPEED = params.speed
    return {speed = params.speed}
end

methods['takeover.set'] = function(params)
    assert(run_id > 0 and not state.outcome and not faulted, 'no active run')
    local previous = ownership.mode
    ownership.request(params.enabled)
    if ownership.mode ~= previous then invalidate() end
    return {controlMode = ownership.mode, ownershipEpoch = ownership.epoch}
end

function arena.configure()
    G.ARENA_VIEWPORT = viewport
    G.ARENA_DRAW_OVERLAY = arena.draw_overlay
    G.ARENA_FIXED_STEP = headless
    G.ARENA_NO_SLEEP = os.getenv('BALATRO_ARENA_NO_SLEEP') == '1'
    G.F_NO_SAVING = true
    G.ARENA_END_FROM_MENU = function()
        if run_id == 0 or ownership.mode ~= 'human_takeover' or G.STAGE ~= G.STAGES.RUN then
            return false
        end
        state.update_terminal()
        if not state.outcome then
            state.outcome = state.win_overlay() and 'victory' or 'abandoned'
            invalidate()
        end
        return true
    end
    G.ARENA_CONTINUE_FROM_MENU = function()
        if run_id > 0 and state.win_overlay() then state.endless = true end
    end
end

function arena.load(ready_file, probe)
    prng_probe = json.array(probe)
    save_dir = love.filesystem.getSaveDirectory()
    local ready = {pid = pid(), protocolVersion = '0.1', jitVersion = jit.version, saveDir = save_dir}
    arena.resize(love.graphics.getDimensions())
    if lobby.active then
        G.FPS_CAP = 30
        methods = {info = methods.info, ping = methods.ping, quit = methods.quit,
            screenshot = methods.screenshot, ['layout.set'] = methods['layout.set']}
    end
    if not ready_file or ready_file == '' then return end
    protocol.open(ready_file, ready, methods)
    capabilities = ready.capabilities
end

local function refresh()
    tick = tick + 1
    if starting and host_phase() == 'in_run' then starting = false end
    if run_id == 0 or starting or faulted then return end
    state.update_terminal()
    local ready = state.is_decision_ready()
    local settled_now = false
    if pending then
        if tick > pending.tick and (state.outcome or ready and
            (not pending.settled or pending.settled())) then
            pending.result.status = 'committed'
            pending = nil
            settled_now = true
        elseif love.timer.getTime() > pending.deadline then
            latch_fault('native ' .. pending.result.kind .. ' did not settle in ' .. state.phase())
            return
        else
            return
        end
    end
    if ownership.update(ready or state.outcome) then invalidate() end
    local observable = state.outcome or ready and ownership.mode == 'ai'
    if not observable and snapshot then invalidate() end
    if not observable and not settled_now or snapshot then return end

    local phase = state.phase()
    local observation = state.snapshot(phase)
    if ready and ownership.mode == 'ai' then
        observation.legalActions, observation.actionScopes = actions.scopes(phase)
    end
    if observable then
        snapshot = observation
        decision_seq, version = decision_seq + 1, version + 1
    end
    if settled_now then last_settlement = expanded(controls(), observation) end
end

function arena.update(dt)
    if lobby.active then
        protocol.update()
        lobby.update()
        return
    end
    if not faulted and state.outcome ~= 'abandoned' and state.outcome ~= 'victory' then
        local ok, err = xpcall(function() G:update(dt) end, debug.traceback)
        if not ok then
            if run_id == 0 then error(err, 0) end
            latch_fault(err)
        end
    end
    local ok, err = xpcall(refresh, debug.traceback)
    if not ok then latch_fault(err) end
    protocol.update()
end

function arena.draw()
    if lobby.active then return lobby.draw() end
    if not faulted then
        local ok, err = xpcall(function() G:draw() end, debug.traceback)
        if not ok then
            if run_id == 0 then error(err, 0) end
            latch_fault(err)
        end
    end
    local layout = viewport.get_layout()
    if layout.mode == 'split' then
        hud.draw(layout, protocol.hud_payload())
    else
        hud.draw_fullscreen_hint(layout)
    end
end

function arena.draw_overlay()
    local payload = protocol.hud_payload()
    if payload and payload.actionPreview and preview_phase ~= state.phase() then
        protocol.clear_preview()
    end
    if payload and viewport.get_layout().mode == 'split' then
        overlay.draw(payload.actionPreview)
    end
end

function arena.resize(w, h)
    local old = viewport.get_layout()
    if old and (old.window.w ~= w or old.window.h ~= h) then ownership.release_inputs() end
    viewport.apply_layout(w, h)
end

function arena.input(event, a, b, c, ...)
    if event == 'focus' and not a then
        ownership.release_inputs()
        panel_press = nil
    end
    if lobby.active then
        lobby.input(event, a, b, c, ...)
        return true
    end
    if event == 'keypressed' and a == toggle_key then
        ownership.release_inputs()
        panel_press = nil
        hud.toggle()
        return true
    end
    if event == 'keyreleased' and a == toggle_key then return true end
    local pointer = event == 'mousepressed' or event == 'mousereleased' or event == 'mousemoved'
    local x, y
    if pointer then x, y = a, b else x, y = love.mouse.getPosition() end
    local in_game = viewport.game_contains(x, y)
    if event == 'mousepressed' and c == 1 then panel_press = not in_game end
    if event == 'mousereleased' and c == 1 then
        local cancel = not in_game or panel_press == true
        panel_press = nil
        if cancel then
            ownership.release_inputs()
            if in_game then return true end
        end
    end
    if not in_game then
        hud.input(event, a, b, c, ...)
        if event ~= 'keyreleased' and event ~= 'gamepadreleased'
            and event ~= 'keypressed' then return true end
    elseif event == 'mousemoved' then
        return headless
    end
    local command = event == 'keypressed' and ({f4 = 'takeover_toggle', f5 = 'pause_toggle',
        f6 = 'step', f7 = 'pace_next'})[a]
    if command and not headless then
        protocol.hud_control(command)
        return true
    end
    if faulted or state.outcome or ownership.blocks(headless) then return true end
    if not in_game then
        if event == 'keyreleased' or event == 'gamepadreleased' then ownership.release_inputs() end
        return true
    end
    if event == 'textinput' then
        if G.CONTROLLER.text_input_hook then
            for char in a:gmatch('[ -~]') do G.FUNCS.text_input_key({key = char}) end
        end
        return true
    end
    if event == 'keypressed' and G.CONTROLLER.text_input_hook
        and love.keyboard.hasTextInput() and (#a == 1 or a == 'space') then
        return true
    end
    return false
end

arena.quit = protocol.close
return arena
