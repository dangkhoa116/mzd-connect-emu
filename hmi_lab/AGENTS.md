# Testing the Mazda Connect simulator as an agent

Use the MCP tools described in [MCP.md](MCP.md) for interactive agent tests.
`mcp_server.py` uses stdio and owns a private backend/browser per server process.
It starts lazily: `sim_doctor` → `sim_start` → test → `sim_stop`.

- Prefer `sim_wait` with app/context, visible selector or text to arbitrary sleeps.
- `sim_goto` sets up a screen; `sim_commander` and `sim_click` exercise actual input.
- Capture `sim_screenshot` and `sim_events` for review. Failures also save artifacts.
- Use `sim_reset` for new backend state and fresh browser storage between scenarios.
- Different agents need different MCP processes; the direct `/api/goto` API broadcasts
  to every browser attached to that backend. Editing source in parallel also needs
  different checkouts/worktrees, since MCP isolates runtime state, not source files.
- The owner's HMI lives in gitignored `rootfs/`. If missing, run protocol-only checks
  and report that OEM behavior was not tested. Never add `rootfs/` or `out/` to Git.

Validation from repository root:

```sh
python -m unittest discover -s hmi_lab -p 'test_workbench.py' -v
python hmi_lab/check_mcp.py --protocol-only
python hmi_lab/check_mcp.py  # requires original HMI and Chromium; real MCP stdio + two instances
```

The full check includes lifecycle, real add-on navigation, synthetic TPMS state
(and UI alerts when the external workload is supplied), images,
event cursors, diagnostics and multi-instance isolation. After those checks pass,
repeat relevant existing HMI checks only if the change affects behavior they cover.
For API examples and limitations, see [DEV.md](DEV.md) and [README.md](README.md).
