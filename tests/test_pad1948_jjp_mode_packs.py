"""PAD-1948: packs - a ready-made mode the Modes tab adds from the person's own extract (the app
ships none; a pack lives in a project of its own, named in PAD_JJP_PACKS) - with what the runtime
gained beside them (the game's own music, sound files and another video or picture from a mode's
code, a picture under the progress board, long lines, a muted run's sound kept as a file) and the
tool that plays one title's mode inside another title's game."""
import importlib.util
import json
import os
import re
import struct
import zlib

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "tools", "jjp_emu")
LABEL = "Godfather-v02.03"
PACK_CFG = """# a pack made for this test
name = Demo
about = A mode made for a test.
from_game = d_ring.webm | graphics/A/Ring.webm
from_game = d_window.png | graphics/A/Window.png
from_game = d_pane.png | graphics/A/Pane_swipe.webm | last_frame
from_game = d_menu.png | graphics/A/Ring.webm | frame 1.5 over d_frame.png
from_game = d_piece.webm | graphics/B/Intro.webm | cut 0.3 0.85 slow 2.6
title.game_type_picture = d_menu.png
title.game_type_title = CHOOSE YOUR GAME
"""


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(RIG, name + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _png(path, alpha=True):
    """A 1x1 PNG, RGBA or RGB."""
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    raw = b"\x00" + (b"\x10\x20\x30\x40" if alpha else b"\x10\x20\x30")
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6 if alpha else 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def _make_pack(root):
    """A pack in a folder outside the app, as a project of its own keeps one."""
    d = os.path.join(str(root), LABEL, "demo")
    os.makedirs(d)
    open(os.path.join(d, "pack.cfg"), "w", encoding="utf-8").write(PACK_CFG)
    open(os.path.join(d, "demo.mode"), "w", encoding="utf-8").write("name = Demo\nshots = switch_scoop\ngame_type = DEMO\n")
    open(os.path.join(d, "demo.cpp"), "w", encoding="utf-8").write("// its rules\n")
    open(os.path.join(d, "make_frame.py"), "w", encoding="utf-8").write("# a helper that stays home\n")
    _png(os.path.join(d, "d_frame.png"))
    return d


@pytest.fixture()
def packs(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_JJP_MODES_DIR", str(tmp_path / "modes"))
    monkeypatch.setenv("PAD_JJP_PACKS", str(tmp_path / "packs"))
    from pinball_decryptor.plugins.jjp import custom_modes as CM, mode_packs as MP
    return CM, MP, _make_pack(tmp_path / "packs")


def _fake_extract(MP, root, leave_out=""):
    for _dst, rel, _how in MP.read_pack(LABEL, "demo")["from_game"]:
        if rel == leave_out:
            continue
        p = os.path.join(str(root), *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if not os.path.isfile(p):
            (_png(p) if p.endswith(".png") else open(p, "wb").write(b"\x1aE\xdf\xa3 not a real clip"))
    return str(root)


def _fake_ffmpeg(MP, monkeypatch, calls):
    """FFmpeg stood in for: the last argument is the file it writes."""
    def run(argv):
        calls.append(argv)
        _png(argv[-1], alpha=True)
        return 0, ""
    monkeypatch.setattr(MP, "_run", run)
    monkeypatch.setattr(MP, "_ffmpeg", lambda: "ffmpeg")    # the CI runners have no FFmpeg


def test_the_app_ships_no_pack_and_reads_one_from_a_folder_of_its_own(packs, monkeypatch):
    _CM, MP, folder = packs
    assert not os.path.isdir(MP.packs_dir()) or not any(
        os.path.isfile(os.path.join(dp, "pack.cfg")) for dp, _dn, _fn in os.walk(MP.packs_dir()))
    p = MP.read_pack(LABEL, "demo")
    assert p["name"] == "Demo" and p["about"] and MP.pack_dir(LABEL, "demo") == folder
    assert p["files"] == ["d_frame.png", "demo.cpp", "demo.mode"]        # pack.cfg and its helper stay home
    assert [d for d, _s, _h in p["from_game"]] == ["d_ring.webm", "d_window.png", "d_pane.png", "d_menu.png", "d_piece.webm"]
    assert p["title"] == {"game_type_picture": "d_menu.png", "game_type_title": "CHOOSE YOUR GAME"}
    assert MP.list_packs("Wonka-v03.03") == [] and MP.read_pack(LABEL, "no_such") is None
    monkeypatch.delenv("PAD_JJP_PACKS")
    assert MP.list_packs(LABEL) == [] and MP.read_pack(LABEL, "demo") is None


def test_adding_a_pack_takes_the_games_files_from_the_extract(packs, tmp_path, monkeypatch):
    CM, MP, folder = packs
    calls = []
    _fake_ffmpeg(MP, monkeypatch, calls)
    extract = _fake_extract(MP, tmp_path / "extract")
    assert [p["added"] for p in MP.list_packs(LABEL)] == [False]
    res = MP.add_pack(LABEL, "demo", extract, ffmpeg="ffmpeg")
    assert res["ok"] and res["missing"] == [] and res["modes"] == ["demo.mode"]
    have = set(os.listdir(CM.title_dir(LABEL)))
    assert {"demo.mode", "demo.cpp", "d_frame.png", "d_ring.webm", "d_window.png", "d_pane.png", "d_menu.png",
            "d_piece.webm"} <= have and "make_frame.py" not in have
    assert len(calls) == 3                                # the pane, the menu's frame, the cut; the rest are copies
    menu = next(c for c in calls if "overlay" in " ".join(c))
    assert os.path.join(folder, "d_frame.png") in menu and menu[menu.index("-ss") + 1] == "1.5"
    assert all("libvpx-vp9" in c for c in calls if c is not menu)      # the decoder that keeps transparency
    title = CM.read_title(LABEL)
    assert title["game_type_picture"] == "d_menu.png" and title["game"] == "Godfather"
    assert [p["added"] for p in MP.list_packs(LABEL)] == [True]


def test_a_missing_game_file_adds_nothing_and_a_changed_mode_is_kept(packs, tmp_path, monkeypatch):
    CM, MP, _folder = packs
    _fake_ffmpeg(MP, monkeypatch, [])
    gone = "graphics/A/Window.png"
    extract = _fake_extract(MP, tmp_path / "extract", leave_out=gone)
    res = MP.add_pack(LABEL, "demo", extract, ffmpeg="ffmpeg")
    assert not res["ok"] and res["missing"] == ["d_window.png: the extract folder has no " + gone]
    assert "demo.mode" not in os.listdir(CM.title_dir(LABEL))
    _fake_extract(MP, tmp_path / "extract")
    title = dict(CM.read_title(LABEL))
    title["game_type_title"] = "MY HEADING"
    CM.write_title(LABEL, title)
    assert MP.add_pack(LABEL, "demo", extract, ffmpeg="ffmpeg")["ok"]
    assert CM.read_title(LABEL)["game_type_title"] == "MY HEADING"       # a key the person set is theirs
    mode = os.path.join(CM.title_dir(LABEL), "demo.mode")
    open(mode, "a", encoding="utf-8").write("# mine\n")
    os.remove(os.path.join(CM.title_dir(LABEL), "d_ring.webm"))
    res = MP.add_pack(LABEL, "demo", extract, ffmpeg="ffmpeg")
    assert res["ok"] and set(res["kept"]) == {"demo.mode", "demo.cpp"}
    assert open(mode, encoding="utf-8").read().endswith("# mine\n")
    assert os.path.isfile(os.path.join(CM.title_dir(LABEL), "d_ring.webm"))


def test_a_pane_without_its_transparency_is_refused(packs, tmp_path, monkeypatch):
    _CM, MP, folder = packs
    monkeypatch.setattr(MP, "_run", lambda argv: (_png(argv[-1], alpha=False), (0, ""))[1])
    src = tmp_path / "swipe.webm"
    src.write_bytes(b"x")
    why = MP.make_from_game(str(src), str(tmp_path / "pane.png"), "last_frame", folder, ffmpeg="ffmpeg")
    assert "transparency was lost" in why and not (tmp_path / "pane.png").exists()
    assert "is not last_frame, frame" in MP.make_from_game(str(src), str(tmp_path / "x.png"), "resize 2", folder, "ffmpeg")


def test_the_runtime_and_the_checker_know_the_new_keys_and_calls():
    src = open(os.path.join(RIG, "jjpmodes.c"), encoding="utf-8").read()
    h = open(os.path.join(RIG, "modes", "sdk", "jjp_mode.h"), encoding="utf-8").read()
    mm = _load("mkjjpmodes")
    for fn in ("jm_video", "jm_picture"):
        assert re.search(r"JMAPI void %s\(const char \*file\)" % fn, src) and "void %s(const char *file);" % fn in h
    for fn in ("jm_layer", "jm_layer_off", "jm_layer_at", "jm_layer_move", "jm_layer_fade", "jm_layer_busy", "jm_text",
               "jm_text_at", "jm_text_look", "jm_text_under", "jm_text_fade", "jm_text_count", "jm_panel", "jm_linger", "jm_hud"):
        assert re.search(r"JMAPI (?:void|int|float) %s\(" % fn, src) and re.search(r"(?:void|int|float) %s\(" % fn, h), fn
    assert 'by_name("libvpx-vp9")' in src                      # a see-through clip keeps its transparency
    assert '!strncmp(m->music_file, "se_", 3)' in src          # music = se_*: the game's own, no file
    assert '!strcmp(k, "sound_files")' in src and '!strcmp(k, "progress_picture")' in src
    assert "#define MAX_CFG_LINE %d " % mm.MAX_CFG_LINE in src and "char line[MAX_CFG_LINE]" in src
    assert mm.KEYS["music"] == "sound_or_file" and mm.KEYS["sound_files"] == "sound_files"
    assert mm.KEYS["progress_picture"] == "picture_file"
    port = json.load(open(os.path.join(RIG, "modes", "ports", LABEL + ".json"), encoding="utf-8"))
    assert mm.check_value("sound_or_file", "se_BG_WizardMode_KissTheRing", port) is None
    assert mm.check_value("sound_or_file", "se_no_such_music", port)
    assert mm.check_value("sound_files", "a.wav b.ogg", port) is None
    assert "sound files in the mode folder" in mm.check_value("sound_files", "a.wav se_x", port)


def test_code_that_shows_a_file_the_folder_lacks_is_named(tmp_path):
    mm = _load("mkjjpmodes")
    (tmp_path / "m.cpp").write_text('#include "jjp_mode.h"\nstatic void s() { jm_video("a.webm"); jm_picture("b.txt"); }\n'
                                    'JM_REGISTER({ .api = JM_API, .start = s });\n')
    (tmp_path / "m.so").write_bytes(b"")
    os.utime(str(tmp_path / "m.so"), None)
    out = mm.code_problems(str(tmp_path), "m.mode", "m", None, set())
    assert out == ["m.mode: m.cpp shows a.webm, but there is no a.webm in the mode folder",
                   "m.mode: m.cpp shows b.txt: must be a picture or video file in the mode folder"]


def test_the_preview_swaps_names_and_takes_sounds_from_the_extract(tmp_path):
    """A Godfather mode written for Guns N' Roses: its names swapped by the map, Godfather's own
    sounds taken from its extract as files, and every one of them on a line the runtime reads whole."""
    pv = _load("jjppreview")
    mm = _load("mkjjpmodes")
    modes = tmp_path / "modes"
    modes.mkdir()
    said = ["se_VO_Line_%03d_ALongNameForALineTheNarratorSays" % k for k in range(30)]
    (modes / "demo.mode").write_text("name = Demo\ngame_type = DEMO\nshots = switch_scoop switch_l_ramp_made\ncode = demo\n"
                                     "music = se_BG_WizardMode_KissTheRing\nsound_start = se_VO_GF_Narrator_KissTheRing1\n")
    (modes / "demo.cpp").write_text('#include "jjp_mode.h"\n// a Godfather mode\nstatic const char *const SAID[] = { %s };\n'
                                    'static void s() { jm_sound(SAID[0]); jm_lamp("ls_gi", 0xffffff, 0); }\n'
                                    'static int shot(const char *sw) { return !strcmp(sw, "switch_drop_target"); }\n'
                                    'JM_REGISTER({ .api = JM_API, .start = s, .shot = shot });\n'
                                    % ", ".join('"%s"' % n for n in said))
    _png(str(modes / "d_frame.png"))
    (modes / "title.cfg").write_text("game = Godfather\nfont_title = font_cash_out_mode\n"
                                     "game_type_font_title = font_player_menu_title\n")
    (tmp_path / "names.map").write_text("# the stand-ins\nswitch_scoop = switch_vuk_center_scoop\n"
                                        "switch_l_ramp_made = switch_ramp_left_made\n"
                                        "switch_drop_target = switch_target_jam          # the Don\n"
                                        "font_cash_out_mode = font_slash_solo_bp_mode\n"
                                        "mode: panel = none\n")
    snd = tmp_path / "extract" / "sound" / "x"
    snd.mkdir(parents=True)
    for n in said + ["se_BG_WizardMode_KissTheRing", "se_VO_GF_Narrator_KissTheRing1"]:
        (snd / (n[3:] + (".ogg" if n.startswith("se_BG_") else ".wav"))).write_bytes(b"RIFF")
    out = tmp_path / "out"
    argv = ["--modes", str(modes), "--only", "demo", "--extract", str(tmp_path / "extract"),
            "--map", str(tmp_path / "names.map"), "--out", str(out),
            "--port", os.path.join(RIG, "modes", "ports", "GunsNRoses-v03.03.json")]
    assert pv.main(argv) == 0
    mode = dict(l.split(" = ", 1) for l in (out / "demo.mode").read_text().splitlines() if " = " in l)
    assert mode["music"] == "BG_WizardMode_KissTheRing.ogg" and mode["panel"] == "none"
    assert mode["sound_start"] == "VO_GF_Narrator_KissTheRing1.wav"
    assert mode["shots"] == "switch_vuk_center_scoop switch_ramp_left_made"
    # every line the code plays is there, and the runtime reads the whole line (it cut it at 1200)
    assert mode["sound_files"].split() == sorted(n[3:] + ".wav" for n in said)
    assert 1200 < len("sound_files = " + mode["sound_files"]) < mm.MAX_CFG_LINE - 2
    code = (out / "demo.cpp").read_text()
    assert '"se_' not in code and '"switch_target_jam"' in code and "a Godfather mode" in code
    assert (out / "title.cfg").read_text().splitlines()[0] == "game = GunsNRoses"
    assert "game_type_font_title = font_player_menu_title" in (out / "title.cfg").read_text()
    assert os.path.isfile(str(out / "d_frame.png")) and os.path.isfile(str(out / "VO_Line_000_ALongNameForALineTheNarratorSays.wav"))
    # and the folder it wrote checks against Guns N' Roses
    (out / "demo.so").write_bytes(b"")
    os.utime(str(out / "demo.so"), None)
    port = json.load(open(os.path.join(RIG, "modes", "ports", "GunsNRoses-v03.03.json"), encoding="utf-8"))
    assert mm.check_modes(str(out), port)[1] == []
    # a name with no stand-in is said, not guessed
    (tmp_path / "names.map").write_text("switch_scoop = switch_vuk_center_scoop\n")
    assert pv.main(argv) == 1


def test_a_piece_of_a_clip_is_cut_with_ffmpeg(tmp_path, monkeypatch):
    """`cut <from> <seconds> [slow <times>] [top <percent>]`: a pack takes a piece of one of the
    game's clips as a clip of its own."""
    from pinball_decryptor.plugins.jjp import mode_packs as MP
    assert MP._cut_words("cut 0.3 0.85 slow 2.6".split()) == {"slow": 2.6, "top": 100.0}
    assert MP._cut_words("cut 3.05 0.65 slow 1.8 top 62".split()) == {"slow": 1.8, "top": 62.0}
    for bad in ("cut 1", "cut 1 0", "cut 1 2 slow", "cut 1 2 fast 2", "cut 1 2 top 5", "cut x 2"):
        assert MP._cut_words(bad.split()) is None, bad
    seen = []

    def run(argv):
        seen.append(argv)
        open(argv[-1], "wb").write(b"webm")
        return 0, ""
    monkeypatch.setattr(MP, "_run", run)
    dst = str(tmp_path / "piece.webm")
    assert MP.make_from_game("in.webm", dst, "cut 3.05 0.65 slow 1.8 top 62", str(tmp_path), ffmpeg="ffmpeg") == ""
    argv = seen[0]
    assert argv[argv.index("-ss") + 1] == "3.05" and argv[argv.index("-t") + 1] == "0.65"
    assert "setpts=1.8*PTS" in argv[argv.index("-vf") + 1] and "crop=iw:ih*0.62:0:0" in argv[argv.index("-vf") + 1]
    assert open(dst, "rb").read() == b"webm" and "libvpx-vp9" in argv
    assert "cut <from>" in MP.make_from_game("in.webm", dst, "cut 1", str(tmp_path), ffmpeg="ffmpeg")


def test_the_modes_tab_offers_a_games_pack_and_adds_it(packs, tmp_path, monkeypatch):
    """The tab lists a game's packs, and Add puts the pack into the person's modes from the
    extract folder the tab already knows (Hear sounds from)."""
    from tests.webui_harness import web_app
    from tests.test_webui_modes_jjp import select_card, _jjp, _svc
    from pinball_decryptor.core import preview
    CM, MP, _folder = packs
    monkeypatch.setattr(preview, "enabled", lambda feature: feature == "modes")
    _fake_ffmpeg(MP, monkeypatch, [])
    with web_app(tmp_path, mfr="jjp") as w:
        w.call("ui.select_tab", "modes")
        assert not select_card(w, "Wonka-v03.03").get("packs")        # a game without packs: no button
        j = select_card(w, LABEL)
        assert [(p["id"], p["name"], p["added"]) for p in j["packs"]] == [("demo", "Demo", False)]
        extract = _fake_extract(MP, tmp_path / "extract")
        svc = _svc(w)
        monkeypatch.setattr(svc, "jjp_build_code", lambda: None)        # no g++ in a test
        w.run(lambda: svc.jjp_set_sounds(extract))
        assert w.run(lambda: svc.jjp_add_pack("demo")) is True
        j = _jjp(w)
        assert j["packs"][0]["added"] and j["pack"]["ok"] and j["open"] == "demo.mode"
        assert j["form"]["game_type"] == "DEMO"
        assert "d_window.png" in os.listdir(CM.title_dir(LABEL))
        # with a file of the game missing it says which, and adds nothing more
        os.remove(os.path.join(extract, "graphics", "A", "Ring.webm"))
        assert w.run(lambda: svc.jjp_add_pack("demo")) is False
        assert "Ring.webm" in _jjp(w)["pack"]["missing"][0]


def test_the_runtime_reads_a_long_line_and_the_check_refuses_a_longer_one(tmp_path):
    """A preview's sound_files line can be over 1200 characters: the runtime cut it there and the
    sounds past it never played."""
    mm = _load("mkjjpmodes")
    src = open(os.path.join(RIG, "jjpmodes.c"), encoding="utf-8").read()
    assert "#define MAX_CFG_LINE %d " % mm.MAX_CFG_LINE in src
    assert "char line[MAX_CFG_LINE]" in src and src.count("char buf[MAX_CFG_LINE]") == 2
    assert "char buf[1024]; snprintf(buf, sizeof buf, \"%s\", v);" not in src
    assert 'code: lamp %s %06x' in src and 'code: lamp %s off' in src        # JJP_MODS_TRACE_LAMPS
    port = json.load(open(os.path.join(RIG, "modes", "ports", "Godfather-v02.03.json"), encoding="utf-8"))
    (tmp_path / "long.mode").write_text("name = Long\nshots = switch_scoop\nsound_files = %s\n" % " ".join(["a.wav"] * 900))
    problems = mm.check_modes(str(tmp_path), port)[1]
    assert any("long.mode:3: the line is longer than" in p for p in problems)


def test_a_muted_run_s_sound_is_kept_as_a_wav(tmp_path):
    cap = _load("jjpaudiocap")
    quiet = struct.pack("<8f", 0.0, 0.25, -0.5, 0.001, 1.0, -1.0, 0.0, 0.125)
    assert cap.floats(quiet)                                          # ALSA heads floats as plain PCM
    assert not cap.floats(struct.pack("<4i", 1 << 30, -(1 << 29), 123456789, -5))
    assert not cap.floats(struct.pack("<4i", 12, -40, 7, 300))        # quiet integers are not floats
    assert not cap.floats(bytes(32))
    assert cap.to_s16(quiet, 3, 32) == struct.pack("<8h", 0, 8191, -16383, 32, 32767, -32767, 0, 4095)
    assert cap.to_s16(struct.pack("<2i", 1 << 30, -(1 << 30)), 1, 32) == struct.pack("<2h", 16384, -16384)
    fh = cap.wav_open(str(tmp_path / "a.wav"), 2, 44100)
    fh.write(bytes(400))
    cap.wav_close(fh)
    raw = (tmp_path / "a.wav").read_bytes()
    assert struct.unpack("<I", raw[4:8])[0] == len(raw) - 8 and struct.unpack("<I", raw[40:44])[0] == 400
    assert cap.parse_header(open(str(tmp_path / "a.wav"), "rb")) == (1, 2, 44100, 16)


def test_a_mask_makes_a_games_clip_see_through_where_the_picture_is_clear(tmp_path):
    """PAD-1991: `... mask <picture>` keeps a game clip only where the pack's picture is solid
    (the TAKE DOWN! callout's black corners, the TOTAL plate's edges), and the result keeps its
    transparency through a cut."""
    import subprocess
    from PIL import Image
    from pinball_decryptor.plugins.jjp import mode_packs as MP
    ff = MP._ffmpeg()
    if not ff:
        pytest.skip("no ffmpeg")
    src = str(tmp_path / "clip.webm")
    subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i", "color=red:s=64x64:r=24:d=1", "-c:v", "libvpx-vp9",
                    "-pix_fmt", "yuv420p", src], check=True)
    assert not MP._clip_has_alpha(src)
    m = Image.new("RGBA", (64, 64), (255, 255, 255, 0))
    m.paste((255, 255, 255, 255), (32, 0, 64, 64))           # solid on the right half only
    m.save(str(tmp_path / "half.png"))

    def alpha_at(clip, n=5):
        png = str(tmp_path / "f.png")
        subprocess.run([ff, "-v", "error", "-y", "-c:v", "libvpx-vp9", "-i", clip, "-vf",
                        r"select=eq(n\,%d),format=rgba" % n, "-frames:v", "1", png], check=True)
        a = Image.open(png).getchannel("A")
        return a.getpixel((8, 32)), a.getpixel((56, 32))

    for how in ("mask half.png", "cut 0.2 0.5 mask half.png"):
        dst = str(tmp_path / "out.webm")
        assert MP.make_from_game(src, dst, how, str(tmp_path), ffmpeg=ff) == "", how
        assert MP._clip_has_alpha(dst), how
        left, right = alpha_at(dst)
        assert left == 0 and right > 240, (how, left, right)
    again = str(tmp_path / "again.webm")                       # a clip with transparency stays so when cut
    assert MP.make_from_game(str(tmp_path / "out.webm"), again, "cut 0 0.3", str(tmp_path), ffmpeg=ff) == ""
    assert MP._clip_has_alpha(again) and alpha_at(again, 2)[0] == 0
    assert "no gone.png" in MP.make_from_game(src, dst, "mask gone.png", str(tmp_path), ffmpeg=ff)
