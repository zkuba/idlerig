"""Where IdleRig and XMRig live on disk."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import Optional

from idlerig.fetch import installed_xmrig


def app_dir() -> Path:
    """Directory of IdleRig.exe when compiled, otherwise the current directory."""
    if "__compiled__" in globals():
        return Path(sys.argv[0]).resolve().parent
    return Path.cwd()


def find_xmrig(explicit: Optional[str]) -> Optional[Path]:
    """Locate XMRig.

    With ``explicit`` only that path is tried (a file, a path relative to IdleRig,
    or a name on PATH). Without it: next to IdleRig, then PATH, then the copy that
    IdleRig downloaded itself.
    """
    if explicit:
        path = Path(explicit)
        if not path.is_absolute() and not path.exists():
            path = app_dir() / explicit
            if not path.is_file() and shutil.which(explicit):
                path = Path(shutil.which(explicit))
        return path if path.is_file() else None
    for candidate in (app_dir() / "xmrig.exe", app_dir() / "xmrig"):
        if candidate.is_file():
            return candidate
    found = shutil.which("xmrig")
    if found:
        return Path(found)
    return installed_xmrig()


def locate_xmrig(cli_path: Optional[str], configured: Optional[str]) -> Optional[Path]:
    """``--xmrig-path`` does not silently pick another XMRig from next to IdleRig or from
    PATH, but a copy that IdleRig downloaded itself is accepted: a start script with a
    path that does not exist yet (the usual first run) then works from the second start
    on. If there is none either, the answer is None and the setup page offers the download.
    A stale path from the config file is only a hint and falls through."""
    if cli_path:
        return find_xmrig(cli_path) or installed_xmrig()
    if configured:
        found = find_xmrig(configured)
        if found:
            return found
    return find_xmrig(None)


def explicit_path_problem(cli_path: Optional[str]) -> Optional[str]:
    """A note for the log when ``--xmrig-path`` points nowhere and no downloaded copy exists."""
    if cli_path and locate_xmrig(cli_path, None) is None:
        return f"XMRig not found at --xmrig-path {cli_path}"
    return None
