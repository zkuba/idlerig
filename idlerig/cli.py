"""Command-line entry point."""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import os
import secrets
import signal
import socket
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Any, Dict, List, Optional

from idlerig import __app_name__, __version__
from idlerig import tray as tray_mod
from idlerig import update as update_mod
from idlerig.app import App
from idlerig.config import (DEFAULT_POOL, DEFAULT_THREADS, DEFAULTS, MONERO_ADDRESS,  # noqa: F401
                            PLACEHOLDER_WALLETS, Config, data_dir, merge)
from idlerig.onboarding import Onboarding
from idlerig.lifetime import watch_launcher
from idlerig.paths import app_dir, explicit_path_problem, find_xmrig  # noqa: F401  (re-exported)
from idlerig.rotator import DEFAULT_PERCENT, MIN_PERCENT
from idlerig.threads import ThreadSpec
from idlerig.web import Services, WebServer

log = logging.getLogger("idlerig")

DEFAULT_HTTP_PORT = 5515
DEFAULT_XMRIG_API_PORT = 18080


def show_message(text: str, error: bool) -> None:
    """Message box for the windowless build, where stdout/stderr do not exist."""
    import ctypes
    flags = 0x10 if error else 0x40  # MB_ICONERROR / MB_ICONINFORMATION
    ctypes.windll.user32.MessageBoxW(None, text.strip(), __app_name__, flags)


def has_console() -> bool:
    """False for the windowless .exe (stdout/stderr then go nowhere).

    Only the compiled build is checked for a console window: a source run with
    piped output (tests, CI) has no console window but a perfectly good stdout.
    """
    if sys.stdout is None:
        return False
    if sys.platform == "win32" and "__compiled__" in globals():
        import ctypes
        return bool(ctypes.windll.kernel32.GetConsoleWindow())
    return True


def tell(text: str, error: bool = False) -> None:
    """Show a message to whoever started IdleRig: console, or a box without one."""
    if sys.platform == "win32" and not has_console():
        show_message(text, error)
    elif sys.stderr is not None:
        print(text, file=sys.stderr, flush=True)


class Parser(argparse.ArgumentParser):
    """ArgumentParser that falls back to a message box when there is no console."""

    def _print_message(self, message: str, file=None) -> None:
        if not message:
            return
        if sys.platform == "win32" and not has_console():
            show_message(message, error="error:" in message)
            return
        stream = file or sys.stdout
        if stream is not None:
            stream.write(message)

    def error(self, message: str):
        # One message instead of argparse's separate usage + error outputs.
        self.exit(2, f"{self.prog}: error: {message}\n\nRun IdleRig --help for all options.\n")


def build_parser() -> argparse.ArgumentParser:
    """Every option defaults to None so that "not given" can be told apart from a value
    equal to the default: a given option beats the config file, which beats the default
    (see :func:`resolve`). The defaults are written into the help texts."""
    p = Parser(
        prog="IdleRig",
        description="Activity-aware controller for XMRig: few threads while you work, "
                    "more when you are away. Started without a wallet it opens a setup page.",
        epilog="Documentation: docs/configuration.md",
    )
    p.add_argument("--version", action="version", version=f"{__app_name__} {__version__}")
    p.add_argument("--update", action="store_true",
                   help="install the newest IdleRig release if there is one, restart, and exit")

    g = p.add_argument_group("mining")
    g.add_argument("-u", "--wallet", default=None,
                   help="your Monero wallet address (default: from the config file, or ask in the web UI)")
    g.add_argument("-o", "--pool", default=None, help=f"pool host:port (default {DEFAULT_POOL})")
    g.add_argument("-p", "--worker", default=None,
                   help="worker name shown on the pool (default: computer name)")
    g.add_argument("--tls", action="store_const", const=True, default=None,
                   help="connect to the pool with TLS")
    g.add_argument("--xmrig-path", default=None,
                   help="path to xmrig (default: next to IdleRig, on PATH, or the copy IdleRig downloaded)")
    g.add_argument("--xmrig-arg", dest="xmrig_args", action="append", default=None, metavar="ARG",
                   help="extra argument passed to XMRig; repeatable, e.g. --xmrig-arg=--cpu-priority=1")
    g.add_argument("--no-huge-pages", action="store_const", const=True, default=None,
                   help="disable huge pages (slower; use only if XMRig fails to start with them)")
    g.add_argument("--donate-level", type=float, default=None, metavar="PERCENT",
                   help=f"dev fee in percent, {MIN_PERCENT:g}-100 (default {DEFAULT_PERCENT:g}); see docs/dev-fee.md")

    g = p.add_argument_group("activity")
    g.add_argument("-t", "--threads", default=None, metavar="SPEC",
                   help=f'threads for active,idle,away, e.g. "2,4,8" or "25%%,50%%,100%%"; '
                        f'0 pauses mining (default "{DEFAULT_THREADS.replace("%", "%%")}")')
    g.add_argument("--idle-after-min", type=float, default=None, metavar="MIN",
                   help="minutes without input before the idle state (default 2)")
    g.add_argument("--away-after-min", "--logout-after-min", dest="away_after_min", type=float,
                   default=None, metavar="MIN",
                   help="minutes without input before the away state; a locked screen is "
                        "always away (default 10)")
    g.add_argument("--state-debounce-sec", type=float, default=None, metavar="SEC",
                   help="a lower-activity state must hold this long before it is applied (default 10)")

    g = p.add_argument_group("interface")
    g.add_argument("--http-port", type=int, default=DEFAULT_HTTP_PORT,
                   help=f"web UI port on 127.0.0.1 (default {DEFAULT_HTTP_PORT})")
    g.add_argument("--http-token", default=None,
                   help="web UI/API access token (default: random each run; the tray opens the UI with it)")
    g.add_argument("--no-web", action="store_true", help="do not start the web UI")
    g.add_argument("--no-tray", action="store_true", help="do not show the tray icon")
    g.add_argument("--no-browser", action="store_true",
                   help="do not open the browser automatically when setup is needed")
    g.add_argument("--no-update-check", dest="update_check", action="store_const", const=False, default=None,
                   help="do not look for a newer IdleRig release on GitHub at start")
    g.add_argument("--xmrig-http-port", "--http-port-xmrig", dest="xmrig_http_port", type=int,
                   default=None, metavar="PORT",
                   help=f"internal XMRig API port on 127.0.0.1 (default {DEFAULT_XMRIG_API_PORT})")
    g.add_argument("--config", type=Path, default=None, metavar="FILE",
                   help="settings file (default: the per-user IdleRig config.json)")
    g.add_argument("--log-dir", type=Path, default=None, help="log directory (default: ./logs next to IdleRig)")
    g.add_argument("-v", "--verbose", action="store_true", help="debug logging")

    # Accepted for compatibility with ZenMiner 0.2.x; no effect.
    p.add_argument("--tp", type=float, default=None, help=argparse.SUPPRESS)
    p.add_argument("--http-debug", action="store_true", help=argparse.SUPPRESS)
    return p


def setup_logging(log_dir: Path, verbose: bool) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    handlers: List[logging.Handler] = [logging.handlers.RotatingFileHandler(
        log_dir / "idlerig.log", maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")]
    if sys.stderr is not None:  # None in the windowless build
        handlers.append(logging.StreamHandler())
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    for h in handlers:
        h.setFormatter(fmt)
        root.addHandler(h)


def validate(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    """Check what was given on the command line (absent options are None)."""
    if args.wallet is not None and args.wallet.strip() in PLACEHOLDER_WALLETS:
        parser.error("set --wallet to your own Monero address (the example value is a placeholder)")
    if args.threads is not None:
        try:
            ThreadSpec.parse(args.threads)
        except ValueError as e:
            parser.error(f"--threads: {e}")
    timings = (args.idle_after_min, args.away_after_min, args.state_debounce_sec)
    if any(t is not None and t < 0 for t in timings):
        parser.error("timing options must not be negative")


def resolve(args: argparse.Namespace, config: Config) -> Dict[str, Any]:
    """Final settings: command line > config file > defaults."""
    s = merge(vars(args), config.values)
    if not s["worker"]:
        s["worker"] = os.environ.get("COMPUTERNAME") or socket.gethostname()
    try:
        ThreadSpec.parse(str(s["threads"]))
    except ValueError as e:  # a hand-edited config file
        log.warning("Ignoring threads %r from the config file: %s", s["threads"], e)
        s["threads"] = DEFAULT_THREADS
    s["threads"] = str(s["threads"])
    for key in ("idle_after_min", "away_after_min", "state_debounce_sec", "donate_level"):
        try:
            s[key] = float(s[key])
            if key != "donate_level" and s[key] < 0:
                raise ValueError
        except (TypeError, ValueError):
            log.warning("Ignoring invalid %s=%r in the config file", key, s[key])
            s[key] = DEFAULTS[key]
    return s


def default_log_dir() -> Path:
    # Next to the program on Windows (as before); per-user on Linux, where the
    # binary may sit in a read-only or shared place.
    return app_dir() / "logs" if sys.platform == "win32" else data_dir() / "logs"


TOKEN_ENV = "IDLERIG_HTTP_TOKEN"


def relaunch(token: Optional[str] = None) -> None:
    """Start the (just updated) program again with the same arguments.

    ``token`` is handed to the new process so a web UI tab that is already open keeps
    working across the restart instead of asking for a token again.
    """
    args = [a for a in sys.argv[1:] if a != "--update"]
    env = dict(os.environ)
    if token:
        env[TOKEN_ENV] = token
    if "__compiled__" in globals():
        cmd = [str(update_mod.current_exe())] + args
    else:
        cmd = [sys.executable, "-m", "idlerig"] + args
    kwargs: Dict[str, Any] = {"close_fds": True, "stdin": subprocess.DEVNULL, "env": env}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    log.info("Restarting: %s", " ".join(cmd))
    subprocess.Popen(cmd, **kwargs)


def run_update_command(updater: update_mod.Updater) -> int:
    """``--update``: the whole update without any further question."""
    info = updater.check_now()
    if info is None:
        tell(f"IdleRig {__version__} is up to date.")
        return 0
    if not updater.can_apply():
        how = (f"Download it from {info.page}" if "__compiled__" in globals()
               else "Update with: pipx upgrade idlerig  (or git pull)")
        tell(f"IdleRig {info.version} is available (you have {__version__}). {how}")
        return 1
    ok, message = updater.apply()
    tell(message, error=not ok)
    return 0 if ok else 1


def offer_update_in_terminal(updater: update_mod.Updater, info: update_mod.UpdateInfo) -> None:
    """Start-up notice for terminal users; asks when a person is there to answer."""
    can = updater.can_apply()
    hint = ("Run IdleRig --update, or use the button in the web UI." if can
            else f"See {info.page} (pipx users: pipx upgrade idlerig).")
    tell(f"A newer IdleRig is available: {info.version} (you have {__version__}). {hint}")
    if can and sys.stdin is not None and sys.stdin.isatty() and has_console():
        try:
            answer = input("Update now? [y/N] ").strip().lower()
        except (EOFError, OSError):
            return
        if answer in ("y", "yes", "t", "tak"):
            updater.apply()


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    validate(args, parser)

    config = Config(args.config)
    log_dir = (args.log_dir or default_log_dir()).resolve()
    setup_logging(log_dir, args.verbose or args.http_debug)
    settings = resolve(args, config)  # after logging is set up: it warns about bad config values
    log.info("%s %s starting (logs in %s)", __app_name__, __version__, log_dir)
    if args.tp is not None:
        log.warning("--tp is obsolete and ignored; the dev-fee cycle follows --donate-level")
    update_mod.cleanup_old()

    restart_requested = threading.Event()
    stop = threading.Event()

    def on_update_applied() -> None:
        restart_requested.set()
        stop.set()

    updater = update_mod.Updater(on_restart=on_update_applied)
    if args.update:
        code = run_update_command(updater)
        if code == 0 and restart_requested.is_set():
            relaunch()
        return code

    xmrig_note = explicit_path_problem(args.xmrig_path)
    if xmrig_note:
        # Not fatal any more: the setup page offers to download XMRig (an exe without a
        # console would otherwise just vanish). Without a web UI there is nobody to ask.
        log.warning(xmrig_note)
        if args.no_web:
            parser.exit(1, f"error: {xmrig_note}\n")

    services = Services(None, None, None, log_dir, updater=updater)
    app = App(settings, log_dir, services, cli_xmrig_path=args.xmrig_path,
              lenient_wallet=args.wallet is not None)
    services.onboarding = Onboarding(app, config)

    missing = app.missing()
    if missing and args.no_web:
        what = " and ".join({"wallet": "a Monero wallet (--wallet)", "xmrig": "XMRig (--xmrig-path)"}[m]
                            for m in missing)
        msg = f"IdleRig needs {what}. Remove --no-web to use the setup page."
        log.error(msg)
        parser.exit(1, f"error: {msg}\n")

    if not missing:
        app.activate()

    web = None
    inherited = os.environ.pop(TOKEN_ENV, None)  # set by relaunch() after an update
    token = args.http_token or inherited or secrets.token_urlsafe(16)
    ui_url = ""
    if not args.no_web:
        try:
            web = WebServer(services, args.http_port, token)
        except OSError as e:
            msg = f"Cannot open web UI port {args.http_port} ({e}). Is IdleRig already running?"
            log.error(msg)
            if missing:  # nothing else can be done without the setup page
                tell(msg, error=True)
                return 1
        else:
            web.start()
            ui_url = f"{web.url}#token={token}"
            if not args.http_token:
                log.info("Web UI access: %s", ui_url)

    if missing and ui_url:
        log.info("Setup needed (%s): %s", ", ".join(missing), web.url)
        if args.no_browser:
            tell(f"Setup needed. Open {ui_url}")
        else:
            if has_console():
                why = f"{xmrig_note}. " if xmrig_note else ""
                tell(f"{why}Setup needed: opening the setup page in your browser ({web.url})")
            try:
                webbrowser.open(ui_url)
            except Exception as e:  # a missing browser must not stop IdleRig
                log.warning("Could not open the browser: %s", e)

    if settings["update_check"]:
        # The windowless build has no terminal to print to; there the web UI banner is the notice.
        updater.check_in_background(
            lambda info: offer_update_in_terminal(updater, info) if has_console() else None)

    tray = None
    if not args.no_tray and ui_url:
        if tray_mod.available():
            tray = tray_mod.Tray(services, ui_url, on_exit=stop.set)
            if app.miner:
                app.miner.on_change = tray.refresh
            threading.Thread(target=tray.run, name="tray", daemon=True).start()
        else:
            log.info("Tray icon disabled (install pystray and Pillow to enable it)")

    def on_signal(signum, _frame):
        log.info("Signal %s received", signum)
        stop.set()

    watch_launcher(stop.set)  # onefile build: follow the launcher process out

    signal.signal(signal.SIGINT, on_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, on_signal)
    if hasattr(signal, "SIGBREAK"):  # Ctrl+Break / console close on Windows
        signal.signal(signal.SIGBREAK, on_signal)

    try:
        while not stop.wait(5.0):
            if tray:
                if app.miner and app.miner.on_change is None:  # setup finished meanwhile
                    app.miner.on_change = tray.refresh
                tray.refresh()
    finally:
        log.info("Shutting down")
        app.stop()
        if web:
            web.stop()
        if tray:
            tray.stop()
        log.info("Bye")
    if restart_requested.is_set():
        relaunch(token if web else None)
    return 0
