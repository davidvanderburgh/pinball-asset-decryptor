"""PAD-2652: a Mac or Linux update fetches only the parts that changed.

The release side is installer/make_delta_bundle.py, the app side
core/update_delta_bundle.py; both run here for real, over a stand-in for
GitHub's downloads (redirect, byte ranges).  Nothing goes on the network.
"""

import gzip
import hashlib
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import urllib.error

import pytest

pytest.importorskip("numpy")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "installer"))

import make_delta_bundle as mdb  # noqa: E402
from pinball_decryptor import app as app_mod  # noqa: E402
from pinball_decryptor.core import update_delta_bundle as udb  # noqa: E402
from pinball_decryptor.core import updater  # noqa: E402
from pinball_decryptor.core.update_delta import DeltaUnavailable  # noqa: E402

REPO = "o/r"
MAC = "Pinball_Asset_Decryptor_v%s_macOS_AppleSilicon"
LINUX = "Pinball_Asset_Decryptor_v%s_Linux_x86_64"


def _noise(seed, n):
    return random.Random(seed).randbytes(n)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _read(path):
    with open(path, "rb") as f:
        return f.read()


class _Resp(io.BytesIO):
    def __init__(self, data, status, url):
        super().__init__(data)
        self.status, self._url = status, url
        self.headers = {"Content-Length": str(len(data))}

    def geturl(self):
        return self._url


class _GitHub:
    """Release downloads: ``{name: bytes}``.  Answers from a CDN address
    that differs from the one asked, as GitHub's does."""

    def __init__(self):
        self.files, self.requests = {}, []
        self.ignore_ranges = False
        self.fail = 0                    # this many range requests break
        self.lock = threading.Lock()

    def __call__(self, req, timeout=None):
        url = req.full_url
        name = url.rsplit("/", 1)[-1]
        rng = req.headers.get("Range")
        with self.lock:
            self.requests.append((url, rng))
            if rng and self.fail:
                self.fail -= 1
                raise ConnectionResetError("dropped")
        if name not in self.files:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        data, status = self.files[name], 200
        if rng and not self.ignore_ranges:
            lo, hi = map(int, re.match(r"bytes=(\d+)-(\d+)$", rng).groups())
            assert lo <= hi < len(data)
            data, status = data[lo:hi + 1], 206
        return _Resp(data, status, "https://cdn.example/x/" + name)

    @property
    def ranged(self):
        return sum(int(b) - int(a) + 1 for a, b in (
            r[6:].split("-") for _u, r in self.requests if r))


# ------------------------------------------------------------- the cutter
def test_the_cuts_never_change():
    """Another way of cutting matches no earlier release's pieces, and every
    copy's next update is then a whole download."""
    data = _noise(1, 300_000)
    for bits in (12, 13, 15):
        cuts = mdb.cut(data, bits)
        sizes = [b - a for a, b in zip(cuts, cuts[1:])]
        assert cuts[0] == 0 and cuts[-1] == len(data)
        assert max(sizes) <= 4 << bits
        assert min(sizes[:-1]) >= 1 << (bits - 2)
        assert (1 << bits) / 2.5 < sum(sizes) / len(sizes) < (1 << bits) * 2.5
    assert mdb.cut(data, 12)[:4] == [0, 4807, 9117, 13823]
    assert mdb.cut(b"", 12) == [0] and mdb.cut(b"x", 12) == [0, 1]


def test_the_cuts_do_not_depend_on_where_a_block_of_work_ends(monkeypatch):
    data = _noise(2, 400_000)
    want = mdb.cut(data, 12)
    monkeypatch.setattr(mdb, "_STEP", 1 << 15)
    assert mdb.cut(data, 12) == want


def test_an_insertion_only_changes_the_pieces_around_it():
    data = _noise(3, 500_000)
    new = data[:200_000] + b"a line more" + data[200_000:]

    def ids(d):
        c = mdb.cut(d, 12)
        return [udb.piece_id(d[a:b]) for a, b in zip(c, c[1:])]
    assert len(set(ids(new)) - set(ids(data))) <= 3


# ------------------------------------------------------------------ Linux
@pytest.fixture
def linux(tmp_path):
    """v1.0.0 and v1.1.0 of an AppImage, two spots changed and one part
    moved, with their lists on the stand-in GitHub."""
    out = tmp_path / "out"
    out.mkdir()
    a, b, c = (_noise(i, 900_000) for i in (10, 11, 12))
    old = a + b + c
    new = a[:300_000] + b"NEW" * 40 + a[300_000:] + c + b[:-5000] + \
        _noise(13, 5000)
    gh = _GitHub()
    for v, data in (("1.0.0", old), ("1.1.0", new)):
        path = out / (LINUX % v + ".AppImage")
        path.write_bytes(data)
        lst, _ = mdb.build_appimage(str(path), str(out))
        gh.files[os.path.basename(lst)] = _read(lst)
        gh.files[path.name] = data
    path.unlink()                         # the new one is only on GitHub
    name = LINUX % "1.1.0"
    return {"gh": gh, "old": old, "new": new, "dir": tmp_path,
            "current": str(out / (LINUX % "1.0.0" + ".AppImage")),
            "dest": str(tmp_path / (name + ".AppImage")),
            "installer": _offer(gh, name, ".AppImage", "appimage")}


def _offer(gh, name, ext, kind):
    dl, lst = gh.files[name + ext], gh.files[name + ".delta.json.gz"]
    base = "https://github.com/%s/releases/download/v1.1.0/" % REPO
    return {"name": name + ext, "url": base + name + ext, "size": len(dl),
            "sha256": _sha(dl), "kind": kind,
            "delta": {"name": name + ".delta.json.gz", "size": len(lst),
                      "url": base + name + ".delta.json.gz",
                      "sha256": _sha(lst)}}


def _linux_update(s, **kw):
    new, old, _n = udb.fetch_lists(s["installer"], "1.1.0", "1.0.0",
                                   udb.APPIMAGE, s["gh"], REPO)
    return udb.build_appimage(new, old, s["current"], s["installer"]["url"],
                              s["dest"], sha256=s["installer"]["sha256"],
                              opener=s["gh"], **kw)


def _nothing_left(s):
    assert not os.path.exists(s["dest"])
    assert not os.path.exists(s["dest"] + ".part")


def test_linux_makes_the_released_appimage_from_its_own(linux):
    seen = []
    took = _linux_update(linux, progress_cb=lambda d, t: seen.append((d, t)))
    assert _read(linux["dest"]) == linux["new"]
    assert took["fetched_bytes"] == linux["gh"].ranged < 150_000
    assert seen[-1] == (took["fetched_bytes"], took["fetched_bytes"])
    assert _read(linux["current"]) == linux["old"]        # untouched
    # GitHub's slow redirect is asked for once or so, not per range
    asked = [u for u, r in linux["gh"].requests if r]
    assert len(asked) == took["requests"]


def test_linux_a_dropped_connection_is_tried_again(linux):
    linux["gh"].fail = 2
    _linux_update(linux)
    assert _read(linux["dest"]) == linux["new"]


def test_linux_gives_up_cleanly(linux, monkeypatch):
    gh = linux["gh"]
    # the running version has no list
    own = gh.files.pop(LINUX % "1.0.0" + ".delta.json.gz")
    with pytest.raises(DeltaUnavailable, match="running version"):
        _linux_update(linux)
    gh.files[LINUX % "1.0.0" + ".delta.json.gz"] = own
    # a server that sends the whole file
    gh.ignore_ranges = True
    with pytest.raises(DeltaUnavailable, match="ignored the range"):
        _linux_update(linux)
    _nothing_left(linux)
    gh.ignore_ranges = False
    gh.fail = 1000
    with pytest.raises(DeltaUnavailable, match="could not be downloaded"):
        _linux_update(linux)
    _nothing_left(linux)
    gh.fail = 0
    # more changed than is worth it
    monkeypatch.setattr(udb, "MAX_SHARE", 0.001)
    with pytest.raises(DeltaUnavailable, match="too much"):
        _linux_update(linux)
    monkeypatch.undo()
    with pytest.raises(InterruptedError):
        _linux_update(linux, cancel_cb=lambda: True)
    _nothing_left(linux)
    # a full disk
    real = open

    def _full(path, mode="r", *a, **k):
        if str(path).endswith(".part") and mode == "wb":
            raise OSError(28, "No space left on device")
        return real(path, mode, *a, **k)
    monkeypatch.setattr(udb, "open", _full, raising=False)
    with pytest.raises(OSError):
        _linux_update(linux)
    _nothing_left(linux)


def test_linux_a_changed_running_copy_is_noticed(linux):
    with open(linux["current"], "r+b") as f:       # same size, other bytes
        f.seek(1_000_000)
        f.write(b"damage")
    with pytest.raises(DeltaUnavailable, match="not the released file"):
        _linux_update(linux)
    _nothing_left(linux)
    with open(linux["current"], "ab") as f:
        f.write(b"more")
    with pytest.raises(DeltaUnavailable, match="not the one that was"):
        _linux_update(linux)


def test_a_list_needs_its_published_checksum(linux):
    linux["installer"]["delta"]["sha256"] = None
    with pytest.raises(DeltaUnavailable, match="no file list"):
        _linux_update(linux)
    linux["installer"]["delta"]["sha256"] = "0" * 64
    with pytest.raises(DeltaUnavailable, match="integrity"):
        _linux_update(linux)


def test_a_list_for_another_appimage_is_refused(linux):
    linux["installer"]["sha256"] = "1" * 64
    with pytest.raises(DeltaUnavailable, match="another download"):
        _linux_update(linux)
    linux["installer"]["sha256"] = None
    with pytest.raises(DeltaUnavailable, match="another download"):
        _linux_update(linux)


# -------------------------------------------------------------------- Mac
def _links_work(tmp):
    try:
        os.symlink("a", str(tmp / "probe"))
        os.unlink(str(tmp / "probe"))
        return True
    except OSError:
        return False


def _tree(root, exe, files):
    for path, data in dict(files, **{
            "Contents/MacOS/The App": exe}).items():
        p = root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        os.chmod(p, 0o755 if "MacOS" in path else 0o644)
    (root / "Contents/Frameworks/empty").mkdir(parents=True, exist_ok=True)


@pytest.fixture
def mac(tmp_path):
    """v1.0.0 and v1.1.0 of an .app with their lists and packs."""
    links = _links_work(tmp_path)
    code, lib = _noise(20, 900_000), _noise(21, 3_000_000)
    same = {"Contents/Info.plist": b"<plist/>",
            "Contents/Resources/empty.txt": b"",
            "Contents/Frameworks/lib.dylib": lib}
    old, new = tmp_path / "The App.app", tmp_path / "fresh" / "The App.app"
    _tree(old, code, dict(same, **{
        "Contents/Resources/gone.txt": b"dropped",
        "Contents/Resources/small.py": b"x = 1\n"}))
    _tree(new, code[:400_000] + b"a new module" + code[400_000:],
          dict(same, **{"Contents/Resources/small.py": b"x = 2\n" * 50,
                        "Contents/Resources/twin.py": b"x = 2\n" * 50}))
    if links:
        for t in (old, new):
            os.symlink("../Frameworks/lib.dylib",
                       str(t / "Contents/Resources/lib.dylib"))
            os.symlink("../Frameworks", str(t / "Contents/Resources/All"))
    gh, out, prev = _GitHub(), str(tmp_path / "out"), None
    stats = []
    for v, app in (("1.0.0", old), ("1.1.0", new)):
        lst, pack, st = mdb.build_app(str(app), v, MAC % v, out, prev, REPO,
                                      reachable=lambda u: True)
        stats.append(st)
        for p in (lst, pack):
            gh.files[os.path.basename(p)] = _read(p)
        prev = udb.parse_list(_read(lst), v, udb.APP)
    name = MAC % "1.1.0"
    gh.files[name + ".dmg"] = b"d" * 3_500_000
    return {"gh": gh, "old": str(old), "new": str(new), "stats": stats,
            "links": links, "staged": str(tmp_path / ".The App.app.new"),
            "installer": _offer(gh, name, ".dmg", "macos-dmg")}


def _mac_update(s, **kw):
    new, old, _n = udb.fetch_lists(s["installer"], "1.1.0", "1.0.0", udb.APP,
                                   s["gh"], REPO)
    took = udb.build_app(new, old, s["old"], s["staged"], repo=REPO,
                         whole_size=s["installer"]["size"], opener=s["gh"],
                         **kw)
    assert mdb.compare_app(s["staged"], new) == []
    return took


def _same_app(s):
    assert mdb.read_tree(s["staged"]) == mdb.read_tree(s["new"])
    for path in mdb.read_tree(s["new"])[0]:
        assert _read(os.path.join(s["staged"], path)) == \
            _read(os.path.join(s["new"], path)), path


def test_mac_makes_the_released_app_from_the_installed_one(mac):
    took = _mac_update(mac)
    _same_app(mac)
    assert took["changed"] == ["Contents/MacOS/The App",
                               "Contents/Resources/small.py",
                               "Contents/Resources/twin.py"]
    assert took["fetched_bytes"] == mac["gh"].ranged < 40_000
    assert not os.path.exists(mac["staged"] + ".pieces")
    if mac["links"]:
        assert os.readlink(os.path.join(
            mac["staged"], "Contents", "Resources", "All")) == "../Frameworks"


def test_mac_a_release_packs_only_what_is_new(mac):
    first, second = mac["stats"]
    assert first["pack_bytes"] > 3_800_000 and second["pack_bytes"] < 40_000
    assert second["packs"] == 2


def test_mac_a_pack_that_is_gone_is_packed_again(mac, tmp_path):
    prev = udb.parse_list(mac["gh"].files[MAC % "1.0.0" + ".delta.json.gz"],
                          "1.0.0", udb.APP)
    said = []
    _l, _p, st = mdb.build_app(mac["new"], "1.1.0", MAC % "1.1.0",
                               str(tmp_path / "again"), prev, REPO,
                               reachable=lambda u: False, log=said.append)
    assert st["packs"] == 1 and st["pack_bytes"] > 3_800_000
    assert "is gone" in said[0]


def test_mac_without_its_own_list_fetches_changed_files_whole(mac):
    mac["gh"].files.pop(MAC % "1.0.0" + ".delta.json.gz")
    took = _mac_update(mac)
    _same_app(mac)
    assert 880_000 < took["fetched_bytes"] < 1_000_000


def test_mac_a_damaged_installed_file_is_mended(mac):
    lib = os.path.join(mac["old"], "Contents", "Frameworks", "lib.dylib")
    with open(lib, "r+b") as f:
        f.seek(1_500_000)
        f.write(b"damage")
    os.unlink(os.path.join(mac["old"], "Contents", "Info.plist"))
    took = _mac_update(mac)
    _same_app(mac)
    assert took["fetched_bytes"] < 400_000


def test_mac_gives_up_cleanly(mac):
    def _gone():
        assert not os.path.exists(mac["staged"])
        assert not os.path.exists(mac["staged"] + ".pieces")
    gh, pack = mac["gh"], MAC % "1.1.0" + ".delta.pack"
    good = gh.files[pack]
    os.makedirs(mac["staged"])                      # left by an earlier run
    gh.files[pack] = bytes(len(good))               # wrong bytes
    with pytest.raises(DeltaUnavailable, match="could not be downloaded"):
        _mac_update(mac)
    _gone()
    gh.files.pop(pack)
    with pytest.raises(DeltaUnavailable, match="404"):
        _mac_update(mac)
    _gone()
    gh.files[pack] = good
    with pytest.raises(InterruptedError):
        _mac_update(mac, cancel_cb=lambda: True)
    _gone()
    _mac_update(mac)                                # and then it works
    _same_app(mac)


def test_mac_refuses_to_list_a_signature_it_cannot_carry(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    mdb.refuse_outside_signatures("x", lambda p: ["com.apple.provenance"])
    with pytest.raises(ValueError, match="signature"):
        mdb.refuse_outside_signatures(
            "x", lambda p: ["com.apple.cs.CodeDirectory"])


# --------------------------------------------- lists that are not ours
def _edit(raw, **over):
    d = json.loads(gzip.decompress(raw))
    d.update(over)
    return gzip.compress(json.dumps(d).encode())


@pytest.mark.parametrize("over", [
    {"format": 1}, {"kind": "appimage"}, {"version": "9.9.9"},
    {"files": []}, {"ids": "x"}, {"lens": "AAAA"}, {"offs": ""},
    {"packs": [{"tag": "v1.0.0", "name": "../../evil.delta.pack"}]},
    {"packs": [{"tag": "main", "name": "a.delta.pack"}]},
    {"links": [["Contents/up", "../../outside"]]},
    {"links": [["Contents/abs", "/etc"]]},
    {"links": [["../out", "Contents"]]},
    {"links": [["Contents/MacOS", "Resources"]]},      # files under a link
    {"links": [["contents/info.PLIST", "MacOS"]]},     # twice, on a Mac
    {"dirs": [["../x", 0o755]]},
    {"dirs": [["Contents/new", 0o7777]]},
])
def test_a_mac_list_that_is_not_ours_is_refused(mac, over):
    raw = mac["gh"].files[MAC % "1.1.0" + ".delta.json.gz"]
    udb.parse_list(_edit(raw), "1.1.0", udb.APP)
    with pytest.raises(DeltaUnavailable):
        udb.parse_list(_edit(raw, **over), "1.1.0", udb.APP)


def test_a_mac_list_with_a_path_outside_the_app_is_refused(mac):
    raw = mac["gh"].files[MAC % "1.1.0" + ".delta.json.gz"]
    for bad in ("../x", "/etc/x", "a/../../x", "a//b", "", "a\\b"):
        files = json.loads(gzip.decompress(raw))["files"]
        files[0][0] = bad
        with pytest.raises(DeltaUnavailable):
            udb.parse_list(_edit(raw, files=files), "1.1.0", udb.APP)
    with pytest.raises(DeltaUnavailable, match="unreadable"):
        udb.parse_list(b"not gzip", "1.1.0", udb.APP)


# ----------------------------------------------------- the update offered
@pytest.mark.parametrize("plat,machine,name,ext", [
    ("darwin", "arm64", MAC % "1.1.0", ".dmg"),
    ("darwin", "x86_64", "Pinball_Asset_Decryptor_v1.1.0_macOS_Intel", ".dmg"),
    ("linux", "x86_64", LINUX % "1.1.0", ".AppImage"),
])
def test_the_file_list_comes_with_the_offer(plat, machine, name, ext):
    rows = [{"name": name + ext, "browser_download_url": "u"},
            {"name": name + ".delta.json.gz", "browser_download_url": "m",
             "size": 5, "digest": "sha256:" + "a" * 64}]
    pick = updater._pick_installer_asset(rows, plat, machine)
    assert pick["name"] == name + ext
    assert pick["delta"]["url"] == "m"
    assert updater._pick_installer_asset(rows[:1], plat, machine)[
        "delta"] is None


def test_a_signature_macos_refuses_is_reported(monkeypatch):
    def _run(bad):
        def run(cmd, **_k):
            assert cmd[:3] == ["codesign", "--verify", "--deep"]
            return subprocess.CompletedProcess(
                cmd, int(cmd[3] in bad), "", "x: a sealed resource is "
                "missing\nmore" if cmd[3] in bad else "")
        return run
    say = updater.macos_signature_error
    assert say("new", "old", _run([])) is None
    assert "sealed resource" in say("new", "old", _run(["new"]))
    # the running app is refused the same way: nothing to do with this one
    assert say("new", "old", _run(["new", "old"])) is None


class _Inline:
    """The App methods of the background update on a stub, no window."""
    for _n in ("_start_background_update", "_make_update_from_changes",
               "_background_update_downloading", "_background_update_ready",
               "_background_update_progress", "_background_update_installing",
               "_background_update_failed", "_update_download_dir",
               "_staging_for", "_stage_update"):
        locals()[_n] = getattr(app_mod.App, _n)

    def __init__(self):
        self.root = self.window = self
        self.log, self.done = [], threading.Event()
        self._settings = {}

    def after(self, _ms, fn, *args):
        fn(*args)

    def append_log(self, text, _level="info"):
        self.log.append(text)

    def show_update_banner(self, *_a, **_k):
        pass

    def _show_background_update(self, bg):
        if bg["stage"] == "ready":
            self.done.set()

    def update(self, installer):
        self._start_background_update("1.1.0", "page", installer)
        assert self.done.wait(60), self.log
        return self._bg_update


@pytest.fixture
def offline(monkeypatch):
    """The app's own route on the stand-in GitHub; whole downloads noted."""
    import pinball_decryptor
    monkeypatch.setattr(pinball_decryptor, "__version__", "1.0.0")
    whole = []

    def _go(gh):
        monkeypatch.setattr(udb.net, "urlopen", gh)
        monkeypatch.setattr(udb.own_list_asset, "__defaults__", (REPO,))

        def _download(url, dest, **_k):
            whole.append(url)
            with open(dest, "wb") as f:
                f.write(gh.files[url.rsplit("/", 1)[-1]])
        monkeypatch.setattr(app_mod, "download_installer", _download)
        return whole
    return _go


def test_linux_background_update_never_downloads_it_whole(
        linux, offline, monkeypatch):
    whole = offline(linux["gh"])
    monkeypatch.setenv("APPIMAGE", linux["current"])
    app = _Inline()
    bg = app.update(linux["installer"])
    assert whole == [] and bg["staged"] is None
    # beside the running one, under its own name, as a download would be
    assert bg["path"] == os.path.join(os.path.dirname(linux["current"]),
                                      linux["installer"]["name"])
    assert _read(bg["path"]) == linux["new"]
    assert re.search(r"Update v1\.1\.0 is downloaded \(\d+\.\d MB fetched "
                     r"instead of 3 MB, ready in \d+ s\)", app.log[-1])


@pytest.mark.parametrize("why", ["no list", "bad list", "not an AppImage",
                                 "own list gone"])
def test_linux_background_update_falls_back_to_the_whole_download(
        linux, offline, monkeypatch, tmp_path, why):
    whole = offline(linux["gh"])
    monkeypatch.setenv("APPIMAGE", linux["current"])
    if why == "no list":
        linux["installer"]["delta"] = None
    elif why == "bad list":
        linux["gh"].files[linux["installer"]["delta"]["name"]] = b"junk"
    elif why == "own list gone":
        linux["gh"].files.pop(LINUX % "1.0.0" + ".delta.json.gz")
    else:
        monkeypatch.delenv("APPIMAGE")
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("USERPROFILE", str(tmp_path))
    app = _Inline()
    bg = app.update(linux["installer"])
    assert whole == [linux["installer"]["url"]]
    assert _read(bg["path"]) == linux["new"]
    said = [t for t in app.log if "can't be made from the changed" in t]
    assert len(said) == (0 if why == "no list" else 1)
    assert all("downloading the whole app instead" in t for t in said)


def _on_a_mac(monkeypatch, mac, tmp_path, signature=None):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(updater, "macos_app_bundle",
                        lambda start=None: mac["old"])
    monkeypatch.setattr(updater, "macos_signature_error",
                        lambda staged, bundle: signature)
    monkeypatch.setattr(app_mod, "stage_update_macos",
                        lambda path: (True, "from the disk image"))
    monkeypatch.setattr(_Inline, "_update_download_dir",
                        lambda self, installer: str(tmp_path))
    monkeypatch.setattr(udb.build_app, "__kwdefaults__", dict(
        udb.build_app.__kwdefaults__, repo=REPO))


def test_mac_background_update_never_downloads_the_disk_image(
        mac, offline, monkeypatch, tmp_path):
    whole = offline(mac["gh"])
    _on_a_mac(monkeypatch, mac, tmp_path)
    app = _Inline()
    bg = app.update(mac["installer"])
    assert whole == [] and bg["staged"] == mac["staged"]
    _same_app(mac)
    assert "Update v1.1.0 is installed (" in app.log[-1]


def test_mac_background_update_falls_back_to_the_disk_image(
        mac, offline, monkeypatch, tmp_path):
    whole = offline(mac["gh"])
    _on_a_mac(monkeypatch, mac, tmp_path, signature="a sealed resource")
    app = _Inline()
    bg = app.update(mac["installer"])
    assert whole == [mac["installer"]["url"]]
    assert bg["staged"] == "from the disk image"
    assert not os.path.exists(mac["staged"])
    assert any("its signature is not valid: a sealed resource" in t
               for t in app.log)


# ----------------------------------------------------------- the release
def _workflow(name):
    yaml = pytest.importorskip("yaml")
    with open(os.path.join(ROOT, ".github", "workflows", name),
              encoding="utf-8") as f:
        return yaml.safe_load(f)["jobs"]


@pytest.mark.parametrize("wf,build,check,platform", [
    ("release.yml", "build-macos", "check-delta-macos",
     "macOS_AppleSilicon"),
    ("release.yml", "build-linux", "check-delta-linux", "Linux_x86_64"),
    ("release-intel-mac.yml", "build-macos-intel", "check-delta-macos-intel",
     "macOS_Intel"),
])
def test_the_release_attaches_and_checks_the_lists(wf, build, check,
                                                   platform):
    jobs = _workflow(wf)
    steps = jobs[build]["steps"]
    names = [s.get("name") for s in steps]
    d = names.index("Build and attach delta-update assets")
    assert d < names.index("Attach to release")     # the list is there first
    assert steps[d]["continue-on-error"] is True
    assert steps[d]["run"].endswith(platform)
    assert steps[d]["timeout-minutes"] + 10 < jobs[build]["timeout-minutes"]
    assert jobs[check]["needs"] == build
    assert jobs[check]["runs-on"] == jobs[build]["runs-on"]
    assert jobs[check]["steps"][-1]["run"].strip().endswith(platform)


def _linux_tools():
    return (sys.platform.startswith("linux") and shutil.which("gcc")
            and shutil.which("objdump") and shutil.which("readelf"))


@pytest.mark.skipif(not _linux_tools(), reason="needs Linux build tools")
def test_the_glibc_check_reads_only_this_processors_libraries(tmp_path):
    """Pedretti's ARM libm stopped every Linux release from v2.113.0 on."""
    app, check = tmp_path / "bin", os.path.join(ROOT, "installer",
                                                "check_glibc.sh")
    arm = app / "_internal" / "sys"
    arm.mkdir(parents=True)
    src = tmp_path / "a.c"
    src.write_text("#include <stdio.h>\nint main(){puts(\"x\");return 0;}")
    subprocess.run(["gcc", str(src), "-o", str(app / "pinball-decryptor")],
                   check=True)
    for n in os.listdir(os.path.join(ROOT, "tools", "pedretti_emu",
                                     "prebuilt", "sys")):
        if ".so" in n:
            shutil.copy(os.path.join(ROOT, "tools", "pedretti_emu",
                                     "prebuilt", "sys", n), str(arm))

    def _run(newest):
        return subprocess.run(["bash", check, str(app)], text=True,
                              capture_output=True,
                              env=dict(os.environ, GLIBC_MAX=newest))
    r = _run("2.38")                 # the ARM libm needs 2.39
    assert r.returncode == 0, r.stdout + r.stderr
    r = _run("2.1")                  # ...and our own is still held to it
    assert r.returncode == 1 and "pinball-decryptor" in r.stdout
