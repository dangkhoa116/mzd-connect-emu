-- SPDX-License-Identifier: MIT
-- Fixed, bounded D-Bus probe. OpenByName takes an ALSA PCM name.
io.stdout:setvbuf('no')
local allowed={BTHF=true,BTHFALERT=true,NAVIVR=true,SYSVR=true,
    telephonyPrompt=true,telephonyPromptBt=true,vrGeneric=true,informationNavi=true,alertGeneric=true}
local device=assert(arg[1],'Device required')
assert(allowed[device],'Unsupported device')
local path=arg[2] or 'fixture'
if path=='fixture' then
    path='/tmp/lab-audioplayer-22050.wav'
    local function le(v,n)
        local s={};for i=1,n do s[i]=string.char(v%256);v=math.floor(v/256) end
        return table.concat(s)
    end
    local samples={}
    for i=0,27561 do
        local v=i<22050 and math.floor(12000*math.sin(2*math.pi*660*i/22050)) or 0
        samples[#samples+1]=le(v<0 and v+65536 or v,2)
    end
    local data=table.concat(samples)
    local f=assert(io.open(path,'wb'))
    f:write('RIFF',le(#data+36,4),'WAVEfmt ',le(16,4),le(1,2),le(1,2),le(22050,4),
        le(44100,4),le(2,2),le(16,2),'data',le(#data,4),data);f:close()
else
    assert(#path<=200 and not path:find('..',1,true) and
        (path:match('^/jci/bthf/prompts/[%w_/-]+%.wav$') or
         path:match('^/jci/bteca/prompts/[%w_/-]+%.wav$')),'Use an original prompt WAV or fixture')
    local f=assert(io.open(path,'rb'));assert(f:seek('end')<=2000000,'WAV too large');f:close()
end
local function call(method,args)
    local cmd='/usr/bin/dbus-send --print-reply --type=method_call --reply-timeout=10000 '..
        '--address=unix:path=/tmp/dbus_service_socket --dest=com.jci.audioPlayer '..
        '/com/jci/audioPlayer com.jci.audioPlayer.'..method..' '..args..' 2>&1'
    local p=assert(io.popen(cmd,'r'));local reply=p:read('*a');p:close()
    print('AUDIOPLAYER_'..method..' '..reply:gsub('\n',' '))
    local values={};for v in reply:gmatch('int32%s+([%-]?%d+)') do values[#values+1]=tonumber(v) end
    return values
end
print('AUDIOPLAYER_PROBE device='..device..' file='..path..' virtual_hda=true')
os.execute('busybox readlink /etc/asound.conf; busybox readlink /data/asound.conf; busybox md5sum /tmp/mazda-asound-stock.conf /tmp/audio-adapter.conf')
local opened=call('OpenByName','string:'..device)
if not (#opened==2 and opened[2]==0 and opened[1]>=0) then
    print('AUDIOPLAYER_OPEN_FAILED');return
end
local id=opened[1]
local played
local ok,err=pcall(function() played=call('PlaySync','int32:'..id..' string:'..path..' int32:0') end)
local closed=call('Close','int32:'..id)
print('AUDIOPLAYER_RESULT client_id='..id..' open_result='..opened[2]..
    ' play_result='..tostring(played and played[1])..' close_result='..tostring(closed[1]))
os.execute("busybox tail -n 16 /tmp/lab-audioplayer-trace.log 2>/dev/null")
os.execute("busybox grep -E 'Unknown PCM|AP:Open device|AP:PCM|cannot open|Invalid argument' /tmp/sm.log | busybox tail -n 16")
if not played or not played[1] then
    os.execute("busybox tail -n 40 /tmp/sm.log; busybox grep -E 'audioplayer|AudioPlayer|assert|Assertion|SIGSEGV|signal 11' /tmp/sm-syslog.log | busybox tail -n 30; busybox dmesg | busybox tail -n 12")
end
for _,control in ipairs({'driversideMute','telephonyMuxPromptBtIn','telephonyMuxPromptIn','vrMuxGenericIn','informationMuxNaviIn','alertGenericIn'}) do
    os.execute('/usr/bin/amixer -c 0 cget name='..control..' 2>/dev/null')
end
assert(ok,err)
