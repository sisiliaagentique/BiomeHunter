@echo off
setlocal
cd /d "%~dp0"
where gcc >nul 2>nul || if exist C:\msys64\ucrt64\bin\gcc.exe set "PATH=C:\msys64\ucrt64\bin;%PATH%"
python scripts\build.py
exit /b %errorlevel%
