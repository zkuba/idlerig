"""The first-run wizard behind the web UI: wallet, XMRig, CPU level, autostart."""

from __future__ import annotations

import logging
import sys
import threading
from typing import Any, Dict, List, Optional, Tuple

from idlerig import autostart
from idlerig.app import App
from idlerig.config import CPU_PRESETS, Config, check_wallet, data_dir
from idlerig.fetch import DownloadJob
from idlerig.threads import ThreadSpec

log = logging.getLogger(__name__)


class Onboarding:
    def __init__(self, app: App, config: Config, job: Optional[DownloadJob] = None):
        self.app = app
        self.config = config
        self.job = job or DownloadJob()
        self._lock = threading.Lock()

    def can_download(self) -> bool:
        return sys.platform == "win32" or sys.platform.startswith("linux")

    def state(self) -> Dict[str, Any]:
        s = self.app.settings
        missing = self.app.missing()
        try:
            autostart_on = autostart.is_enabled()
        except OSError:
            autostart_on = False
        return {
            "needs_wallet": "wallet" in missing,
            "needs_xmrig": "xmrig" in missing,
            "wallet": s.get("wallet") or "",
            "threads": s.get("threads"),
            "presets": CPU_PRESETS,
            "dev_fee_percent": s.get("donate_level"),
            "pool": s.get("pool"),
            "autostart": autostart_on,
            "can_download": self.can_download(),
            "xmrig_dir": str(data_dir() / "xmrig"),
            "download": self.job.snapshot(),
            "platform": sys.platform,
            "config_path": str(self.config.path),
        }

    def start_download(self) -> Tuple[int, Dict[str, Any]]:
        if not self.can_download():
            return 400, {"ok": False, "error": f"automatic download is not available on {sys.platform}; "
                                               "install XMRig yourself and pass --xmrig-path"}
        if self.app.xmrig() is not None:
            return 200, {"ok": True, "already": True}
        return 200, {"ok": True, "started": self.job.start()}

    def complete(self, payload: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        """Validate, save, start mining."""
        with self._lock:
            if self.app.active:
                return 409, {"ok": False, "error": "already set up"}

            wallet = str(payload.get("wallet") or self.app.settings.get("wallet") or "").strip()
            problem = check_wallet(wallet)
            if problem:
                return 400, {"ok": False, "error": f"wallet: {problem}", "field": "wallet"}

            threads = str(payload.get("threads") or "").strip()
            preset = str(payload.get("preset") or "").strip()
            if preset:
                if preset not in CPU_PRESETS:
                    return 400, {"ok": False, "error": f"unknown CPU preset: {preset}"}
                threads = CPU_PRESETS[preset]
            threads = threads or self.app.settings["threads"]
            try:
                ThreadSpec.parse(threads)
            except ValueError as e:
                return 400, {"ok": False, "error": f"threads: {e}", "field": "threads"}

            if self.app.xmrig() is None:
                return 400, {"ok": False, "error": "XMRig is not installed yet; download it first",
                             "field": "xmrig"}

            warnings: List[str] = []
            want_autostart = bool(payload.get("autostart"))
            try:
                autostart.set_enabled(want_autostart)
            except OSError as e:
                warnings.append(f"could not change start-at-login: {e}")
                want_autostart = False

            try:
                self.config.update(wallet=wallet, threads=threads, autostart=want_autostart)
            except OSError as e:
                warnings.append(f"could not save settings to {self.config.path}: {e}")
            self.app.settings.update(wallet=wallet, threads=threads, autostart=want_autostart)

            try:
                started = self.app.activate()
            except RuntimeError as e:
                return 500, {"ok": False, "error": str(e)}
            log.info("Setup finished from the web UI; mining %s", "started" if started else "did not start")
            return 200, {"ok": started, "warnings": warnings,
                         **({} if started else {"error": "XMRig did not start; check xmrig_console.log in the logs folder"})}
