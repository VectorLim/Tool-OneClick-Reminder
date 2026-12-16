param(
    [string] $Dotnet = 'dotnet',
    [Alias('Profile')]
    [string] $MachineProfile,
    [switch] $All,
    [ValidateSet('win-x64', 'win-x86')]
    [string] $Runtime = 'win-x64',
    [ValidateSet('net10.0-windows', 'net6.0-windows', 'net472')]
    [string] $Framework
)

$ErrorActionPreference = 'Stop'
if (!$Framework) {
    $Framework = if ($Runtime -eq 'win-x86') { 'net472' } else { 'net10.0-windows' }
}
$distDir = if ($Runtime -eq 'win-x86') { 'dist-x86' } else { 'dist' }
if ($All -and $MachineProfile) { throw 'Choose either -All or -Profile.' }
if (!$All -and !$MachineProfile) {
    $MachineProfile = & (Join-Path $PSScriptRoot 'Select-MachineProfile.ps1')
    if (!$MachineProfile) { return }
}
if ($MachineProfile) {
    $selected = Get-Item -LiteralPath $MachineProfile
    $source = Join-Path $PSScriptRoot 'machines\'
    if (!$selected.FullName.StartsWith($source, [StringComparison]::OrdinalIgnoreCase) -or
        $selected.DirectoryName -eq $source.TrimEnd('\') -or $selected.PSIsContainer -or $selected.Extension -ne '.json') {
        throw 'Publish from a source profile under machines\<machine>\. To repackage dist, use Package.ps1.'
    }
}
Push-Location $PSScriptRoot
try {
    # Some workstations have only the runtime on PATH. Reuse the SDK from the last build.
    if (!$PSBoundParameters.ContainsKey('Dotnet') -and (Test-Path -LiteralPath 'obj/project.assets.json') -and
        (!(Get-Command dotnet -ErrorAction SilentlyContinue) -or !(& dotnet --list-sdks | Where-Object { $_ -match '^1[0-9]\.' }))) {
        $assets = Get-Content -LiteralPath 'obj/project.assets.json' -Raw | ConvertFrom-Json
        $graph = $assets.project.frameworks.PSObject.Properties.Value.runtimeIdentifierGraphPath | Select-Object -First 1
        if ($graph -and $graph -match '^(.*)[\\/]sdk[\\/][^\\/]+[\\/]PortableRuntimeIdentifierGraph\.json$') {
            $candidate = Join-Path $Matches[1] 'dotnet.exe'
            if ((Test-Path -LiteralPath $candidate -PathType Leaf) -and
                (Get-AuthenticodeSignature -LiteralPath $candidate).Status -eq 'Valid') {
                $Dotnet = $candidate
                Write-Host "Using previous build SDK host: $Dotnet"
            }
        }
    }
    & $Dotnet build tasks/windows-event -c Release -f $Framework -p:NuGetAudit=false
    if ($LASTEXITCODE -ne 0) { throw 'Task build failed.' }
    if ($Framework -eq 'net472') {
        if (Test-Path -LiteralPath $distDir) {
            Get-ChildItem -LiteralPath $distDir -File | Where-Object { $_.Extension -in '.dll', '.exe', '.config', '.pdb' } | Remove-Item -Force
        }
        & $Dotnet build OneClickReminder.csproj -c Release -f net472 -p:NuGetAudit=false -o $distDir
        if ($LASTEXITCODE -ne 0) { throw 'EXE build failed.' }
        & $Dotnet build killer/KillOneClickReminder.csproj -c Release -f net472 -p:NuGetAudit=false -o $distDir
        if ($LASTEXITCODE -ne 0) { throw 'Killer EXE build failed.' }
    }
    else {
        & $Dotnet publish OneClickReminder.csproj -c Release -f $Framework -r $Runtime --self-contained true `
            -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true -p:NuGetAudit=false -o $distDir
        if ($LASTEXITCODE -ne 0) { throw 'EXE publish failed.' }
        & $Dotnet publish killer/KillOneClickReminder.csproj -c Release -f $Framework -r $Runtime --self-contained true `
            -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true -p:NuGetAudit=false -o $distDir
        if ($LASTEXITCODE -ne 0) { throw 'Killer EXE publish failed.' }
    }

    foreach ($folder in 'tasks', 'examples', 'scripts') {
        New-Item -ItemType Directory -Path "$distDir/$folder" -Force | Out-Null
    }
    Copy-Item "tasks/windows-event/bin/Release/$Framework/windows-event.dll" "$distDir/tasks"
    Copy-Item examples/machine-fault.json "$distDir/examples"
    Copy-Item examples/laptop-demo.json "$distDir/examples"
    Copy-Item scripts/*.ps1 "$distDir/scripts"
    Copy-Item scripts/*.cmd "$distDir/scripts"
    Copy-Item README.md $distDir
    if ($MachineProfile) {
        # The EXE loads exactly one adjacent profile. Preserve any local edits when switching.
        foreach ($existing in Get-ChildItem -LiteralPath $distDir -File -Filter '*.json') {
            if ($existing.Name -eq $selected.Name -and
                (Get-FileHash -LiteralPath $existing.FullName).Hash -eq (Get-FileHash -LiteralPath $selected.FullName).Hash) {
                continue
            }
            $backup = $existing.FullName + '.' + [guid]::NewGuid().ToString('N') + '.bak'
            Rename-Item -LiteralPath $existing.FullName -NewName (Split-Path $backup -Leaf)
            Write-Host "Previous profile saved as $backup"
        }
        Copy-Item -LiteralPath $selected.FullName -Destination $distDir -Force
        & .\Package.ps1 $selected.FullName -Runtime $Runtime
    }
    else {
        foreach ($machine in Get-ChildItem -LiteralPath machines -Directory) {
            $profiles = @(Get-ChildItem -LiteralPath $machine.FullName -Recurse -File -Filter '*.json')
            if ($profiles.Count -gt 1) { throw "Choose one profile for $($machine.Name) using -Profile." }
            if ($profiles.Count -eq 1) { & .\Package.ps1 $profiles[0].FullName -Runtime $Runtime }
        }
    }
}
finally {
    Pop-Location
}
