IdleRig - mines Monero with your idle CPU, steps aside when you work.
https://github.com/zkuba/idlerig

Quick start
1. Double-click run_idlerig_hidden.bat (no window; IdleRig sits in the tray)
   or run_idlerig.bat (keeps a window open). IdleRig.exe on its own works too.
2. A setup page opens in your browser. Paste your Monero address, click
   "Download XMRig", pick a CPU level, click "Start mining".
3. That is all. Your choices are saved; the next start needs nothing.

Windows Security treats every miner as "potentially unwanted" and removes the
XMRig download unless its folder is excluded first. The setup page shows the
exact folder. IdleRig never changes your antivirus settings. Only run it on
computers you own.

Control and exit IdleRig from the tray icon (Open web UI / Exit).
To start it with Windows, put a shortcut to run_idlerig_hidden.bat in the
folder opened by Win+R -> shell:startup (or tick "start at login" on the setup page).

The .bat files are optional. Open them in Notepad to set a wallet, thread
levels, timings or a pool; settings given there override the saved ones.
Documentation: https://github.com/zkuba/idlerig/tree/main/docs
Something wrong? Open the web UI, click "Copy diagnostics" at the bottom and
paste it into an issue.
