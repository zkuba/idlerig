import json

from idlerig import config
from idlerig.config import Config, check_wallet, merge

WALLET = "4" + "A" * 94


def test_missing_file_gives_empty_values(tmp_path):
    assert Config(tmp_path / "nope.json").values == {}


def test_update_round_trip(tmp_path):
    path = tmp_path / "sub" / "config.json"
    c = Config(path)
    c.update(wallet=WALLET, threads="1,2,3")
    again = Config(path)
    assert again.get("wallet") == WALLET and again.get("threads") == "1,2,3"
    assert not list(path.parent.glob(".config-*"))  # temp file cleaned up


def test_broken_or_wrong_type_file_is_ignored(tmp_path):
    p = tmp_path / "c.json"
    p.write_text("{not json", encoding="utf-8")
    assert Config(p).values == {}
    p.write_text(json.dumps([1, 2]), encoding="utf-8")
    assert Config(p).values == {}


def test_priority_cli_over_config_over_default():
    cli = {"pool": "cli:1", "worker": None}
    cfg = {"pool": "cfg:1", "worker": "cfgworker", "threads": "1,1,1"}
    out = merge(cli, cfg)
    assert out["pool"] == "cli:1"
    assert out["worker"] == "cfgworker"
    assert out["threads"] == "1,1,1"
    assert out["donate_level"] == config.DEFAULTS["donate_level"]


def test_false_on_the_command_line_is_not_confused_with_absent():
    assert merge({"tls": False}, {"tls": True})["tls"] is False
    assert merge({"tls": None}, {"tls": True})["tls"] is True


def test_check_wallet():
    assert check_wallet(WALLET) is None
    assert check_wallet(WALLET + ".worker") is None
    assert check_wallet("") and check_wallet("YOUR_WALLET") and check_wallet("4" + "A" * 50)


def test_config_dir_honours_xdg(monkeypatch, tmp_path):
    monkeypatch.setattr(config.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    assert config.config_dir() == tmp_path / "idlerig"
    assert config.data_dir() == tmp_path / "data" / "idlerig"
