@echo off
setlocal
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" "%~dp0manage.py"
) else (
    where.exe py.exe >nul 2>nul
    if errorlevel 1 (
        python.exe "%~dp0manage.py"
    ) else (
        py.exe -3 "%~dp0manage.py"
    )
)
if errorlevel 1 pause
