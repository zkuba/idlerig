"""Builds and owns the miner, governor and rotator.

They are created in :meth:`App.activate`, not at import time, so IdleRig can
start without a wallet or without XMRig, show the setup wizard, and begin
mining as soon as the wizard is finished.
"""

from __future__ import annotations

import logging
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from idlerig.config import PLACEHOLDER_WALLETS, check_wallet
from idlerig.governor import Governor
from idlerig.paths import locate_xmrig
from idlerig.rotator import DEV_WALLET, MIN_PERCENT, Rotator
from idlerig.threads import ThreadSpec, cpu_count
from idlerig.web import Services
from idlerig.xmrig import Miner, PoolIdentity

log = logging.getLogger(__name__)


class App:
    def __init__(self, settings: Dict[str, Any], log_dir: Path, services: Services,
                 cli_xmrig_path: Optional[str] = None, lenient_wallet: bool = False):
        self.settings = dict(settings)
        self.log_dir = Path(log_dir)
        self.services = services
        self.cli_xmrig_path = cli_xmrig_path
        # A wallet typed on the command line that does not look like a Monero address is
        # only warned about (as in 0.3.x) instead of sending the user to the wizard.
        self.lenient_wallet = lenient_wallet
        self._warned_wallet = False
        self.miner: Optional[Miner] = None
        self.governor: Optional[Governor] = None
        self.rotator: Optional[Rotator] = None
        self._lock = threading.Lock()

    @property
    def active(self) -> bool:
        return self.miner is not None

    def xmrig(self) -> Optional[Path]:
        return locate_xmrig(self.cli_xmrig_path, self.settings.get("xmrig_path"))

    def missing(self) -> List[str]:
        """What is still needed before mining can start: ``wallet`` and/or ``xmrig``."""
        out = []
        wallet = self.settings.get("wallet")
        problem = check_wallet(wallet)
        if problem and self.lenient_wallet and (wallet or "").strip() not in PLACEHOLDER_WALLETS:
            if not self._warned_wallet:
                self._warned_wallet = True
                log.warning("Wallet does not look like a Monero address; the pool may reject it")
            problem = None
        if problem:
            out.append("wallet")
        if self.xmrig() is None:
            out.append("xmrig")
        return out

    def activate(self) -> bool:
        """Create everything and start mining. Returns whether XMRig started.

        Raises RuntimeError when the wallet or XMRig is still missing, and when called twice.
        """
        with self._lock:
            if self.active:
                raise RuntimeError("already running")
            missing = self.missing()
            if missing:
                raise RuntimeError("missing: " + ", ".join(missing))
            s = self.settings
            spec = ThreadSpec.parse(s["threads"])
            xmrig = self.xmrig()
            assert xmrig is not None

            if s["wallet"] == DEV_WALLET:
                log.warning("wallet is the developer's wallet: all mining goes to the developer")
            percent = s["donate_level"]
            if not MIN_PERCENT <= percent <= 100:
                log.warning("donate level %.2f is outside %g-100; clamped", percent, MIN_PERCENT)

            user = PoolIdentity(s["pool"], s["wallet"], s["worker"], tls=s["tls"])
            prefix = [sys.executable] if xmrig.suffix == ".py" else None  # test fake
            miner = Miner(xmrig, user, threads=1, api_port=s["xmrig_http_port"], log_dir=self.log_dir,
                          huge_pages=not s["no_huge_pages"], extra_args=s["xmrig_args"],
                          command_prefix=prefix)
            governor = Governor(miner, spec, idle_after=s["idle_after_min"] * 60,
                                away_after=s["away_after_min"] * 60, debounce=s["state_debounce_sec"])
            rotator = Rotator(miner, user, percent)

            # Attach first: starting XMRig can take ~15 s and the UI polls meanwhile; it
            # must see a (stopped) miner then, not "setup required" again.
            self.miner, self.governor, self.rotator = miner, governor, rotator
            self.services.attach(miner, governor, rotator)

            initial = governor.observe()
            miner.threads = spec.resolve(initial)
            log.info("Using XMRig %s", xmrig)
            log.info("CPU threads available: %d; spec %s -> %s in state %s",
                     cpu_count(), spec, miner.threads, initial)
            started = miner.start()
            if not started:
                log.error("XMRig failed to start; see %s", self.log_dir / "xmrig_console.log")
            rotator.start()
            governor.start()
            return started

    def stop(self) -> None:
        if not self.active:
            return
        assert self.rotator and self.governor and self.miner
        self.rotator.stop()
        self.governor.stop()
        self.miner.stop()
