"""PAD-1835: two things David saw on his Godzilla (Heisei v1.99D) in GODZILLA: TORPEDO BAY.

- The game's own scoop award clip took the one video surface 65 ms into the play's opening clip, and the play showed
  black for 3 s waiting for a clip that would never begin. A clip of ours the game takes in its first second is played
  again at once, once (pm_clip_taken says when); taken later, or again, it counts as ended at once.
- At its end the play now holds its last frame for VMR_TOTAL_MS with the points it paid over it ("TOTAL" and the
  number with commas) before the game has its screen back.

The desk tests compile the generated mode with the desk harness (examples/desk_harness.c) and need a Linux C compiler."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from pinball_decryptor.plugins.stern import video_mode_build as VMB  # noqa: E402

SDK = ROOT / "tools" / "spike2_emu" / "modes" / "sdk"
SLUG = "night_harbour"
RT = (SDK / "vm_runtime.h").read_text(encoding="utf-8")


def test_runtime_plays_a_taken_clip_again_once_and_shows_the_total():
    clip = RT[RT.index("static uint32_t vmr_clip_bit"):RT.index("static void vmr_events")]
    assert "pm_clip_taken() != vmr_clip_taken" in clip and "VMR_CLIP_AGAIN_MS" in clip and "vmr_clip_again = 1" in clip
    assert clip.index("pm_clip_taken()") < clip.index("pm_clip_playing()")    # a taken clip is never waited for
    tick = RT[RT.index("static void vmr_tick"):RT.index("static void vmr_init")]
    assert "vmr_total_at = " in tick and "VMR_TOTAL_MS" in tick and "vmr_finish(vmr_total_why)" in tick
    # the outside ends (ball end, tilt, game over, service menu) still come first while the total is up
    assert tick.index('vmr_finish("the game is over")') < tick.index("if (vmr_total_at)")
    assert "unsigned pm_clip_taken(void);" in (SDK / "pad_mode.h").read_text(encoding="utf-8")
    assert "clip_taken++" in (SDK / "pad_mode_runtime.c").read_text(encoding="utf-8")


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
    import vm_demo_art
    tmp = tmp_path_factory.mktemp("pad1835")
    md = tmp / "proj" / "modes" / SLUG
    md.mkdir(parents=True)
    vm_demo_art.make_mode(str(md))
    VMB.refresh(str(tmp / "proj"))
    # its three clips (intro, won, lost) carried by the card, as a card whose clips have files carries them
    vd = md / "machine" / "vm_data.h"
    data = vd.read_text(encoding="utf-8")
    m = re.search(r'VM_CLIP_CUES\[3\] = \{[^}]*\}', data)
    assert m, data[:2000]
    vd.write_text(data.replace(m.group(0), 'VM_CLIP_CUES[3] = { "v0", "v1", "v2" }'), encoding="utf-8")
    dump = tmp / "dump"
    dump.mkdir()
    (dump / (SLUG + ".assets")).write_text("name NIGHT HARBOUR\nclip v0 NH_V0\nclip v1 NH_V1\nclip v2 NH_V2\n",
                                           encoding="utf-8")
    exe = tmp / "desk"
    r = subprocess.run([cc, "-std=gnu17", "-O1", "-Wall", "-Wno-unused-parameter", "-I", str(SDK), "-o", str(exe),
                        str(SDK / "examples" / "desk_harness.c"), str(md / (SLUG + ".c"))], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-3000:]
    return {"exe": str(exe), "dump": str(dump), "tmp": str(tmp)}


def _run(desk, *args):
    env = dict(os.environ, HARNESS_DUMP=desk["dump"])
    return subprocess.run([desk["exe"], "new_game", "secs", "1", "lane", "1"] + [str(a) for a in args],
                          capture_output=True, text=True, timeout=300, env=env, cwd=desk["tmp"]).stdout


def _ms(line):
    return int(line.split()[0])


def _first(log, pat):
    for ln in log.splitlines():
        if re.search(pat, ln):
            return ln
    raise AssertionError("no line matching %r in:\n%s" % (pat, log[-3000:]))


def test_desk_the_opening_clip_taken_at_once_is_played_again_at_once(desk):
    log = _run(desk, "trigger", SLUG + ".start", "ms", 400, "cliptaken", "secs", 2)
    began = _first(log, r"step \d+ clip 0 plays full screen")
    taken = _first(log, r"CLIP TAKEN")
    again = _first(log, r"vm %s: clip 0 was taken by the game's own clip \d+ ms in - played again at once" % SLUG)
    assert _ms(again) - _ms(taken) < 50, (taken, again)
    clips = [ln for ln in log.splitlines() if re.match(r"\s*\d+ CLIP NH_V0$", ln)]
    assert len(clips) == 2, clips                       # asked for, then again once it was taken
    assert "did not begin within" not in log and "clip 0 ended" not in log      # it plays on: the engine still waits
    assert _ms(began) <= _ms(taken)


def test_desk_taken_again_it_counts_as_ended_at_once_not_after_3_s(desk):
    log = _run(desk, "trigger", SLUG + ".start", "ms", 400, "cliptaken", "ms", 300, "cliptaken", "secs", 2)
    second = [ln for ln in log.splitlines() if "CLIP TAKEN" in ln][1]
    ended = _first(log, r"vm %s: clip 0 was taken by the game's own clip \d+ ms in, after it was played again - "
                        r"taken as ended" % SLUG)
    step_end = _first(log, r"vm %s: step \d+ clip 0 ended" % SLUG)
    assert _ms(step_end) - _ms(second) < 100, (second, ended, step_end)
    assert "did not begin within" not in log


def test_desk_taken_late_it_counts_as_ended_at_once(desk):
    log = _run(desk, "trigger", SLUG + ".start", "ms", 1800, "cliptaken", "secs", 1)
    m = re.search(r"clip 0 was taken by the game's own clip (\d+) ms in - taken as ended", log)
    assert m and int(m.group(1)) >= 1000, log[-2500:]
    assert "played again" not in log
    taken = _first(log, r"CLIP TAKEN")
    assert _ms(_first(log, r"vm %s: step \d+ clip 0 ended" % SLUG)) - _ms(taken) < 100


# the buttons do nothing, so the play runs to its end (lost); each clip comes to its end by itself a moment after it began
TO_THE_END = ["trigger", SLUG + ".start"] + ["secs", 1, "clipend"] * 110


def test_desk_the_total_stays_on_the_last_frame_before_the_game_has_its_screen_back(desk):
    log = _run(desk, *TO_THE_END)
    over = _first(log, r"vm %s: the play is over \((won|lost)\): its total, (\d+) points, stays on its last frame "
                       r"for 3000 ms" % SLUG)
    pts = int(re.search(r"its total, (\d+) points", over).group(1))
    assert pts >= 1000
    off = _first(log, r"SCREENGAME OFF")
    assert 2950 <= _ms(off) - _ms(over) <= 3200, (over, off)
    tail = log.split(over)[1].split(off)[0]
    assert "GFXTEXT" in tail and ": TOTAL" in tail, tail[-1500:]
    assert ": {:,}".format(pts) in tail and "," in "{:,}".format(pts)
    paid = _first(log, r"vm %s: paid (\d+) points" % SLUG)
    assert int(re.search(r"paid (\d+) points", paid).group(1)) == pts and _ms(paid) >= _ms(over) + 2950
    assert "GFX CLEAR" in log.split(over)[1]


def test_desk_a_ball_end_during_the_total_ends_it_at_once(desk):
    over = _ms(_first(_run(desk, *TO_THE_END), r"the play is over"))
    k = -(-(over + 500 - 1000) // 1050)                   # the same run, cut 0.5 to 1.5 s into its total
    log = _run(desk, *(TO_THE_END[:2 + 3 * k] + ["ball_end", "secs", 1]))
    head, tail = log.split(">> ball_end")[0], log.split(">> ball_end")[1]
    assert "the play is over" in head and "SCREENGAME OFF" not in head, head[-2000:]
    assert "ended - the ball ended" in tail and "SCREENGAME OFF" in tail


def test_old_cards_are_built_again_for_the_font():
    assert VMB.BUILD_VERSION >= 5                         # every video mode is built again, now with the total's font
