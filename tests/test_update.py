import hashlib
import http.client
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from idlerig import update
from idlerig.update import Updater, parse_version


class Server:
    """Serves a fake GitHub 'latest release' for IdleRig."""

    def __init__(self, tag, payload, sums_hash=None, with_asset=True):
        self.tag = tag
        self.payload = payload
        digest = hashlib.sha256(payload).hexdigest()
        self.sums_hash = sums_hash or digest
        self.with_asset = with_asset
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                base = f"http://127.0.0.1:{self.server.server_address[1]}"
                version = outer.tag.lstrip("v")
                name = update.asset_name(version)
                if self.path == "/api":
                    assets = [{"name": "SHA256SUMS", "browser_download_url": f"{base}/sums"}]
                    if outer.with_asset:
                        assets.append({"name": name, "browser_download_url": f"{base}/bin"})
                    body = json.dumps({"tag_name": outer.tag, "html_url": "https://example.test/rel",
                                       "assets": assets}).encode()
                elif self.path == "/bin":
                    body = outer.payload
                elif self.path == "/sums":
                    body = f"{outer.sums_hash} *{name}\n".encode()
                else:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.api = f"http://127.0.0.1:{self.srv.server_address[1]}/api"

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def serve():
    made = []

    def make(*a, **kw):
        s = Server(*a, **kw)
        made.append(s)
        return s
    yield make
    for s in made:
        s.close()


def test_parse_version():
    assert parse_version("v0.4.0") == (0, 4, 0)
    assert parse_version("0.10.1") > parse_version("0.9.9")   # numeric, not text, comparison
    assert parse_version("1.0.0-rc1") == (1, 0, 0)
    assert parse_version("garbage") == (0,)


def test_api_override_is_loopback_only(monkeypatch):
    monkeypatch.setenv(update.API_ENV, "http://127.0.0.1:9/api")
    assert update.api_url() == "http://127.0.0.1:9/api"
    monkeypatch.setenv(update.API_ENV, "https://evil.example/api")
    assert update.api_url() == update.LATEST_API
    monkeypatch.setenv(update.API_ENV, "http://evil.example/api")
    assert update.api_url() == update.LATEST_API
    monkeypatch.delenv(update.API_ENV)
    assert update.api_url() == update.LATEST_API


def test_no_update_when_current_or_older(serve):
    s = serve("v0.3.0", b"x")
    assert update.check(s.api, current="0.3.0") is None
    assert update.check(s.api, current="0.4.0") is None


def test_update_found(serve):
    s = serve("v0.4.0", b"x")
    info = update.check(s.api, current="0.3.0")
    assert info.version == "0.4.0" and info.release is not None and info.page == "https://example.test/rel"


def test_release_without_a_build_for_this_platform(serve):
    s = serve("v0.4.0", b"x", with_asset=False)
    info = update.check(s.api, current="0.3.0")
    assert info.version == "0.4.0" and info.release is None
    up = Updater(s.api, "0.3.0", target=None)
    up.check_now()
    ok, msg = up.apply()
    assert not ok and "no build" in msg


def test_apply_swaps_the_file_and_asks_for_restart(serve, tmp_path):
    new = b"NEW PROGRAM"
    s = serve("v0.4.0", new)
    target = tmp_path / "IdleRig.exe"
    target.write_bytes(b"OLD PROGRAM")
    restarted = []
    up = Updater(s.api, "0.3.0", target=target, on_restart=lambda: restarted.append(True))
    assert up.check_now() and up.can_apply()
    ok, msg = up.apply()
    assert ok and restarted == [True], msg
    assert target.read_bytes() == new
    assert not (tmp_path / "IdleRig.exe.new").exists()
    assert up.snapshot()["status"] == "ready"


def test_bad_checksum_leaves_the_old_program_alone(serve, tmp_path):
    s = serve("v0.4.0", b"NEW", sums_hash="0" * 64)
    target = tmp_path / "IdleRig.exe"
    target.write_bytes(b"OLD")
    restarted = []
    up = Updater(s.api, "0.3.0", target=target, on_restart=lambda: restarted.append(True))
    up.check_now()
    ok, msg = up.apply()
    assert not ok and "mismatch" in msg and restarted == []
    assert target.read_bytes() == b"OLD"
    assert not list(tmp_path.glob("*.new")) and not list(tmp_path.glob("*.old"))
    assert up.snapshot()["status"] == "error"


def test_install_that_cannot_update_itself(serve):
    s = serve("v0.4.0", b"x")
    up = Updater(s.api, "0.3.0", target=None)   # source/pipx install: no target
    up.check_now()
    snap = up.snapshot()
    assert snap["available"] and snap["version"] == "0.4.0" and snap["can_apply"] is False
    ok, msg = up.apply()
    assert not ok and "cannot update itself" in msg


def test_background_check_repeats_until_an_update_appears(serve):
    s = serve("v0.3.0", b"x")
    up = Updater(s.api, "0.3.0", target=None)
    found = threading.Event()
    up.check_in_background(lambda info: found.set(), every=0.05)
    assert not found.wait(0.3)            # nothing newer yet: keeps looking
    s.tag = "v0.4.1"                      # a release appears while IdleRig is running
    assert found.wait(5)
    assert up.snapshot()["available"] and up.snapshot()["version"] == "0.4.1"


def test_unreachable_server_is_silent(tmp_path):
    up = Updater("http://127.0.0.1:9/none", "0.3.0")
    assert up.check_now() is None and up.snapshot()["available"] is False


def test_swap_in_rolls_back_when_the_new_file_cannot_be_moved(monkeypatch, tmp_path):
    monkeypatch.setattr(update.sys, "platform", "win32")
    target = tmp_path / "IdleRig.exe"
    target.write_bytes(b"OLD")
    missing = tmp_path / "IdleRig.exe.new"     # does not exist -> the second replace fails
    with pytest.raises(OSError):
        update.swap_in(missing, target)
    assert target.read_bytes() == b"OLD"


def test_swap_in_on_windows_keeps_old_as_dot_old(monkeypatch, tmp_path):
    monkeypatch.setattr(update.sys, "platform", "win32")
    target = tmp_path / "IdleRig.exe"
    target.write_bytes(b"OLD")
    new = tmp_path / "IdleRig.exe.new"
    new.write_bytes(b"NEW")
    update.swap_in(new, target)
    assert target.read_bytes() == b"NEW" and (tmp_path / "IdleRig.exe.old").read_bytes() == b"OLD"


def test_web_update_endpoint_and_status(serve, tmp_path):
    from conftest import free_port

    from idlerig.web import Services, WebServer
    s = serve("v0.4.0", b"NEWBIN")
    target = tmp_path / "IdleRig.exe"
    target.write_bytes(b"OLD")
    restarted = threading.Event()
    up = Updater(s.api, "0.3.0", target=target, on_restart=restarted.set)
    up.check_now()
    srv = WebServer(Services(None, None, None, tmp_path, updater=up), free_port(), "t")
    srv.start()
    try:
        def req(method, path):
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
            c.request(method, path, headers={"Authorization": "Bearer t"})
            r = c.getresponse()
            return r.status, json.loads(r.read() or b"{}")

        code, st = req("GET", "/api/status")
        assert st["update"]["available"] and st["update"]["can_apply"] and st["update"]["version"] == "0.4.0"
        assert req("POST", "/api/update")[0] == 202
        assert restarted.wait(10)
        assert target.read_bytes() == b"NEWBIN"
        assert req("GET", "/api/status")[1]["update"]["status"] == "ready"
    finally:
        srv.stop()


def test_web_update_refused_when_nothing_to_apply(tmp_path):
    from conftest import free_port

    from idlerig.web import Services, WebServer
    srv = WebServer(Services(None, None, None, tmp_path, updater=Updater("http://127.0.0.1:9/x")),
                    free_port(), "t")
    srv.start()
    try:
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
        c.request("POST", "/api/update", headers={"Authorization": "Bearer t"})
        assert c.getresponse().status == 400
    finally:
        srv.stop()
