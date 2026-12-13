# Changelog

## 0.4.1 (unreleased)

### Added

- **Windows zip** `IdleRig-<version>-win-x64.zip`: `IdleRig.exe`, ready `run_idlerig.bat` and
  `run_idlerig_hidden.bat`, and a short `README.txt`. The plain `.exe` is still published (the
  self-update uses it). The scripts work with an empty wallet: the setup page asks for it.
- **Copy diagnostics** at the bottom of the web UI: version, system, idle-detection backend, miner state and
  the last log lines, with the wallet address and the access token hidden. Issue templates ask for it.
- The update check now repeats every 6 hours while IdleRig runs. Before, it looked only once at start, so
  a long-running IdleRig never heard about a later release.

### Fixed

- A start script whose `--xmrig-path` does not exist (for example on a first run) no longer ends IdleRig
  silently: it opens the setup page, which offers to download XMRig, and uses that copy from then on.
- Killing only the launcher process of the Windows/Linux binary (Task Manager, `kill -9`) left IdleRig and
  XMRig running. IdleRig now notices that its launcher is gone and shuts down, stopping XMRig too.

## 0.4.0 (2026-12-04)

IdleRig now runs on **Linux** and sets itself up: download, run, paste your wallet in the browser.

### Added

- **Setup page.** Started without a wallet or without XMRig, IdleRig opens a page that takes your
  Monero address, downloads XMRig, lets you pick a CPU level, and starts mining. No `.bat` file needed.
  - The XMRig download is checked against the SHA-256 sums published with the XMRig release. A
    mismatch, an unsafe archive or a missing checksum installs nothing.
  - On Windows the page tells you up front which folder to exclude from Windows Security, and the error
    is explained if the antivirus removes the file. IdleRig never changes antivirus settings itself.
- **Settings file** (`%APPDATA%\IdleRig\config.json`, `~/.config/idlerig/config.json`). Priority:
  command line > settings file > defaults. `--config FILE` picks another file. Old start scripts work unchanged.
- **Start at login** from the setup page: a per-user Run key on Windows, an XDG autostart entry on Linux.
- **Linux support.** Idle detection from X11 (`libXss`), GNOME's idle monitor or systemd-logind; the screen
  lock from logind. If none works the web UI says so and IdleRig stays in the `active` level. XMRig dies with
  IdleRig even after `kill -9`. Linux x86-64 binary `IdleRig-<version>-linux-x64`, or `pipx install`.
- **Self-update.** At start IdleRig checks GitHub for a newer release (`--no-update-check` turns this off). The
  web UI shows a banner with **Update now**; a terminal run prints a notice and asks. Accepting downloads
  and verifies the new version, replaces the program and restarts it, keeping an open web UI tab working.
  `IdleRig --update` does the same from the command line.
- `--no-browser` (do not open the setup page automatically).
- Release builds in GitHub Actions on Windows and Linux, with build provenance attestation. A pushed tag creates a
  draft release with both binaries and `SHA256SUMS`.

### Changed

- `--wallet` is no longer required. A wrong `--xmrig-path` is still an error; without one, IdleRig looks next to
  itself, on `PATH`, and then for the copy it downloaded.
- Release file names are now `IdleRig-<version>-win-x64.exe` and `-linux-x64`, with a `SHA256SUMS` file
  (was `CHECKSUMS.txt`). The updater relies on these names.
- The web UI and `/api/status` gained `setup_required`, `update` and `activity.detection`.
  See [docs/web-ui-and-api.md](docs/web-ui-and-api.md).
- On Linux, logs default to `~/.local/share/idlerig/logs`.

### Fixed

- **Duplicate lines in the web UI log.** Polling used overlapping timers; a slow response made two requests with
  the same offset, and both appended the same lines.
- **Two instances could share the web UI port on Windows** and answer each other's page with the wrong token
  (the port is now claimed exclusively).
- A tray icon that cannot start (no display, no tray host) no longer logs a traceback; IdleRig continues without it.

## 0.3.0 (2026-10-12)

ZenMiner is now **IdleRig**. See [docs/migration-from-zenminer.md](docs/migration-from-zenminer.md).

### Fixed

- **Failed thread changes are no longer reported as successful.** The result tuple was used as
  a boolean, so the restart fallback never ran.
- **Huge pages are no longer disabled.** About 20–30% more RandomX hashrate.
- **Activity detection keeps working after 49.7 days of uptime.** The idle time mixed 64-bit and
  32-bit tick counters.
- **The rotator no longer races XMRig start-up.** Restarts always use the current wallet and
  thread count.
- **Relative `--xmrig-path` works.** XMRig now runs with its own folder as working directory.

### Changed

- **Rewritten as the `idlerig` package**, with modules for activity, threads, governor, rotator,
  XMRig, web and tray, plus 60+ tests against a fake XMRig.
- **Web UI rewritten.**
  - English only, no CDN.
  - Built-in hashrate chart, light/dark theme.
  - Incremental log view.
  - Dev-fee panel.
- **Flask removed;** the standard library HTTP server is used instead.
- **Dev fee.**
  - Always mined on `pool.supportxmr.com:3333`.
  - Anonymous worker `idlerig-<version>-<hash>`.
  - Each dev slice lasts until at least one share is accepted (max 20 min).
  - Documented in [docs/dev-fee.md](docs/dev-fee.md).
- **Returning to `active` is applied immediately;** only lower-activity states are debounced.
- **Default thread spec is `25%,50%,75%`** (was `1`).
- **`away` starts after 10 minutes without input** (was 15). Returning to `active` is immediate, so
  the shorter delay costs nothing when you come back.
- **Example start scripts use a `YOUR_WALLET` placeholder,** and IdleRig refuses to start with it.
- **Documentation rewritten in English** under `docs/`.

### Added

- **Thread value `0`** pauses mining in that state (XMRig `pause`, instant resume).
- **Watchdog** restarts XMRig if it crashes, with exponential back-off.
- **New options:** `--tls`, `--no-huge-pages`, `--xmrig-arg`, `--no-web`, `--log-dir`,
  `--verbose`, `--version`.
- **`--xmrig-path` is optional;** `xmrig.exe` next to IdleRig or on `PATH` is found automatically.
- **Application icon** (CPU chip with a crescent moon) for the tray, the .exe and the web UI.
  - The tray colour shows the state: teal = mining for you, amber = dev slice, grey = paused/stopped.
  - The tray menu shows the current status.
- **"CPU usage" card in the web UI.**
  - One field per state, with a live explanation such as "4 of 16 threads (≈ 25% of CPU)".
  - The current state is highlighted.
- **XMRig is tied to IdleRig's lifetime** through a Windows job object. It can no longer keep
  mining as an orphan after IdleRig crashes or is killed.
- **Port conflicts are detected.** If another XMRig already holds the API port, IdleRig reports
  it instead of running an uncontrollable second miner.
- **XMRig output goes to `logs/xmrig.log`** via XMRig's own `--log-file`. On Windows XMRig writes
  nothing to a redirected stdout.
- **The log records who started or stopped mining** (tray or web UI).
- **The windowless .exe shows start-up errors and `--help` / `--version` in a message box**
  instead of exiting silently.

### Security

- **XMRig's API token is random per run** (was the fixed `zenminer`).
- **All web API endpoints require the token,** including status, logs and downloads.
- **Requests with a non-loopback `Host` header are rejected** (DNS-rebinding protection).
- **The web UI token is random per run** unless `--http-token` is given.

## 0.2.1

- Adaptive state timing options (`--idle-after-min`, `--logout-after-min`, `--state-debounce-sec`).
- Console / no-console `.bat` examples.

## 0.2.0

- Web UI with hashrate chart, log viewer and token control.
- Wallet rotation with dev fee; repository clean-up.

## 0.0.1

- First version: XMRig controller with REST API and tray icon.
