local json = {null = {}}
local array = {}

function json.array(values)
    return setmetatable(values, array)
end

local escapes = {['"'] = '\\"', ['\\'] = '\\\\', ['\b'] = '\\b',
    ['\f'] = '\\f', ['\n'] = '\\n', ['\r'] = '\\r', ['\t'] = '\\t'}

local function encode(value)
    local kind = type(value)
    if value == nil or value == json.null then return 'null' end
    if kind == 'boolean' then return tostring(value) end
    if kind == 'number' then
        assert(value > -math.huge and value < math.huge, 'non-finite number')
        return tostring(value)
    end
    if kind == 'string' then
        return '"' .. value:gsub('[%z\1-\31\\"]', function(c)
            return escapes[c] or string.format('\\u%04x', c:byte())
        end) .. '"'
    end
    assert(kind == 'table', 'unsupported JSON type')
    local items = {}
    if getmetatable(value) == array then
        for i, item in ipairs(value) do items[i] = encode(item) end
        return '[' .. table.concat(items, ',') .. ']'
    end
    for key, item in pairs(value) do
        assert(type(key) == 'string', 'invalid JSON key')
        items[#items + 1] = encode(key) .. ':' .. encode(item)
    end
    return '{' .. table.concat(items, ',') .. '}'
end
json.encode = encode

local unescape = {}
for key, value in pairs(escapes) do unescape[value:sub(2)] = key end
unescape['/'] = '/'
local utf8 = require('utf8')

function json.decode(source)
    local pos = 1
    local function whitespace()
        pos = source:match('^[ \t\n\r]*()', pos)
    end

    local function codepoint()
        local hex = source:match('^(%x%x%x%x)', pos)
        assert(hex, 'invalid Unicode escape')
        pos = pos + 4
        return tonumber(hex, 16)
    end

    local function str()
        pos = pos + 1
        local parts = {}
        while true do
            local chunk = source:match('^[^%z\1-\31\\"]*', pos)
            parts[#parts + 1] = chunk
            pos = pos + #chunk
            local c = source:sub(pos, pos)
            pos = pos + 1
            if c == '"' then
                local value = table.concat(parts)
                assert(utf8.len(value), 'invalid UTF-8')
                return value
            end
            assert(c == '\\', 'invalid string')
            local esc = source:sub(pos, pos)
            pos = pos + 1
            if esc == 'u' then
                local cp = codepoint()
                if cp >= 0xd800 and cp <= 0xdbff then
                    assert(source:sub(pos, pos + 1) == '\\u', 'missing low surrogate')
                    pos = pos + 2
                    local low = codepoint()
                    assert(low >= 0xdc00 and low <= 0xdfff, 'invalid low surrogate')
                    cp = 0x10000 + (cp - 0xd800) * 1024 + low - 0xdc00
                end
                assert(cp < 0xd800 or cp > 0xdfff, 'invalid surrogate')
                parts[#parts + 1] = utf8.char(cp)
            else
                parts[#parts + 1] = assert(unescape[esc], 'invalid string escape')
            end
        end
    end

    local literals = {['true'] = true, ['false'] = false, ['null'] = json.null}
    local function parse(depth)
        assert(depth <= 32, 'JSON nesting limit')
        whitespace()
        local first = source:sub(pos, pos)
        if first == '"' then return str() end
        if first == '{' or first == '[' then
            local object = first == '{'
            local close = object and '}' or ']'
            local result = object and {} or json.array({})
            pos = pos + 1
            whitespace()
            if source:sub(pos, pos) ~= close then
                while true do
                    if object then
                        assert(source:sub(pos, pos) == '"', 'expected object key')
                        local key = str()
                        whitespace()
                        assert(source:sub(pos, pos) == ':', 'expected colon')
                        pos = pos + 1
                        result[key] = parse(depth + 1)
                    else
                        result[#result + 1] = parse(depth + 1)
                    end
                    whitespace()
                    if source:sub(pos, pos) == close then break end
                    assert(source:sub(pos, pos) == ',', 'expected comma')
                    pos = pos + 1
                    whitespace()
                end
            end
            pos = pos + 1
            return result
        end
        for token, value in pairs(literals) do
            if source:sub(pos, pos + #token - 1) == token then
                pos = pos + #token
                return value
            end
        end
        local start = pos
        local integer = source:match('^-?0', pos) or source:match('^-?[1-9]%d*', pos)
        assert(integer, 'expected JSON value')
        pos = pos + #integer
        if source:sub(pos, pos) == '.' then
            pos = assert(source:match('^%.%d+()', pos), 'invalid fraction')
        end
        if source:sub(pos, pos):match('[eE]') then
            pos = assert(source:match('^[eE][+-]?%d+()', pos), 'invalid exponent')
        end
        local number = tonumber(source:sub(start, pos - 1))
        assert(number and number > -math.huge and number < math.huge, 'invalid number')
        return number
    end

    local result = parse(0)
    whitespace()
    assert(pos > #source, 'trailing JSON data')
    return result
end

function json.is_object(value)
    return type(value) == 'table' and value ~= json.null and getmetatable(value) ~= array
end

return json
