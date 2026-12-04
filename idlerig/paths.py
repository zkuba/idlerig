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
    """``--xmrig-path`` is strict: if it is wrong the answer is None, with no silent
    fallback. A stale path from the config file is only a hint and falls through."""
    if cli_path:
        return find_xmrig(cli_path)
    if configured:
        found = find_xmrig(configured)
        if found:
            return found
    return find_xmrig(None)
