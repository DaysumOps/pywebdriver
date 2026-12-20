param(
    [Parameter(Mandatory = $true)]
    [string]$AppDir
)

$ErrorActionPreference = 'SilentlyContinue'
$AppDir = (Resolve-Path -LiteralPath $AppDir).Path
$exePath = Join-Path $AppDir 'pywebdriver.exe'
$taskName = 'Pywebdriver Desktop'
$serviceName = 'Pywebdriver'

# Stopping the supervisor asks it to stop the interactive task.
$service = Get-Service -Name $serviceName
if ($service) {
    if ($service.Status -ne 'Stopped') {
        Stop-Service -Name $serviceName -Force
        try {
            $service.WaitForStatus('Stopped', [TimeSpan]::FromSeconds(15))
        } catch {
        }
    }
    $cimService = Get-CimInstance Win32_Service -Filter "Name='$serviceName'"
    if ($cimService -and $cimService.PathName -match 'nssm') {
        $nssm = Join-Path $AppDir 'nssm.exe'
        if (Test-Path -LiteralPath $nssm) {
            & $nssm remove $serviceName confirm *> $null
        }
    } else {
        & sc.exe delete $serviceName *> $null
    }
}

Stop-ScheduledTask -TaskName $taskName
Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
Get-CimInstance Win32_Process -Filter "Name='pywebdriver.exe'" |
    Where-Object {
        $_.ExecutablePath -eq $exePath -and
        $_.CommandLine -notmatch '--supervisor'
    } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }

foreach ($path in @(
    (Join-Path $env:LOCALAPPDATA 'PywebdriverDesktop'),
    (Join-Path $env:ProgramData 'Pywebdriver')
)) {
    if ($path -and (Test-Path -LiteralPath $path)) {
        Remove-Item -LiteralPath $path -Recurse -Force
    }
}
