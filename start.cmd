@echo off
setlocal
cd /d "%~dp0"
if not exist build\hunter_v4.dll call setup.cmd
if not exist build\hunter_v4.dll (pause & exit /b 1)
echo Ouvre http://127.0.0.1:8765 pour utiliser BiomeHunter.
python hunt.py serve
if errorlevel 1 pause
