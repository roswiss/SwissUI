@echo off
rem Starts the SwissUI editor on port 5179 (the default start.cmd uses 5178).
cd /d "%~dp0"
echo SwissUI: http://127.0.0.1:5179/
call npm --prefix app run dev -- --port 5179 --strictPort
pause
