@echo off
setlocal
rem Disposable sessions. Keep the regular Desk card separate.
set "CMU_HOME_CACHE=1"
if not defined CMU_MTTCG set "CMU_MTTCG=1"
"%~dp0desk-fast.cmd" %*
