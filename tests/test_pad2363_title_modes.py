"""PAD-2363: a mod pack, a team and a project export carry the modes of the makers that keep them outside the project
(everyone but Stern). Two settings folders stand in for two PCs."""

import hashlib
import json
import os
import types
import zipfile

import pytest

from pinball_decryptor.core import game_file, modpack, replacement_export as rx, staged_modes, team_sync as TS
from pinball_decryptor.core import title_modes as TM
from pinball_decryptor.core.extract_source import write_extract_source

ENV = {"jjp_modes": "PAD_JJP_MODES_DIR", "spooky_modes": "PAD_SPOOKY_MODES_DIR", "pb_modes": "PAD_PB_MODES_DIR",
       "bof_modes": "PAD_BOF_MODES_DIR", "ap_modes": "PAD_AP_MODES_DIR", "dp_modes": "PAD_DP_MODES_DIR",
       "cgc_modes": "PAD_CGM_MODES_DIR", "spike1_modes": "PAD_S1M_MODES_DIR", "pedretti_modes": "PAD_PGM_MODES_DIR"}
CAPS = sorted(staged_modes.MODULES)
MINE = "name = Fire Storm\nkind = timed\nseconds = 30\nstart_sound = boom.wav\npicture = storm.png\n"


def test_every_capability_is_here():
    assert set(ENV) == set(staged_modes.MODULES)


def maker(cap):
    return types.SimpleNamespace(key=cap, capabilities=types.SimpleNamespace(**{cap: True}))


class PC:
    """One PC: its settings folder and a project of the title."""

    def __init__(self, tmp_path, monkeypatch, cap, name, label=None):
        self.root, self.mp, self.cap, self.mfr = str(tmp_path / name / "settings"), monkeypatch, cap, maker(cap)
        self.mod = staged_modes.module(cap)
        self.project = str(tmp_path / name / "project")
        os.makedirs(self.project)
        os.makedirs(self.root)
        with open(os.path.join(self.project, "own.txt"), "wb") as f:
            f.write(b"card")
        with open(os.path.join(self.project, ".checksums.md5"), "w") as f:
            f.write("%s  own.txt\n" % hashlib.md5(b"card").hexdigest())
        self.on()
        if label is None:
            label = self.mod.titles()[0]["label"]
        self.label = label
        card = str(tmp_path / name / self.card_name(label))
        with open(card, "wb") as f:
            f.write(b"card")
        write_extract_source(self.project, card)

    def card_name(self, label):
        """A file name the maker's module knows the title by."""
        port = (getattr(self.mod, "load_port", None) or (lambda _l: {}))(label) or {}
        names = [port.get("update_name"), label + ".iso", label + ".img", label + ".raw", label + ".pkg", label + ".fun",
                 label + ".zip", "%s.fun" % port.get("game"), "%s-release.fun" % port.get("game")] + list(port.get("version_match") or ())
        for n in names:
            if n and self.mod.label_for_name(n) == label:
                return n
        raise AssertionError("no file name says %s" % label)

    def on(self):
        self.mp.setenv(ENV[self.cap], self.root)
        return self

    @property
    def folder(self):
        return self.on().mod.title_dir(self.label, seed=False)

    def put(self, name, data):
        self.on()
        self.mod.title_dir(self.label)
        p = os.path.join(self.folder, *name.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data.encode() if isinstance(data, str) else data)
        return p

    def read(self, name):
        try:
            with open(os.path.join(self.folder, *name.split("/")), "rb") as f:
                return f.read().decode("latin-1")
        except OSError:
            return None

    def modes(self):
        self.on()
        return [n for _f, n in staged_modes.staged(self.mod, self.label)]

    def export(self, path):
        self.on()
        return game_file.export_game(self.project, str(path), mfr=self.mfr)

    def load(self, path, **kw):
        self.on()
        return game_file.import_game(str(path), self.project, mfr=self.mfr, **kw)

    def clashes(self, path):
        self.on()
        return game_file.title_clashes(str(path), self.project, self.mfr)


@pytest.fixture
def pcs(tmp_path, monkeypatch):
    def make(cap, *names, **kw):
        return [PC(tmp_path, monkeypatch, cap, n, **kw) for n in names]
    return make


def storm(pc, text=MINE):
    pc.put("fire_storm.mode", text)
    pc.put("boom.wav", b"RIFFboom")
    pc.put("storm.png", b"not really a png")


@pytest.mark.parametrize("cap", CAPS)
def test_a_pack_carries_the_modes_to_another_pc(cap, pcs, tmp_path):
    a, b = pcs(cap, "a", "b")
    storm(a)
    a.export(tmp_path / "p.zip")
    assert not os.path.isdir(b.folder)
    res = b.load(tmp_path / "p.zip")
    assert "Fire Storm" in b.modes() and any("Fire Storm" in ln for ln in res["title_modes"])
    for n in ("fire_storm.mode", "boom.wav", "storm.png"):
        assert b.read(n) == a.read(n) is not None
    # again: nothing to ask about, nothing changed
    assert not b.clashes(tmp_path / "p.zip")


@pytest.mark.parametrize("cap", CAPS)
def test_nothing_is_overwritten_without_asking(cap, pcs, tmp_path):
    a, b = pcs(cap, "a", "b")
    storm(a)
    a.put("other.mode", "name = Other\nkind = timed\n")
    storm(b, MINE.replace("30", "45"))
    b.put("own.mode", "name = My Own\nkind = timed\n")
    a.export(tmp_path / "p.zip")
    assert b.clashes(tmp_path / "p.zip") == ["Fire Storm"]
    res = b.load(tmp_path / "p.zip")
    assert "45" in b.read("fire_storm.mode") and {"Other", "My Own", "Fire Storm"} <= set(b.modes())
    assert any("Your own version was kept" in ln for ln in res["title_modes"])
    b.load(tmp_path / "p.zip", replace_modes=True)
    assert "seconds = 30" in b.read("fire_storm.mode") and "My Own" in b.modes()
    kept = [os.path.join(d, f) for d, _s, fs in os.walk(os.path.join(b.project, "Backups")) for f in fs]
    assert any(f.endswith("fire_storm.mode") and "45" in open(f).read() for f in kept)


@pytest.mark.parametrize("cap", CAPS)
def test_a_team_carries_changes_and_removals_and_leaves_the_rest(cap, pcs, tmp_path):
    a, b = pcs(cap, "a", "b")
    team = str(tmp_path / "team")
    TS.join(a.project, team, "Ann")
    TS.join(b.project, team, "Bo")
    TS.claim(a.project, ["modes"])
    storm(a)
    a.put("second.mode", "name = Second\nkind = timed\n")
    b.put("own.mode", "name = My Own\nkind = timed\n")

    def go():
        a.on()
        TS.share(a.project, mfr=a.mfr)
        b.on()
        return TS.receive(b.project, ["modes"], mfr=b.mfr)

    go()
    assert {"Fire Storm", "Second", "My Own"} <= set(b.modes())
    a.on()
    assert not [r for r in TS.status(a.project, mfr=a.mfr)["parts"] if r["key"] == "modes" and r["changed_here"]]
    b.on()
    assert not [r for r in TS.status(b.project, mfr=b.mfr)["parts"] if r["key"] == "modes" and r["changed_here"]]
    a.put("fire_storm.mode", MINE.replace("30", "60"))
    os.remove(os.path.join(a.folder, "second.mode"))
    go()
    assert "60" in b.read("fire_storm.mode") and "Second" not in b.modes() and "My Own" in b.modes()
    # one changed here is kept unless the person says so
    b.put("fire_storm.mode", MINE.replace("30", "99"))
    a.put("fire_storm.mode", MINE.replace("30", "61"))
    res = go()
    assert "99" in b.read("fire_storm.mode") and any("kept" in n for n in res["notes"])
    a.on()
    a.put("fire_storm.mode", MINE.replace("30", "62"))
    TS.share(a.project, mfr=a.mfr)
    b.on()
    TS.receive(b.project, ["modes"], mfr=b.mfr, replace_modes=True)
    assert "62" in b.read("fire_storm.mode")


@pytest.mark.parametrize("cap", CAPS)
def test_a_project_export_carries_them(cap, pcs, tmp_path):
    a, b = pcs(cap, "a", "b")
    storm(a)
    dest = tmp_path / "export"
    dest.mkdir()
    a.on()
    rec = json.loads(json.dumps(rx.export_rest(a.project, str(dest), mfr=a.mfr)))
    assert any(b.endswith(("mode", "modes")) for b in rx.rest_summary(rec))
    b.on()
    rx.import_title_modes(b.project, str(dest / rx.RECORD_NAME), rec["title_modes"], b.mfr)
    assert "Fire Storm" in b.modes()


#: the Spike 1 cards with modes, by the names Stern gives them
SPIKE1_CARDS = ("GOT_LE-1_37", "KISS_LE-1_41_0", "WN-1_55", "WWE_LE-1_35", "can_crusher-1_01_0", "ghostbusters_le-1_17",
                "primus-1_03_0", "transformers_pin-1_0_18")


@pytest.mark.parametrize("card", SPIKE1_CARDS)
def test_every_spike1_title_through_the_stern_plugin(card, pcs, tmp_path):
    """PAD-2441: the real Stern plugin on its Spike 1 era, not a stand-in: a pack, a team and an export of each title."""
    from pinball_decryptor.plugins.stern.manufacturer import SternManufacturer
    stern = SternManufacturer()
    stern.set_era("spike1")
    assert staged_modes.capability(stern) == "spike1_modes" and modpack.packs_modes(stern)
    ann, bo, cy, di = pcs("spike1_modes", "ann", "bo", "cy", "di", label=card)
    for pc in (ann, bo, cy, di):
        pc.mfr = stern
        write_extract_source(pc.project, os.path.join(os.path.dirname(pc.project), card + ".iso"))
        assert TM.title_of(stern, pc.project).label == card
    storm(ann)
    ann.export(tmp_path / "p.zip")
    assert any("Fire Storm" in ln for ln in bo.load(tmp_path / "p.zip")["title_modes"])

    team = str(tmp_path / "team")
    TS.join(ann.project, team, "Ann")
    TS.join(cy.project, team, "Cy")
    TS.claim(ann.project, ["modes"])
    ann.on()
    TS.share(ann.project, mfr=stern)
    cy.on()
    TS.receive(cy.project, ["modes"], mfr=stern)

    dest = tmp_path / "export"
    dest.mkdir()
    ann.on()
    rec = json.loads(json.dumps(rx.export_rest(ann.project, str(dest), mfr=stern)))
    di.on()
    rx.import_title_modes(di.project, str(dest / rx.RECORD_NAME), rec["title_modes"], stern)

    for pc in (bo, cy, di):
        assert "Fire Storm" in pc.modes()
        for n in ("fire_storm.mode", "boom.wav", "storm.png"):
            assert pc.read(n) == ann.read(n) is not None


def test_no_spike1_title_is_left_out_of_the_check():
    assert {t["label"] for t in staged_modes.module("spike1_modes").titles()} == set(SPIKE1_CARDS)


def test_examples_alone_are_nothing_to_carry_and_do_not_pile_up(pcs, tmp_path):
    a, b = pcs("spooky_modes", "a", "b")
    a.on().mod.title_dir(a.label)
    assert TM.record_of(TM.Home(a.cap, a.mod, a.label)) is None
    storm(a)
    for n in os.listdir(a.folder):                      # the person cleared the starters out
        if n.endswith(".mode") and n != "fire_storm.mode":
            os.remove(os.path.join(a.folder, n))
    a.export(tmp_path / "p.zip")
    b.on().mod.title_dir(b.label)                       # opened the Modes tab once
    assert not b.clashes(tmp_path / "p.zip")
    b.load(tmp_path / "p.zip")
    assert b.modes() == ["Fire Storm"]


def test_passwords_and_build_leftovers_stay_home(pcs, tmp_path):
    a, = pcs("jjp_modes", "a")
    storm(a)
    a.put("scorefeed.cfg", "password = hunter2")
    names = {n for n in ("scorefeed.cfg",)}
    a.export(tmp_path / "p.zip")
    with zipfile.ZipFile(tmp_path / "p.zip") as z:
        assert not [n for n in z.namelist() if os.path.basename(n) in names]
        assert not [n for n in z.namelist() if b"hunter2" in z.read(n)]


@pytest.mark.parametrize("rel", ["../x.mode", "/x.mode", "C:/x.mode", "a/../../x.mode", "a\\b.mode", "con.mode",
                                 "scorefeed.cfg", ".hidden", "x.mode ", ""])
def test_a_pack_made_by_hand_cannot_write_elsewhere(rel):
    assert not TM.may_travel(rel)


def test_modes_of_another_game_or_maker_are_refused(pcs, tmp_path):
    a, = pcs("spooky_modes", "a")
    storm(a)
    a.export(tmp_path / "p.zip")
    other = next(t["label"] for t in a.mod.titles() if t["game"] != a.mod.titles()[0]["game"])
    b, = pcs("spooky_modes", "b", label=other)
    with pytest.raises(game_file.GameFileError, match="this project is"):
        b.load(tmp_path / "p.zip")
    c, = pcs("pb_modes", "c")
    with pytest.raises(game_file.GameFileError, match="another maker"):
        c.load(tmp_path / "p.zip")
    assert not os.path.isdir(b.folder) and not os.path.isdir(c.folder)


def test_another_version_of_the_game_takes_them_with_a_word(pcs, tmp_path):
    games = {}
    for t in staged_modes.module("jjp_modes").titles():
        games.setdefault(t["game"], []).append(t["label"])
    one, two = next(v for v in games.values() if len(v) > 1)[:2]
    a, = pcs("jjp_modes", "a", label=one)
    b, = pcs("jjp_modes", "b", label=two)
    storm(a)
    a.export(tmp_path / "p.zip")
    res = b.load(tmp_path / "p.zip")
    assert "Fire Storm" in b.modes() and any("check them there" in ln for ln in res["title_modes"])


def test_the_box_is_offered_to_every_maker_with_modes():
    assert all(modpack.packs_modes(maker(c)) for c in CAPS)
    assert not modpack.packs_modes(types.SimpleNamespace(key="williams", capabilities=types.SimpleNamespace()))
    assert not modpack.packs_modes(None)


def test_stern_team_marks_are_as_they_were(tmp_path):
    p = str(tmp_path)
    assert "title_modes" not in TS.part_content(p, "modes", {}, {})
