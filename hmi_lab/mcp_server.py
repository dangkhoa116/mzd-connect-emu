"""MZD Connect agent tools using the official MCP SDK (stdio).

    python hmi_lab/mcp_server.py

Start is lazy: initialize/list-tools never boots a browser. See MCP.md.
"""
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
from typing import Annotated, Any, Literal

from mcp.server.fastmcp import FastMCP, Image
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import Field

from agent_runtime import AgentSimulator

runtime = AgentSimulator()
lock = asyncio.Lock()


@asynccontextmanager
async def lifespan(server):
    try:
        yield {}
    finally:
        await runtime.stop()


mcp = FastMCP('MZD Connect HMI Lab', lifespan=lifespan, instructions=(
    'This is the Chromium HMI lab with mock MMUI, not ARM Opera or native-MMUI validation. Call sim_doctor to check setup, then sim_start. Each MCP process owns an isolated '
    'backend and headless 800x480 OEM HMI. Start/reload/reset can take 20-45 seconds. '
    'Use sim_wait for a context/visible selector/text instead of sleeping. '
    'Use sim_status to read the current screen and text; sim_screenshot returns an image. '
    'MCP calls within a session are serialized. Different MCP processes use isolated ports '
    'and browser storage. sim_goto is direct test setup; sim_commander/sim_click exercise '
    'actual user interaction. sim_stop releases only this session. '
    'Read mzd://guide for examples and limitations. Tools do not write source files.'
))


async def invoke(operation):
    async with lock:
        try:
            return await operation()
        except Exception as exc:
            diagnostic = await runtime.diagnostic(exc)
            raise ToolError(json.dumps(diagnostic, ensure_ascii=False)) from exc


@mcp.tool()
async def sim_doctor() -> dict[str, Any]:
    """Check prerequisites and setup commands without starting any processes."""
    return runtime.doctor()


@mcp.tool()
async def sim_start(timeout_ms: Annotated[int, Field(ge=1000, le=60000)] = 45000) -> dict[str, Any]:
    """Start a private backend/browser; wait for a usable OEM HomeScreen. Idempotent.

    Original rootfs required. Default GUI boot is ~20 seconds. No shared default ports.
    """
    return await invoke(lambda: runtime.start(timeout_ms))


@mcp.tool()
async def sim_status() -> dict[str, Any]:
    """Read running state, app/context, input readiness, visible text and browser errors."""
    return await invoke(runtime.status)


@mcp.tool()
async def sim_goto(uia: str, context: str,
                   timeout_ms: Annotated[int, Field(ge=100, le=60000)] = 15000) -> dict[str, Any]:
    """Set up an OEM screen directly; wait for ready. E.g. system/Applications.

    This bypasses user navigation. Use Commander/click when testing navigation itself.
    """
    return await invoke(lambda: runtime.goto(uia, context, timeout_ms))


@mcp.tool()
async def sim_commander(action: Literal['cw', 'ccw', 'up', 'down', 'left', 'right',
                                        'enter', 'back', 'home'],
                        steps: Annotated[int, Field(ge=1, le=20)] = 1) -> dict[str, Any]:
    """Exercise OEM Commander key handling, wait through transitions, return screen.

    cw/ccw rotate (M/N); arrows tilt; Enter selects; Back/Home navigate.
    The first knob action can just switch from touchscreen to Commander focus, as on OEM.
    """
    return await invoke(lambda: runtime.commander(action, steps))


@mcp.tool()
async def sim_click(selector: str | None = None, text: str | None = None) -> dict[str, Any]:
    """Click a visible OEM/add-on element by CSS selector OR exact text. Must be unique.

    E.g. text='Dev Hello' or selector='.tpmsSet'. Returns state after transition.
    """
    return await invoke(lambda: runtime.click(selector, text))


@mcp.tool()
async def sim_wait(uia: str | None = None, context: str | None = None,
                   selector: str | None = None, text: str | None = None,
                   timeout_ms: Annotated[int, Field(ge=100, le=60000)] = 10000) -> dict[str, Any]:
    """Wait until input is ready AND all supplied conditions hold, then return state.

    Selector must be visible; text matches visible body text. Timeouts return MCP errors
    with current observation, screenshot path and backend log for diagnosis.
    """
    return await invoke(lambda: runtime.wait(uia, context, selector, text, timeout_ms))


@mcp.tool()
async def sim_screenshot(label: str = 'screen') -> list:
    """Return a PNG image of the actual 800x480 HMI and save a local artifact."""
    async def operation():
        if not runtime.running:
            raise RuntimeError('Call sim_start first.')
        data, path = await runtime.screenshot(label)
        return [json.dumps({'path': path, 'session_id': runtime.session_id}), Image(data=data, format='png')]
    return await invoke(operation)


@mcp.tool()
async def sim_events(since: Annotated[int, Field(ge=0)] = 0,
                     limit: Annotated[int, Field(ge=1, le=200)] = 50) -> dict[str, Any]:
    """Read bounded incoming/outgoing socket events; pass returned next as since.

    Cursors are local to this session. Does not clear logs or consume another caller's cursor.
    """
    async def operation():
        result = await runtime.request('/api/events?direction=all&since=%d' % since)
        events = result['events'][:limit]
        return {'events': events, 'next': min(since, result['next']) + len(events),
                'total': result['next'], 'has_more': len(result['events']) > limit}
    return await invoke(operation)


@mcp.tool()
async def sim_set_vehicle(speed: float | None = None, rpm: float | None = None,
                          fuel: float | None = None, latitude: float | None = None,
                          longitude: float | None = None) -> dict[str, Any]:
    """Update add-on vehicle/GPS feed. Units: km/h, rpm, fuel %, decimal degrees.

    Not an implementation of OEM DBAPI. Validates ranges and dispatches mzd:vehicle
    into the agent browser, like the workbench. Omitted fields retain their values.
    """
    values = {k: v for k, v in locals().items() if v is not None}
    return await invoke(lambda: runtime.set_vehicle(values))


@mcp.tool()
async def sim_tpms(preset: Literal['normal', 'low', 'hot', 'offline', 'empty'] | None = None,
                   frame: str | None = None) -> dict[str, Any]:
    """Apply one TPMS preset OR a real 8-byte receiver frame (hex); return decoded data.

    low = front-left 1.4 bar/alarm, hot = front-left 80 C. normal/empty reset
    TPMS settings and mapping too; sim_reset resets the entire owned simulator.
    UI notifications require an external CMU_TPMS_ROOT workload. When present,
    follow with sim_wait(selector='.SbnCtrl') to check asynchronous notifications.
    """
    async def operation():
        if (preset is None) == (frame is None):
            raise ValueError('Provide exactly one preset or frame.')
        presets = {'normal': {'reset': True}, 'empty': {'reset': 'empty'},
                   'low': {'frame': '55 AA 14 11 0E 16 16 16'},
                   'hot': {'frame': '55 AA 77 88 50 1A 1C 1B'},
                   'offline': {'connected': False}}
        await runtime.request('/api/tpms', presets[preset] if preset else {'frame': frame})
        return await runtime.request('/tmp/tpms/data.json')
    return await invoke(operation)


@mcp.tool()
async def sim_radio(frequency: Annotated[float, Field(ge=87.5, le=108)]) -> dict[str, Any]:
    """Tune synthetic FM (MHz), sending OEM MMUI/DBAPI metadata messages."""
    return await invoke(lambda: runtime.request('/api/radio', {'freq': frequency}))


@mcp.tool()
async def sim_set_addon(addon_id: str, enabled: bool) -> dict[str, Any]:
    """Enable/disable an add-on in this session only, then reload and await Home.

    IDs come from sim_status.backend.addons. Source manifests are unchanged.
    Reload takes the normal boot delay; use sim_reset for fresh browser storage too.
    """
    async def operation():
        await runtime.request('/api/dev/addons', {'id': addon_id, 'enabled': enabled})
        return await runtime.reload()
    return await invoke(operation)


@mcp.tool()
async def sim_send(message: dict[str, Any],
                   socket: Literal['mmui', 'dbapi', 'appsdk'] = 'mmui') -> dict[str, Any]:
    """Advanced: inject an explicit message into this session's OEM socket.

    MMUI sequence bytes are handled by the backend. Prefer typed tools for routine tests.
    """
    return await invoke(lambda: runtime.request('/api/send', dict(message, sock=socket)))


@mcp.tool()
async def sim_reset() -> dict[str, Any]:
    """Restart only this owned session: fresh backend state, add-ons, browser storage.

    Artifacts from the old session are preserved. Returns a new session_id and HomeScreen.
    """
    async def operation():
        await runtime.stop()
        return await runtime.start()
    return await invoke(operation)


@mcp.tool()
async def sim_stop() -> dict[str, Any]:
    """Close this browser and owned backend. Preserve logs/screenshots. Idempotent."""
    return await invoke(runtime.stop)


@mcp.resource('mzd://guide')
def guide() -> str:
    """Installation, tool workflow, multiple-agent isolation and test limits."""
    return Path(__file__).with_name('MCP.md').read_text(encoding='utf-8')


@mcp.resource('mzd://status')
async def status_resource() -> str:
    """Current owned simulator state; does not start it."""
    return json.dumps(await sim_status(), ensure_ascii=False)


@mcp.prompt()
def test_tpms_warning() -> str:
    """A repeatable TPMS warning scenario against the original HMI."""
    return ("First call sim_doctor. If tpms_addon_present is false, report that the external "
            "TPMS workload is missing and test only receiver state; do not claim UI alerts passed. "
            "Otherwise call sim_start, sim_tpms(preset='normal'), then sim_goto(uia='system', "
            "context='HomeScreen'). Call sim_tpms(preset='low'), "
            "sim_wait(selector='.SbnCtrl', text='Front left', timeout_ms=10000), "
            "sim_screenshot(label='tpms-low') and sim_events. Verify 1.4 bar and the "
            "warning; collect artifacts. Finish with sim_stop. Report observed behavior "
            "and any browser pageerrors. Emulator success still needs on-car validation.")


if __name__ == '__main__':
    mcp.run(transport='stdio')
