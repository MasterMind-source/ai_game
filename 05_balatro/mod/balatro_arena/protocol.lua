local socket = require('socket')
local json = require('balatro_arena.json')
local protocol = {}
local server, methods, quit_client, quit_deadline
local clients = {}
local frame_limit, queue_limit = 65536, 262144
local hud, hud_events, hud_seq = nil, {}, 0

function protocol.hud_ack(seq)
    if seq == nil then return end
    assert(type(seq) == 'number' and seq % 1 == 0 and seq >= 0 and seq <= hud_seq,
        'invalid HUD acknowledgement')
    while hud_events[1] and hud_events[1].seq <= seq do table.remove(hud_events, 1) end
end

function protocol.hud_events()
    local events = json.array({})
    for i, event in ipairs(hud_events) do events[i] = event end
    return events
end

function protocol.hud_control(command)
    if #hud_events >= 256 then return end
    hud_seq = hud_seq + 1
    hud_events[#hud_events + 1] = {seq = hud_seq, type = 'hud.control', command = command}
end

function protocol.hud_push(params)
    local ok, payload = pcall(json.encode, params)
    assert(ok and #payload <= 63 * 1024, 'invalid or oversized HUD payload')
    hud = params
    return {accepted = true}
end

function protocol.hud_payload()
    return hud
end

function protocol.clear_preview()
    if hud then hud.actionPreview = nil end
end

local function screenshot(params, complete)
    local name = params.path or 'screenshot.png'
    assert(type(name) == 'string', 'expected a PNG path')
    local root = love.filesystem.getSaveDirectory() .. '/'
    if name:sub(1, #root) == root then name = name:sub(#root + 1) end
    assert(#name <= 160 and name:match('^[%w_./-]+%.png$') and
        name:sub(1, 1) ~= '/' and not name:find('//', 1, true), 'invalid screenshot path')
    for segment in name:gmatch('[^/]+') do
        assert(segment:match('^[%w_-]'), 'invalid screenshot path segment')
    end
    local parent = name:match('^(.+)/[^/]+$')
    love.graphics.captureScreenshot(function(image)
        local ok, err = pcall(function()
            -- PHYSFS may follow links when writing even if its link-aware lookups are disabled.
            local links = love.filesystem.areSymlinksEnabled()
            love.filesystem.setSymlinksEnabled(true)
            local prefix, safe = '', true
            for segment in name:gmatch('[^/]+') do
                prefix = prefix .. segment
                local info = love.filesystem.getInfo(prefix)
                local expected = prefix == name and 'file' or 'directory'
                if info and info.type ~= expected then safe = false; break end
                prefix = prefix .. '/'
            end
            love.filesystem.setSymlinksEnabled(links)
            assert(safe, 'screenshot path contains a symlink or incompatible file type')
            if parent then
                assert(love.filesystem.createDirectory(parent), 'cannot create screenshot directory')
            end
            image:encode('png', name)
            assert(love.filesystem.getInfo(name, 'file'), 'screenshot was not saved')
        end)
        if ok then
            complete({path = root .. name})
        else
            complete(nil, err)
        end
    end)
end

protocol.screenshot = screenshot

function protocol.open(ready_file, ready, handlers)
    methods = handlers
    ready.capabilities = json.array({})
    for method in pairs(methods) do ready.capabilities[#ready.capabilities + 1] = method end
    table.sort(ready.capabilities)
    server = assert(socket.tcp())
    assert(server:settimeout(0))
    assert(server:bind('127.0.0.1', 0))
    assert(server:listen(16))
    local _, port = server:getsockname()
    ready.port = assert(tonumber(port))
    ready.socketVersion = socket._VERSION

    local temporary = ready_file .. '.tmp'
    local file = assert(io.open(temporary, 'wb'))
    assert(file:write(json.encode(ready), '\n'))
    assert(file:close())
    assert(os.rename(temporary, ready_file))
end

local function respond(client, line)
    local valid, request = pcall(json.decode, line)
    local response = {id = json.null}
    if valid and json.is_object(request) then
        local id = request.id
        if type(id) == 'string' or type(id) == 'number' then response.id = id end
        local method = request.method
        local params = request.params
        if type(method) ~= 'string' or (params ~= nil and not json.is_object(params)) then
            response.error = {message = 'expected method and optional params object'}
        elseif not methods[method] then
            response.error = {message = 'unknown method'}
        else
            if method == 'screenshot' then
                client.deferred = true
                local ok, err = pcall(methods[method], params or {}, function(result, failure)
                    response.result = result
                    if failure then response.error = {message = tostring(failure)} end
                    client.output = client.output .. json.encode(response) .. '\n'
                    client.deferred = false
                end)
                if ok then return end
                client.deferred = false
                response.error = {message = tostring(err)}
                client.output = client.output .. json.encode(response) .. '\n'
                return
            end
            local ok, result = pcall(methods[method], params or {})
            if ok then
                response.result = result
                if method == 'quit' then
                    quit_client = client
                    quit_deadline = love.timer.getTime() + 2
                end
            else
                response.error = {message = tostring(result)}
            end
        end
    else
        response.error = {message = 'invalid JSON request'}
    end
    local ok, frame = pcall(json.encode, response)
    if not ok or #frame >= queue_limit then
        frame = json.encode({id = response.id, error = {message = 'response could not be encoded'}})
    end
    client.output = client.output .. frame .. '\n'
end

local function poll(client)
    if #client.output > 0 then
        local last, err, partial = client.socket:send(client.output)
        client.output = client.output:sub((last or partial or 0) + 1)
        if err and err ~= 'timeout' then return false end
    end
    if quit_client or client.deferred then return true end
    if #client.output >= queue_limit then return true end

    if not client.eof and #client.input <= frame_limit then
        local data, err, partial = client.socket:receive(8192)
        client.input = client.input .. (data or partial or '')
        if err and err ~= 'timeout' then client.eof = true end
    end
    for _ = 1, 32 do
        local finish = client.input:find('\n', 1, true)
        if not finish then
            if #client.input > frame_limit then return false end
            return not client.eof or #client.output > 0
        end
        if finish > frame_limit + 1 then return false end
        respond(client, client.input:sub(1, finish - 1))
        client.input = client.input:sub(finish + 1)
        if quit_client or client.deferred or #client.output >= queue_limit then break end
    end
    return true
end

function protocol.update()
    if not server then return end
    if not quit_client and #clients < 16 then
        local conn = server:accept()
        if conn then
            assert(conn:settimeout(0))
            clients[#clients + 1] = {socket = conn, input = '', output = ''}
        end
    end
    for i = #clients, 1, -1 do
        local client = clients[i]
        if not poll(client) then
            client.socket:close()
            table.remove(clients, i)
            if client == quit_client then client.output = '' end
        end
    end
    if quit_client and (#quit_client.output == 0 or love.timer.getTime() >= quit_deadline) then
        love.event.quit()
    end
end

function protocol.close()
    for _, client in ipairs(clients) do client.socket:close() end
    if server then server:close() end
    clients, server, quit_client = {}, nil, nil
    hud, hud_events, hud_seq = nil, {}, 0
end

return protocol
