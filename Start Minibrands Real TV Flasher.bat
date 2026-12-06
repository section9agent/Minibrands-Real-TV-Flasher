@echo off
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
echo Installing/checking requirements...
%PY% -m pip install -q -r requirements.txt
%PY% app.py
pause
