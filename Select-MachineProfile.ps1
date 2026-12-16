$ErrorActionPreference = 'Stop'
$machines = Join-Path $PSScriptRoot 'machines'
$profiles = @(Get-ChildItem -LiteralPath $machines -Directory | ForEach-Object {
    Get-ChildItem -LiteralPath $_.FullName -File -Filter '*.json' -Recurse
} | Sort-Object FullName)
if (!$profiles.Count) { throw "No machine JSON files found under $machines." }

$matchesFound = $profiles
while ($true) {
    Write-Host 'Choose a machine profile'
    for ($i = 0; $i -lt $matchesFound.Count; $i++) {
        Write-Host ('  {0}) {1}' -f ($i + 1), $matchesFound[$i].FullName.Substring($machines.Length + 1))
    }
    $answer = Read-Host 'Number, search text, Enter to show all, or Q to cancel'
    if ($null -eq $answer) { return }
    $answer = $answer.Trim()
    if ($answer -eq 'q') { return }
    if ($answer -match '^\d+$') {
        $number = 0
        if ([int]::TryParse($answer, [ref]$number) -and $number -ge 1 -and $number -le $matchesFound.Count) {
            return $matchesFound[$number - 1].FullName
        }
        Write-Host 'Choose a number from the list.'
        continue
    }
    $matchesFound = @($profiles | Where-Object {
        $_.FullName.Substring($machines.Length + 1).IndexOf($answer, [StringComparison]::OrdinalIgnoreCase) -ge 0
    })
    if (!$matchesFound.Count) {
        Write-Host 'No matches. Showing all profiles.'
        $matchesFound = $profiles
    }
}
