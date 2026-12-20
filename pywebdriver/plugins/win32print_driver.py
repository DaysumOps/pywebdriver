# Copyright (C) 2020-Today Akretion (http://www.akretion.com).
# @author Pierrick Brun <pierrick.brun@akretion.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

import base64
import glob
import logging
import os
import shutil
import subprocess
import tempfile

from flask import jsonify, make_response, request

from pywebdriver import app, config, drivers

from .base_driver import AbstractDriver

_logger = logging.getLogger(__name__)

try:  # noqa: C901
    import win32api
    import win32print
except ImportError:
    installed = False
    print("WIN32: win32print python library not installed")
else:

    class Win32printDriver(AbstractDriver):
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
            hPrinter = win32print.OpenPrinter(printer)
            try:
                win32print.StartDocPrinter(hPrinter, 1, (title, None, "RAW"))
                try:
                    win32print.StartPagePrinter(hPrinter)
                    win32print.WritePrinter(hPrinter, base64.b64decode(data))
                    win32print.EndPagePrinter(hPrinter)
                finally:
                    win32print.EndDocPrinter(hPrinter)
            finally:
                win32print.ClosePrinter(hPrinter)
            return 0

        def printPdf(self, printer, data, title="Pywebdriver"):
            try:
                return self.printPdfWithShellExecute(printer, data, title)
            except Exception as shell_error:
                ghostscript = self._get_ghostscript_path()
                if not ghostscript:
                    raise
                _logger.warning(
                    "ShellExecute PDF printing failed (%s); retrying with "
                    "Ghostscript.",
                    shell_error,
                )
                return self.printPdfWithGhostscript(
                    ghostscript, printer, data
                )

        def printPdfWithGhostscript(self, ghostscript, printer, data):
            """Print a PDF to a named Windows printer without a desktop shell."""
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as pdf_file:
                pdf_file.write(base64.b64decode(data))
                pdf_path = pdf_file.name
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
                try:
                    os.unlink(pdf_path)
                except OSError:
                    pass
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
            """Print to the named printer using the normal Windows printto verb."""
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
                f.write(base64.b64decode(data))
                f.flush()
                filename = os.path.basename(f.name)
                dirname = os.path.dirname(f.name)
                result = win32api.ShellExecute(
                    0,
                    "printto",
                    filename,
                    '"{}"'.format(printer),
                    dirname,
                    0,
                )
                if isinstance(result, int) and result <= 32:
                    raise OSError(
                        "ShellExecute printto failed with code {}".format(
                            result
                        )
                    )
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
