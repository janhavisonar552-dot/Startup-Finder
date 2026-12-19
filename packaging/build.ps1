# Builds dist\StartupFinder\ (the app) and dist\StartupFinder-Setup.exe (the installer).
# Run from anywhere:  powershell -ExecutionPolicy Bypass -File packaging\build.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "No .venv found. Create it first: py -3.14 -m venv .venv; .venv\Scripts\pip install -r requirements.txt -r requirements-build.txt -c requirements-lock.txt"
}

Write-Host "Running tests..."
& $python -m pytest app/tests -q
if ($LASTEXITCODE -ne 0) { throw "Tests failed; not building." }

Write-Host "Building the app with PyInstaller..."
& $python -m PyInstaller --noconfirm --clean --distpath dist --workpath build packaging\startup_finder.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

$driver = Get-ChildItem -Path "dist\StartupFinder" -Recurse -Directory -Filter driver |
    Where-Object { $_.Parent.Name -eq "playwright" } | Select-Object -First 1
if (-not $driver) { throw "The Playwright driver is missing from the build." }

$iscc = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1

if ($iscc) {
    Write-Host "Building the installer..."
    & $iscc packaging\installer.iss
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed." }
    Write-Host "Done: dist\StartupFinder-Setup.exe"
} else {
    Write-Host "App built in dist\StartupFinder\. To also make the installer, install Inno Setup 6 from https://jrsoftware.org/isdl.php and run this script again."
}
