@echo off
rem Zero-install GUI launcher: put src on PYTHONPATH and open the window.
rem Double-click this file, or run: jot-gui.cmd
setlocal
set "PYTHONPATH=%~dp0src;%PYTHONPATH%"
python -m jot_todo gui
if errorlevel 1 pause
