import pytest

from idlerig import cli, paths
from idlerig.config import Config


def parse(*argv):
    return cli.build_parser().parse_args(list(argv))


def settings(*argv, config=None, tmp_path=None):
    cfg = Config(tmp_path / "config.json" if tmp_path else None)
    if config:
        cfg.values = dict(config)
    return cli.resolve(parse(*argv), cfg)


def test_defaults(tmp_path):
    s = settings("-u", "4" + "A" * 94, tmp_path=tmp_path)
    assert s["pool"] == cli.DEFAULT_POOL and s["donate_level"] == 2 and s["threads"] == cli.DEFAULT_THREADS
    assert s["away_after_min"] == 10 and not s["no_huge_pages"] and s["xmrig_http_port"] == 18080
    assert s["update_check"] is True


def test_wallet_is_optional_now(tmp_path):
    assert parse().wallet is None
    assert settings(tmp_path=tmp_path)["wallet"] is None


def test_command_line_beats_config_beats_default(tmp_path):
    cfg = {"pool": "cfg:1", "threads": "1,2,3", "wallet": "from-config"}
    s = settings("-o", "cli:2", config=cfg, tmp_path=tmp_path)
    assert s["pool"] == "cli:2"             # command line
    assert s["threads"] == "1,2,3"          # config file
    assert s["idle_after_min"] == 2         # default
    assert s["wallet"] == "from-config"


def test_no_update_check_flag_beats_config(tmp_path):
    assert settings("--no-update-check", config={"update_check": True}, tmp_path=tmp_path)["update_check"] is False
    assert settings(config={"update_check": False}, tmp_path=tmp_path)["update_check"] is False


def test_garbage_in_config_falls_back_to_defaults(tmp_path):
    s = settings(config={"threads": "lots", "idle_after_min": "soon", "away_after_min": -5}, tmp_path=tmp_path)
    assert s["threads"] == cli.DEFAULT_THREADS and s["idle_after_min"] == 2 and s["away_after_min"] == 10


def test_help_renders(capsys):
    with pytest.raises(SystemExit):
        parse("--help")
    out = capsys.readouterr().out
    assert "--donate-level" in out and "--update" in out


def test_errors_go_to_a_message_box_without_console(monkeypatch):
    shown = []
    monkeypatch.setattr(cli.sys, "platform", "win32")
    monkeypatch.setattr(cli, "has_console", lambda: False)
    monkeypatch.setattr(cli, "show_message", lambda text, error: shown.append((text, error)))
    p = cli.build_parser()
    with pytest.raises(SystemExit):
        cli.validate(p.parse_args(["-u", "YOUR_WALLET"]), p)
    with pytest.raises(SystemExit):
        p.parse_args(["--version"])
    assert shown[0][1] is True and "your own Monero address" in shown[0][0]
    assert shown[1] == (f"IdleRig {cli.__version__}\n", False)


def test_legacy_flags_are_accepted():
    a = parse("-u", "w", "--logout-after-min", "7", "--http-port-xmrig", "1234", "--tp", "60", "--http-debug")
    assert a.away_after_min == 7 and a.xmrig_http_port == 1234 and a.tp == 60


@pytest.mark.parametrize("wallet", ["YOUR_WALLET", "TWOJ_PORTFEL", ""])
def test_placeholder_wallet_is_rejected(wallet):
    p = cli.build_parser()
    with pytest.raises(SystemExit):
        cli.validate(p.parse_args(["-u", wallet]), p)


def test_bad_thread_spec_is_rejected():
    p = cli.build_parser()
    with pytest.raises(SystemExit):
        cli.validate(p.parse_args(["-u", "4" + "A" * 94, "-t", "lots"]), p)


def test_negative_timing_is_rejected():
    p = cli.build_parser()
    with pytest.raises(SystemExit):
        cli.validate(p.parse_args(["--idle-after-min", "-1"]), p)


def test_main_without_wallet_and_without_web_explains_what_is_missing(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(paths, "app_dir", lambda: tmp_path / "nowhere")
    monkeypatch.setattr(paths.shutil, "which", lambda name: None)
    monkeypatch.setattr(paths, "installed_xmrig", lambda: None)
    with pytest.raises(SystemExit) as e:
        cli.main(["--no-web", "--config", str(tmp_path / "c.json"), "--log-dir", str(tmp_path / "logs"),
                  "--no-update-check"])
    assert e.value.code == 1
    err = capsys.readouterr().err
    assert "wallet" in err and "XMRig" in err and "--no-web" in err


def test_main_with_a_wrong_explicit_xmrig_path_and_no_web_still_fails(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(paths, "installed_xmrig", lambda: None)
    with pytest.raises(SystemExit) as e:
        cli.main(["--xmrig-path", str(tmp_path / "nope.exe"), "--no-web", "--config", str(tmp_path / "c.json"),
                  "--log-dir", str(tmp_path / "logs"), "--no-update-check"])
    assert e.value.code == 1
    assert "XMRig not found" in capsys.readouterr().err


def test_wrong_explicit_xmrig_path_is_a_note_not_a_crash(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "installed_xmrig", lambda: None)
    assert "XMRig not found at --xmrig-path" in paths.explicit_path_problem(str(tmp_path / "nope.exe"))
    assert paths.explicit_path_problem(None) is None


def test_monero_address_pattern():
    assert cli.MONERO_ADDRESS.match("4" + "A" * 94)
    assert not cli.MONERO_ADDRESS.match("4" + "A" * 50)


def test_find_xmrig(tmp_path, monkeypatch):
    exe = tmp_path / "xmrig.exe"
    exe.write_bytes(b"")
    assert paths.find_xmrig(str(exe)) == exe
    assert paths.find_xmrig(str(tmp_path / "missing.exe")) is None
    monkeypatch.setattr(paths, "app_dir", lambda: tmp_path)
    assert paths.find_xmrig(None) == exe


def test_explicit_xmrig_path_does_not_fall_back_to_other_copies(tmp_path, monkeypatch):
    other = tmp_path / "xmrig.exe"
    other.write_bytes(b"")
    monkeypatch.setattr(paths, "app_dir", lambda: tmp_path)
    monkeypatch.setattr(paths, "installed_xmrig", lambda: None)
    assert paths.locate_xmrig(str(tmp_path / "nope.exe"), None) is None          # no guessing
    assert paths.locate_xmrig(None, str(tmp_path / "stale.exe")) == other         # config is a hint


def test_explicit_path_that_does_not_exist_yet_uses_the_downloaded_copy(tmp_path, monkeypatch):
    dl = tmp_path / "dl" / "xmrig.exe"
    dl.parent.mkdir()
    dl.write_bytes(b"")
    monkeypatch.setattr(paths, "app_dir", lambda: tmp_path / "empty")
    monkeypatch.setattr(paths, "installed_xmrig", lambda: dl)
    assert paths.locate_xmrig(str(tmp_path / "xmrig.exe"), None) == dl
    assert paths.explicit_path_problem(str(tmp_path / "xmrig.exe")) is None


def test_downloaded_xmrig_is_found_last(tmp_path, monkeypatch):
    exe = tmp_path / "dl" / "xmrig.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    monkeypatch.setattr(paths, "app_dir", lambda: tmp_path / "empty")
    monkeypatch.setattr(paths.shutil, "which", lambda name: None)
    monkeypatch.setattr(paths, "installed_xmrig", lambda: exe)
    assert paths.find_xmrig(None) == exe
