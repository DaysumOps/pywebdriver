param(
    [Parameter(Mandatory = $true)]
    [string]$AppDir
)

$ErrorActionPreference = 'Stop'
$logDir = Join-Path $env:ProgramData 'Pywebdriver'
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
$errorLog = Join-Path $logDir 'service-uninstall-error.log'
Remove-Item -LiteralPath $errorLog -Force -ErrorAction SilentlyContinue
trap {
    $_ | Out-String | Set-Content -LiteralPath $errorLog -Encoding UTF8
    exit 1
}

$AppDir = (Resolve-Path -LiteralPath $AppDir).Path
$exePath = Join-Path $AppDir 'pywebdriver.exe'
$taskName = 'Pywebdriver Desktop'
$serviceName = 'Pywebdriver'

# Stopping the supervisor asks it to stop the interactive task.
$service = Get-Service -Name $serviceName -ErrorAction SilentlyContinue
if ($service) {
    if ($service.Status -ne 'Stopped') {
        Stop-Service -Name $serviceName -Force
        $service.WaitForStatus('Stopped', [TimeSpan]::FromSeconds(20))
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
            throw "Could not delete the Pywebdriver service (sc exit code $LASTEXITCODE)."
        }
    }
}

$task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($task) {
    if ($task.State -eq 'Running') {
        Stop-ScheduledTask -TaskName $taskName
    }
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
}
Get-CimInstance Win32_Process -Filter "Name='pywebdriver.exe'" |
    Where-Object {
        $_.ExecutablePath -eq $exePath -and
        $_.CommandLine -notmatch '--supervisor'
    } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

# Remove logs and the user-owned TLS certificate/key. Resolve the interactive
# user's profile in case UAC elevated with a different administrator account.
$userData = Join-Path $env:LOCALAPPDATA 'Pywebdriver'
try {
    $interactiveUser = (Get-CimInstance Win32_ComputerSystem).UserName
    if ($interactiveUser) {
        $sid = ([Security.Principal.NTAccount]$interactiveUser).Translate(
            [Security.Principal.SecurityIdentifier]).Value
        $profile = (Get-ItemProperty "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList\$sid").ProfileImagePath
        if ($profile) {
            $userData = Join-Path $profile 'AppData\Local\Pywebdriver'
        }
    }
} catch {
}
foreach ($path in @(
    (Join-Path $env:LOCALAPPDATA 'PywebdriverDesktop'),
    $userData,
    $logDir
)) {
    if ($path -and (Test-Path -LiteralPath $path)) {
        Remove-Item -LiteralPath $path -Recurse -Force
    }
}
exit 0
