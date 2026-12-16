@echo off
setlocal

set "ACTION=install"
set "EXE_PATH="

:parse_args
if "%~1"=="" goto done_args
if /I "%~1"=="/disable" (
    set "ACTION=disable"
    shift
    goto parse_args
)
if /I "%~1"=="-disable" (
    set "ACTION=disable"
    shift
    goto parse_args
)
if /I "%~1"=="/remove" (
    set "ACTION=remove"
    shift
    goto parse_args
)
if /I "%~1"=="-remove" (
    set "ACTION=remove"
    shift
    goto parse_args
)
if /I "%~1"=="/check" (
    set "ACTION=check"
    shift
    goto parse_args
)
if /I "%~1"=="-check" (
    set "ACTION=check"
    shift
    goto parse_args
)
if /I "%~1"=="/?" goto usage
if /I "%~1"=="-h" goto usage
if /I "%~1"=="--help" goto usage
if not defined EXE_PATH (
    set "EXE_PATH=%~1"
    shift
    goto parse_args
)
shift
goto parse_args

:done_args
if not defined EXE_PATH (
    for %%I in ("%~dp0..\OneClickReminder.exe") do set "EXE_PATH=%%~fI"
)

set "TASK_NAME=OneClickReminder"

if /I "%ACTION%"=="disable" (
    echo Disabling scheduled task "%TASK_NAME%"...
    schtasks /change /tn "%TASK_NAME%" /disable
    exit /b %errorlevel%
)

if /I "%ACTION%"=="remove" (
    echo Removing scheduled task "%TASK_NAME%"...
    schtasks /delete /tn "%TASK_NAME%" /f
    exit /b %errorlevel%
)

if not exist "%EXE_PATH%" (
    echo ERROR: OneClickReminder.exe not found at "%EXE_PATH%"
    exit /b 1
)

if /I "%ACTION%"=="check" (
    start "" "%EXE_PATH%" --scheduled
    exit /b 0
)

echo Registering hourly check task "%TASK_NAME%"...
schtasks /create /tn "%TASK_NAME%" /tr "\"%EXE_PATH%\" --scheduled" /sc hourly /mo 1 /f
if errorlevel 1 (
    echo ERROR: Failed to create task "%TASK_NAME%".
    exit /b 1
)

echo.
echo Scheduled task "%TASK_NAME%" registered ^(checks every 1 hour^).
exit /b 0

:usage
echo Usage:
echo   %~nx0 [path\to\OneClickReminder.exe]   Install hourly check task
echo   %~nx0 /check                           Start OneClickReminder if not running
echo   %~nx0 /disable                         Disable hourly check task
echo   %~nx0 /remove                          Delete hourly check task
exit /b 0
