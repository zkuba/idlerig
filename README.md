# IdleRig

**Mine Monero with the CPU time you are not using.**

IdleRig runs [XMRig](https://github.com/xmrig/xmrig) for you on Windows and Linux and changes how
many CPU threads it may use depending on whether you are at the computer:

| You are…                               | State    | Default threads |
|----------------------------------------|----------|-----------------|
| working (recent keyboard/mouse input)  | `active` | 25% of CPUs     |
| away for 2+ minutes                    | `idle`   | 50%             |
| away for 10+ minutes, or screen locked | `away`   | 75%             |

When you come back, IdleRig switches to `active` immediately so your machine is responsive again.
Changes are applied live through XMRig's HTTP API, without restarting the miner.

> Formerly **ZenMiner**. It was renamed because "ZEN" is the ticker of an unrelated coin
> (Horizen). See [migration notes](docs/migration-from-zenminer.md).

## Features

- **Guided setup.** First start opens a page that takes your wallet, downloads and verifies XMRig, and starts mining.
- **Activity-aware threads.** Uses Windows input and lock-screen detection, or X11, GNOME and logind on Linux. Values can be absolute (`2,4,8`) or percentages (`25%,50%,100%`), and `0` pauses mining while you work.
- **Live changes, no restarts.** Thread count and pool are changed through XMRig's API. If the API is unavailable or a change cannot be confirmed, IdleRig restarts XMRig.
- **Watchdog.** If XMRig crashes, IdleRig restarts it with back-off.
- **No orphaned miners.** XMRig always stops together with IdleRig, even if IdleRig crashes or is killed from Task Manager.
- **Local web UI** at `http://127.0.0.1:5515/`.
  - Shows hashrate, shares, activity state, the dev-fee status and a live log.
  - Lets you start and stop mining and change settings.
  - A **CPU usage** card explains each level in plain terms, for example "4 of 16 threads (≈ 25% of CPU)".
- **Tray icon.** IdleRig lives in the notification area. Teal means mining for you, amber means dev-fee slice, grey means paused or stopped. The menu shows the current status.
- **Small and dependency-light.** Python standard library only; the tray icon optionally uses `pystray` and `Pillow`.

## Quick start

1. **Download** the file for your system from the [releases page](https://github.com/zkuba/idlerig/releases):
   `IdleRig-<version>-win-x64.exe` (Windows) or `IdleRig-<version>-linux-x64` (Linux, x86-64).
2. **Run it.** A setup page opens in your browser. Paste your Monero address, click **Download XMRig**,
   pick how much CPU it may use, and click **Start mining**.
3. That is all. Your choices are saved, so the next start needs no arguments. Optionally tick
   *Start IdleRig when I log in*.

> **Windows Security will block the XMRig download** unless you allow it first: it treats every miner
> as "potentially unwanted". The setup page shows the exact folder to add to the exclusions (Windows
> Security > Virus & threat protection > Manage settings > Exclusions). IdleRig never changes your
> antivirus settings itself, and the file it downloads is checked against XMRig's published SHA-256.

On Linux, make the file executable first: `chmod +x IdleRig-<version>-linux-x64 && ./IdleRig-<version>-linux-x64`.
Or install from source with [pipx](https://pipx.pypa.io/): `pipx install git+https://github.com/zkuba/idlerig`, then run `idlerig`.

Prefer the command line or a start script? Everything below still works, and any option you pass
beats the saved settings:

```powershell
.\IdleRig-<version>-win-x64.exe --wallet <YOUR_MONERO_ADDRESS> --threads "25%,50%,100%"
```

From source (Python 3.10+):

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m idlerig --wallet <YOUR_MONERO_ADDRESS> --xmrig-path C:\xmrig\xmrig.exe
```

### Linux notes

- Needs x86-64 and a glibc as new as Ubuntu 22.04's (2.35).
- **Activity detection** picks the best source it finds: X11 (`libXss`), GNOME's idle monitor
  (Wayland and X11), or systemd-logind. The screen lock comes from logind. If nothing works, IdleRig stays in
  the `active` level and says so in the web UI. This is tested against simulated X11/GNOME/logind answers
  and on Ubuntu under WSL2 (where no source exists, so it stays `active`); feedback from real desktops is welcome.
- XMRig exits together with IdleRig even if IdleRig is killed.
- For the full RandomX speed XMRig wants huge pages: `sudo sysctl -w vm.nr_hugepages=1280`
  (see [troubleshooting](docs/troubleshooting.md)).

## Updates

At start IdleRig checks GitHub once for a newer release (turn this off with `--no-update-check`). If there
is one, the web UI shows a banner with an **Update now** button, and a terminal run prints a notice and
asks. Accepting downloads the new version, verifies its SHA-256, replaces the program and restarts it
without any further steps. The file keeps its name and place, so shortcuts and start-at-login keep working.
`IdleRig --update` does the same from the command line. Installs from source or pipx only show the notice.

## Dev fee

By default IdleRig mines **2%** of the time for the developer: about 7 minutes every
5 h 50 min, on `pool.supportxmr.com`. The minimum is 1%. The web UI always shows the dev
wallet, the current owner and when the next switch happens.

The dev slice uses an anonymous worker name (`idlerig-<version>-<hash>`). This lets the developer
see how many installations are running, without learning your wallet.
Details: [docs/dev-fee.md](docs/dev-fee.md).

## Documentation

| Topic | |
|---|---|
| [How it works](docs/how-it-works.md) | States, thresholds, rotation, XMRig API |
| [Configuration](docs/configuration.md) | Settings file, all command-line options, thread syntax, start scripts, autostart |
| [Dev fee](docs/dev-fee.md) | Schedule formula, dev pool, worker naming |
| [Web UI and API](docs/web-ui-and-api.md) | UI tour, endpoints, authentication |
| [Building](docs/building.md) | Development setup, tests, building the .exe and the Linux binary, releases |
| [Troubleshooting](docs/troubleshooting.md) | Antivirus, huge pages, Linux detection, ports, logs |
| [Migrating from ZenMiner](docs/migration-from-zenminer.md) | Renamed files and options |
| [Changelog](CHANGELOG.md) | |

## Responsible use

Only run IdleRig on computers you own or are explicitly allowed to mine on. Mining increases
power use and heat. On laptops, consider low `active`/`idle` values or `0` to pause.

## License

[MIT](LICENSE)
