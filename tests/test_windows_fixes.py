# -*- coding: utf-8 -*-
"""Regression tests for the Windows printing and runtime fixes."""

import concurrent.futures
import importlib.util
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

from pywebdriver_runtime import RotatingLogStream, resolve_ssl_file


def _load_win32_driver():
    """Load the driver with a tiny stub package, without starting Flask."""
    name = 'pywebdriver.plugins.win32print_driver'
    if name in sys.modules:
        return sys.modules[name]
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    package_dir = os.path.join(root, 'pywebdriver')
    from flask import Flask

    package = types.ModuleType('pywebdriver')
    package.__path__ = [package_dir]
    package.app = Flask('pywebdriver-test')
    package.config = {}
    package.drivers = {}
    plugins = types.ModuleType('pywebdriver.plugins')
    plugins.__path__ = [os.path.join(package_dir, 'plugins')]
    sys.modules['pywebdriver'] = package
    sys.modules['pywebdriver.plugins'] = plugins
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(package_dir, 'plugins', 'win32print_driver.py'))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@unittest.skipUnless(
    sys.platform == 'win32' and importlib.util.find_spec('win32print'),
    'Windows pywin32 is required for print driver tests',
)
class Win32PrintDriverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = _load_win32_driver()
        cls.driver_class = cls.module.Win32printDriver

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix='pywebdriver_test_')
        self.addCleanup(shutil.rmtree, self.temp_dir, True)
        self.gettempdir = mock.patch.object(
            self.module.tempfile, 'gettempdir', return_value=self.temp_dir)
        self.gettempdir.start()
        self.addCleanup(self.gettempdir.stop)
        self.driver = self.driver_class()

    def test_printer_name_rejects_empty_and_argument_breaking_values(self):
        for value in ('', '   ', 'Office " PDF', 'Bad\r\nName', None):
            with self.assertRaises(ValueError):
                self.driver._resolve_printer_name(value)

    def test_printer_name_requires_an_installed_printer(self):
        with mock.patch.object(
                self.module.win32print, 'OpenPrinter',
                side_effect=RuntimeError('not found')):
            with self.assertRaises(ValueError):
                self.driver._resolve_printer_name('Missing Printer')

    def test_printer_name_returns_canonical_installed_name(self):
        handle = object()
        with mock.patch.object(
                self.module.win32print, 'OpenPrinter',
                return_value=handle) as opened, mock.patch.object(
                    self.module.win32print, 'GetPrinter',
                    return_value={'pPrinterName': 'Office PDF'}), mock.patch.object(
                        self.module.win32print, 'ClosePrinter') as closed:
            self.assertEqual(
                self.driver._resolve_printer_name('office pdf'),
                'Office PDF')
        opened.assert_called_once_with('office pdf')
        closed.assert_called_once_with(handle)

    def test_invalid_base64_creates_no_file_and_never_falls_back(self):
        encoded = 'not-valid-base64!!!'
        with mock.patch.object(
                self.driver_class, '_get_ghostscript_path') as ghostscript:
            with self.assertRaises(ValueError):
                self.driver.printPdf('Office PDF', encoded)
        ghostscript.assert_not_called()
        self.assertEqual(os.listdir(self.temp_dir), [])

    def test_only_shell_handoff_errors_trigger_ghostscript_fallback(self):
        encoded = 'JVBERi0='  # b'%PDF-'
        with mock.patch.object(
                self.driver, '_print_pdf_with_shell_execute',
                side_effect=self.module.PdfShellExecuteError('no handler')
        ), mock.patch.object(
            self.driver_class, '_get_ghostscript_path', return_value='gs.exe'
        ), mock.patch.object(
            self.driver, '_print_pdf_with_ghostscript', return_value=0
        ) as fallback:
            self.assertEqual(self.driver.printPdf('Office PDF', encoded), 0)
        fallback.assert_called_once_with(
            'gs.exe', 'Office PDF', b'%PDF-', 'Pywebdriver')

    def test_non_shell_errors_do_not_trigger_fallback(self):
        with mock.patch.object(
                self.driver, '_print_pdf_with_shell_execute',
                side_effect=OSError('disk full')
        ), mock.patch.object(
            self.driver_class, '_get_ghostscript_path') as ghostscript:
            with self.assertRaises(OSError):
                self.driver.printPdf('Office PDF', 'JVBERi0=')
        ghostscript.assert_not_called()

    def test_temp_pdf_uses_sanitized_title_and_is_removed_with_directory(self):
        path = self.driver._create_temp_pdf(b'%PDF-', 'Invoice: 123/abc?')
        self.assertEqual(os.path.basename(path), 'Invoice_ 123_abc_.pdf')
        self.assertTrue(os.path.isfile(path))
        parent = os.path.dirname(path)
        self.assertTrue(os.path.basename(parent).startswith(
            self.module.TEMP_PDF_PREFIX))
        self.driver._remove_temp_file(path)
        self.assertFalse(os.path.exists(path))
        self.assertFalse(os.path.exists(parent))

    def test_failed_shell_handoff_removes_temp_pdf(self):
        with mock.patch.object(
                self.module.win32api, 'ShellExecute', return_value=5):
            with self.assertRaises(self.module.PdfShellExecuteError):
                self.driver._print_pdf_with_shell_execute(
                    'Office PDF', b'%PDF-', 'Invoice')
        self.assertEqual(os.listdir(self.temp_dir), [])

    def test_shell_handoff_uses_title_and_schedules_cleanup(self):
        with mock.patch.object(
                self.module.win32api, 'ShellExecute', return_value=42
        ) as execute, mock.patch.object(
            self.driver_class, '_schedule_temp_file_cleanup'
        ) as schedule:
            result = self.driver._print_pdf_with_shell_execute(
                'Office PDF', b'%PDF-', 'My: Invoice')
        self.assertEqual(result, 0)
        args = execute.call_args[0]
        self.assertEqual(args[2], 'My_ Invoice.pdf')
        self.assertTrue(args[3].startswith('"Office PDF"'))
        path = os.path.join(args[4], args[2])
        schedule.assert_called_once_with(path)
        self.assertTrue(os.path.isfile(path))
        self.driver._remove_temp_file(path)

    def test_ghostscript_uses_title_and_removes_temp_pdf_after_run(self):
        completed = mock.Mock(returncode=0, stdout=b'', stderr=b'')
        with mock.patch.object(
                self.module.subprocess, 'run', return_value=completed) as run:
            result = self.driver._print_pdf_with_ghostscript(
                'gs.exe', 'Office PDF', b'%PDF-', 'Ghostscript: Invoice')
        self.assertEqual(result, 0)
        command = run.call_args[0][0]
        pdf_path = command[-1]
        self.assertEqual(os.path.basename(pdf_path),
                         'Ghostscript_ Invoice.pdf')
        self.assertFalse(os.path.exists(pdf_path))
        self.assertEqual(os.listdir(self.temp_dir), [])

    def test_stale_temp_files_and_directories_are_removed_only_when_old(self):
        old = os.path.join(self.temp_dir, 'pywebdriver_old.pdf')
        fresh = os.path.join(self.temp_dir, 'pywebdriver_fresh.pdf')
        unrelated = os.path.join(self.temp_dir, 'invoice.pdf')
        for path in (old, fresh, unrelated):
            with open(path, 'wb') as handle:
                handle.write(b'%PDF-')
        old_dir = tempfile.mkdtemp(
            prefix=self.module.TEMP_PDF_PREFIX, dir=self.temp_dir)
        old_pdf = os.path.join(old_dir, 'Old.pdf')
        with open(old_pdf, 'wb') as handle:
            handle.write(b'%PDF-')
        old_time = 0  # 1970, definitely older than one hour
        for path in (old, old_pdf, old_dir):
            os.utime(path, (old_time, old_time))

        self.driver._cleanup_stale_temp_files()

        self.assertFalse(os.path.exists(old))
        self.assertFalse(os.path.exists(old_dir))
        self.assertTrue(os.path.exists(fresh))
        self.assertTrue(os.path.exists(unrelated))


class RuntimeHelperTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix='pywebdriver_runtime_test_')
        self.addCleanup(shutil.rmtree, self.temp_dir, True)

    def test_ssl_resolution_uses_existing_user_file(self):
        user_dir = os.path.join(self.temp_dir, 'Pywebdriver')
        os.makedirs(user_dir)
        cert = os.path.join(user_dir, 'localhost.pem')
        with open(cert, 'w') as handle:
            handle.write('certificate')
        with mock.patch.dict(os.environ, {'LOCALAPPDATA': self.temp_dir}):
            self.assertEqual(resolve_ssl_file('localhost.pem'), cert)
            self.assertEqual(resolve_ssl_file('other.pem'), 'other.pem')

    def test_ssl_resolution_handles_empty_absolute_and_directory_values(self):
        user_dir = os.path.join(self.temp_dir, 'Pywebdriver')
        os.makedirs(os.path.join(user_dir, 'is-a-directory'))
        with mock.patch.dict(os.environ, {'LOCALAPPDATA': self.temp_dir}):
            self.assertEqual(resolve_ssl_file(''), '')
            self.assertEqual(resolve_ssl_file(None), None)
            self.assertEqual(
                resolve_ssl_file('is-a-directory'), 'is-a-directory')
            absolute = os.path.join(self.temp_dir, 'absolute.pem')
            self.assertEqual(resolve_ssl_file(absolute), absolute)

    def test_rotating_log_stream_is_bounded(self):
        path = os.path.join(self.temp_dir, 'app.log')
        stream = RotatingLogStream(path, max_bytes=100, backups=2)
        for index in range(30):
            stream.write('line {:02d} abcdefghijklmnopqrstuvwxyz\n'.format(
                index))
        stream.flush()
        stream.close()
        files = os.listdir(self.temp_dir)
        self.assertTrue(os.path.exists(path))
        self.assertTrue(os.path.exists(path + '.1'))
        self.assertTrue(os.path.exists(path + '.2'))
        self.assertFalse(os.path.exists(path + '.3'))
        for name in files:
            self.assertLessEqual(
                os.path.getsize(os.path.join(self.temp_dir, name)), 100)

    def test_rotating_log_stream_supports_concurrent_writers(self):
        path = os.path.join(self.temp_dir, 'threaded.log')
        stream = RotatingLogStream(path, max_bytes=512, backups=3)

        def writer(worker):
            for index in range(80):
                stream.write(
                    'worker={} line={:03d} payload\n'.format(worker, index))
                stream.flush()

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            futures = [pool.submit(writer, worker) for worker in range(8)]
            for future in futures:
                future.result()
        stream.close()
        self.assertTrue(os.path.exists(path))
        for name in os.listdir(self.temp_dir):
            self.assertLessEqual(
                os.path.getsize(os.path.join(self.temp_dir, name)), 512)


if __name__ == '__main__':
    unittest.main()
