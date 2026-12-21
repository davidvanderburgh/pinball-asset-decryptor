"""FLIPPER TECHNIQUES (Simon, 2026-12-12): a practice of flipper skills under PRACTICE on the start menu.

Simon: "another mode alongside practice called Flipper Techniques. When this is selected the player is then given the
option of Game Length Choices - 10 mins, 5 mins 1min." Pinned here: the project's setting, the clip's frames (a chosen
clip or the stand-in drawing) fitted to the card's room, the lit inserts read off the port, the lines modeselect.cfg
carries, the file going on the card, and the runtime reading those lines."""

import os

import pytest

from pinball_decryptor.plugins.stern import flipper_techniques as FT
from pinball_decryptor.plugins.stern import gfx_set

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
PORT = os.path.join(SDK, "ports", "godzilla_le-1.16.port")


def _port():
    with open(PORT, encoding="utf-8") as f:
        return f.read()


def _runtime():
    with open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8") as f:
        return f.read()


def test_the_lights_by_the_slings_stay_lit():
    """Godzilla has no lights in its slings: the return lanes, outlanes and the FIGHTER inserts above the flippers."""
    lit = FT.lit_names(_port())
    assert set(lit) == {"LEFT OUTLANE", "LEFT RETURN LANE", "RIGHT OUTLANE", "RIGHT RETURN LANE",
                        "ADV FIGHTER LEFT", "FIGHTER LEFT 1", "FIGHTER LEFT 2", "FIGHTER LEFT 3",
                        "ADV FIGHTER RIGHT", "FIGHTER RIGHT 1", "FIGHTER RIGHT 2", "FIGHTER RIGHT 3"}


def test_the_start_menu_words():
    assert [FT.entry_words(m) for m in FT.MINUTES] == ["10 MINUTES", "5 MINUTES", "1 MINUTE"]
    assert FT.FOLDER == "FLIPPER TECHNIQUES"
    assert FT.name_of("  post   pass ") == "POST PASS"
    assert len(FT.name_of("x" * 80)) == 32


def test_a_long_clip_is_thinned_and_keeps_its_speed():
    from PIL import Image
    frames = [(Image.new("RGBA", FT.FRAME_BOX), 40) for _ in range(300)]
    kept, ms = FT.thin(frames)
    size = FT.FRAME_BOX[0] * FT.FRAME_BOX[1] * 4
    assert len(kept) * size <= FT.FRAME_BYTES and len(kept) <= FT.MAX_FRAMES
    assert abs(len(kept) * ms - 300 * 40) <= len(kept)          # the same length of time
    assert FT.thin([]) == ([], 100)


def test_the_stand_in_fits():
    frames = FT.stand_in("post pass")
    assert len(frames) >= 20
    assert all(f.size[0] <= FT.FRAME_BOX[0] and f.size[1] <= FT.FRAME_BOX[1] for f, _ms in frames)


def test_cfg_lines():
    text = FT.cfg_lines(["LEFT OUTLANE", "RIGHT OUTLANE"], 40, 120, "post pass")
    assert text.splitlines() == ["ftq_gfx flipper.padgfx", "ftq_frames 40 120", "ftq_name POST PASS",
                                 "ftq_launch 30000", "ftq_hold 5000", "ftq_lit LEFT OUTLANE,RIGHT OUTLANE",
                                 "ftq_time 10", "ftq_time 5", "ftq_time 1"]


def _project(tmp_path):
    p = tmp_path / "project"
    p.mkdir()
    return str(p)


def test_off_puts_nothing_on_the_card(tmp_path):
    proj = _project(tmp_path)
    assert FT.load(proj) == {"on": False, "clip": "", "name": FT.DEFAULT_NAME}
    assert FT.build(proj, str(tmp_path), _port()) == ""
    assert not os.path.exists(tmp_path / FT.GFX_NAME)


def test_on_with_no_clip_builds_the_stand_in(tmp_path):
    proj = _project(tmp_path)
    FT.save(proj, on=True, name="post pass")
    said = []
    text = FT.build(proj, str(tmp_path), _port(), lambda t, lv: said.append(t))
    data = gfx_set.read(open(tmp_path / FT.GFX_NAME, "rb").read())
    n = int([l for l in text.splitlines() if l.startswith("ftq_frames ")][0].split()[1])
    assert [p["name"] for p in data["pictures"] if p["name"].startswith("f")][:n] == ["f%03d" % i for i in range(n)]
    assert [f["name"] for f in data["fonts"]] == ["flipper"]
    assert "ftq_name POST PASS" in text and "ftq_time 1" in text
    assert any("stand-in" in s for s in said)


def test_a_chosen_clip_is_copied_in_with_a_plain_name(tmp_path):
    from PIL import Image
    proj = _project(tmp_path)
    src = tmp_path / "Dead Flip post pass by someone.gif"
    imgs = [Image.new("RGB", (800, 600), (i * 20, 0, 0)) for i in range(6)]
    imgs[0].save(src, save_all=True, append_images=imgs[1:], duration=50, loop=0)
    st = FT.bring_clip(proj, str(src))
    assert st["clip"] == FT.CLIP_DIR + "/clip.gif"
    assert os.path.isfile(FT.clip_path(proj))
    FT.save(proj, on=True)
    said = []
    os.makedirs(tmp_path / "work")
    text = FT.build(proj, str(tmp_path / "work"), _port(), lambda t, lv: said.append(t))
    assert "ftq_frames 6 50" in text
    assert any("the chosen clip" in s for s in said)


def test_a_missing_clip_falls_back_to_the_stand_in(tmp_path):
    proj = _project(tmp_path)
    FT.save(proj, on=True, clip="gone/clip.gif")
    said = []
    assert FT.build(proj, str(tmp_path), _port(), lambda t, lv: said.append((t, lv)))
    assert any(lv == "warning" and "stand-in" in t for t, lv in said)


def test_the_card_may_carry_its_file():
    import sys
    sys.path.insert(0, os.path.join(ROOT, "tools", "spike2_emu"))
    import mode_install
    names = [n for n, _m in mode_install.EXTRA_FILES] if hasattr(mode_install, "EXTRA_FILES") else []
    src = open(os.path.join(ROOT, "tools", "spike2_emu", "mode_install.py"), encoding="utf-8").read()
    assert '("flipper.padgfx", 0o100644)' in src or "flipper.padgfx" in names


def test_the_runtime_reads_the_lines():
    """msel_arm hands each ftq_ line to ftq_line; ftq_time makes a start menu entry in the FLIPPER TECHNIQUES folder
    (stock -minutes), which msel_picked hands to ftq_picked."""
    rt = _runtime()
    assert "} else if (ftq_line(p)) {" in rt
    assert 'ftq.folder[0] ? ftq.folder : "FLIPPER TECHNIQUES"' in rt              # ftq_folder, else its own
    assert "own_challenge[j].stock = -(int)m;" in rt
    assert "if (own_challenge[k].stock < 0) { ftq_picked(k); return; }" in rt
    assert "if (own_challenge[k].stock == FRAME_HOLD_STOCK) return;   /* a placeholder */" in rt
    for key in ("ftq_gfx ", "ftq_name ", "ftq_lit ", "ftq_launch ", "ftq_hold ", "ftq_frames ", "ftq_time "):
        assert 'str_starts(p, "%s")' % key in rt, key
    # its hooks: the tick, a shot's flash, the ball's end and the player change
    assert "    ftq_tick();" in rt and "    ftq_shot(mask);" in rt and "    ftq_ball_end();" in rt
    assert "if (ftq_ending()) return ftq_change(r0, r1, r2, r3);" in rt


def test_the_runtime_lights_and_save():
    rt = _runtime()
    body = rt[rt.index("static void ftq_things(int on)\n{"):]
    body = body[:body.index("\n}\n")]
    assert "pm_lamp_all(FTQ_DIM, PM_LAMP_SOLID, 0)" in body and "pm_lamp_set(ftq.lit, FTQ_LIT" in body
    assert "pm_block_game_modes(1)" in body
    tick = rt[rt.index("static void ftq_tick(void)\n{"):]
    tick = tick[:tick.index("\n}\n")]
    assert "if (secs > 120ul) secs = 120ul;" in tick and "pm_ball_save((unsigned)secs)" in tick
    assert "now - ftq.held_since >= (ftq.hold_ms ? ftq.hold_ms : 5000u)" in tick


@pytest.mark.parametrize("since,frames,ms,want", [(0, 10, 100, 0), (950, 10, 100, 9), (1000, 10, 100, 0),
                                                   (5, 0, 100, -1), (250, 4, 0, 2)])
def test_frame_at(since, frames, ms, want):
    """the runtime's ftq_frame_at, in Python"""
    def frame_at(since, frames, ms):
        if frames <= 0:
            return -1
        if ms <= 0:
            ms = 100
        return (since // ms) % frames
    assert frame_at(since, frames, ms) == want
    rt = _runtime()
    assert "return (int)((since / (unsigned long)ms) % (unsigned long)frames);" in rt


def test_back_is_the_start_menu_itself():
    """Simon: "Yes, open the menu". After the game's reset the runtime sends the game's own start menu signal, the one
    both flipper buttons held in attract send (traced on Godzilla LE 1.16): no signal named, attract as before."""
    port = _port()
    assert "site  start_menu_signal        0x00405908 0xe92d4070 0xe24dd008" in port
    assert "value start_menu_signal_id     50" in port
    assert "data  start_menu_signal_arg    0x0070c378" in port
    rt = _runtime()
    body = rt[rt.index("static void ftq_reset_proc(void)\n{"):]
    body = body[:body.index("\n}\n")]
    assert "((void (*)(void))(unsigned long)prc_reset_fn)();" in body
    assert body.index("prc_reset_fn)();") < body.index("(unsigned)id, 0, 0, arg);")
    assert 'fn("start_menu_signal")' in body and 'data("start_menu_signal_arg")' in body
    assert "if (!sig || !arg || id < 0) {" in body
    # both ways back go through it: Action held, and the drain after the time
    assert "if (ftq_menu_proc()) {\n        say(\"flipper techniques: back to the start menu" in rt
    assert "    if (ftq_menu_proc()) {                             /* the ball's end waits" in rt
