import logging
import sys
import threading
import time

import pytest

from idlerig import activity_linux as al
from idlerig import xmrig
from idlerig.activity_linux import LinuxActivity, Unavailable


class FakeX11:
    name = "X11"

    def __init__(self, idle=5.0, broken=False):
        self.idle, self.broken = idle, broken

    def idle_seconds(self):
        if self.broken:
            raise Unavailable("X server went away")
        return self.idle


def runner(table):
    """Fake command runner: the first key found in the command line wins."""
    calls = []

    def run(cmd):
        calls.append(cmd)
        for key, reply in table.items():
            if key in cmd[0]:
                if isinstance(reply, Exception):
                    raise reply
                return reply
        raise Unavailable(f"{cmd[0]}: not found")
    run.calls = calls
    return run


LOGIND_UNLOCKED = "IdleHint=no\nIdleSinceHint=0\nLockedHint=no\n"
LOGIND_LOCKED = "IdleHint=yes\nIdleSinceHint=0\nLockedHint=yes\n"


def make(env, table, x11=None):
    factory = (lambda e: x11) if x11 else (lambda e: (_ for _ in ()).throw(Unavailable("no DISPLAY")))
    return LinuxActivity(env=env, run=runner(table), x11_factory=factory)


def test_x11_session_prefers_x11_and_uses_logind_for_the_lock():
    a = make({"DISPLAY": ":0", "XDG_SESSION_TYPE": "x11"}, {"loginctl": LOGIND_LOCKED}, x11=FakeX11(42))
    assert a.idle_seconds() == 42 and a.is_locked() is True
    assert a.describe() == "X11 idle + logind lock"


def test_wayland_skips_x11_and_uses_mutter():
    table = {"gdbus": "(uint64 12345,)\n", "loginctl": LOGIND_UNLOCKED}
    a = make({"DISPLAY": ":0", "XDG_SESSION_TYPE": "wayland"}, table, x11=FakeX11(999))
    assert a.idle_seconds() == pytest.approx(12.345)
    assert a.is_locked() is False
    assert a.describe().startswith("GNOME Mutter")


def test_falls_back_to_logind_idle_hint():
    since_us = int((time.time() - 300) * 1e6)
    table = {"loginctl": f"IdleHint=yes\nIdleSinceHint={since_us}\nLockedHint=no\n"}
    a = make({"XDG_SESSION_TYPE": "tty"}, table)
    assert a.idle_seconds() == pytest.approx(300, abs=5)
    assert a.describe().startswith("logind idle")


def test_logind_not_idle_means_zero():
    a = make({}, {"loginctl": LOGIND_UNLOCKED})
    assert a.idle_seconds() == 0.0 and a.available()


def test_nothing_available_is_neutral_and_says_so(caplog):
    with caplog.at_level(logging.WARNING):
        a = make({}, {})
    assert a.idle_seconds() == 0.0 and a.is_locked() is False
    assert a.available() is False
    assert a.describe() == "none idle + no lock detection"
    assert "stay in the 'active' state" in caplog.text


def test_idle_source_dying_later_is_neutral_and_logged_once(caplog):
    x = FakeX11(10)
    a = make({"DISPLAY": ":0"}, {"loginctl": LOGIND_UNLOCKED}, x11=x)
    assert a.idle_seconds() == 10
    x.broken = True
    with caplog.at_level(logging.WARNING):
        assert a.idle_seconds() == 0.0
        assert a.idle_seconds() == 0.0
    assert caplog.text.count("stopped working") == 1


def test_logind_is_cached_between_ticks():
    run = runner({"loginctl": LOGIND_UNLOCKED})
    a = LinuxActivity(env={}, run=run, x11_factory=lambda e: (_ for _ in ()).throw(Unavailable("x")))
    for _ in range(5):
        a.idle_seconds()
        a.is_locked()
    assert len([c for c in run.calls if c[0] == "loginctl"]) == 1


def test_session_id_is_passed_to_loginctl():
    run = runner({"loginctl": LOGIND_UNLOCKED})
    LinuxActivity(env={"XDG_SESSION_ID": "c2"}, run=run,
                  x11_factory=lambda e: (_ for _ in ()).throw(Unavailable("x"))).is_locked()
    assert [c for c in run.calls if c[0] == "loginctl"][0][:3] == ["loginctl", "show-session", "c2"]


def test_mutter_reply_is_parsed_from_the_value_not_the_type_name():
    assert al.MutterIdle(lambda cmd: "(uint64 7000,)\n").idle_seconds() == 7.0


def test_garbage_replies_are_unavailable_not_crashes():
    a = make({"XDG_SESSION_TYPE": "wayland"}, {"gdbus": "nonsense", "loginctl": "nothing useful"})
    assert a.idle_seconds() == 0.0 and not a.available()


def test_x11_needs_a_display():
    with pytest.raises(Unavailable):
        al.X11Idle({})


def test_parse_properties():
    assert al.parse_properties("A=1\nB=x=y\njunk\n") == {"A": "1", "B": "x=y"}


# ----------------------------------------------------------------------------- spawner


def test_spawned_child_outlives_the_thread_that_requested_it():
    """The reason for the spawner: restarts come from short-lived threads."""
    holder = {}

    def request():
        holder["proc"] = xmrig._popen([sys.executable, "-c", "import time; time.sleep(30)"],
                                      stdin=xmrig.subprocess.DEVNULL)

    t = threading.Thread(target=request)
    t.start()
    t.join()
    time.sleep(0.5)  # on Linux, PDEATHSIG would have fired by now if the forking thread mattered
    try:
        assert holder["proc"].poll() is None
    finally:
        holder["proc"].kill()
        holder["proc"].wait()


def test_spawner_reports_errors_to_the_caller():
    s = xmrig._Spawner()
    with pytest.raises(OSError):
        s.popen(["/definitely/not/a/program"])


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="PR_SET_PDEATHSIG is Linux only")
def test_child_is_killed_when_the_parent_dies(tmp_path):
    """kill -9 on the parent must take the child with it (what job objects do on Windows)."""
    import os
    import signal
    import subprocess
    pidfile = tmp_path / "child.pid"
    code = (
        "import subprocess, sys, time\n"
        "from idlerig import xmrig\n"
        f"p = xmrig._popen([sys.executable, '-c', 'import time; time.sleep(60)'], stdin=subprocess.DEVNULL)\n"
        f"open({str(pidfile)!r}, 'w').write(str(p.pid))\n"
        "time.sleep(60)\n"
    )
    parent = subprocess.Popen([sys.executable, "-c", code], cwd=str(xmrig.Path(__file__).resolve().parent.parent))
    try:
        for _ in range(100):
            if pidfile.exists() and pidfile.read_text():
                break
            time.sleep(0.1)
        child = int(pidfile.read_text())
        os.kill(child, 0)  # alive
        parent.kill()
        parent.wait()
        for _ in range(50):
            try:
                os.kill(child, 0)
                # a zombie still answers kill(0); check its state
                state = open(f"/proc/{child}/stat").read().split(") ")[1][0]
                if state == "Z":
                    break
            except (ProcessLookupError, FileNotFoundError):
                break
            time.sleep(0.1)
        else:
            os.kill(child, signal.SIGKILL)
            pytest.fail("child survived its parent")
    finally:
        parent.kill()
