"""PAD-1660: a video mode on the machine - built into a code mode of its own, carried by Write, Try it and the card's
pad_modes.zip, and played by the runtime (tools/spike2_emu/modes/sdk/vm_runtime.h) start to finish.

The desk tests compile the generated mode with the desk harness (examples/desk_harness.c) and need a C compiler; the
native engine (vmrun) gives the hash a replay must end on."""
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from pinball_decryptor.plugins.stern import code_modes as CM  # noqa: E402
from pinball_decryptor.plugins.stern import gfx_set  # noqa: E402
from pinball_decryptor.plugins.stern import mode_project as MP  # noqa: E402
from pinball_decryptor.plugins.stern import mode_write as MW  # noqa: E402
from pinball_decryptor.plugins.stern import video_mode_build as VMB  # noqa: E402

SDK = ROOT / "tools" / "spike2_emu" / "modes" / "sdk"
SLUG = "night_harbour"


def _project(tmp_path, slugs=(SLUG,)):
    import vm_demo_art
    proj = tmp_path / "proj"
    for s in slugs:
        md = proj / "modes" / s
        md.mkdir(parents=True)
        vm_demo_art.make_mode(str(md))
    return proj


def test_build_writes_the_code_mode(tmp_path):
    proj = _project(tmp_path)
    assert VMB.video_slugs(str(proj)) == [SLUG]
    assert MW.code_modes(str(proj)) == [SLUG]                    # the change scan names it before its first build
    assert VMB.refresh(str(proj)) == [SLUG]
    md = proj / "modes" / SLUG
    src = (md / (SLUG + ".c")).read_text(encoding="utf-8")
    assert VMB.GENERATED_MARK in src and '#define VM_FOLDER "night_harbour"' in src
    assert '#include "machine/vm_engine.c"' in src and '#include "vm_runtime.h"' in src
    data = (md / "machine" / "vm_data.h").read_text(encoding="utf-8")
    assert "VM_PACK[]" in data and "#define VM_SEED 1u" in data and "#define VM_NCLIPS 3" in data
    for n in VMB.ENGINE_FILES:
        assert (md / "machine" / n).is_file()
    # its assets: the machine's sound files (placeholders: no media made), no screen, clips only with files
    spec = CM.load(str(proj), SLUG)
    assert spec.name == "NIGHT HARBOUR" and spec.screen is False
    assert CM.validate(spec, str(md)) == []
    assert spec.music.startswith("machine/") and all(v["wav"].startswith("machine/") for v in spec.calls.values())
    assert spec.clip_list() == []                                 # no clip files were made
    # the picture set: each picture as "a<index>", each font sheet as "a<atlas>"
    got = gfx_set.read((md / "machine" / (SLUG + ".padgfx")).read_bytes())
    names = [p["name"] for p in got["pictures"]]
    stamp = json.loads((md / "machine" / VMB.STAMP).read_text(encoding="utf-8"))
    # the prompt font first (PAD-1835: on every card, for the play's total at its end, banner or not), then the art,
    # then the engine's font sheets
    assert names[0] == VMB.PROMPT_FONT and [f["name"] for f in got["fonts"]] == [VMB.PROMPT_FONT]
    assert {ord(c) for c in "TOTAL 0123456789,"} <= set(got["fonts"][0]["glyphs"])
    assert names[1:11] == ["a%d" % i for i in range(10)] and "a1000" in names and "a1001" in names
    assert stamp["pictures"] == len(names) - 1 and stamp["version"] == VMB.BUILD_VERSION   # the art and sheets
    assert "#define VM_OP_WAIT_BANNER 0" in data
    # PAD-1801: its HUD object (title, SHOOT THE SCOOP, its badge), kept off the progress panel
    assert spec.hud == {"title": "NIGHT HARBOUR", "line": "SHOOT THE SCOOP", "timer": {"label": "NIGHT HARBOUR", "words": "VIDEO MODE LIT"},
                        "progress": False}
    # a code mode to every route; the set goes beside mode.so; the Modes tab lists it as the video mode it is
    assert SLUG in CM.code_slugs(str(proj))
    from pinball_decryptor.plugins.stern import mode_tryit as MT
    assert MT.list_all(str(proj)) == [(SLUG, "video", "NIGHT HARBOUR")]
    assert VMB.set_files(str(proj), SLUG) == [(SLUG + ".padgfx", str(md / "machine" / (SLUG + ".padgfx")))]
    # nothing changed: nothing written; the document changed: built again
    assert VMB.refresh(str(proj)) == []
    # PAD-1801: the banner asked for: the prompt font goes first in the set (on the GPU before the art)
    doc_path = md / "video_mode.json"
    d = json.loads(doc_path.read_text(encoding="utf-8"))
    d.setdefault("operator", {})["wait_banner"] = True
    doc_path.write_text(json.dumps(d), encoding="utf-8")
    assert VMB.refresh(str(proj)) == [SLUG]
    assert "#define VM_OP_WAIT_BANNER 1" in (md / "machine" / "vm_data.h").read_text(encoding="utf-8")
    got = gfx_set.read((md / "machine" / (SLUG + ".padgfx")).read_bytes())
    names = [p["name"] for p in got["pictures"]]
    assert names[0] == VMB.PROMPT_FONT and [f["name"] for f in got["fonts"]] == [VMB.PROMPT_FONT]
    assert got["fonts"][0]["picture"] == 0 and {ord(c) for c in "SHOOT THE SCOOP"} <= set(got["fonts"][0]["glyphs"])
    assert names[1:11] == ["a%d" % i for i in range(10)]
    doc = json.loads((md / "video_mode.json").read_text(encoding="utf-8"))
    doc["title"] = "Night Harbour Two"
    (md / "video_mode.json").write_text(json.dumps(doc), encoding="utf-8")
    assert VMB.refresh(str(proj)) == [SLUG]
    assert '"NIGHT HARBOUR TWO"' in (md / (SLUG + ".c")).read_text(encoding="utf-8")


def test_clips_with_files_are_carried_by_cue(tmp_path):
    proj = _project(tmp_path)
    md = proj / "modes" / SLUG
    (md / "clips").mkdir()
    (md / "clips" / "won.mp4").write_bytes(b"not really a film")
    VMB.refresh(str(proj))
    spec = CM.load(str(proj), SLUG)
    assert spec.clip_list() == [("v1", "clips/won.mp4")]          # the engine's clip 1; never the auto-played cues
    data = (md / "machine" / "vm_data.h").read_text(encoding="utf-8")
    assert 'VM_CLIP_CUES[3] = { "", "v1", "" }' in data


def test_one_engine_in_a_project_of_two(tmp_path):
    proj = _project(tmp_path, (SLUG, "second_one"))
    assert sorted(VMB.refresh(str(proj))) == ["night_harbour", "second_one"]
    a = (proj / "modes" / SLUG / (SLUG + ".c")).read_text(encoding="utf-8")
    b = (proj / "modes" / "second_one" / "second_one.c").read_text(encoding="utf-8")
    assert '"machine/vm_engine.c"' in a and '"machine/vm_engine.h"' in b   # one copy of the engine in mode.so


def test_a_broken_video_mode_is_reported_by_write(tmp_path):
    proj = _project(tmp_path)
    (proj / "modes" / SLUG / "video_mode.json").write_text("{ not json", encoding="utf-8")
    with pytest.raises(CM.CodeModeError, match="night_harbour"):
        VMB.refresh(str(proj))
    with pytest.raises(MW.ModeWriteError, match="night_harbour"):
        MW.code_mode_list(str(proj))


def test_write_refuses_a_video_mode_where_it_cannot_play(tmp_path):
    """PAD-1672: Write and Try it (code_plan) refuse a video mode for a build that cannot play one, with the title's
    reason; every newest Spike 2 build can, an older one without the screen game's sites cannot, and on Spike 3 every
    rig-proven build can (PAD-1728) and Transformers cannot."""
    proj = _project(tmp_path)
    code = MW.code_mode_list(str(proj))
    old = MP.profile_from_port(str(SDK / "ports" / "godzilla_pro-1.15.port"))
    assert not old.can("video") and "Godzilla Pro 1.15" in old.why_not("video")
    with pytest.raises(MW.ModeWriteError, match=r"video mode night_harbour cannot go on this card: The app has not "
                                                r"found how Godzilla Pro 1\.15 keeps the ball"):
        MW.code_plan(str(proj), object(), code, str(tmp_path / "tree"), old)
    assert MP.profile_from_port(str(SDK / "ports" / "godzilla_pro-1.16.port")).can("video")
    s3 = MP.profile_from_port(str(SDK / "ports" / "spike3" / "transformers_mtmte_le-0.96.port"))   # PAD-1728
    assert "Transformers LE 0.96 (Spike 3)" in s3.why_not("video")
    assert MP.profile_from_port(str(SDK / "ports" / "spike3" / "fallout_le-0.82.port")).can("video")
    newest = {}
    for port in sorted((SDK / "ports").glob("*.port")):
        game, ver = port.stem.rsplit("-", 1)
        if game not in newest or tuple(map(int, ver.split("."))) > tuple(map(int, newest[game][0].split("."))):
            newest[game] = (ver, port)
    assert len(newest) >= 53
    assert [g for g, (_v, port) in newest.items() if not MP.profile_from_port(str(port)).can("video")] == []


def test_card_bundle_carries_the_source_not_the_build(tmp_path):
    proj = _project(tmp_path)
    z = tmp_path / "pad_modes.zip"
    assert MP.export_modes(str(proj), str(z)) == [SLUG]             # carried before its first build too
    VMB.refresh(str(proj))
    MP.export_modes(str(proj), str(z))
    names = zipfile.ZipFile(z).namelist()
    assert "modes/night_harbour/video_mode.json" in names
    assert any(n.startswith("modes/night_harbour/art/") for n in names)
    assert not any("/machine/" in n for n in names)                 # made again from the source


def test_runtime_header_rules():
    """The runtime keeps the mode rules: no malloc, no blocking, everything static; every outside end clean."""
    txt = (SDK / "vm_runtime.h").read_text(encoding="utf-8")
    assert not re.search(r"\b(malloc|calloc|free|sleep|usleep|fopen)\s*\(", txt)
    for why in ("the game ended the mode", "the game is over", "the game took its wait back", "the ball ended"):
        assert why in txt
    fin = txt[txt.index("static void vmr_finish"):txt.index("static void vmr_read_replay")]
    for call in ("vm_sound_end", "pm_clip_stop", "pm_gfx_clear", "pm_gfx_cover(0, 0)", "pm_gfx_free", "pm_screen_game(0)",
                 "pm_end()"):
        assert call in fin


# ---- the desk: the runtime itself, compiled for this PC against the desk harness -------------------------------------
def _cc():
    for c in ("gcc", "cc", "clang"):
        if shutil.which(c):
            return c
    return None


@pytest.fixture(scope="module")
def desk(tmp_path_factory):
    cc = _cc()
    if not cc or os.name == "nt" or sys.platform == "darwin":
        pytest.skip("the desk harness builds with a Linux C compiler (an ELF linker: __start_pm_modes)")
    from pinball_decryptor.core.video_mode import harness as Hs
    tmp = tmp_path_factory.mktemp("pad1660")
    proj = _project(tmp)
    VMB.refresh(str(proj))
    md = proj / "modes" / SLUG
    exe = tmp / "desk"
    r = subprocess.run([cc, "-std=gnu17", "-O1", "-Wall", "-Wno-unused-parameter", "-I", str(SDK), "-o", str(exe),
                        str(SDK / "examples" / "desk_harness.c"), str(md / (SLUG + ".c"))],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-3000:]
    from pinball_decryptor.core.video_mode import document as D
    comp, _ = VMB.compile_for_machine(str(md), D.load(str(md / "video_mode.json")))
    pack = tmp / "nh.pack"
    pack.write_bytes(comp.pack)
    vmrun = Hs.native_runner(str(tmp / "vmrun"))
    if not vmrun:
        pytest.skip("no native engine build here")
    dump = tmp / "dump"
    dump.mkdir()
    # PAD-1801: the same mode with the waiting banner asked for (operator.wait_banner)
    bmd = tmp / "banner" / SLUG
    shutil.copytree(str(md / "machine"), str(bmd / "machine"))
    shutil.copy(str(md / (SLUG + ".c")), str(bmd / (SLUG + ".c")))
    vd = bmd / "machine" / "vm_data.h"
    vd.write_text(vd.read_text(encoding="utf-8").replace("#define VM_OP_WAIT_BANNER 0", "#define VM_OP_WAIT_BANNER 1"),
                  encoding="utf-8")
    r = subprocess.run([cc, "-std=gnu17", "-O1", "-Wall", "-Wno-unused-parameter", "-I", str(SDK), "-o",
                        str(tmp / "desk_banner"), str(SDK / "examples" / "desk_harness.c"), str(bmd / (SLUG + ".c"))],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-3000:]
    return {"exe": str(exe), "banner_exe": str(tmp / "desk_banner"), "pack": str(pack), "vmrun": vmrun, "dump": dump,
            "tmp": tmp}


def _run(desk, *args, env=None, exe="exe"):
    env = dict(os.environ, HARNESS_DUMP=str(desk["dump"]), **(env or {}))
    # PAD-1785: the ball waits in the shooter lane (a play begun with it rolling waits for it: the tests below)
    return subprocess.run([desk[exe], "new_game", "secs", "1", "lane", "1"] + [str(a) for a in args], capture_output=True,
                          text=True, timeout=300, env=env, cwd=str(desk["tmp"])).stdout


def test_desk_replay_ends_on_the_native_hash(desk):
    rec = desk["tmp"] / "bot.inputs"
    out = subprocess.run(desk["vmrun"] + [desk["pack"], "--bot", "--record", str(rec), "--seed", "1", "--max", "20000"],
                         capture_output=True, text=True, check=True).stdout
    native = [x for x in out.splitlines() if x.startswith("END")][-1]
    want = dict(kv.split("=") for kv in native.split()[1:])
    assert want["outcome"] == "1"
    shutil.copy(rec, desk["dump"] / "night_harbour.inputs")
    (desk["dump"] / "night_harbour.replay").write_text("seed 1 level 0 offset 0\n")
    (desk["dump"] / "night_harbour.holds").write_text("300\n")
    try:
        log = _run(desk, "trigger", "night_harbour.start", "secs", 10, "trigger", "night_harbour.go", "secs", 90)
    finally:
        for n in ("night_harbour.replay", "night_harbour.inputs", "night_harbour.holds"):
            (desk["dump"] / n).unlink()
    assert "held at step 300" in log and "goes on from step 300" in log
    m = re.search(r"END steps=(\d+) hash=(\w+) outcome=(-?\d+) score=(-?\d+) \(won\)", log)
    assert m, log[-2000:]
    assert (m.group(1), m.group(2), m.group(3), m.group(4)) == (want["steps"], want["hash"], want["outcome"], want["score"])
    assert "SCREENGAME OFF 1f NIGHT HARBOUR (the mode left it)" in log and "GFX CLEAR" in log and "GFX FREE 1" in log


def test_desk_live_play_reads_the_buttons_and_ends_by_itself(desk):
    log = _run(desk, "trigger", "night_harbour.start", "secs", 3, "tap", "action", 150, "tap", "left", 100, "secs", 120)
    assert "SCREENGAME ON 1f NIGHT HARBOUR" in log and "GFX LOAD night_harbour.padgfx" in log
    assert re.search(r"step \d+ buttons --A", log) and re.search(r"step \d+ buttons L--", log)
    assert re.search(r"END steps=\d+ hash=\w+ outcome=[01] score=\d+ \((won|lost)\)", log)
    assert "the game has its ball, flippers and buttons back" in log
    assert "GFX COVER 0" in log.split("END steps=")[1]


def test_desk_start_plays_action_on_a_cabinet_without_one(desk):
    """PAD-1672: The Beatles, Iron Maiden, Jurassic Park The Pin and Star Wars ELG have no Action button: Start plays its
    part in a video mode (a screen game hides Start from the game too)."""
    log = _run(desk, "trigger", "night_harbour.start", "secs", 3, "tap", "start", 150, "tap", "action", 150, "secs", 2,
               env={"HARNESS_NO_ACTION": "1"})
    assert "this cabinet has no Action button: Start plays its part" in log
    assert re.search(r"step \d+ buttons --A", log)
    with_action = _run(desk, "trigger", "night_harbour.start", "secs", 3, "tap", "start", 150, "secs", 2)
    assert "Start plays its part" not in with_action and not re.search(r"step \d+ buttons --A", with_action)


@pytest.mark.parametrize("how, why", [("tilt", "the game took its wait back"), ("ball_end", "the ball ended"),
                                      ("game_over", "the game is over"),
                                      ("service", "the service menu was opened")])
def test_desk_ended_from_outside_cleans_up(desk, how, why):
    log = _run(desk, "trigger", "night_harbour.start", "secs", 6, how, "secs", 2)
    tail = log.split(">> %s" % how)[1] if (">> %s" % how) in log else log
    assert "ended - " + why in tail
    for want in ("GFX CLEAR", "GFX COVER 0", "GFX FREE 1", "SCREENGAME OFF"):
        assert want in tail, (want, tail[-1500:])


# ---- PAD-1785 + PAD-1801: started with the ball rolling, it is only LIT (David's Godzilla LE: a mystery award at the
# maser started a play that waited for the scoop with his other modes paused, the game's modes blocked and a ball save
# going. He wants it to say video mode is lit, the game played as normal, and the play started when he hits the
# scoop.) The scoop's inserts run a light pattern of their own and (Godzilla) the mode's HUD object is up while it is
# lit, all of it gone the moment the play starts. ----

PAINTS = {"HARNESS_PLACES": "1", "HARNESS_PAINT_LOG": "1"}
SCOOPS = ["SCOOP BB-BATTLE", "SCOOP BB-GODZILLA PWR UP", "SCOOP BB-SUMMON ALLY", "SCOOP BB MECHA SPOT"]


def _before(log, mark):
    assert mark in log, log[-2500:]
    return log.split(mark)[0], log.split(mark, 1)[1]


def test_desk_mid_ball_it_is_lit_and_the_game_plays_on_until_the_scoop(desk):
    log = _run(desk, "lane", 0, "trigger", "night_harbour.start", "secs", 3, "scoop", "secs", 3)
    head, tail = _before(log, ">> scoop")
    assert "vm night_harbour: lit (Start mode now) for player 1, x1 in - the game plays on as normal" in head, head[-2500:]
    for nothing in ("SCREENGAME", "BALL SAVE", "vm night_harbour: begins", "the play starts"):
        assert nothing not in head, nothing             # nothing of it runs: flippers, modes and drains the game's
    assert re.search(r"SCOOP ball held for the lit mode \w", tail), tail[-2000:]
    assert "vm night_harbour: the ball is in the scoop" in tail
    assert "vm night_harbour: begins (lit, the ball in the scoop)" in tail and "SCREENGAME ON" in tail
    assert re.search(r"vm night_harbour: the play starts \d+ ms after it began - screen game bits 0x\w+, the ball "
                     r"held in the scoop", tail), tail[-2000:]


def test_desk_mid_ball_a_ball_in_the_shooter_lane_leaves_it_lit(desk):
    log = _run(desk, "lane", 0, "trigger", "night_harbour.start", "secs", 2, "lane", 1, "secs", 3)
    assert "vm night_harbour: lit (" in log, log[-2500:]
    assert "vm night_harbour: begins" not in log and "SCREENGAME" not in log and "BALL SAVE" not in log


def test_desk_mid_ball_it_stays_lit_through_the_balls_end(desk):
    log = _run(desk, "lane", 0, "trigger", "night_harbour.start", "secs", 2, "ball_end", "secs", 2, "lane", 0, "secs", 1,
               "scoop", "secs", 2, env=PAINTS)
    head, tail = _before(log, ">> scoop")
    assert "no longer lit" not in head and "the scoop cue ends" not in head
    assert "PAINT" in head.split("ball_end", 1)[1]                   # still lit on the next ball
    assert "vm night_harbour: begins (lit, the ball in the scoop)" in tail, tail[-2000:]


def test_desk_mid_ball_in_a_multiball_it_starts_at_the_scoop_when_one_ball_is_left(desk):
    log = _run(desk, "lane", 0, "balls", 2, "trigger", "night_harbour.start", "secs", 2, "scoop", "secs", 2,
               "balls", 1, "secs", 2, "scoop", "secs", 2, env=PAINTS)
    head, tail = _before(log, ">> balls in play 1")
    assert "vm night_harbour: lit (" in head, head[-2500:]
    for nothing in ("vm night_harbour: begins", "SCOOP ball held", "PAINT", "BALL SAVE", "SCREENGAME"):
        assert nothing not in head.split(">> balls in play 2", 1)[1], nothing
    assert "PAINT" in tail and "vm night_harbour: begins (lit, the ball in the scoop)" in tail


def test_desk_while_it_is_lit_the_scoop_runs_its_pattern_and_the_hud_object_is_up(desk):
    log = _run(desk, "lane", 0, "trigger", "night_harbour.start", "secs", 3, "scoop", "secs", 3, env=PAINTS)
    head, tail = _before(log, ">> scoop")
    assert re.search(r"vm night_harbour: while it is lit: 4 scoop insert\(s\) run its light pattern: "
                     + ",".join(SCOOPS) + r"; its HUD object shows; no banner \(the mode did not ask for one\)",
                     head), head[-2500:]
    paints = re.findall(r"PAINT (.+?) (\w{6}) ", head)
    assert {n for n, _c in paints} == set(SCOOPS)
    lit = [n for n, c in paints if c == "00beff"]                     # the chase: one insert at a time, in turn
    assert lit[:8] == SCOOPS * 2, lit[:8]
    assert ("SCOOP BB-BATTLE", "ffffff") in paints                    # then two flashes of them all
    assert "GFXTEXT" not in log and "GFX COVER" not in head            # no banner: the game's screen as it is
    assert "SHOW PadMode_night_harbour_Hud 1" in head
    assert "vm night_harbour: its HUD object is up while it is lit" in head
    end = tail.index("vm night_harbour: the scoop cue ends - the play starts")
    assert end < tail.index("vm night_harbour: the play starts ")
    assert "SHOW PadMode_night_harbour_Hud 0" in tail[:end]
    assert "LAMP OFF SCOOP BB-BATTLE" in tail[:end]                   # the game has its inserts back
    assert "PAINT" not in tail[end:]


def test_desk_its_lit_reminder_waits_while_something_else_has_the_middle(desk):
    """PAD-1886 (David's Godzilla, 2026-12-03: GODZILLA: TORPEDO BAY / SHOOT THE SCOOP stacked on a note of ours and
    the game's TAIL WHIPS award; one text at a time): while a display of the game's has the screen the HUD object's
    title and line are blank, its VIDEO MODE LIT badge stays; they come back once it is gone."""
    log = _run(desk, "lane", 0, "trigger", "night_harbour.start", "secs", 2, "covered", 1, "secs", 1, "covered", 0,
               "secs", 1)
    lit, rest = _before(log, ">> covered 1")
    under, back = _before(rest, ">> covered 0")
    assert "WORDS PadMode_night_harbour_Hud_Title: NIGHT HARBOUR" in lit
    assert "WORDS PadMode_night_harbour_Hud_Line: SHOOT THE SCOOP" in lit
    assert "WORDS PadMode_night_harbour_Hud_Title:  " in under and "WORDS PadMode_night_harbour_Hud_Line:  " in under
    assert "vm night_harbour: its HUD's lines wait - something else has the middle of the screen" in under
    assert "SHOW PadMode_night_harbour_Hud 0" not in under             # the badge on the left edge stays
    assert "WORDS PadMode_night_harbour_Hud_Title: NIGHT HARBOUR" in back
    assert "vm night_harbour: its HUD's lines are back - the middle of the screen is free" in back


def test_desk_the_hud_object_is_hidden_until_it_is_lit(desk):
    log = _run(desk, "lane", 0, "secs", 2, "trigger", "night_harbour.start", "secs", 2)
    before = log.split("vm night_harbour: lit (", 1)[0]
    assert "SHOW PadMode_night_harbour_Hud 0" in before and "SHOW PadMode_night_harbour_Hud 1" not in before
    assert "SHOW PadMode_night_harbour_Hud.PadMode_night_harbour_Hud_Timer2 0" in before


def test_desk_no_banner_while_it_is_only_lit(desk):
    """Nothing of ours draws on the game's screen while the mode is only lit, even when its maker ticked the banner."""
    log = _run(desk, "lane", 0, "trigger", "night_harbour.start", "secs", 3, "scoop", "secs", 3, exe="banner_exe")
    head, tail = _before(log, ">> scoop")
    assert "no banner while it is only lit" in head, head[-2500:]
    assert "GFXTEXT" not in head and "GFX COVER" not in head
    assert "vm night_harbour: begins (lit, the ball in the scoop)" in tail


def test_desk_the_cue_hides_for_another_player_and_ends_with_the_game(desk):
    log = _run(desk, "lane", 0, "trigger", "night_harbour.start", "secs", 2, "player", 2, "secs", 2, "player", 1,
               "secs", 2, "game_over", "secs", 1, env=PAINTS)
    _head, rest = _before(log, "vm night_harbour: the scoop cue ends - another player is up")
    away, back = _before(rest, "vm night_harbour: while it is lit:")              # player 1 again: lit again
    assert "PAINT" not in away and "SHOW PadMode_night_harbour_Hud 1" not in away
    assert "PAINT" in back
    assert "vm night_harbour: the scoop cue ends - the game is over" in back
    assert "vm night_harbour: no longer lit - the game is over" in back
    assert "PAINT" not in back.split("no longer lit", 1)[1]


def test_desk_no_cue_when_the_ball_is_already_held(desk):
    log = _run(desk, "trigger", "night_harbour.start", "secs", 2, env=PAINTS)
    assert "vm night_harbour: the play starts" in log, log[-2000:]
    assert "lit (" not in log
    assert "run its light pattern" not in log and "PAINT" not in log and "SHOW PadMode_night_harbour_Hud 1" not in log
