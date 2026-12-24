@echo off
rem Start the HMI simulator workbench (the embedded HMI stays 800x480).
cd /d "%~dp0"
if not defined CMU_FIRMWARE_ROOT if not exist rootfs\jci\gui\index.html (
  echo Set CMU_FIRMWARE_ROOT or run: python setup_gui.py path\to\jci-full.tar
  exit /b 1
)
start "fake MMUI" python fake_mmui.py --carplay
timeout /t 2 >nul
start msedge --app=http://127.0.0.1:8800/simulator/ --window-size=1320,1000
