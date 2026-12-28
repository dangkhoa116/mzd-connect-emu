@echo off
rem Open the control desk (docs/DESK.md) from Windows. The first time: desk.cmd C:\path\FIRMWARE.up
rem CMU_WSL is the WSL distribution, CMU_WORK the work folder in it, CMU_QEMU_BUILD QEMU's folder.
setlocal
cd /d "%~dp0"
if not defined CMU_WORK set "CMU_WORK=$HOME/cmu"
set "PICK="
if defined CMU_WSL set "PICK=-d %CMU_WSL%"
set "CMU_UP=%~1"
set "WSLENV=%WSLENV%:CMU_UP/p:CMU_WORK:CMU_QEMU_BUILD:CMU_TCG_LAZY:CMU_TCG_IO:CMU_TCG_LOOKUP"
set "WSLENV=%WSLENV%:CMU_FAST_DISK:CMU_MTTCG:CMU_HOME_CACHE:CMU_GL"
wsl %PICK% -e bash -c "eval \"out=$CMU_WORK qemu=$CMU_QEMU_BUILD\"; [ -n \"$qemu\" ] && export CMU_QEMU_BUILD=\"$qemu\" || unset CMU_QEMU_BUILD; exec python3 scripts/desk.py --out \"$out\" ${CMU_UP:+--up \"$CMU_UP\"}"
if errorlevel 1 pause
