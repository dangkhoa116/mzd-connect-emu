@echo off
setlocal
set "CMU_TCG_LAZY=1"
set "CMU_TCG_IO=1"
set "CMU_TCG_LOOKUP=1"
"%~dp0desk.cmd" %*
