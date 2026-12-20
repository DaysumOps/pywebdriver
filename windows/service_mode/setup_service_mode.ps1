param(
    [Parameter(Mandatory = $true)]
    [string]$AppDir
)

$ErrorActionPreference = 'Stop'
$logDir = Join-Path $env:ProgramData 'Pywebdriver'
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
$debugLog = Join-Path $logDir 'service-setup-error.log'
trap {
    $_ | Out-String | Set-Content -LiteralPath $debugLog -Encoding UTF8
    exit 1
}

$AppDir = (Resolve-Path -LiteralPath $AppDir).Path
$exePath = Join-Path $AppDir 'pywebdriver.exe'
if (-not (Test-Path -LiteralPath $exePath)) {
    throw "Pywebdriver executable not found at $exePath"
}
$taskName = 'Pywebdriver Desktop'
$serviceName = 'Pywebdriver'

# Stop the old desktop task and any old standalone application instance.
$oldTask = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($oldTask -and $oldTask.State -eq 'Running') {
    Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
}
Get-CimInstance Win32_Process -Filter "Name='pywebdriver.exe'" |
    Where-Object {
        $_.ExecutablePath -eq $exePath -and
        $_.CommandLine -notmatch '--supervisor'
    } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

# Remove either the new supervisor service or the legacy NSSM-hosted service.
$oldService = Get-Service -Name $serviceName -ErrorAction SilentlyContinue
if ($oldService) {
    if ($oldService.Status -ne 'Stopped') {
        Stop-Service -Name $serviceName -Force
        $oldService.WaitForStatus('Stopped', [TimeSpan]::FromSeconds(15))
    }
    $cimService = Get-CimInstance Win32_Service -Filter "Name='$serviceName'" -ErrorAction SilentlyContinue
    if ($cimService -and $cimService.PathName -match 'nssm') {
        $nssm = Join-Path $AppDir 'nssm.exe'
        if (Test-Path -LiteralPath $nssm) {
            & $nssm remove $serviceName confirm *> $null
        }
    } else {
        & sc.exe delete $serviceName *> $null
    }
    Start-Sleep -Seconds 1
}

# Remove files left by the former hidden-wscript launcher.
$oldLauncherDir = Join-Path $env:LOCALAPPDATA 'PywebdriverDesktop'
if (Test-Path -LiteralPath $oldLauncherDir) {
    Remove-Item -LiteralPath $oldLauncherDir -Recurse -Force -ErrorAction SilentlyContinue
}

# The windowed executable is launched directly by Task Scheduler in the
# logged-in user's interactive session. No wscript/console wrapper is needed.
$userId = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute $exePath -WorkingDirectory $AppDir
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $userId
$principal = New-ScheduledTaskPrincipal -UserId $userId -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Days 3650) `
    -MultipleInstances IgnoreNew `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger `
    -Principal $principal -Settings $settings -Force | Out-Null

# The Windows service only supervises that task. It never hosts Flask or
# printer drivers in session 0.
$binary = '"' + $exePath + '" --supervisor'
New-Service -Name $serviceName -BinaryPathName $binary `
    -DisplayName 'Pywebdriver' `
    -Description 'Starts, stops and watches the Pywebdriver Desktop scheduled task in the logged-on user session.' `
    -StartupType Automatic | Out-Null
& sc.exe config $serviceName start= delayed-auto *> $null
& sc.exe failure $serviceName reset= 86400 actions= restart/5000/restart/10000/none/0 *> $null
Start-Service -Name $serviceName

# Confirm that the supervisor and the interactive application both started.
$deadline = (Get-Date).AddSeconds(20)
do {
    Start-Sleep -Milliseconds 500
    $service = Get-Service -Name $serviceName -ErrorAction SilentlyContinue
    $task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
} while ((Get-Date) -lt $deadline -and (
    -not $service -or $service.Status -ne 'Running' -or
    -not $task -or $task.State -ne 'Running'))
if (-not $service -or $service.Status -ne 'Running') {
    throw 'The Pywebdriver service did not reach the Running state.'
}
if (-not $task -or $task.State -ne 'Running') {
    throw 'The Pywebdriver Desktop task was not started by the supervisor. Check C:\ProgramData\Pywebdriver\supervisor.log.'
}
exit 0
