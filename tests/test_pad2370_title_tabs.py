"""PAD-2370: the Play options and Service menu tabs of the makers whose modes sit in the title's mode folder."""

import json
import os
import re

import pytest

from pinball_decryptor.core import machine_page as MP
from pinball_decryptor.core import title_options as TO
from pinball_decryptor.plugins import title_store as TS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALL = {"handicap": "1 0 -1", "difficulty": "hard", "coop": "teams", "competition": "on", "practice": "on",
       "idle_pause": "on", "colour_blind": "red_green", "spoken_scores": "on"}
MODE = "name = A\nstart = switch:x\nseconds = 20\n"


def _src(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8", errors="replace") as f:
        return f.read()


@pytest.fixture(scope="module")
def MJ():
    return TS.checker()


def _ports(key):
    from pinball_decryptor.plugins import title_store
    d = title_store.store(key).ports_dir()
    return sorted(fn[:-5] for fn in os.listdir(d) if fn.endswith(".json"))


# ---------------------------------------------------------------- the options
def test_every_title_offers_what_its_runtime_reads(MJ):
    seen, colour = set(), {}
    for key in TS.MAKERS:
        for label in _ports(key):
            form, engine = TS.form(key, label), TS.engine(key, label)
            has = key == "jjp" or MP.has_page(engine)
            seen.add("jjp" if key == "jjp" else engine)
            volume = TS.quiet_volume(key, label)       # PAD-2488
            parts = TS.caption_parts(key, label)       # PAD-2489
            got = [o["key"] for o in TO.offered(MJ, form, {}, has, volume=volume, captions=parts)]
            assert ("captions" in got) == (parts is not None), label
            got = [k for k in got if k != "captions"]
            assert got, label
            if engine == "padrules":           # PAD-2516: these libraries draw no settings page
                assert not has and label in ("PF102", "PF104", "FH2", "transformers_pin-1_0_18")
                quiet = ["quiet_hours"] * (not label.startswith("transformers"))        # PAD-2545: no clock to set there
                assert got == ["handicap", "difficulty", "coop", "idle_pause"] + quiet, label
            elif engine == "pinheck":
                assert got == ["handicap", "difficulty", "coop", "awards", "characters"], label
            elif engine in ("spike1", "cgc", "pedretti"):          # PAD-2513: the inserts only where the game has color ones
                with open(os.path.join(TS.store(key).ports_dir(), label + ".json"), encoding="utf-8") as f:
                    rgb = bool(json.load(f).get("rgb_lamps"))
                colour.setdefault(key, set()).add(rgb)
                own = ["practice"] * (engine == "spike1")          # PAD-2745
                assert got == ["handicap", "difficulty", "coop"] + own + ["idle_pause"] + ["colour_blind", "lamp_colours"] * rgb + ["quiet_hours"], label
            else:
                assert volume or label.endswith(".live") or label.split("-")[0] in ("Avatar", "HarryPotter", "Sonic"), label
                assert got == [k for k in TO.KEYS if (volume or k != "quiet_hours") and k != "captions"], label
    assert seen == {"jjp", "unity", "godot", "proc", "pinheck", "freewpc", "spike1", "cgc", "pedretti", "padrules"}
    assert colour == {"s1m": {True, False}, "cgm": {False}, "pgm": {True}}


def test_an_option_is_set_checked_and_dropped(MJ):
    form = TO.KEYS
    cfg = TO.put(MJ, form, {"panel": "x"}, "handicap", "1 0 -1")
    assert cfg == {"panel": "x", "handicap": "1 0 -1"}
    assert TO.put(MJ, form, cfg, "handicap", "")["handicap"] == ""
    for key, bad in (("handicap", "9"), ("difficulty", "silly"), ("coop", "maybe"), ("colour_blind", "pink"),
                     ("practice", "silly"), ("spoken_scores", "silly")):
        with pytest.raises(ValueError):
            TO.put(MJ, form, {}, key, bad)
    with pytest.raises(ValueError):
        TO.put(MJ, ("handicap",), {}, "practice", "on")          # not one this title takes
    with pytest.raises(ValueError):
        TO.put(MJ, form + ("panel",), {}, "panel", "x")          # not a play option
    o = {x["key"]: x for x in TO.offered(MJ, form, dict(ALL, difficulty="silly"))}
    assert o["coop"]["on"] and o["difficulty"]["problem"] and not o["difficulty"]["on"]
    assert all(not TO.problem(MJ, k, x["ticked"]) for k, x in o.items())


# ---------------------------------------------------------------- the machine's page
def test_nothing_ticked_is_an_empty_page(MJ):
    for engine in MP.LOOKS:
        assert MP.page(MJ, engine, {})["rows"] == []
    assert MP.page(MJ, "pinheck", ALL) is None and not MP.has_page("pinheck")


def test_the_page_is_the_proc_runtimes_own(MJ, tmp_path, monkeypatch):
    """The real P-ROC runtime, loaded with the same title.cfg, builds the rows the preview shows."""
    from tests.test_pad2137_spooky_proc_pinheck import _setup
    text = "".join("%s = %s\n" % kv for kv in ALL.items())
    pm = _setup(tmp_path, monkeypatch, text, {"1_a.mode": MODE})[0]
    title = dict(ALL)
    speak = tmp_path / "game" / "pad" / "modes" / "speak"          # the words every build carries: no words, no row
    speak.mkdir()
    for i, w in enumerate(pm.AC_WORDS):
        (speak / ("speak_%02d_%s.wav" % (i, w))).write_bytes(b"x")
    pm.load_access(title, str(tmp_path / "game" / "pad" / "modes"))
    pm.load_comp(title)
    pm.load_idle(title)
    pm.load_practice(title)
    real = [(r[0], list(r[1]), r[2]) for r in pm.page_rows()]
    assert len(real) == 13                                       # 4 handicaps ... spoken scores
    assert [(r["label"], r["values"], r["at"]) for r in MP.page(MJ, "proc", ALL)["rows"]] == real


def test_each_runtime_draws_what_the_preview_says(MJ):
    """The words the other runtimes draw, read from their sources: a reworded page fails here."""
    unity = _src("tools", "spooky_emu", "modes", "unity", "PadModes.cs")
    godot = _src("tools", "spooky_emu", "modes", "godot", "pad_modes.gd")
    pb = _src("tools", "padvm", "pbmodes.h")
    proc = _src("tools", "spooky_emu", "modes", "proc", "padmodes_proc.py")
    dots = _src("tools", "padvm", "padpage.h")
    for engine, text in (("spike1", dots), ("cgc", dots), ("pedretti", dots), ("unity", unity), ("godot", godot), ("freewpc", pb), ("proc", proc)):
        for line in MP.LOOKS[engine]["hint"]:
            assert line in text, (engine, line)


def test_the_rows_keep_each_runtimes_order(MJ):
    def order(engine):
        got = []
        for r in MP.page(MJ, engine, ALL, True, ["Rock", "Jazz"])["rows"]:
            if r["group"] not in got:
                got.append(r["group"])
        return got
    base = ["handicap", "difficulty", "coop", "comp", "idle", "saved", "practice"]
    assert order("unity") == base + ["music", "access"]
    assert order("proc") == order("godot") == base + ["access", "music"]
    assert order("freewpc") == ["handicap", "difficulty", "coop", "saved", "comp", "idle", "music", "practice", "access"]


def test_values_are_spelled_as_each_runtime_spells_them(MJ):
    def rows(engine):
        return {r["key"]: r for r in MP.page(MJ, engine, ALL, True, ["Rock", "Jazz"])["rows"]}
    u, p = rows("unity"), rows("freewpc")
    now = lambda r: r["values"][r["at"]]                           # noqa: E731
    assert (now(u["hcap1"]), now(u["hcap2"]), now(u["prquit"]), now(u["musicmode"])) == ("+1", "0", "15 s", "1 Rock")
    assert (now(p["hcap1"]), now(p["hcap2"]), now(p["prquit"]), now(p["musicmode"])) == ("+1", "+0", "15 S", "Rock")
    assert now(u["saved"]) == "Keep" and now(u["comp"]) == "Off" and now(u["idle"]) == "On"
    assert not [r for r in MP.page(MJ, "unity", ALL, False, ["Rock"])["rows"] if r["group"] in ("saved", "music")]


def test_pinball_brothers_headings_fit_the_games_buffer(MJ):
    size = int(re.search(r"char title\[(\d+)\]", _src("tools", "padvm", "pbmodes.h")).group(1))
    for saved in (False, True):
        for music in ([], ["m%d" % i for i in range(9)]):
            for r in MP.page(MJ, "freewpc", ALL, saved, music)["rows"]:
                assert len(r["heading"]) < size, r["heading"]


# ---------------------------------------------------------------- the tabs
@pytest.fixture
def preview_on(monkeypatch):
    from pinball_decryptor.core import preview
    monkeypatch.setattr(preview, "enabled", lambda feature: feature == "modes")


@pytest.mark.parametrize("key,label", [
    ("spooky", "halloween_78"), ("spooky", "legends_of_tera"), ("spooky", "rob_zombie"), ("pb", "queen"),
    ("bof", "dune"), ("ap", "houdini"), ("dp", "big_lebowski"), ("jjp", "Avatar")])
def test_the_tabs_edit_title_cfg(tmp_path, preview_on, monkeypatch, key, label):
    from tests.webui_harness import web_app
    label = [x for x in _ports(key) if x.startswith(label)][-1]
    monkeypatch.setenv("PAD_%s_MODES_DIR" % key.upper(), str(tmp_path / "modes"))
    SM = TS.store(key)
    monkeypatch.setattr(SM, "label_for_card", lambda path: label if path else "")
    ns_all = ["titleopts"] + (["pagemenu"] if key != "jjp" else [])
    with web_app(tmp_path, mfr=key) as w:
        tabs = {t["ns"]: t for t in w.state("shell")["tabs"]}
        assert tabs["titleopts"]["visible"] and tabs["pagemenu"]["visible"] == (key != "jjp")
        assert tabs["jjpmenu"]["visible"] == (key == "jjp")
        assert not tabs["playopts"]["visible"] and not tabs["svcmenu"]["visible"]
        svc = w.window.service("titleopts")
        w.run(svc.publish)
        assert w.state("titleopts")["label"] == ""                 # no card: the page says to pick one
        card = tmp_path / "card.pkg"
        card.write_bytes(b"x")
        w.run(lambda: w.window.extract_input_var.set(str(card)))
        w.drain()
        for ns in ns_all:
            w.run(w.window.service(ns).publish)
            assert w.state(ns)["label"] == label and not w.state(ns)["error"]
            assert w.call(ns + ".set_option", "handicap", "2 0 -1")
            assert SM.read_title(label)["handicap"] == "2 0 -1"
            assert {o["key"]: o for o in w.state(ns)["options"]}["handicap"]["on"]
            assert not w.call(ns + ".set_option", "handicap", "12") and w.state(ns)["error"]
            assert SM.read_title(label)["handicap"] == "2 0 -1"    # a bad value never reaches the file
        o = {x["key"]: x for x in w.state("titleopts")["options"]}
        # a Spooky Write packs the example modes too; the others leave a folder of untouched examples off
        assert ("custom mode" in o["handicap"]["note"]) == (key != "spooky")
        SM.new_mode(label, "Mine")
        w.run(svc.publish)
        assert not [x for x in w.state("titleopts")["options"] if x["note"]]
        if key != "jjp":
            page = w.state("pagemenu")["page"]
            if TS.engine(key, label) == "pinheck":
                assert page is None and not w.state("pagemenu")["has_page"]
            else:
                assert [r["heading"] for r in page["rows"]][0] == "PLAYER 1 HANDICAP  (1 of 4)"
                assert page["rows"][0]["values"][page["rows"][0]["at"]] == "+2"
        w.call("titleopts.set_option", "handicap", "")
        assert not SM.read_title(label).get("handicap")


def test_the_tabs_are_off_on_stern(tmp_path, preview_on):
    from tests.webui_harness import web_app
    with web_app(tmp_path, mfr="stern") as w:
        tabs = {t["ns"]: t for t in w.state("shell")["tabs"]}
        assert not tabs["titleopts"]["visible"] and not tabs["pagemenu"]["visible"]


def test_the_words_fit_the_house_rules():
    from pinball_decryptor.webui import title_tab
    said = [title_tab.NONE_WHY, title_tab.NEED_MODE] + list(TO.FIXED.values()) + [o["does"] for o in TO.OPTIONS]
    for t in said:
        assert ";" not in t and "On to start" not in t and len(t) < 230, t


# ---------------------------------------------------------------- the spoken words ride every Write
@pytest.mark.parametrize("key", ["pb", "bof", "ap", "dp"])
def test_a_write_makes_the_spoken_words(key, tmp_path, monkeypatch, MJ):
    """Without the 34 words the P-ROC and Godot pages drop their Spoken Scores row and the others say nothing."""
    from pinball_decryptor.core import accessibility as AC
    from pinball_decryptor.core import staged_modes

    def words(cache, log=None, timeout=300):
        os.makedirs(cache, exist_ok=True)
        out = []
        for i, _name in AC.word_files():
            p = os.path.join(cache, "%d.wav" % i)
            with open(p, "wb") as f:
                f.write(b"RIFF")
            out.append((i, p))
        return out
    monkeypatch.setattr(AC, "make_words", words)
    mod, label, d = TS.store(key), _ports(key)[0], str(tmp_path / "title")
    os.makedirs(d)
    monkeypatch.setattr(mod, "title_dir", lambda *_a, **_k: d)
    with open(os.path.join(d, "title.cfg"), "w", encoding="utf-8") as f:
        f.write("spoken_scores = on\n")
    packed = staged_modes.pack_folder(mod, label, str(tmp_path / "s"))
    assert len(MJ.speak_files(packed)) == 34


def test_spooky_write_makes_the_spoken_words():
    src = _src("pinball_decryptor", "plugins", "spooky", "pipeline.py")
    assert src.index("mode_access.sync(") < src.index("SM.write_pad_modes(")
