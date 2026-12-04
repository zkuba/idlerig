import hashlib
import io
import json
import tarfile
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from idlerig import fetch


def make_zip(members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buf.getvalue()


def make_tar(members):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return buf.getvalue()


@pytest.fixture
def platform_win(monkeypatch):
    monkeypatch.setattr(fetch, "_platform", lambda: "win32")


class Release:
    """A fake GitHub release served from localhost."""

    def __init__(self, archive, version="9.9.9", sums_hash=None, name=None, digest=None):
        self.version = version
        self.name = name or f"xmrig-{version}-windows-x64.zip"
        self.archive = archive
        self.sums_hash = sums_hash or hashlib.sha256(archive).hexdigest()
        self.digest = digest or self.sums_hash
        self.archive_hits = 0
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                base = f"http://127.0.0.1:{self.server.server_address[1]}"
                if self.path == "/api":
                    body = json.dumps({"tag_name": f"v{outer.version}", "assets": [
                        {"name": outer.name, "browser_download_url": f"{base}/a",
                         "digest": "sha256:" + outer.digest},
                        {"name": "SHA256SUMS", "browser_download_url": f"{base}/sums"}]}).encode()
                elif self.path == "/a":
                    outer.archive_hits += 1
                    body = outer.archive
                elif self.path == "/sums":
                    body = f"{outer.sums_hash} *{outer.name}\n".encode()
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
def release():
    made = []

    def make(*a, **kw):
        r = Release(*a, **kw)
        made.append(r)
        return r
    yield make
    for r in made:
        r.close()


def test_parse_sums_accepts_both_formats():
    h = "a" * 64
    assert fetch.parse_sums(f"{h} *x.zip\n{h.upper()}  y.zip\njunk\n") == {"x.zip": h, "y.zip": h}


def test_install_verifies_and_unpacks(platform_win, release, tmp_path):
    r = release(make_zip({"xmrig-9.9.9/xmrig.exe": b"MZ", "xmrig-9.9.9/config.json": b"{}"}))
    seen = []
    exe = fetch.install(lambda d, t: seen.append(d), tmp_path, r.api)
    assert exe.name == "xmrig.exe" and exe.read_bytes() == b"MZ"
    assert seen and fetch.installed_xmrig(tmp_path) == exe
    assert not list((tmp_path / "xmrig").glob("*.part"))


def test_second_install_reuses_existing(platform_win, release, tmp_path):
    r = release(make_zip({"x/xmrig.exe": b"MZ"}))
    first = fetch.install(None, tmp_path, r.api)
    assert fetch.install(None, tmp_path, r.api) == first
    assert r.archive_hits == 1  # the second call did not download again


def test_hash_mismatch_installs_nothing(platform_win, release, tmp_path):
    r = release(make_zip({"x/xmrig.exe": b"MZ"}), sums_hash="0" * 64)
    with pytest.raises(fetch.FetchError):
        fetch.install(None, tmp_path, r.api)
    assert fetch.installed_xmrig(tmp_path) is None
    assert not list((tmp_path / "xmrig").glob("*"))


def test_disagreeing_checksums_install_nothing(platform_win, release, tmp_path):
    r = release(make_zip({"x/xmrig.exe": b"MZ"}), digest="2" * 64)
    with pytest.raises(fetch.FetchError, match="disagree"):
        fetch.install(None, tmp_path, r.api)
    assert fetch.installed_xmrig(tmp_path) is None


def test_antivirus_block_is_explained(platform_win, release, tmp_path, monkeypatch):
    """Defender makes opening the fresh archive fail with a bare 'Errno 22'."""
    r = release(make_zip({"x/xmrig.exe": b"MZ"}))

    def blocked(archive, dest):
        raise OSError(22, "Invalid argument")
    monkeypatch.setattr(fetch, "unpack", blocked)
    with pytest.raises(fetch.FetchError, match="Windows Security blocked") as e:
        fetch.install(None, tmp_path, r.api)
    assert str(tmp_path / "xmrig") in str(e.value)       # tells the user which folder to allow
    assert not list((tmp_path / "xmrig").glob("*"))      # nothing half-installed is left


def test_exe_removed_after_unpacking_is_explained(platform_win, release, tmp_path, monkeypatch):
    r = release(make_zip({"x/xmrig.exe": b"MZ"}))
    real_replace = fetch.os.replace

    def replace_then_vanish(src, dst):
        real_replace(src, dst)
        for f in fetch.Path(dst).rglob("xmrig.exe"):   # the antivirus deletes it right away
            f.unlink()
    monkeypatch.setattr(fetch.os, "replace", replace_then_vanish)
    with pytest.raises(fetch.FetchError, match="Windows Security blocked"):
        fetch.install(None, tmp_path, r.api)


def test_path_traversal_is_rejected(platform_win, release, tmp_path):
    r = release(make_zip({"../evil.txt": b"x", "x/xmrig.exe": b"MZ"}))
    with pytest.raises(fetch.FetchError):
        fetch.install(None, tmp_path, r.api)
    assert not (tmp_path / "evil.txt").exists() and not (tmp_path.parent / "evil.txt").exists()
    assert fetch.installed_xmrig(tmp_path) is None


def test_linux_tarball_gets_executable_bit(monkeypatch, release, tmp_path):
    monkeypatch.setattr(fetch, "_platform", lambda: "linux")
    r = release(make_tar({"xmrig-9.9.9/xmrig": b"\x7fELF"}), name="xmrig-9.9.9-linux-static-x64.tar.gz")
    exe = fetch.install(None, tmp_path, r.api)
    assert exe.name == "xmrig" and exe.read_bytes() == b"\x7fELF"
    if fetch.os.name != "nt":
        assert exe.stat().st_mode & 0o111


def test_tar_with_symlink_is_rejected(monkeypatch, tmp_path):
    monkeypatch.setattr(fetch, "_platform", lambda: "linux")
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        link = tarfile.TarInfo("x/link")
        link.type = tarfile.SYMTYPE
        link.linkname = "/etc/passwd"
        t.addfile(link)
    archive = tmp_path / "a.tar.gz"
    archive.write_bytes(buf.getvalue())
    with pytest.raises(fetch.FetchError):
        fetch.unpack(archive, tmp_path / "out")


def test_missing_platform_build_is_reported(platform_win, release, tmp_path):
    r = release(make_zip({"x/xmrig.exe": b"MZ"}), name="xmrig-9.9.9-something-else.zip")
    with pytest.raises(fetch.FetchError, match="no build for this platform"):
        fetch.install(None, tmp_path, r.api)


def test_insecure_url_is_refused():
    with pytest.raises(fetch.FetchError):
        fetch._check_url("http://example.com/x")
    assert fetch._check_url("http://127.0.0.1:1/x")


def test_download_job_reports_error_and_success(platform_win, release, tmp_path):
    bad = release(make_zip({"x/xmrig.exe": b"MZ"}), sums_hash="1" * 64)
    job = fetch.DownloadJob(tmp_path, bad.api)
    assert job.start()
    for _ in range(100):
        if job.snapshot()["status"] != "running":
            break
        fetch.threading.Event().wait(0.05)
    assert job.snapshot()["status"] == "error" and "mismatch" in job.snapshot()["message"]

    good = release(make_zip({"x/xmrig.exe": b"MZ"}))
    job = fetch.DownloadJob(tmp_path, good.api)
    job.start()
    for _ in range(100):
        if job.snapshot()["status"] != "running":
            break
        fetch.threading.Event().wait(0.05)
    snap = job.snapshot()
    assert snap["status"] == "done" and snap["path"].endswith("xmrig.exe")
