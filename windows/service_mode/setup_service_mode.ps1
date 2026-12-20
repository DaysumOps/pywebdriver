param(
    [Parameter(Mandatory = $true)]
    [string]$AppDir
)

$ErrorActionPreference = 'Stop'
$logDir = Join-Path $env:ProgramData 'Pywebdriver'
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
$debugLog = Join-Path $logDir 'service-setup-error.log'
Remove-Item -LiteralPath $debugLog -Force -ErrorAction SilentlyContinue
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
    Stop-ScheduledTask -TaskName $taskName
    $taskDeadline = (Get-Date).AddSeconds(10)
    do {
        Start-Sleep -Milliseconds 250
        $oldTask = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    } while ($oldTask -and $oldTask.State -eq 'Running' -and (Get-Date) -lt $taskDeadline)
    if ($oldTask -and $oldTask.State -eq 'Running') {
        throw 'The old Pywebdriver Desktop task did not stop.'
    }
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
            if ($LASTEXITCODE -ne 0) {
                throw "Could not remove the legacy NSSM service (exit code $LASTEXITCODE)."
            }
        } else {
            & sc.exe delete $serviceName *> $null
            if ($LASTEXITCODE -ne 0) {
                throw "Could not delete the legacy service (sc exit code $LASTEXITCODE)."
            }
        }
    } else {
        & sc.exe delete $serviceName *> $null
        if ($LASTEXITCODE -ne 0) {
            throw "Could not delete the existing service (sc exit code $LASTEXITCODE)."
        }
    }
    $serviceDeadline = (Get-Date).AddSeconds(10)
    do {
        Start-Sleep -Milliseconds 250
        $stillPresent = Get-Service -Name $serviceName -ErrorAction SilentlyContinue
    } while ($stillPresent -and (Get-Date) -lt $serviceDeadline)
    if ($stillPresent) {
        throw 'The existing Pywebdriver service is still pending deletion.'
    }
}

# Remove files left by the former hidden-wscript launcher.
$oldLauncherDir = Join-Path $env:LOCALAPPDATA 'PywebdriverDesktop'
if (Test-Path -LiteralPath $oldLauncherDir) {
    Remove-Item -LiteralPath $oldLauncherDir -Recurse -Force -ErrorAction SilentlyContinue
}

# Restore inherited Program Files permissions on upgrades from builds that
# granted Users modify access. The LocalSystem service executes files here.
& "$env:SystemRoot\System32\icacls.exe" $AppDir /reset /T /C /Q *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Could not restore secure installation permissions (icacls exit code $LASTEXITCODE)."
}

# The windowed executable is launched directly by Task Scheduler in the
# logged-in user's interactive session. No wscript/console wrapper is needed.
# Win32_ComputerSystem.UserName is the interactive console user, not a
# different administrator account that may have approved UAC.
$userId = (Get-CimInstance Win32_ComputerSystem).UserName
if (-not $userId) {
    throw 'No interactive user is logged on. Sign in as the user who will print, then run the installer again.'
}
if ($userId -match '^(NT AUTHORITY|NT SERVICE)\\SYSTEM$') {
    throw 'The scheduled task must belong to an interactive user, not a system account.'
}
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
if ($LASTEXITCODE -ne 0) {
    throw "Could not configure delayed automatic start (sc exit code $LASTEXITCODE)."
}
& sc.exe failure $serviceName reset= 86400 actions= restart/5000/restart/10000/none/0 *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Could not configure service failure recovery (sc exit code $LASTEXITCODE)."
}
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

# A Task Scheduler state of Running only means a process exists; PyInstaller
# error dialogs also keep a process alive. Verify that the HTTPS listener is
# actually bound before reporting success.
$healthHost = '127.0.0.1'
$healthPort = 8099
$configPath = Join-Path $AppDir 'config\config.ini'
if (Test-Path -LiteralPath $configPath) {
    $section = ''
    foreach ($line in Get-Content -LiteralPath $configPath) {
        $clean = $line.Trim()
        if ($clean -match '^\[([^\]]+)\]$') {
            $section = $matches[1].Trim().ToLowerInvariant()
            continue
        }
        if ($section -ne 'flask' -or $clean -match '^[;#]') {
            continue
        }
        if ($clean -match '^([^=]+)=(.*)$') {
            $key = $matches[1].Trim().ToLowerInvariant()
            $value = $matches[2].Trim()
            if ($key -eq 'port') {
                $parsedPort = 0
                if (-not [int]::TryParse($value, [ref]$parsedPort) -or
                    $parsedPort -lt 1 -or $parsedPort -gt 65535) {
                    throw "Invalid [flask] port '$value' in $configPath."
                }
                $healthPort = $parsedPort
            } elseif ($key -eq 'host' -and $value) {
                if ($value -in @('0.0.0.0', '::', 'localhost')) {
                    $healthHost = '127.0.0.1'
                } else {
                    $healthHost = $value
                }
            }
        }
    }
}
$healthy = $false
$healthDeadline = (Get-Date).AddSeconds(25)
do {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $async = $client.BeginConnect($healthHost, $healthPort, $null, $null)
        if ($async.AsyncWaitHandle.WaitOne(1000, $false) -and $client.Connected) {
            $healthy = $true
        }
    } catch {
    } finally {
        $client.Close()
    }
    if (-not $healthy) {
        Start-Sleep -Milliseconds 750
    }
} while ((Get-Date) -lt $healthDeadline)
if (-not $healthy) {
    throw "The service and task are running, but Pywebdriver did not bind its HTTPS listener on ${healthHost}:${healthPort}. Check pywebdriver.err.log and pywebdriver-startup-error.log in the users LocalAppData Pywebdriver folder."
}
exit 0
