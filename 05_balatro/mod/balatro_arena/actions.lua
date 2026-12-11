local json = require('balatro_arena.json')
local state = require('balatro_arena.state')
local actions = {}
local ledger = {}

function actions.reset()
    ledger = {}
end

local function ledger_key(run_id, epoch, decision, seq)
    return string.format('%.0f/%.0f/%.0f/%.0f', run_id, epoch, decision, seq)
end

function actions.record(result)
    ledger[ledger_key(result.runId, result.ownershipEpoch, result.decisionSeq, result.actionSeq)] =
        result
end

function actions.receipt(run_id, epoch, decision, seq)
    return ledger[ledger_key(run_id, epoch, decision, seq)]
end

local function button(card, id)
    return {config = {ref_table = card, id = id}}
end

local function affordable(cost, allow_free)
    return (allow_free and cost == 0) or G.GAME.dollars - cost >= G.GAME.bankrupt_at
end

local function space(card)
    local set = card.ability.set
    if set == 'Default' or set == 'Enhanced' then return true end
    local area = set == 'Joker' and G.jokers or card.ability.consumeable and G.consumeables
    local bonus = card.edition and card.edition.negative and 1 or 0
    return area and #area.cards < area.config.card_limit + bonus
end

local function lookup(area, uid)
    for _, card in ipairs(area and area.cards or {}) do
        if state.uid(card) == uid then return card end
    end
end

local function array()
    return json.array({})
end

local function uids(cards)
    local result = array()
    for i, card in ipairs(cards) do result[i] = state.uid(card) end
    return result
end

local function targets(area, ids, minimum, maximum, forced)
    assert(type(ids) == 'table' and ids ~= json.null and not json.is_object(ids), 'expected UID array')
    assert(#ids >= minimum and #ids <= maximum, 'invalid selection size')
    local cards, seen = {}, {}
    for i, uid in ipairs(ids) do
        local card = lookup(area, uid)
        assert(card and not seen[card], 'unknown or duplicate card UID')
        cards[i], seen[card] = card, true
    end
    for _, card in ipairs(forced or {}) do
        assert(seen[card], 'forced card must be selected')
    end
    return cards
end

local function forced_cards()
    local forced = {}
    for _, card in ipairs(G.hand.cards) do
        if card.ability.forced_selection then forced[#forced + 1] = card end
    end
    return forced
end

local function highlight(cards)
    G.hand:unhighlight_all()
    for _, card in ipairs(cards) do
        if not card.highlighted then G.hand:add_to_highlighted(card, true) end
    end
end

local function can_use(card, selection)
    if not card.ability.consumeable or
        (card.ability.name == 'Ankh' and #G.jokers.cards >= G.jokers.config.card_limit) then
        return false
    end
    if card.ability.name == 'Aura' and selection[1] and selection[1].facing == 'back' then
        return false
    end
    -- The native predicate reads this list. Restore it even if the predicate raises.
    local old = G.hand.highlighted
    G.hand.highlighted = selection
    local ok, result = pcall(card.can_use_consumeable, card)
    G.hand.highlighted = old
    if not ok then error(result, 0) end
    return result
end

local function use_scope(card, forced)
    local consumeable = card.ability.consumeable
    if not consumeable then return end
    local minimum, maximum = 0, 0
    if consumeable.max_highlighted then
        minimum = consumeable.min_highlighted or 1
        maximum = consumeable.mod_num or consumeable.max_highlighted
    elseif card.ability.name == 'Aura' then
        minimum, maximum = 1, 1
    end
    local candidates, selected, required = {}, {}, {}
    for _, target in ipairs(forced) do required[target] = true end
    if maximum > 0 then
        for _, target in ipairs(G.hand.cards) do
            if card.ability.name ~= 'Aura' or (target.facing ~= 'back' and not target.edition) then
                candidates[#candidates + 1] = target
                if required[target] then selected[#selected + 1] = target end
            end
        end
        if #selected ~= #forced then return end
        for _, target in ipairs(candidates) do
            if #selected >= minimum then break end
            if not required[target] then selected[#selected + 1] = target end
        end
        maximum = math.min(maximum, #candidates, G.hand.config.highlighted_limit)
    end
    if #selected >= minimum and #selected <= maximum and can_use(card, selected) then
        return {uid = state.uid(card), minTargets = math.max(minimum, #selected),
            maxTargets = maximum, targetHandUids = uids(candidates),
            forcedHandUids = maximum > 0 and uids(forced) or array()}
    end
end

function actions.scopes(phase)
    local legal, scope = array(), {}
    local function add(kind, detail)
        legal[#legal + 1], scope[kind] = kind, detail or {}
    end
    if phase == 'WIN_OVERLAY' then
        add('finish_victory')
        add('continue_endless')
        return legal, scope
    end
    local forced = forced_cards()
    local function list(kind, area, predicate, targeted)
        local options = array()
        for _, card in ipairs(area and area.cards or {}) do
            if card.facing ~= 'back' and (not predicate or predicate(card)) then
                local option = not targeted and {uid = state.uid(card)} or use_scope(card, forced)
                if option then options[#options + 1] = option end
            end
        end
        if #options > 0 then add(kind, {cards = options}) end
    end
    local function permutation(kind, area)
        if #area.cards > 1 then add(kind, {uids = uids(area.cards)}) end
    end
    if phase == 'BLIND_SELECT' then
        local select, skip = state.blind_buttons()
        if select then add('select_blind') end
        if skip then add('skip_blind') end
    elseif phase == 'SELECTING_HAND' then
        local hand = {uids = uids(G.hand.cards), forcedHandUids = uids(forced),
            minCards = math.max(1, #forced), maxCards = math.min(5, #G.hand.cards,
                G.hand.config.highlighted_limit)}
        if not G.GAME.blind.block_play then add('play_hand', hand) end
        if G.GAME.current_round.discards_left > 0 then add('discard_hand', hand) end
        permutation('reorder_hand', G.hand)
    elseif phase == 'ROUND_EVAL' then
        add('cash_out')
    elseif phase == 'SHOP' then
        local function cost(card) return affordable(card.cost, true) end
        list('buy_card', G.shop_jokers, function(card) return cost(card) and space(card) end)
        list('buy_and_use', G.shop_jokers, cost, true)
        list('redeem_voucher', G.shop_vouchers, function(card) return affordable(card.cost, false) end)
        list('open_booster', G.shop_booster, cost)
        if affordable(G.GAME.current_round.reroll_cost, true) then add('reroll_shop') end
        add('next_round')
    elseif state.is_pack(phase) then
        local options = array()
        for _, card in ipairs(G.pack_cards.cards) do
            if card.facing ~= 'back' then
                local option = card.ability.consumeable and use_scope(card, forced) or
                    (not card.ability.consumeable and space(card) and {uid = state.uid(card)})
                if option then options[#options + 1] = option end
            end
        end
        if #options > 0 then add('pick_pack_card', {cards = options}) end
        if state.skip_pack_ready() then add('skip_pack') end
        if G.hand and #G.hand.cards > 0 then permutation('reorder_hand', G.hand) end
    end
    list('use_consumable', G.consumeables, nil, true)
    list('sell_joker', G.jokers, function(card) return card:can_sell_card() end)
    list('sell_consumable', G.consumeables, function(card) return card:can_sell_card() end)
    permutation('reorder_jokers', G.jokers)
    return legal, scope
end

local card_areas = {buy_card = 'shop_jokers', buy_and_use = 'shop_jokers',
    redeem_voucher = 'shop_vouchers', open_booster = 'shop_booster', pick_pack_card = 'pack_cards',
    sell_joker = 'jokers', sell_consumable = 'consumeables', use_consumable = 'consumeables'}

local function debuff_hint(cards)
    local blind = G.GAME.blind
    if blind.disabled or not blind.debuff then return false end
    if blind.debuff.h_size_ge and #cards < blind.debuff.h_size_ge or
        blind.debuff.h_size_le and #cards > blind.debuff.h_size_le then return true end
    if not blind.debuff.hand and blind.name ~= 'The Eye' and blind.name ~= 'The Mouth' then
        return false
    end
    for _, card in ipairs(cards) do
        if card.facing == 'back' or card.ability.effect == 'Stone Card' then return nil end
    end
    local hand, _, hands = G.FUNCS.get_poker_hand_info(cards)
    return not not (blind.debuff.hand and next(hands[blind.debuff.hand]) or
        blind.name == 'The Eye' and blind.hands[hand] or
        blind.name == 'The Mouth' and blind.only_hand and hand ~= blind.only_hand)
end

function actions.prepare(action)
    assert(json.is_object(action), 'expected action object')
    local kind = action.kind
    local _, scopes = actions.scopes(state.phase())
    local scope = assert(scopes[kind], 'action unavailable in current decision')
    local funcs = G.FUNCS
    if kind == 'play_hand' or kind == 'discard_hand' then
        local selection = targets(G.hand, action.handUids, scope.minCards, scope.maxCards, forced_cards())
        local round = G.GAME.current_round
        local counter = kind == 'play_hand' and 'hands_left' or 'discards_left'
        local old = round[counter]
        local will_debuff
        if kind == 'play_hand' then will_debuff = debuff_hint(selection) end
        return function()
            highlight(selection)
            if kind == 'play_hand' then funcs.play_cards_from_highlighted(nil)
            else funcs.discard_cards_from_highlighted(nil, nil) end
            return {willDebuffHand = will_debuff}
        end, function()
            return round[counter] < old or state.phase() ~= 'SELECTING_HAND'
        end
    elseif kind == 'reorder_hand' or kind == 'reorder_jokers' then
        local area = kind == 'reorder_hand' and G.hand or G.jokers
        assert(not G.CONTROLLER.dragging.target, 'cannot reorder while dragging')
        for _, card in ipairs(area.cards) do assert(not card.states.drag.is, 'card is dragging') end
        local order = targets(area, action.uids, #area.cards, #area.cards)
        return function()
            for i, card in ipairs(order) do area.cards[i] = card end
            area:align_cards()
            area:set_ranks()
            for i, card in ipairs(order) do assert(area.cards[i] == card, 'native card order differs') end
            return {uids = uids(area.cards)}
        end
    elseif card_areas[kind] then
        local area = G[card_areas[kind]]
        local uid = kind == 'pick_pack_card' and action.packCardUid or action.cardUid
        local card = lookup(area, uid)
        local option
        for _, candidate in ipairs(scope.cards) do
            if candidate.uid == uid then option = candidate; break end
        end
        assert(card and card.area == area and option, 'card unavailable for action')
        local selection = {}
        if option.minTargets then
            local forced = option.maxTargets > 0 and forced_cards() or {}
            selection = targets(G.hand, action.targetHandUids or array(),
                option.minTargets, option.maxTargets, forced)
            assert(can_use(card, selection), 'consumable cannot be used on these targets')
        else
            assert(action.targetHandUids == nil, 'unexpected hand targets')
        end
        return function()
            if option.minTargets then highlight(selection) end
            if kind == 'buy_card' or kind == 'buy_and_use' then
                assert(funcs.buy_from_shop(button(card, kind == 'buy_and_use' and kind or nil)) ~= false, 'native purchase rejected')
            elseif kind == 'sell_joker' or kind == 'sell_consumable' then
                funcs.sell_card(button(card))
            else
                funcs.use_card(button(card))
            end
        end, function() return card.area ~= area end
    elseif kind == 'select_blind' or kind == 'skip_blind' then
        local select, skip = state.blind_buttons()
        local old = G.GAME.blind_on_deck
        return function()
            if kind == 'select_blind' then funcs.select_blind(select) else funcs.skip_blind(skip) end
        end, function()
            return state.phase() ~= 'BLIND_SELECT' or G.GAME.blind_on_deck ~= old
        end
    elseif kind == 'cash_out' then
        local cash = state.cash_button()
        return function() funcs.cash_out(cash) end, function() return state.phase() == 'SHOP' end
    elseif kind == 'reroll_shop' then
        local old = G.GAME.round_scores.times_rerolled.amt
        return function() funcs.reroll_shop(nil) end,
            function() return G.GAME.round_scores.times_rerolled.amt > old end
    elseif kind == 'next_round' then
        return function() funcs.toggle_shop(nil) end,
            function() return state.phase() ~= 'SHOP' end
    elseif kind == 'skip_pack' then
        return function() funcs.skip_booster(nil) end, function() return not state.is_pack() end
    elseif kind == 'finish_victory' then
        return function() state.outcome = 'victory' end
    elseif kind == 'continue_endless' then
        return function()
            funcs.exit_overlay_menu()
            state.endless = true
        end, function() return not G.OVERLAY_MENU end
    end
end

return actions
