# Building and development

## Requirements

- Windows 10/11 x64 or Linux x86-64 (activity detection exists for both)
- Python 3.10 or newer
- For the Windows `.exe`: a C compiler. Nuitka downloads MinGW automatically if none is found.
- For the Linux binary: `gcc` and `patchelf` (`sudo apt install build-essential patchelf`).

## Set up

```powershell
git clone https://github.com/zkuba/idlerig.git
cd idlerig
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
```

## Run from source

```powershell
.venv\Scripts\python -m idlerig --wallet <YOUR_WALLET> --xmrig-path C:\xmrig\xmrig.exe
```

Without real mining, use the fake XMRig that the tests use. It serves the same API and
"finds" a share every 2 seconds:

```powershell
.venv\Scripts\python -m idlerig --wallet <ANY_MONERO_ADDRESS> --xmrig-path tests\fake_xmrig.py `
    --http-token dev --idle-after-min 0.2 --away-after-min 0.5 --state-debounce-sec 3
```

Then open `http://127.0.0.1:5515/#token=dev`. Leave the mouse alone for 12 s to see the `idle`
transition.

Check activity detection on your machine (lock the screen with `Win+L` while it runs):

```powershell
.venv\Scripts\python -m idlerig.activity
```

## Tests

```powershell
.venv\Scripts\python -m pytest -q
```

| File | Covers |
|---|---|
| `tests/test_threads.py` | `--threads` parsing and resolution |
| `tests/test_governor.py` | State machine, debounce, immediate return to `active` (fake clock) |
| `tests/test_rotator.py` | Dev-fee schedule table, alternation, share guarantee, worker name |
| `tests/test_xmrig.py` | Real child process (`fake_xmrig.py`): live thread/pool changes, API failure → restart, unconfirmed change → restart, pause/resume, watchdog and back-off |
| `tests/test_web.py` | Auth (401/403), status, control actions, incremental logs, downloads |
| `tests/test_cli.py` | Options, legacy flags, priority command line > settings file > defaults, XMRig discovery |
| `tests/test_config.py` | Settings file: round trip, broken files, per-user directories |
| `tests/test_fetch.py` | XMRig download against a local fake GitHub: SHA-256 checks, unsafe archives, antivirus-blocked files |
| `tests/test_onboarding.py` | The setup wizard through the real web server, with a fake XMRig |
| `tests/test_update.py` | Update check, download, file swap and rollback, `/api/update` |
| `tests/test_activity_linux.py` | Linux idle/lock sources with simulated X11, Mutter and logind; XMRig dies with its parent (Linux only) |

`fake_xmrig.py` can simulate failures with environment variables:

- `FAKE_XMRIG_NO_PUT=1`: config changes fail;
- `FAKE_XMRIG_IGNORE_THREADS=1`: thread changes are accepted but not applied.

## Build the .exe

```powershell
.\build.ps1
```

The script:

1. reads the version from `idlerig/__init__.py`;
2. runs the tests and stops if any fail;
3. generates `build\idlerig.ico` from `idlerig/icon.py`;
4. builds `dist\IdleRig-<version>-win-x64.exe` with Nuitka: one file, no console window, with that
   icon and the web UI embedded;
5. optionally signs it (`-PfxPath cert.pfx -PfxPassword (Read-Host -AsSecureString)`);
6. writes `dist\SHA256SUMS`.

A first build takes several minutes. Later builds are faster thanks to Nuitka's cache.

## Build the Linux binary

```bash
./build.sh
```

Same steps, producing `dist/IdleRig-<version>-linux-x64` and `dist/SHA256SUMS`. The binary needs at
least the glibc it was built with, so build on the oldest system you want to support (CI uses
Ubuntu 22.04).

The file names are not cosmetic: the self-update in `idlerig/update.py` looks for exactly
`IdleRig-<version>-win-x64.exe` or `IdleRig-<version>-linux-x64` plus `SHA256SUMS` in the latest
release.

## Releasing

1. Bump `__version__` in `idlerig/__init__.py` (the only place the version lives).
2. Add a section to `CHANGELOG.md` and merge to `main`.
3. Push the tag `vX.Y.Z`. [`.github/workflows/build.yml`](../.github/workflows/build.yml) then runs the
   tests on Windows and Linux, builds both binaries (and the Windows zip with the start scripts),
   attests their build provenance, merges the checksums and creates a **draft** release.
4. Download the artifacts from the draft and try them. Publish the draft when they work.
   Releases are immutable on this repository: once published, files can no longer be added or
   replaced, so check the asset list first.

Until step 4 nothing is public, and users' IdleRig does not see the new version.

## Code layout

See [how-it-works.md](how-it-works.md#how-idlerig-works) for the module overview.

Conventions:

- **Standard library only** in `idlerig/`, except the optional tray (`pystray`, `Pillow`).
- **Explicit results.** Functions that talk to XMRig return `bool` or `None` on failure and never
  raise for network errors. Callers decide whether to fall back to a restart.
- **One owner of XMRig changes.** Everything that changes XMRig goes through `Miner` in
  `idlerig/xmrig.py`.
- **Logs and UI in English.**
