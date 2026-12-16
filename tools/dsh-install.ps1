[CmdletBinding(SupportsShouldProcess=$true, ConfirmImpact='Low')]
param(
    [ValidateSet('Install','Uninstall')]
    [string] $Action = 'Install',
    [switch] $Uninstall,
    [Alias('Profile')]
    [string] $ProfileDirectory
)
$ErrorActionPreference = 'Stop'
if ($Uninstall) { $Action = 'Uninstall' }
if (-not $ProfileDirectory) {
    $homeDir = if ($env:DSH_HOME) { $env:DSH_HOME } else { Join-Path $env:USERPROFILE '.dsh' }
    $ProfileDirectory = Join-Path $homeDir 'profiles\desktop'
}
$runner = Join-Path $PSScriptRoot 'dsh-profile.mjs'
$node = (Get-Command node.exe -ErrorAction SilentlyContinue | Select-Object -First 1).Source
if (-not $node) {
    $node = Join-Path $env:ProgramFiles 'nodejs\node.exe'
    if (-not (Test-Path -LiteralPath $node)) { throw 'Node.js 22+ is required.' }
}
$mode = if ($PSCmdlet.ShouldProcess($ProfileDirectory, "$Action dsh-paper-translate")) { 'apply' } else { 'preview' }
& $node $runner $Action $ProfileDirectory $mode
if ($LASTEXITCODE -ne 0) { throw "DSH $Action failed. See the error above." }
