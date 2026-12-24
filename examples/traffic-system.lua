-- SPDX-License-Identifier: MIT
-- Diagnostic boundaries: synthetic QL13 GPS, original live daemon and native GUI.
local root = '/emu/traffic/'
local function read(path)
    local f = io.open(path, 'r'); if not f then return '' end
    local s = f:read('*a'); f:close(); return s
end
local function write(path, text)
    local f = assert(io.open(path .. '.tmp', 'w')); f:write(text); f:close()
    assert(os.rename(path .. '.tmp', path))
end
local function append(path, text)
    local f = assert(io.open(path, 'a')); f:write(text, '\n'); f:close()
end
local function uptime() return assert(tonumber(read('/proc/uptime'):match('^[%d.]+'))) end
local function command(text)
    local p = assert(io.popen(text)); local s = p:read('*a'); p:close(); return s
end
local function sleep(seconds) if seconds > 0 then os.execute('usleep ' .. math.floor(seconds * 1000000)) end end
local function size(path)
    local f = io.open(path); if not f then return 0 end
    local n = f:seek('end'); f:close(); return n
end
if arg[1] == 'http' then
    local request = io.read('*l') or ''
    local length = 0
    for _ = 1, 64 do
        local line = io.read('*l')
        if not line or line == '' or line == '\r' then break end
        length = tonumber(line:lower():match('^content%-length:%s*(%d+)')) or length
    end
    local ok = request:match('^POST /telemetry HTTP/') and length > 0 and length <= 16384
    if ok then
        local body = io.read(length)
        ok = body and #body == length and not body:find('[\r\n]')
        if ok then
            append('/tmp/traffic/telemetry.jsonl', body)
            append('/dev/console', 'CMUEMU_TRAFFIC_UI ' .. body)
        end
    end
    io.write('HTTP/1.0 ', ok and '200 OK' or '400 Bad Request', '\r\nAccess-Control-Allow-Origin: *\r\nContent-Length: 0\r\n\r\n')
    io.flush(); return
end
if arg[1] == 'feed' then
    local trace = {}
    for line in io.lines(root .. 'trace.csv') do
        local a,b,c = line:match('([^,]+),([^,]+),([^,]+)')
        trace[#trace + 1] = {tonumber(a), tonumber(b), tonumber(c)}
    end
    local start = uptime()
    while true do
        local t = math.floor(uptime() - start)
        local row = trace[(240 + t) % #trace + 1]
        -- Controlled speed steps exercise overspeed; geometry advances at 60 km/h.
        local kmh = t % 180 >= 45 and t % 180 < 105 and 85 or 60
        write('/tmp/traffic/gps', string.format('int32 1 uint64 %d double %.8f double %.8f double %.3f double %d double 1',
            1792280000 + t, row[1], row[2], row[3], kmh))
        sleep(start + t + 1 - uptime())
    end
end
SPEEDMAP_LIB = true
local M = dofile(root .. 'speedmapd.lua')
local function process(pid)
    if not pid then return nil end
    local status = read('/proc/' .. pid .. '/status')
    if status == '' then return {pid = pid, alive = false} end
    local maps = read('/proc/' .. pid .. '/smaps_rollup')
    return {pid = pid, alive = true, name = status:match('Name:%s*([^\n]+)'),
        rss_kib = tonumber(status:match('VmRSS:%s*(%d+)')), hwm_kib = tonumber(status:match('VmHWM:%s*(%d+)')),
        threads = tonumber(status:match('Threads:%s*(%d+)')), pss_kib = tonumber(maps:match('\nPss:%s*(%d+)')),
        fd = tonumber(command('ls /proc/' .. pid .. '/fd 2>/dev/null | wc -l'))}
end
local function sample()
    local mem = read('/proc/meminfo')
    local pid = tonumber(read('/tmp/traffic/opera.pid'))
    local daemon = tonumber(read('/tmp/traffic/daemon.pid'))
    local services = {}
    for value in command('busybox pidof sm_svclauncher'):gmatch('%d+') do
        local p = process(tonumber(value)); if p then services[#services + 1] = p end
    end
    local data = read('/tmp/speedmap/data.json')
    local ps = command('ps'); local count, zombies = 0, 0
    for line in ps:gmatch('[^\n]+') do
        if line:match('^%s*%d+') then
            count = count + 1
            if line:match('%sZ[%s<]') then zombies = zombies + 1 end
        end
    end
    local files = {}
    for _, name in ipairs({'data.json', 'data.js', 'beep.js', 'drive.log', 'drive.log.1', 'health.log', 'hmi.log'}) do
        files[name] = size('/tmp/speedmap/' .. name)
    end
    local row = {uptime = uptime(), opera = process(pid), daemon = process(daemon), services = services,
        sequence = tonumber(data:match('"seq":%s*(%d+)')), processes = count, zombies = zombies,
        available_kib = tonumber(mem:match('MemAvailable:%s*(%d+)')), free_kib = tonumber(mem:match('MemFree:%s*(%d+)')),
        cached_kib = tonumber(mem:match('Cached:%s*(%d+)')), shmem_kib = tonumber(mem:match('Shmem:%s*(%d+)')), files = files}
    local text = M.json(row)
    append('/tmp/traffic/samples.jsonl', text)
    append('/dev/console', 'CMUEMU_TRAFFIC_PROGRESS ' .. text)
end
if arg[1] == 'sample' then sample(); return end
assert(arg[1] == 'monitor' and tonumber(arg[2]))
write('/tmp/traffic/opera.pid', arg[2])
while true do sample(); sleep(10) end
