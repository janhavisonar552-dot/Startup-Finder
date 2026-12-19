# Developer checks for all three parts (app, Apollo, wellfound).
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\dev.ps1 [check|lint|format|typecheck|test]
#   check (default) runs lint, a format check, the type check and all tests, and stops at the first failure.
#   format rewrites files; the other tasks only read.
param(
    [ValidateSet("check", "lint", "format", "typecheck", "test")]
    [string]$Task = "check"
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "No .venv found. Create it first: py -3.14 -m venv .venv; .venv\Scripts\pip install -r requirements.txt -r requirements-dev.txt -c requirements-lock.txt"
}

function Invoke-Native([string]$Name, [string]$Folder, [string]$Exe, [string[]]$Arguments) {
    Write-Host "== $Name"
    Push-Location (Join-Path $root $Folder)
    try { & $Exe @Arguments } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw "$Name failed." }
}

function Invoke-Lint { Invoke-Native "ruff check" "." $python @("-m", "ruff", "check", ".") }
function Invoke-FormatCheck { Invoke-Native "ruff format --check" "." $python @("-m", "ruff", "format", "--check", ".") }
function Invoke-Typecheck {
    if (-not (Get-Command pyright -ErrorAction SilentlyContinue)) {
        throw "pyright is not on PATH. Install it with: npm install -g pyright"
    }
    Invoke-Native "pyright" "." "pyright" @()
}
function Invoke-Tests {
    Invoke-Native "app tests" "." $python @("-m", "pytest", "app/tests", "-q")
    Invoke-Native "Apollo tests" "Apollo" $python @("-m", "pytest", "tests", "-q")
    Invoke-Native "Wellfound tests" "wellfound" $python @("-m", "pytest", "-q")
}

switch ($Task) {
    "lint" { Invoke-Lint }
    "format" { Invoke-Native "ruff format" "." $python @("-m", "ruff", "format", ".") }
    "typecheck" { Invoke-Typecheck }
    "test" { Invoke-Tests }
    "check" { Invoke-Lint; Invoke-FormatCheck; Invoke-Typecheck; Invoke-Tests; Write-Host "All checks passed." }
}
