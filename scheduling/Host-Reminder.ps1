param([switch]$Install)

$ErrorActionPreference = 'Stop'
$folder = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$exe = Join-Path $folder 'OneClickReminder.exe'
if ($Install) {
    $minutes = (Read-Host 'Check every how many minutes? [30]').Trim()
    if (!$minutes) { $minutes = '30' }
    if ($minutes -notmatch '^[0-9]{1,5}$' -or [int]$minutes -lt 1 -or [int]$minutes -gt 44640) {
        throw 'Enter a whole number of minutes from 1 to 44640.'
    }
    $setup = Start-Process -FilePath $exe -WorkingDirectory $folder -ArgumentList '--install', $minutes -Wait -PassThru
    if ($setup.ExitCode -ne 0) {
        throw "Reminder task registration failed (exit $($setup.ExitCode))."
    }
}
Start-Process -FilePath $exe -WorkingDirectory $folder -ArgumentList '--check'
