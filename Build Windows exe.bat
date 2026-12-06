@echo off
rem Builds a standalone "Minibrands Real TV Flasher.exe" (no Python needed to run it).
rem Result: dist\Minibrands Real TV Flasher\Minibrands Real TV Flasher.exe  (keep the whole folder together)
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
echo Installing build tools...
%PY% -m pip install -q -r requirements.txt pyinstaller || goto :fail
echo Building (takes a minute or two)...
%PY% -m PyInstaller --noconfirm --clean minibrands.spec || goto :fail
echo.
echo Done! Open: dist\Minibrands Real TV Flasher\Minibrands Real TV Flasher.exe
explorer "dist\Minibrands Real TV Flasher"
pause
exit /b 0
:fail
echo.
echo Build failed - scroll up for the error.
pause
exit /b 1
