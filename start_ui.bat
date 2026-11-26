@echo off
rem Double-click to open Job Watcher in your browser (this computer only).
cd /d "%~dp0"
py ui.py %*
if errorlevel 1 pause
