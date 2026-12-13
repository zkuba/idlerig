"""A text block users can paste into a bug report.

It never contains the wallet address, the web access token or the pool password.
"""

from __future__ import annotations

import platform
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

LOG_LINES = 50
# Standard (95) and integrated (106) Monero addresses are base58 strings of that length.
_LONG_B58 = re.compile(r"\b[1-9A-HJ-NP-Za-km-z]{95,106}\b")


def mask_wallet(text: str) -> str:
    return _LONG_B58.sub(lambda m: m.group(0)[:6] + "..." + m.group(0)[-4:], text)


def scrub(text: str, secrets: Optional[List[str]] = None) -> str:
    """Hide wallet addresses and every given secret, plus ``token=...`` in URLs."""
    for secret in secrets or []:
        if secret:
            text = text.replace(secret, "<hidden>")
    text = re.sub(r"(token=)[^\s&\"']+", r"\1<hidden>", text)
    return mask_wallet(text)


def tail(path: Path, lines: int = LOG_LINES) -> List[str]:
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            f.seek(max(0, size - 64 * 1024))
            data = f.read().decode("utf-8", errors="replace")
    except OSError:
        return []
    return data.splitlines()[-lines:]


def build(status: Dict[str, Any], log_dir: Path, secrets: Optional[List[str]] = None) -> str:
    from idlerig import __version__

    out: List[str] = [
        f"IdleRig {__version__}",
        f"System: {platform.platform()} ({platform.machine()})",
        f"Python: {platform.python_version()}{' (compiled)' if _compiled() else ''}",
    ]
    if status.get("setup_required"):
        setup = status.get("setup") or {}
        needs = [k[len("needs_"):] for k in ("needs_wallet", "needs_xmrig") if setup.get(k)]
        out.append("State: setup page (still needed: " + (", ".join(needs) or "nothing") + ")")
    else:
        miner = status.get("miner") or {}
        act = status.get("activity") or {}
        out += [
            f"Miner: running={miner.get('running')} paused={miner.get('paused')} threads={miner.get('threads')} "
            f"restarts={miner.get('restarts')} pool={miner.get('pool')}",
            f"Activity: state={act.get('state')} idle_seconds={act.get('idle_seconds')} locked={act.get('locked')} "
            f"cpu_count={act.get('cpu_count')} threads_spec={act.get('threads_spec')}",
            f"Idle detection: {act.get('detection') or 'NOT AVAILABLE (state stays active)'}",
        ]
    update = status.get("update") or {}
    if update.get("available"):
        out.append(f"Update available: {update.get('version')}")
    out += ["", "--- last lines of idlerig.log ---", *tail(Path(log_dir) / "idlerig.log")]
    xmrig_lines = tail(Path(log_dir) / "xmrig_console.log", 15)
    if xmrig_lines:
        out += ["", "--- last lines of xmrig_console.log ---", *xmrig_lines]
    return scrub("\n".join(out), secrets) + "\n"


def _compiled() -> bool:
    return "__compiled__" in globals()  # set by Nuitka in every compiled module
