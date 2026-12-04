"""Start IdleRig when the user logs in (no administrator rights needed).

* Windows: a value under ``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run``
* Linux:   ``~/.config/autostart/idlerig.desktop`` (XDG autostart)

This is deliberately a per-user logon entry and not a service: a service runs
in session 0, where IdleRig could neither see keyboard input nor the lock
screen, and would have no tray icon.
"""

from __future__ import annotations

import logging
import os
import shlex
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

log = logging.getLogger(__name__)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "IdleRig"


def launch_command() -> List[str]:
    """Command line that starts this IdleRig the same way it is running now."""
    if "__compiled__" in globals():
        return [str(Path(sys.argv[0]).resolve())]
    exe = Path(sys.executable)
    if sys.platform == "win32":
        pythonw = exe.with_name("pythonw.exe")  # no console window
        if pythonw.exists():
            exe = pythonw
    return [str(exe), "-m", "idlerig"]


def _desktop_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "autostart" / "idlerig.desktop"


def is_enabled() -> bool:
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                winreg.QueryValueEx(key, VALUE_NAME)
            return True
        except OSError:
            return False
    return _desktop_path().is_file()


def set_enabled(enabled: bool, command: Optional[List[str]] = None) -> None:
    """Turn the logon entry on or off. Raises OSError if it cannot be written."""
    cmd = command or launch_command()
    if sys.platform == "win32":
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, subprocess.list2cmdline(cmd))
            else:
                try:
                    winreg.DeleteValue(key, VALUE_NAME)
                except FileNotFoundError:
                    pass
        return
    path = _desktop_path()
    if not enabled:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=IdleRig\n"
        "Comment=Mine Monero with idle CPU time\n"
        f"Exec={' '.join(shlex.quote(c) for c in cmd)}\n"
        "Terminal=false\n"
        "X-GNOME-Autostart-enabled=true\n",
        encoding="utf-8")
