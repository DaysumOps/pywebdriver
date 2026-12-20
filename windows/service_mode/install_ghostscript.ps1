param(
    [Parameter(Mandatory = $true)]
    [string]$AppDir,
    [string]$Url = 'https://github.com/ArtifexSoftware/ghostpdl-downloads/releases/download/gs10081/gs10081w32.exe',
    [string]$ExpectedSha256 = '98cab662294b1983b5dfc53bbceabe96d0ee4058dbbe30f035197ac20fdc1e52',
    [string]$ExpectedThumbprint = '97443F2913370F6906EC7E881CF0A5A224E9951A'
)

# Optional PDF fallback only. Existing Ghostscript installations are detected
# by setup.iss before this script is called.
$ErrorActionPreference = 'Stop'
$logDir = Join-Path $env:ProgramData 'Pywebdriver'
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
$logFile = Join-Path $logDir 'ghostscript-install.log'
$download = Join-Path $env:TEMP ('pywebdriver-ghostscript-' + [guid]::NewGuid().ToString('N') + '.exe')
trap {
    $_ | Out-String | Add-Content -LiteralPath $logFile -Encoding UTF8
    if (Test-Path -LiteralPath $download) {
        Remove-Item -LiteralPath $download -Force -ErrorAction SilentlyContinue
    }
    exit 1
}

try {
    $AppDir = (Resolve-Path -LiteralPath $AppDir).Path
    $exe = Join-Path $AppDir 'pywebdriver.exe'
    if (-not (Test-Path -LiteralPath $exe)) {
        throw "Pywebdriver executable not found at $exe"
    }
    Add-Content -LiteralPath $logFile -Encoding UTF8 -Value ("Downloading official Ghostscript installer from " + $Url)
    # Windows PowerShell/.NET and Schannel can fail TLS on older Windows images.
    # The bundled Python runtime uses its verified OpenSSL/certifi stack instead.
    $arguments = '--download-ghostscript "' + $download + '" "' + $logFile + '"'
    $downloadProcess = Start-Process -FilePath $exe -ArgumentList $arguments -PassThru -Wait -WindowStyle Hidden
    if ($downloadProcess.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $download)) {
        throw "Download failed with exit code $($downloadProcess.ExitCode); see $logFile"
    }

    $actualHash = (Get-FileHash -LiteralPath $download -Algorithm SHA256).Hash
    if ($actualHash -ine $ExpectedSha256) {
        throw "Ghostscript SHA-256 mismatch: got $actualHash, expected $ExpectedSha256"
    }
    $signature = Get-AuthenticodeSignature -LiteralPath $download
    if ($signature.Status -ne 'Valid' -or
        -not $signature.SignerCertificate -or
        $signature.SignerCertificate.Thumbprint -ine $ExpectedThumbprint -or
        $signature.SignerCertificate.Subject -notmatch 'Artifex Software') {
        throw 'Ghostscript installer signature validation failed.'
    }

    Add-Content -LiteralPath $logFile -Encoding UTF8 -Value 'Checksum and Authenticode signature verified. Running official installer silently.'
    $process = Start-Process -FilePath $download -ArgumentList '/S' -PassThru -Wait -WindowStyle Hidden
    if ($process.ExitCode -ne 0) {
        throw "Official Ghostscript installer exited with code $($process.ExitCode)"
    }
    Add-Content -LiteralPath $logFile -Encoding UTF8 -Value 'Ghostscript fallback installed successfully.'
    exit 0
} finally {
    if (Test-Path -LiteralPath $download) {
        Remove-Item -LiteralPath $download -Force -ErrorAction SilentlyContinue
    }
}
