"""The starter video modes (PAD-1670, PAD-1757): five whole games to start from, with placeholder art, music, sounds and clips
made for PAD (scripts/make_video_mode_starters.py), copied into a project by the New mode wizard.

- the catalog: five starters, each whole (every file its document names is there, an intro, a win and a loss clip,
  nothing a build generates), small, and together covering what the reference shows;
- each is played to a win by the engine's bot: the recorded winning run (tests/data/video_mode/starters), on the pack
  the machine and the app's player both play, replays to the same hash on the native engine, the WebAssembly one the
  app plays and the Spike 2's ARM build;
- each builds for the machine, its pays included;
- copied into a project it is that mode (its id, its title) and knows which files are still the starter's
  placeholders; with every picture swapped (as Bring art in does) it still checks, and its bot run gives the same
  draw list hash natively, in WebAssembly and on the Spike 2's ARM build under qemu (the match check);
- it travels in Save to a file and back, named by its title;
- the Video modes tab makes one from a starter, lists its placeholders, swaps a sound and a clip, hides the note.

Regenerate the frozen runs after a deliberate change to a starter (scripts/make_video_mode_starters.py) or the engine:
    python tests/test_video_mode_starters.py --regenerate
"""
from tests import stern_cards
import json
import os
import shutil
import subprocess
import sys
import tempfile

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)
import test_video_mode_engine as eng  # noqa: E402
from pinball_decryptor.core.video_mode import art as A, compiler, document as D, starters as ST  # noqa: E402

DATA = os.path.join(eng.DATA, "starters")
GOLD = os.path.join(DATA, "golden.json")
IDS = ["night-harbour", "star-hopper", "rooftop-showdown", "lakeside-gallery", "wolf-moon"]
MAX = 20000
WON = "1"            # the engine's END line: outcome 1 is won
CARD = stern_cards.card(r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw")

pytestmark = pytest.mark.xdist_group("video_mode_engine")


def doc_path(sid):
    return os.path.join(ST.DIR, sid, "video_mode.json")


def gold():
    with open(GOLD, encoding="utf-8") as f:
        return json.load(f)


def inputs_of(sid):
    with open(os.path.join(DATA, sid + "_bot.inputs"), "rb") as f:
        return f.read()


_MPACKS = {}


def machine_pack(sid, md=None):
    """The pack the machine and the app's player both play (video_mode_build.compile_for_machine: fonts baked, the
    pictures as the machine packs them), of starter ``sid`` copied into a scratch mode folder (or of ``md``)."""
    from pinball_decryptor.plugins.stern import video_mode_build as VMB
    if md is None and sid in _MPACKS:
        return _MPACKS[sid]
    tmp = None
    if md is None:
        tmp = tempfile.mkdtemp(prefix="pad1670_")
        md = os.path.join(tmp, "modes", sid)
        ST.copy_into(sid, md, sid, "")
    try:
        comp, _ = VMB.compile_for_machine(md, D.load(os.path.join(md, "video_mode.json")))
        assert comp.ok, comp.problems
        if tmp:
            _MPACKS[sid] = comp.pack
        return comp.pack
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


def events(out):
    return [tuple(int(x) for x in ln.split()[1:]) for ln in out.splitlines() if ln.startswith("E ")]


# ---- the catalog ----------------------------------------------------------------------------------------------
def test_five_starters_each_whole():
    cat = ST.catalog()
    assert [c["id"] for c in cat] == IDS
    for c in cat:
        folder = ST.folder(c["id"])
        assert c["title"] and c["kind"] and c["blurb"] and os.path.isfile(c["preview"])
        doc = D.load(doc_path(c["id"]))
        assert D.check(doc) == []
        assert [p["id"] for p in doc["phases"]] == [p["id"] for p in c["phases"]]
        named = [x["file"] for k in ("pictures", "sounds", "clips") for x in doc["assets"].get(k) or []]
        assert named and all(os.path.isfile(os.path.join(folder, *f.split("/"))) for f in named), named
        assert not os.path.isdir(os.path.join(folder, "machine"))          # nothing a build makes
        size = sum(os.path.getsize(os.path.join(r, n)) for r, _, ns in os.walk(folder) for n in ns
                   if os.sep + "looks" not in r[len(folder):] + os.sep)
        assert size < 2_500_000, (c["id"], size)
        assert "placeholder" in doc["notes"]


def test_each_has_an_intro_a_win_and_a_loss_clip():
    for sid in IDS:
        doc = D.load(doc_path(sid))
        cards = {c["id"]: c for c in doc["flow"]["cards"]}
        start = cards[doc["flow"]["start"]]
        assert start["card"] == "clip" and start["clip"] == "intro"
        ends = {c["outcome"]: c["id"] for c in cards.values() if c["card"] == "end"}
        into = {c["then"]: c for c in cards.values() if c["card"] == "clip"}
        assert into[ends["won"]]["clip"] == "won_clip" and into[ends["lost"]]["clip"] == "lost_clip"
        for c in cards.values():                     # no phase goes straight to an end: always through a clip
            if c["card"] == "phase":
                assert c["won"] not in ends.values() and c["lost"] not in ends.values(), c


def test_together_they_cover_what_the_reference_shows():
    kinds = {p["kind"] for sid in IDS for p in D.load(doc_path(sid))["phases"]}
    # steer and shoot, a boss's weak points, alternate to charge; thrust flight, pull away; rhythm, sequences,
    # fast dodges, a shield held; a shooting gallery made of rule cards and both sides held (PAD-1757)
    assert {"chase", "boss", "alternate", "thrust", "tug", "rhythm", "sequence", "dodge", "shield", "custom",
            "defend"} <= kinds


# ---- played to a win ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("sid", IDS)
def test_the_bot_wins_it(sid):
    out = eng.run(eng.native(), eng.pack_of(doc_path(sid)), "--bot", "--max", MAX).stdout
    end = eng.end_of(out)
    assert end["outcome"] == WON, end
    won = [e for e in events(out) if e[1] == 4]
    assert len(won) == len(D.load(doc_path(sid))["phases"])          # every phase won on the way


@pytest.mark.parametrize("sid", IDS)
def test_golden_win_native(sid):
    g = gold()[sid]
    end = eng.end_of(eng.run(eng.native(), machine_pack(sid), "--inputs", inputs_of(sid), "--max", MAX).stdout)
    assert (end["outcome"], end["hash"], int(end["steps"])) == (WON, g["hash"], g["steps"])


@pytest.mark.parametrize("sid", IDS)
def test_golden_win_wasm(sid):
    g = gold()[sid]
    end = eng.end_of(eng.run(eng.wasm(), machine_pack(sid), "--inputs", inputs_of(sid), "--max", MAX).stdout)
    assert (end["outcome"], end["hash"], int(end["steps"])) == (WON, g["hash"], g["steps"])


def test_golden_wins_on_the_machines_arm_build():
    """The engine as the Spike 2's mode.so builds it (armhf), under qemu: each winning run to the same hash."""
    import test_video_mode_timeline as tt
    if not tt._wsl_arm():
        pytest.skip("needs the Spike 2 cross compiler and qemu-arm-static (WSL Ubuntu here)")
    for sid in IDS:
        assert _arm_hash(machine_pack(sid), inputs_of(sid)) == gold()[sid]["hash"], sid


def test_the_pack_is_the_same_whatever_pillow_measures(monkeypatch, tmp_path):
    """PAD-1698: Pillow 12 measures a glyph's advance hinted (6.0), Pillow 10 unhinted (5.9375), and the pack carries
    those widths, so the goldens failed on a computer with the other Pillow. The bake rounds to whole pixels: a
    Pillow giving the unhinted fractions builds the same pack, byte for byte, as one giving whole pixels."""
    from PIL import ImageFont
    sid = IDS[0]
    real = ImageFont.FreeTypeFont.getlength
    monkeypatch.setattr(ImageFont.FreeTypeFont, "getlength",
                        lambda self, text, *a, **k: float(round(real(self, text, *a, **k))))
    hinted = machine_pack(sid, _scratch_copy(sid, tmp_path / "hinted"))
    for nudge in (-0.4375, 0.296875):                   # what Pillow 10.4 gives for ' ' and '#' at 28 px
        monkeypatch.setattr(ImageFont.FreeTypeFont, "getlength",
                            lambda self, text, *a, n=nudge, **k: float(round(real(self, text, *a, **k))) + n)
        assert machine_pack(sid, _scratch_copy(sid, tmp_path / str(nudge))) == hinted, nudge


def _scratch_copy(sid, where):
    md = str(where / "modes" / sid)
    ST.copy_into(sid, md, sid, "")
    return md


@pytest.mark.parametrize("sid", IDS)
def test_it_builds_for_the_machine(sid, tmp_path):
    from pinball_decryptor.core.video_mode import pays as P
    from pinball_decryptor.plugins.stern import video_mode_build as VMB
    md = str(tmp_path / "modes" / sid)
    doc = ST.copy_into(sid, md, sid, "")
    comp, _ = VMB.compile_for_machine(md, doc)
    assert comp.ok, comp.problems
    assert P.compile_pays(doc).problems == []
    assert len(comp.names["clips"]) == 3


# ---- copied into a project -------------------------------------------------------------------------------------
def test_copy_into_makes_it_that_mode_and_knows_its_placeholders(tmp_path):
    md = str(tmp_path / "modes" / "my-harbour")
    doc = ST.copy_into("night-harbour", md, "my-harbour", "My Harbour")
    assert (doc["id"], doc["title"]) == ("my-harbour", "My Harbour")
    assert not os.path.exists(os.path.join(md, "preview.png"))
    held = ST.placeholders(md, D.load(os.path.join(md, "video_mode.json")))
    n_pics = len(doc["assets"]["pictures"])
    assert held["starter"] == "night-harbour" and held["title"] == "Night Harbour"
    assert len(held["pictures"]) == n_pics and len(held["sounds"]) == len(doc["assets"]["sounds"])
    assert sorted(held["clips"]) == ["intro", "lost_clip", "won_clip"] and held["left"] == held["of"]
    # one picture swapped as Bring art in does: it drops off the list, the rest stay
    from PIL import Image
    src = str(tmp_path / "mine.png")
    Image.new("RGBA", (64, 64), (10, 200, 90, 255)).save(src)
    A.save_sprite(md, doc, "mine", A.import_art("picture", src))
    D.save(os.path.join(md, "video_mode.json"), doc)
    held = ST.placeholders(md, D.load(os.path.join(md, "video_mode.json")))
    assert "mine" not in held["pictures"] and len(held["pictures"]) == n_pics - 1
    # a mode that did not start from one has none
    assert ST.placeholders(md, D.new("x", "x")) is None


def _swap_every_picture(md, doc, tmp):
    """Every picture replaced by one of the person's own, through the same import Bring art in uses: a
    different drawing, a different size (scaled by 3/4), the same number of frames."""
    from PIL import Image, ImageOps
    for p in list(doc["assets"]["pictures"]):
        frames = A.load_frames(md, p)
        fw, fh = frames[0].size
        nw, nh = max(4, fw * 3 // 4), max(4, fh * 3 // 4)
        new = []
        for i, f in enumerate(frames):
            rgb = ImageOps.invert(f.convert("RGB")).resize((nw, nh))
            g = rgb.convert("RGBA")
            g.putalpha(f.getchannel("A").resize((nw, nh)))
            new.append(g)
        sheet = A.make_sheet(new)
        path = os.path.join(tmp, p["id"] + "_own.png")
        sheet.save(path)
        sp = A.from_sheet_grid(path, nw, nh, count=len(new)) if len(new) > 1 else A.import_art("picture", path)
        A.save_sprite(md, doc, p["id"], sp)
    return doc


def _arm_hash(pack, inputs):
    import test_video_mode_timeline as tt
    sh = tt._wsl_arm()
    if not sh:
        return None
    with tempfile.TemporaryDirectory(dir=HERE) as td:
        with open(os.path.join(td, "s.pack"), "wb") as f:
            f.write(pack)
        with open(os.path.join(td, "s.inputs"), "wb") as f:
            f.write(inputs)
        e, t = tt._wsl_path(eng.ENGINE), tt._wsl_path(td)
        script = ("set -e; O=$(mktemp -d); F='-std=gnu17 -O2 -marm -mfloat-abi=hard -fno-stack-protector'; "
                  "arm-linux-gnueabihf-gcc $F -c %(e)s/vm_engine.c -o $O/e.o; "
                  "arm-linux-gnueabihf-gcc -std=gnu17 -O2 -static -I%(e)s %(e)s/vm_cli.c %(e)s/vm_bot.c %(e)s/vm_dots.c $O/e.o -o $O/vmrun; "
                  "qemu-arm-static $O/vmrun %(t)s/s.pack --inputs %(t)s/s.inputs --max %(m)d --quiet | tail -1; rm -rf $O"
                  % {"e": e, "t": t, "m": MAX})
        r = subprocess.run(sh + [script], capture_output=True, text=True, timeout=600)
        assert r.returncode == 0, r.stdout[-500:] + r.stderr[-500:]
        return eng.end_of(r.stdout)["hash"]


@pytest.mark.parametrize("sid", IDS)
def test_art_swapped_it_still_passes_the_match_check(sid, tmp_path):
    md = str(tmp_path / "modes" / sid)
    doc = ST.copy_into(sid, md, sid, "")
    doc = _swap_every_picture(md, doc, str(tmp_path))
    assert D.check(doc) == []
    D.save(os.path.join(md, "video_mode.json"), doc)
    assert ST.placeholders(md, D.load(os.path.join(md, "video_mode.json")))["pictures"] == []
    pack = machine_pack(sid, md)
    assert pack != machine_pack(sid)                                # the art did change what is drawn
    rec = str(tmp_path / "bot.inputs")
    nat = eng.end_of(eng.run(eng.native(), pack, "--bot", "--record", rec, "--max", MAX).stdout)
    with open(rec, "rb") as f:
        inputs = f.read()
    wasm = eng.end_of(eng.run(eng.wasm(), pack, "--inputs", inputs, "--max", MAX).stdout)
    again = eng.end_of(eng.run(eng.native(), pack, "--inputs", inputs, "--max", MAX).stdout)
    assert nat["hash"] == wasm["hash"] == again["hash"] and nat["steps"] == wasm["steps"]
    if sid == IDS[0]:                                 # the machine's own build, once (it compiles the engine for ARM)
        arm = _arm_hash(pack, inputs)
        if arm is not None:
            assert arm == nat["hash"]


# ---- Save to a file ---------------------------------------------------------------------------------------------
def _project(path):
    os.makedirs(os.path.join(path, "modes"))
    with open(os.path.join(path, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD)}, f)
    return path


def test_a_starter_travels_in_save_to_a_file(tmp_path):
    from pinball_decryptor.core import game_file, modpack
    from pinball_decryptor.plugins.stern import mode_project as MP
    a, b = _project(str(tmp_path / "a")), _project(str(tmp_path / "b"))
    md = os.path.join(a, "modes", "star-hopper")
    ST.copy_into("star-hopper", md, "star-hopper", "My Hopper")
    os.makedirs(os.path.join(md, "machine"))                       # a build's output never travels
    with open(os.path.join(md, "machine", "vm_data.h"), "w") as f:
        f.write("/* made */")
    z = str(tmp_path / "modes.zip")
    assert MP.export_modes(a, z) == ["star-hopper"]
    assert modpack.modes_file_about(z)["names"] == ["My Hopper"]      # the Mod Pack tab names it
    assert game_file._mode_names(MP, a, ["star-hopper"]) == ["My Hopper"]
    rep = MP.import_modes(z, b)
    assert [(m.state, m.new_slug, m.name) for m in rep.modes] == [(MP.COPY_CARRIED, "star-hopper", "My Hopper")]
    mine = {os.path.relpath(os.path.join(r, n), md) for r, _, ns in os.walk(md) for n in ns if "machine" not in r}
    nb = os.path.join(b, "modes", "star-hopper")
    theirs = {os.path.relpath(os.path.join(r, n), nb) for r, _, ns in os.walk(nb) for n in ns}
    assert mine == theirs
    assert D.load(os.path.join(nb, "video_mode.json")) == D.load(os.path.join(md, "video_mode.json"))
    assert MP.share_conflicts(z, b) == ([], ["star-hopper"])        # the same, file for file
    shutil.copyfile(os.path.join(ST.folder("night-harbour"), "art", "boat.png"), os.path.join(nb, "art", "ship.png"))
    conflicts, same = MP.share_conflicts(z, b)
    assert [(c["slug"], c["here"], c["file"]) for c in conflicts] == [("star-hopper", "My Hopper", "My Hopper")]
    MP.import_modes(z, b)
    assert sorted(os.listdir(os.path.join(b, "modes"))) == ["star-hopper", "star-hopper_2"]


# ---- the Video modes tab ----------------------------------------------------------------------------------------
def test_the_tab_makes_one_from_a_starter_and_swaps_its_files(tmp_path):
    from tests.webui_harness import web_app
    project = _project(str(tmp_path / "proj"))
    with web_app(tmp_path, mfr="stern") as w:
        w.run(lambda: w.window.write_assets_var.set(project))
        w.drain()
        assert w.call("vmodes.refresh") is True
        assert [s["id"] for s in w.call("vmodes.starters")] == IDS
        assert [s["id"] for s in w.state("vmodes")["starters"]] == IDS
        slug = w.call("vmodes.new_mode", "Rooftop Brawl", None, "rooftop-showdown")
        assert slug == "rooftop-brawl"
        st = w.state("vmodes")
        assert st["slug"] == slug and st["title"] == "Rooftop Brawl"
        held = st["starter"]
        assert held["title"] == "Rooftop Showdown" and held["left"] == held["of"] and not held["dismissed"]
        assert {p["id"] for p in st["pictures"] if p["placeholder"]} == set(held["pictures"])
        md = os.path.join(project, "modes", slug)
        # a sound swapped: its id and settings kept, the file the person's, the old one gone
        mine = str(tmp_path / "my punch.wav")
        shutil.copyfile(os.path.join(ST.folder("star-hopper"), "sound", "laser.wav"), mine)
        assert w.call("vmodes.swap_file", "sounds", "punch", mine) is True
        doc = D.load(os.path.join(md, "video_mode.json"))
        snd = next(s for s in doc["assets"]["sounds"] if s["id"] == "punch")
        assert snd["file"] == "sound/punch.wav" and snd["role"] == "effect"
        assert "punch" not in w.state("vmodes")["starter"]["sounds"]
        # a clip swapped for a file of another name: the entry names the new file, the old file goes
        clip = str(tmp_path / "my intro.mov")
        shutil.copyfile(os.path.join(ST.folder("star-hopper"), "clips", "intro.mp4"), clip)
        assert w.call("vmodes.swap_file", "clips", "intro", clip) is True
        doc = D.load(os.path.join(md, "video_mode.json"))
        assert next(c for c in doc["assets"]["clips"] if c["id"] == "intro")["file"] == "clips/intro.mov"
        assert not os.path.exists(os.path.join(md, "clips", "intro.mp4"))
        assert "intro" not in w.state("vmodes")["starter"]["clips"]
        assert w.call("vmodes.swap_file", "clips", "no_such_clip", clip) is False
        # the note hidden, and Undo brings it back
        assert w.call("vmodes.starter_note", True) is True
        assert w.state("vmodes")["starter"]["dismissed"] is True
        w.call("vmodes.edit_undo")
        assert w.state("vmodes")["starter"]["dismissed"] is False
        # an empty one still: no starter
        assert w.call("vmodes.new_mode", "Blank one") == "blank-one"
        assert w.state("vmodes")["starter"] is None


# ---- looks of the example art (PAD-1757) -----------------------------------------------------------------------
def _frame_size(path, frames):
    from PIL import Image
    with Image.open(path) as im:
        return im.size, im.width // max(1, int(frames or 1))


@pytest.mark.parametrize("sid", IDS)
def test_every_starter_has_a_detailed_look_the_same_shape_as_the_drawn(sid):
    looks = next(c for c in ST.catalog() if c["id"] == sid)["looks"]
    assert [x["id"] for x in looks] == ["simple", "detailed"] and all(os.path.isfile(x["preview"]) for x in looks)
    folder = ST.folder(sid)
    base = os.path.join(folder, "looks", "detailed")
    with open(os.path.join(base, "look.json"), encoding="utf-8") as f:
        m = json.load(f)
    doc = D.load(doc_path(sid))
    pics = {p["id"]: p for p in doc["assets"]["pictures"]}
    assert m["pictures"] and set(m["pictures"]) <= set(pics)
    for pid, rel in m["pictures"].items():          # the same size and frames: the same hitboxes and runs
        mine = _frame_size(os.path.join(base, *rel.split("/")), pics[pid].get("frames"))
        drawn = _frame_size(os.path.join(folder, *pics[pid]["file"].split("/")), pics[pid].get("frames"))
        assert mine == drawn, (pid, mine, drawn)
    assert set(m["clips"]) == {c["id"] for c in doc["assets"]["clips"]}
    assert all(os.path.isfile(os.path.join(base, *r.split("/"))) for r in m["clips"].values())
    size = sum(os.path.getsize(os.path.join(r, n)) for r, _, ns in os.walk(base) for n in ns)
    assert size < 3_500_000, size


@pytest.mark.parametrize("sid", IDS)
def test_golden_win_in_the_detailed_look(sid, tmp_path):
    md = str(tmp_path / "modes" / sid)
    doc = ST.copy_into(sid, md, sid, "", "detailed")
    st = doc["editor"]["starter"]
    assert st["look"] == "detailed" and set(st["looks"]) == {"simple", "detailed"}
    assert any(p["file"].startswith("detailed/") for p in doc["assets"]["pictures"])
    g = gold()[sid]
    end = eng.end_of(eng.run(eng.native(), machine_pack(sid, md), "--inputs", inputs_of(sid), "--max", MAX).stdout)
    assert (end["outcome"], end["hash"], int(end["steps"])) == (WON, g["hash"], g["steps"])


def test_switching_looks_keeps_the_persons_own_art(tmp_path):
    from PIL import Image
    md = str(tmp_path / "modes" / "lake")
    doc = ST.copy_into("lakeside-gallery", md, "lake", "Lake")
    held = ST.placeholders(md, doc)
    of = held["of"]
    assert held["look"] == "simple" and [x["id"] for x in held["looks"]] == ["simple", "detailed"]
    assert held["left"] == of                        # the other look's files are not counted twice
    simple = {p["id"]: p["file"] for p in doc["assets"]["pictures"]}
    n = ST.switch_look(doc, md, "detailed")
    m = doc["editor"]["starter"]["looks"]["detailed"]
    assert n == len(m["pictures"]) + len(m["clips"])
    assert {p["id"]: p["file"] for p in doc["assets"]["pictures"] if p["id"] in m["pictures"]} == m["pictures"]
    held = ST.placeholders(md, doc)
    assert held["look"] == "detailed" and held["of"] == of and held["left"] == of
    # one swapped for the person's own: back in Simple it stays theirs, the rest go back
    src = str(tmp_path / "boat.png")
    Image.new("RGBA", (100, 72), (200, 30, 90, 255)).save(src)
    A.save_sprite(md, doc, "boat_far", A.import_art("picture", src))
    own = next(p["file"] for p in doc["assets"]["pictures"] if p["id"] == "boat_far")
    assert ST.switch_look(doc, md, "simple") == n - 1
    now = {p["id"]: p["file"] for p in doc["assets"]["pictures"]}
    assert now["boat_far"] == own and all(now[k] == v for k, v in simple.items() if k != "boat_far")
    assert ST.placeholders(md, doc)["left"] == of - 1
    assert ST.switch_look(doc, md, "no-such-look") is None
    # a mode made before looks: no switch
    old = ST.copy_into("lakeside-gallery", str(tmp_path / "modes" / "old"), "old", "Old")
    old["editor"]["starter"].pop("looks")
    assert ST.switch_look(old, str(tmp_path / "modes" / "old"), "detailed") is None


def test_the_tab_switches_the_look_and_undo_takes_it_back(tmp_path):
    from tests.webui_harness import web_app
    project = _project(str(tmp_path / "proj"))
    with web_app(tmp_path, mfr="stern") as w:
        w.run(lambda: w.window.write_assets_var.set(project))
        w.drain()
        assert w.call("vmodes.refresh") is True
        assert all(len(s["looks"]) == 2 for s in w.state("vmodes")["starters"])
        slug = w.call("vmodes.new_mode", "Moon", None, "wolf-moon", "detailed")
        md = os.path.join(project, "modes", slug)
        files = lambda: {p["id"]: p["file"] for p in D.load(os.path.join(md, "video_mode.json"))["assets"]["pictures"]}
        assert w.state("vmodes")["starter"]["look"] == "detailed" and files()["night"].startswith("detailed/")
        assert w.call("vmodes.starter_look", "simple") is True
        assert w.state("vmodes")["starter"]["look"] == "simple" and files()["night"] == "art/night.png"
        w.call("vmodes.edit_undo")
        assert w.state("vmodes")["starter"]["look"] == "detailed" and files()["night"].startswith("detailed/")
        assert w.call("vmodes.starter_look", "nope") is False


# ---- regenerating the frozen runs -----------------------------------------------------------------------------
def planned(sid, pack):
    """The winning buttons of a starter the bot plays badly, or None for the bot's own. The bot plays a rule-card
    phase by pressing Action ten times a second: Lakeside Gallery's 20 shots are gone in two seconds and nothing is
    hit, so its recording is a planned play (scripts/planned_play.py), leading the boats: one miss into the
    horizon, the accuracy bonus, and a shot kept back for the golden prize boat (PAD-1757)."""
    if sid != "lakeside-gallery":
        return None
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import make_video_mode_starters as MS
    import planned_play as PP
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "m.pack")
        with open(p, "wb") as f:
            f.write(pack)
        return PP.aimed_shots(eng.native(), p, D.load(doc_path(sid)), None, MS.LG_LAUNCH, MS.LG_SHOT_SPEED,
                              misses=1, spare=1)


def regenerate():
    os.makedirs(DATA, exist_ok=True)
    out = {}
    for sid in IDS:
        pack = machine_pack(sid)
        rec = os.path.join(DATA, sid + "_bot.inputs")
        plan = planned(sid, pack)
        if plan is None:
            r = eng.run(eng.native(), pack, "--bot", "--record", rec, "--max", MAX).stdout
        else:
            with open(rec, "wb") as f:
                f.write(plan)
            r = eng.run(eng.native(), pack, "--inputs", rec, "--max", MAX).stdout
        end = eng.end_of(r)
        assert end["outcome"] == WON, (sid, end)
        evs = events(r)
        starts = [e[0] for e in evs if e[1] == 3]                   # phase starts
        ends = [e[0] for e in evs if e[1] in (4, 5)]
        shot = (starts[1] + ends[1]) // 2 if len(starts) > 1 else (starts[0] + ends[0]) // 2
        out[sid] = {"hash": end["hash"], "steps": int(end["steps"]), "score": int(end["score"]),
                    "shot_step": shot}
        print(sid, out[sid])
    with open(GOLD, "w", encoding="utf-8", newline="\n") as f:
        json.dump(out, f, indent=1)
        f.write("\n")


if __name__ == "__main__":
    if "--regenerate" in sys.argv:
        regenerate()
