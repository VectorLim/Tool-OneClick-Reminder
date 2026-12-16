$ErrorActionPreference = 'Stop'
$setup = Join-Path $PSScriptRoot '..\scripts\Register-OperatorLogon.ps1'
$exe = Join-Path $PSScriptRoot '..\dist\OneClickReminder.exe'
# Build the actual Task Scheduler definition without registering or disabling a task.
$task = & $setup -ExePath $exe -WhatIf
$logon = @($task.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger' })
$hourly = @($task.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskTimeTrigger' })
if ($logon.Count -ne 1 -or $hourly.Count -ne 1 -or $hourly[0].Repetition.Interval -ne 'PT1H' -or
    $hourly[0].Repetition.Duration -or !$task.Settings.Enabled -or $task.Settings.MultipleInstances -ne 'IgnoreNew' -or
    $task.Principal.LogonType -ne 'Interactive' -or $task.Actions.Arguments -notlike '*-Check -ExePath*') {
    throw 'Expected an enabled interactive logon and hourly task with no end date.'
}
& $setup -Disable -WhatIf
& $setup -Check -ExePath $exe -WhatIf

# A running instance must short-circuit even before the EXE path is accessed.
$instance = [Threading.Mutex]::new($false, 'Local\OneClickReminder')
try {
    & $setup -Check -ExePath (Join-Path $PSScriptRoot 'absent.exe') -WhatIf
}
finally { $instance.Dispose() }
# Exercise installation with a fake registration and event channel, without changing Windows.
function Register-ScheduledTask { param($TaskName, $TaskPath, $InputObject, [switch]$Force) }
function Get-WinEvent {
    param($ListLog)
    if ($ListLog -ne 'Microsoft-Windows-TaskScheduler/Operational') { throw 'Wrong channel' }
    return $channel
}
$channel = [pscustomobject]@{ IsEnabled = $false; Saves = 0 }
$channel | Add-Member ScriptMethod SaveChanges { $this.Saves++ }
& $setup -ExePath $exe -WhatIf
if ($channel.IsEnabled -or $channel.Saves) { throw 'WhatIf changed history.' }
& $setup -ExePath $exe -Confirm:$false
& $setup -ExePath $exe -Confirm:$false
if (!$channel.IsEnabled -or $channel.Saves -ne 1) { throw 'Expected history enabled exactly once.' }
Write-Host 'Operator task checks passed.'
