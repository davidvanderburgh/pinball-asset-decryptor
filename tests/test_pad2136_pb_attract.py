"""PAD-2136: attract items on Pinball Brothers (tools/padvm/pbmodes.h): the build stages title.cfg's attract_item /
attract_every lines and their files into the mode folder, and the runtime shows a round of them in attract."""
import importlib.util
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


def _pb():
    return _load("pad_mkpbmodes_t2136", "tools", "pb_modes", "mkpbmodes.py")


def _title(tmp_path, body):
    (tmp_path / "title.cfg").write_text(body, encoding="utf-8")
    return _pb().read_title(str(tmp_path))


def test_the_build_writes_the_items_in_order_with_the_round_and_buttons(tmp_path):
    pb = _pb()
    port = pb.load_port("queen-2.1G")
    ids = port["switch_ids"]
    t = _title(tmp_path, "attract_item = arcade.png 5\nattract_item = clip.mp4\n"
                         "attract_item = text 6 WELCOME TO|THE ARCADE\nattract_every = 10\ntitle_color = 40e0ff\n")
    lines = pb.attract_lines(t, port)
    assert lines[:4] == ["attract_every 10", "attract_item pic 5 modes_arcade.png", "attract_item clip 0 modes_clip.mp4",
                         "attract_item text 6 WELCOME TO|THE ARCADE"]
    assert "attract_rgb 40e0ffff" in lines
    btn = next(x for x in lines if x.startswith("abuttons ")).split()[1:]
    for k in ("left_button", "right_button", "start_button", "coin_1", "enter"):
        assert str(ids[k]) in btn, k
    assert next(x for x in lines if x.startswith("aservice ")) == "aservice %s" % " ".join(
        str(ids[k]) for k in pb.ATTRACT_SERVICE)
    assert pb.attract_lines({}, port) == []          # no items: nothing staged


def test_the_build_caps_the_items_and_clamps_the_round(tmp_path):
    pb = _pb()
    port = pb.load_port("queen-2.1G")
    t = _title(tmp_path, "".join("attract_item = text 3 card %d\n" % i for i in range(20)) + "attract_every = 2\n")
    lines = pb.attract_lines(t, port)
    assert sum(x.startswith("attract_item ") for x in lines) == 16
    assert lines[0] == "attract_every 5"
    t["attract_every"] = "99999"
    assert pb.attract_lines(t, port)[0] == "attract_every 3600"
    t.pop("attract_every")
    assert pb.attract_lines(t, port)[0] == "attract_every 60"


def test_the_build_copies_the_items_files_like_a_modes_media(tmp_path, monkeypatch):
    pb = _pb()
    port = pb.load_port("queen-2.1G")
    src, out = tmp_path / "title", tmp_path / "vm"
    src.mkdir()
    (src / "arcade.png").write_bytes(b"png")
    (src / "clip.mp4").write_bytes(b"mp4")
    (src / "title.cfg").write_text("attract_item = arcade.png\nattract_item = clip.mp4 8\n"
                                   "attract_item = text Hello\n", encoding="utf-8")
    monkeypatch.setattr(pb, "check", lambda d, p: ([], []))
    p, _ = pb.build_cfg(str(src), port, str(out))
    assert (out / "modes_arcade.png").read_bytes() == b"png"
    assert (out / "modes_clip.mp4").read_bytes() == b"mp4"
    cfg = open(p, encoding="utf-8").read()
    for x in ("attract_item pic 6 modes_arcade.png", "attract_item clip 8 modes_clip.mp4", "attract_item text 6 Hello"):
        assert "\n%s\n" % x in cfg, x


def test_the_runtime_shows_the_round_and_takes_an_item_down():
    h = _read("tools", "padvm", "pbmodes.h")
    assert "0x504d4438u" in h                        # grew at its end after co-op's fields (PAD-2137: PMD6), the magic is now PAD-2134's (PMD7)
    s = h[h.index("typedef struct"):]
    s = s[:s.index("} pm_shared_t;")]
    fields = s.rstrip().splitlines()
    at = next(i for i, ln in enumerate(fields) if ln.strip().startswith("volatile int32_t att_ok;"))
    assert "att_press;" in fields[at + 1]
    assert [ln.split(";")[0].split()[-1] for ln in fields[at + 2:]
            if ln.strip().startswith("volatile")] == ["board", "board_got", "att_up", "gt_menu", "gt_nrow",
                                                    "gt_ask", "nm_a", "ch_serial", "ch_a", "ch_ok",
                                                    "ch_got", "cc_look[4]", "cc_serial",
                                                    "cc_t0", "cc_timed",   # PAD-2578: when each word is said
                                                    "cc_due[200]", "vote_up",      # PAD-2367, PAD-2467, PAD-2466, PAD-2489, PAD-2580: grew at the end
                                                    "wk_lines[WK_CARDS]"]     # PAD-2629
    for marker in ("#define PA_MAX 16", "#define PA_LINES 6", "#define PA_AWAY 600", "#define PA_SLOT (PM_MAX + 1)",
                   '"attract_item"', '"attract_every"', '"attract_font"', '"attract_rgb"', '"abuttons"', '"aservice"',
                   "int at_up = pa_frame();", "if (at_up) pa_draw(r, W, H);",
                   '"modes: attract item %d up: ', '"modes: attract item %d down: %s"', '"the game left attract"',
                   '"a button was pressed"', '"the clip ended"', '"its time is up"', '"a game is on"',
                   "pm_mode_font(PA.font, px, pm_line_font(px))", "pm_col(PA.rgb,"):
        assert marker in h, marker
    assert re.search(r"pl_tick\(g\);[^\n]*\n(?:\s*\w+\([^\n]*\n){0,3}\s*pa_tick\(g\);", h)   # the game side runs after the page
    assert re.search(r"PB\.menu_i >= 0", h[h.index("pa_tick("):])     # our own menus take items away too


def test_the_prebuilt_so_is_built_from_this_source():
    b = _load("pad_padvm_build_t2136", "tools", "padvm", "build.py")
    assert _read("tools", "padvm", "padvm_pbio.so.sha").strip() == b.source_hash("pbio")
