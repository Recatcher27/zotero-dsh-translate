# Run with PowerShell 7. Never access account credentials.
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$root = (Get-Item -LiteralPath (Join-Path $PSScriptRoot '..')).FullName
$base = Join-Path $env:USERPROFILE '.paper-translate-dsh'
New-Item -ItemType Directory -Path $base -Force | Out-Null
$path = Join-Path $base 'token.txt'
if (!(Test-Path -LiteralPath $path)) {
    [IO.File]::WriteAllText($path,[Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)))
}
$py = Join-Path $root '.venv\Scripts\pythonw.exe'
if (!(Test-Path -LiteralPath $py)) { throw 'Missing project .venv' }
$script = @"
Option Explicit
Dim app, root
Set app = CreateObject("WScript.Shell")
root = "$root"
app.CurrentDirectory = root
app.Run Chr(34) & "$py" & Chr(34) & " -E -s -X utf8 " & Chr(34) & root & "\service.py" & Chr(34), 0, False
"@
[IO.File]::WriteAllText((Join-Path $base 'start.vbs'),$script,[Text.Encoding]::Unicode)
Write-Output "Local launcher ready: $base"

# The isolated DSH host can redirect LOCALAPPDATA. Record only the installation path.
[IO.File]::WriteAllText((Join-Path $root 'dsh\local-path.json'),(ConvertTo-Json -InputObject $base -Compress),[Text.UTF8Encoding]::new($false))

