-- SPDX-License-Identifier: MIT
-- Lab only: anonymous Lua allocations in an isolated VM, not a production tool.
local function read(path)
    local f=assert(io.open(path));local s=f:read('*a');f:close();return s
end
local function gauge()
    local s=read('/proc/meminfo')
    local total=assert(tonumber(s:match('MemTotal:%s*(%d+)')))
    local free=assert(tonumber(s:match('MemFree:%s*(%d+)')))
    local cached=assert(tonumber(s:match('\nCached:%s*(%d+)')))
    return 100-math.floor(100*(free+cached)/total)
end
os.execute('sleep 35')
local blocks={}
for i=1,110 do
    if gauge()>90 then break end
    blocks[#blocks+1]=string.rep(string.char(32+i),8*1024*1024)
    collectgarbage('collect')
end
local f=assert(io.open('/tmp/traffic/pressure-result.json','w'))
f:write(string.format('{"allocated_mib":%d,"gauge_without_cache":%d}\n',#blocks*8,gauge()));f:close()
os.execute('sleep 18')
blocks=nil;collectgarbage('collect')
