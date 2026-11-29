@echo off
rem FansCut, portable: everything it needs is in this folder.
rem Settings and data live in the "config" folder next to this file.
setlocal
set "HERE=%~dp0"
set "PATH=%HERE%ffmpeg;%PATH%"
set "FANSCUT_CONFIG=%HERE%config\config.yaml"
set "FANSCUT_DATA_DIR=%HERE%config\data"
if not exist "%HERE%config" mkdir "%HERE%config"
echo FansCut is starting on http://127.0.0.1:6464 (close this window to stop it).
start "" /b cmd /c "timeout /t 5 /nobreak >nul & start http://127.0.0.1:6464"
"%HERE%python\python.exe" -I -m fanscut %*
echo.
echo FansCut stopped.
pause
