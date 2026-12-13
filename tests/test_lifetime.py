import os
import subprocess
import sys
import threading
import time

from idlerig import lifetime


def test_no_launcher_no_watcher():
    assert lifetime.launcher_pid({}) is None
    assert lifetime.launcher_pid({"NUITKA_ONEFILE_PARENT": "abc"}) is None
    assert lifetime.watch_launcher(lambda: None, environ={}) is None


def test_own_pid_is_ignored():
    assert lifetime.launcher_pid({"NUITKA_ONEFILE_PARENT": str(os.getpid())}) is None


def test_calls_back_once_when_launcher_is_gone():
    gone = threading.Event()
    calls = []
    state = {"alive": True}
    t = lifetime.watch_launcher(lambda: (calls.append(1), gone.set()), interval=0.01,
                                environ={"NUITKA_ONEFILE_PARENT": "999999"},
                                alive=lambda pid: state["alive"])
    assert t is not None
    time.sleep(0.05)
    assert not gone.is_set()
    state["alive"] = False
    assert gone.wait(2)
    t.join(2)
    assert calls == [1]


def test_process_alive_real_process():
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert lifetime.process_alive(p.pid)
    finally:
        p.kill()
        p.wait()
    assert not lifetime.process_alive(p.pid)
