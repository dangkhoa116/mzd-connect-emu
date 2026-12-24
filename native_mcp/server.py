"""MCP tools for the actual native QEMU guest. No Chromium dependency."""
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import sys
from typing import Annotated, Any, Literal

from mcp.server.fastmcp import FastMCP, Image
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import Field

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_mcp.runtime import NativeSession, REPO, doctor
from native_mcp.workbench import NativeWorkbench

session = NativeSession()
workbench = NativeWorkbench(session)
lock = asyncio.Lock()


@asynccontextmanager
async def lifespan(server):
    try:
        yield {}
    finally:
        await workbench.stop()


mcp = FastMCP('MZD Connect Native Emulator', lifespan=lifespan, instructions=(
    'Controls the repository native QEMU software-system guest: original ARM Opera '
    'and native JCI services from separately supplied disk images. No Chromium/mock MMUI. '
    'Call native_doctor then native_start with a prepared guest.json. Start returns '
    'after QMP/serial connect, not after UI boot. Use native_wait for agent_ready '
    'and service_started, then inspect native_screenshot. Live controls require a '
    'guest prepared with --agent-control. Key/pointer acknowledgements mean Linux '
    'input events were written, not that the UI changed. Verify with screenshots. '
    'Do not infer HomeScreen from a service marker or a historical image. '
    'Each server owns its QEMU process group, snapshot disks and Unix sockets. '
    'Use native_stop; disconnect also cleans up, including an optional owned HTTPS fixture. '
    'Call native_capabilities and read native://coverage for scope. Read native://guide.'
))


async def invoke(operation):
    async with lock:
        try:
            return await operation()
        except Exception as exc:
            state = await session.status(refresh=False)
            raise ToolError(json.dumps({'error': str(exc), 'state': state}, ensure_ascii=False)) from exc


@mcp.tool()
async def native_doctor(profile: str | None = None) -> dict[str, Any]:
    """Check actual QEMU/kernel/initrd/disks, guest.json and live-control capability.

    Omit profile to use CMU_NATIVE_CONFIG. Does not launch or substitute a simulator.
    """
    return doctor(profile)


@mcp.tool()
async def native_start(profile: str | None = None,
                       seconds: Annotated[int, Field(ge=10, le=3600)] = 900,
                       lab_fixture: str | None = None) -> dict[str, Any]:
    """Start the real native software-system runner with snapshots and private sockets.

    Returns after host control connects. Guest boot continues asynchronously. A
    prepared guest can still auto-exit at its own guest_seconds before this host limit.
    Optional lab_fixture selects a private fixture directory on a --lab-network
    profile, with no external lab_server_port. This server owns its loopback TLS
    listener and temporary profile; input files are not rewritten.
    """
    return await invoke(lambda: workbench.start(profile, seconds, lab_fixture))


@mcp.tool()
async def native_capabilities(profile: str | None = None) -> dict[str, Any]:
    """List prepared profile options and the coverage guide; never assert hardware/UI verification."""
    async def operation():
        return {**session.capabilities(profile),'fixture':workbench.fixture_status()}
    return await invoke(operation)


@mcp.tool()
async def native_fixture_select(mode: Literal['ok','auth','closed','limit','bad_hash','slow','truncate'] = 'ok',
                                version: Annotated[int, Field(ge=1, le=4294967295)] | None = None) -> dict[str, Any]:
    """Select response failures/version on this MCP's owned HTTPS fixture, without changing guest settings."""
    async def operation():return workbench.fixture_select(mode,version)
    return await invoke(operation)


@mcp.tool()
async def native_fixture_status() -> dict[str, Any]:
    """Read bounded fixture response counts; excludes auth, certificates and arbitrary URL/query strings."""
    async def operation():return workbench.fixture_status()
    return await invoke(operation)


@mcp.tool()
async def native_status() -> dict[str, Any]:
    """Read actual QMP run state, observed service events and guest process liveness.

    HomeScreen/UI identity is not guessed. Live guest status requires the opt-in agent.
    """
    return await invoke(session.status)


@mcp.tool()
async def native_wait(condition: Literal['agent_ready', 'service_started', 'serial_text', 'frame', 'frame_nonblack', 'stopped', 'hud_guidance'],
                      service: str | None = None, text: str | None = None,
                      timeout: Annotated[int, Field(ge=1, le=60)] = 30) -> dict[str, Any]:
    """Wait for real native observations. Repeat bounded calls for long boots.

    service_started needs a service name, e.g. jciMMUI; serial_text needs text.
    frame_nonblack waits for native pixels beyond black/colorbars; intro screens
    can also match. These assertions do not automatically verify HomeScreen.
    """
    async def operation():
        if condition == 'service_started' and not service:
            raise ValueError('service_started needs service')
        if condition == 'serial_text' and not text:
            raise ValueError('serial_text needs text')
        return await session.wait(condition, service, text, timeout)
    return await invoke(operation)


@mcp.tool()
async def native_screenshot(label: str = 'screen') -> list:
    """Return actual native compositor framebuffer as a PNG image and saved path.

    With live control: freeze compositor briefly, copy frame, resume, then encode.
    Without it: only a fully received final UI frame is usable; never a fixture image.
    """
    async def operation():
        fresh = session.running and session.agent_ready
        data, path = await session.screenshot(label)
        return [json.dumps({'path': path, 'session_id': session.session_id,
                            'source': 'native-compositor', 'fresh_capture': fresh}), Image(data=data, format='png')]
    return await invoke(operation)


@mcp.tool()
async def native_log(source: Literal['serial', 'qemu', 'launcher', 'mcu', 'guest', 'lifecycle', 'lab', 'vehicle_status','hud'] = 'serial',
                     offset: Annotated[int, Field(ge=0)] | None = None,
                     limit: Annotated[int, Field(ge=1, le=65536)] = 16000) -> dict[str, Any]:
    """Read bounded native logs. Guest snapshots include Opera/SM/NativeGUI diagnostics.

    Host files support byte cursors; guest/lifecycle are fresh bounded snapshots
    with no cursor. Lifecycle includes fixed Traffic Alert cfg/runtime and reset
    diagnostics; keep raw snapshots private when retaining public evidence.
    """
    async def operation():
        if source in ('guest', 'lifecycle', 'lab', 'vehicle_status','hud'):
            if offset is not None:
                raise ValueError('Guest logs are snapshots; omit offset')
            data = await session.guest('logs' if source == 'guest' else 'hud_diagnostics' if source=='hud' else source,timeout=35 if source=='hud' else 15)
            return {'source': source, 'text': data[-limit:].decode('utf-8', 'replace'),
                    'snapshot': True, 'next': None, 'total': len(data)}
        return session.logs(source, offset, limit)
    return await invoke(operation)


@mcp.tool()
async def native_hud_status() -> dict[str, Any]:
    """Read bounded original VIM/VIP HUD output and modeled receiver state; --lab-hud required."""
    return await invoke(session.hud_status)


@mcp.tool()
async def native_hud_events(since: Annotated[int,Field(ge=0)] = 0,
                            limit: Annotated[int,Field(ge=1,le=128)] = 64) -> dict[str, Any]:
    """Read cursor-bounded HUD receiver events in this boot generation; road text may be private."""
    async def operation():
        await session.hud_status()
        return session.hud_receiver.read_events(since,limit)
    return await invoke(operation)


@mcp.tool()
async def native_hud_probe(case: Literal['right','left','long','clear','mismatch','status','unicode','roundabout','invalid_sync','sign','display_only','text_only','partial','destination','uturn_left','uturn_right','straight'] = 'right') -> dict[str, Any]:
    """Issue whitelisted synthetic guidance through original ARM OEM client libraries; verify output separately."""
    return await invoke(lambda:session.hud_probe(case))


@mcp.tool()
async def native_hud_device(present: bool) -> dict[str,Any]:
    """Select synthetic HUD equipment status via original VIM/CAN-module consumer; full record has zero sibling fields."""
    return await invoke(lambda:session.hud_device(present))


@mcp.tool()
async def native_hud_settings(setting: Literal['status','display','navigation','height','brightness_mode','calibration','brightness','rotation','variant','reset'] = 'status',
                              enabled: Annotated[bool,Field(strict=True)] | None = None,
                              value: Annotated[int,Field(strict=True)] | None = None) -> dict[str,Any]:
    """Read or change original jcinavi HUD settings, requiring OEM readback; --lab-hud-settings required."""
    return await invoke(lambda:session.hud_settings(setting,enabled,value))


@mcp.tool()
async def native_hud_screenshot(view: Literal['hud','combined'] = 'hud') -> list:
    """Render the modeled receiver of original VIM/VIP packets, separate from the CMU framebuffer or physical ECU."""
    async def operation():
        path,state=await session.hud_screenshot(view)
        return [json.dumps({'path':str(path),'generation':state['generation'],'cursor':state['cursor'],
                            'source':state['source'],'view':view,'presentation':state['presentation'],
                            'physical_hud_verified':False}),Image(data=path.read_bytes(),format='png')]
    return await invoke(operation)


@mcp.tool()
async def native_gps_mode(mode: Literal['normal', 'fast', 'lost', 'frozen']) -> dict[str, Any]:
    """Control explicitly prepared synthetic LDS input; observe unchanged app/UI separately."""
    return await invoke(lambda: session.gps_mode(mode))


@mcp.tool()
async def native_network_link(up: bool) -> dict[str, Any]:
    """Toggle fixture-only virtio Ethernet carrier; does not emulate Wi-Fi silicon or settings."""
    return await invoke(lambda: session.network_link(up))


@mcp.tool()
async def native_ota_check() -> dict[str, Any]:
    """Request the installed Traffic Alert CGI /update on an isolated lab profile.

    A request acknowledgement is not proof of download, validation or replacement.
    Inspect native_log('lab'), fixture requests and the native UI afterward.
    """
    return await invoke(session.ota_check)


@mcp.tool()
async def native_vehicle_event(feature: Literal['speed_raw','parking_brake','reverse','illumination','ignition_raw','gear_raw','brake_pedal'],
                               value: Annotated[int, Field(ge=0, le=65535)]) -> dict[str, Any]:
    """Queue an explicit synthetic VIP vehicle event; verify original VBS readback separately.

    Wheel speed and enum values are raw firmware values; booleans accept only 0/1. This does not inject
    a physical CAN frame or claim original MCU execution.
    """
    return await invoke(lambda: session.vehicle_event(feature,value))


@mcp.tool()
async def native_audioplayer_probe(device: Literal['BTHF', 'BTHFALERT', 'NAVIVR', 'SYSVR', 'telephonyPrompt', 'telephonyPromptBt', 'vrGeneric', 'informationNavi', 'alertGeneric'] = 'telephonyPromptBt', file: str = 'fixture', media: bool = False) -> dict[str, Any]:
    """Probe the original D-Bus WAV player with a fixed PCM name and bounded prompt; measure virtual HDA output."""
    return await invoke(lambda: session.audioplayer_probe(device, file, media))


@mcp.tool()
async def native_audio_focus_probe(mode: Literal['generic', 'stock', 'traffic_beep', 'beep'] = 'generic') -> dict[str, Any]:
    """Exercise original focus, stock mixer policy or Traffic HMI beep requests; acoustics require independent evidence."""
    return await invoke(lambda: session.audio_focus_probe(mode))


@mcp.tool()
async def native_vip_button(button: Literal['enter','back','home']) -> dict[str, Any]:
    """Press/release through original VIM raw switch groups; physical wiring attribution unverified."""
    return await invoke(lambda: session.vip_button(button))


@mcp.tool()
async def native_display_setting(mode: Literal['auto','day','night']) -> dict[str, Any]:
    """Experimental original display request; errors remain errors when settings rejects it."""
    return await invoke(lambda: session.display_setting(mode))


@mcp.tool()
async def native_suspend_cycle(mode: Literal['freeze','mem'] = 'freeze',
                               seconds: Annotated[int, Field(ge=3, le=10)] = 5) -> dict[str, Any]:
    """Request actual guest-kernel sleep (mem: suspend to RAM, QEMU patch 0021) and RTC wake, not QMP pause."""
    return await invoke(lambda: session.suspend_cycle(mode,seconds))


@mcp.tool()
async def native_vip_input(encoder: Literal['encoder1_cw','encoder1_ccw','encoder2_cw','encoder2_ccw'],
                           steps: Annotated[int, Field(ge=1, le=20)] = 1) -> dict[str, Any]:
    """Queue encoder input through original VIM; not a physical Commander hardware claim."""
    return await invoke(lambda: session.vip_input(encoder,steps))


@mcp.tool()
async def native_display_mode(mode: Literal['normal','blank','status']) -> dict[str, Any]:
    """Call the LVDS adapter and observe applied compositor state. Not ACC/deep sleep."""
    return await invoke(lambda: session.display_mode(mode))


@mcp.tool()
async def native_audio_summary(start_frame: Annotated[int, Field(ge=0)] = 0) -> dict[str, Any]:
    """Measure captured virtual PCM from a frame cursor; raw WAV remains private.

    Nonzero output is not proof of the correct cue, speech or physical audio.
    """
    return await invoke(lambda: session.audio_summary(start_frame))


@mcp.tool()
async def native_audio_tones(card: Literal[0,1] = 0,
                             start_frame: Annotated[int, Field(ge=0)] = 0,
                             end_frame: Annotated[int, Field(ge=0)] | None = None,
                             window_ms: Annotated[int, Field(ge=1, le=100)] = 10,
                             threshold: Annotated[int, Field(ge=1, le=32768)] = 1500) -> dict[str, Any]:
    """Measure known virtual tones/short-beep bursts in a stopped capture; at most 120 seconds per slice.

    Detailed windows stay in a private report; bounded summaries are not speech,
    physical-speaker, call-suppression or latency verification.
    """
    return await invoke(lambda: session.audio_tones(card,start_frame,end_frame,window_ms,threshold))


@mcp.tool()
async def native_sync() -> dict[str, Any]:
    """Request the existing guest sync helper before USB removal; not physical durability/install proof."""
    return await invoke(session.sync)


@mcp.tool()
async def native_installed_audit(kit: str, spec: Literal['traffic','traffic_lab','vietnav_cp'] = 'traffic_lab',
                                 profile: str | None = None) -> dict[str, Any]:
    """Read hashes/modes/markers from stopped installed state against an explicit kit ZIP.

    Uses fixed repository specifications and the existing exclusive-lock/base-binding
    auditor. Never reads arbitrary guest paths or launches kit/installer code.
    """
    return await invoke(lambda: session.installed_audit(kit,spec,profile))


@mcp.tool()
async def native_traffic_sound_test() -> dict[str, Any]:
    """Call the installed Traffic Alert /say?test CGI; measure actual PCM afterward.

    Requires an explicitly prepared private clip/backend fixture. An ok reply
    alone does not prove that the app found, played or routed its clip.
    """
    return await invoke(session.traffic_sound_test)


@mcp.tool()
async def native_key(action: Literal['cw', 'ccw', 'up', 'down', 'left', 'right', 'enter', 'back', 'home_key'],
                     steps: Annotated[int, Field(ge=1, le=20)] = 1) -> dict[str, Any]:
    """Write real Linux evdev press/release events through the guest keyboard.

    cw/ccw = Linux M/N, arrows/Enter/Backspace map directly. home_key writes KEY_HOME;
    OEM interpretation depends on the native input stack. No mock navigation.
    """
    return await invoke(lambda: session.key(action, steps))


@mcp.tool()
async def native_pointer(dx: Annotated[int, Field(ge=-32767, le=32767)] = 0,
                         dy: Annotated[int, Field(ge=-32767, le=32767)] = 0,
                         click: bool = False) -> dict[str, Any]:
    """Write relative Linux mouse movement and optional real left press/release.

    Relative deltas, not absolute screen coordinates. Inspect screenshots to verify.
    """
    return await invoke(lambda: session.pointer(dx, dy, click))


@mcp.tool()
async def native_pause(paused: bool) -> dict[str, Any]:
    """Pause/resume real guest CPUs through QMP stop/cont. Does not fake boot state."""
    return await invoke(lambda: session.pause(paused))


@mcp.tool()
async def native_usb_insert(image: str, image_format: Literal['raw'] = 'raw') -> dict[str, Any]:
    """Plug a local raw USB disk image into the native guest through QMP.

    Requires usb_storage=true in the guest profile and USB-capable guest kernel.
    Writes go to a private overlay. This does not launch installers or assert
    that the guest mounted the disk, displayed a dialog or installed an app.
    """
    return await invoke(lambda: session.usb_insert(image, image_format))


@mcp.tool()
async def native_usb_remove(timeout: Annotated[int, Field(ge=1, le=30)] = 5) -> dict[str, Any]:
    """Physically unplug the emulated USB device; await DEVICE_DELETED.

    Unplug only after guest writes have completed, as on the car. A timeout
    retains the device/backend state for retry; it never claims removal.
    """
    return await invoke(lambda: session.usb_remove(timeout))


@mcp.tool()
async def native_usb_status() -> dict[str, Any]:
    """Observe host USB attachment and fresh guest block devices/mounts.

    Guest data requires a newly prepared control helper. No popup or install
    success is inferred from a block device or filesystem mount.
    """
    async def operation():
        return {'host': session.usb.status() if session.usb else {'enabled': False},
                'guest': (await session.guest('usb_status')).decode('utf-8', 'replace')}
    return await invoke(operation)


@mcp.tool()
async def native_collect() -> dict[str, Any]:
    """Save native observations and paths to logs/images as a reviewable session report."""
    async def operation():
        if not session.output:
            raise RuntimeError('Call native_start first')
        state = await session.status()
        state['fixture'] = workbench.fixture_status()
        if session.profile.get('lab_hud_prepared') and session.agent_ready and session.running:
            state['hud']=await session.hud_status()
        if session.agent_ready and state.get('qemu', {}).get('running'):
            logs_path = session.output / 'guest-components.log'
            logs_path.write_bytes(await session.guest('logs'))
            state['guest_logs'] = str(logs_path)
        if session.latest_frame:
            image_path = session.output / 'collected-last-frame.png'
            image_path.write_bytes(session.latest_frame)
            state['screenshot'] = str(image_path)
            state['screenshot_fresh'] = False
        path = session.output / 'evidence.json'
        path.write_text(json.dumps(state, indent=2) + '\n')
        return {'report': str(path), 'state': state}
    return await invoke(operation)


@mcp.tool()
async def native_firmware_reboot() -> dict[str, Any]:
    """Request original SafeReboot over guest D-Bus; no host restart/forced QMP reset.

    Requires a guest prepared with --firmware-reboot. A reply only confirms the
    method call; observe a new boot_id/QMP RESET and inspect fresh UI separately.
    """
    return await invoke(session.firmware_reboot)


@mcp.tool()
async def native_reset() -> dict[str, Any]:
    """Restart owned QEMU. Opt-in state_dir retains installed root/data changes.

    With no state_dir the ordinary root/mesa snapshots are fresh. Keep artifacts.
    An owned HTTPS fixture restarts with fresh history and its selected mode/version.
    """
    return await invoke(workbench.reset)


@mcp.tool()
async def native_stop() -> dict[str, Any]:
    """Stop only this session's native launcher/QEMU/MCU process group; preserve evidence."""
    return await invoke(workbench.stop)


@mcp.resource('native://guide')
def guide() -> str:
    """Native emulator setup, prepared inputs, tools and honest verification boundaries."""
    return (REPO / 'docs/NATIVE-MCP.md').read_text()


@mcp.resource('native://status')
async def status_resource() -> str:
    return json.dumps(await native_status())


@mcp.resource('native://coverage')
def coverage() -> str:
    """Native/HMI tool coverage, CLI-only work and physical limits."""
    return (REPO/'docs/MCP-COVERAGE.md').read_text()


@mcp.resource('native://hud')
def hud_guide() -> str:
    """HUD preparation, original VBS/VIM wire, modeled receiver and validation limits."""
    return (REPO/'docs/HUD-LAB.md').read_text()


@mcp.prompt()
def test_native_home() -> str:
    return ('Call native_doctor. If inputs are missing, report the missing paths; do not '
            'switch to Chromium. Call native_start, then native_wait(agent_ready) and '
            'native_wait(service_started, service=jciMMUI). Inspect native_screenshot '
            'to establish the actual UI. Exercise native_key/native_pointer, capture '
            'another screenshot and verify the response visually. Collect native_log '
            'and native_collect, then native_stop. State which observations passed; '
            'kernel boot, services alive and HomeScreen visible are separate assertions.')


if __name__ == '__main__':
    mcp.run(transport='stdio')
