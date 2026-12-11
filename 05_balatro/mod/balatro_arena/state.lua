local json = require('balatro_arena.json')
local state = {}
local packs = {TAROT_PACK = true, PLANET_PACK = true, SPECTRAL_PACK = true,
    STANDARD_PACK = true, BUFFOON_PACK = true}
local hand_packs = {TAROT_PACK = true, SPECTRAL_PACK = true}
local areas = {'hand', 'jokers', 'consumeables', 'shop_jokers', 'shop_vouchers',
    'shop_booster', 'pack_cards', 'deck', 'discard', 'play'}

function state.reset()
    state.outcome, state.cleared, state.endless = nil, false, false
    state.uids, state.last_facing, state.next_uid = {}, {}, 0
end

function state.uid(card)
    if not state.uids[card] or state.last_facing[card] == 'front' and card.facing == 'back' then
        state.next_uid = state.next_uid + 1
        state.uids[card] = 'c' .. state.next_uid
    end
    state.last_facing[card] = card.facing
    return state.uids[card]
end

function state.phase()
    if state.outcome then return 'TERMINAL' end
    if G.STAGE ~= G.STAGES.RUN then return 'MENU' end
    if state.win_overlay() then return 'WIN_OVERLAY' end
    for name, value in pairs(G.STATES) do
        if value == G.STATE then return name end
    end
    return 'TRANSITION'
end

function state.win_overlay()
    return G.STATE == G.STATES.ROUND_EVAL and G.GAME.win_notified and
        G.OVERLAY_MENU and G.OVERLAY_MENU == G.ARENA_WIN_OVERLAY
end

function state.update_terminal()
    if state.outcome or G.STAGE ~= G.STAGES.RUN then return end
    if G.STATE == G.STATES.GAME_OVER then
        state.outcome = state.endless and 'endless_defeat' or 'defeat'
    elseif state.win_overlay() then
        state.cleared = true
    end
end

local function node(box, id)
    return box and box:get_UIE_by_ID(id)
end

local function button(root, name)
    if not root then return end
    if root.config and root.config.button == name and root.states.visible ~= false then
        return root
    end
    for _, child in ipairs(root.children or {}) do
        local match = button(child, name)
        if match then return match end
    end
end

function state.blind_buttons()
    local choice = G.GAME.blind_on_deck
    local box = choice and G.blind_select_opts and G.blind_select_opts[choice:lower()]
    local select = node(box, 'select_blind_button')
    local tag = node(box, 'tag_container')
    return select and select.config.button == 'select_blind' and select,
        tag and tag.config.ref_table and button(tag, 'skip_blind')
end

function state.cash_button()
    local mounted = G.ARENA_CASH_OUT
    local cash = mounted and mounted.config.major == G.round_eval and
        node(mounted, 'cash_out_button')
    return cash and cash.states.visible ~= false and cash.config.button == 'cash_out' and cash
end

local function stable_hand()
    if not G.hand or not G.deck or (G.play and #G.play.cards > 0) then return false end
    if #G.hand.cards < math.max(0, G.hand.config.card_limit) and #G.deck.cards > 0 then
        -- Consumables and discards can legitimately leave fewer cards in hand.
        if not G.STATE_COMPLETE or #G.hand.cards == 0 then return false end
    end
    for _, card in ipairs(G.hand.cards) do
        if card.area ~= G.hand or (card.ability.forced_selection and not card.highlighted) then
            return false
        end
    end
    return true
end

function state.is_pack(phase)
    return packs[phase or state.phase()] == true
end

function state.skip_pack_ready()
    return G.pack_cards and #G.pack_cards.cards > 0 and
        (not hand_packs[state.phase()] or (G.hand and
            (#G.hand.cards > 0 or G.hand.config.card_limit <= 0)))
end

function state.is_decision_ready()
    if state.outcome or G.STAGE ~= G.STAGES.RUN or G.STATE == G.STATES.GAME_OVER or
        G.screenwipe or G.TAROT_INTERRUPT or (G.STOP_USE or 0) > 0 or
        (G.GAME.STOP_USE or 0) > 0 then return false end
    for _, locked in pairs(G.CONTROLLER.locks) do
        if locked then return false end
    end
    if G.CONTROLLER.dragging.target or G.CONTROLLER.L_cursor_queue then return false end
    if G.OVERLAY_MENU or G.SETTINGS.paused then
        return not not (state.win_overlay() and G.SETTINGS.paused and
            button(G.OVERLAY_MENU.UIRoot, 'exit_overlay_menu'))
    end

    -- Native blocking events carry scoring, draws, money and delayed shop generation.
    for _, event in ipairs(G.E_MANAGER.queues.base) do
        if event.blocking then return false end
    end
    local phase = state.phase()
    if phase == 'BLIND_SELECT' then
        local select, skip = state.blind_buttons()
        local tag = (G.GAME.round_resets.blind_tags or {})[G.GAME.blind_on_deck]
        return not not (G.blind_select and G.blind_prompt_box and select and (not tag or skip))
    elseif phase == 'SELECTING_HAND' then
        if not (G.STATE_COMPLETE and G.buttons and stable_hand() and #G.hand.cards > 0) then
            return false
        end
        local blind = G.GAME.blind
        if blind.name == 'Cerulean Bell' and not blind.disabled then
            for _, card in ipairs(G.hand.cards) do
                if card.ability.forced_selection then return true end
            end
            return false
        end
        return true
    elseif phase == 'ROUND_EVAL' then
        return (not G.GAME.win_notified or state.endless) and not not state.cash_button()
    elseif phase == 'SHOP' then
        return not not (G.shop and G.ARENA_READY_SHOP == G.shop and
            G.shop_jokers and G.shop_vouchers and G.shop_booster and
            node(G.shop, 'next_round_button') and not G.shop.alignment.offset.py)
    elseif packs[phase] then
        return not not (G.booster_pack and G.pack_cards and #G.pack_cards.cards > 0 and
            (G.GAME.pack_choices or 0) > 0 and not G.booster_pack.alignment.offset.py and
            (not hand_packs[phase] or stable_hand()))
    end
    return false
end

local display_fields = {label = true, chip_text = true, chips_text = true, voucher_text = true,
    loc_blind_states = true, dollars_to_be_earned = true, example = true}

local function canonical(value, visited)
    local kind = type(value)
    if kind == 'number' then
        -- Retain the full precision of the pseudorandom accumulators.
        return string.format('%.17g', value)
    elseif kind == 'string' or kind == 'boolean' then
        return json.encode(value)
    elseif kind ~= 'table' or getmetatable(value) or visited[value] then
        return 'null'
    end
    visited[value] = true
    local items = {}
    for key, item in pairs(value) do
        if (type(key) == 'string' or type(key) == 'number') and not display_fields[key] and
            (type(item) == 'number' or type(item) == 'boolean' or type(item) == 'string' or
                type(item) == 'table' and not getmetatable(item)) then
            items[#items + 1] = canonical(key, visited) .. ':' .. canonical(item, visited)
        end
    end
    visited[value] = nil
    table.sort(items)
    return '{' .. table.concat(items, ',') .. '}'
end

local function digest(value)
    return (love.data.hash('sha256', canonical(value, {})):gsub('.', function(byte)
        return string.format('%02x', byte:byte())
    end))
end

local function edition(card)
    local result = {}
    for key, value in pairs(card.edition or {}) do
        if type(value) ~= 'table' then result[key] = value end
    end
    return result
end

-- Only score-related scalars. In particular, never serialize arbitrary ability
-- tables, which can contain references and unrelated run state.
local score_fields = {'mult', 't_mult', 't_chips', 'Xmult', 'x_mult', 'chips',
    'chip_mod', 's_mult', 'size', 'min', 'max', 'repetitions'}
local function score_ability(ability)
    local result = {}
    for _, key in ipairs(score_fields) do
        if type(ability[key]) == 'number' then result[key] = ability[key] end
    end
    if type(ability.extra) == 'number' then
        result.extra = ability.extra
    elseif type(ability.extra) == 'table' then
        result.extra = {}
        for _, key in ipairs(score_fields) do
            if type(ability.extra[key]) == 'number' then result.extra[key] = ability.extra[key] end
        end
    end
    return result
end

local function card_view(card, slot)
    local result = {uid = state.uid(card), slot = slot,
        forced = not not card.ability.forced_selection}
    if card.facing == 'back' then return result end
    result.key = card.config.center.key
    result.set = card.ability.set
    result.edition = edition(card)
    result.debuff = not not card.debuff
    if card.playing_card or result.set == 'Default' or result.set == 'Enhanced' then
        if card.ability.effect ~= 'Stone Card' then
            result.rank, result.suit = card.base.id, card.base.suit
        end
        result.enhancement, result.seal = result.key, card.seal
        result.baseChips = card.ability.effect == 'Stone Card' and 0 or card.base.nominal
        result.bonusChips = card.ability.perma_bonus or 0
    else
        result.cost, result.sellCost, result.eternal = card.cost, card.sell_cost, not not card.ability.eternal
        result.perishable, result.perishTally = card.ability.perishable, card.ability.perish_tally
        result.rental = card.ability.rental
        if result.set == 'Joker' then result.ability = score_ability(card.ability) end
    end
    return result
end

local function cards(area)
    local result = json.array({})
    for slot, card in ipairs(area and area.cards or {}) do result[slot] = card_view(card, slot) end
    return result
end

local function deck_preview()
    local result = {count = #G.deck.cards, unknown = 0, stones = 0, ranks = {},
        suits = {Spades = 0, Hearts = 0, Clubs = 0, Diamonds = 0},
        effectiveSuits = {Spades = 0, Hearts = 0, Clubs = 0, Diamonds = 0}}
    -- The deck itself is face down as a stack, but its unordered composition is public.
    -- Vanilla groups face-down draws with the unplayed deck in the aggregate.
    -- It exposes neither individual identities nor a separate composition for those draws.
    for _, card in pairs(G.playing_cards) do
        if card.ability.wheel_flipped then result.unknown = result.unknown + 1 end
        if card.area == G.deck or card.ability.wheel_flipped then
            if card.ability.effect == 'Stone Card' then
                result.stones = result.stones + 1
            else
                local rank = tostring(card.base.id)
                result.ranks[rank] = (result.ranks[rank] or 0) + 1
                result.suits[card.base.suit] = result.suits[card.base.suit] + 1
                for suit, count in pairs(result.effectiveSuits) do
                    if card:is_suit(suit) then result.effectiveSuits[suit] = count + 1 end
                end
            end
        end
    end
    return result
end

local function rules_audit(phase)
    local game, private_areas, tags = G.GAME, {}, {}
    for _, name in ipairs(areas) do
        local area = G[name]
        if area and (name ~= 'pack_cards' or packs[phase]) and
            (not name:match('^shop_') or G.shop) then
            local ordered = {}
            for i, card in ipairs(area.cards) do
                ordered[i] = {key = card.config.center.key, base = card.base, ability = card.ability,
                    edition = card.edition, seal = card.seal, debuff = card.debuff,
                    facing = card.facing, cost = card.cost, sellCost = card.sell_cost,
                    pinned = card.pinned, added = card.added_to_deck, playing = card.playing_card}
            end
            private_areas[name] = {cards = ordered, limit = area.config.card_limit}
        end
    end
    for i, tag in ipairs(game.tags) do
        tags[i] = {key = tag.key, triggered = tag.triggered, ability = tag.ability}
    end
    local rules = {}
    local omit = {blind = true, current_round = true, tags = true, STOP_USE = true,
        selected_back = true, viewed_back = true, current_hand = true, round_text = true,
        interrupt = true, last_alert = true}
    for key, value in pairs(game) do
        if not omit[key] then rules[key] = value end
    end
    local round = {}
    for key, value in pairs(game.current_round) do
        if not omit[key] then round[key] = value end
    end
    local native_rng = G.ARENA_RULE_RNG
    local area_digests = {}
    for name, area in pairs(private_areas) do area_digests[name] = digest(area) end
    local sections = {areas = digest(area_digests), game = digest(rules), round = digest(round),
        tags = digest(tags), blind = digest(game.blind:save()),
        rng = digest({seeded = game.pseudorandom, native = native_rng})}
    return {seed = game.pseudorandom.seed, rngDigest = sections.rng,
        deckOrderHash = digest(private_areas.deck.cards), sections = sections,
        canonicalDigest = digest({phase = phase, sections = sections,
            back = game.selected_back.effect.center.key, nextPlayingCard = G.playing_card,
            outcome = state.outcome, endless = state.endless, cleared = state.cleared})}
end

function state.snapshot(phase)
    local game = G.GAME
    local round, resets = game.current_round, game.round_resets
    local levels, tags, vouchers = {}, json.array({}), json.array({})
    for name, hand in pairs(game.hands) do
        if hand.visible then
            levels[name] = {level = hand.level, chips = hand.chips, mult = hand.mult,
                played = hand.played, playedThisRound = hand.played_this_round}
        end
    end
    for i, tag in ipairs(game.tags) do
        tags[i] = {key = tag.key, triggered = not not tag.triggered}
    end
    for key, owned in pairs(game.used_vouchers) do
        if owned then vouchers[#vouchers + 1] = key end
    end
    table.sort(vouchers)
    local blind = game.blind
    local blind_choice
    if phase == 'BLIND_SELECT' then
        local select, skip = state.blind_buttons()
        if select then
            local center = select.config.ref_table
            blind_choice = {key = center.key, name = center.name,
                chips = get_blind_amount(resets.blind_ante) * center.mult *
                    game.starting_params.ante_scaling,
                dollars = game.modifiers.no_blind_reward and
                    game.modifiers.no_blind_reward[game.blind_on_deck] and 0 or center.dollars}
            if skip then
                local tag = skip.config.ref_table
                blind_choice.skipTag, blind_choice.orbitalHand = tag.key, tag.ability.orbital_hand
            end
        end
    end
    for card in pairs(state.uids) do
        if not card.area or card.area == G.deck or card.area == G.discard or card.area == G.play then
            state.uids[card], state.last_facing[card] = nil, nil
        end
    end
    return {
        highestHandScore = game.round_scores.hand.amt,
        roundInfo = {ante = resets.ante, round = game.round, dollars = game.dollars,
            bankruptAt = game.bankrupt_at, chips = game.chips, handsLeft = round.hands_left,
            interestCap = game.modifiers.no_interest and 0 or game.interest_cap,
            interestAmount = game.interest_amount, deckKey = game.selected_back.effect.center.key,
            chipsDollarCap = not not game.modifiers.chips_dollar_cap,
            blindMinCards = blind.debuff and blind.debuff.h_size_ge,
            blindMaxCards = blind.debuff and blind.debuff.h_size_le,
            blindDebuffHand = blind.debuff and blind.debuff.hand,
            discardsLeft = round.discards_left, onDeck = game.blind_on_deck,
            blindChoice = blind_choice,
            blindKey = blind.config.blind.key, blindName = blind.name, blindChips = blind.chips,
            blindDisabled = not not blind.disabled, onlyHand = blind.only_hand,
            jokerLimit = G.jokers.config.card_limit, consumableLimit = G.consumeables.config.card_limit,
            handLimit = G.hand.config.card_limit, clearedAnte8 = state.cleared},
        hand = cards(G.hand), jokers = cards(G.jokers), consumeables = cards(G.consumeables),
        shop = G.shop and {cards = cards(G.shop_jokers), vouchers = cards(G.shop_vouchers),
            boosters = cards(G.shop_booster), rerollCost = round.reroll_cost} or json.null,
        pack = packs[phase] and {cards = cards(G.pack_cards), choices = game.pack_choices} or json.null,
        vouchersOwned = vouchers, tags = tags, handLevels = levels, deckPublic = deck_preview(),
        audit = rules_audit(phase),
    }
end

return state
