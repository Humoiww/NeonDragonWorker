@echo off
call "%~dp0Run.bat" worker.py serve --open
if errorlevel 1 pause
