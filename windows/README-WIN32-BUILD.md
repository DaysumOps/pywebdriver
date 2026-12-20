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
`%LOCALAPPDATA%\Pywebdriver` if the install directory is not writable).
Stdout/stderr logs rotate at 2 MiB and keep three backups; startup-error logs
rotate with one backup. This bounds crash-loop disk use. The
frozen executable changes to its own directory at startup so relative
`config.ini` and TLS certificate paths work regardless of the scheduler's
working directory. An unexpected windowed-application startup exception is
written to `pywebdriver-startup-error.log` in the first writable log
directory; this logging is independent of stdout/stderr so PyInstaller's
windowed `NullWriter` cannot hide the traceback. The report omits the current
directory and command-line arguments.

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
interactive application as well. If Task Scheduler's Stop or state query
fails, the supervisor reconnects and falls back to terminating only the
installed, non-supervisor `pywebdriver.exe` process; it never terminates its
own service process.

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
unregisters the task, deletes the service, and removes the user TLS key/logs
and legacy logs. `install.bat` and
`uninstall.bat` call these scripts for manual use.

### Installation security and validation

The installation directory and executable grant standard users read/execute
only. The previous `users-modify` ACL allowed a local user to replace code
executed by the LocalSystem supervisor. Upgrades run `icacls <app> /reset /T`
after stopping old processes to remove the old explicit Modify grants, and
legacy certificate/log files are removed from the installation directory.

The local TLS certificate and private key are generated by
`service_mode\generate_user_certificate.ps1` in the original user's
`%LOCALAPPDATA%\Pywebdriver` directory. Pywebdriver resolves relative
certificate/key names there before its working directory. They remain
available only to that user's profile. `generate_certificate.bat` is only a
manual helper and writes to the same user directory.

The installer obtains the interactive console user from
`Win32_ComputerSystem.UserName` rather than the account that approved UAC. It
aborts if no interactive user is signed in. It checks the return codes from
certificate generation, old-task/service removal, `sc.exe config`, service
failure recovery and startup, and aborts with the relevant log path on failure.
After starting the service it waits for the scheduled task to be Running
**and** verifies that `127.0.0.1:8099` is listening; a Task Scheduler process
stuck in a PyInstaller error dialog is therefore treated as a failed install.

Certificate setup invokes `generate_user_certificate.ps1` hidden as the original
user instead of launching `generate_certificate.bat` through `cmd.exe`.
Pre-install cleanup invokes the service-mode PowerShell script directly, and
uninstall uses a hidden PowerShell entry. These changes avoid the brief
`cmd.exe` window that batch-file launches caused during installation and
removal.

### Print input and temporary document safety

`Win32printDriver.printData()` validates the requested printer with
`OpenPrinter`/`GetPrinter` before either RAW or PDF printing. Empty names,
control characters, quotes and unavailable printers are rejected. This also
prevents a printer name from breaking out of the quoted `printto` argument.

The `printto` PDF path now closes its temporary file before calling the
handler, removes it immediately if `ShellExecute` fails, and schedules removal
300 seconds after a successful handoff. Files use the dedicated
`pywebdriver_*.pdf` prefix; the Ghostscript path still deletes its file in a
`finally` block. Each PDF print also removes stale files with that prefix that
are more than one hour old. This bounds retention of printed business
documents left in the user's temporary directory.

The installer no longer bundles NSSM. The current generated artifact is
`windows\Output\pywebdriver_win32_installer.exe` (85,948,685 bytes), SHA-256:

```text
2CF86E281112BB155F71DFE1736916ED6DF46284DE47E77AE81FEA1402EBE3A3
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
