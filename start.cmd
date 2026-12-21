@echo off
cd /d "%~dp0"
python install.py --check
if errorlevel 1 exit /b 1
call npm --prefix app run dev
