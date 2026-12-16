<#
.SYNOPSIS
Safely stops running OneClickReminder.exe instances.

.DESCRIPTION
Waits briefly for a graceful exit (so an in-progress log write can finish), then
terminates any remaining OneClickReminder process by PID.

.EXAMPLE
.\scripts\Stop-OneClickReminder.ps1

.EXAMPLE
.\scripts\Stop-OneClickReminder.ps1 -TimeoutSeconds 3
#>
param(
    [int] $TimeoutSeconds = 5,
    [switch] $Force
)

$ErrorActionPreference = 'Stop'
$processes = @(Get-Process -Name 'OneClickReminder' -ErrorAction SilentlyContinue)
if ($processes.Count -eq 0) {
    Write-Host 'OneClickReminder is not running.' -ForegroundColor Yellow
    return
}

foreach ($proc in $processes) {
    if (-not $Force -and $proc.MainWindowHandle -ne [IntPtr]::Zero) {
        [void]$proc.CloseMainWindow()
    }
}

if (-not $Force -and $TimeoutSeconds -gt 0) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline -and ($processes | Where-Object { -not $_.HasExited })) {
        Start-Sleep -Milliseconds 200
    }
}

foreach ($proc in $processes) {
    $proc.Refresh()
    if ($proc.HasExited) {
        Write-Host "Stopped OneClickReminder (PID $($proc.Id)) gracefully." -ForegroundColor Green
        continue
    }
    Stop-Process -Id $proc.Id -Force
    $proc.WaitForExit(3000) | Out-Null
    Write-Host "Force-stopped OneClickReminder (PID $($proc.Id))." -ForegroundColor Yellow
}
