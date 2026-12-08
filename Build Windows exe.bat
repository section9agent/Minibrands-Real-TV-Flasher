@echo off
rem Builds a standalone "Mini Verse Real TV Flasher.exe" (no Python needed to run it).
rem Result: dist\Mini Verse Real TV Flasher\Mini Verse Real TV Flasher.exe  (keep the whole folder together)
rem Your "Tape Files" folder next to the exe (encodes, backups, dumps) is kept safe: it is moved aside
rem while PyInstaller rebuilds the app folder, then put back.
setlocal
cd /d "%~dp0"
set "APPDIR=dist\Mini Verse Real TV Flasher"
set "SAFE=_saved_tape_files"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)

echo Installing build tools...
%PY% -m pip install -q -r requirements.txt pyinstaller || goto :fail_nothing_moved

rem --- keep Tape Files safe -------------------------------------------------------------------------
if exist "%SAFE%\Tape Files\" (
  if exist "%APPDIR%\Tape Files\" (
    echo.
    echo Found a "Tape Files" folder in BOTH "%SAFE%" and the app folder, left over from an
    echo earlier build that was interrupted. Please merge them by hand, then run this again.
    echo Nothing was changed.
    pause
    exit /b 1
  )
  echo Found Tape Files saved by an earlier interrupted build - they will be put back after building.
) else if exist "%APPDIR%\Tape Files\" (
  echo Moving your Tape Files folder aside while building...
  if not exist "%SAFE%" mkdir "%SAFE%"
  move "%APPDIR%\Tape Files" "%SAFE%\" >nul
  if errorlevel 1 (
    echo.
    echo Could not move the Tape Files folder. Is the app still open, or a file in it?
    echo Close it and try again. Nothing was changed.
    pause
    exit /b 1
  )
)

echo Building (takes a minute or two)...
%PY% -m PyInstaller --noconfirm --clean miniverse.spec || goto :fail
call :restore
echo.
echo Done! Open: %APPDIR%\Mini Verse Real TV Flasher.exe
explorer "%APPDIR%"
pause
exit /b 0

:fail
call :restore
:fail_nothing_moved
echo.
echo Build failed - scroll up for the error.
pause
exit /b 1

rem --- put Tape Files back ---------------------------------------------------------------------------
:restore
if exist "%SAFE%\Tape Files\" (
  if not exist "%APPDIR%" mkdir "%APPDIR%"
  move "%SAFE%\Tape Files" "%APPDIR%\" >nul
  if errorlevel 1 (
    echo.
    echo WARNING: could not put Tape Files back. It is safe in "%SAFE%\Tape Files" - move it next to the exe.
  ) else (
    rmdir "%SAFE%" 2>nul
    echo Your Tape Files folder is back next to the exe.
  )
)
exit /b 0
