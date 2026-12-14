@echo off
setlocal
set PYTHONUTF8=1
if "%~1"=="" (
  py -3 -B "%~dp0cunjin.py" --ask-key
) else (
  py -3 -B "%~dp0cunjin.py" --ask-key "%~f1"
)
if errorlevel 1 pause
