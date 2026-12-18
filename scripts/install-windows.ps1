# Registers the liquidation collector to start at Windows logon (hidden, auto-restart).
# Run once:  powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1
# Remove:    Unregister-ScheduledTask -TaskName "BTC Liquidation Collector" -Confirm:$false
$ErrorActionPreference = "Stop"
$name = "BTC Liquidation Collector"
$repo = Split-Path -Parent $PSScriptRoot
$py = (& python -c "import sys; print(sys.executable)").Trim()
$pyw = Join-Path (Split-Path $py) "pythonw.exe"   # no console window
& $py -m pip install --user websockets

$action = New-ScheduledTaskAction -Execute $pyw -Argument "-m btcvol.liq" -WorkingDirectory $repo
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName $name
Write-Host "Started. Data: $repo\data\liquidations.jsonl"
