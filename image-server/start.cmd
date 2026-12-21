@echo off
rem Startet ComfyUI (nur localhost) und den SwissUI Bild-Server (LAN, Port 8790).
rem Eingerichtet durch install.ps1 (SWISSUI_IMAGE_HOME, Standard C:\SwissUI-Image).
setlocal
if "%SWISSUI_IMAGE_HOME%"=="" set SWISSUI_IMAGE_HOME=C:\SwissUI-Image
set PY=%SWISSUI_IMAGE_HOME%\venv\Scripts\python.exe
rem --disable-pinned-memory und --vram-headroom: Bildmodell und BiRefNet passen so zusammen in 12 GB VRAM und 16 GB RAM
start "ComfyUI" /min "%PY%" "%SWISSUI_IMAGE_HOME%\ComfyUI\main.py" --listen 127.0.0.1 --port 8188 --extra-model-paths-config "%SWISSUI_IMAGE_HOME%\extra_model_paths.yaml" --disable-auto-launch --vram-headroom 3.5 --disable-pinned-memory
"%PY%" "%~dp0server.py" --port 8790
