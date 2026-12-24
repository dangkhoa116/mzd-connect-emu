# HMI lab development

Agent testing starts with [MCP.md](MCP.md); interactive use with [README.md](README.md).
Use `addons/hello/` as the ES5 template. Put an `addon.json` with `js` and `css`
arrays in each add-on folder. The optional developer hook loads them alongside
the owner's GUI. No GUI source file is modified on disk.

- Write car-bound add-ons in ES5 with XMLHttpRequest and Opera CSS prefixes.
- Use original HMI framework/control APIs. The mock backend handles a limited
  event set; unsupported hardware actions produce a simulator note.
- Workbench auto-reload watches add-on JS/CSS/manifest changes. MCP browsers
  stay stable until an explicit reload/reset.
- `/api/goto` broadcasts to every GUI attached to one backend. Independent
  agents should use different MCP server processes.
- `/api/events` retains incoming-only cursors; `?direction=all` opts into both
  socket directions. MCP event reads add bounded pagination.
- An external TPMS app is optional. Set `CMU_TPMS_ROOT`; never vendor the app,
  proprietary firmware, fonts or libraries into this repo as test inputs.

Validate with the unit and MCP protocol checks documented in MCP.md. Full MCP
checks require the owner's HMI and Chromium. Report this mode as Chromium/mock
MMUI, not original ARM Opera or physical-car validation.
