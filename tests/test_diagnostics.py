import http.client
import json

from conftest import free_port

from idlerig import diagnostics
from idlerig.web import Services, WebServer

WALLET = "4" + "A" * 94
TOKEN = "s3cr3t-token-value"


def test_wallet_and_token_are_hidden():
    text = f"wallet {WALLET} and http://127.0.0.1:5515/#token={TOKEN} and again {TOKEN}"
    out = diagnostics.scrub(text, [TOKEN])
    assert WALLET not in out and TOKEN not in out
    assert "4AAAAA...AAAA" in out and "<hidden>" in out


def test_integrated_address_is_hidden_too():
    integrated = "4" + "B" * 105
    assert integrated not in diagnostics.scrub(f"x {integrated} y")


def test_build_contains_the_useful_parts(tmp_path):
    (tmp_path / "idlerig.log").write_text("\n".join(f"line {i} {WALLET}" for i in range(80)), encoding="utf-8")
    status = {"setup_required": False,
              "miner": {"running": True, "paused": False, "threads": 4, "restarts": 0, "pool": "pool:3333"},
              "activity": {"state": "idle", "detection": None, "cpu_count": 16},
              "update": {"available": True, "version": "9.9.9"}}
    text = diagnostics.build(status, tmp_path, secrets=[TOKEN])
    assert "IdleRig " in text and "NOT AVAILABLE" in text and "Update available: 9.9.9" in text
    assert "line 79" in text and "line 20 " not in text           # only the last 50 lines
    assert WALLET not in text


def test_build_in_setup_mode_without_logs(tmp_path):
    text = diagnostics.build({"setup_required": True, "setup": {"needs_xmrig": True}}, tmp_path)
    assert "setup page (still needed: xmrig)" in text


def test_endpoint_hides_the_token_it_is_protected_by(tmp_path):
    (tmp_path / "idlerig.log").write_text(f"Web UI access: http://127.0.0.1:1/#token={TOKEN}\n", encoding="utf-8")
    srv = WebServer(Services(None, None, None, tmp_path), free_port(), TOKEN)
    srv.start()
    try:
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
        c.request("GET", "/api/diagnostics")
        assert c.getresponse().status == 401
        c.close()
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
        c.request("GET", "/api/diagnostics", headers={"Authorization": f"Bearer {TOKEN}"})
        r = c.getresponse()
        text = json.loads(r.read())["text"]
        assert r.status == 200 and "IdleRig " in text and TOKEN not in text
    finally:
        srv.stop()
