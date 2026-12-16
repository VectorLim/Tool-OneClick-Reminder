<#
.SYNOPSIS
Searches all readable Windows Event Logs for a machine log message.

.EXAMPLE
.\Test-WindowsEventLog.ps1 -At '2026-12-04 08:40:16'

.EXAMPLE
.\Test-WindowsEventLog.ps1 -ComputerName 172.21.206.144 -At '2026-12-04 08:40:16' -Pattern 'Feeder Loaded'
#>
param(
    [Parameter(Mandatory)] [datetime] $At,
    [string] $Pattern = 'Feeder Loaded (1011)',
    [int] $WindowMinutes = 2,
    [string] $ComputerName = $env:COMPUTERNAME
)

$ErrorActionPreference = 'Stop'
$start = $At.AddMinutes(-$WindowMinutes)
$end = $At.AddMinutes($WindowMinutes)
$skipped = [Collections.Generic.List[string]]::new()
$found = 0

foreach ($log in Get-WinEvent -ComputerName $ComputerName -ListLog * -ErrorAction SilentlyContinue |
        Where-Object { $_.IsEnabled -and $_.RecordCount -gt 0 }) {
    try {
        $events = Get-WinEvent -ComputerName $ComputerName -FilterHashtable @{
            LogName = $log.LogName; StartTime = $start; EndTime = $end
        } -ErrorAction Stop
    }
    catch {
        if ($_.FullyQualifiedErrorId -like 'NoMatchingEventsFound*') { continue }
        # Some logs fail only while rendering messages; raw XML still holds the event data.
        $range = "*[System[TimeCreated[@SystemTime>='{0:o}' and @SystemTime<='{1:o}']]]" -f $start.ToUniversalTime(), $end.ToUniversalTime()
        $xml = wevtutil qe $log.LogName "/q:$range" /f:xml "/r:$ComputerName" 2>&1
        if ($LASTEXITCODE -ne 0) { $skipped.Add("$($log.LogName): $($_.Exception.Message); raw XML: $xml"); continue }
        foreach ($raw in ($xml -join "`n") -split '(?=<Event )' | Where-Object { $_.Contains($Pattern) }) {
            $found++
            "LogName: $($log.LogName) (raw XML; message text unavailable)"
            $raw
            ''
        }
        continue
    }

    foreach ($event in $events) {
        # The raw XML includes EventData even when the provider has no message template.
        if (-not $event.ToXml().Contains($Pattern) -and -not "$($event.Message)".Contains($Pattern)) { continue }
        $found++
        [pscustomobject]@{
            TimeCreated = $event.TimeCreated
            LogName = $event.LogName
            Provider = $event.ProviderName
            EventId = $event.Id
            RecordId = $event.RecordId
            Message = $event.Message
        } | Format-List
        $event.ToXml()
        ''
    }
}

if ($found -eq 0) {
    Write-Host "No readable event between $start and $end contains '$Pattern'." -ForegroundColor Yellow
}
if ($skipped.Count -gt 0) {
    Write-Host "Logs not checked (access errors need administrator; other errors are log-specific):" -ForegroundColor Yellow
    $skipped | ForEach-Object { Write-Host "  $_" }
}
