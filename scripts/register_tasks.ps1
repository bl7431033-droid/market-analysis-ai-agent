# 注册 Windows 任务计划：周日 18:00 周报；周一~五 美东 08:00 盘前报告
# 用法（PowerShell）： powershell -ExecutionPolicy Bypass -File scripts\register_tasks.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = (Get-Command python).Source

# 把美东 08:00 换算成本机时区（按注册当天的夏令时状态；夏令时切换后重新运行本脚本即可）
$et = [System.TimeZoneInfo]::FindSystemTimeZoneById("Eastern Standard Time")
$todayEt = [System.TimeZoneInfo]::ConvertTime([DateTime]::UtcNow, $et).Date
$etEight = [DateTime]::SpecifyKind($todayEt.AddHours(8), [DateTimeKind]::Unspecified)
$localDaily = [System.TimeZoneInfo]::ConvertTime($etEight, $et, [System.TimeZoneInfo]::Local)

$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries

$weeklyAction = New-ScheduledTaskAction -Execute $python -Argument "main.py weekly" -WorkingDirectory $root
$weeklyTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At "18:00"
Register-ScheduledTask -TaskName "MarketAgent-Weekly" -Action $weeklyAction -Trigger $weeklyTrigger -Settings $settings -Force | Out-Null

$dailyAction = New-ScheduledTaskAction -Execute $python -Argument "main.py daily" -WorkingDirectory $root
$dailyTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At $localDaily.ToString("HH:mm")
Register-ScheduledTask -TaskName "MarketAgent-Daily" -Action $dailyAction -Trigger $dailyTrigger -Settings $settings -Force | Out-Null

Write-Host "已注册 MarketAgent-Weekly（周日 18:00）和 MarketAgent-Daily（本地 $($localDaily.ToString('HH:mm')) = 美东 08:00）"
