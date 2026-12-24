-- SPDX-License-Identifier: MIT
-- Controlled counter input -> unchanged installed HMI -> original native beep client.
local buslib=require('ldbus')
local Service=require('ldbus.service')
local Proxy=require('ldbus.proxy').Proxy
local json=require('cjson.safe')
local ev=require('ev')
io.stdout:setvbuf('no')
local function read(path) local f=assert(io.open(path,'r'));local s=f:read('*a');f:close();return s end
local data=assert(json.decode(read('/tmp/cmu-lab-traffic-beep/data.json')))
assert(type(data.seq)=='number' and type(data.say)=='table' and type(data.say.n)=='number')
assert(type(data.cfg)=='table' and data.cfg.voice=='off','Save a complete configuration through the release Traffic settings screen first')
assert(data.cfg.notify==true,'Enable Traffic notifications through its original settings screen first')
assert(type(data.gps)=='table' and data.gps.ok==true,'Wait for a valid GPS feed first')
local initial=data.say.n
assert(initial>=0 and initial<1000000000)
local function stamp() return math.floor(assert(tonumber(read('/proc/uptime'):match('^[%d.]+')))*1000) end
local function pause(seconds)
    local co=coroutine.running();local timer
    timer=ev.Timer.new(function(loop)
        timer:stop(loop);local ok,err=coroutine.resume(co)
        if not ok then io.stderr:write(tostring(err)..'\n');os.exit(1) end
    end,seconds or 0.2,0)
    timer:start(buslib.getLoop());coroutine.yield()
end
local function publish(phase,n)
    print('TRAFFIC_BEEP_PHASE phase='..phase..' ms='..stamp()..' counter='..n)
    if phase=='baseline' then data.ahead={};data.cam=nil;data.sign=nil
    elseif phase~='duplicate_counter' then
        data.ahead={{type=10,dist=160,limit=50,key='EMU_BEEP_'..phase}};data.cam=data.ahead[1]
    end
    data.gps.kmh=40;data.over=false
    -- Two distinct stable updates reach the release's original SBN logic.
    for index=1,2 do
        data.seq=data.seq+1;data.say.n=n
        local encoded=assert(json.encode(data))
        for _,name in ipairs({'data.json','data.js'}) do
            local path='/tmp/speedmap/'..name
            local f=assert(io.open(path..'.new','w'))
            f:write(name=='data.json' and encoded or 'SPEEDMAP_FEED('..encoded..');\n');f:close()
            assert(os.rename(path..'.new',path))
        end
        pause(2.6)
    end
end
local function tone(index,frequency)
    local function le(v,n) local b={};for i=1,n do b[i]=string.char(v%256);v=math.floor(v/256) end;return table.concat(b) end
    local samples={}
    for n=0,2204 do local v=math.floor(5000*math.sin(2*math.pi*frequency*n/22050));samples[#samples+1]=le(v<0 and v+65536 or v,2) end
    local bytes=table.concat(samples):rep(300);local path='/tmp/cmu-lab-beep-tone-'..index..'.wav'
    local f=assert(io.open(path,'wb'));f:write('RIFF',le(#bytes+36,4),'WAVEfmt ',le(16,4),le(1,2),le(1,2),le(22050,4),le(44100,4),le(2,2),le(16,2),'data',le(#bytes,4),bytes);f:close()
    return path
end
local timeout=ev.Timer.new(function() io.stderr:write('TRAFFIC_BEEP_TIMEOUT\n');os.exit(124) end,40,0)
timeout:start(buslib.getLoop())
local completed=false
buslib.loop(function()
    local bus=assert(buslib.openBus('unix:path=/tmp/dbus_service_socket',true))
    assert(Service.registerBusName(bus,'com.cmuemu.TrafficBeepProbe'))
    local manager,sessions,states,clips,players=nil,{},{},{},{}
    local callback=Service.Service('/com/cmuemu/TrafficBeepProbe',true)
    local function stop(id)
        local p=players[id];if not p then return end
        local f=io.open('/proc/'..p..'/cmdline','r')
        if f then local cmd=f:read('*a');f:close();if cmd:find(clips[id],1,true) then os.execute('kill -TERM '..p) end end
        players[id]=nil
    end
    callback:addMethod('onAudioFocusChange',function(ctx,args)
        print('TRAFFIC_BEEP_FOCUS '..assert(json.encode(args)))
        states[args.sessionId]=args.newFocus;callback:reply(ctx,{})
        if args.newFocus=='gained' then
            local pipe=assert(io.popen('/usr/bin/aplay -q -D cmu_lab_mix '..clips[args.sessionId]..' >'..clips[args.sessionId]..'.log 2>&1 & echo $!','r'))
            local pid=tonumber(pipe:read('*l'));pipe:close();assert(pid and pid>1);players[args.sessionId]=pid
        else stop(args.sessionId) end
        manager:request('audioActive',{sessionId=args.sessionId,playing=args.newFocus=='gained'})
    end)
    assert(callback:attach(bus))
    manager=Proxy('com.xsembedded.service.AudioManagement','/com/xse/service/AudioManagement/AudioApplication');assert(manager:bind(bus))
    local function request(method,args)
        local value,err=manager:request(method,args)
        print('TRAFFIC_BEEP_REPLY '..method..' '..(json.encode(value) or 'null'))
        assert(value and not (value.errCode and value.errCode~=0),tostring(err and err.errMsg));return value
    end
    local enabled=request('enableStatus',{}).enable
    if enabled==false then request('enable',{enable=true}) end
    local function open(index,name,kind,frequency)
        local id=assert(request('openSession',{busName='com.cmuemu.TrafficBeepProbe',objectPath='/com/cmuemu/TrafficBeepProbe',destination='Cabin'}).sessionId)
        sessions[#sessions+1]=id;clips[id]=tone(index,frequency)
        request('registerAudioStream',{sessionId=id,streamName=name,streamType=kind,focusType=index==1 and 'permanent' or 'transient'})
        request('requestAudioFocus',{sessionId=id,requestType='request'})
        for attempt=1,15 do if states[id]=='gained' then return id end;pause() end
        error('Original focus not gained')
    end
    publish('baseline',initial)
    publish('idle',initial+1)
    local media=open(1,'USB','Media',440)
    publish('music',initial+2)
    publish('duplicate_counter',initial+2)
    local call=open(2,'BTHF','Telephony',1760)
    publish('call',initial+3)
    request('abandonAudioFocus',{sessionId=call,reason='Traffic beep test'});pause(0.8)
    request('closeSession',{sessionId=call});stop(call)
    for attempt=1,15 do if states[media]=='gained' then break end;pause() end
    assert(states[media]=='gained','Media did not recover')
    publish('after_call',initial+4)
    request('abandonAudioFocus',{sessionId=media,reason='Traffic beep test'});pause(0.8)
    request('closeSession',{sessionId=media});stop(media)
    if enabled==false then request('enable',{enable=false}) end
    callback:detach();manager:unbind()
    buslib.closeBus(bus);timeout:stop(buslib.getLoop());completed=true
    local f=io.open('/tmp/lab-beep-trace.log','r');if f then print(f:read('*a'));f:close() end
    print('TRAFFIC_BEEP_PROBE_FINISHED source=controlled_counter native_beep_audio_verified=false')
    buslib.stopLoop()
end)
assert(completed)
