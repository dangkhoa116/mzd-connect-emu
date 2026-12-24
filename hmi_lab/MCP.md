# Agent access through MCP

**Mode: Chromium HMI lab + mock MMUI.** These tools belong to the fast browser
lab in `mzd-connect-emu`; they do not control the original ARM Opera or the
native-service system guest. Those existing launchers and fidelity boundaries
remain documented in `docs/SETUP.md` and `docs/SOFTWARE-SYSTEM.md`.


The stdio MCP server gives an agent a private copy of the simulator: a backend,
five loopback ports, and a headless Chromium window showing the owner's original
800×480 HMI. Agents do not need to operate the workbench or write Playwright code.
It uses the official Python MCP SDK. Importing/initializing the server does not
start the simulator; `sim_start` does.

## Install once

From the repository root, with Python 3.11+ (3.12 recommended):

```sh
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows: .venv\Scripts\activate
python -m pip install -r hmi_lab/requirements-mcp.txt
python -m playwright install chromium
python hmi_lab/setup_gui.py /path/to/jci-full.tar
```

Set `CMU_FIRMWARE_ROOT` to the existing firmware root, or keep the HMI under
`hmi_lab/rootfs/` (gitignored). The MCP server reports a
setup error if it is missing; it does not substitute a test double. On Linux,
Playwright may need system libraries (`python -m playwright install-deps chromium`).
An installed Chromium is also detected, or set `CHROMIUM_PATH` explicitly.

## Connect an agent

MCP client configuration with absolute paths (use `.venv/Scripts/python.exe` on Windows):

```json
{
  "mcpServers": {
    "mzd-connect": {
      "command": "/absolute/repo/.venv/bin/python",
      "args": ["/absolute/repo/hmi_lab/mcp_server.py"],
      "env": {"CMU_FIRMWARE_ROOT": "/absolute/path/to/firmware"}
    }
  }
}
```

The client's tool-call timeout should be at least **90 seconds**. Initial boot,
reload and reset can take 20–45 seconds because the OEM GUI waits for startup
settings. The transport is stdio: there is no public HTTP MCP endpoint or service
to provision. The backend remains bound to loopback.

## Smallest useful workflow

1. `sim_doctor()` — check HMI/browser prerequisites, no process launch.
2. `sim_start()` — boot and await usable HomeScreen; get session ID and URL.
3. `sim_goto(uia="system", context="Applications")` — set up a screen.
4. `sim_click(text="Dev Hello")` — interact with the real add-on.
5. `sim_wait(selector=".helloPanel", text="Dev Hello")` — assert visible state.
6. `sim_screenshot(label="hello")` — image content plus saved PNG path.
7. `sim_events(since=0, limit=50)` — inspect socket round trips.
8. `sim_stop()` — close only this session's processes.

The TPMS application is an **external optional workload**. Set `CMU_TPMS_ROOT`
to its `tpms/` folder (containing `hmi/` and `install/tpms-loader.js`).
`sim_doctor` reports `tpms_addon_present`. Receiver state tools work without
it, but TPMS screen/notification checks require it.

For a TPMS warning when the workload is present: start, `sim_tpms(preset="normal")`, go Home, then
`sim_tpms(preset="low")`, `sim_wait(selector=".SbnCtrl", text="Front left")`, and
screenshot. The MCP prompt `test_tpms_warning` contains the same recipe.

## Tool contract

| Tool | Purpose |
|---|---|
| `sim_doctor` / `sim_start` / `sim_status` | Setup, lazy boot, current app/context/visible text/readiness/errors |
| `sim_goto` | Direct context setup, e.g. `system/Applications`; bypasses user navigation |
| `sim_commander` | OEM M/N rotary, directional keys, Enter, Back, Home; 1–20 steps |
| `sim_click` | Exactly one CSS selector or exact text; target must be unique/visible |
| `sim_wait` | Wait for readiness and all supplied app/context/visible selector/text conditions |
| `sim_screenshot` | Actual HMI PNG returned as MCP image plus artifact path |
| `sim_events` | Both socket directions, bounded 1–200 rows, explicit `since`/`next` cursor |
| `sim_set_vehicle` | Speed/RPM/fuel/GPS add-on feed; dispatches `mzd:vehicle` |
| `sim_tpms` | normal/low/hot/offline/empty presets, or an explicit receiver frame |
| `sim_radio` | Tune synthetic FM in MHz |
| `sim_set_addon` | Session-local switch + reload; manifest files stay unchanged |
| `sim_send` | Advanced MMUI/DBAPI/AppSDK message injection |
| `sim_reset` | New backend and fresh browser storage; returns new session ID |
| `sim_stop` | Idempotent cleanup; logs/screenshots remain |

`mzd://guide` exposes this guide; `mzd://status` exposes current state without
starting anything. Tool errors include the current screen, a failure screenshot
and backend log path when available. Bad arguments are MCP errors. Waits time out
with diagnostics instead of silently returning success.

Call `sim_wait` for observable results after injecting data; TPMS polls are
asynchronous. Commander/click wait through normal OEM transitions. The OEM may
consume the first rotary action just to enable Commander focus. Rotation stops
at the ends of the Home wheel; it does not wrap. To test navigation, use
Commander/click rather than `sim_goto`.

## Multiple agents and repeatability

Each **MCP server process** owns one isolated instance. Independently launched
MCP servers can run together without changing each other's screen, TPMS/radio
state, add-on overrides or browser storage. Calls on one server are serialized;
clients deliberately sharing that server share its session. Give each independent
agent its own MCP process. Source add-on files and `rootfs` belong to the checkout;
use different checkouts/worktrees when agents also edit code in parallel.

There is no automatic reload in the agent browser: tests get stable pages.
`sim_set_addon` reloads explicitly; `sim_reset` picks up source changes with clean
state. Every new session gets its own `hmi_lab/out/agents/<session_id>/` artifacts,
including backend.log and labelled PNGs. They remain after stop and are gitignored.
Disconnecting the MCP client closes its owned backend and browser.

The interactive workbench/default ports are unchanged. `MZD_SIM_PORT_BASE` is an
internal backend option for the five dedicated ports; socket configuration and
TPMS command URLs are adapted **while serving**, never in the original HMI files.

## Verify

```sh
python -m unittest discover -s hmi_lab -p 'test_workbench.py' -v
python hmi_lab/check_mcp.py --protocol-only # real stdio handshake, schema, resources; no rootfs/browser
python hmi_lab/check_mcp.py                 # real MCP tools + two isolated OEM HMI instances
```

Checks use actual MCP messages through subprocess stdio. The full run requires
the original HMI and Chromium; it checks HMI navigation, synthetic TPMS state (plus UI when the external workload is supplied), image content,
error artifacts, isolation and cleanup. Existing HMI regression scripts still
apply. OEM HMI success does not emulate CarPlay video, native navigation or car
hardware. Vehicle/GPS values are an add-on feed, not guessed OEM DBAPI responses.
