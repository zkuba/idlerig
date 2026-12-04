"""User activity detection for Linux desktops.

There is no single API, so the best source that works on this machine is
chosen once, when first used, and logged:

``idle time``
  1. **X11**: the XScreenSaver extension (``libXss``) through ctypes. Precise.
     Used on X11 sessions only; on Wayland, XWayland does not see native input.
  2. **GNOME Mutter**: ``org.gnome.Mutter.IdleMonitor.GetIdletime`` over D-Bus
     (``gdbus``). Precise, works on Wayland.
  3. **logind**: ``IdleHint``/``IdleSinceHint`` of the session. Coarse: the
     desktop sets it after its own screen-blank delay, if at all.

``screen locked``
  logind's ``LockedHint`` (set by GNOME, KDE and most lockers).

If no idle source works, IdleRig reports "0 s idle, not locked": it stays in
the ``active`` state, which only ever mines less, never more, than intended.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import logging
import os
import re
import subprocess
import threading
import time
from typing import Callable, Dict, List, Mapping, Optional, Tuple

log = logging.getLogger(__name__)

CACHE_SECONDS = 2.0     # subprocess-based sources are asked at most this often
RUN_TIMEOUT = 3.0


class Unavailable(Exception):
    """This source cannot work here."""


Runner = Callable[[List[str]], str]


def run_command(cmd: List[str]) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=RUN_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        raise Unavailable(f"{cmd[0]}: {e}") from e
    if r.returncode != 0:
        raise Unavailable(f"{cmd[0]} failed: {(r.stderr or r.stdout).strip()[:200]}")
    return r.stdout


# ----------------------------------------------------------------------------- X11


class _XScreenSaverInfo(ctypes.Structure):
    _fields_ = [("window", ctypes.c_ulong), ("state", ctypes.c_int), ("kind", ctypes.c_int),
                ("til_or_since", ctypes.c_ulong), ("idle", ctypes.c_ulong), ("event_mask", ctypes.c_ulong)]


class X11Idle:
    """Seconds since input, from the X server's screensaver extension."""

    name = "X11"

    def __init__(self, env: Mapping[str, str]):
        if not env.get("DISPLAY"):
            raise Unavailable("no DISPLAY")
        try:
            self._x11 = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
            self._xss = ctypes.CDLL(ctypes.util.find_library("Xss") or "libXss.so.1")
        except OSError as e:
            raise Unavailable(f"Xlib/libXss missing: {e}") from e
        x, s = self._x11, self._xss
        x.XOpenDisplay.argtypes, x.XOpenDisplay.restype = [ctypes.c_char_p], ctypes.c_void_p
        x.XDefaultRootWindow.argtypes, x.XDefaultRootWindow.restype = [ctypes.c_void_p], ctypes.c_ulong
        s.XScreenSaverAllocInfo.argtypes, s.XScreenSaverAllocInfo.restype = [], ctypes.c_void_p
        s.XScreenSaverQueryInfo.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p]
        s.XScreenSaverQueryInfo.restype = ctypes.c_int
        self._dpy = x.XOpenDisplay(None)
        if not self._dpy:
            raise Unavailable("cannot open the X display")
        self._root = x.XDefaultRootWindow(self._dpy)
        self._info = s.XScreenSaverAllocInfo()
        if not self._info:
            raise Unavailable("XScreenSaverAllocInfo failed")
        self._lock = threading.Lock()  # one Display connection, one caller at a time

    def idle_seconds(self) -> float:
        with self._lock:
            if not self._xss.XScreenSaverQueryInfo(self._dpy, self._root, self._info):
                raise Unavailable("XScreenSaverQueryInfo: extension not available")
            return ctypes.cast(self._info, ctypes.POINTER(_XScreenSaverInfo)).contents.idle / 1000.0


# ----------------------------------------------------------------------------- D-Bus / logind


class MutterIdle:
    name = "GNOME Mutter"

    def __init__(self, run: Runner):
        self._run = run

    def idle_seconds(self) -> float:
        out = self._run(["gdbus", "call", "--session", "--dest", "org.gnome.Mutter.IdleMonitor",
                         "--object-path", "/org/gnome/Mutter/IdleMonitor/Core",
                         "--method", "org.gnome.Mutter.IdleMonitor.GetIdletime"])
        m = re.search(r"uint64\s+(\d+)", out)  # "(uint64 12345,)" in milliseconds
        if not m:
            raise Unavailable(f"unexpected GetIdletime reply: {out.strip()[:80]}")
        return int(m.group(1)) / 1000.0


def parse_properties(text: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep:
            out[key.strip()] = value.strip()
    return out


class Logind:
    """Session properties from systemd-logind, cached for a moment."""

    name = "logind"

    def __init__(self, run: Runner, env: Mapping[str, str], clock: Callable[[], float] = time.monotonic,
                 wall_clock: Callable[[], float] = time.time):
        self._run = run
        self._session = env.get("XDG_SESSION_ID") or "auto"
        self._clock = clock
        self._wall = wall_clock
        self._cache: Tuple[float, Dict[str, str]] = (-1e9, {})

    def properties(self) -> Dict[str, str]:
        at, props = self._cache
        if self._clock() - at < CACHE_SECONDS:
            return props
        out = self._run(["loginctl", "show-session", self._session,
                         "-p", "IdleHint", "-p", "IdleSinceHint", "-p", "LockedHint"])
        props = parse_properties(out)
        if "LockedHint" not in props and "IdleHint" not in props:
            raise Unavailable("loginctl returned no session properties")
        self._cache = (self._clock(), props)
        return props

    def idle_seconds(self) -> float:
        p = self.properties()
        if p.get("IdleHint") != "yes":
            return 0.0
        try:
            since_us = int(p.get("IdleSinceHint", "0"))
        except ValueError:
            return 0.0
        return max(0.0, self._wall() - since_us / 1e6) if since_us else 0.0

    def is_locked(self) -> bool:
        return self.properties().get("LockedHint") == "yes"


# ----------------------------------------------------------------------------- selection


class LinuxActivity:
    """Picks the best working source on first use, then sticks with it."""

    def __init__(self, env: Optional[Mapping[str, str]] = None, run: Runner = run_command,
                 x11_factory: Optional[Callable[[Mapping[str, str]], X11Idle]] = None):
        self.env = os.environ if env is None else env
        self.run = run
        self._x11_factory = x11_factory or X11Idle
        self._idle_source = None
        self._logind: Optional[Logind] = None
        self._lock_ok = False
        self._probed = False
        self._failed_logged = False
        self._guard = threading.Lock()

    # -- selection -----------------------------------------------------------------------

    def _candidates(self):
        wayland = (self.env.get("XDG_SESSION_TYPE") or "").lower() == "wayland"
        makers = [lambda: self._x11_factory(self.env), lambda: MutterIdle(self.run), lambda: self._logind_source()]
        if wayland:  # XWayland does not see native Wayland input
            makers = [makers[1], makers[2]]
        return makers

    def _logind_source(self) -> Logind:
        if self._logind is None:
            self._logind = Logind(self.run, self.env)
        return self._logind

    def _probe(self) -> None:
        self._probed = True
        for make in self._candidates():
            try:
                source = make()
                source.idle_seconds()
            except Unavailable as e:
                log.debug("Activity source not usable: %s", e)
                continue
            self._idle_source = source
            break
        try:
            self._logind_source().is_locked()
            self._lock_ok = True
        except Unavailable as e:
            log.debug("Lock detection not usable: %s", e)
        if self._idle_source is None:
            log.warning("No way to read user idle time found (tried X11, GNOME Mutter, logind). "
                        "IdleRig will stay in the 'active' state; set --threads accordingly.")
        else:
            log.info("Activity detection: %s", self.describe())

    def describe(self) -> str:
        if not self._probed:
            return "not probed yet"
        idle = self._idle_source.name if self._idle_source else "none"
        lock = "logind lock" if self._lock_ok else "no lock detection"
        return f"{idle} idle + {lock}"

    def available(self) -> bool:
        with self._guard:
            if not self._probed:
                self._probe()
        return self._idle_source is not None

    # -- Activity API --------------------------------------------------------------------

    def idle_seconds(self) -> float:
        if not self.available():
            return 0.0
        try:
            return self._idle_source.idle_seconds()
        except Unavailable as e:
            if not self._failed_logged:
                self._failed_logged = True
                log.warning("Idle time source %s stopped working (%s); assuming you are active",
                            self._idle_source.name, e)
            return 0.0

    def is_locked(self) -> bool:
        if not self.available() or not self._lock_ok:
            return False
        try:
            return self._logind_source().is_locked()
        except Unavailable:
            return False
