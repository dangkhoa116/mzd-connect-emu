-- Original ARM Lua / kernel diagnostic. Production daemon and CGI stay untouched.
local function read(p)
    local f = io.open(p, 'r'); if not f then return '' end
    local s = f:read('*a'); f:close(); return s
end
local function run(c)
    local p = assert(io.popen(c)); local s = p:read('*a'); p:close(); return s
end
local function uptime() return assert(tonumber(read('/proc/uptime'):match('^[%d.]+'))) end
local function sleep(s) if s > 0 then os.execute('usleep ' .. math.floor(s * 1000000)) end end
local function write(p, s)
    local f = assert(io.open(p .. '.tmp', 'w')); f:write(s); f:close()
    assert(os.rename(p .. '.tmp', p))
end
local function size(p)
    local f = io.open(p); if not f then return 0 end
    local n = f:seek('end'); f:close(); return n
end
if arg[1] == 'feed' then
    local trace = {}
    for line in io.lines('/emu/trace.csv') do
        local a,b,c = line:match('([^,]+),([^,]+),([^,]+)')
        trace[#trace+1] = {tonumber(a),tonumber(b),tonumber(c)}
    end
    local start = uptime()
    while true do
        local t = math.floor(uptime() - start)
        local row = trace[t % #trace + 1]
        -- Repeat the last timestamp for a five-second receiver freeze every ten minutes.
        if t % 600 < 595 then
            write('/tmp/emu/gps', string.format('int32 1 uint64 %d double %.8f double %.8f double %.3f double 60 double 1',
                1792280000+t, row[1], row[2], row[3]))
        end
        sleep(start+t+1-uptime())
    end
end
SPEEDMAP_LIB = true
local M = dofile('/emu/speedmapd.lua')
local function emit(kind, obj)
    io.write('CMUEMU_' .. kind .. ' ' .. M.json(obj) .. '\n'); io.flush()
end
local pid = assert(tonumber(read('/tmp/emu/daemon.pid')))
local duration = assert(tonumber(read('/emu/seconds')))
local start, nextsample, requests, failures = uptime(), 0, 0, 0
local seen, roads, cameras, signs, seqs, stalls, lastseq = {}, 0, 0, 0, 0, 0, nil
local maxgap, lastchange, peakfd, peakrss, maxprocs, maxzombies = 0, start, 0, 0, 0, 0
local function sample(elapsed)
    local status = read('/proc/' .. pid .. '/status')
    local fd = tonumber(run('ls /proc/' .. pid .. '/fd 2>/dev/null | wc -l')) or -1
    local rss = tonumber(status:match('VmRSS:%s*(%d+)')) or 0
    local mem = read('/proc/meminfo')
    local ps = run('ps')
    local procs, zombies = 0, 0
    for line in ps:gmatch('[^\n]+') do
        if line:match('^%s*%d+') then
            procs = procs+1
            if line:match('%sZ[%s<]') then zombies=zombies+1 end
        end
    end
    local files = {}
    for _,p in ipairs({'drive.log','drive.log.1','data.json','data.js','beep.js'}) do files[p]=size('/tmp/speedmap/' .. p) end
    for _,p in ipairs({'health.log','health.log.1','daemon.log','http.log','feed.log','gps'}) do files[p]=size('/tmp/emu/' .. p) end
    peakfd, peakrss = math.max(peakfd,fd), math.max(peakrss,rss)
    maxprocs, maxzombies = math.max(maxprocs,procs), math.max(maxzombies,zombies)
    emit('DAEMON_SAMPLE', {seconds=elapsed,rss_kib=rss,hwm_kib=tonumber(status:match('VmHWM:%s*(%d+)')),
        fd=fd,threads=tonumber(status:match('Threads:%s*(%d+)')),processes=procs,zombies=zombies,
        memtotal_kib=tonumber(mem:match('MemTotal:%s*(%d+)')),memfree_kib=tonumber(mem:match('MemFree:%s*(%d+)')),
        cached_kib=tonumber(mem:match('Cached:%s*(%d+)')),buffers_kib=tonumber(mem:match('Buffers:%s*(%d+)')),
        shmem_kib=tonumber(mem:match('Shmem:%s*(%d+)')),files=files,requests=requests,http_failures=failures,
        sequence=lastseq,distinct_limits=seen,road_samples=roads,camera_samples=cameras,sign_samples=signs})
    return rss > 0
end
sleep(2)
emit('DAEMON_BEGIN', {lua=_VERSION,seconds=duration,pid=pid,scope='ARM original-kernel live main + CGI; synthetic GPS; no native MMUI/audio'})
local alive = true
while uptime()-start < duration do
    local now = uptime()
    -- A real HTTP request forks the unchanged original Lua CGI via firmware tcpsvd.
    local data = run('wget -q -T 5 -O - http://127.0.0.1:8767/data.js 2>/dev/null')
    requests = requests+1
    local seq = tonumber(data:match('"seq":%s*(%d+)'))
    if not seq or not data:match('^SPEEDMAP_FEED%(') then failures=failures+1 end
    if seq and seq ~= lastseq then
        maxgap = math.max(maxgap,now-lastchange); lastchange=now; seqs=seqs+1
        lastseq=seq
        if data:match('"road":') then
            roads=roads+1
            local road = data:match('"road":%s*(%b{})')
            local limit = road and road:match('"limit":%s*(%d+)')
            if limit then seen[limit]=true end
        end
        if data:match('"cam":') then cameras=cameras+1 end
        if data:match('"sign":') then signs=signs+1 end
    else stalls=stalls+1 end
    if now-start >= nextsample then
        alive = sample(now-start)
        nextsample = now-start+15
        if not alive then break end
    end
    sleep(now+1-uptime())
end
alive = sample(uptime()-start) and alive
emit('DAEMON_RESULT', {seconds=uptime()-start,alive=alive,requests=requests,http_failures=failures,
    distinct_sequences=seqs,last_sequence=lastseq,repeated_polls=stalls,max_sequence_gap_seconds=maxgap,
    road_samples=roads,camera_samples=cameras,sign_samples=signs,distinct_limits=seen,
    peak_rss_kib=peakrss,peak_fd=peakfd,max_processes=maxprocs,max_zombies=maxzombies})
