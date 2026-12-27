@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" dashboard.py
if errorlevel 1 pause
