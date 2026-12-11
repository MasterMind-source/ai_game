-- This harness is appended to a disposable game tree for the replay comparison.
local json = require('balatro_arena.json')
local native_update, native_draw, native_start = love.update, love.draw, Game.start_run
local native_splash = Game.splash_screen

function Game:splash_screen()
    G.SETTINGS.skip_splash = 'Yes'
    native_splash(self)
end

local scenarios = {'shop', 'skip', 'victory', 'defeat'}
local scenario, phase = 1, 'menu'
local report = {}
local frames = 0

local function card_keys(area)
    local cards = json.array({})
    for _, card in ipairs(area.cards) do
        cards[#cards + 1] = {center = card.config.center.key, face = card.config.card_key}
    end
    return cards
end

local function finish(extra)
    local game = G.GAME
    extra.ante = game.round_resets.ante
    extra.chips = game.chips
    extra.dollars = game.dollars
    extra.handsLeft = game.current_round.hands_left
    extra.discardsLeft = game.current_round.discards_left
    extra.blind = game.round_resets.blind_choices[game.blind_on_deck]
    extra.deck = card_keys(G.deck)
    extra.hand = card_keys(G.hand)
    extra.discard = card_keys(G.discard)
    extra.tags = json.array({})
    for _, tag in ipairs(game.tags) do
        extra.tags[#extra.tags + 1] = {key = tag.key, triggered = tag.triggered or false}
    end
    extra.pseudorandom = copy_table(game.pseudorandom)
    report[scenarios[scenario]] = extra

    if scenario == #scenarios then
        assert(love.filesystem.write('determinism.json', json.encode(report)))
        phase = 'done'
    else
        scenario = scenario + 1
        phase = 'menu'
        if G.OVERLAY_MENU then G.FUNCS.exit_overlay_menu() end
        G.FUNCS.go_to_menu()
    end
end

function Game:start_run(args)
    native_start(self, args)
    local name = scenarios[scenario]
    if name == 'skip' then
        G.GAME.round_resets.blind_tags.Small = 'tag_charm'
    elseif name == 'victory' or name == 'defeat' then
        -- Enter the terminal-round fixture directly, then let native scoring,
        -- end_round and the actual outcome overlay settle.
        local resets = G.GAME.round_resets
        resets.ante = G.GAME.win_ante
        resets.blind_states.Small, resets.blind_states.Big = 'Hide', 'Hide'
        resets.blind_choices.Boss = 'bl_hook'
    end
end

local function step()
    local name = scenarios[scenario]
    if phase == 'menu' and G.STATE == G.STATES.MENU and not G.screenwipe then
        G.SETTINGS.GAMESPEED = 4
        G.GAME.viewed_back = Back(G.P_CENTERS.b_blue)
        G.FUNCS.start_run(nil, {seed = 'ARENA01', stake = 2})
        phase = 'blind'
    elseif phase == 'blind' and G.blind_select and not G.screenwipe then
        if name == 'skip' then
            local tag = assert(G.blind_select_opts.small:get_UIE_by_ID('tag_container'))
            G.FUNCS.skip_blind(tag)
            phase = 'pack'
        else
            local choice = name == 'shop' and G.blind_select_opts.small or G.blind_select_opts.boss
            G.FUNCS.select_blind(assert(choice:get_UIE_by_ID('select_blind_button')))
            phase = 'hand'
        end
    elseif phase == 'pack' and G.STATE == G.STATES.TAROT_PACK and G.pack_cards and
            #G.pack_cards.cards == G.GAME.pack_size then
        finish({pack = card_keys(G.pack_cards), size = G.GAME.pack_size, skips = G.GAME.skips})
    elseif phase == 'hand' and G.STATE == G.STATES.SELECTING_HAND and G.STATE_COMPLETE and
            #G.hand.cards == G.hand.config.card_limit then
        G.GAME.blind.chips = name == 'defeat' and 1000000 or 1
        if name == 'defeat' then G.GAME.current_round.hands_left = 1 end
        local card = G.hand.cards[1]
        card:set_ability(G.P_CENTERS.m_lucky)
        G.hand:add_to_highlighted(card)
        G.FUNCS.play_cards_from_highlighted()
        phase = 'scoring'
    elseif phase == 'scoring' then
        if name == 'shop' and G.round_eval then
            for _, box in pairs(G.I.UIBOX) do
                if box.config.major == G.round_eval then
                    local button = box:get_UIE_by_ID('cash_out_button')
                    if button then
                        G.FUNCS.cash_out(button)
                        phase = 'shop'
                        break
                    end
                end
            end
        elseif name == 'defeat' and G.STATE == G.STATES.GAME_OVER and G.OVERLAY_MENU then
            finish({outcome = 'defeat', nativeWonFlag = G.GAME.won})
        elseif name == 'victory' and G.STATE == G.STATES.ROUND_EVAL and
                G.GAME.win_notified and G.OVERLAY_MENU then
            finish({outcome = 'victory'})
        end
    elseif phase == 'shop' and G.STATE == G.STATES.SHOP and
            G.shop_booster and #G.shop_booster.cards == 2 then
        finish({boosters = card_keys(G.shop_booster), jokers = card_keys(G.shop_jokers),
            vouchers = card_keys(G.shop_vouchers)})
    end
end

function love.update(dt)
    native_update(dt)
    frames = frames + 1
    if phase ~= 'done' then
        local previous = phase
        step()
        if phase ~= previous or frames % 300 == 0 then
            io.stderr:write(string.format('%s %s frame=%d state=%s chips=%s target=%s paused=%s queue=%s\n',
                scenarios[scenario], phase, frames, tostring(G.STATE), tostring(G.GAME.chips),
                tostring(G.GAME.blind and G.GAME.blind.chips), tostring(G.SETTINGS.paused),
                tostring(#G.E_MANAGER.queues.base)))
        end
    end
end

function love.draw()
    native_draw()
    if frames % 20 == 0 and REPLAY_DELAY > 0 then love.timer.sleep(REPLAY_DELAY) end
end
