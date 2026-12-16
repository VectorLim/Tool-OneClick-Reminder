[CmdletBinding(SupportsShouldProcess, DefaultParameterSetName='Install')]
param(
    [Parameter(ParameterSetName='Install', Position=0)]
    [Parameter(ParameterSetName='Check')]
    [string] $ExePath,
    [Parameter(ParameterSetName='Disable', Mandatory)]
    [switch] $Disable,
    [Parameter(ParameterSetName='Check', Mandatory)]
    [switch] $Check
)

$ErrorActionPreference = 'Stop'
$scriptPath = $MyInvocation.MyCommand.Path
$scriptDir = Split-Path -Parent $scriptPath
if (!$ExePath) {
    $ExePath = Join-Path $scriptDir '..\OneClickReminder.exe'
}

$operator = [System.Security.Principal.WindowsIdentity]::GetCurrent()
$taskName = 'OneClickReminder-' + $operator.User.Value
$hasScheduledTasksCmdlets = $null -ne (Get-Command Register-ScheduledTask -ErrorAction SilentlyContinue)

if ($Disable) {
    if ($PSCmdlet.ShouldProcess($taskName, 'Disable logon and hourly checks')) {
        if ($hasScheduledTasksCmdlets) {
            Disable-ScheduledTask -TaskPath '\' -TaskName $taskName
        }
        else {
            $service = New-Object -ComObject Schedule.Service
            $service.Connect()
            $existing = $service.GetFolder('\').GetTask($taskName)
            $existing.Enabled = $false
        }
    }
    return
}

if ($Check) {
    # Match the app's session-local single-instance guard, including manual starts.
    # Use OpenExisting for compatibility with Windows 7 / PowerShell 2.0 (.NET 2.0/3.5).
    $instance = $null
    try {
        $instance = [Threading.Mutex]::OpenExisting('Local\OneClickReminder')
    }
    catch [Threading.WaitHandleCannotBeOpenedException] {
        $instance = $null
    }
    if ($null -ne $instance) {
        $instance.Close()
        Write-Verbose 'OneClick Reminder is already running.'
        return
    }
}

$exe = Get-Item -LiteralPath $ExePath
if ($exe.PSIsContainer -or $exe.Extension -ne '.exe') {
    throw 'Provide the path to the published OneClickReminder.exe.'
}

if ($Check) {
    if ($PSCmdlet.ShouldProcess($exe.FullName, 'Start missing reminder')) {
        Start-Process -FilePath $exe.FullName -WorkingDirectory $exe.Directory.FullName -ArgumentList '--scheduled' -WindowStyle Hidden
    }
    return
}

$arguments = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}" -Check -ExePath "{1}"' -f $scriptPath, $exe.FullName
$description = 'Check OneClick Reminder at operator logon and every hour. Start it only when missing.'
$powershellExe = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"

if ($hasScheduledTasksCmdlets) {
    $action = New-ScheduledTaskAction -Execute $powershellExe -Argument $arguments -WorkingDirectory $exe.Directory.FullName
    $triggers = @(
        New-ScheduledTaskTrigger -AtLogOn -User $operator.Name
        New-ScheduledTaskTrigger -Once -At (Get-Date).AddHours(1) -RepetitionInterval ([TimeSpan]::FromHours(1))
    )
    $principal = New-ScheduledTaskPrincipal -UserId $operator.Name -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    $task = New-ScheduledTask -Action $action -Trigger $triggers -Principal $principal -Settings $settings `
        -Description $description
}
else {
    $service = New-Object -ComObject Schedule.Service
    $service.Connect()
    $task = $service.NewTask(0)
    $task.RegistrationInfo.Description = $description
    $task.Principal.UserId = $operator.Name
    $task.Principal.LogonType = 3 # TASK_LOGON_INTERACTIVE_TOKEN
    $task.Principal.RunLevel = 0  # TASK_RUNLEVEL_LUA (Limited)
    $task.Settings.Enabled = $true
    $task.Settings.ExecutionTimeLimit = 'PT0S'
    $task.Settings.MultipleInstances = 2 # TASK_INSTANCES_IGNORE_NEW
    $task.Settings.DisallowStartIfOnBatteries = $false
    $task.Settings.StopIfGoingOnBatteries = $false

    $logonTrigger = $task.Triggers.Create(9) # TASK_TRIGGER_LOGON
    $logonTrigger.UserId = $operator.Name
    $hourlyTrigger = $task.Triggers.Create(1) # TASK_TRIGGER_TIME
    $hourlyTrigger.StartBoundary = (Get-Date).AddHours(1).ToString('yyyy-MM-ddTHH:mm:ss')
    $hourlyTrigger.Repetition.Interval = 'PT1H'

    $action = $task.Actions.Create(0) # TASK_ACTION_EXEC
    $action.Path = $powershellExe
    $action.Arguments = $arguments
    $action.WorkingDirectory = $exe.Directory.FullName
}

if ($PSCmdlet.ShouldProcess($taskName, 'Install logon and hourly checks and enable machine-wide Task Scheduler history')) {
    if ($hasScheduledTasksCmdlets) {
        Register-ScheduledTask -TaskName $taskName -TaskPath '\' -InputObject $task -Force
    }
    else {
        $service.GetFolder('\').RegisterTaskDefinition($taskName, $task, 6, $operator.Name, $null, 3) | Out-Null
    }
    try {
        $historyLog = Get-WinEvent -ListLog 'Microsoft-Windows-TaskScheduler/Operational'
        if (!$historyLog.IsEnabled) {
            $historyLog.IsEnabled = $true
            $historyLog.SaveChanges()
        }
    }
    catch {
        Write-Warning "Task installed, but history could not be enabled. As administrator, select Enable All Tasks History in Task Scheduler. $($_.Exception.Message)"
    }
}
elseif ($WhatIfPreference) {
    $task
}
