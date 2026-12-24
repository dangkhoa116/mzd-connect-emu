-- SPDX-License-Identifier: MIT
-- Fixed clients of the original AudioManager; no replacement focus policy.
local buslib=require('ldbus')
local Service=require('ldbus.service')
local Proxy=require('ldbus.proxy').Proxy
local json=require('cjson.safe')
local ev=require('ev')
io.stdout:setvbuf('no')
assert(arg[1]==nil or arg[1]=='--pcm' or arg[1]=='--stock-pcm' or arg[1]=='--beep-pcm' or arg[1]=='--audioplayer-pcm','Unsupported probe mode')
local beep=arg[1]=='--beep-pcm'
local audioplayer=arg[1]=='--audioplayer-pcm'
if audioplayer then
    assert(({telephonyPromptBt=true,telephonyPrompt=true,vrGeneric=true,informationNavi=true,alertGeneric=true,
             BTHF=true,BTHFALERT=true,NAVIVR=true,SYSVR=true})[arg[2]],'Unsupported PCM')
    assert(arg[3]=='fixture','Media comparison uses the owned 22050 Hz fixture')
end
local stock=arg[1]=='--stock-pcm' or beep or audioplayer
local pcm=arg[1]=='--pcm' or stock
local tones,players,routes,focus={},{},{},{}
local function le(value,n)
    local out={};for i=1,n do out[i]=string.char(value%256);value=math.floor(value/256) end
    return table.concat(out)
end
local function make_tone(index,frequency)
    local samples={}
    for n=0,2204 do
        local v=math.floor(5000*math.sin(2*math.pi*frequency*n/22050))
        samples[#samples+1]=le(v<0 and v+65536 or v,2)
    end
    local data=table.concat(samples):rep(beep and 400 or 100)
    local path='/tmp/cmu-lab-tone-'..index..'.wav'
    local file=assert(io.open(path,'wb'))
    file:write('RIFF',le(#data+36,4),'WAVEfmt ',le(16,4),le(1,2),le(1,2),le(22050,4),
               le(44100,4),le(2,2),le(16,2),'data',le(#data,4),data);file:close()
    return path
end
local function stop_tone(id)
    local player=players[id];if not player then return end
    local file=io.open('/proc/'..player.pid..'/cmdline','rb')
    if file then
        local command=file:read('*a');file:close()
        if command:find('/usr/bin/aplay',1,true) and command:find(player.path,1,true) then
            os.execute('kill -TERM '..player.pid)
        end
    end
    players[id]=nil;print('AUDIO_TONE_STOP session='..id)
end
local function start_tone(id)
    if not pcm or not tones[id] or players[id] then return end
    local path=tones[id]
    local pipe=assert(io.popen('/usr/bin/aplay -q -D '..routes[id]..' '..path..' >'..path..'.log 2>&1 & echo $!','r'))
    local pid=tonumber(pipe:read('*l'));pipe:close()
    assert(pid and pid>1 and pid==math.floor(pid),'Invalid owned player PID')
    players[id]={pid=pid,path=path};print('AUDIO_TONE_START session='..id)
end
local timeout=ev.Timer.new(function() io.stderr:write('FOCUS_PROBE_TIMEOUT\n');os.exit(124) end,beep and 100 or 20,0)
timeout:start(buslib.getLoop())
local function pause()
    local co=coroutine.running()
    local timer
    timer=ev.Timer.new(function(loop) timer:stop(loop);local ok,err=coroutine.resume(co);if not ok then io.stderr:write(tostring(err)..'\n');os.exit(1) end end,0.8,0)
    timer:start(buslib.getLoop());coroutine.yield()
end
local completed=false
buslib.loop(function()
    local bus=assert(buslib.openBus('unix:path=/tmp/dbus_service_socket',true))
    assert(Service.registerBusName(bus,'com.cmuemu.AudioProbe'))
    local manager
    local callback=Service.Service('/com/cmuemu/AudioProbe',true)
    callback:addMethod('onAudioFocusChange',function(ctx,args)
        print('AUDIO_FOCUS_CALLBACK '..assert(json.encode({sessionId=args.sessionId,newFocus=args.newFocus})))
        focus[args.sessionId]=args.newFocus
        callback:reply(ctx,{})
        if args.newFocus=='gained' then start_tone(args.sessionId) else stop_tone(args.sessionId) end
        -- Explicit synthetic app activity, independent from PCM proof.
        manager:request('audioActive',{sessionId=args.sessionId,playing=args.newFocus=='gained'})
    end)
    assert(callback:attach(bus))
    manager=Proxy('com.xsembedded.service.AudioManagement','/com/xse/service/AudioManagement/AudioApplication')
    assert(manager:bind(bus))
    local sessions={}
    local function request(method,args)
        local reply,err=manager:request(method,args)
        print('AUDIO_FOCUS_REPLY '..method..' '..(json.encode(reply) or 'null'))
        if not reply then print('AUDIO_FOCUS_ERROR '..tostring(err and err.errMsg));return nil end
        if type(reply)=='table' and reply.errCode and reply.errCode~=0 then return nil end
        return reply
    end
    local status=request('enableStatus',{})
    local enabled=status and status.enable
    if enabled==false then request('enable',{enable=true}) end
    local specs=audioplayer and {{'USB','Media','permanent'}}
        or beep and {{'USB','Media','permanent'},{'BTHF','Telephony','transient'}}
        or stock and {{'USB','Media','permanent'},{'Navi','InfoMix','transient'},{'BTHF','Telephony','transient'}}
        or {{'CMULabMedia','Media','permanent'},{'CMULabAlert','InfoMix','transient'},{'CMULabCall','Telephony','transient'}}
    local function beep_count()
        local f=assert(io.open('/tmp/vip.log','r'));local text=f:read('*a');f:close()
        local _,n=text:gsub('ORIGINAL_MCU_BEEP ','');return n
    end
    local function snapshot(phase)
        if stock then print('AUDIO_MIXER_PHASE '..phase);assert(os.execute('/tmp/lab-audio-mixer status')==0) end
        if beep and phase~='released_USB' then
            local before=beep_count()
            local uptime=assert(io.open('/proc/uptime','r'));local ms=math.floor(assert(tonumber(uptime:read('*n')))*1000);uptime:close()
            print('NATIVE_BEEP_PHASE phase='..phase..' ms='..ms)
            local command='/usr/bin/dbus-send --address=unix:path=/tmp/dbus_hmi_socket --print-reply --reply-timeout=3000 --type=method_call --dest=com.jci.audiosettings /com/jci/audiosettings com.jci.audiosettings.BLM_BeepPlay_Async int32:1'
            local pipe=assert(io.popen(command,'r'));local reply=pipe:read('*a');pipe:close()
            assert(reply:find('int32',1,true),'Original beep service did not reply')
            print('NATIVE_BEEP_REPLY '..reply:gsub('\n',' '))
            -- First request populates the original asynchronous settings cache.
            -- Later requests must not race that pending operation on TCG.
            for attempt=1,20 do pause();if beep_count()>before then break end end
            print('NATIVE_BEEP_COMMANDS phase='..phase..' before='..before..' after='..beep_count())
        end
    end
    local function wait_gained(id)
        if stock then
            for attempt=1,(beep and 20 or 6) do if focus[id]=='gained' then return end;pause() end
            error('Original focus was not gained')
        end
    end
    snapshot('before')
    for index,spec in ipairs(specs) do
        local reply=request('openSession',{busName='com.cmuemu.AudioProbe',objectPath='/com/cmuemu/AudioProbe',destination='Cabin'})
        if not reply or not reply.sessionId then break end
        local id=reply.sessionId;sessions[#sessions+1]=id
        if pcm then
            tones[id]=make_tone(index,beep and index==2 and 1760 or ({440,880,1760})[index])
            routes[id]=stock and index==1 and 'cmu_lab_media' or 'cmu_lab_mix'
        end
        if not request('registerAudioStream',{sessionId=id,streamName=spec[1],streamType=spec[2],focusType=spec[3]}) then break end
        request('requestAudioFocus',{sessionId=id,requestType='request'})
        wait_gained(id)
        pause()
        snapshot('gained_'..spec[1])
        if audioplayer then
            print('AUDIOPLAYER_MEDIA_BEGIN device='..arg[2])
            assert(os.execute('/usr/bin/lua /tmp/lab-audioplayer-probe.lua '..arg[2]..' fixture')==0)
            snapshot('audioplayer_complete');pause()
            print('AUDIOPLAYER_MEDIA_END')
        end
        if stock and not beep and index==2 then
            request('abandonAudioFocus',{sessionId=id,reason='Lab alert recovery control'})
            pause();snapshot('alert_released')
            request('requestAudioFocus',{sessionId=id,requestType='request'})
            wait_gained(id);pause();snapshot('alert_repeated')
        end
    end
    for i=#sessions,1,-1 do
        request('abandonAudioFocus',{sessionId=sessions[i],reason='Lab completed'})
        pause();request('closeSession',{sessionId=sessions[i]})
        stop_tone(sessions[i])
        if beep and i==2 then wait_gained(sessions[1]) end
        snapshot('released_'..specs[i][1])
    end
    if enabled==false then request('enable',{enable=false}) end
    callback:detach();manager:unbind();buslib.closeBus(bus)
    print('AUDIO_FOCUS_PROBE_FINISHED policy=original pcm_fixture='..tostring(pcm)..' stock_names='..tostring(stock)..' virtual_pcm_verified=false')
    completed=true;timeout:stop(buslib.getLoop());buslib.stopLoop()
end)
assert(completed,'Audio focus probe did not complete')
