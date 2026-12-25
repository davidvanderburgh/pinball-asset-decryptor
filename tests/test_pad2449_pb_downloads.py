"""PAD-2449: Get the maker's newer code on Pinball Brothers.  The pages are the help desk's own markup, cut down; the
updates are made up."""
import os

import pytest

from pinball_decryptor.core import lineage, machine_kinds, machines, maker_downloads as md
from pinball_decryptor.core.registry import get_manufacturer, load_plugins
from pinball_decryptor.plugins.pb import machine_info as pb
from pinball_decryptor.webui import shellx_get
from tests.synthetic import make_pb_upd
from tests.test_machines_jjp_bof import print_cache  # noqa: F401
from tests.test_machines_more_makers import _until
from tests.test_pad2446_maker_downloads import site  # noqa: F401

load_plugins()
DESK = "https://pinballbrothers.freshdesk.com"
#: in pieces: no file here carries a Drive link (PAD-2102)
DRIVE = "drive.google" + ".com"
WWW = "https://www.pinballbrothers.com/games/"


def _row(ident, title):
    return ('<div class="ellipsis article-title"> \n<a href="/support/solutions/articles/%s" class="c-link">%s</a>\n'
            '</div>\n<div class="description-text">Delta updates install only what has CHANGED</div>\n' % (ident, title))


def _article(title, body, after=""):
    return ('<title> %s : Pinball Brothers AB </title><h2 class="heading">%s</h2>'
            '<article class="article-body" id="article-body">%s</article>%s' % (title, title, body, after))


ALIEN = (_row("1", "FIRMWARE UPDATE 0.72") + _row("2", "Alien - Delta Game UPDATE  4.1.4")
         + _row("3", "Alien - Delta Game UPDATE 4.1.1") + _row("4", "Alien - Delta Game update (3.2)")
         + _row("5", "Alien - Delta game update. (3.0)") + _row("6", "How to downgrade FIRMWARE"))
QUEEN = (_row("21G", "Queen - Delta Game Update 2.1G (Hotfix)") + _row("204", "QUEEN - Delta game update 2.04")
         + _row("20", "QUEEN - Delta game update 2.0")
         + _row("10", "QUEEN - Delta game update 1.0 &quot; Bohemian Rhapsody&quot;")
         + _row("082", "QUEEN - Delta game update ( 0.82E )") + _row("fw", "QUEEN - Firmware Update 1.03"))
#: the oldest first, as the maker lists them
ABBA = (_row("12", "ABBA - Delta game update 1.2") + _row("141", "ABBA - Game Update 1.4.1")
        + _row("145", "ABBA - Game Update 1.4.5"))


def _predator(base=WWW + "predator/updates/"):
    def part(words, path, name):
        return ('<span style="display: block;">PREDATOR - Game update %s</span><div>UPGRADE PATH: PREDATOR: ANY '
                'PREVIOUS VERSION -&gt; %s <a href="%s%s"><span>DOWNLOAD GAME UPDATE</span></a></div>'
                % (words, path, base, name))
    return _article("PREDATOR - GAME UPDATES",
                    part("1.0.2", "1.0&nbsp;(FULL INSTALL) -&gt; 1.0.2", "pbpp_predator_game_1_0_2.upd")
                    + part("1.0.1 (hotfix)", "1.0 (FULL INSTALL) -&gt; 1.0.1", "pbpp_predator_game_1_0_1.upd")
                    + part("1.0", "1.0 (FULL INSTALL)", "pbpp_predator_game_1_0.upd")
                    + part("0.90", "0.90 (FULL INSTALL)", "pbpp_predator_game_0_90.upd"))


PAGES = {
    pb.PAGES["alien"]: ALIEN, pb.PAGES["queen"]: QUEEN, pb.PAGES["abba"]: ABBA, pb.PAGES["predator"]: _predator(),
    DESK + "/support/solutions/articles/2": _article(
        "Alien - Delta Game UPDATE  4.1.4",
        "Update will work on any previous updates. <b>BEFORE INSTALLING 4.1.4 GAME UPDATE BE SURE YOU HAVE 4.1.2 GAME "
        "CODE INSTALLED.</b> Note: topper/flashers require firmware version 0.72 or greater. "
        '<a href="%salien/updates/pbap414.upd">pbap414.upd</a>' % WWW),
    DESK + "/support/solutions/articles/21G": _article(
        "Queen - Delta Game Update 2.1G (Hotfix)",
        "<b>**SOFTWARE 2.04 MUST BE INSTALLED PRIOR TO THIS UPDATE!**</b> **FIRMWARE 1.03 MUST BE INSTALLED PRIOR** "
        "QUEEN Version 2.04A SOFTWARE 2.0 OR LATER MUST BE INSTALLED PRIOR",
        '<a href="/helpdesk/attachments/80436574581" class="filename" target="_blank" >pbq0210G.upd </a>'),
    DESK + "/support/solutions/articles/204": _article(
        "QUEEN - Delta game update 2.04", "SOFTWARE 2.0 MUST BE INSTALLED PRIOR **FIRMWARE 1.03 MUS TBE INSTALLED** "
        '<a href="https://%s/file/d/1xap/view">GAME_UPDATE</a>' % DRIVE),
    DESK + "/support/solutions/articles/145": _article(
        "ABBA - Game Update 1.4.5", 'NOTE: Update requires Version 1.4.1 <a href="%sabba/updates/pbap145.upd">x</a>'
        ' <a href="%sabba/updates/pbap141.upd">the one before</a>' % (WWW, WWW)),
    DESK + "/support/solutions/articles/141": _article(
        "ABBA - Game Update 1.4.1", '<a href="https://%s/x/pbap141.upd">Drive</a>'
        '<a href="%sabba/updates/pbap141.upd">x</a>' % (DRIVE, WWW)),
}


class _Page:
    def __init__(self, url, text):
        self.url, self.text = url, text

    def geturl(self):
        return self.url

    def read(self, n=-1):
        return self.text.encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def desk(monkeypatch):
    monkeypatch.delenv("PAD_CODE_WATCH_URL", raising=False)
    asked = []

    def opener(req, timeout=0):
        asked.append((req.full_url, req.get_header("User-agent")))
        return _Page(req.full_url, PAGES[req.full_url])
    opener.asked = asked
    return opener


# ------------------------------------------------------------------ the builds
@pytest.mark.parametrize("game,name,words", [
    ("alien", "pbap414.upd", "4.1.4"), ("alien", "pbap41.upd", "4.1"), ("alien", "clonezilla-live-alien40.iso", "4.0"),
    ("abba", "pbap145.upd", "1.4.5"), ("abba", "pbap145-modified.upd", "1.4.5"),
    ("queen", "pbq0210G.upd", "2.1G"), ("queen", "pbq0204.upd", "2.04"), ("queen", "clonezilla-live-queen20d.iso", "2.0D"),
    ("queen", "pbq-clonezilla-live-queen20d-modified.upd", "2.0D"),
    ("predator", "pbpp_predator_game_1_0_2.upd", "1.0.2"), ("predator", "pbpp_predator_game_1_0.upd", "1.0"),
    ("predator", "pbpp_predator_game_0_90_NS.upd", ""), ("alien", "my alien.upd", ""), ("abba", "pbap1450.upd", "")])
def test_a_name_says_its_build(game, name, words):
    v = pb.name_version(game, name)
    assert pb.version_words(v) == words
    if v:       # and it survives the row's release key
        assert machine_kinds.parse_sidx(machine_kinds.sidx_of(game, v)) == (game, v)
        assert machines.release_info({"manufacturer": "pb", "sidx": machine_kinds.sidx_of(game, v)})["build"] == words


def test_queen_builds_sort_as_they_came_out():
    order = ["0.82E", "0.84D", "0.86", "0.91", "1.0", "2.0", "2.0D", "2.04", "2.1C", "2.1G"]
    got = [pb.version_of("queen", w) for w in order]
    assert got == sorted(got) and len(set(got)) == len(order)
    assert [pb.version_words(v) for v in got] == order
    assert pb.version_words(pb.version_of("alien", "2.4")) == "2.4"


# ------------------------------------------------------------------ the pages
def test_every_way_a_build_is_titled_and_no_firmware():
    q = pb.version_of
    assert [b[:2] for b in pb._builds(ALIEN)] == [("alien", v) for v in ((4, 1, 4), (4, 1, 1), (3, 2), (3, 0))]
    assert [b[1] for b in pb._builds(QUEEN)] == [q("queen", w) for w in ("2.1G", "2.04", "2.0", "1.0", "0.82E")]
    assert pb.parse_code_page(ALIEN + QUEEN + ABBA + _predator()) == {
        "alien": (4, 1, 4), "queen": (2, 10, 107), "abba": (1, 4, 5), "predator": (1, 0, 2)}
    assert pb.parse_code_page("<title>QUEEN - Delta game update 9.0</title>nothing") == {}


@pytest.mark.parametrize("game,have,build,file,said", [
    ("alien", (4, 1, 2), "4.1.4", "alien/updates/pbap414.upd", "topper and flashers need firmware 0.72"),
    ("abba", (1, 4, 1), "1.4.5", "abba/updates/pbap145.upd", ""),
    ("abba", (1, 2), "1.4.1", "abba/updates/pbap141.upd", "1.4.5 goes on after this one."),
    ("abba", (), "1.4.5", "abba/updates/pbap145.upd", "must run 1.4.1"),
    ("predator", (1, 0), "1.0.2", "predator/updates/pbpp_predator_game_1_0_2.upd", ""),
    ("predator", (0, 90), "1.0", "predator/updates/pbpp_predator_game_1_0.upd", "1.0.2 goes on after this one.")])
def test_what_a_machine_gets_next(desk, game, have, build, file, said):
    offer = md.look("pb", game, opener=desk, have=have)
    assert (pb.version_words(offer["version"]), offer["urls"]) == (build, [WWW + file])
    assert said in offer["note"] and (said or not offer["note"])
    assert shellx_get.maker_refusal(offer, have, game, "pb") == ""
    assert {ua for _u, ua in desk.asked} == {md.user_agent()}


def test_queen_comes_as_an_attachment(desk):
    offer = md.look("pb", "queen", opener=desk, have=(2, 4, 100))
    assert offer["urls"] == [DESK + "/helpdesk/attachments/80436574581"] and offer["name"] == "pbq0210G.upd"
    assert offer["note"] == "The machine needs firmware 1.03 first."


@pytest.mark.parametrize("game,have,needs,then", [("queen", (2, 0, 104), "Queen 2.04", "2.1G"),
                                                  ("alien", (4, 1), "Alien 4.1.2", "4.1.4")])
def test_the_build_that_comes_first_is_not_to_be_had(desk, game, have, needs, then):
    offer = md.look("pb", game, opener=desk, have=have)
    why = shellx_get.maker_refusal(offer, have, game, "pb")
    assert not offer["urls"] and needs in why and "before %s goes on" % then in why


def test_the_newest_already(desk):
    offer = md.look("pb", "abba", opener=desk, have=(1, 4, 5))
    assert "already has it" in shellx_get.maker_refusal(offer, (1, 4, 5), "ABBA", "pb")
    assert len(desk.asked) == 1


def test_a_page_never_leads_off_the_makers_servers(monkeypatch):
    monkeypatch.delenv("PAD_CODE_WATCH_URL", raising=False)
    bad = ALIEN.replace('href="/support/solutions/articles/2"', 'href="https://evil.example/2"')
    asked = []

    def opener(req, timeout=0):
        asked.append(req.full_url)
        return _Page(req.full_url, bad)
    with pytest.raises(OSError, match="outside"):
        md.look("pb", "alien", opener=opener, have=(4, 1, 2))
    assert asked == [pb.PAGES["alien"]]
    with pytest.raises(OSError, match="outside"):       # a redirect
        md.look("pb", "alien", opener=lambda r, timeout=0: _Page("https://evil.example/", ALIEN))


def test_an_attachment_whose_name_is_no_file_name(desk, monkeypatch):
    key = DESK + "/support/solutions/articles/21G"
    monkeypatch.setitem(PAGES, key, PAGES[key].replace("pbq0210G.upd ", "../../pbq0210G.upd"))
    assert md.look("pb", "queen", opener=desk, have=(2, 4, 100))["name"] == ""


# ------------------------------------------------------------------ rows from before
def test_old_prints_still_match_and_old_rows_gain_their_build(print_cache):  # noqa: F811
    path = make_pb_upd(str(print_cache / "pbap141.upd"), "abba")
    pr = lineage.card_print(path, measure=True)
    assert pr["sidx"] == "abba-1.4.1"
    assert pr["print"] == lineage.file_print(path, "pb-file", b"abba-")     # what PAD made before
    pred = make_pb_upd(str(print_cache / "pbpp_predator_game_1_0.upd"), "predator")
    assert lineage.card_print(pred, measure=True)["print"] == lineage.file_print(pred, "pb-file", b"predator-1.0")
    lineage.remember_print(path, dict(pr, sidx="abba-"))
    assert lineage.card_print(path)["sidx"] == "abba-1.4.1"
    row = {"manufacturer": "pb", "sidx": "abba-", "card": path}
    assert machines.release_info(row)["build"] == "1.4.1"
    assert machines.release_info(dict(row, card=""))["build"] == ""
    assert machines.release_info(dict(row, card="C:/x/my abba.upd"))["build"] == ""


# ------------------------------------------------------------------ on the page
def _serve(site, files):  # noqa: F811
    """The help desk on the stub: *files* is {path: bytes} of updates."""
    site.files["/code"] = (ABBA + QUEEN).encode()
    for ident, link in (("145", '<a href="/f/pbap145.upd">x</a>'), ("141", '<a href="/f/pbap141.upd">x</a>'),
                        ("21G", '<a href="/helpdesk/attachments/8">pbq0210G.upd</a>')):
        page = PAGES[DESK + "/support/solutions/articles/" + ident]
        site.files["/support/solutions/articles/" + ident] = (page.split("<a ")[0] + link).encode()
    site.files.update(files)


def _update(tmp_path, game, many=0):
    path = make_pb_upd(str(tmp_path / "made.upd"), game, {"f/%d.txt" % n: b"x" for n in range(many)})
    with open(path, "rb") as f:
        return f.read()


def test_the_attachment_is_saved_under_its_own_name(site, tmp_path, print_cache):  # noqa: F811
    data = _update(tmp_path, "queen")
    _serve(site, {"/helpdesk/attachments/8": data})
    offer = md.look("pb", "queen", have=(2, 4, 100))
    got = md.get(offer, "Queen", "2.1G", str(tmp_path / "d"))
    assert got == str(tmp_path / "d" / "Queen 2.1G" / "pbq0210G.upd") and open(got, "rb").read() == data


def test_get_on_abba_rows(site, tmp_path, monkeypatch, print_cache):  # noqa: F811
    from tests.webui_harness import web_app
    _serve(site, {"/f/pbap145.upd": _update(tmp_path, "abba"), "/f/pbap141.upd": _update(tmp_path, "abba", 450)})
    (tmp_path / "old").mkdir()
    new = make_pb_upd(str(tmp_path / "old" / "pbap141.upd"), "abba")
    old = make_pb_upd(str(tmp_path / "old" / "pbap13.upd"), "abba", {"a.txt": b"older"})
    (tmp_path / "down").mkdir()
    for name in ("mods new", "mods old"):
        (tmp_path / name).mkdir()
    with web_app(tmp_path) as w:
        def rows():
            return {r["id"]: r for r in w.state("shellx")["machines"]["rows"]}

        def get(mid):
            w.answers.append(str(tmp_path / "down"))
            assert w.call("shellx.machines_get", mid)
            assert _until(w, lambda: (w.state("shellx").get("maker_get") or {}).get("step") in ("done", "failed"))
            return w.state("shellx")["maker_get"]
        a, b = w.call("shellx.machines_add", new, "New"), w.call("shellx.machines_add", old, "Old")
        for mid, folder in ((a, "mods new"), (b, "mods old")):
            w.call("shellx.machines_link_project", mid, str(tmp_path / folder), True)
        assert w.call("shellx.machines_check_now")
        assert _until(w, lambda: len(rows()) == 2 and all(r["newer"] == "1.4.5" for r in rows().values())), rows()
        r = rows()[a]
        assert r["build"] == "1.4.1" and r["can_get"] and r["patches"] and r["project"], r
        # only what changed: no Update to, and the words say how it gets onto the project
        g = get(a)
        assert g["step"] == "done" and g["can"] == ["usb"] and g["newer"] == "1.4.5", g
        assert "Apply Delta" in g["words"] and os.path.basename(g["path"]) == "pbap145.upd"
        # too old for it: the whole 1.4.1 comes first, and a project can move onto that
        g = get(b)
        assert g["step"] == "done" and g["can"] == ["update", "usb"] and g["newer"] == "1.4.1", g
        assert "1.4.5 goes on after this one." in g["words"] and "Apply Delta" not in g["words"]


def test_the_plugin_words_for_a_file(tmp_path):
    pbm = get_manufacturer("pb")
    path = make_pb_upd(str(tmp_path / "pbap145.upd"), "abba")
    assert shellx_get.notes({"note": "First this."}, pbm, path, False) == "First this."
    assert "Apply Delta" in shellx_get.notes({}, pbm, path, True)
    assert shellx_get.puts_on(pbm, path) == (["usb"], "")
    assert md.patches("pb") and not md.patches("bof") and not md.patches("nobody")
