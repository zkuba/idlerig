"""Download and verify XMRig (standard library only).

The newest XMRig release is looked up on GitHub, the archive for this platform
is downloaded, and its SHA-256 is checked against the ``SHA256SUMS`` file of the
same release before anything is unpacked. A mismatch, a missing checksum or an
unexpected archive layout aborts the install and leaves no files behind.

What the check does and does not give you: it detects a corrupted or truncated
download and a tampered mirror. It does not prove the release itself is
genuine; the checksum comes from the same GitHub release as the archive
(XMRig also publishes a GPG signature, ``SHA256SUMS.sig``, which is not checked).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import stat
import sys
import tarfile
import tempfile
import threading
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from idlerig import __version__
from idlerig.config import data_dir

log = logging.getLogger(__name__)

RELEASES_API = "https://api.github.com/repos/xmrig/xmrig/releases/latest"
# Used when the GitHub API cannot be reached (rate limit, proxy): a known-good release.
FALLBACK_VERSION = "6.27.0"
DOWNLOAD_BASE = "https://github.com/xmrig/xmrig/releases/download"
MAX_ARCHIVE_BYTES = 40 * 1024 * 1024
MAX_UNPACKED_BYTES = 120 * 1024 * 1024
TIMEOUT = 30.0

ProgressFn = Callable[[int, Optional[int]], None]


class FetchError(Exception):
    """A problem worth showing to the user as is."""


@dataclass(frozen=True)
class Release:
    version: str
    asset: str
    url: str
    sums_url: str
    digest: Optional[str] = None  # sha256 reported by the GitHub API, when present


def _platform() -> str:
    # One place to ask, so tests can pretend to be another OS without touching the global
    # sys.platform (which would make e.g. ssl call Windows-only functions).
    return sys.platform


def blocked_message(folder: Path, error: Optional[OSError]) -> str:
    """Explain the most likely reason a verified download cannot be used.

    Security software treats XMRig as a "potentially unwanted program" and blocks
    or deletes it the moment it is written. On Windows that surfaces as a bare
    "[Errno 22] Invalid argument" (WinError 225), which means nothing to a user.
    """
    detail = f" ({error})" if error else ""
    if _platform() == "win32":
        return (f"Windows Security blocked or removed the downloaded XMRig{detail}. It flags miners as "
                f"'potentially unwanted'. This is the genuine XMRig, verified by SHA-256, but you have to allow it: "
                f"add the folder {folder} to the exclusions (Windows Security > Virus & threat protection > "
                f"Manage settings > Exclusions), then try again.")
    return (f"The downloaded XMRig could not be unpacked{detail}. Security software may have blocked it; "
            f"allow the folder {folder} and try again.")


def exe_name() -> str:
    return "xmrig.exe" if _platform() == "win32" else "xmrig"


def asset_candidates(version: str) -> List[str]:
    """Archive names for this platform, best first (XMRig renamed them in 6.27)."""
    if _platform() == "win32":
        return [f"xmrig-{version}-windows-x64.zip", f"xmrig-{version}-msvc-win64.zip"]
    if _platform().startswith("linux"):
        return [f"xmrig-{version}-linux-static-x64.tar.gz"]
    raise FetchError(f"Automatic XMRig download is not available for {_platform()}")


def _check_url(url: str) -> str:
    u = urlparse(url)
    loopback = u.hostname in ("127.0.0.1", "localhost", "::1")
    if u.scheme != "https" and not (u.scheme == "http" and loopback):
        raise FetchError(f"refusing to download over an insecure URL: {url}")
    return url


def _open(url: str):
    req = urllib.request.Request(_check_url(url), headers={"User-Agent": f"IdleRig/{__version__}"})
    return urllib.request.urlopen(req, timeout=TIMEOUT)


def _read_all(url: str, limit: int = 1024 * 1024) -> bytes:
    try:
        with _open(url) as r:
            data = r.read(limit + 1)
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise FetchError(f"could not download {url}: {e}") from e
    if len(data) > limit:
        raise FetchError(f"{url} is unexpectedly large")
    return data


def find_release(api_url: str = RELEASES_API) -> Release:
    """Newest XMRig release for this platform."""
    try:
        data = json.loads(_read_all(api_url))
        version = str(data["tag_name"]).lstrip("v")
        assets = {a["name"]: a for a in data.get("assets", [])}
    except (FetchError, KeyError, ValueError, TypeError) as e:
        log.warning("Could not read the latest XMRig release (%s); using %s", e, FALLBACK_VERSION)
        version = FALLBACK_VERSION
        assets = {}

    if assets:
        sums = assets.get("SHA256SUMS")
        for name in asset_candidates(version):
            if name in assets and sums:
                digest = str(assets[name].get("digest") or "")
                return Release(version, name, assets[name]["browser_download_url"],
                               sums["browser_download_url"],
                               digest[7:] if digest.startswith("sha256:") else None)
        raise FetchError(f"XMRig {version} has no build for this platform "
                         f"(looked for {', '.join(asset_candidates(version))})")

    name = asset_candidates(version)[0]
    base = f"{DOWNLOAD_BASE}/v{version}"
    return Release(version, name, f"{base}/{name}", f"{base}/SHA256SUMS")


def parse_sums(text: str) -> Dict[str, str]:
    """``sha256sum`` output: ``<hash> *<file>`` or ``<hash>  <file>`` per line."""
    out: Dict[str, str] = {}
    for line in text.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) == 2 and len(parts[0]) == 64:
            out[parts[1].lstrip("*").strip()] = parts[0].lower()
    return out


def download(release: Release, dest_file: Path, progress: Optional[ProgressFn] = None) -> str:
    """Download the archive to ``dest_file`` and verify it. Returns the SHA-256."""
    sums = parse_sums(_read_all(release.sums_url).decode("utf-8", errors="replace"))
    expected = sums.get(release.asset)
    if not expected:
        raise FetchError(f"SHA256SUMS of XMRig {release.version} has no entry for {release.asset}")
    if release.digest and release.digest.lower() != expected:
        raise FetchError("the checksum published by GitHub and SHA256SUMS disagree; not installing")

    h = hashlib.sha256()
    done = 0
    try:
        with _open(release.url) as r, open(dest_file, "wb") as out:
            total = int(r.headers.get("Content-Length") or 0) or None
            if total and total > MAX_ARCHIVE_BYTES:
                raise FetchError("the archive is larger than expected; not installing")
            while True:
                chunk = r.read(64 * 1024)
                if not chunk:
                    break
                done += len(chunk)
                if done > MAX_ARCHIVE_BYTES:
                    raise FetchError("the archive is larger than expected; not installing")
                h.update(chunk)
                out.write(chunk)
                if progress:
                    progress(done, total)
    except (urllib.error.URLError, OSError) as e:
        raise FetchError(f"download failed: {e}") from e
    if h.hexdigest() != expected:
        raise FetchError(f"SHA-256 mismatch for {release.asset} (expected {expected}, got {h.hexdigest()}); "
                         "the file was discarded")
    return expected


def _safe_target(root: Path, name: str) -> Path:
    target = (root / name).resolve()
    if root.resolve() != target and root.resolve() not in target.parents:
        raise FetchError(f"unsafe path in archive: {name}")
    return target


def unpack(archive: Path, dest: Path) -> None:
    """Unpack regular files only; anything escaping ``dest`` (or a link) aborts."""
    dest.mkdir(parents=True, exist_ok=True)
    unpacked = 0
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                target = _safe_target(dest, info.filename)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                unpacked += info.file_size
                if unpacked > MAX_UNPACKED_BYTES:
                    raise FetchError("the archive unpacks to more than expected")
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
    else:
        with tarfile.open(archive, "r:*") as t:
            for member in t.getmembers():
                target = _safe_target(dest, member.name)
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                if not member.isreg():
                    raise FetchError(f"unexpected entry in archive: {member.name}")
                unpacked += member.size
                if unpacked > MAX_UNPACKED_BYTES:
                    raise FetchError("the archive unpacks to more than expected")
                target.parent.mkdir(parents=True, exist_ok=True)
                src = t.extractfile(member)
                if src is None:
                    continue
                with src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)


def _find_exe(root: Path) -> Optional[Path]:
    for p in sorted(root.rglob(exe_name())):
        if p.is_file():
            return p
    return None


def _version_key(name: str) -> Tuple[int, ...]:
    try:
        return tuple(int(x) for x in name.split("."))
    except ValueError:
        return (0,)


def installed_xmrig(root: Optional[Path] = None) -> Optional[Path]:
    """Newest XMRig previously installed by IdleRig, if any."""
    base = (root or data_dir()) / "xmrig"
    if not base.is_dir():
        return None
    for d in sorted((p for p in base.iterdir() if p.is_dir() and not p.name.endswith(".part")),
                    key=lambda p: _version_key(p.name), reverse=True):
        exe = _find_exe(d)
        if exe:
            return exe
    return None


def install(progress: Optional[ProgressFn] = None, root: Optional[Path] = None,
            api_url: str = RELEASES_API) -> Path:
    """Download, verify and unpack the newest XMRig. Returns the path of the executable."""
    base = (root or data_dir()) / "xmrig"
    release = find_release(api_url)
    final = base / release.version
    existing = _find_exe(final) if final.is_dir() else None
    if existing:
        return existing

    base.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=base, prefix=f"{release.version}-", suffix=".part"))
    try:
        archive = work / release.asset
        log.info("Downloading XMRig %s (%s)", release.version, release.asset)
        sha = download(release, archive, progress)
        log.info("SHA-256 verified: %s", sha)
        staging = work / "unpacked"
        try:
            unpack(archive, staging)
        except OSError as e:
            raise FetchError(blocked_message(base, e)) from e
        exe = _find_exe(staging)
        if exe is None:
            raise FetchError(f"{exe_name()} was not found in the archive")
        if _platform() != "win32":
            exe.chmod(exe.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        if final.exists():
            shutil.rmtree(final, ignore_errors=True)
        os.replace(staging, final)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    exe = _find_exe(final)
    if exe is None or not exe.is_file():
        raise FetchError(blocked_message(base, None))
    return exe


class DownloadJob:
    """Runs :func:`install` in a thread so the web UI can poll its progress."""

    def __init__(self, root: Optional[Path] = None, api_url: str = RELEASES_API):
        self._root = root
        self._api_url = api_url
        self._lock = threading.Lock()
        self._state: Dict[str, Any] = {"status": "idle", "done": 0, "total": None,
                                       "message": "", "path": None}

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._state)

    def _set(self, **kw: Any) -> None:
        with self._lock:
            self._state.update(kw)

    def start(self) -> bool:
        """Begin downloading; False if a download is already running."""
        with self._lock:
            if self._state["status"] == "running":
                return False
            self._state = {"status": "running", "done": 0, "total": None,
                           "message": "Looking up the latest release", "path": None}
        threading.Thread(target=self._run, name="xmrig-download", daemon=True).start()
        return True

    def _run(self) -> None:
        def progress(done: int, total: Optional[int]) -> None:
            self._set(done=done, total=total, message="Downloading")

        try:
            exe = install(progress, self._root, self._api_url)
        except FetchError as e:
            log.error("XMRig download failed: %s", e)
            self._set(status="error", message=str(e))
        except Exception as e:  # never leave the UI stuck on "running"
            log.exception("XMRig download failed")
            self._set(status="error", message=f"unexpected error: {e}")
        else:
            self._set(status="done", message="Downloaded and SHA-256 verified", path=str(exe))
