@echo off
setlocal
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -File "%~dp0Host-Reminder.ps1" -Install
if errorlevel 1 (
    echo Reminder setup failed. See the error above.
    pause
    exit /b 1
)
