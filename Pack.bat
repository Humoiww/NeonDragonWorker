@echo off
call "%~dp0Run.bat" scripts/package.py
if errorlevel 1 pause
