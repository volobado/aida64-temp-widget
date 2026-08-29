# Desktop and startup shortcuts for the widget.
#
# Kept in ASCII on purpose: PowerShell 5.1 reads a UTF-8 file without a BOM as
# ANSI, so a comment in another alphabet is enough to break the parse on a
# machine this is copied to.
#
#   powershell -ExecutionPolicy Bypass -File install_shortcuts.ps1 -Repo C:\path\to\aida-temps

param(
    [string]$Repo = (Split-Path -Parent $PSScriptRoot),
    [string]$Python = "",
    [switch]$NoStartup
)

$ErrorActionPreference = "Stop"

if (-not $Python) {
    $candidates = @(
        (Get-Command pythonw.exe -ErrorAction SilentlyContinue | Select-Object -Expand Source),
        "$env:LOCALAPPDATA\Programs\Python\Python313\pythonw.exe",
        "$env:LOCALAPPDATA\Programs\Python\Python312\pythonw.exe",
        "$env:LOCALAPPDATA\Python\pythoncore-3.14-64\pythonw.exe"
    ) | Where-Object { $_ -and (Test-Path $_) }
    if (-not $candidates) { throw "pythonw.exe not found; pass -Python" }
    $Python = $candidates[0]
}

$entry = Join-Path $Repo "scripts\widget_entry.py"
if (-not (Test-Path $entry)) { throw "widget_entry.py not found under $Repo" }

# The icon is generated from the same code that draws the tray gauge, into the
# data directory: assets/ is git-ignored and disappears on a clean checkout,
# which would leave the shortcuts pointing at nothing.
$data = Join-Path $env:USERPROFILE ".aida-temps"
New-Item -ItemType Directory -Force -Path $data | Out-Null
$icon = Join-Path $data "aida-temps.ico"
& (Join-Path (Split-Path -Parent $Python) "python.exe") (Join-Path $Repo "scripts\make_icon.py") $icon | Out-Null

$targets = @([Environment]::GetFolderPath("Desktop"))
if (-not $NoStartup) { $targets += [Environment]::GetFolderPath("Startup") }

$shell = New-Object -ComObject WScript.Shell
foreach ($dir in $targets) {
    $path = Join-Path $dir "AIDA64 Temps.lnk"
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = $Python
    $link.Arguments = '"' + $entry + '"'
    $link.WorkingDirectory = $Repo
    $link.IconLocation = $icon + ",0"
    $link.Description = "Lagrange - AIDA64 Temps"
    $link.Save()
    Write-Output ("created: " + $path)
}
