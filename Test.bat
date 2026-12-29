@echo off
call "%~dp0Run.bat" -m unittest discover -s tests -v
if errorlevel 1 pause
