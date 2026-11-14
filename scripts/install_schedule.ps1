<#
Creates a Windows Task Scheduler job that runs one desk cycle at 13:00 UK time on weekdays.

    powershell -ExecutionPolicy Bypass -File scripts\install_schedule.ps1             install or update
    powershell -ExecutionPolicy Bypass -File scripts\install_schedule.ps1 -Remove     remove
    powershell -ExecutionPolicy Bypass -File scripts\install_schedule.ps1 -Time 12:30 another time

What it sets up:
- Monday to Friday at 13:00, in this PC's local time (which must be UK time).
- "Run task as soon as possible after a scheduled start is missed": if the PC was off or
  asleep at 13:00, the cycle runs when it is next on.
- The cycle runs with the project's .venv through scripts\run_cycle.ps1, which writes its
  output to data\logs\cycle_<date>_<time>.log.
- It runs as you, only while you are logged on, so no password is stored. No admin rights needed.
#>

param(
    [string]$Time = "13:00",
    [string]$TaskName = "AgentTradingDesk-Cycle",
    [switch]$Remove
)

$ErrorActionPreference = "Stop"

if ($Remove) {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "Removed scheduled task '$TaskName'."
    } else {
        Write-Host "No scheduled task named '$TaskName'."
    }
    exit 0
}

$root = Split-Path -Parent $PSScriptRoot
$runner = Join-Path $PSScriptRoot "run_cycle.ps1"
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Error "No .venv found at $python. Create it first: python -m venv .venv, then pip install -r requirements.txt"
}
if (-not (Test-Path (Join-Path $root ".env"))) {
    Write-Warning ".env not found in $root. The cycle will stop at startup until it exists."
}

$zone = (Get-TimeZone).Id
if ($zone -ne "GMT Standard Time") {
    Write-Warning "This PC's time zone is '$zone', not UK time ('GMT Standard Time'). The task runs at $Time local time, which will not be $Time UK."
}

$action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$runner`"" `
    -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday, Tuesday, Wednesday, Thursday, Friday -At $Time
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -RunOnlyIfNetworkAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 30)

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Description "agent-trading-desk: one research to trade cycle on the OANDA practice account, weekdays at $Time UK." `
    -Force | Out-Null

$next = (Get-ScheduledTaskInfo -TaskName $TaskName).NextRunTime
Write-Host "Scheduled task '$TaskName' installed: weekdays at $Time (local time, zone '$zone')."
Write-Host "Next run: $next"
Write-Host "Logs:     $(Join-Path $root 'data\logs')"
Write-Host "Test it now:  Start-ScheduledTask -TaskName $TaskName"
Write-Host "Remove it:    powershell -ExecutionPolicy Bypass -File scripts\install_schedule.ps1 -Remove"
