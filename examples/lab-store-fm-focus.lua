-- SPDX-License-Identifier: MIT
-- Synthetic source backed by stock AudioManager callbacks and virtual PCM.
local buslib = require('ldbus')
local service = require('ldbus.service')
local Proxy = require('ldbus.proxy').Proxy
local json = require('cjson.safe')
local ev = require('ev')

local name = assert(arg[1])
local types = {FM='Media', USB='Media', BTA='Media', CPMedia='CPMedia'}
local stream_type = assert(types[name], 'Unknown source fixture')
local bus_name = 'com.cmuemu.StoreFMProbe'
local path = '/com/cmuemu/StoreFMProbe'
local tone = '/tmp/store-fm-tone.wav'
local mixer = name == 'CPMedia' and 'cmu_lab_mix' or 'cmu_lab_media'
local player

io.stdout:setvbuf('no')
local function stop()
    if not player then return end
    local file = io.open('/proc/' .. player .. '/cmdline', 'rb')
    if file then
        local command = file:read('*a')
        file:close()
        if command:find('/usr/bin/aplay', 1, true) and command:find(tone, 1, true) then
            os.execute('kill -TERM ' .. player)
        end
    end
    player = nil
end

local function play()
    if player then return end
    local pipe = assert(io.popen('/usr/bin/aplay -q -D ' .. mixer .. ' ' .. tone ..
                                 ' >/tmp/store-fm-pcm.log 2>&1 & echo $!'))
    player = tonumber(pipe:read('*l'))
    pipe:close()
    assert(player and player > 1, 'Could not start the test tone')
end

buslib.loop(function()
    local bus = assert(buslib.openBus('unix:path=/tmp/dbus_service_socket', true))
    assert(service.registerBusName(bus, bus_name))
    local manager = Proxy('com.xsembedded.service.AudioManagement',
                          '/com/xse/service/AudioManagement/AudioApplication')
    assert(manager:bind(bus))

    local callback = service.Service(path, true)
    local stopping = false
    callback:addMethod('onAudioFocusChange', function(ctx, args)
        print('FOCUS ' .. args.newFocus)
        callback:reply(ctx, {})
        if stopping then return end
        local playing = args.newFocus == 'gained' or args.newFocus == 'granted'
        if playing then play() else stop() end
        local result = manager:request('audioActive', {sessionId=args.sessionId, playing=playing})
        print('ACTIVITY ' .. tostring(playing) .. ' ' .. (json.encode(result) or 'null'))
    end)
    assert(callback:attach(bus))

    local function request(method, args)
        local result, err = manager:request(method, args)
        print('REPLY ' .. method .. ' ' .. (json.encode(result or err) or 'null'))
        assert(type(result) == 'table' and (result.errCode == nil or result.errCode == 0), method)
        return result
    end

    local enabled = request('enableStatus', {}).enable
    if enabled == false then request('enable', {enable=true}) end
    local id = assert(request('openSession', {busName=bus_name, objectPath=path,
                                              destination='Cabin'}).sessionId)
    request('registerAudioStream', {sessionId=id, streamName=name, streamType=stream_type,
                                    focusType='permanent'})
    request('requestAudioFocus', {sessionId=id, requestType='request'})
    local thread = coroutine.running()
    local timer = ev.Timer.new(function(loop, watcher)
        local marker = io.open('/tmp/store-fm-stop', 'r')
        if not marker then return end
        marker:close()
        watcher:stop(loop)
        local ok, err = coroutine.resume(thread)
        if not ok then io.stderr:write(tostring(err) .. '\n'); os.exit(1) end
    end, 0.25, 0.25)
    timer:start(buslib.getLoop())
    coroutine.yield()
    stopping = true
    stop()
    request('closeSession', {sessionId=id})
    if enabled == false then request('enable', {enable=false}) end
    callback:detach()
    manager:unbind()
    buslib.closeBus(bus)
    buslib.stopLoop()
end)
stop()
