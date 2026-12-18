<# Registers (or removes) the Windows scheduled task that fetches tweets and
   YouTube videos once a day at 8:00 AM, computer time (set it to India time).
   A run missed because the PC was off starts as soon as the PC is on again.
   Run from the project's MAIN checkout, because data/ and .env live there.
     powershell -File scripts\install_schedule.ps1            # install or update
     powershell -File scripts\install_schedule.ps1 -Remove    # delete the task
   Installing spends nothing; each scheduled run spends Apify credits. #>
param([switch]$Remove, [string]$Morning = "08:00")

$tasks = @{ "StockTracker Morning" = @($Morning, "morning") }
$retired = "StockTracker Evening"   # the old 9:00 PM task: removed on install and on -Remove

if ($Remove) {
    foreach ($name in @($tasks.Keys) + $retired) { Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue }
    Write-Host "Removed the StockTracker tasks."
    return
}
Unregister-ScheduledTask -TaskName $retired -Confirm:$false -ErrorAction SilentlyContinue

$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if ($root -match "\\\.claude\\worktrees\\") { throw "Run this from the main checkout, not a worktree: $root" }
$python = (Get-Command python -ErrorAction Stop).Source
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 6)

foreach ($name in $tasks.Keys) {
    $time, $slot = $tasks[$name]
    $action = New-ScheduledTaskAction -Execute $python -WorkingDirectory $root `
        -Argument "-m stocktracker.scheduler run --slot $slot"
    $trigger = New-ScheduledTaskTrigger -Daily -At $time
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings `
        -Description "Fetch X tweets and YouTube videos ($slot)" -Force | Out-Null
    Write-Host "Registered '$name' at $time ($python, in $root)"
}
Write-Host "Logs: $root\data\logs\scheduler.log   Status: python -m stocktracker.scheduler status"
