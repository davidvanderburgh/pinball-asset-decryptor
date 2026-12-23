"""PAD-2287: the Mod library - the list, what the app refuses, and an install from the page."""

import hashlib
import importlib.util
import io
import json
import os
import time
import zipfile

import pytest

from pinball_decryptor.core import config, mod_library as ML, modpack
from tests.webui_harness import web_app

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = "https://raw.githubusercontent.com/%s/main/modlibrary/" % config.GITHUB_REPO
MAKERS = ("stern", "jjp", "spooky", "pb", "cgc", "dp", "bof", "ap", "pedretti")


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SETTINGS_FILE", str(tmp_path / "conf" / "settings.json"))
    monkeypatch.setattr(config, "LIBRARY_URL", BASE + "index.json")
    return tmp_path


def _entry(**kw):
    e = {"id": "a-pack", "name": "A pack", "author": "Someone", "maker": "stern", "games": "Jaws Pro",
         "about": "Changes a thing.", "version": "1",
         "pack": {"url": "packs/a-pack-1.zip", "size": 10, "sha256": "a" * 64}}
    e.update(kw)
    return e


def _index(*packs, fmt=1):
    return {"format": fmt, "packs": list(packs)}


def _zip(path, members=None, manifest=True, **man):
    with zipfile.ZipFile(path, "w") as z:
        for name, data in (members or {}).items():
            z.writestr(name, data)
        if manifest:
            z.writestr(modpack.MANIFEST_NAME, json.dumps(dict({"format": 2, "files": []}, **man)))
    return str(path)


def _listed(path, **kw):
    data = open(path, "rb").read()
    return _entry(pack={"url": "packs/a-pack-1.zip", "size": len(data),
                        "sha256": hashlib.sha256(data).hexdigest()}, **kw)


class _Resp(io.BytesIO):
    status = 200

    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}

    def getcode(self):
        return 200


def _web(files):
    def opener(req, timeout=None, **kw):
        url = req if isinstance(req, str) else req.full_url
        if url not in files:
            raise OSError("no route to " + url)
        return _Resp(files[url])
    return opener


# ---- the list ---------------------------------------------------------------------------------
def test_a_bad_entry_is_left_out_and_the_rest_kept(lib):
    good, bad = ML.parse_index(_index(
        _entry(), "nonsense", _entry(id="../up"), _entry(id="no-name", name=""), _entry(),
        _entry(id="huge", pack={"url": "p.zip", "size": ML.MAX_PACK + 1, "sha256": "a" * 64}),
        _entry(id="no-sha", pack={"url": "p.zip", "size": 5}),
        _entry(id="not-zip", pack={"url": "p.exe", "size": 5, "sha256": "a" * 64}),
        _entry(id="fine")))
    assert [e["id"] for e in good] == ["a-pack", "fine"]
    assert len(bad) == 7


@pytest.mark.parametrize("data", [None, [], {}, {"format": 1}, {"format": 2, "packs": []}])
def test_a_list_that_cannot_be_read_says_so(lib, data):
    with pytest.raises(ML.LibraryError):
        ML.parse_index(data)


@pytest.mark.parametrize("ref,ok", [
    ("packs/a.zip", True),
    ("https://github.com/%s/releases/download/mod-library/a.zip" % config.GITHUB_REPO, True),
    ("https://example.com/a.zip", False), ("//example.com/a.zip", False), ("file:///c:/a.zip", False),
    ("https://raw.githubusercontent.com/someone/else/main/a.zip", False), ("../../../../x/y/a.zip", False),
    ("packs/%2e%2e/%2e%2e/a.zip", False), ("packs/a.zip?x=1", False), ("", False), (None, False)])
def test_files_come_only_from_this_repository(lib, ref, ok):
    assert bool(ML.file_url(ref)) is ok


def test_the_last_good_list_is_kept_when_the_library_is_out_of_reach(lib):
    url = BASE + "index.json"
    assert ML.due()
    assert [e["id"] for e in ML.fetch(_web({url: json.dumps(_index(_entry())).encode()}), now=1000)] == ["a-pack"]
    assert not ML.due(now=1000 + 60) and ML.due(now=1000 + ML.INTERVAL + 1)
    for files in ({}, {url: b"<html>"}, {url: json.dumps(_index(fmt=9)).encode()},
                  {url: b" " * (ML.MAX_INDEX + 1)}):
        with pytest.raises(ML.LibraryError):
            ML.fetch(_web(files), now=9000)
        entries, read = ML.cached()
        assert [e["id"] for e in entries] == ["a-pack"] and read == 1000
    assert not ML.due(now=9000 + 60) and ML.due(now=9000 + ML.RETRY + 1)


def test_a_list_kept_from_another_address_is_not_used(lib, monkeypatch):
    ML.fetch(_web({BASE + "index.json": json.dumps(_index(_entry())).encode()}))
    monkeypatch.setattr(config, "LIBRARY_URL", "http://127.0.0.1:9/index.json")
    assert ML.cached() == ([], 0) and ML.due()


def test_a_test_server_never_reads_the_real_list(monkeypatch):
    monkeypatch.setattr(config, "LIBRARY_URL", BASE + "index.json")
    monkeypatch.delenv("PAD_LIBRARY_URL", raising=False)
    monkeypatch.setenv("PAD_UI_NO_UPDATE_CHECK", "1")
    assert not ML.allowed()
    monkeypatch.delenv("PAD_UI_NO_UPDATE_CHECK")
    assert ML.allowed()
    monkeypatch.setattr(config, "LIBRARY_URL", "")
    assert not ML.allowed()


def test_a_picture_is_kept_only_when_it_is_the_one_listed(lib):
    data = b"\xff\xd8 a picture"
    e = ML.clean_entry(_entry(preview={"url": "previews/a.jpg", "size": len(data),
                                       "sha256": hashlib.sha256(data).hexdigest()}))
    url = BASE + "previews/a.jpg"
    assert ML.preview(e, _web({url: b"\xff\xd8 b picture"})) == ""
    path = ML.preview(e, _web({url: data}))
    assert open(path, "rb").read() == data
    assert ML.preview(e, network=False) == path


# ---- what fits ----------------------------------------------------------------------------------
@pytest.mark.parametrize("maker", MAKERS)
def test_a_pack_fits_its_own_maker_and_game(lib, maker):
    e = ML.clean_entry(_entry(maker=maker, match=["Jaws_Pro"]))
    assert ML.fits(e, maker, "", r"D:\cards\jaws_pro-1_10.raw") == ""
    assert ML.fits(e, maker, "", "godzilla_pro-1_0.raw") == "Made for Jaws Pro."
    assert ML.fits(e, maker, "", "") == ""                      # says nothing: the import asks
    assert ML.fits(e, "another", "", "jaws_pro.raw")


def test_a_pack_fits_its_era_and_what_this_pad_knows(lib):
    e = ML.clean_entry(_entry(eras=["spike2"]))
    assert ML.fits(e, "stern", "spike2") == "" and ML.fits(e, "stern", "spike3")
    assert ML.fits(ML.clean_entry(_entry(needs=["holograms"])), "stern") == "Needs a newer version of PAD."


# ---- what a pack may hold -----------------------------------------------------------------------
@pytest.mark.parametrize("members,man,word", [
    ({"a.so": b"x"}, {}, "program"), ({"a.png": b"\x7fELF\x01"}, {}, "program"),
    ({"a.png": b"MZ\x90"}, {}, "program"), ({"a.txt": b"#!/bin/sh"}, {}, "program"),
    ({"../a.png": b"x"}, {}, "plain file name"), ({"C:/a.png": b"x"}, {}, "plain file name"),
    ({"/a.png": b"x"}, {}, "plain file name"),
    ({modpack.CARD_DIR + "/a.png": b"x"}, {}, "card itself"),
    ({modpack.MODES_DIR + "/a.json": b"x"}, {}, "whole game"),
    ({}, {"card_files": [{"path": "/x"}]}, "card itself")])
def test_a_pack_that_breaks_the_rules_is_refused(tmp_path, members, man, word):
    got = ML.check_pack(_zip(tmp_path / "p.zip", members, **man))
    assert got and any(word in g for g in got), got


def test_a_clean_pack_passes_and_other_files_do_not(tmp_path, monkeypatch):
    assert ML.check_pack(_zip(tmp_path / "p.zip", {"images/a.png": b"\x89PNG"})) == []
    assert ML.check_pack(_zip(tmp_path / "q.zip", {"images/a.png": b"x"}, manifest=False))
    (tmp_path / "r.zip").write_bytes(b"not a zip")
    assert ML.check_pack(str(tmp_path / "r.zip")) == ["It is not a zip file."]
    monkeypatch.setattr(ML, "MAX_UNPACKED", 10)
    assert "unpacks" in ML.check_pack(_zip(tmp_path / "s.zip", {"a.png": b"x" * 99}))[0]


def test_a_download_is_the_listed_pack_or_nothing(lib, tmp_path):
    src = _zip(tmp_path / "p.zip", {"images/a.png": b"\x89PNG"})
    data = open(src, "rb").read()
    e = ML.clean_entry(_listed(src))
    seen = []
    path = ML.download(e, lambda d, t: seen.append((d, t)), opener=_web({e["pack"]["url"]: data}))
    assert open(path, "rb").read() == data and seen[-1] == (len(data), len(data))
    assert ML.download(e, opener=_web({})) == path               # here already: not read again
    os.remove(path)
    for other in (data[:-1] + b"?", data + b"more", data[:20]):
        with pytest.raises(ML.LibraryError):
            ML.download(e, opener=_web({e["pack"]["url"]: other}))
        assert not os.path.exists(path)
    with pytest.raises(InterruptedError):
        ML.download(e, cancel_cb=lambda: True, opener=_web({e["pack"]["url"]: data}))


def test_a_listed_pack_is_still_checked_here(lib, tmp_path):
    src = _zip(tmp_path / "p.zip", {"run.exe": b"MZ"})
    e = ML.clean_entry(_listed(src))
    with pytest.raises(ML.LibraryError, match="breaks the library's rules"):
        ML.download(e, opener=_web({e["pack"]["url"]: open(src, "rb").read()}))
    assert os.listdir(os.path.join(ML.cache_dir(), "packs")) == []


# ---- what the repository ships --------------------------------------------------------------------
def _script():
    spec = importlib.util.spec_from_file_location("pad_mod_library_script",
                                                  os.path.join(REPO, "scripts", "mod_library.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_shipped_library_is_in_order(monkeypatch):
    monkeypatch.setattr(config, "LIBRARY_URL", BASE + "index.json")
    assert _script().check() == []


def test_adding_a_pack_leaves_out_where_it_came_from(lib, tmp_path):
    from PIL import Image
    s, folder = _script(), tmp_path / "library"
    folder.mkdir()
    s.write_index(_index(), str(folder))
    Image.new("RGB", (1366, 768), "red").save(tmp_path / "shot.png")
    src = _zip(tmp_path / "p.zip", {"images/a.png": b"\x89PNG"}, source_name="my card.raw", lineage={"id": "x"})
    for version in ("1", "2"):
        s.add(s.parser().parse_args(["add", src, "--id", "a-pack", "--name", "A pack", "--author", "Me",
                                     "--maker", "jjp", "--games", "Wonka", "--about", "Words.",
                                     "--version", version, "--preview", str(tmp_path / "shot.png")]), str(folder))
    assert s.check(str(folder)) == []
    assert os.listdir(folder / "packs") == ["a-pack-2.zip"]
    man = json.loads(zipfile.ZipFile(folder / "packs" / "a-pack-2.zip").read(modpack.MANIFEST_NAME))
    assert "source_name" not in man and "lineage" not in man


# ---- the page -------------------------------------------------------------------------------------
def _until(w, fn, what, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        w.drain()
        got = fn()
        if got:
            return got
        time.sleep(.03)
    raise AssertionError(what)


@pytest.mark.parametrize("mfr,era", [("stern", "spike2"), ("jjp", None)])
def test_the_page_lists_and_installs(tmp_path, monkeypatch, mfr, era):
    src = _zip(tmp_path / "p.zip", {"images/a.png": b"\x89PNG"})
    monkeypatch.setenv("PAD_LIBRARY_URL", BASE + "index.json")
    monkeypatch.setattr(config, "LIBRARY_URL", BASE + "index.json")
    files = {BASE + "index.json": json.dumps(_index(
        _listed(src, id="other", maker=mfr, match=["other_game"]), _listed(src, maker=mfr, match=["my_game"]),
        _entry(id="elsewhere", maker="nobody"))).encode(),
        BASE + "packs/a-pack-1.zip": open(src, "rb").read()}
    from pinball_decryptor.core import net
    monkeypatch.setattr(net, "urlopen", _web(files))
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / ".extract_source.json").write_text(json.dumps({"input_name": "my_game-1.raw"}))
    with web_app(tmp_path, mfr=mfr, **({"era": era} if era else {})) as w:
        w.run(lambda: w.window.write_assets_var.set(str(proj)))
        w.call("modpack.library_refresh")
        packs = _until(w, lambda: w.state("modpack")["library"]["packs"], "no packs listed")
        assert [(p["id"], bool(p["why"])) for p in packs] == [("a-pack", False), ("other", True)]
        got = []
        w.run(lambda: w.window.cb.__setitem__("on_import_file", got.append))
        w.call("modpack.library_install", "a-pack")
        path = _until(w, lambda: got and got[0], "nothing reached the import")
        assert open(path, "rb").read() == files[BASE + "packs/a-pack-1.zip"]
        assert w.state("modpack")["library_job"] is None
