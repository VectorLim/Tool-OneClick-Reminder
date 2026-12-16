param(
    [Parameter(Position=0)]
    [Alias('Profile')]
    [string] $MachineProfile,
    [ValidateSet('win-x64', 'win-x86')]
    [string] $Runtime = 'win-x64'
)

$ErrorActionPreference = 'Stop'
if (!$MachineProfile) {
    $MachineProfile = & (Join-Path $PSScriptRoot 'Select-MachineProfile.ps1')
    if (!$MachineProfile) { return }
}
Add-Type -AssemblyName System.IO.Compression.FileSystem
$distName = if ($Runtime -eq 'win-x86') { 'dist-x86' } else { 'dist' }
$dist = Join-Path $PSScriptRoot $distName
$selected = Get-Item -LiteralPath $MachineProfile
$root = foreach ($base in $PSScriptRoot, $dist) {
    $prefix = Join-Path $base 'machines\'
    if ($selected.FullName.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
        $prefix
        break
    }
}
if (!$root -or $selected.PSIsContainer -or $selected.Extension -ne '.json' -or
    $selected.DirectoryName -eq $root.TrimEnd('\')) {
    throw 'Select a JSON file under machines\<machine>\ or dist\machines\<machine>\.'
}
$machine = $selected.FullName.Substring($root.Length).Split('\')[0]
$output = New-Item -ItemType Directory -Force -Path (Join-Path $PSScriptRoot 'bin')
$zip = Join-Path $output.FullName "OneClickReminder-$machine-$Runtime.zip"
$temporary = Join-Path $output.FullName ([guid]::NewGuid().ToString() + '.zip')

# Map archive entries to their sources. Profiles come from the selected tree only.
$files = [ordered]@{}
foreach ($file in @(
    'OneClickReminder.exe'
    'KillOneClickReminder.exe'
    'README.md'
    'scripts\Register-OperatorLogon.ps1'
    'scripts\Register-OperatorLogon.cmd'
)) {
    $files[$file] = Join-Path $dist $file
}
if ($Runtime -eq 'win-x86') {
    foreach ($dep in Get-ChildItem -LiteralPath $dist -File | Where-Object { $_.Extension -eq '.dll' -or $_.Name -like '*.exe.config' }) {
        $files[$dep.Name] = $dep.FullName
    }
}
$files[$selected.Name] = $selected.FullName
$config = Get-Content -LiteralPath $selected.FullName -Raw -Encoding UTF8 | ConvertFrom-Json
foreach ($task in $config.tasks) {
    $name = $task.checker
    if ([string]::IsNullOrWhiteSpace($name)) { continue }
    if ($name -isnot [string] -or $name.IndexOfAny([IO.Path]::GetInvalidFileNameChars()) -ge 0 -or $name -in '.', '..') {
        throw "Invalid checker filename in $($selected.Name)."
    }
    if (!$name.EndsWith('.dll', [StringComparison]::OrdinalIgnoreCase)) { $name += '.dll' }
    $files["tasks\$name"] = Join-Path $dist "tasks\$name"
}
foreach ($path in $files.Values) {
    if (!(Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing package file: $path" }
}
try {
    $archive = [IO.Compression.ZipFile]::Open($temporary, 'Create')
    try {
        foreach ($file in $files.Keys) {
            [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
                $archive, $files[$file], $file.Replace('\', '/'), 'Fastest')
        }
    }
    finally { $archive.Dispose() }
    Move-Item -LiteralPath $temporary -Destination $zip -Force
    Write-Host "Packaged $($files.Count) files in $zip"
}
finally {
    if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary }
}
