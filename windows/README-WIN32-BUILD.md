# Windows 32-bit build notes

This tree builds Pywebdriver 3.0.23 as a 32-bit Windows application and creates
an Inno Setup installer with a bundled 32-bit Ghostscript prerequisite.

## Printing fix

`Win32printDriver.printPdf()` uses the normal interactive Windows `printto`
verb with the selected printer's name. This sends the job to the requested
printer without temporarily changing the system default and is the path
expected by user-session printer drivers such as Universal Document Converter
and VFDPrinter.

If the shell print action fails, Pywebdriver retries with Ghostscript's
`mswinpr2` device. The Pywebdriver application must run in the signed-in
desktop session, so its PDF association and printer drivers are available.
The LocalSystem service supervises that process but never loads these drivers
itself.
No Foxit binary or other PDF viewer/printer is bundled: `printto` uses whatever
PDF handler Windows has registered, and bundled Ghostscript covers computers
where no usable handler exists.

Ghostscript lookup order:

1. `PYWEBDRIVER_GHOSTSCRIPT` environment variable.
2. `ghostscript_path` in the `[win32print_driver]` section of `config.ini`.
3. `gswin64c.exe` / `gswin32c.exe` on `PATH`.
4. The newest `gs*/bin/gswin64c.exe` or `gswin32c.exe` under Program Files.

Raw ZPL printing (`options.raw = true`) is unchanged and still uses
`OpenPrinter` / `StartDocPrinter` / `WritePrinter`.

## Installer

`setup.iss` bundles `redist\gs10081w32.exe` (GPL Ghostscript 10.08.1, 32-bit).
During installation it checks the GPL Ghostscript registry entry and `PATH`.
If no usable Ghostscript executable is found, the bundled installer is
extracted temporarily and run silently (`/S`). It is removed after setup.
Ghostscript is not installed when a usable copy already exists.

Pywebdriver is built with PyInstaller `console=False` (Windows GUI subsystem),
so the application runs without a console window. PyInstaller supplies its own
`NullWriter` streams in that mode, which Flask/Click cannot write to.
Pywebdriver therefore replaces both streams unconditionally with
`pywebdriver.out.log` and `pywebdriver.err.log` beside the executable (falling back to
`%LOCALAPPDATA%\Pywebdriver` if the install directory is not writable). The
frozen executable changes to its own directory at startup so relative
`config.ini` and TLS certificate paths work regardless of the scheduler's
working directory. An unexpected windowed-application startup exception is
written to `pywebdriver-startup-error.log` in the first writable log
directory; this logging is independent of stdout/stderr so PyInstaller's
windowed `NullWriter` cannot hide the traceback.

### Service supervisor and desktop task

The application still runs in the signed-in user's interactive desktop
session; the Windows service does **not** host Flask or load printer/serial
drivers in session 0. The two components are:

- Windows service `Pywebdriver` (display name `Pywebdriver`),
  LocalSystem, delayed automatic start. It runs
  `pywebdriver.exe --supervisor`. `pywebdriver_service.py` is a standalone
  top-level module, so service startup connects to the Service Control Manager
  before the Flask application package is imported.
- Scheduled task `Pywebdriver Desktop`, registered for the installing user at
  logon with an interactive limited token. It launches the windowed
  `pywebdriver.exe` directly; no `wscript.exe` or hidden console wrapper is
  used.

The supervisor only controls the task. On service start it starts the task if
it is not already running. Every five seconds it checks the task state and
starts it again if it stopped; startup failures (for example before the user
has logged on) are retried. Stopping the service stops the task and its
application process. `Restart-Service Pywebdriver` therefore restarts the
interactive application as well.

Supervisor messages are written to `C:\ProgramData\Pywebdriver\supervisor.log`.
Compiled supervisor startup errors are written to
`supervisor-startup-error.log` in the same directory (with LocalAppData and
the system temporary directory as fallbacks).

`windows\service_mode\setup_service_mode.ps1` stops and removes an existing
`Pywebdriver` service before registering the new one. It detects the legacy
NSSM-hosted Flask service and removes it with `nssm remove`; a previous copy of
the supervisor service is removed with `sc.exe delete`. It also stops the old
desktop task, removes the former hidden-launcher files, registers the direct
windowed task, creates the supervisor service and starts it.
`uninstall_service_mode.ps1` stops the supervisor (which stops the task),
unregisters the task and deletes the service. `install.bat` and
`uninstall.bat` call these scripts for manual use.

Certificate setup invokes `mkcert.exe -install` and `mkcert.exe localhost
127.0.0.1 ::1` directly as the original user instead of launching
`generate_certificate.bat`. Pre-install cleanup invokes the service-mode
PowerShell script directly, and uninstall uses a hidden PowerShell entry.
These changes avoid the brief `cmd.exe` window that batch-file launches caused
during installation and removal. The `.bat` files remain only as manual
helpers.

The installer no longer bundles NSSM. The current generated artifact is
`windows\Output\pywebdriver_win32_installer.exe` (85,951,176 bytes), SHA-256:

```text
C6B942A035FA68C7C132FE8473BE20EFA356E2B1D0BB472FFC1A912228C8D3A8
```

Recompiling changes this hash; record the new value with the release.

See `redist\README-GHOSTSCRIPT.txt` for provenance and the SHA-256 checksum.
Virtual ZPL Printer is only a local test endpoint and is not included in the
installer.

### Printer compatibility

- Standard office/PDF-capable Windows printers: normal `printto` path first,
  Ghostscript fallback.
- Universal Document Converter: must run in the signed-in desktop session. Its
  LocalSystem/spooler path hangs in the vendor's user-session engine.
- VFDPrinter: requires the separately installed Bluelight VFDBox application
  and an active linked VFD device. A Pywebdriver installation does not bundle
  or configure VFDBox. Raw ZPL printers are handled by the unchanged `RAW`
  `WritePrinter` path.

## Tested toolchain

- Python 3.6.8 (32-bit), Windows x86 executable
- PyInstaller 4.0
- pywin32 305
- Inno Setup 6.2.2

The build used Python 3.6-compatible runtime dependencies: Flask 2.0.3,
Werkzeug 2.0.3, Flask-Babel 2.0.0, Flask-Cors 3.0.10, Babel 2.9.1,
dataclasses 0.8, pyserial 3.5, pyusb 1.2.1, netifaces 0.11.0,
simplejson 3.17.6, pycountry 18.12.8, Unidecode 1.3.6, pypostelium 0.0.5,
pyposdisplay 0.0.8, python-escpos 3.0a8, PyYAML 6.0.1, qrcode 6.1,
python-barcode 0.16.0, viivakoodi 0.8.0, Pillow 8.4.0, windows-curses 2.4.2,
and the akretion py-xml-escpos `py3` branch (`xmlescpos`).

## Build

The supervisor requires the `win32serviceutil`, `win32service`, `win32event`,
`win32com.client`, `servicemanager`, `pythoncom` and `pywintypes` modules that
are already part of the pywin32 dependency. They are explicitly listed as
PyInstaller hidden imports. Use the 32-bit interpreter for both PyInstaller and
its dependency path, then compile the installer:

```powershell
$env:PYTHONPATH = 'C:\path\to\win32-build-deps'
cd windows
py -3.6-32 -m PyInstaller --noconfirm --clean pywebdriver.spec
& 'C:\Program Files (x86)\Inno Setup 6\ISCC.exe' setup.iss
```

The compiled installer is written to `windows\Output\pywebdriver_win32_installer.exe`.
The generated `windows\dist` directory is not intended to be committed.
