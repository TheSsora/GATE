@echo off
chcp 65001 > nul

cd /d "%~dp0"

if exist "main.py" (
    python main.py
) else (
    echo [ERROR] main.py not found
    pause
    exit /b 1
)
