"""Stop IdleRig when its Nuitka onefile launcher disappears.

A onefile build is two processes: a small bootstrap that unpacks the program and
starts it as a child. Killing only the bootstrap (Task Manager, ``kill -9``) used
to leave IdleRig and XMRig running with nobody to stop them. The bootstrap tells its
child who it is through ``NUITKA_ONEFILE_PARENT``; this watcher notices when that
process is gone and asks IdleRig to shut down cleanly, which also stops XMRig.

Nothing happens for source runs or other launchers: IdleRig is *meant* to outlive a
``run_idlerig.bat`` that has finished.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from typing import Callable, Optional

log = logging.getLogger(__name__)

PARENT_ENV = "NUITKA_ONEFILE_PARENT"


def launcher_pid(environ=None) -> Optional[int]:
    """The onefile launcher's PID, or None when we were not started by one."""
    raw = (environ if environ is not None else os.environ).get(PARENT_ENV, "").strip()
    try:
        pid = int(raw)
    except ValueError:
        return None
    return pid if pid > 0 and pid != os.getpid() else None


def process_alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k32.WaitForSingleObject.restype = wintypes.DWORD
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = k32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return False  # gone (or not ours to look at: the launcher is always ours)
        try:
            return k32.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT: still running
        finally:
            k32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def watch_launcher(on_gone: Callable[[], None], interval: float = 1.0,
                   stop: Optional[threading.Event] = None, environ=None,
                   alive: Callable[[int], bool] = process_alive) -> Optional[threading.Thread]:
    """Call ``on_gone`` once when the onefile launcher is gone. Returns the thread, or None."""
    pid = launcher_pid(environ)
    if pid is None:
        return None
    stop = stop or threading.Event()

    def loop() -> None:
        while not stop.wait(interval):
            if not alive(pid):
                log.warning("The launcher process %d is gone; shutting down", pid)
                on_gone()
                return

    t = threading.Thread(target=loop, name="launcher-watch", daemon=True)
    t.start()
    return t
