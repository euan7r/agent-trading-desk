# Runs one desk cycle with the project's .venv and writes everything it prints to data\logs\.
# Called by the scheduled task that scripts\install_schedule.ps1 creates; safe to run by hand too.

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
$logDir = Join-Path $root "data\logs"
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir ("cycle_{0}.log" -f (Get-Date -Format "yyyy-MM-dd_HHmm"))

Set-Location $root
$env:PYTHONIOENCODING = "utf-8"
"Started $(Get-Date -Format s) (local time)" | Out-File -FilePath $log -Encoding utf8

if (-not (Test-Path $python)) {
    "No .venv found at $python. Create it: python -m venv .venv, then pip install -r requirements.txt" |
        Out-File -FilePath $log -Encoding utf8 -Append
    exit 1
}

# cmd handles the redirect so Python's stderr lands in the log as plain text.
cmd /c "`"$python`" -m agent_desk.run --once >> `"$log`" 2>&1"
$code = $LASTEXITCODE
"Finished $(Get-Date -Format s) with exit code $code" | Out-File -FilePath $log -Encoding utf8 -Append

# Keep the last 60 logs.
Get-ChildItem $logDir -Filter "cycle_*.log" | Sort-Object LastWriteTime -Descending | Select-Object -Skip 60 |
    Remove-Item -Force -ErrorAction SilentlyContinue
exit $code
