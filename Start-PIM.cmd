@echo off
cd /d "%~dp0"
python -B pim.py
if errorlevel 1 pause
