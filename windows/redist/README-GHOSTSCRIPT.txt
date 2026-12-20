Optional Ghostscript fallback (downloaded on demand)
====================================================

File:            gs10081w32.exe
Product:         GPL Ghostscript 10.08.1 (32-bit Windows installer)
Publisher:       Artifex Software, Inc.
Source:          https://github.com/ArtifexSoftware/ghostpdl-downloads/releases/download/gs10081/gs10081w32.exe
Downloaded:      2026-12-20
Size:            53142584 bytes
SHA-256:         98cab662294b1983b5dfc53bbceabe96d0ee4058dbbe30f035197ac20fdc1e52

The binary is NOT bundled in the source tree or installer. When setup does not
find an existing Ghostscript executable, it downloads this URL, verifies this
SHA-256 and the Authenticode signer/thumbprint, then runs the official installer
silently. The downloaded installer is deleted after the attempt.

Existing Ghostscript is reused through PYWEBDRIVER_GHOSTSCRIPT,
win32print_driver.ghostscript_path, PATH, or the 32-bit/native 64-bit GPL
Ghostscript registry entries. A download failure is non-fatal and logged to
C:\ProgramData\Pywebdriver\ghostscript-install.log; Pywebdriver still uses the
system printto handler first.

Ghostscript is a separate open-source product and is not part of Pywebdriver.
Its own installer includes the applicable license and source-code information.
