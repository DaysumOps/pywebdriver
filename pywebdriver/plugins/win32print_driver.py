# Copyright (C) 2020-Today Akretion (http://www.akretion.com).
# @author Pierrick Brun <pierrick.brun@akretion.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

import base64
import binascii
import glob
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time

from flask import jsonify, make_response, request

from pywebdriver import app, config, drivers

from .base_driver import AbstractDriver

_logger = logging.getLogger(__name__)
TEMP_PDF_PREFIX = 'pywebdriver_'
TEMP_PDF_CLEANUP_DELAY = 300
TEMP_PDF_MAX_AGE = 3600
INVALID_JOB_NAME_CHARS = '<>:"/\\|?*'
RESERVED_JOB_NAMES = {
    'CON', 'PRN', 'AUX', 'NUL',
    'COM1', 'COM2', 'COM3', 'COM4', 'COM5', 'COM6', 'COM7', 'COM8', 'COM9',
    'LPT1', 'LPT2', 'LPT3', 'LPT4', 'LPT5', 'LPT6', 'LPT7', 'LPT8', 'LPT9',
}


class PdfShellExecuteError(OSError):
    """The Windows printto handoff itself failed."""

try:  # noqa: C901
    import win32api
    import win32print
except ImportError:
    installed = False
    print("WIN32: win32print python library not installed")
else:

    class Win32printDriver(AbstractDriver):
        @staticmethod
        def _safe_job_name(title):
            """Return a title usable as a Windows PDF file/job name."""
            value = str(title or 'Pywebdriver').strip()
            value = ''.join(
                '_' if ord(char) < 32 or char in INVALID_JOB_NAME_CHARS
                else char for char in value)
            value = value.strip(' .')[:80].strip(' .')
            if not value or value.upper() in RESERVED_JOB_NAMES:
                value = 'Pywebdriver'
            return value

        @staticmethod
        def _decode_base64(data):
            """Decode one base64 payload before any temporary file is made."""
            if isinstance(data, str):
                try:
                    raw = data.encode('ascii')
                except UnicodeEncodeError as exc:
                    raise ValueError('Invalid base64 print data') from exc
            elif isinstance(data, (bytes, bytearray)):
                raw = bytes(data)
            else:
                raise ValueError('Base64 print data must be text or bytes')
            try:
                return base64.b64decode(b''.join(raw.split()), validate=True)
            except (binascii.Error, ValueError) as exc:
                raise ValueError('Invalid base64 print data') from exc

        @classmethod
        def _remove_temp_file(cls, path):
            try:
                os.unlink(path)
            except OSError:
                pass
            parent = os.path.dirname(path)
            if (os.path.basename(parent).startswith(TEMP_PDF_PREFIX) and
                    os.path.isdir(parent) and not os.path.islink(parent)):
                try:
                    os.rmdir(parent)
                except OSError:
                    pass

        @classmethod
        def _create_temp_pdf(cls, pdf_bytes, title):
            """Create a uniquely located PDF named with the print job title."""
            folder = tempfile.mkdtemp(prefix=TEMP_PDF_PREFIX)
            path = os.path.join(folder, cls._safe_job_name(title) + '.pdf')
            try:
                with open(path, 'xb') as pdf_file:
                    pdf_file.write(pdf_bytes)
            except Exception:
                cls._remove_temp_file(path)
                raise
            return path

        @classmethod
        def _cleanup_stale_temp_files(cls):
            """Remove old PDFs left by an earlier crashed or terminated app."""
            temp_dir = tempfile.gettempdir()
            now = time.time()
            try:
                names = os.listdir(temp_dir)
            except OSError:
                return
            for name in names:
                if not name.startswith(TEMP_PDF_PREFIX):
                    continue
                path = os.path.join(temp_dir, name)
                try:
                    if now - os.path.getmtime(path) < TEMP_PDF_MAX_AGE:
                        continue
                    if os.path.isdir(path) and not os.path.islink(path):
                        shutil.rmtree(path)
                    elif (name.endswith('.pdf') and
                          os.path.isfile(path)):
                        os.unlink(path)
                except OSError:
                    continue

        @staticmethod
        def _schedule_temp_file_cleanup(path):
            timer = threading.Timer(
                TEMP_PDF_CLEANUP_DELAY,
                Win32printDriver._remove_temp_file,
                (path,),
            )
            timer.daemon = True
            timer.start()

        @staticmethod
        def _resolve_printer_name(printer):
            """Return the canonical name of an installed, accessible printer."""
            if not isinstance(printer, str) or not printer.strip():
                raise ValueError('A printer name is required')
            if any(ord(char) < 32 or char == '"' for char in printer):
                raise ValueError('Invalid character in printer name')
            handle = None
            try:
                handle = win32print.OpenPrinter(printer)
                info = win32print.GetPrinter(handle, 2)
                canonical = info.get('pPrinterName') or printer
                if canonical.casefold() != printer.casefold():
                    raise ValueError('Unknown printer: {!r}'.format(printer))
                return canonical
            except ValueError:
                raise
            except Exception:
                raise ValueError('Unknown or inaccessible printer: {!r}'.format(
                    printer))
            finally:
                if handle is not None:
                    win32print.ClosePrinter(handle)

        def get_vendor_product(self):
            return "windows-icon"

        def get_status(self, **params):
            messages = []
            for printer in win32print.EnumPrinters(
                win32print.PRINTER_ENUM_NAME, None, 5
            ):
                messages.append(printer["pPrinterName"])
            state = {
                "status": "connected",
                "messages": messages,
            }
            return state

        def printData(self, printer, data, title="Pywebdriver", options=None):
            printer = self._resolve_printer_name(printer)
            if options and options.get("raw"):
                copies = options.get("copies") or 1
                i = 0
                while i < copies:
                    res = self.printRaw(printer, data, title)
                    i = i + 1
                    if res != 0:
                        return res
                return 0
            else:
                return self.printPdf(printer, data, title)

        @staticmethod
        def _get_ghostscript_path():
            """Return a Ghostscript console executable for headless printing."""
            candidates = [
                os.environ.get("PYWEBDRIVER_GHOSTSCRIPT", "").strip(),
                config.get(
                    "win32print_driver",
                    "ghostscript_path",
                    fallback="",
                ).strip(),
            ]
            for executable in ("gswin64c.exe", "gswin32c.exe"):
                located = shutil.which(executable)
                if located:
                    candidates.append(located)
            for env_name in ("ProgramFiles", "ProgramFiles(x86)"):
                program_files = os.environ.get(env_name)
                if not program_files:
                    continue
                for executable in ("gswin64c.exe", "gswin32c.exe"):
                    pattern = os.path.join(
                        program_files, "gs", "gs*", "bin", executable
                    )
                    matches = glob.glob(pattern)
                    matches.sort(key=os.path.getmtime, reverse=True)
                    candidates.extend(matches)
            for candidate in candidates:
                if candidate and os.path.isfile(candidate):
                    return candidate
            return None

        def printRaw(self, printer, data, title):
            raw_data = self._decode_base64(data)
            hPrinter = win32print.OpenPrinter(printer)
            try:
                win32print.StartDocPrinter(hPrinter, 1, (title, None, "RAW"))
                try:
                    win32print.StartPagePrinter(hPrinter)
                    win32print.WritePrinter(hPrinter, raw_data)
                    win32print.EndPagePrinter(hPrinter)
                finally:
                    win32print.EndDocPrinter(hPrinter)
            finally:
                win32print.ClosePrinter(hPrinter)
            return 0

        def printPdf(self, printer, data, title="Pywebdriver"):
            self._cleanup_stale_temp_files()
            # Decode outside the fallback try: bad input or a temporary-file
            # error must not be reported as a ShellExecute failure and must
            # not cause a second print attempt.
            pdf_bytes = self._decode_base64(data)
            try:
                return self._print_pdf_with_shell_execute(
                    printer, pdf_bytes, title)
            except PdfShellExecuteError as shell_error:
                ghostscript = self._get_ghostscript_path()
                if not ghostscript:
                    raise
                _logger.warning(
                    "ShellExecute PDF printing failed (%s); retrying with "
                    "Ghostscript.",
                    shell_error,
                )
                return self._print_pdf_with_ghostscript(
                    ghostscript, printer, pdf_bytes, title)

        def printPdfWithGhostscript(
                self, ghostscript, printer, data, title="Pywebdriver"):
            return self._print_pdf_with_ghostscript(
                ghostscript, printer, self._decode_base64(data), title)

        def _print_pdf_with_ghostscript(
                self, ghostscript, printer, pdf_bytes, title="Pywebdriver"):
            """Print a PDF to a named Windows printer without a desktop shell."""
            pdf_path = self._create_temp_pdf(pdf_bytes, title)
            command = [
                ghostscript,
                "-dBATCH",
                "-dNOPAUSE",
                "-dSAFER",
                "-dPrinted",
                "-dNoCancel",
                "-sDEVICE=mswinpr2",
                "-sOutputFile=%printer%{}".format(printer),
                pdf_path,
            ]
            try:
                completed = subprocess.run(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=120,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            finally:
                self._remove_temp_file(pdf_path)
            if completed.returncode != 0:
                details = (
                    completed.stderr or completed.stdout or b""
                ).decode("utf-8", "replace")
                raise RuntimeError(
                    "Ghostscript could not print to {!r} (exit {}): {}".format(
                        printer, completed.returncode, details[-1000:].strip()
                    )
                )
            return 0

        def printPdfWithShellExecute(self, printer, data, title="Pywebdriver"):
            return self._print_pdf_with_shell_execute(
                printer, self._decode_base64(data), title)

        def _print_pdf_with_shell_execute(
                self, printer, pdf_bytes, title="Pywebdriver"):
            """Print to the named printer using the normal Windows printto verb."""
            path = self._create_temp_pdf(pdf_bytes, title)
            filename = os.path.basename(path)
            dirname = os.path.dirname(path)
            try:
                try:
                    result = win32api.ShellExecute(
                        0,
                        "printto",
                        filename,
                        '"{}"'.format(printer),
                        dirname,
                        0,
                    )
                except Exception as exc:
                    raise PdfShellExecuteError(
                        "ShellExecute printto failed: {}".format(exc)
                    ) from exc
                if isinstance(result, int) and result <= 32:
                    raise PdfShellExecuteError(
                        "ShellExecute printto failed with code {}".format(
                            result
                        )
                    )
            except Exception:
                self._remove_temp_file(path)
                raise
            # The print handler opens the file asynchronously. Keep it long
            # enough for the spooler to consume it, then remove the report.
            self._schedule_temp_file_cleanup(path)
            return 0

    drivers["win32print"] = Win32printDriver()

    @app.route("/cups/printData", methods=["POST", "GET", "PUT"])
    @app.route("/printers/printData", methods=["POST", "GET", "PUT"])
    def printersapi():
        args = []
        kwargs = {}
        if request.json:
            args = request.json.get("args", [])
            kwargs = request.json.get("kwargs", {})
        if request.args:
            kwargs = request.args.to_dict()
        driver = drivers["win32print"]
        try:
            result = driver.printData(*args, **kwargs)
        # TODO we should implement all cups error
        except Exception as e:
            err = str(e)
            return make_response(
                jsonify(
                    {
                        "cups_error": "IPPError",
                        "cups_error_status": err,
                        "cups_error_description": err,
                    }
                ),
                400,
            )
        return jsonify(jsonrpc="2.0", result=result)
