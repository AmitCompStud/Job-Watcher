@echo off
rem Double-click to open Job Watcher on this computer AND on your phone (same Wi-Fi).
rem The console window prints a secret link for your phone. Don't share it.
cd /d "%~dp0"
py ui.py --lan
if errorlevel 1 pause
