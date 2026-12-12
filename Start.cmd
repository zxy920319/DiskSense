@echo off
cd /d "%~dp0"
python -B -E -s -X utf8 start.py
if errorlevel 1 pause
