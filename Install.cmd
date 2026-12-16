@echo off
setlocal
cd /d "%~dp0"
set "ROOT=%LOCALAPPDATA%\Mage-VL-Cowork"
set "PY=%ROOT%\venv\Scripts\python.exe"
set "UV=uv.exe"
if exist "%ROOT%\uv.exe" set "UV=%ROOT%\uv.exe"
"%UV%" --version || (
  echo Install uv from https://docs.astral.sh/uv/ and reopen your terminal.
  exit /b 1
)
if not exist "%PY%" (
  "%UV%" venv --python 3.12 "%ROOT%\venv" || exit /b 1
)
"%PY%" -c "import sys; assert sys.version_info[:2] == (3,12), 'Expected Python 3.12 in the app environment'" || exit /b 1
"%UV%" pip install --python "%PY%" -r installer\requirements.txt || exit /b 1
"%PY%" -B -X utf8 -u -m installer %* || exit /b 1
"%PY%" -B -X utf8 -m unittest discover || exit /b 1
echo Setup checks passed.
