-- Separate instrumented module soak; not the live daemon or an audio test.
SPEEDMAP_LIB = true
local M = dofile('/emu/speedmapd.lua')
local trace = {}
for line in io.lines('/emu/trace.csv') do
    local a,b,c=line:match('([^,]+),([^,]+),([^,]+)')
    trace[#trace+1]={tonumber(a),tonumber(b),tonumber(c)}
end
local function read(p)
    local f=assert(io.open(p)); local s=f:read('*a'); f:close(); return s
end
local function count(t) local n=0; for _ in pairs(t or {}) do n=n+1 end; return n end
local function emit(kind,obj) io.write('CMUEMU_'..kind..' '..M.json(obj)..'\n'); io.flush() end
local db=assert(M.open('/emu/speedmap.bin'))
local st=M.new(db)
local gs,rs={},{}
local cfg=M.cfg_read('/tmp/emu/cfg')
local misses,calls,maxcache,roads,cameras,clips,peakheap=0,0,0,0,0,0,0
local cell=M.cell
M.cell=function(db,key,only)
    calls=calls+1
    if not db.cache[key] then misses=misses+1 end
    return cell(db,key,only)
end
local seconds=assert(tonumber(read('/emu/module-seconds')))
local function sample(t,kind)
    local s=read('/proc/self/status')
    emit(kind or 'MODULE_SAMPLE',{seconds=t,lua_heap_kib=collectgarbage('count'),peak_lua_heap_kib=peakheap,
        rss_kib=tonumber(s:match('VmRSS:%s*(%d+)')),hwm_kib=tonumber(s:match('VmHWM:%s*(%d+)')),
        cache_tiles=count(db.cache),cache_order=#db.order,max_cache_tiles=maxcache,
        tile_calls=calls,cache_misses=misses,road_fixes=roads,camera_fixes=cameras,alert_clips=clips,
        voice_seen=count(st.voice and st.voice.seen),voice_said=count(st.voice and st.voice.said)})
end
emit('MODULE_BEGIN',{seconds=seconds,scope='module step/refine/gps_fix/json; automatic Lua GC during loop; no native I/O or audio workload'})
for t=0,seconds do
    local row=trace[t%#trace+1]
    local fix={t=t,time=1792280000+t,lat=row[1],lon=row[2],ghdg=row[3],gvel=60}
    -- This case uses a five-second unavailable fix, unlike the live timestamp freeze.
    if t%600>=595 then fix=nil end
    local out=M.step(st,M.refine(rs,M.gps_fix(gs,fix)),cfg)
    local json=M.json(out)
    if out.road then roads=roads+1 end
    if out.cam then cameras=cameras+1 end
    if out.say and out.say.clip then clips=clips+1 end
    maxcache=math.max(maxcache,count(db.cache))
    peakheap=math.max(peakheap,collectgarbage('count'))
    if t%1800==0 or t==seconds then sample(t) end
end
-- Only after the loop: distinguish live allocation from collectible garbage.
collectgarbage('collect')
sample(seconds,'MODULE_AFTER_GC')
db.f:close()
emit('MODULE_RESULT',{complete=true,seconds=seconds,max_cache_tiles=maxcache,
    road_fixes=roads,camera_fixes=cameras,alert_clips=clips,cache_misses=misses})
