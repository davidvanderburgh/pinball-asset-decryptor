"""PAD-2500: Update on a machine whose install ISO or update file is a multi-boot, for the makers other than Stern."""
import os
import re
import threading
from types import SimpleNamespace as NS

import pytest

from pinball_decryptor.core import version_file as V
from pinball_decryptor.webui import multi_games, multiboot_core as mt
from pinball_decryptor.webui.multiboot_backend import BACKENDS

MAKERS = ("jjp", "bof", "dp", "spooky", "ap", "pb")


@pytest.fixture
def files(tmp_path, monkeypatch):
    """Files named <game>-<version>[-<tag>].upd, read by their names. A tag "patch" holds only what changed."""
    def read(mfr, path, project=""):
        m = re.match(r"([a-z]+)-([\d.]*)", os.path.basename(path or ""))
        game, version = m.groups() if m and os.path.isfile(path) else ("", "")
        return {"game": game, "title": game.title(), "version": version, "order": V._numbers(version)}
    monkeypatch.setattr(V, "identify", read)
    monkeypatch.setattr(V, "_stock_status", lambda p: "modified" if "elsewhere" in p else "" if "odd" in p else "official")

    def make(name):
        p = tmp_path / name
        p.write_bytes(b"x")
        return str(p)
    return make


MFR = NS(key="pb", display="Pinball Brothers", patch_only=lambda p, *a: "1.0" if "patch" in os.path.basename(p) else "")


def _plan(paths, new, projects=None, **kw):
    rows = [(i, p, p is None) for i, p in enumerate(paths)]
    label, plan = V.multiboot_plan(MFR, rows, new, project_of=lambda p: (projects or {}).get(p), **kw)
    assert [i for i, _k, _w in plan] == list(range(len(paths)))
    return label, [(k, w) for _i, k, w in plan]


def test_the_makers_own_builds_and_the_projects_move_and_the_rest_stay(files, tmp_path):
    proj = tmp_path / "loud"; proj.mkdir()
    rows = [files("alien-4.1"), files("alien-4.1-loud"), files("queen-2.0"), None, files("alien-5.0-own"),
            str(tmp_path / "alien-3.0-gone"), files("alien-4.0-deleted"), files("alien-4.1-elsewhere"),
            files("alien-4.0-odd"), files("alien-4.1-loud2")]
    label, plan = _plan(rows, files("alien-5.0"), {rows[1]: str(proj), rows[9]: str(proj), rows[6]: str(tmp_path / "no")})
    assert label == "Alien 5.0"
    assert plan[0] == ("stock", "") and plan[1] == ("project", str(proj)) and plan[8] == ("stock", "unchecked")
    for i, why in ((2, "another game"), (3, "random card"), (4, "already"), (5, "not on this computer"), (6, "is gone"),
                   (7, "changes would be lost"), (9, "same project")):
        assert plan[i][0] == "keep" and why in plan[i][1], plan[i]


def test_one_plain_game_takes_the_new_file_where_it_can_be_in_only_once(files):
    old, older, new = files("alien-4.1"), files("alien-4.0"), files("alien-5.0")
    _l, plan = _plan([older, old], new, repeats=False)
    assert [k for k, _w in plan] == ["keep", "stock"] and "only one game" in plan[0][1]
    _l, plan = _plan([older, old], new, repeats=False, first_installed=True)       # the installed version is the first
    assert [k for k, _w in plan] == ["stock", "keep"]
    _l, plan = _plan([old, new], new, repeats=False)
    assert [k for k, _w in plan] == ["keep", "keep"] and "in this multi-boot already" in plan[0][1]
    _l, plan = _plan([older, old], new)
    assert [k for k, _w in plan] == ["stock", "stock"]


def test_where_every_game_is_one_version_a_game_that_stays_behind_stops_them_all(files, tmp_path):
    proj = tmp_path / "loud"; proj.mkdir()
    old, mod, new = files("alien-4.1"), files("alien-4.1-loud"), files("alien-5.0")
    _l, plan = _plan([old, mod], new, {mod: str(proj)}, one_version=True)
    assert [k for k, _w in plan] == ["stock", "project"]
    _l, plan = _plan([old, files("alien-5.0-own")], new, one_version=True)     # half done before: the rest catches up
    assert [k for k, _w in plan] == ["stock", "keep"]
    with pytest.raises(V.UpdateRefused, match="same version.*Alien 5.0.*changes would be lost"):
        _plan([old, files("alien-4.1-elsewhere")], new, one_version=True)
    assert {k for k, be in BACKENDS.items() if be.one_version} == {"jjp"}


def test_a_part_only_update_never_takes_the_place_of_the_full_game_under_it(files, tmp_path):
    proj = tmp_path / "loud"; proj.mkdir()
    full, part, mod = files("alien-4.1"), files("alien-4.1.2-patch"), files("alien-4.1-loud")
    _l, plan = _plan([full, part, mod], files("alien-4.1.4-patch"), {mod: str(proj)}, repeats=False)
    assert [k for k, _w in plan] == ["keep", "stock", "keep"]
    assert "goes on top of" in plan[0][1] and "needs the full update" in plan[2][1]


@pytest.mark.parametrize("rows, new, says", [(["queen-2.0"], "alien-5.0", "No game in this multi-boot"),
                                             (["alien-4.1"], "alien-", "which version it is"),
                                             (["alien-4.1"], "5.0", "not a Pinball Brothers file")])
def test_a_file_that_cannot_update_it_is_refused(files, rows, new, says):
    with pytest.raises(V.UpdateRefused, match=says):
        _plan([files(r) for r in rows], files(new))


# ---- the app's flow, with a stand-in for the Multi-boot tab ------------------------------------------------------
class _Panel:
    def __init__(self, key, paths):
        self._backend, self._busy, self._loaded_card, self.did = BACKENDS[key], False, "", []
        self._rows = [NS(path=p, title="GAME %d" % i, members=None, keep=False) for i, p in enumerate(paths)]
        self._out_var = NS(set=lambda v: self.did.append(("out", v)))

    def load_card(self, card):
        self._loaded_card = card
        return True

    def form(self):
        return self

    def replace_image(self, path, index):
        self._rows[index].path = path
        self.did.append(("swap", index, path))
        return True

    def update_card(self, after=None):
        self.did.append(("in place",))
        after()
        return True

    def _build_card(self, after=None):
        self.did.append(("build",))
        after()
        return True


def _run(monkeypatch, tmp_path, key, paths, plan, yes=True, jobs=None):
    from pinball_decryptor import app as A
    monkeypatch.setattr(mt, "is_group", lambda r: False)
    monkeypatch.setattr(mt, "rebuild_blockers", lambda form: [])
    monkeypatch.setattr(V, "multiboot_plan", lambda *a, **k: ("Alien 5.0", plan))
    over, said, asked, done = threading.Event(), [], [], {}
    for how in ("showwarning", "showinfo", "showerror"):
        monkeypatch.setattr(A.messagebox, how, lambda t, m, **k: said.append(m) or over.set())
    panel = _Panel(key, paths)
    app = NS(window=NS(_multiboot_panel=panel, select_tab=lambda t: None), _cancel_requested=False,
             msg_queue=NS(put=lambda m: getattr(m, "fn", lambda: None)()))
    app._ask_file_multiboot = lambda *a: (A.App._ask_file_multiboot(app, *a), over.set())
    app._ask_on_ui = lambda t, m: asked.append((t, m)) or yes
    app._run_update_jobs = lambda js, raw, label, after, more=False: after([(j, "ok", "") for j in js])
    card = str(tmp_path / "old" / "multi.upd")
    assert A.App._start_multiboot_update(app, card, "new.upd", lambda c, rep, _p: done.update(card=c, rep=rep),
                                         NS(key=key, display=key))
    assert over.wait(10)
    return panel.did, asked, said, done, card


@pytest.mark.parametrize("key", MAKERS)
def test_the_new_file_is_built_beside_the_old_one_and_jersey_jacks_changes_in_place(files, tmp_path, monkeypatch, key):
    paths = [files("queen-2.0"), files("alien-4.1")]
    did, asked, said, done, card = _run(monkeypatch, tmp_path, key, paths, [(0, "keep", "another game"), (1, "stock", "")])
    assert not said and asked[0][0] == "Update the multi-boot to Alien 5.0?"
    assert "settings and high scores" in asked[0][1] and "GAME 0: stays as it is: another game" in asked[0][1]
    assert did[0] == ("swap", 1, "new.upd") and done["rep"] == {1: "new.upd"}
    if key == "jjp":
        assert did[1:] == [("in place",)] and done["card"] == card and "in place" in asked[0][1]
        return
    out = did[1][1]
    assert did[2] == ("build",) and done["card"] == out
    assert os.path.dirname(out) == os.path.join(os.path.dirname(card), "multi (Alien 5.0)") and os.path.isdir(os.path.dirname(out))
    # Lebowski's own number is in the name, and has to be a higher one each time
    assert (os.path.basename(out) == "multi.upd") == (key != "dp")
    assert os.path.dirname(out) in asked[0][1]


def test_a_game_that_stays_but_whose_file_is_gone_stops_it_before_the_question(files, tmp_path, monkeypatch):
    gone = str(tmp_path / "queen-2.0")
    plan = [(0, "keep", "x"), (1, "stock", "")]
    did, asked, said, done, _c = _run(monkeypatch, tmp_path, "bof", [gone, files("alien-4.1")], plan)
    assert not did and not asked and not done and gone in said[0] and "Nothing was changed" in said[0]
    # an install ISO is changed where it is: the game that stays is already in it
    did, asked, said, done, _c = _run(monkeypatch, tmp_path, "jjp", [gone, files("alien-4.1")], plan)
    assert not said and did[-1] == ("in place",)


def test_no_leaves_everything_alone(files, tmp_path, monkeypatch):
    did, asked, _s, done, card = _run(monkeypatch, tmp_path, "ap", [files("alien-4.1")], [(0, "stock", "")], yes=False)
    assert asked and not did and not done and not os.path.exists(os.path.dirname(card))


# ---- the machine's row -------------------------------------------------------------------------------------------
def test_which_files_the_page_updates_as_a_multi_boot(monkeypatch):
    kept = {}
    monkeypatch.setattr(multi_games, "cached", lambda p, platform: kept.get(p))
    assert not multi_games.updatable("ap", "a.pkg")             # not read yet
    kept["a.pkg"] = {}
    assert not multi_games.updatable("ap", "a.pkg")             # one game
    kept["a.pkg"] = {"titles": ["a", "b"]}
    assert all(multi_games.updatable(k, "a.pkg") for k in MAKERS)
    assert not multi_games.updatable("cgc", "a.pkg")


@pytest.mark.parametrize("mfr, said, version, words", [
    ("dp", ["1.00", "1.01"], [1, 1], "1.01"),                   # one version of each: the newest it holds
    ("ap", ["26.07.27B", "mine"], [26, 7, 27, 2], "26.07.27B"),
    ("ap", ["25.08.27", ""], [25, 8, 27, 0], "25.08.27"),
    ("bof", ["2026.01.30", "2026.03.01"], [2026, 1, 30], "2026.01.30"),    # every copy moves: the first one's
    ("jjp", ["00.926", "00.926"], [0, 926000, 3], "0.926"),     # JJP counts in decimals: 0.95 is later
    ("jjp", ["03.03", "03.03"], [3, 30000, 2], "3.03"),
    ("pb", ["", ""], [9, 9], "9.9")])                           # nothing says: as the file says
def test_the_rows_version_is_its_games_not_the_day_the_multi_boot_was_made(monkeypatch, mfr, said, version, words):
    import pinball_decryptor.app  # noqa: F401
    from pinball_decryptor.core import registry
    registry.load_plugins()
    images = [{"game_version": s, "source": ""} for s in said]
    monkeypatch.setattr(multi_games, "cached", lambda p, platform: {"titles": ["a", "b"], "info": {"images": images}})
    got = multi_games.release(mfr, "x", {"key": "k", "version": [9, 9], "build": "9.9", "title": "T"})
    assert (got["version"], got["build"], got["title"]) == (version, words, "T")


def test_the_page_words_a_multi_boots_update_as_one():
    js = open(os.path.join(os.path.dirname(multi_games.__file__), "static", "js", "shell.js"), encoding="utf-8").read()
    assert "r.shared_move && r.multi ? MACH.updateMulti(r)" in js and "r.patches && !r.multi" in js


@pytest.mark.parametrize("multi, can", [(True, ["update"]), (False, [])])
def test_a_downloaded_changes_only_file_goes_on_a_multi_boot(monkeypatch, tmp_path, multi, can):
    from pinball_decryptor.core import machines, maker_downloads
    from pinball_decryptor.webui import shellx_get as G
    row = {"id": "m1", "mfr": "pb", "game": "alien", "version": [4, 1], "title": "Alien", "transfer": True,
           "newer": "4.1.4", "card_missing": False, "project": str(tmp_path), "multi": multi, "shared_move": True}
    monkeypatch.setattr(G, "can_get", lambda *a: True)
    monkeypatch.setattr(G, "puts_on", lambda *a: ([], ""))
    monkeypatch.setattr(G, "maker_refusal", lambda *a: "")
    monkeypatch.setattr(maker_downloads, "look", lambda *a, **k: {"version": (4, 1, 4)})
    monkeypatch.setattr(maker_downloads, "get", lambda *a, **k: str(tmp_path / "alien-4.1.4-patch"))
    monkeypatch.setattr(machines, "version_words", lambda *a: "4.1.4")
    said = {}
    me = NS(_mach_last=([row], None, []), window=NS(manufacturers=[MFR]),
            _sg_done=lambda run, t, path, then, on, note="": said.update(t=t, note=note))
    me._sg_set = lambda **k: None
    t = G.GetMixin._sg_target(me, "m1")
    assert t["project"]
    me.ctx = NS(loop=NS(post=lambda f, *a: f(*a)))
    me._sg_step = lambda run, changes: said.update(changes)
    G.GetMixin._sg_work(me, 1, t, "card", str(tmp_path), "update", threading.Event())
    assert (["update"] if said["t"]["project"] else []) == can, said
    assert ("Apply Delta" in said["note"]) == (not multi)


def test_one_modded_build_twice_moves_twice_where_the_file_can_hold_it_twice(files, tmp_path):
    proj = tmp_path / "loud"; proj.mkdir()
    mod, other, new = files("alien-4.1-loud"), files("alien-4.0-loud"), files("alien-5.0")
    projects = {mod: str(proj), other: str(proj)}
    assert _plan([mod, mod], new, projects, one_version=True)[1] == [("project", str(proj))] * 2
    assert [k for k, _w in _plan([mod, mod], new, projects, repeats=False)[1]] == ["project", "keep"]
    assert [k for k, _w in _plan([mod, other], new, projects)[1]] == ["project", "keep"]    # two different builds of it


def test_a_finished_write_says_which_project_it_was_made_from(files, tmp_path):
    """Found on a real Legends of Valhalla multi-boot: no maker but Stern and Chicago Gaming left a record, so a modded
    game was taken for the maker's own and its changes were lost."""
    from pinball_decryptor.app import App
    from pinball_decryptor.core import build_record
    proj = tmp_path / "loud"; proj.mkdir()
    out, said = files("alien-4.1-loud"), []
    host = NS(_current_mfr=NS(supports_build_update=lambda: False))
    App._noting_project(host, lambda *a: said.append(a), str(proj), out)(False, "no")
    assert build_record.project_of(out) == ""
    App._noting_project(host, lambda *a: said.append(a), str(proj), out)(True, "built")
    assert said == [(False, "no"), (True, "built")] and build_record.project_of(out) == str(proj)
    rows = [(0, out, False), (1, files("alien-4.1"), False)]
    _l, plan = V.multiboot_plan(MFR, rows, files("alien-5.0"))
    assert plan == [(0, "project", str(proj)), (1, "stock", "")]
    with open(out, "ab") as f:                          # another file has taken its name since
        f.write(b"more")
    assert build_record.project_of(out) == ""
    own = NS(_current_mfr=NS(supports_build_update=lambda: True))
    cb = lambda *a: None                                # noqa: E731
    assert App._noting_project(own, cb, str(proj), out) is cb
