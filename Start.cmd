@echo off
setlocal
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\Mage-VL-Cowork\venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Run Install.cmd first.
  pause
  exit /b 1
)
"%PY%" -X utf8 -u -m open_skydive --open
if errorlevel 1 (
  pause
  exit /b 1
)
