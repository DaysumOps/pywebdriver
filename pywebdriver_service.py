# -*- coding: utf-8 -*-
"""Standalone Windows service supervisor for the interactive Pywebdriver task.

The service never runs the Flask application in session 0.  It only starts,
stops and watches the scheduled task; the task runs pywebdriver.exe in the
logged-in user's desktop session so user-session print drivers keep working.
"""

import logging
import os
import signal
import sys
import time

import pythoncom
import servicemanager
import win32com.client
import win32event
import win32service
import win32serviceutil

TASK_NAME = 'Pywebdriver Desktop'
POLL_INTERVAL_MS = 5000
TASK_STATE_DISABLED = 1
TASK_STATE_QUEUED = 2
TASK_STATE_RUNNING = 4

LOG_DIR = os.path.join(
    os.environ.get('ProgramData', r'C:\ProgramData'), 'Pywebdriver')
LOG_FILE = os.path.join(LOG_DIR, 'supervisor.log')


def _configure_logger():
    logger = logging.getLogger('pywebdriver.supervisor')
    logger.setLevel(logging.INFO)
    if logger.handlers:
        return logger
    try:
        if not os.path.isdir(LOG_DIR):
            os.makedirs(LOG_DIR)
        handler = logging.FileHandler(LOG_FILE, encoding='utf-8')
        handler.setFormatter(logging.Formatter(
            '%(asctime)s [%(levelname)s] %(message)s'))
        logger.addHandler(handler)
    except OSError:
        # The service still works when ProgramData is not writable.
        logger.addHandler(logging.NullHandler())
    return logger


LOGGER = _configure_logger()


class PywebdriverSupervisor(win32serviceutil.ServiceFramework):
    _svc_name_ = 'Pywebdriver'
    _svc_display_name_ = 'Pywebdriver'
    _svc_description_ = (
        'Starts, stops and monitors the Pywebdriver Desktop scheduled task '
        'in the logged-in user session.'
    )

    def __init__(self, args):
        win32serviceutil.ServiceFramework.__init__(self, args)
        self.hWaitStop = win32event.CreateEvent(None, 0, 0, None)
        self._scheduler = None
        self._task = None
        self._last_error = None
        self._last_error_logged_at = 0
        self._last_state = None

    def SvcStop(self):
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        win32event.SetEvent(self.hWaitStop)

    def SvcShutdown(self):
        self.SvcStop()

    def _connect(self):
        if self._task is None:
            scheduler = win32com.client.Dispatch('Schedule.Service')
            scheduler.Connect()
            folder = scheduler.GetFolder('\\')
            self._scheduler = scheduler
            self._task = folder.GetTask(TASK_NAME)
        return self._task

    def _reset_connection(self):
        self._task = None
        self._scheduler = None

    def _log_error(self, message, exc):
        error = '{}: {}'.format(message, exc)
        now = time.time()
        if error != self._last_error or now - self._last_error_logged_at >= 60:
            LOGGER.error(error)
            self._last_error = error
            self._last_error_logged_at = now
        self._reset_connection()

    def _ensure_task(self):
        try:
            task = self._connect()
            state = int(task.State)
            if state != self._last_state:
                LOGGER.info('Desktop task state is now %s', state)
                self._last_state = state
            if state == TASK_STATE_RUNNING or state == TASK_STATE_QUEUED:
                self._last_error = None
                return
            if state == TASK_STATE_DISABLED:
                return
            LOGGER.info('Desktop task is not running; starting it')
            task.Run(None)
            self._last_error = None
        except Exception as exc:
            self._log_error('Could not monitor or start the desktop task', exc)

    def _stop_task(self):
        stopped = False
        try:
            task = self._connect()
            raw_state = task.State
            if raw_state is None:
                raise RuntimeError('Task Scheduler returned no task state')
            state = int(raw_state)
            if state == TASK_STATE_RUNNING or state == TASK_STATE_QUEUED:
                LOGGER.info('Stopping the desktop task')
                # IRegisteredTask::Stop takes a LONG flags argument; zero is
                # the only valid value (True is rejected with E_INVALIDARG).
                task.Stop(0)
                deadline = time.time() + 10
                while time.time() < deadline:
                    time.sleep(0.25)
                    current = task.State
                    if current is not None and int(current) not in (
                            TASK_STATE_RUNNING, TASK_STATE_QUEUED):
                        stopped = True
                        break
                if not stopped:
                    raise RuntimeError(
                        'Task Scheduler did not stop the desktop task')
            else:
                stopped = True
        except Exception as exc:
            LOGGER.error('Could not stop the desktop task: %s', exc)
        finally:
            self._reset_connection()
        if not stopped:
            self._terminate_application_processes()
        return stopped

    def _terminate_application_processes(self):
        """Fallback when Task Scheduler cannot stop the interactive process."""
        try:
            locator = win32com.client.Dispatch(
                'WbemScripting.SWbemLocator')
            wmi = locator.ConnectServer('.', 'root\\cimv2')
            processes = wmi.ExecQuery(
                "SELECT ProcessId, ExecutablePath, CommandLine "
                "FROM Win32_Process WHERE Name = 'pywebdriver.exe'")
            expected = os.path.normcase(os.path.abspath(sys.executable))
            terminated = 0
            for process in processes:
                executable = getattr(process, 'ExecutablePath', None)
                command = getattr(process, 'CommandLine', None) or ''
                if int(process.ProcessId) == os.getpid():
                    continue
                if '--supervisor' in command:
                    continue
                if executable and os.path.normcase(executable) == expected:
                    LOGGER.warning(
                        'Terminating orphaned interactive process %s',
                        process.ProcessId)
                    os.kill(int(process.ProcessId), signal.SIGTERM)
                    terminated += 1
            if not terminated:
                LOGGER.error(
                    'No orphaned interactive Pywebdriver process was found')
            return bool(terminated)
        except Exception as exc:
            LOGGER.error('Could not terminate the interactive process: %s', exc)
            return False

    def SvcDoRun(self):
        servicemanager.LogMsg(
            servicemanager.EVENTLOG_INFORMATION_TYPE,
            servicemanager.PYS_SERVICE_STARTED,
            (self._svc_name_, ''),
        )
        LOGGER.info('Pywebdriver supervisor service started')
        self.ReportServiceStatus(win32service.SERVICE_RUNNING)
        pythoncom.CoInitialize()
        try:
            self._ensure_task()
            while win32event.WaitForSingleObject(
                    self.hWaitStop, POLL_INTERVAL_MS) != win32event.WAIT_OBJECT_0:
                self._ensure_task()
        finally:
            self._stop_task()
            LOGGER.info('Pywebdriver supervisor service stopped')
            pythoncom.CoUninitialize()


def main():
    servicemanager.Initialize()
    servicemanager.PrepareToHostSingle(PywebdriverSupervisor)
    servicemanager.StartServiceCtrlDispatcher()


if __name__ == '__main__':
    main()
