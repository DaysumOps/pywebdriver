# -*- coding: utf-8 -*-
"""Small runtime helpers that do not import the Flask application."""

import os
import hashlib
import ssl
import threading
import traceback
import urllib.request

import certifi

LOG_MAX_BYTES = 2 * 1024 * 1024
LOG_BACKUPS = 3
GHOSTSCRIPT_URL = (
    'https://github.com/ArtifexSoftware/ghostpdl-downloads/releases/'
    'download/gs10081/gs10081w32.exe')
GHOSTSCRIPT_SHA256 = (
    '98cab662294b1983b5dfc53bbceabe96d0ee4058dbbe30f035197ac20fdc1e52')
GHOSTSCRIPT_MAX_BYTES = 80 * 1024 * 1024


def _download_log(log_path, message):
    if not log_path:
        return
    try:
        folder = os.path.dirname(log_path)
        if folder and not os.path.isdir(folder):
            os.makedirs(folder)
        with open(log_path, 'a', encoding='utf-8') as log:
            log.write(message.rstrip() + '\n')
    except OSError:
        pass


def download_ghostscript(destination, log_path=None, url=GHOSTSCRIPT_URL,
                         expected_sha256=GHOSTSCRIPT_SHA256):
    """Download the pinned official Ghostscript installer byte-for-byte."""
    try:
        _download_log(log_path, 'Downloading official Ghostscript installer.')
        context = ssl.create_default_context(cafile=certifi.where())
        request = urllib.request.Request(
            url, headers={'User-Agent': 'pywebdriver-installer'})
        digest = hashlib.sha256()
        total = 0
        with urllib.request.urlopen(request, context=context, timeout=60) as response:
            status = getattr(response, 'status', 200)
            if status != 200:
                raise RuntimeError('Unexpected HTTP status {}'.format(status))
            with open(destination, 'wb') as output:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > GHOSTSCRIPT_MAX_BYTES:
                        raise RuntimeError('Download exceeds expected size')
                    digest.update(chunk)
                    output.write(chunk)
        actual = digest.hexdigest().lower()
        if actual != expected_sha256.lower():
            raise RuntimeError(
                'Ghostscript SHA-256 mismatch: got {}, expected {}'.format(
                    actual, expected_sha256))
        _download_log(
            log_path,
            'Downloaded {} bytes; SHA-256 {}.'.format(total, actual))
        return total
    except BaseException:
        try:
            if os.path.exists(destination):
                os.remove(destination)
        except OSError:
            pass
        _download_log(log_path, traceback.format_exc())
        raise


def resolve_ssl_file(filename):
    """Resolve user-owned TLS files before the working/install directory."""
    if not filename or os.path.isabs(filename):
        return filename
    local_app_data = os.environ.get('LOCALAPPDATA')
    if local_app_data:
        user_file = os.path.join(local_app_data, 'Pywebdriver', filename)
        if os.path.isfile(user_file):
            return user_file
    return filename


class RotatingLogStream:
    """Thread-safe text stream that keeps stdout/stderr log files bounded."""

    def __init__(self, path, max_bytes=LOG_MAX_BYTES, backups=LOG_BACKUPS):
        self._path = path
        self._max_bytes = max_bytes
        self._backups = backups
        self._file = None
        self._size = 0
        self._lock = threading.RLock()
        if (os.path.exists(path) and
                os.path.getsize(path) >= self._max_bytes):
            self._rotate()
        else:
            self._file = open(
                path, 'a', buffering=1, encoding='utf-8', errors='replace',
                newline='')
            self._size = os.path.getsize(path)

    def _rotate(self):
        if self._file is not None:
            self._file.close()
        oldest = '{}.{}'.format(self._path, self._backups)
        if os.path.exists(oldest):
            os.remove(oldest)
        for index in range(self._backups - 1, 0, -1):
            source = '{}.{}'.format(self._path, index)
            if os.path.exists(source):
                os.replace(source, '{}.{}'.format(self._path, index + 1))
        if os.path.exists(self._path):
            os.replace(self._path, self._path + '.1')
        self._file = open(
            self._path, 'w', buffering=1, encoding='utf-8', errors='replace',
            newline='')
        self._size = 0

    def write(self, text):
        if not isinstance(text, str):
            raise TypeError('log stream expects text')
        if not text:
            return 0
        with self._lock:
            size = len(text.encode('utf-8', 'replace'))
            if self._size and self._size + size > self._max_bytes:
                self._rotate()
            written = self._file.write(text)
            self._size += size
            return written

    def flush(self):
        with self._lock:
            self._file.flush()

    def fileno(self):
        return self._file.fileno()

    def isatty(self):
        return False

    @property
    def closed(self):
        return self._file.closed

    @property
    def encoding(self):
        return self._file.encoding

    @property
    def errors(self):
        return self._file.errors

    @property
    def name(self):
        return self._file.name

    @property
    def mode(self):
        return self._file.mode

    def writable(self):
        return True

    def readable(self):
        return False

    def seekable(self):
        return False

    def close(self):
        with self._lock:
            self._file.close()
