-- Loaded only into the disposable staging tree used to generate the template.
local native_load, native_update = love.load, love.update
local requested

function love.load(...)
    compress_and_save('settings.jkr', {language = 'zh_CN', tutorial_complete = true})
    native_load(...)
end

function love.update(dt)
    native_update(dt)
    if not requested and G.STATE == G.STATES.MENU and not G.screenwipe then
        G.FUNCS.profile_select()
        local old = G.F_NO_ACHIEVEMENTS
        G.F_NO_ACHIEVEMENTS = true
        G.FUNCS.unlock_all()
        G.F_NO_ACHIEVEMENTS = old
        -- Native stake selection uses profile.all_unlocked. Persist the eight
        -- stake entries in metadata as well, since they live outside P_CENTERS.
        for key in pairs(G.P_STAKES) do G.ARGS.save_progress.UDA[key] = 'u' end
        requested = true
    elseif requested then
        local meta = STR_UNPACK(get_compressed('1/meta.jkr') or 'return {}')
        local profile = STR_UNPACK(get_compressed('1/profile.jkr') or 'return {}')
        if not (profile.all_unlocked and meta.unlocked and meta.unlocked.stake_gold) then return end
        local settings = STR_UNPACK(assert(get_compressed('settings.jkr')))
        assert(settings.language == 'zh_CN' and settings.tutorial_complete)
        for _, set in ipairs({'Joker', 'Voucher', 'Back', 'Stake'}) do
            for _, center in ipairs(G.P_CENTER_POOLS[set]) do
                assert(meta.unlocked[center.key], 'missing ' .. center.key)
            end
        end
        assert(not love.filesystem.getInfo('1/save.jkr'))
        love.event.quit()
    end
end
