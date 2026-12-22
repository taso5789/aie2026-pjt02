@echo off
setlocal
set "CHECK=import sys, tkinter as tk; assert sys.version_info >= (3, 11); tk.Tcl()"
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" -c "%CHECK%" >nul 2>&1 && goto venv
)
py.exe -3 -c "%CHECK%" >nul 2>&1 && goto launcher
if exist "%USERPROFILE%\miniconda3\python.exe" (
    "%USERPROFILE%\miniconda3\python.exe" -c "%CHECK%" >nul 2>&1 && goto conda
)
python.exe -c "%CHECK%" >nul 2>&1 && goto default
echo Python 3.11+ with Tkinter is required. See OPERATIONS.md.
pause
exit /b 1
:venv
"%~dp0.venv\Scripts\python.exe" "%~dp0manage.py" %*
goto done
:launcher
py.exe -3 "%~dp0manage.py" %*
goto done
:conda
"%USERPROFILE%\miniconda3\python.exe" "%~dp0manage.py" %*
goto done
:default
python.exe "%~dp0manage.py" %*
:done
if errorlevel 1 pause
