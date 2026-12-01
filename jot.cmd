@echo off
rem Zero-install launcher: put src on PYTHONPATH and run jot.
rem   jot.cmd add "write report" --ddl 4h
rem To get a global "jot" command instead, run once:
rem   python -m pip install -e .
setlocal
set "PYTHONPATH=%~dp0src;%PYTHONPATH%"
python -m jot_todo %*
