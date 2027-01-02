"""PAD-2783: a video mode from a sentence. The language model's answers are recorded; the painter and the cutter are
stand-ins; nothing is downloaded."""
import json
import os
import threading
import time

import numpy as np
import pytest
from PIL import Image

from pinball_decryptor.core import cutout, mode_writer, picture_maker, sound_maker
from pinball_decryptor.core.video_mode import budgets, compiler
from pinball_decryptor.core.video_mode import document as D
from pinball_decryptor.core.video_mode import from_words as F
from pinball_decryptor.core.video_mode import pack
from pinball_decryptor.core.video_mode import word_art as W
from tests.test_pad1702_delete_video_mode import WONKA, _project

BOAT = ("a speedboat chases smugglers through a stormy harbor for 40 seconds, dodging mines",
        "KIND chase\nNAME STORM CHASE\nGOAL Steer between lanes, things come at you\nPLAYER a speedboat\n"
        "ENEMY smugglers in a fast boat\nDANGER a mine in the water\nPLACE a stormy harbor at night\n"
        "SOUND fire a motor roar\nSOUND hit a mine explosion\nSOUND music thunderous engine and wind")
SAUCERS = ("shoot down 10 flying saucers over a desert town before time runs out in 30 seconds",
           "KIND aim\nNAME SAUCER HUNT\nGOAL Shoot down the flying saucers\nENEMY flying saucers with red lights\n"
           "PLACE a desert town at sunset\nSOUND fire a sharp whoosh\nSOUND hit a saucer burst\nSOUND music low synth")
PUMPKIN = ("mash the button to pump up a giant pumpkin in 12 seconds",
           "KIND mash\nNAME PUMPKIN BURST\nGOAL Pump up the giant pumpkin\nTHING a giant pumpkin\nPLACE a sunny pumpkin patch\n"
           "SOUND fire a soft click\nSOUND hit a pumpkin growl\nSOUND music cheerful farmyard tune")
EVERY = [BOAT, SAUCERS, PUMPKIN] + [(s, said) for s, _k, said in F._EXAMPLES]


def plan_of(text, said):
    return F.check(F.Sentence(text), said)


def made(tmp_path, text, said, paint=True):
    """The mode of a sentence in a folder, painted with plain red blobs as large as they may be."""
    plan = plan_of(text, said)
    doc, art, todo = F.build(plan, "test-mode")
    md = str(tmp_path / "mode")
    os.makedirs(md)
    F.write_files(md, doc, art)
    if paint:
        for pic in todo:
            im = Image.new("RGBA", tuple(pic["box"]), (200, 40, 30, 255))
            W.place(md, doc, plan, pic, im)
    return plan, doc, md, todo


# ---- the sentence ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,kind", [
    (BOAT[0], "chase"), (SAUCERS[0], "aim"), (PUMPKIN[0], "mash"), ("tug of war with a whale", "tug"),
    ("a robot dances to the beat", "rhythm"), ("beat the dragon boss", "boss"), ("dodge punches from a gorilla", "dodge"),
    ("race a train through a canyon, no shooting", "chase"), ("a quiet night in Paris", "")])
def test_the_sentence_says_its_kind(text, kind):
    assert F.Sentence(text).kind == kind


@pytest.mark.parametrize("text,value", [
    ("twenty five bats", 25), ("2 million points", 2000000), ("40k points", 40000), ("1,500 points", 1500),
    ("a dozen bats", 12), ("two dozen bats", 24), ("7.5 seconds", 7.5)])
def test_numbers_are_read(text, value):
    assert [w.value for w in F.Sentence(text).words if w.value is not None] == [value]


@pytest.mark.parametrize("text,said", [BOAT, SAUCERS, PUMPKIN])
def test_the_three_sentences_leave_nothing_out(text, said):
    plan = plan_of(text, said)
    assert plan["left"] == [] and plan["missing"] == [] and plan["made_up"] == []


def test_every_number_goes_where_it_belongs():
    plan, ph = plan_of(*BOAT), F.build(plan_of(*BOAT), "x")[0]["phases"][0]
    assert ph["length_s"] == 40 and ph["win"] == [{"when": "survive_s", "value": 40}]
    assert "40 seconds" in ph["objective"] and "lanes" not in ph["objective"]       # the prompt's own words are no goal
    doc = F.build(plan_of(*SAUCERS), "x")[0]
    ph = doc["phases"][0]
    assert ph["win"] == [{"when": "kills", "value": 10}] and ph["length_s"] == 30
    assert {"when": "time_up"} in ph["lose"] and len(ph["spawns"]) >= 10
    assert max(s["at_s"] for s in ph["spawns"]) < 27
    assert F.build(plan_of(*PUMPKIN), "x")[0]["phases"][0]["length_s"] == 12
    plan = plan_of("shoot 15 zombies in a graveyard, 30 bullets, 5,000 points each, don't let 4 get past, in 50 seconds",
                   "KIND aim\nNAME Z\nGOAL Shoot\nENEMY a zombie\nPLACE a graveyard")
    assert (plan.count, plan.ammo, plan.each, plan.misses, plan.seconds) == (15, 30, 5000, 4, 50) and not plan["left"]
    plan = plan_of("a knight fights a dragon boss, 3 lives, 2 million points",
                   "KIND boss\nNAME D\nGOAL Win\nENEMY a dragon\nPLAYER a knight\nPLACE a castle")
    doc = F.build(plan, "x")[0]
    assert (plan.lives, plan.prize) == (3, 2000000)
    assert doc["pays"]["awards"] == [{"when": "won", "award": "score", "amount": 2000000}]


def test_a_number_in_a_picture_is_not_a_rule():
    plan = plan_of(*next(e for e in EVERY if "three headed" in e[0]))
    assert plan.count is None and "three headed" in plan["roles"]["ENEMY"] and plan.lives == 4


def test_what_has_no_place_is_said():
    plan = plan_of(BOAT[0] + ", while my grandmother knits a scarf", BOAT[1])
    assert plan["left"] == ["grandmother knits a scarf"]
    text = F.Sentence(BOAT[0] + ", while my grandmother knits a scarf").typed
    assert [text[a:b] for a, b in plan["lost"]] == plan["left"]
    plan = plan_of("mash the button to fill the cup, 5 lanes", "KIND mash\nNAME C\nGOAL Fill\nTHING a cup\nPLACE a cafe")
    assert plan["left"] == ["5 lanes"]


def test_a_word_only_heard_in_a_made_up_sound_is_not_counted_in():
    plan = plan_of("tug of war between a pirate and a kraken",
                   "KIND tug\nNAME T\nGOAL Pull\nTHING a chest\nPLACE the sea\nSOUND music pirate drums")
    assert plan["roles"]["PLAYER"] == "a pirate" and plan["roles"]["ENEMY"] == "a kraken" and plan["left"] == []


def test_what_it_must_not_have_is_not_there():
    plan = plan_of("a witch races through a forest collecting 8 pumpkins, no shooting",
                   "KIND chase\nNAME W\nGOAL Fly\nPLAYER a witch\nPLACE a forest")
    assert plan["roles"]["PICKUP"] == "pumpkins" and plan["gather"] == 8 and plan["left"] == []
    ph = F.build(plan, "x")[0]["phases"][0]
    assert ph["win"] == [{"when": "pickups", "value": 8}] and ph["settings"]["fire"] == "none"


def test_where_the_player_shoots_from():
    plan = plan_of("fight a giant octopus boss from a submarine deep under the sea, 20 hits to win",
                   "KIND boss\nNAME O\nGOAL Win\nENEMY a giant octopus\nPLAYER a deep-sea diver\nPLACE a dark trench deep in the sea")
    assert plan["roles"]["PLAYER"] == "a submarine" and plan.count == 20 and plan["left"] == []


def test_what_is_caught_is_no_enemy():
    plan = plan_of("a diver catches 6 fish", "KIND chase\nNAME F\nGOAL Catch\nPLAYER a diver\nENEMY a fish\nPLACE the sea")
    assert plan["roles"]["PICKUP"] == "a fish" and plan["gather"] == 6 and plan["missing"] == [] and plan["left"] == []


def test_the_painter_is_not_asked_for_twenty_of_them():
    plan = plan_of("protect the castle from 20 dragons",
                   "KIND aim\nNAME D\nGOAL Shoot\nENEMY twenty dragons flying in\nPLACE a castle")
    assert plan.count == 20 and plan["roles"]["ENEMY"] == "dragons flying in"


def test_a_number_out_of_range_is_told():
    plan = plan_of("mash the button to fill the cup in 500 seconds", "KIND mash\nNAME C\nGOAL Fill\nTHING a cup\nPLACE a cafe")
    assert plan.seconds == 60 and "60" in plan["notes"][0]


def test_one_more_go_when_lines_are_missing(monkeypatch):
    got = []

    def run(_static, asked, _on_text, _cancel):
        got.append(asked)
        return BOAT[1].replace("PLACE a stormy harbor at night\n", "") if len(got) == 1 else BOAT[1]
    plan = F.write(BOAT[0], run=run)
    assert len(got) == 2 and "PLACE" in got[1] and plan["left"] == [] and "harbor" in plan["roles"]["PLACE"]


def test_a_refused_sentence_never_reaches_the_model():
    with pytest.raises(mode_writer.WriteError):
        F.write("x" * (F.SENTENCE_MAX + 1), run=lambda *a: pytest.fail("asked"))


# ---- the game --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("paint", [False, True])
@pytest.mark.parametrize("text,said", EVERY, ids=[e[0][:24] for e in EVERY])
def test_every_kind_passes_the_editors_checks_on_every_machine(tmp_path, text, said, paint):
    _plan, doc, md, _todo = made(tmp_path, text, said, paint)
    assert D.check(doc) == []
    got = compiler.compile_doc(doc, md)
    assert got.ok, got.problems
    for machine in budgets.ORDER if paint else ():
        assert pack.pack(md, doc, machine).report["problems"] == [], machine


@pytest.mark.parametrize("text,said", [BOAT, SAUCERS, PUMPKIN])
def test_made_sounds_are_played(tmp_path, text, said):
    import wave
    plan, doc, md, _todo = made(tmp_path, text, said)
    wav = str(tmp_path / "s.wav")
    with wave.open(wav, "wb") as f:
        f.setparams((2, 2, 44100, 44100, "NONE", ""))
        f.writeframes(b"\1\0" * 2 * 44100)
    for which in F.sounds_of(plan):
        W.put_sound(md, doc, plan, which, wav)
    assert D.check(doc) == [] and compiler.compile_doc(doc, md).ok
    assert doc["phases"][0]["music"] == "made_music"
    from pinball_decryptor.core.video_mode import sound
    for machine in budgets.ORDER:
        assert sound.machine_plan(doc, machine)["problems"] == [], machine


def test_a_growing_thing_follows_the_meter(tmp_path):
    _plan, doc, _md, _todo = made(tmp_path, *PUMPKIN)
    pic = next(p for p in doc["assets"]["pictures"] if p["id"] == "pic_pumpkin")
    assert pic["frames"] == len(F.GROW)
    up = [r for r in doc["phases"][0]["rules"] if r["when"].get("dir") == "up"]
    assert [r["when"]["value"] for r in up] == sorted(r["when"]["value"] for r in up) and len(up) == len(F.GROW) - 1


def test_weak_points_sit_on_the_painted_boss(tmp_path):
    plan = plan_of(*next(e for e in EVERY if "dragon boss" in e[0]))
    doc, art, todo = F.build(plan, "x")
    md = str(tmp_path)
    F.write_files(md, doc, art)
    im = Image.new("RGBA", (560, 270), (0, 0, 0, 0))
    im.paste((90, 20, 20, 255), (0, 150, 560, 270))                 # only its lower half is solid
    W.place(md, doc, plan, next(p for p in todo if p["role"] == "ENEMY"), im)
    for wp in doc["phases"][0]["settings"]["weak_points"]:
        assert im.getpixel((wp["x"] + 280, wp["y"] + 135))[3] == 255


# ---- the pictures ----------------------------------------------------------------------------------------------------
def painter(tmp_path, blank=()):
    """A painter of red things on grey, and the cutter for them; the pictures in *blank* (by call) have nothing in them."""
    calls = []

    def make(words, size, folder, seed, progress, cancel):
        if cancel and cancel():
            raise picture_maker.Cancelled()
        im = Image.new("RGB", size, (200, 200, 200))
        if len(calls) not in blank:
            im.paste((220, 30, 20), (size[0] // 4, size[1] // 4, size[0] * 3 // 4, size[1] * 3 // 4))
        calls.append(words)
        path = os.path.join(folder, "p.png")
        im.save(path)
        return path
    return calls, make


def red(im):
    a = np.asarray(im.convert("RGB")).astype(int)
    return (a[..., 0] > a[..., 1] + 50).astype(np.float32)


def test_pictures_are_cut_trimmed_and_fitted(tmp_path):
    plan, doc, md, todo = made(tmp_path, *BOAT, paint=False)
    calls, make = painter(tmp_path)
    kept = W.paint(md, doc, plan, todo, str(tmp_path), make, red)
    assert kept == [] and len(calls) == len(todo)
    for pic in todo:
        entry = next(p for p in doc["assets"]["pictures"] if p["id"] == pic["id"])
        im = Image.open(os.path.join(md, entry["file"]))
        assert im.width <= 1.35 * pic["box"][0] + 1 and im.height <= 1.35 * pic["box"][1] + 1
        assert im.convert("RGBA").getpixel((im.width // 2, im.height // 2))[3] == 255
    assert D.check(doc) == []


def test_a_picture_that_cannot_be_cut_out_stays_drawn_and_is_told(tmp_path):
    plan, doc, md, todo = made(tmp_path, *BOAT, paint=False)
    n = next(i for i, p in enumerate(todo) if p["role"] == "PLAYER")
    before = open(os.path.join(md, "art", todo[n]["id"] + ".png"), "rb").read()
    calls, make = painter(tmp_path, blank=(n, n + 1))               # the first go and the second one
    told = []
    kept = W.paint(md, doc, plan, todo, str(tmp_path), make, red, done=lambda i, shown, why: told.append((i, why)))
    assert [p["role"] for p in kept] == ["PLAYER"] and len(calls) == len(todo) + 1
    assert "drawn shape" in dict(told)[n]
    assert open(os.path.join(md, "art", todo[n]["id"] + ".png"), "rb").read() == before


# ---- the window ------------------------------------------------------------------------------------------------------
class Cutter:
    def __init__(self, _files, _cancel=None, _log=None):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def mask(self, im):
        return red(im)


@pytest.fixture
def makers(monkeypatch):
    """The writer, painter and cutter as stand-ins. ``hold``: the picture (by number) that waits until it is stopped."""
    state = {"hold": None, "at": threading.Event(), "calls": 0, "said": BOAT[1]}
    monkeypatch.setattr(mode_writer, "problem", lambda: "")
    monkeypatch.setattr(mode_writer, "ensure", lambda *a, **k: None)
    monkeypatch.setattr(mode_writer, "_run", lambda *a, **k: state["said"])
    monkeypatch.setattr(picture_maker, "problem", lambda: "")
    monkeypatch.setattr(picture_maker, "download_size", lambda *a: 0)
    monkeypatch.setattr(picture_maker, "ensure", lambda *a, **k: picture_maker.Files("p", "l", "m", "d", None))
    monkeypatch.setattr(sound_maker, "problem", lambda: "No sounds here.")
    monkeypatch.setattr(cutout, "ensure", lambda *a, **k: ("lib", "model"))
    monkeypatch.setattr(cutout, "Running", Cutter)

    def make(words, size, folder, files, seed, count=None, on_picture=None, progress=None, cancel=None, **_kw):
        n, state["calls"] = state["calls"], state["calls"] + 1
        if n == state["hold"]:
            state["at"].set()
            end = time.time() + 20
            while not cancel() and time.time() < end:
                time.sleep(0.01)
        if cancel():
            raise picture_maker.Cancelled()
        im = Image.new("RGB", size, (200, 200, 200))
        im.paste((220, 30, 20), (size[0] // 4, size[1] // 4, size[0] * 3 // 4, size[1] * 3 // 4))
        path = os.path.join(folder, "picture-1.png")
        im.save(path)
        on_picture(0, path, None)
    monkeypatch.setattr(picture_maker, "make", make)
    return state


def until(w, ok, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        w.drain()
        if ok():
            return
        time.sleep(0.02)
    raise AssertionError(w.state("vmodes")["words"])


def opened(w, tmp_path):
    project = _project(str(tmp_path / "proj"))
    w.run(lambda: w.window.write_assets_var.set(project))
    w.drain()
    assert w.call("vmodes.refresh") is True
    return project


def plan_it(w, text=BOAT[0]):
    w.call("vmodes.vw_open")
    assert w.call("vmodes.vw_write", text) is True
    until(w, lambda: w.state("vmodes")["words"]["state"] in ("plan", "ask"))
    return w.state("vmodes")["words"]


def test_from_the_sentence_to_the_editor(tmp_path, makers):
    from tests.webui_harness import web_app
    with web_app(tmp_path / "app", mfr="stern") as w:
        project = opened(w, tmp_path)
        words = plan_it(w)
        assert words["plan"]["left"] == [] and {r["key"] for r in words["plan"]["roles"]} == {"PLACE", "PLAYER", "ENEMY", "DANGER"}
        assert os.listdir(os.path.join(project, "modes")) == []                     # nothing made before the yes
        assert w.call("vmodes.vw_make", "Harbor Run", {"PLAYER": "a yellow speedboat"}, True, True) is True
        until(w, lambda: w.state("vmodes")["go"])
        st = w.state("vmodes")
        assert st["go"]["slug"] == st["slug"] == "harbor-run" and st["problems"] == []
        doc = D.load(os.path.join(project, "modes", "harbor-run", D.FILE_NAME))
        assert doc["id"] == "harbor-run" and doc["title"] == "Harbor Run"
        assert w.call("vmodes.edit_open")["ok"]
        im = Image.open(os.path.join(project, "modes", "harbor-run", "art", "pic_speedboat.png")).convert("RGBA")
        assert im.getpixel((im.width // 2, im.height // 2))[0] > 180


def test_stop_keeps_what_is_painted(tmp_path, makers):
    from tests.webui_harness import web_app
    makers["hold"] = 2
    with web_app(tmp_path / "app", mfr="stern") as w:
        project = opened(w, tmp_path)
        plan_it(w)
        w.call("vmodes.vw_make")
        assert makers["at"].wait(20)
        w.call("vmodes.vw_stop")
        until(w, lambda: w.state("vmodes")["go"])
        doc = D.load(os.path.join(project, "modes", "storm-chase", D.FILE_NAME))
        art = os.path.join(project, "modes", "storm-chase")
        sizes = {p["id"]: Image.open(os.path.join(art, p["file"])).size for p in doc["assets"]["pictures"]}
        assert sizes["pic_speedboat"] != (160, 96) and sizes["pic_smugglers"] == (110, 60)   # painted, and still drawn
        assert makers["calls"] == 3


def test_closed_window_leaves_the_open_mode_alone(tmp_path, makers):
    from tests.webui_harness import web_app
    with web_app(tmp_path / "app", mfr="stern") as w:
        opened(w, tmp_path)
        mine = w.call("vmodes.new_mode", "Mine", "tug")
        plan_it(w)
        makers["hold"] = 0
        w.call("vmodes.vw_make")
        assert makers["at"].wait(20)
        w.call("vmodes.vw_close")
        makers["hold"] = None
        w.call("vmodes.vw_stop")
        until(w, lambda: w.state("vmodes")["words"]["state"] == "done")
        st = w.state("vmodes")
        assert st["slug"] == mine and not st["go"] and "storm-chase" in [m["slug"] for m in st["modes"]]
        assert w.call("vmodes.vw_edit") is True
        assert w.state("vmodes")["slug"] == "storm-chase" and w.state("vmodes")["go"]["slug"] == "storm-chase"


def test_another_project_open_at_the_end(tmp_path, makers):
    from tests.webui_harness import web_app
    with web_app(tmp_path / "app", mfr="stern") as w:
        opened(w, tmp_path)
        plan_it(w)
        makers["hold"] = 0
        w.call("vmodes.vw_make")
        assert makers["at"].wait(20)
        other = _project(str(tmp_path / "other"))
        w.run(lambda: w.window.write_assets_var.set(other))
        w.call("vmodes.vw_stop")
        until(w, lambda: w.state("vmodes")["words"]["state"] == "done")
        words = w.state("vmodes")["words"]
        assert words["ready"] and "another project" in words["error"]
        assert os.listdir(os.path.join(other, "modes")) == []
        assert w.call("vmodes.vw_keep") is True
        assert os.listdir(os.path.join(other, "modes")) == ["storm-chase"]


def test_a_sentence_the_model_fails_on(tmp_path, makers, monkeypatch):
    from tests.webui_harness import web_app
    monkeypatch.setattr(picture_maker, "refusal", lambda *_a: "That cannot be painted.")
    with web_app(tmp_path / "app", mfr="stern") as w:
        opened(w, tmp_path)
        words = plan_it(w)
        assert words["state"] == "ask" and words["error"] == "That cannot be painted." and words["text"] == BOAT[0]


def test_on_a_jersey_jack_title(tmp_path, makers, monkeypatch):
    """The other makers keep their modes elsewhere: the same window, and the .mode that plays it is made too."""
    from pinball_decryptor.plugins.jjp import video_modes as JV
    from tests.webui_harness import web_app
    monkeypatch.setenv("PAD_JJP_MODES_DIR", str(tmp_path / "jjp_modes"))
    makers["said"] = PUMPKIN[1]
    with web_app(tmp_path / "app") as w:
        vm = w.window.service("vmodes")
        w.run(lambda: vm.use_jjp(WONKA))
        w.drain()
        plan_it(w, PUMPKIN[0])
        w.call("vmodes.vw_make")
        until(w, lambda: w.state("vmodes")["go"])
        slug = w.state("vmodes")["slug"]
        doc = json.load(open(JV.doc_path(WONKA, slug), encoding="utf-8"))
        assert doc["title"] == "PUMPKIN BURST" and JV.mode_file_of(WONKA, slug)
        assert next(p for p in doc["assets"]["pictures"] if p["id"] == "pic_pumpkin")["frames"] == 6
        JV.refresh(WONKA)
        assert JV.machine_files(WONKA, slug)


def test_parts_go_by_their_own_names():
    for text, want in (("a round black mine with spikes", "mine"), ("smugglers in a dark boat", "smugglers"),
                       ("a yeti throwing snowballs", "yeti"), ("", ""), ("ox", "")):
        assert F._noun(text) == want


def test_dark_things_get_a_light_edge_and_bright_ones_do_not():
    from PIL import Image
    from pinball_decryptor.core.video_mode import word_art as W
    dark, bright = Image.new("RGBA", (40, 40), (12, 12, 14, 255)), Image.new("RGBA", (40, 40), (220, 200, 90, 255))
    out = W.edged(dark)
    assert out.size == (44, 44) and out.getpixel((1, 20))[0] > 150 and out.getpixel((22, 22))[:3] == (12, 12, 14)
    assert W.edged(bright) is bright
    night, day = Image.new("RGB", (64, 32), (20, 24, 40)), Image.new("RGB", (64, 32), (200, 200, 200))
    assert abs(W._light(W.behind(night)) - W._light(night)) < 3 and W._light(W.behind(day)) < 160
    fill, edge = W._ground_colours(night, ("#0a2240", "#2f6fa8"))
    assert W._light(Image.new("RGB", (2, 2), fill)) > 48 and W._light(Image.new("RGB", (2, 2), edge)) > 105
