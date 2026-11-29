@echo off
rem Temporary name: jhd3197/marcarr release-reusable.yml@94527d5 hardcodes
rem -Launcher "Marcarr.bat" when building the installer. Remove this shim
rem once that workflow uses the app name.
call "%~dp0FansCut.bat" %*
