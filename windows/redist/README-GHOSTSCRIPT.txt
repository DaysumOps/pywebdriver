Bundled Ghostscript prerequisite
================================

File:            gs10081w32.exe
Product:         GPL Ghostscript 10.08.1 (32-bit Windows installer)
Publisher:       Artifex Software, Inc.
Source:          https://github.com/ArtifexSoftware/ghostpdl-downloads/releases/download/gs10081/gs10081w32.exe
Downloaded:      2026-12-20
Size:            53142584 bytes
SHA-256:         98cab662294b1983b5dfc53bbceabe96d0ee4058dbbe30f035197ac20fdc1e52

The installer signature was verified as valid and signed by Artifex Software, Inc.

setup.iss extracts this installer to a temporary directory and runs it with /S
only when no working Ghostscript executable is found through the GPL Ghostscript
registry entry or PATH. The temporary installer is removed after setup.

Ghostscript is a separate open-source product and is not part of Pywebdriver.
Its own installer includes the applicable license and source-code information.
