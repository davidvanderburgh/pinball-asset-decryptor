"""PAD-2446: Get on My machines for every maker that puts a file on its page, and Stern's Spike 1 machines.

The links are as the makers' pages spell them; a local server stands in for the makers, so nothing here goes online."""

import os
import subprocess
import time

import pytest

from pinball_decryptor.core import big_download, code_watch, maker_downloads as md, seven_zip
from pinball_decryptor.plugins.bof import machine_info as bof
from pinball_decryptor.plugins.cgc import machine_info as cgc
from pinball_decryptor.plugins.dp import machine_info as dp
from pinball_decryptor.core.registry import get_manufacturer, load_plugins
from pinball_decryptor.plugins.ap import machine_info as ap
from pinball_decryptor.plugins.jjp import machine_info as jjp
from pinball_decryptor.plugins.spooky import machine_info as spooky
from pinball_decryptor.plugins.stern import machine_info as stern_info
from pinball_decryptor.webui import shellx_get, shellx_machines
from tests.test_machines_jjp_bof import make_fun, make_iso, print_cache  # noqa: F401
from tests.test_pad2443_stern_downloads import Stern, _zip

S3 = "https://spookypinball.s3.us-east-2.amazonaws.com/"
FUN = "GDHarvest_not_harvest_20261117.x86_64"

PAGES = {
    "ap": (ap.parse_code_files, """
        <a href="https://american-pinball-software.b-cdn.net/tank-gamecode_26.07.27B.pkg">x</a>
        <a href="https://american-pinball-software.b-cdn.net/tank-gamecode_25.01.02.pkg">old</a>""",
           "galactic_tank_force", (26, 7, 27, 2),
           ["https://american-pinball-software.b-cdn.net/tank-gamecode_26.07.27B.pkg"]),
    "bof": (bof.parse_code_files, """
        <a href="https://www.dropbox.com/scl/fi/9q/BOF_DUNE_20261117.zip?rlkey=z&#038;st=1&#038;dl=0">DOWNLOAD</a>""",
            "dune", (2026, 11, 17), ["https://www.dropbox.com/scl/fi/9q/BOF_DUNE_20261117.zip?rlkey=z&st=1&dl=1"]),
    "dp": (dp.parse_code_files, """
        <a href="https://dutchpinball.com/tbl/software/1.15/QJ/TBL-v1.15.zip">1.15</a>""",
           "tbl", (1, 15), ["https://dutchpinball.com/tbl/software/1.15/QJ/TBL-v1.15.zip"]),
    "jjp": (jjp.parse_code_files, """
        <a href="https://downloadseu.jerseyjackpinball.com/sonic/Sonic-v00.951.iso">EU</a>
        <a href="https://marketing.jerseyjackpinball.com/sonic/Sonic-v00.951.iso">US</a>
        <a href="https://marketing.jerseyjackpinball.com/sonic/Sonic-v00.926.iso">old</a>""",
            "sonic", (0, 951000, 3), ["https://marketing.jerseyjackpinball.com/sonic/Sonic-v00.951.iso",
                                "https://downloadseu.jerseyjackpinball.com/sonic/Sonic-v00.951.iso"]),
    "spooky": (spooky.parse_code_files, """<h2>Evil Dead</h2>
        <a href="%sevil_dead/software/2026.10.30/2026.10.30.ed">update</a>
        <a href="%sevil_dead/software/2026.07.15/2026.07.15.ed">old</a>""" % (S3, S3),
               "evil_dead", (2026, 10, 30), [S3 + "evil_dead/software/2026.10.30/2026.10.30.ed"]),
}


@pytest.fixture(scope="module", autouse=True)
def _plugins():
    load_plugins()


@pytest.fixture
def site(monkeypatch):
    s = Stern()
    monkeypatch.setenv(code_watch.ENV_URL, s.base + "/code")
    monkeypatch.setattr(big_download, "WAITS", (0,))
    monkeypatch.setattr(big_download, "SPARE", 0)
    yield s
    s.srv.shutdown()
    s.srv.server_close()


# ------------------------------------------------------------------ the pages
@pytest.mark.parametrize("mfr", sorted(PAGES))
def test_a_page_gives_the_newest_build_and_where_it_is(mfr):
    parse, page, key, version, urls = PAGES[mfr]
    found = parse(page)
    assert (tuple(found[key][0]), found[key][1]) == (version, urls)
    assert all(md.allowed(mfr, u) for u in urls)
    assert parse("") == {} and parse("<html>nothing here</html>") == {}


def test_cgc_takes_the_button_after_the_games_name():
    title = cgc.titles()["mm_remake"]
    page = ('<p><a href="https://www.chicago-gaming.com/tool.exe">the installer program</a></p>'
            '<p>%s v3.0.0</p><a href="https://www.chicago-gaming.com/coinop/medieval-madness/update/latest">Download</a>'
            % title)
    found = cgc.parse_code_files(page)
    assert found["mm_remake"] == ((3, 0, 0),
                                  ["https://www.chicago-gaming.com/coinop/medieval-madness/update/latest"])


@pytest.mark.parametrize("url", [
    "http://dutchpinball.com/a.zip", "https://evil.example/a.zip", "https://dutchpinball.com.evil.example/a.zip",
    "https://me@dutchpinball.com/a.zip", "https://dutchpinball.com:8443/a.zip", "file:///c:/a.zip", "",
    "http://127.0.0.1:9/a.zip"])
def test_only_the_makers_own_servers(url):
    assert not md.allowed("dp", url)


def test_any_dropbox_download_server_but_no_lookalike():
    assert md.allowed("bof", "https://uc12.dl.dropboxusercontent.com/x")
    assert not md.allowed("bof", "https://dl.dropboxusercontent.com.evil.example/x")


def test_who_has_nothing_to_get():
    assert "PAD can't download it" in md.why_not("dp", "aaiw") and not shellx_get.can_get("dp", "aaiw")
    assert shellx_get.can_get("dp", "tbl") and not shellx_get.can_get("dp", "")
    for mfr in ("pb", "pedretti", "williams"):
        assert not md.offered(mfr) and md.why_not(mfr, "x") and not shellx_get.can_get(mfr, "x")


@pytest.mark.parametrize("name,ok", [
    ("TBL-v1.15.zip", True), ("..", False), ("a", False), ("con?.zip", False), ("a.", False), ("../x.zip", False),
    ("x y (2).iso", True)])
def test_plain_names(name, ok):
    assert md.plain(name) is ok


def test_every_build_in_a_folder_of_its_own(tmp_path):
    assert md.place("Dune 2026.11.17", str(tmp_path)) == str(tmp_path / "Dune 2026.11.17")
    assert md.place("a/../b: c", str(tmp_path)) == str(tmp_path / "a..b c")
    own = str(tmp_path / "Dune 2026.11.17")
    assert md.place("Dune 2026.11.17", own) == own


# ------------------------------------------------------------------ the file
def _house(site, tmp_path, member="winchester.fun", extra=(), first=FUN):
    fun = make_fun(tmp_path / "src.fun", first=first)
    data = open(fun, "rb").read()
    site.files["/f/BOF_WMH_20261117.zip"] = _zip([(member, data)] + list(extra))
    site.files["/code"] = ('<a href="%s/f/BOF_WMH_20261117.zip">x</a>' % site.base).encode()
    return data


def test_bof_zip_is_unpacked_and_read(site, tmp_path, print_cache):  # noqa: F811
    data = _house(site, tmp_path)
    offer = md.look("bof", "winchester")
    assert offer["version"] == (2026, 11, 17)
    said = []
    got = md.get(offer, "Dune", "2026.11.17", str(tmp_path / "d"), progress=lambda *a: said.append(a[0]))
    assert got == str(tmp_path / "d" / "Dune 2026.11.17" / "winchester.fun")
    assert open(got, "rb").read() == data and os.listdir(os.path.dirname(got)) == ["winchester.fun"]
    assert "download" in said
    # here already: nothing comes down again
    n = len([a for a in site.asked if a[0] == "GET" and not a[2] and a[1].startswith("/f/")])
    assert md.get(md.look("bof", "winchester"), "Dune", "2026.11.17", str(tmp_path / "d")) == got
    assert len([a for a in site.asked if a[0] == "GET" and not a[2] and a[1].startswith("/f/")]) == n
    # the owner's own build under that name stays, the maker's gets a number
    open(got, "wb").write(b"mine")
    two = md.get(md.look("bof", "winchester"), "Dune", "2026.11.17", str(tmp_path / "d"))
    assert two.endswith(os.path.join("copy 2", "winchester.fun")) and open(got, "rb").read() == b"mine"


def test_two_files_in_the_download_are_refused(site, tmp_path):
    _house(site, tmp_path, extra=[("other.fun", b"x")])
    with pytest.raises(big_download.WrongFile, match="does not hold one .fun file"):
        md.get(md.look("bof", "winchester"), "Dune", "1", str(tmp_path / "d"))
    assert not [f for _r, _d, fs in os.walk(tmp_path / "d") for f in fs]


def test_a_path_inside_the_archive_stays_in_the_folder(site, tmp_path, print_cache):  # noqa: F811
    _house(site, tmp_path, member="../../out/winchester.fun")
    got = md.get(md.look("bof", "winchester"), "Dune", "1", str(tmp_path / "d"))
    assert os.path.dirname(got) == str(tmp_path / "d" / "Dune 1") and not (tmp_path / "out").exists()


def test_jjp_iso_and_another_games_file(site, tmp_path, print_cache):  # noqa: F811
    iso = open(make_iso(tmp_path / "s.iso", "Sonic-v00.951"), "rb").read()
    site.files["/f/Sonic-v00.951.iso"] = iso
    site.files["/code"] = ('<a href="%s/f/Sonic-v00.951.iso">x</a>' % site.base).encode()
    got = md.get(md.look("jjp", "sonic"), "Sonic", "0.951", str(tmp_path / "d"))
    assert os.path.basename(got) == "Sonic-v00.951.iso" and open(got, "rb").read() == iso
    os.remove(got)
    site.files["/f/Sonic-v00.951.iso"] = open(make_iso(tmp_path / "g.iso", "gnr-v03.03"), "rb").read()
    with pytest.raises(big_download.WrongFile, match="another game"):
        md.get(md.look("jjp", "sonic"), "Sonic", "0.951", str(tmp_path / "d"))
    assert not os.listdir(tmp_path / "d" / "Sonic 0.951")


def test_the_second_server_when_the_first_is_down(site, tmp_path, print_cache):  # noqa: F811
    site.files["/two/Sonic-v00.951.iso"] = open(make_iso(tmp_path / "s.iso", "Sonic-v00.951"), "rb").read()
    site.files["/code"] = ('<a href="%s/one/Sonic-v00.951.iso">x</a><a href="%s/two/Sonic-v00.951.iso">y</a>'
                           % (site.base, site.base)).encode()
    assert os.path.isfile(md.get(md.look("jjp", "sonic"), "Sonic", "0.951", str(tmp_path / "d")))


def test_a_redirect_off_the_makers_servers_is_refused():
    class R:
        headers = {"Content-Length": "5"}
        status = 200

        url = "https://evil.example/x.iso"

        def close(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass
    with pytest.raises(big_download.NotAllowed):
        big_download.ask("https://dutchpinball.com/x.zip", allow=lambda u: md.allowed("dp", u),
                         opener=lambda *a, **k: R())


def _seven(tmp_path, files):
    d = tmp_path / "7src"
    d.mkdir()
    for n, b in files:
        (d / n).write_bytes(b)
    out = str(tmp_path / "x.7z")
    z, t = seven_zip.find_7z(), seven_zip.find_tar()
    cmd = [z, "a", out, "."] if z else [t, "--format=7zip", "-cf", out] + [n for n, _b in files] if t else None
    if cmd is None or subprocess.run(cmd, cwd=d, capture_output=True).returncode:
        pytest.skip("nothing here makes a .7z")
    return open(out, "rb").read()


def test_cgc_7z_is_unpacked_under_the_builds_name(site, tmp_path, monkeypatch):
    img = os.urandom(300000)
    site.files["/f/latest"] = _seven(tmp_path, [("Installer.img", img)])
    monkeypatch.setattr(md, "check", lambda *a: None)
    offer = {"mfr": "cgc", "key": "mm_remake", "version": (3, 0, 0), "urls": [site.base + "/f/latest"]}
    got = md.get(offer, "Medieval Madness", "3.0.0", str(tmp_path / "d"))
    assert os.path.basename(got) == "Medieval Madness v3.0.0.img" and open(got, "rb").read() == img
    assert os.listdir(os.path.dirname(got)) == [os.path.basename(got)]


def test_no_7zip_keeps_the_download(site, tmp_path, monkeypatch):
    raw = _seven(tmp_path, [("Installer.img", os.urandom(200000))])
    site.files["/f/latest"] = raw
    monkeypatch.setattr(md, "check", lambda *a: None)
    offer = {"mfr": "cgc", "key": "mm_remake", "version": (3, 0, 0), "urls": [site.base + "/f/latest"]}
    with monkeypatch.context() as m:
        m.setattr(seven_zip, "_tools", lambda: iter(()))
        with pytest.raises(big_download.WrongFile, match="Install 7-Zip"):
            md.get(offer, "MM", "3", str(tmp_path / "d"))
    kept = tmp_path / "d" / "MM 3" / md.KEPT
    assert kept.read_bytes() == raw
    del site.asked[:]
    assert os.path.isfile(md.get(offer, "MM", "3", str(tmp_path / "d"))) and not kept.exists()
    assert not [a for a in site.asked if a[0] == "GET" and not a[2]]       # used, not downloaded again


# ------------------------------------------------------------------ Spike 1
def test_spike1_names():
    k = stern_info.watch_key
    # an image's name and an update's name for one game are one key
    assert k("got_pro") == k("got") and k("ghostbusters") == k("ghostbusters_pro")


# ------------------------------------------------------------------ onto the machine
def test_what_each_makers_file_goes_on(tmp_path, print_cache):  # noqa: F811
    assert shellx_get.puts_on(get_manufacturer("cgc"), "x.img") == (["flash"], "")
    assert shellx_get.puts_on(get_manufacturer("jjp"), "x.iso") == (["flash"], "")
    fun = make_fun(tmp_path / "winchester.fun", first=FUN)
    assert shellx_get.puts_on(get_manufacturer("bof"), fun) == (["usb"], "")


# ------------------------------------------------------------------ the page
def _until(w, pred, timeout=15.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


def test_get_on_a_bof_row_and_onto_a_stick(site, tmp_path, monkeypatch, print_cache):  # noqa: F811
    from tests.webui_harness import web_app
    data = _house(site, tmp_path)
    (tmp_path / "old").mkdir()
    old = make_fun(tmp_path / "old" / "winchester.fun", first="GDHarvest_not_harvest_20260513.x86_64")
    (tmp_path / "down").mkdir()
    with web_app(tmp_path) as w:
        def rows():
            return w.state("shellx")["machines"]["rows"]

        def get():
            return w.state("shellx").get("maker_get") or {}
        mid = w.call("shellx.machines_add", old, "Dune")
        assert mid and w.call("shellx.machines_check_now")
        assert _until(w, lambda: rows() and rows()[0].get("newer")), rows()
        assert rows()[0]["can_get"] is True and not rows()[0].get("spike1")
        w.answers.append(str(tmp_path / "down"))
        assert w.call("shellx.machines_get", mid, "card")
        assert _until(w, lambda: get().get("step") in ("done", "failed")), get()
        g = get()
        assert g["step"] == "done" and g["can"] == ["usb"], g
        assert open(g["path"], "rb").read() == data
        # Copy to USB stick: BoF's Write tab, on the downloaded file
        assert w.call("shellx.machines_get_usb")
        assert _until(w, lambda: (w.state("write") or {}).get("usb_dlg")), w.state("write").get("status")
        dlg = w.state("write")["usb_dlg"]
        assert dlg["file"] == g["path"] and "downloaded" in dlg["built"] and dlg["place"]


def test_the_page_offers_no_build_the_machine_has():
    offer = {"version": (2026, 11, 17)}
    assert "already has it" in shellx_get.maker_refusal(offer, (2026, 11, 17), "Dune", "bof")
    assert shellx_get.maker_refusal(offer, (2026, 5, 13), "Dune", "bof") == ""
    assert "no file of Dune" in shellx_get.maker_refusal(None, (), "Dune", "bof")


def test_a_card_that_is_not_spike1(tmp_path):
    (tmp_path / "x.raw").write_bytes(bytes(4096))
    assert not shellx_machines._is_spike1(str(tmp_path / "x.raw")) and not shellx_machines._is_spike1("")


def test_a_spike1_row_makes_no_guess_about_its_card(tmp_path, monkeypatch):
    """PAD has no fingerprints of Spike 1 releases: Stern's own Primus file read "Not a known release" and its
    stick item was locked as "needs a stock card"."""
    from pinball_decryptor.core import lineage
    from tests.webui_harness import web_app
    card = tmp_path / "primus-1_03_0.iso"
    card.write_bytes(b"\0" * 512)
    info = {"sidx": "primus-1_03_0.sidx", "manufacturer": "stern", "label": "", "official": False}
    monkeypatch.setattr(lineage, "card_print", lambda *_a, **_k: dict(info))
    with web_app(tmp_path) as w:
        assert w.call("shellx.machines_add", str(card), "Primus")
        for spike1, words in ((True, ""), (False, "Not a known release")):
            monkeypatch.setattr(shellx_machines, "_is_spike1", lambda _c, v=spike1: v)
            w.call("shellx.machines_refresh")
            assert _until(w, lambda: [(r.get("spike1"), r["lineage"]) for r in w.state("shellx")["machines"]["rows"]]
                          == [(spike1, words)]), w.state("shellx")["machines"]["rows"]
