# Troubleshooting

Start with the logs. On Windows they are in the `logs` folder next to `IdleRig.exe`; on Linux in
`~/.local/share/idlerig/logs`:

- `idlerig.log`: what IdleRig decided and why (state changes, switches, restarts);
- `xmrig.log`: XMRig's own log (hashrate, pool messages, huge-page status);
- `xmrig_console.log`: messages XMRig printed before its log was open, such as argument errors.

Add `--verbose` for more detail.

## IdleRig exits immediately

| Message | Fix |
|---|---|
| `set --wallet to your own Monero address` | Replace `YOUR_WALLET` in your `.bat` file, or just start IdleRig without `--wallet` to use the setup page. |
| `XMRig not found at --xmrig-path …` | The path you gave is wrong. Fix it or drop the option and let IdleRig find or download XMRig. |
| `IdleRig needs … Remove --no-web to use the setup page` | `--no-web` was given while the wallet or XMRig is still missing. Pass `--wallet` and `--xmrig-path`, or run once without `--no-web`. |
| `--threads: …` | See [thread syntax](configuration.md#thread-syntax). In `.bat` files write `%%` for `%`. |
| `Cannot open web UI port 5515` | Another IdleRig (or another program) uses the port. Exit the other instance or pass `--http-port`. |

## The XMRig download fails (Windows)

The setup page says `Windows Security blocked or removed the downloaded XMRig`, or the download
finishes but XMRig is not there. Windows Security (Defender) treats every miner as "potentially
unwanted" and removes the file the moment it is written. The download itself is fine: IdleRig has
already checked it against XMRig's published SHA-256.

1. Open **Windows Security > Virus & threat protection > Manage settings > Exclusions > Add an
   exclusion > Folder**, and add the folder the setup page shows (by default
   `%LOCALAPPDATA%\IdleRig\xmrig`). This needs administrator approval.
2. Click **Try again** on the setup page.
3. If Defender has already quarantined it, restore it under **Protection history**.

IdleRig deliberately does not change antivirus settings for you. Other antivirus products have a
similar exclusion list. If you would rather not download, put an `xmrig` you trust next to IdleRig
or pass `--xmrig-path`.

Other causes: no internet access or a proxy that blocks `github.com` (the message names the URL),
or a corporate network that blocks mining software. Only run IdleRig on computers you own.

## XMRig keeps restarting

The log shows `XMRig is not running (exit code …); restarting in …s`. Check `xmrig_console.log`
and `xmrig.log`. Common causes:

- **Antivirus removed or blocked `xmrig.exe`.** Most antivirus products flag miners. Add an
  exclusion for the XMRig folder, or download XMRig again.
- **Port 18080 in use** (XMRig cannot start its API). Pass `--xmrig-http-port 18081`.
- **Wrong XMRig build.** Use the official `xmrig-<version>-windows-x64.zip` (older releases:
  `-msvc-win64.zip`) on Windows, or `-linux-static-x64.tar.gz` on Linux.
- **Huge-pages problems.** Rare, but if XMRig crashes right after `huge pages` messages, try
  `--no-huge-pages`.

## Low hashrate

- **Huge pages are not enabled.** `xmrig.log` says `huge pages 0%`. On Windows, huge pages
  need the *Lock pages in memory* privilege. Run XMRig **once as administrator**: it grants the
  privilege to your account, then sign out and back in. After that, `huge pages 100%` should
  appear without admin rights.
- **`FAILED TO APPLY MSR MOD, HASHRATE WILL BE LOW`.** XMRig can tune CPU registers (MSR) for
  RandomX, which needs administrator rights on every start. Without them you lose roughly 10–15%.
  If you want this, run IdleRig as administrator. Its child XMRig inherits the rights.
- **Linux: huge pages.** XMRig reports `huge pages 0%` until the kernel has some reserved. As root:
  `sysctl -w vm.nr_hugepages=1280` (lasts until reboot; put `vm.nr_hugepages=1280` into
  `/etc/sysctl.d/` to keep it). IdleRig never uses `sudo` itself. XMRig's MSR tuning on Linux also
  needs root and the `msr` module; without it expect a lower hashrate.
- **Too many threads.** RandomX needs about 2 MB of L3 cache per thread. Beyond that, extra
  threads add heat but not hashrate. Compare `away` at 50%, 75% and 100% in the web UI chart.
- **You are looking at the `active` state.** Leave the computer alone, or lock it (`Win+L`), and
  watch the state change.

## The state never leaves `active`

- **Something keeps generating input.** Some mouse drivers, remote-desktop tools and games do this.
  Run `python -m idlerig.activity` (from source) to watch the idle counter.
- **IdleRig runs in a different session.** For example as a service or a scheduled task "whether
  the user is logged on or not". It must run in your interactive session; see
  [Start at login](configuration.md#start-at-login).
- **Linux: no idle source was found.** The web UI then says "activity detection is not available
  here" and the log has `No way to read user idle time found`. IdleRig tries, in order:
  1. **X11:** needs `libXss` (Debian/Ubuntu: `sudo apt install libxss1`) and a `DISPLAY`. Not used on Wayland sessions.
  2. **GNOME Mutter** over D-Bus (`gdbus`, from `libglib2.0-bin`): works on Wayland and X11.
  3. **systemd-logind** (`loginctl`): coarse, because the desktop sets the idle flag only after
     its own screen-blank delay. It is also where the screen lock comes from.

  Containers, WSL, SSH sessions and systems without systemd typically have none of these.
  `python3 -m idlerig.activity` prints the source it picked.
- **Unsupported platform.** Activity detection exists for Windows and Linux only.

## The state is `away` while I am working

A secure desktop (UAC prompt, Ctrl+Alt+Del screen) counts as locked while it is shown. If it
happens otherwise, run the activity diagnostic above and open an issue with its output.

## No tray icon

- `--no-tray` or `--no-web` was given. The tray needs the web UI for its **Open web UI** item.
- Running from source without `pystray` and `Pillow`: `pip install -r requirements.txt`.
- Windows hides new tray icons in the overflow area (`^`). Drag it to the taskbar.
- Linux: GNOME has no tray by default; install the *AppIndicator and KStatusNotifierItem* extension.
  Without a display or tray host IdleRig logs `Tray icon unavailable` and carries on; the web UI still works.

## The web UI asks for a token

The token changes on every start unless you pass `--http-token`. Open the UI from the tray, or
copy the `Web UI access:` link from `logs/idlerig.log`. (After an in-app update the token is carried
over, so an open tab keeps working.)

## The update did not work

- `update failed: … is the folder writable?` IdleRig replaces its own file, so the folder must be
  writable by you. Do not run it from `C:\Program Files`; use a folder of your own, or download the
  new version from the release page.
- `SHA-256 mismatch`: the download was corrupted or tampered with, and it was discarded. The old
  version keeps running. Try again later.
- Windows keeps the previous file as `IdleRig-….exe.old` for one more start and deletes it then.
- Nothing about updates is shown when `--no-update-check` is set.

## Thread changes cause restarts

The log says `Applying N threads via API failed; restarting XMRig` or
`XMRig still reports X threads after setting N`.

- **Very old XMRig.** Use XMRig 6.x.
- **`config.json` with a fixed CPU profile next to `xmrig.exe`.** IdleRig overrides CPU profiles
  through the API, but an unusual `config.json` can still interfere. Remove or rename it; IdleRig
  passes everything XMRig needs on the command line.

Restarts still work; they only cost a few seconds of hashrate each time.
