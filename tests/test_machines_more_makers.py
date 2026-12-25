"""My machines for the remaining makers (PAD-2128): Spooky, American
Pinball, Dutch Pinball, Chicago Gaming, Pinball Brothers and Pedretti.

Each registers a machine kind and (all but Pinball Brothers, whose site
refuses the app) a code source.  The page excerpts below are cut from the
makers' real pages as read on 2026-12-14; the files are built in Python, so
everything runs anywhere, and the real library files are read too when
they are on this computer.
"""

import json
import os
import time
import zipfile

import pytest

from pinball_decryptor.core import code_watch, lineage, machine_kinds, machines
from tests import synthetic

LIB = r"D:\Pinball\images"

# --- real page excerpts (2026-12-14) -------------------------------------
SPOOKY_PAGE = """
<h2><span>NEED SERVICE?</span></h2><a href="https://www.spookypinball.com/feed/">x</a>
<h2>Beetlejuice</h2>
<a href="https://spookypinball.s3.us-east-2.amazonaws.com/beetlejuice/software_versions/release/v2026.11.19.11.beetlejuice">Download</a>
<a href="https://www.spookypinball.com/beetlejuice/">More</a>
<h2>Evil Dead</h2>
<a href="https://spookypinball.s3.us-east-2.amazonaws.com/evil_dead/software/2026.10.30/2026.10.30.ed">Download</a>
<h2>Looney Tunes</h2>
<a href="https://spookypinball.s3.us-east-2.amazonaws.com/looneytoons/software_versions/v26.11.30/2026.11.24.looney">Download</a>
<h2>Texas Chainsaw Massacre</h2>
<a href="https://spookypinball.s3.us-east-2.amazonaws.com/texaschainsaw/software_versions/v1.21/tcm-1_21.pkg">Download</a>
<a href="https://spookypinball.s3.us-east-2.amazonaws.com/texaschainsaw/base_image/clonezilla-live-tcm_prod_base_image_2024_02_10.zip">Base image</a>
<h2>Halloween</h2>
<a href="https://spookypinball.s3.us-east-2.amazonaws.com/halloween/software_versions/v1.19/code_H78.pkg">Download</a>
<h2>Rick and Morty</h2>
<a href="https://spookypinball.s3.us-east-2.amazonaws.com/rick_and_morty/v2022.09.02/rm-gamecode-20220902.pkg">Download</a>
<a href="https://spookypinball.s3.us-east-2.amazonaws.com/rick_and_morty/base_image/rick_and_morty_autoflash_usb.iso">Image</a>
<h2>Alice Cooper&#8217;s Nightmare Castle</h2>
<a href="https://spookypinball.s3.us-east-2.amazonaws.com/alice_cooper/ac-gamecode.pkg">Download</a>
<h2>Total Nuclear Annihilation</h2>
<a href="https://spookypinball.s3.us-east-2.amazonaws.com/tna/v1.6.0/tna-gamecode.pkg">Download</a>
<h2>Domino&#8217;s</h2>
<a href="https://spookypinball.s3.us-east-2.amazonaws.com/dominos/software_versions/v6/DOM_v6.zip">Download</a>
"""

AP_PAGE = """
<a href="https://americanpinball.com/wp-content/uploads/hotwheels-gamecode_21.10.24.pkg">Hot Wheels</a>
<a href="https://americanpinball.com/wp-content/uploads/tank-gamecode_25.08.28.pkg">GTF</a>
<a href="https://americanpinball.com/wp-content/uploads/tank-gamecode_26.07.27B.pkg">GTF</a>
<a href="https://americanpinball.com/wp-content/uploads/lov-gamecode_25.08.27.pkg">LoV</a>
"""

# every Dutch Pinball game page carries the site menu's TBL links; BOP2's
# page links its zip, AAIW's names its delta in words
DP_PAGE = """
<a href="https://dutchpinball.com/tbl/software/1.13/aB3dE/TBL-v1.13.zip">1.13</a>
<a href="https://dutchpinball.com/tbl/software/1.15/x9YzQ/TBL-v1.15.zip">1.15</a>
<div class="classBorder mb-8 border-t"><a href="https://dutchpinball.com/bop2/software/1.21/nyHNel7i/BOP2-v1.21.zip">Download</a>
<a href="https://dutchpinball.com/bop2/software/1.19/AktLorsR/BOP2-v1.19.zip">Download</a>
{\\"title\\":\\"AAIW v1.05 (Latest - Delta Update)\\",\\"url\\":\\"x\\"}
"""

_CGC_ROW = ("<span style=\"font-family: 'Barlow Condensed'; font-size: 22px;\">"
            "%s</span> &nbsp;<span style=\"font-family: Consolas; white-space: "
            "nowrap;\">%s</span><br>")
CGC_PAGE = "".join(_CGC_ROW % r for r in (
    ("Attack From Mars", "v1.0.0"), ("Pulp Fiction", "v1.0.4"),
    ("Medieval Madness", "v3.0.0"), ("Lyman Sheats", "v1.1.7"),
    ("Cactus Canyon Remake", "v1.0.1")))

PED_PAGE = """
<a href="/support/solutions/articles/101000001">"HOW-TO" UPDATE GAME code from 0.982-&gt;0.992</a>
<a href="/support/solutions/articles/101000002">"HOW-TO" UPDATE GAME code from 0.97 -&gt; 0.982</a>
<a href="/support/solutions/articles/101000003">"HOW-TO" UPDATE GAME code from XXX -&gt; 0.97</a>
"""


@pytest.fixture
def print_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(lineage, "PRINT_CACHE", str(tmp_path / "prints.json"))
    from pinball_decryptor.core import registry
    registry.load_plugins()
    return tmp_path


# ------------------------------------------------------------ the helper
def test_builds_compare_like_with_like():
    assert machine_kinds.newer((1, 21), (1, 0))
    assert not machine_kinds.newer((1, 21), (1, 21))
    assert machine_kinds.newer((2026, 10, 30), (2026, 7, 15))
    # a dated base image and a numbered code update are two series
    assert not machine_kinds.newer((1, 21), (2024, 2, 10))
    assert not machine_kinds.newer((2026, 1, 1), (1, 0))
    # a build the file can't name is never compared
    assert not machine_kinds.newer((1, 19), ())
    assert not machine_kinds.newer((), (1, 0))


def test_release_keys_round_trip():
    assert machine_kinds.sidx_of("tbl", (1, 10)) == "tbl-1.10"
    assert machine_kinds.parse_sidx("rick_and_morty-2022.9.2") == \
        ("rick_and_morty", (2022, 9, 2))
    assert machine_kinds.parse_sidx("halloween_78-") == ("halloween_78", ())
    info = machine_kinds.release({"tbl": "The Big Lebowski"},
                                 lambda v: "%d.%02d" % v)("tbl-1.10")
    assert (info["key"], tuple(info["version"]), info["build"],
            info["title"]) == ("tbl", (1, 10), "1.10", "The Big Lebowski")


def test_every_maker_has_a_kind_and_a_page(print_cache):
    kinds = machines.kinds()
    for mfr, maker in (("spooky", "Spooky Pinball"), ("ap", "American Pinball"),
                       ("dp", "Dutch Pinball"), ("cgc", "Chicago Gaming"),
                       ("pb", "Pinball Brothers"),
                       ("pedretti", "Pedretti Gaming")):
        assert mfr in kinds and machines.maker(mfr) == maker
        assert code_watch.has_source(mfr), mfr


# ------------------------------------------------------------ the pages
def test_spooky_page():
    from pinball_decryptor.plugins.spooky import machine_info as sp
    got = sp.parse_code_page(SPOOKY_PAGE)
    assert got == {
        "beetlejuice": (2026, 11, 19, 11), "evil_dead": (2026, 10, 30),
        "legends_of_tera": (2026, 11, 24),
        "texas_chainsaw": (1, 21),       # code update outranks the base image
        "halloween_78": (1, 19),         # read from the /v1.19/ folder
        "rick_and_morty": (2022, 9, 2),
        "total_nuclear": (1, 6, 0), "dominos": (6,)}
    assert sp.version_words(got["evil_dead"]) == "2026.10.30"
    assert sp.version_words(got["beetlejuice"]) == "2026.11.19.11"
    assert sp.version_words((1, 0)) == "1.00"


@pytest.mark.parametrize("name,version", [
    ("rm-gamecode-20220902.pkg", (2022, 9, 2)),
    ("tcm-1_00.pkg", (1, 0)),
    ("v2026.06.11.13.beetlejuice", (2026, 6, 11, 13)),
    ("2026.07.15.ed", (2026, 7, 15)),
    ("ED_clonezilla_base_image_2025_02_27.iso", (2025, 2, 27)),
    ("bj_production_base_image_2026.04.10.zip", (2026, 4, 10)),
    ("DOM_v6.zip", (6,)),
    ("rzupdate_V26.zip", (26,)),
    ("H78_Image_108a_128.zip", ()),      # an image revision, not a build
    ("code_H78.pkg", ()),
    ("ac-gamecode.pkg", ()),
])
def test_spooky_names(name, version):
    from pinball_decryptor.plugins.spooky import machine_info as sp
    assert sp.version_of_name(name) == version


def test_ap_page():
    from pinball_decryptor.plugins.ap import machine_info as ap
    got = ap.parse_code_page(AP_PAGE)
    assert got == {"hot_wheels": (21, 10, 24, 0),
                   "galactic_tank_force": (26, 7, 27, 2),
                   "legends_of_valhalla": (25, 8, 27, 0)}
    assert ap.version_words(got["galactic_tank_force"]) == "26.07.27B"
    assert ap.version_words(got["hot_wheels"]) == "21.10.24"


def test_dp_page():
    from pinball_decryptor.plugins.dp import machine_info as dp
    got = dp.parse_code_page(DP_PAGE)
    assert got == {"tbl": (1, 15), "bop2": (1, 21), "aaiw": (1, 5)}
    assert dp.version_words(got["aaiw"]) == "1.05"
    assert set(dp.PAGES) == {"tbl", "bop2", "aaiw"}


def test_cgc_page_and_names():
    from pinball_decryptor.plugins.cgc import machine_info as cgc
    got = cgc.parse_code_page(CGC_PAGE)
    assert got["pulp_fiction"] == (1, 0, 4)
    assert got["mm_remake"] == (3, 0, 0)
    assert got["afm_remake"] == (1, 0, 0)
    assert got["cactus_canyon"] == (1, 1, 7)
    assert len(got) == 4                       # Lyman Sheats is Cactus Canyon's newer code
    for name, v in (("PulpFiction102Installer.img", (1, 0, 2)),
                    ("Pulp Fiction v1.0.4.img", (1, 0, 4)),
                    ("CactusCanyon_cc113_9-2-25_card.img", (1, 1, 3)),
                    ("MedievalMadness300Installer.img", (3, 0, 0))):
        assert cgc.version_of_name(name) == v, name


def test_pedretti_page_and_versions():
    from pinball_decryptor.plugins.pedretti import machine_info as ped
    from pinball_decryptor.plugins.pedretti.formats import TOTAN_KEY
    assert ped.parse_code_page(PED_PAGE) == {TOTAN_KEY: (0, 9920)}
    assert ped.totan_version("0.9.92") == ped.totan_version("0.992")
    assert ped.totan_version("0.97") < ped.totan_version("0.982") \
        < ped.totan_version("0.992")
    assert ped.version_words((0, 9920)) == "0.992"
    assert ped.version_words((0, 9700)) == "0.97"
    assert ped.parse_code_page("nothing here") == {}


# ------------------------------------------------------------ the prints
@pytest.mark.parametrize("maker,name,sidx", [
    ("spooky", "tcm-1_00.pkg", "texas_chainsaw-1.0"),
    ("ap", "tank-gamecode_25.08.28.pkg", "galactic_tank_force-25.8.28.0"),
    ("dp", "TBL-v1.10.zip", "tbl-1.10"),
    ("dp", "AAIW_1.03_full_image.img", "aaiw-1.3"),
    ("pb", "pbpp_predator_game_1_0.upd", "predator-1.0"),
    ("pb", "pbap141.upd", "abba-1.4.1"),
    ("pedretti", "totan.zip", "totan_remake-0.9920"),
])
def test_built_files_print(print_cache, maker, name, sidx):
    path = str(print_cache / name)
    if maker == "spooky":
        synthetic.make_spooky_aes_pkg(path)
    elif maker == "ap":
        synthetic.make_ap_aes_pkg(path)
    elif name.startswith("TBL"):
        synthetic.make_tbl_zip(path, version="1.10")
    elif maker == "dp":
        synthetic.make_aaiw_img(path)
    elif maker == "pb":
        synthetic.make_pb_upd(path, game_key=name.split("_")[1]
                              if name.startswith("pbpp") else "abba")
    else:
        synthetic.make_totan_zip(path)
    a = lineage.card_print(path, measure=True)
    assert (a["manufacturer"], a["sidx"]) == (maker, sidx)
    assert not a["official"] and not a["label"]     # not a maker's own file


def _cgc_img(path):
    blob = bytearray(512)
    blob[510:512] = b"\x55\xaa"
    with open(path, "wb") as f:
        f.write(bytes(blob))
    return str(path)


def test_cgc_print(print_cache):
    a = lineage.card_print(_cgc_img(print_cache / "PulpFiction102Installer.img"),
                           measure=True)
    assert (a["manufacturer"], a["sidx"]) == ("cgc", "pulp_fiction-1.0.2")


def _totan_at(path, version):
    """The TOTAN zip with its version.json set to *version*."""
    src = str(path) + ".src"
    synthetic.make_totan_zip(src)
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(str(path), "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename.endswith("update/version.json"):
                data = json.dumps({"version": version}).encode()
            zout.writestr(item, data)
    os.remove(src)
    return str(path)


# ----------------------------------------------------- on the real web app
def _until(w, pred, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        w.drain()
        if pred():
            return True
        time.sleep(0.05)
    return False


def _rows(w):
    return (w.state("shellx").get("machines") or {}).get("rows") or []


def test_new_makers_machines_raise_the_alert(tmp_path, monkeypatch, print_cache):
    from tests.webui_harness import web_app
    import http.server
    import threading
    tcm = str(tmp_path / "tcm-1_00.pkg")
    synthetic.make_spooky_aes_pkg(tcm)
    tank = str(tmp_path / "tank-gamecode_25.08.28.pkg")
    synthetic.make_ap_aes_pkg(tank)
    tbl = str(tmp_path / "TBL-v1.10.zip")
    synthetic.make_tbl_zip(tbl, version="1.10")
    pulp = _cgc_img(tmp_path / "PulpFiction102Installer.img")
    totan = _totan_at(tmp_path / "totan_update.zip", "0.9.82")
    pred = str(tmp_path / "pbpp_predator_game_1_0.upd")
    synthetic.make_pb_upd(pred, game_key="predator")
    page = (SPOOKY_PAGE + AP_PAGE + DP_PAGE + CGC_PAGE + PED_PAGE
            + "<span>PREDATOR - Game update 1.0.2</span>").encode()
    got = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):                                  # noqa: N802
            got.append(self.path)
            self.send_response(200)
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv(code_watch.ENV_URL, "http://127.0.0.1:%d/support/"
                       % srv.server_address[1])
    want = {
        # name: (file, mfr, maker, title, build, newer)
        "Basement TCM": (tcm, "spooky", "Spooky Pinball",
                         "Texas Chainsaw Massacre", "1.00", "1.21"),
        "Tank": (tank, "ap", "American Pinball", "Galactic Tank Force",
                 "25.08.28", "26.07.27B"),
        "Dude": (tbl, "dp", "Dutch Pinball", "The Big Lebowski", "1.10",
                 "1.15"),
        "Pulp": (pulp, "cgc", "Chicago Gaming", "Pulp Fiction", "1.0.2",
                 "1.0.4"),
        "TOTAN": (totan, "pedretti", "Pedretti Gaming", None, "0.982",
                  "0.992"),
        "Predator": (pred, "pb", "Pinball Brothers", "Predator", "1.0",
                     "1.0.2"),
    }
    from pinball_decryptor.core import session_log
    said = []
    append = session_log.append

    def spy(text, *a, **k):
        said.append(text)
        return append(text, *a, **k)
    monkeypatch.setattr(session_log, "append", spy)
    try:
        with web_app(tmp_path) as w:
            ids = {}
            for name, spec in want.items():
                ids[name] = w.call("shellx.machines_add", spec[0], name)
                assert ids[name], name
            assert w.call("shellx.machines_set_watch", True)
            ok = _until(w, lambda: len(_rows(w)) == len(want) and sum(
                1 for r in _rows(w) if r["newer"]) == len(want))
            assert ok, (json.dumps(_rows(w), indent=1), got,
                        w.state("shellx")["machines"]["watch_text"])
            rows = {r["id"]: r for r in _rows(w)}
            for name, (_f, mfr, maker, title, build, newer) in want.items():
                r = rows[ids[name]]
                assert (r["mfr"], r["maker"], r["build"], r["newer"]) == \
                    (mfr, maker, build, newer), (name, r)
                if title:
                    assert r["title"] == title, (name, r)
                assert r["lineage"] == "Not a known release", (name, r)
            text = w.state("shellx")["machines"]["watch_text"]
            for words in ("Spooky's game-support page",
                          "American Pinball's updates page",
                          "Dutch Pinball's game pages",
                          "Chicago Gaming's code-update page",
                          "Pinball Brothers' help-desk pages",
                          "Pedretti's update articles"):
                assert words in text, text
            assert "checked at" in text, text
            # the screen keeps the last four toasts; the log keeps every one
            toasts = said
            for line in ("Spooky Pinball has Texas Chainsaw Massacre 1.21 "
                         "out; Basement TCM runs 1.00",
                         "American Pinball has Galactic Tank Force 26.07.27B "
                         "out; Tank runs 25.08.28",
                         "Dutch Pinball has The Big Lebowski 1.15 out; Dude "
                         "runs 1.10",
                         "Chicago Gaming has Pulp Fiction 1.0.4 out; Pulp "
                         "runs 1.0.2",
                         "Pinball Brothers has Predator 1.0.2 out; Predator "
                         "runs 1.0",
                         "0.992 out; TOTAN runs 0.982"):
                assert any(line in t for t in toasts), (line, toasts)
    finally:
        srv.shutdown()


# ------------------------------------------------- the real library files
_REAL = [
    # (folder, name, sidx, official)
    ("Spooky", "rm-gamecode-20220902.pkg", "rick_and_morty-2022.9.2", True),
    ("Spooky", "tna-gamecode.pkg", "total_nuclear-1.6.0", True),
    ("Spooky", "ac-gamecode.pkg", "alice_cooper-", True),
    ("Spooky", "DOM_v6.zip", "dominos-6", True),
    ("Spooky", "tcm-1_00.pkg", "texas_chainsaw-1.0", False),
    ("Spooky", "code_H78.pkg", "halloween_78-", False),    # older than v1.19's
    ("Spooky", "v2026.09.15.11.beetlejuice", "beetlejuice-2026.9.15.11", False),
    ("AP", "tank-gamecode_26.07.27B.pkg", "galactic_tank_force-26.7.27.2", True),
    ("AP", "houdini-gamecode_21.10.25.pkg", "houdini-21.10.25.0", True),
    ("Dutch Pinball", "BOP2-v1.21.zip", "bop2-1.21", True),
    ("Dutch Pinball", "TBL-v1.15.zip", "tbl-1.15", True),
    ("Dutch Pinball", "TBL-v1.01.zip", "tbl-1.1", False),
    ("Dutch Pinball", "AAIW_1.05_full_image.img", "aaiw-1.5", False),
    ("CGC", "PulpFiction102Installer.img", "pulp_fiction-1.0.2", False),
    ("CGC", "CactusCanyon_cc113_9-2-25_card.img", "cactus_canyon-1.1.3", False),
    ("Pinball Brothers", "pbpp_predator_game_1_0_1.upd", "predator-1.0.1", False),
    ("Pinball Brothers", "clonezilla-live-queen20d.iso", "queen-2.0.104", False),
]


@pytest.mark.skipif(not os.path.isdir(LIB), reason="no library here")
@pytest.mark.parametrize("folder,name,sidx,official", _REAL)
def test_every_library_file(print_cache, folder, name, sidx, official):
    path = os.path.join(LIB, folder, name)
    if not os.path.isfile(path):
        pytest.skip("not in the library")
    a = lineage.card_print(path, measure=True)
    assert (a["sidx"], a["official"]) == (sidx, official)
    assert bool(a["label"]) == official
