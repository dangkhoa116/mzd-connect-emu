@echo off
setlocal
set "CMU_TCG_LAZY=1"
set "CMU_TCG_IO=1"
set "CMU_TCG_LOOKUP=1"
if not defined CMU_FAST_DISK set "CMU_FAST_DISK=1"
"%~dp0desk.cmd" %*
