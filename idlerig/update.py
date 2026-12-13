"""Self-update for the compiled IdleRig build.

On start IdleRig asks GitHub (once, in the background) whether a newer release
exists. The web UI then shows a banner with an **Update now** button and the
terminal prints a notice. Accepting downloads the build for this platform,
verifies its SHA-256 against the release's ``SHA256SUMS`` (same checks as the
XMRig download, see :mod:`idlerig.fetch`), swaps the executable and asks the
caller to restart. Nothing else is needed from the user.

Running from source or via pip/pipx cannot replace itself: those installs only
get the notice and the command to run.

Release assets this expects::

    IdleRig-<version>-win-x64.exe
    IdleRig-<version>-linux-x64
    SHA256SUMS
"""

from __future__ import annotations

import json
import logging
import os
import stat
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple
from urllib.parse import urlparse

from idlerig import __version__
from idlerig.fetch import FetchError, Release, _read_all, download

log = logging.getLogger(__name__)

LATEST_API = "https://api.github.com/repos/zkuba/idlerig/releases/latest"
RELEASES_PAGE = "https://github.com/zkuba/idlerig/releases/latest"
API_ENV = "IDLERIG_UPDATE_API"  # test hook; only honoured for loopback addresses
RECHECK_SECONDS = 6 * 3600       # how often a long-running IdleRig looks for a newer release


def api_url() -> str:
    """The release feed. ``IDLERIG_UPDATE_API`` may point at a local test server, never
    at a remote one: a loopback-only override cannot be used to redirect updates."""
    override = os.environ.get(API_ENV, "")
    if override and urlparse(override).hostname in ("127.0.0.1", "localhost", "::1"):
        return override
    return LATEST_API


def parse_version(text: str) -> Tuple[int, ...]:
    """``v0.4.0`` -> (0, 4, 0). Anything after a pre-release dash is ignored."""
    core = text.strip().lstrip("vV").split("-")[0].split("+")[0]
    try:
        return tuple(int(p) for p in core.split("."))
    except ValueError:
        return (0,)


def asset_name(version: str) -> Optional[str]:
    if sys.platform == "win32":
        return f"IdleRig-{version}-win-x64.exe"
    if sys.platform.startswith("linux"):
        return f"IdleRig-{version}-linux-x64"
    return None


def is_compiled() -> bool:
    return "__compiled__" in globals()


def current_exe() -> Path:
    """Path of the running IdleRig executable (compiled builds only)."""
    return Path(sys.argv[0]).resolve()


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    release: Optional[Release]  # None when no build exists for this platform
    page: str = RELEASES_PAGE


def check(api: Optional[str] = None, current: str = __version__) -> Optional[UpdateInfo]:
    """The newest release if it is newer than ``current``; None otherwise."""
    data = json.loads(_read_all(api or api_url()))
    tag = str(data["tag_name"])
    if parse_version(tag) <= parse_version(current):
        return None
    version = tag.lstrip("vV")
    assets = {a["name"]: a for a in data.get("assets", [])}
    name = asset_name(version)
    sums = assets.get("SHA256SUMS")
    release = None
    if name and name in assets and sums:
        digest = str(assets[name].get("digest") or "")
        release = Release(version, name, assets[name]["browser_download_url"],
                          sums["browser_download_url"],
                          digest[7:] if digest.startswith("sha256:") else None)
    return UpdateInfo(version, release, str(data.get("html_url") or RELEASES_PAGE))


def swap_in(new_file: Path, target: Path) -> None:
    """Replace ``target`` with ``new_file``, keeping the old one until the swap worked.

    Windows lets a running .exe be renamed but not overwritten or deleted, so the
    old file is renamed to ``.old`` (removed by :func:`cleanup_old` on a later start).
    """
    old = target.with_name(target.name + ".old")
    if sys.platform != "win32":
        new_file.chmod(new_file.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        os.replace(new_file, target)  # replacing a running binary is fine on Linux
        return
    if old.exists():
        old.unlink()
    os.replace(target, old)
    try:
        os.replace(new_file, target)
    except OSError:
        os.replace(old, target)  # roll back: never leave the user without a program
        raise


def cleanup_old() -> None:
    """Delete the leftovers of a previous update. Harmless to call anywhere."""
    if not is_compiled():
        return
    exe = current_exe()
    for leftover in (exe.with_name(exe.name + ".old"), exe.with_name(exe.name + ".new")):
        try:
            leftover.unlink()
        except FileNotFoundError:
            pass
        except OSError as e:
            log.debug("Could not remove %s: %s", leftover, e)


class Updater:
    """Background check plus the one-click apply, with state the web UI can poll."""

    def __init__(self, api: Optional[str] = None, current: str = __version__,
                 target: Optional[Path] = None, on_restart: Optional[Callable[[], None]] = None):
        self.api_url = api or api_url()
        self.current = current
        self.target = target
        self.on_restart = on_restart
        self.info: Optional[UpdateInfo] = None
        self._lock = threading.Lock()
        self._status = "idle"   # idle | downloading | ready | error
        self._message = ""
        self._progress: Tuple[int, Optional[int]] = (0, None)

    # -- state ---------------------------------------------------------------------------

    def can_apply(self) -> bool:
        return bool(self.info and self.info.release and (self.target or is_compiled()))

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            info = self.info
            return {
                "available": info is not None,
                "current": self.current,
                "version": info.version if info else None,
                "page": info.page if info else RELEASES_PAGE,
                "can_apply": self.can_apply(),
                "status": self._status,
                "message": self._message,
                "done": self._progress[0],
                "total": self._progress[1],
            }

    def _set(self, **kw: Any) -> None:
        with self._lock:
            if "status" in kw:
                self._status = kw["status"]
            if "message" in kw:
                self._message = kw["message"]

    # -- check ---------------------------------------------------------------------------

    def check_now(self) -> Optional[UpdateInfo]:
        try:
            found = check(self.api_url, self.current)
        except (FetchError, KeyError, ValueError, TypeError) as e:
            log.debug("Update check failed: %s", e)
            return None
        with self._lock:
            self.info = found
        if found:
            log.info("IdleRig %s is available (running %s): %s", found.version, self.current, found.page)
        return found

    def check_in_background(self, callback: Optional[Callable[[UpdateInfo], None]] = None,
                            every: float = RECHECK_SECONDS) -> None:
        """Check now and then every ``every`` seconds until an update has been found.

        IdleRig typically runs for weeks in the tray, so a check only at start would never
        tell it about a release made later. ``callback`` is called once, for the first find.
        """
        def run() -> None:
            while True:
                found = self.check_now()
                if found:
                    if callback:
                        callback(found)
                    return
                time.sleep(every)
        threading.Thread(target=run, name="update-check", daemon=True).start()

    # -- apply ---------------------------------------------------------------------------

    def apply(self) -> Tuple[bool, str]:
        """Download, verify and swap in the new build, then ask for a restart.

        Returns (ok, message). Blocks, so run it in a thread from the web layer.
        """
        info = self.info
        if not info:
            return False, "no update is available"
        if not info.release:
            return False, f"no build of {info.version} for this platform; see {info.page}"
        if not self.can_apply():
            return False, f"this install cannot update itself; get {info.version} from {info.page}"
        with self._lock:
            if self._status == "downloading":
                return False, "an update is already in progress"
            self._status, self._message, self._progress = "downloading", "Downloading", (0, None)

        target = self.target or current_exe()
        staging = target.with_name(target.name + ".new")
        try:
            def progress(done: int, total: Optional[int]) -> None:
                with self._lock:
                    self._progress = (done, total)

            log.info("Updating %s -> %s", self.current, info.version)
            download(info.release, staging, progress)
            self._set(message="Installing")
            swap_in(staging, target)
        except (FetchError, OSError) as e:
            try:
                staging.unlink()
            except OSError:
                pass
            msg = f"update failed: {e}"
            if isinstance(e, PermissionError):
                msg += f" (is {target.parent} writable? download {info.version} manually: {info.page})"
            log.error(msg)
            self._set(status="error", message=msg)
            return False, msg

        self._set(status="ready", message=f"Updated to {info.version}; restarting")
        log.info("Updated to %s; restarting", info.version)
        if self.on_restart:
            self.on_restart()
        return True, self._message
