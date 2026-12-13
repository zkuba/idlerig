# Configuration

IdleRig can be configured three ways. For each setting the first one that has a value wins:

1. **Command-line options** (below), usually in a [start script](#start-scripts).
2. **The settings file**, written by the setup page (see [Settings file](#settings-file)).
3. **Built-in defaults.**

Run `IdleRig --help` for the built-in summary.

## Settings file

The setup page saves your choices in a small JSON file, so a plain start needs no arguments:

| System | Location |
|---|---|
| Windows | `%APPDATA%\IdleRig\config.json` |
| Linux | `$XDG_CONFIG_HOME/idlerig/config.json`, usually `~/.config/idlerig/config.json` |

Use `--config FILE` to read another file. You can edit it by hand while IdleRig is stopped. Keys
(all optional): `wallet`, `pool`, `worker`, `tls`, `xmrig_path`, `xmrig_args` (a list),
`no_huge_pages`, `donate_level`, `threads`, `idle_after_min`, `away_after_min`, `state_debounce_sec`,
`xmrig_http_port`, `update_check`, `autostart`. They mean the same as the options of the same name below.
A value that is not valid is ignored, with a warning in the log. A broken file is ignored as a whole.

Without a wallet (none on the command line and none in the file) IdleRig starts the setup page instead.
The same happens when XMRig cannot be found, except with an explicit `--xmrig-path` that is wrong,
which is an error.

## Options

### Mining

| Option | Default | Description |
|---|---|---|
| `-u`, `--wallet ADDRESS` | settings file, else asked on the setup page | Your Monero address. Pool-specific suffixes such as `ADDRESS.paymentid` or `ADDRESS+diff` are passed through. |
| `-o`, `--pool HOST:PORT` | `pool.supportxmr.com:3333` | Pool to mine on for yourself. |
| `-p`, `--worker NAME` | computer name | Worker name shown on the pool dashboard (sent as the pool password, the usual convention). |
| `--tls` | off | Use TLS to connect to the pool (needed for TLS ports such as `:443` on many pools). |
| `--xmrig-path PATH` | `xmrig` next to IdleRig, then `PATH`, then the copy IdleRig downloaded | Location of XMRig. Relative paths are resolved against the current directory, then IdleRig's folder, then `PATH`. A path given here is never silently replaced by another XMRig. |
| `--xmrig-arg ARG` | – | Extra argument for XMRig. Repeat for several, e.g. `--xmrig-arg=--cpu-priority=1 --xmrig-arg=--randomx-1gb-pages`. |
| `--no-huge-pages` | off | Start XMRig with `--no-huge-pages`. Huge pages make RandomX roughly 20–30% faster; disable them only if XMRig fails to start. |
| `--donate-level PERCENT` | `2` | Dev fee, 1–100. Values outside this range are clamped. See [dev-fee.md](dev-fee.md). |

### Activity

| Option | Default | Description |
|---|---|---|
| `-t`, `--threads SPEC` | `25%,50%,75%` | Threads for `active,idle,away`. See [Thread syntax](#thread-syntax). |
| `--idle-after-min MIN` | `2` | Minutes without input before `idle`. Fractions allowed (`0.5` = 30 s). |
| `--away-after-min MIN` | `10` | Minutes without input before `away`. A locked screen is always `away`. Old name: `--logout-after-min`. |
| `--state-debounce-sec SEC` | `10` | How long a lower-activity state must hold before it is applied. Returning to `active` is always immediate. |

### Interface

| Option | Default | Description |
|---|---|---|
| `--http-port PORT` | `5515` | Web UI port (bound to 127.0.0.1 only). |
| `--http-token TOKEN` | random per run | Access token for the web UI/API. When omitted, a random token is generated, written to the log, and included in the tray's **Open web UI** link. |
| `--no-web` | off | Do not start the web UI (the tray icon needs it, so it is disabled too). |
| `--no-tray` | off | Do not show the tray icon. |
| `--no-browser` | off | Do not open the browser by itself when the setup page is needed (the address is printed or logged instead). |
| `--no-update-check` | off | Do not ask GitHub for a newer IdleRig at start. This is the only network request IdleRig makes besides mining and the XMRig download. |
| `--update` | | Install the newest release now and restart, without further questions; prints "up to date" otherwise. Only for the downloaded program, not for source or pipx installs. |
| `--config FILE` | per-user `config.json` | [Settings file](#settings-file) to read and write. |
| `--xmrig-http-port PORT` | `18080` | Port for XMRig's own API (127.0.0.1). Change it if 18080 is taken or you run two instances. Old name: `--http-port-xmrig`. |
| `--log-dir DIR` | Windows: `logs` next to the exe (or the current directory when run from source). Linux: `~/.local/share/idlerig/logs` | Where logs are written. |
| `-v`, `--verbose` | off | Debug logging. |
| `--version` | | Print the version and exit. |

Accepted but ignored, for compatibility with ZenMiner 0.2: `--tp`, `--http-debug` (now the same as
`--verbose`).

## Thread syntax

`--threads` takes one to three comma-separated values for `active,idle,away`:

| Value | Meaning |
|---|---|
| `4` | exactly 4 threads (capped at the number of logical CPUs) |
| `50%` | half of the logical CPUs, rounded, at least 1 |
| `0` or `0%` | pause mining in this state |

Missing values repeat the last one:

| Spec | active | idle | away (on 8 logical CPUs) |
|---|---|---|---|
| `2` | 2 | 2 | 2 |
| `1,4` | 1 | 4 | 4 |
| `25%,50%,100%` | 2 | 4 | 8 |
| `0,50%,100%` | paused | 4 | 8 |

> In `.bat` files every `%` must be doubled: `set THREADS=25%%,50%%,100%%`.

Rules of thumb:

- Using all logical CPUs rarely helps. RandomX is limited by L3 cache (about 2 MB per
  thread), so try `away` at 50–75% first and compare the hashrate in the web UI.
- Keep `active` low (1–2 threads or `0`) on machines you work on.

## Start scripts

You do not need a start script: `IdleRig.exe` alone opens the setup page and remembers what
you chose. Scripts are for fixed settings. The Windows zip (`IdleRig-<version>-win-x64.zip`) contains
two ready ones next to `IdleRig.exe`; the repository has the same files as examples:

| File | Behaviour |
|---|---|
| `run_idlerig.bat` (`.bat.example`) | A command window stays open while IdleRig runs. |
| `run_idlerig_hidden.bat` (`.bat.example`) | Starts IdleRig in the background with no window; control it from the tray. |

With `WALLET` left empty the setup page asks for it. If `xmrig.exe` is not next to IdleRig the setup
page offers to download it. Settings in a script override the saved ones. A wallet that is still the
placeholder `YOUR_WALLET` is refused. When you build from the repository, copy an example to a `.bat`
file (the real `.bat` files are git-ignored) and make sure the program is called `IdleRig.exe`.

Since 0.4.1 an `--xmrig-path` that points at a file that does not exist (yet) no longer stops IdleRig:
it opens the setup page, and after the download uses the copy it fetched.

## Start at login

The easiest way is the *Start IdleRig when I log in* box on the setup page. It writes:

- **Windows:** a value in `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`. No administrator
  rights needed. Remove it in Task Manager > Startup apps, or by deleting the `IdleRig` value.
- **Linux:** `~/.config/autostart/idlerig.desktop`.

Or by hand on Windows: press `Win+R`, type `shell:startup`, and put a shortcut to your
`run_idlerig_hidden.bat` there.

IdleRig needs your interactive session to detect activity. Start it at **logon** (as above), not
as a service or a "run whether user is logged on or not" scheduled task. A service runs in a separate
session where it can neither see your keyboard and mouse nor the lock screen.

## Running more than one instance

Each instance needs its own `--http-port` and `--xmrig-http-port`. Otherwise the second instance
reports that the port is in use.
