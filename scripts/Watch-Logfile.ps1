<#
.SYNOPSIS
Follows the newest machine log and shows how late each line becomes readable.

.EXAMPLE
.\Watch-Logfile.ps1
#>
param(
    [string] $Directory = '\\172.21.206.144\d$\MachineControl\Winnt\Data\Logfile',
    [string] $FilePattern = 'SpecialMaterialManagerAUTOLOG_*.LOG',
    [string] $FileRegex = '^SpecialMaterialManagerAUTOLOG_\d{14}\.LOG$',
    [ValidateSet('name', 'lastWrite')] [string] $SelectLatestBy = 'name',
    [string] $Highlight = 'Feeder Loaded (1011)',
    [int] $PollMs = 200
)

$ErrorActionPreference = 'Stop'

function Get-LatestLog {
    $files = Get-ChildItem -LiteralPath $Directory -Filter $FilePattern -File
    if ($FileRegex) { $files = $files | Where-Object { $_.Name -match $FileRegex } }
    if ($SelectLatestBy -eq 'lastWrite') { $files | Sort-Object LastWriteTimeUtc, Name | Select-Object -Last 1 }
    else { $files | Sort-Object Name | Select-Object -Last 1 }
}

if (-not (Test-Path -LiteralPath $Directory)) { throw "Folder not reachable: $Directory" }

$path = $null
$position = 0L
$partial = ''
$firstFile = $true
while ($true) {
    $latest = Get-LatestLog
    if (-not $latest) {
        if ($firstFile) {
            Write-Host "No file matching '$FilePattern' found. Newest files present:" -ForegroundColor Yellow
            Get-ChildItem -LiteralPath $Directory | Sort-Object LastWriteTime | Select-Object -Last 5 Name, Length, LastWriteTime
            return
        }
        Write-Host "No file matching '$FilePattern'; retrying." -ForegroundColor Yellow
        Start-Sleep -Milliseconds $PollMs
        continue
    }
    if ($latest.FullName -ne $path) {
        $path = $latest.FullName
        $position = if ($firstFile) { [long]$latest.Length } else { 0L }
        $partial = ''
        $firstFile = $false
        Write-Host "Following $path - slot in a feeder now. Ctrl+C to stop." -ForegroundColor Cyan
    }

    $stream = $null
    $reader = $null
    try {
        # Do not keep the handle open between polls: some machines open each write exclusively.
        $stream = New-Object IO.FileStream $path, 'Open', 'Read', ([IO.FileShare]'ReadWrite, Delete')
        if ($stream.Length -lt $position) { $position = 0L; $partial = '' }
        $stream.Position = $position
        $reader = New-Object IO.StreamReader $stream
        $text = $reader.ReadToEnd()
        $position = $stream.Position

        $lines = ($partial + $text) -split "`n", 0, 'SimpleMatch'
        $partial = $lines[-1]
        for ($i = 0; $i -lt $lines.Count - 1; $i++) {
            $line = $lines[$i].TrimEnd("`r")
            $seen = Get-Date
            $delay = ''
            if ($line -match '^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})') {
                $written = [datetime]::ParseExact($Matches[1], 'yyyy-MM-dd HH:mm:ss', $null)
                $delay = '{0,6:N1}s' -f ($seen - $written).TotalSeconds
            }
            $color = if ($line.Contains($Highlight)) { 'Green' } else { 'Gray' }
            Write-Host ('{0:HH:mm:ss.fff} {1,7} | {2}' -f $seen, $delay, $line) -ForegroundColor $color
        }
    }
    catch [IO.IOException] {
        Write-Host "Temporarily unable to read $path; will retry: $($_.Exception.Message)" -ForegroundColor Yellow
    }
    catch [UnauthorizedAccessException] {
        Write-Host "Access denied to $path; will retry: $($_.Exception.Message)" -ForegroundColor Yellow
    }
    finally {
        if ($reader) { $reader.Dispose() }
        elseif ($stream) { $stream.Dispose() }
    }
    Start-Sleep -Milliseconds $PollMs
}