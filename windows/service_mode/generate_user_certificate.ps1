param(
    [Parameter(Mandatory = $true)]
    [string]$AppDir
)

$ErrorActionPreference = 'Stop'
$userDir = Join-Path $env:LOCALAPPDATA 'Pywebdriver'
New-Item -ItemType Directory -Path $userDir -Force | Out-Null
$errorLog = Join-Path $userDir 'certificate-setup-error.log'
trap {
    $_ | Out-String | Set-Content -LiteralPath $errorLog -Encoding UTF8
    exit 1
}

$AppDir = (Resolve-Path -LiteralPath $AppDir).Path
$mkcert = Join-Path $AppDir 'mkcert.exe'
$cert = Join-Path $userDir 'localhost+2.pem'
$key = Join-Path $userDir 'localhost+2-key.pem'
if (-not (Test-Path -LiteralPath $mkcert)) {
    throw "mkcert.exe not found at $mkcert"
}

& $mkcert -install
if ($LASTEXITCODE -ne 0) {
    throw "mkcert -install failed with exit code $LASTEXITCODE"
}
& $mkcert -cert-file $cert -key-file $key localhost 127.0.0.1 ::1
if ($LASTEXITCODE -ne 0) {
    throw "mkcert certificate generation failed with exit code $LASTEXITCODE"
}
foreach ($file in @($cert, $key)) {
    if (-not (Test-Path -LiteralPath $file)) {
        throw "mkcert did not create $file"
    }
}
Remove-Item -LiteralPath $errorLog -Force -ErrorAction SilentlyContinue
exit 0
