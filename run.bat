@echo off
REM Double-click to start SubSync in your browser.
cd /d "%~dp0"
python -m subsync
if errorlevel 1 pause
