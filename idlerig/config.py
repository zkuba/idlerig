"""Persistent settings and per-user directories.

Settings live in one small JSON file so the web UI wizard can save what the
user typed and the next start needs no command-line arguments:

* Windows: ``%APPDATA%\\IdleRig\\config.json``
* Linux:   ``$XDG_CONFIG_HOME/idlerig/config.json`` (``~/.config/idlerig``)

Priority when settings are merged: command line > config file > defaults.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

log = logging.getLogger(__name__)

MONERO_ADDRESS = re.compile(r"^[48][1-9A-HJ-NP-Za-km-z]{94}([1-9A-HJ-NP-Za-km-z]{11})?$")
PLACEHOLDER_WALLETS = {"", "YOUR_WALLET", "TWOJ_PORTFEL", "<wallet>", "WALLET"}

DEFAULT_POOL = "pool.supportxmr.com:3333"
DEFAULT_THREADS = "25%,50%,75%"

# Every setting the config file may hold, with its default.
DEFAULTS: Dict[str, Any] = {
    "wallet": None,
    "pool": DEFAULT_POOL,
    "worker": None,           # None = computer name
    "tls": False,
    "xmrig_path": None,
    "xmrig_args": [],
    "no_huge_pages": False,
    "donate_level": 2.0,
    "threads": DEFAULT_THREADS,
    "idle_after_min": 2.0,
    "away_after_min": 10.0,
    "state_debounce_sec": 10.0,
    "autostart": False,
    "xmrig_http_port": 18080,
    "update_check": True,
}

# Presets offered by the wizard: threads for active,idle,away.
CPU_PRESETS = {
    "light": "12%,25%,50%",
    "balanced": "25%,50%,75%",
    "max": "50%,100%,100%",
}


def is_windows() -> bool:
    return sys.platform == "win32"


def config_dir() -> Path:
    if is_windows():
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "IdleRig"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "idlerig"


def data_dir() -> Path:
    """Where downloaded files (XMRig) and default logs go."""
    if is_windows():
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "IdleRig"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "idlerig"


def default_config_path() -> Path:
    return config_dir() / "config.json"


def check_wallet(wallet: Optional[str]) -> Optional[str]:
    """Return an error message for an unusable wallet, or None when it looks valid."""
    w = (wallet or "").strip()
    if w in PLACEHOLDER_WALLETS:
        return "enter your own Monero address"
    if not MONERO_ADDRESS.match(w.split(".")[0].split("+")[0]):
        return "this does not look like a Monero address (95 characters starting with 4 or 8)"
    return None


class Config:
    """The JSON settings file. Unknown keys are kept; broken files are ignored."""

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else default_config_path()
        self.values: Dict[str, Any] = {}
        self.load()

    def load(self) -> None:
        self.values = {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as e:
            log.warning("Ignoring unreadable config %s: %s", self.path, e)
            return
        if isinstance(data, dict):
            self.values = data
        else:
            log.warning("Ignoring config %s: expected a JSON object", self.path)

    def get(self, key: str, default: Any = None) -> Any:
        return self.values.get(key, default)

    def update(self, **changes: Any) -> None:
        """Merge ``changes`` and write the file atomically."""
        self.values.update(changes)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".config-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.values, f, indent=2, sort_keys=True)
                f.write("\n")
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


def merge(cli: Dict[str, Any], config: Dict[str, Any]) -> Dict[str, Any]:
    """Settings by priority: a value given on the command line (not None) beats the
    config file, which beats the default."""
    out: Dict[str, Any] = {}
    for key, default in DEFAULTS.items():
        if cli.get(key) is not None:
            out[key] = cli[key]
        elif config.get(key) is not None:
            out[key] = config[key]
        else:
            out[key] = default
    return out
