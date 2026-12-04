import http.client
import json

import pytest
from conftest import FAKE_XMRIG, free_port

from idlerig import autostart, onboarding
from idlerig.app import App
from idlerig.config import CPU_PRESETS, DEFAULTS, Config
from idlerig.fetch import DownloadJob
from idlerig.onboarding import Onboarding
from idlerig.web import Services, WebServer

TOKEN = "t"
WALLET = "4" + "A" * 94


class Env:
    pass


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A running web server in setup mode, with a fake XMRig and a fake autostart."""
    calls = []
    monkeypatch.setattr(autostart, "set_enabled", lambda on, command=None: calls.append(on))
    monkeypatch.setattr(autostart, "is_enabled", lambda: False)

    e = Env()
    e.autostart_calls = calls
    e.settings = dict(DEFAULTS, worker="pc", xmrig_http_port=free_port(), xmrig_path=str(FAKE_XMRIG))
    e.services = Services(None, None, None, tmp_path)
    e.app = App(e.settings, tmp_path, e.services)
    e.config = Config(tmp_path / "cfg" / "config.json")
    e.ob = Onboarding(e.app, e.config, DownloadJob(tmp_path / "dl", "http://127.0.0.1:9/none"))
    e.services.onboarding = e.ob
    e.srv = WebServer(e.services, free_port(), TOKEN)
    e.srv.start()
    yield e
    e.app.stop()
    e.srv.stop()


def call(e, method, path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", e.srv.server_address[1], timeout=20)
    headers = {"Authorization": f"Bearer {TOKEN}"}
    data = None
    if body is not None:
        data = json.dumps(body)
        headers["Content-Type"] = "application/json"
    conn.request(method, path, body=data, headers=headers)
    r = conn.getresponse()
    out = json.loads(r.read() or b"{}")
    conn.close()
    return r.status, out


def test_status_in_setup_mode(env):
    code, s = call(env, "GET", "/api/status")
    assert code == 200 and s["setup_required"] is True
    assert s["setup"]["needs_wallet"] is True and s["setup"]["needs_xmrig"] is False
    assert s["setup"]["presets"] == CPU_PRESETS


def test_control_is_refused_before_setup(env):
    code, body = call(env, "POST", "/api/control", {"action": "start"})
    assert code == 409 and "setup" in body["error"]


def test_bad_wallet_is_rejected_without_side_effects(env):
    code, body = call(env, "POST", "/api/setup", {"wallet": "hello", "preset": "light"})
    assert code == 400 and body["field"] == "wallet"
    assert not env.app.active and not env.config.path.exists() and env.autostart_calls == []


def test_bad_preset_and_threads_are_rejected(env):
    assert call(env, "POST", "/api/setup", {"wallet": WALLET, "preset": "turbo"})[0] == 400
    code, body = call(env, "POST", "/api/setup", {"wallet": WALLET, "threads": "lots"})
    assert code == 400 and body["field"] == "threads"
    assert not env.app.active


def test_missing_xmrig_is_reported(env):
    env.app.settings["xmrig_path"] = None
    env.app.cli_xmrig_path = None
    env.app.xmrig = lambda: None
    code, body = call(env, "POST", "/api/setup", {"wallet": WALLET, "preset": "light"})
    assert code == 400 and body["field"] == "xmrig"


def test_wizard_saves_config_and_starts_mining(env):
    code, body = call(env, "POST", "/api/setup", {"wallet": WALLET, "preset": "light", "autostart": True})
    assert code == 200 and body["ok"] is True, body
    assert env.app.active and env.app.miner.is_running()

    saved = json.loads(env.config.path.read_text(encoding="utf-8"))
    assert saved["wallet"] == WALLET and saved["threads"] == CPU_PRESETS["light"] and saved["autostart"] is True
    assert env.autostart_calls == [True]

    code, s = call(env, "GET", "/api/status")
    assert s["setup_required"] is False and s["miner"]["running"] is True
    assert s["user"]["wallet"] == WALLET and s["activity"]["threads_spec"] == CPU_PRESETS["light"]

    # Control now works, and a second setup is refused.
    assert call(env, "POST", "/api/control", {"action": "stop"})[0] == 200
    assert call(env, "POST", "/api/setup", {"wallet": WALLET})[0] == 409


def test_autostart_failure_is_a_warning_not_an_error(env, monkeypatch):
    def boom(on, command=None):
        raise PermissionError("registry is read-only")
    monkeypatch.setattr(autostart, "set_enabled", boom)
    code, body = call(env, "POST", "/api/setup", {"wallet": WALLET, "preset": "balanced", "autostart": True})
    assert code == 200 and body["ok"] is True
    assert any("start-at-login" in w for w in body["warnings"])
    assert json.loads(env.config.path.read_text(encoding="utf-8"))["autostart"] is False


def test_download_endpoint_reports_when_xmrig_exists(env):
    code, body = call(env, "POST", "/api/setup/xmrig")
    assert code == 200 and body["already"] is True


def test_download_unavailable_platform(env, monkeypatch):
    monkeypatch.setattr(onboarding.sys, "platform", "darwin")
    code, body = call(env, "POST", "/api/setup/xmrig")
    assert code == 400 and "not available" in body["error"]


def test_second_instance_cannot_take_the_port(env):
    with pytest.raises(OSError):
        WebServer(env.services, env.srv.server_address[1], "x")
