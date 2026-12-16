$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$temp = [IO.Path]::GetTempPath()
$root = Join-Path $temp ('OneClickPackage-' + [guid]::NewGuid())
$null = New-Item -ItemType Directory -Path $root
try {
    $script = Join-Path $root 'Package.ps1'
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot '..\Package.ps1') -Destination $script
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot '..\Select-MachineProfile.ps1') -Destination $root
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot '..\Publish.ps1') -Destination $root
    $answers = [Collections.Generic.Queue[string]]::new()
    function Read-Host($Prompt) { return $answers.Dequeue() }
    $common = @('OneClickReminder.exe', 'KillOneClickReminder.exe', 'README.md',
        'scripts/Register-OperatorLogon.ps1', 'scripts/Register-OperatorLogon.cmd')
    foreach ($file in $common + @('tasks/example.dll', 'tasks/unused.dll', 'machines/Press A/stale.json')) {
        $null = New-Item -Path (Join-Path $root "dist/$file") -ItemType File -Force -Value '{}'
    }
    $profile = Join-Path $root 'machines/Press A/main.json'
    $null = New-Item -Path $profile -ItemType File -Force -Value '{"tasks":[{"checker":"example"}]}'
    $null = New-Item -Path (Join-Path $root 'machines/Press A/sub/extra.json') -ItemType File -Force -Value '{"tasks":[{"checker":"unused.dll"}]}'
    $null = New-Item -Path (Join-Path $root 'machines/Press B/other.json') -ItemType File -Force -Value '{}'
    $answers.Enqueue('Q')
    & (Join-Path $root 'Publish.ps1') -Dotnet 'must-not-run.exe'
    $answers.Enqueue('q')
    & $script
    if (Test-Path (Join-Path $root 'bin')) { throw 'Cancel produced build output.' }
    foreach ($answer in '0', 'does not exist', 'extra', '', 'MAIN', '1') { $answers.Enqueue($answer) }
    & $script
    if ($answers.Count) { throw 'Menu did not handle search or reset.' }
    $zip = Join-Path $root 'bin/OneClickReminder-Press A-win-x64.zip'
    $archive = [IO.Compression.ZipFile]::OpenRead($zip)
    try {
        $expected = $common + @('tasks/example.dll','main.json')
        if (Compare-Object $expected $archive.Entries.FullName) { throw 'Wrong machine package contents.' }
    }
    finally { $archive.Dispose() }
    $before = (Get-FileHash $zip).Hash
    Set-Content -LiteralPath $profile -Value '{"tasks":[{"checker":"missing"}]}'
    try {
        & $script $profile
        throw 'Missing checker was accepted.'
    }
    catch {
        if ($_.Exception.Message -notlike 'Missing package file:*missing.dll') { throw }
    }
    if ($before -ne (Get-FileHash $zip).Hash) { throw 'Failed packaging replaced the previous ZIP.' }
    & $script -Profile (Join-Path $root 'dist/machines/Press A/stale.json')
    $archive = [IO.Compression.ZipFile]::OpenRead($zip)
    try {
        if (Compare-Object ($common + 'stale.json') $archive.Entries.FullName) {
            throw 'Published profiles mixed with source profiles.'
        }
    }
    finally { $archive.Dispose() }
    Write-Host 'Machine package checks passed.'
}
finally {
    if ((Resolve-Path -LiteralPath $root).Path -eq $root -and (Split-Path $root -Parent) -eq $temp.TrimEnd('\')) {
        Remove-Item -LiteralPath $root -Recurse -Force
    }
}
