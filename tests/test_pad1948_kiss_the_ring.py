"""PAD-1948: Godfather's Kiss the Ring as a pack - a ready-made mode the Modes tab adds from the
person's own extract - with what the runtime gained for it (the game's own music, sound files and
another video or picture from a mode's code, a picture under the progress board) and the tool that
plays one title's mode inside another title's game."""
import importlib.util
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import zlib

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "tools", "jjp_emu")
PACK = os.path.join(RIG, "modes", "packs", "Godfather-v02.03", "kiss_the_ring")
LABEL = "Godfather-v02.03"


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


@pytest.fixture()
def packs(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_JJP_MODES_DIR", str(tmp_path / "modes"))
    from pinball_decryptor.plugins.jjp import custom_modes as CM, mode_packs as MP
    return CM, MP


def _fake_extract(MP, root, leave_out=""):
    for _dst, rel, _how in MP.read_pack(LABEL, "kiss_the_ring")["from_game"]:
        if rel == leave_out:
            continue
        p = os.path.join(str(root), *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if not os.path.isfile(p):
            (_png(p) if p.endswith(".png") else open(p, "wb").write(b"\x1aE\xdf\xa3 not a real clip"))
    return str(root)


def _fake_ffmpeg(MP, monkeypatch, calls):
    """FFmpeg stood in for: the last argument is the PNG it writes."""
    def run(argv):
        calls.append(argv)
        _png(argv[-1], alpha=True)
        return 0, ""
    monkeypatch.setattr(MP, "_run", run)


def test_the_pack_names_only_files_and_keys_that_exist():
    from pinball_decryptor.plugins.jjp import mode_packs as MP
    mm = _load("mkjjpmodes")
    p = MP.read_pack(LABEL, "kiss_the_ring")
    assert p["name"] == "Kiss the Ring" and p["about"]
    assert {"kiss_the_ring.mode", "kiss_the_ring.cpp", "ktr_frame.png"} <= set(p["files"])
    assert "pack.cfg" not in p["files"] and "make_frame.py" not in p["files"]
    dsts = [d for d, _s, _h in p["from_game"]]
    assert len(dsts) == len(set(dsts)) == 52             # the ring's 5 colours, the opening, the families, the window's panes
    assert all(s.startswith("graphics/") for _d, s, _h in p["from_game"])
    assert sum(1 for _d, _s, h in p["from_game"] if h.startswith("cut ")) == 2       # the opening's two pieces
    assert sum(1 for _d, _s, h in p["from_game"] if h == "last_frame") == 16
    assert set(p["title"]) <= set(mm.TITLE_KEYS)
    port = json.load(open(os.path.join(RIG, "modes", "ports", LABEL + ".json"), encoding="utf-8"))
    for k, v in p["title"].items():
        if k.startswith("game_type_font"):
            assert v in port["fonts"], v
    # nothing of JJP's is in the pack: its pictures are our frame and a black backdrop
    assert sorted(f for f in p["files"] if f.endswith((".png", ".webm", ".wav", ".ogg"))) == ["ktr_black.png", "ktr_frame.png"]


def test_adding_the_pack_takes_the_games_files_from_the_extract(packs, tmp_path, monkeypatch):
    CM, MP = packs
    calls = []
    _fake_ffmpeg(MP, monkeypatch, calls)
    extract = _fake_extract(MP, tmp_path / "extract")
    assert [p["added"] for p in MP.list_packs(LABEL)] == [False]
    res = MP.add_pack(LABEL, "kiss_the_ring", extract, ffmpeg="ffmpeg")
    assert res["ok"] and res["missing"] == [] and res["modes"] == ["kiss_the_ring.mode"]
    folder = CM.title_dir(LABEL)
    have = set(os.listdir(folder))
    assert {"kiss_the_ring.mode", "kiss_the_ring.cpp", "ktr_frame.png", "ktr_window.png", "ktr_menu.png",
            "ktr_ring.webm", "ktr_family_1.webm", "ktr_family_4.webm", "ktr_pane_01.png", "ktr_pane_16.png"} <= have
    assert len(calls) == 19                               # 16 panes, the menu's frame, the opening's two cuts; the rest are copies
    menu = next(c for c in calls if "overlay" in " ".join(c))
    assert os.path.join(PACK, "ktr_frame.png") in menu and menu[menu.index("-ss") + 1] == "1.5"
    assert all("libvpx-vp9" in c for c in calls if c is not menu)      # the decoder that keeps transparency
    title = CM.read_title(LABEL)
    assert title["game_type_picture"] == "ktr_menu.png" and title["game"] == "Godfather"
    assert [p["added"] for p in MP.list_packs(LABEL)] == [True]
    # the folder checks against the game once its code is built (a stand-in .so here)
    open(os.path.join(folder, "kiss_the_ring.so"), "wb").close()
    os.utime(os.path.join(folder, "kiss_the_ring.so"), None)
    port = CM.load_port(LABEL)
    modes, problems = CM.mk().check_modes(folder, port)
    assert problems == []
    ktr = next(m for m in modes if m.get("name") == "Kiss the Ring")
    names = ktr["start_all"].split()
    assert len(names) == 18 and names[-2:] == ["HonorMode", "Baptism"] and set(names) <= set(port["played"]["names"])
    assert ktr["game_type"] == "KISS THE RING" and ktr["music"] == "se_BG_WizardMode_KissTheRing"
    assert ktr["progress"].count("\n") == 15 and ktr["progress_picture"] == "ktr_window.png"


def test_a_missing_game_file_adds_nothing_and_a_changed_mode_is_kept(packs, tmp_path, monkeypatch):
    CM, MP = packs
    _fake_ffmpeg(MP, monkeypatch, [])
    gone = "graphics/Attract Mode/Kiss the Ring Progress/Stained_Glass/Rose_Glass.png"
    extract = _fake_extract(MP, tmp_path / "extract", leave_out=gone)
    res = MP.add_pack(LABEL, "kiss_the_ring", extract, ffmpeg="ffmpeg")
    assert not res["ok"] and res["missing"] == ["ktr_window.png: the extract folder has no " + gone]
    assert "kiss_the_ring.mode" not in os.listdir(CM.title_dir(LABEL))
    _fake_extract(MP, tmp_path / "extract")
    title = dict(CM.read_title(LABEL))
    title["game_type_title"] = "MY HEADING"
    CM.write_title(LABEL, title)
    assert MP.add_pack(LABEL, "kiss_the_ring", extract, ffmpeg="ffmpeg")["ok"]
    assert CM.read_title(LABEL)["game_type_title"] == "MY HEADING"       # a key the person set is theirs
    mode = os.path.join(CM.title_dir(LABEL), "kiss_the_ring.mode")
    open(mode, "a", encoding="utf-8").write("# mine\n")
    os.remove(os.path.join(CM.title_dir(LABEL), "ktr_ring.webm"))
    res = MP.add_pack(LABEL, "kiss_the_ring", extract, ffmpeg="ffmpeg")
    assert res["ok"] and set(res["kept"]) == {"kiss_the_ring.mode", "kiss_the_ring.cpp"}
    assert open(mode, encoding="utf-8").read().endswith("# mine\n")
    assert os.path.isfile(os.path.join(CM.title_dir(LABEL), "ktr_ring.webm"))


def test_a_pane_without_its_transparency_is_refused(packs, tmp_path, monkeypatch):
    _CM, MP = packs
    monkeypatch.setattr(MP, "_run", lambda argv: (_png(argv[-1], alpha=False), (0, ""))[1])
    src = tmp_path / "swipe.webm"
    src.write_bytes(b"x")
    why = MP.make_from_game(str(src), str(tmp_path / "pane.png"), "last_frame", PACK, ffmpeg="ffmpeg")
    assert "transparency was lost" in why and not (tmp_path / "pane.png").exists()
    assert "is not last_frame, frame" in MP.make_from_game(str(src), str(tmp_path / "x.png"), "resize 2", PACK, "ffmpeg")


def test_the_runtime_and_the_checker_know_the_new_keys_and_calls():
    src = open(os.path.join(RIG, "jjpmodes.c"), encoding="utf-8").read()
    h = open(os.path.join(RIG, "modes", "sdk", "jjp_mode.h"), encoding="utf-8").read()
    mm = _load("mkjjpmodes")
    for fn in ("jm_video", "jm_picture"):
        assert re.search(r"JMAPI void %s\(const char \*file\)" % fn, src) and "void %s(const char *file);" % fn in h
    for fn in ("jm_layer", "jm_layer_off", "jm_layer_at", "jm_layer_move", "jm_layer_fade", "jm_layer_busy", "jm_text",
               "jm_text_at", "jm_text_look", "jm_text_under", "jm_text_fade", "jm_text_count", "jm_panel", "jm_linger"):
        assert re.search(r"JMAPI (?:void|int) %s\(" % fn, src) and re.search(r"(?:void|int) %s\(" % fn, h), fn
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
    pv = _load("jjppreview")
    modes = tmp_path / "modes"
    modes.mkdir()
    for fn in ("kiss_the_ring.mode", "kiss_the_ring.cpp", "ktr_frame.png", "ktr_black.png"):
        shutil.copyfile(os.path.join(PACK, fn), str(modes / fn))
    (modes / "title.cfg").write_text("game = Godfather\nfont_title = font_cash_out_mode\n"
                                     "game_type_font_title = font_player_menu_title\n")
    cpp = open(os.path.join(PACK, "kiss_the_ring.cpp"), encoding="utf-8").read()
    text = open(os.path.join(PACK, "kiss_the_ring.mode"), encoding="utf-8").read()
    snd = tmp_path / "extract" / "sound" / "x"
    snd.mkdir(parents=True)
    for n in set(re.findall(r"\bse_([A-Za-z0-9_]+)", cpp + text)):
        (snd / (n + (".ogg" if n.startswith("BG_") else ".wav"))).write_bytes(b"RIFF")
    out = tmp_path / "out"
    rc = pv.main(["--modes", str(modes), "--only", "kiss_the_ring", "--extract", str(tmp_path / "extract"),
                  "--map", os.path.join(PACK, "preview_GunsNRoses-v03.03.map"), "--out", str(out),
                  "--port", os.path.join(RIG, "modes", "ports", "GunsNRoses-v03.03.json")])
    assert rc == 0
    mode = dict(l.split(" = ", 1) for l in (out / "kiss_the_ring.mode").read_text().splitlines()
                if " = " in l and not l.startswith(("#", "progress =")))
    assert mode["music"] == "BG_WizardMode_KissTheRing.ogg" and mode["panel"] == "none"
    assert "VO_GF_Narrator_KissTheRing.wav" in mode["sound_files"].split()
    # every line the code plays is there, and the runtime reads the whole line (it cut it at 1200)
    assert "VO_GF_Narrator_YouHaveOurRespect.wav" in mode["sound_files"].split()
    assert 1200 < len("sound_files = " + mode["sound_files"]) < 4096 - 2
    assert '"font_player_menu_title"' in (out / "kiss_the_ring.cpp").read_text()    # its code's fonts are this game's
    assert "switch_vuk_center_scoop" in mode["shots"] and "Fanfare_WizardMode_KissTheRing_BadGuyHit_2.wav" in mode["sound_files"]
    code = (out / "kiss_the_ring.cpp").read_text()
    assert '"se_' not in code and '"switch_target_jam"' in code and "Godfather" in code
    assert (out / "title.cfg").read_text().splitlines()[0] == "game = GunsNRoses"
    # and the folder it wrote checks against Guns N' Roses
    mm = _load("mkjjpmodes")
    (out / "kiss_the_ring.so").write_bytes(b"")
    os.utime(str(out / "kiss_the_ring.so"), None)
    for d, _s, _h in [l.split(" | ")[0].split(" = ")[1:] + [0, 0] for l in open(os.path.join(PACK, "pack.cfg"), encoding="utf-8")
                      if l.startswith("from_game")]:
        _png(str(out / d)) if d.endswith(".png") else (out / d).write_bytes(b"x")
    port = json.load(open(os.path.join(RIG, "modes", "ports", "GunsNRoses-v03.03.json"), encoding="utf-8"))
    assert mm.check_modes(str(out), port)[1] == []


HOST = r'''
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include "jjp_mode.h"
extern "C" {
extern const struct jm_mode *jm_mode_def;
static long long total; static long ms; static int ended;
void jm_score(long long p) { total += p; printf("score %lld\n", p); }
long long jm_total(void) { return total; }
long jm_ms(void) { return ms; }
void jm_end(void) { ended = 1; printf("end\n"); }
int jm_sound(const char *n) { printf("sound %s\n", n); return 1; }
int jm_lamp(const char *n, unsigned rgb, int f) { (void)n; (void)rgb; (void)f; return 1; }
void jm_lamp_off(const char *n) { (void)n; }
int jm_coil(const char *n, int t) { printf("coil %s %d\n", n, t); return 1; }
int jm_multiball(int b, int s) { printf("multiball %d %d\n", b, s); return 1; }
void jm_layer(int l, const char *f, int how) { printf("layer %d %s %d\n", l, f, how); }
void jm_layer_off(int l) { printf("layer %d off\n", l); }
void jm_layer_at(int l, float x, float y, float w, float h) { (void)l; (void)x; (void)y; (void)w; (void)h; }
void jm_layer_move(int l, float x, float y, float w, float h, int t) { (void)x; (void)y; (void)w; (void)h; printf("move %d %d\n", l, t); }
void jm_layer_fade(int l, int p, int t) { (void)l; (void)p; (void)t; }
void jm_text(int l, const char *t) { if (*t) printf("text %d %s\n", l, t); }
void jm_text_at(int l, float x, float y, float w, float h) { (void)l; (void)x; (void)y; (void)w; (void)h; }
void jm_text_look(int l, const char *f, unsigned rgb) { (void)l; (void)f; (void)rgb; }
void jm_text_under(int l, int layer) { (void)l; (void)layer; }
void jm_text_fade(int l, int p, int t) { (void)l; (void)p; (void)t; }
void jm_text_count(int l, long long a, long long b, int t) { if (t >= 4000) printf("count %d %lld %lld\n", l, a, b); }
void jm_panel(int on) { printf("panel %d\n", on); }
void jm_linger(int t) { printf("linger %d\n", t); }
void jm_log(const char *fmt, ...) { va_list ap; va_start(ap, fmt); vprintf(fmt, ap); va_end(ap); printf("\n"); }
}
int main(int argc, char **argv)
{
    jm_mode_def->start();
    for (int i = 1; i < argc && !ended; i++) {
        if (argv[i][0] == '+') {               /* time passes, a tick every 100 ms */
            for (long n = atol(argv[i] + 1) / 100; n > 0 && !ended; n--) { ms += 100; jm_mode_def->tick(); }
            continue;
        }
        printf("> %s\n", argv[i]);
        if (jm_mode_def->shot(argv[i]) != JM_TAKEN) printf("NOT TAKEN\n");
    }
    jm_mode_def->end(ended ? "its code" : "one ball left");
    printf("total %lld\n", total);
    return 0;
}
'''


@pytest.mark.skipif(not (sys.platform.startswith("linux") and shutil.which("g++")), reason="needs g++ (Linux)")
def test_the_rules_play_through_four_families_to_the_ring(tmp_path):
    """Kiss the Ring's own C++, run by a stand-in for the runtime: the opening plays out by the
    clock (or a shot skips it), three lit shots light a Don, two hits bring a family down with its
    film clip, four families light the ring, the ring pays the total again, and the finale counts
    the total up and ends the mode with its total screen left up."""
    (tmp_path / "host.cpp").write_text("#include <stdlib.h>\n" + HOST)
    exe = str(tmp_path / "ktr")
    subprocess.run(["g++", "-std=gnu++20", "-O1", "-I", os.path.join(RIG, "modes", "sdk"), "-o", exe,
                    str(tmp_path / "host.cpp"), os.path.join(PACK, "kiss_the_ring.cpp")], check=True)
    ramp, loop, lo, ro, scoop = ("switch_l_ramp_made", "switch_u_loop_ramp_made", "switch_l_orbit_hi",
                                 "switch_r_orbit_hi", "switch_scoop")
    don = "switch_drop_target"

    def play(*sw):
        return subprocess.run([exe] + list(sw), check=True, stdout=subprocess.PIPE, universal_newlines=True).stdout

    # the opening, left to play: the office, the kiss, the ring, the four families named, the first family
    out = play("+9500")
    order = ["panel 0", "layer 11 ktr_office.webm 1", "layer 11 ktr_kiss.webm 0", "layer 0 ktr_ring.webm 2",
             "sound se_VO_GF_Narrator_KissTheRing", "layer 5 ktr_trophy_1.png", "layer 8 ktr_trophy_4.png",
             "text 4 EARN THEIR RESPECT   TAKE DOWN EVERY DON", "move 5 700", "family 1 of 4: TATTAGLIA"]
    at = [out.index(x) for x in order]
    assert at == sorted(at), out
    assert "one ball left" in out and "text 5 KISS THE RING" in out and "text 3 0 OF 4 FAMILIES DOWN" in out
    assert "linger 7000" in out and "count 2 0 0" in out            # a loss shows its total too

    # a shot made in the opening skips it, and counts
    out = play("switch_l_sling_hi", ramp, ramp, don, loop, lo)
    assert "family 1 of 4: TATTAGLIA" in out and "text 0 EARN THE RESPECT OF THE TATTAGLIA FAMILY" in out
    assert "layer 0 ktr_family_1.webm 2" in out and "layer 3 ktr_make_3.webm 1" in out
    assert out.index("layer 3 ktr_make_2.webm") < out.index("layer 3 ktr_make_1.webm") < out.index("ktr_takedown.webm")
    assert [int(x) for x in re.findall(r"^score (\d+)$", out, re.M)] == [2000000, 250000, 4000000, 6000000]
    assert "Don TATTAGLIA is lit" in out and "sound se_VO_GF_Narrator_TheTattagliaFamily_1" in out
    assert "text 0 TAKE DOWN DON TATTAGLIA" in out and "NOT TAKEN" not in out

    one = [ramp, loop, lo, don, "+100", "dswitch_bad_guy", "+900", don]   # the Don's two switches: one hit
    out = play(*one)
    assert out.count("Don TATTAGLIA hit 1 of 2") == 1 and "the TATTAGLIA family is down" in out
    assert "sound se_Fanfare_WizardMode_KissTheRing_BadGuyHit_1" in out
    assert "sound se_Fanfare_WizardMode_KissTheRing_BadGuyHit_2" in out and "multiball 4 10" in out
    assert "layer 11 ktr_down_1.webm 0" in out and "coil coil_knocker_1 0" in out
    assert "layer 0 ktr_family_2.webm 2" in out and "text 0 EARN THE RESPECT OF THE CUNEO FAMILY" in out

    fam = [ramp, loop, ro, don, "+1000", don, "+1000"]
    out = play(*(fam * 4 + [ramp, scoop, "+3000", ramp, "+11000", scoop]))
    assert out.count("family is down") == 4 and "all four families are down: the ring is lit" in out
    # the shaker: a run of the game's own short pulses at a hit, a family down, the kiss, the total
    assert out.count("coil coil_motor_shaker 0") >= 4 * 4 + 4 + 3
    assert "sound se_VO_GF_Narrator_KissTheRing2" in out and "sound se_VO_GF_Narrator_KissTheRing3" in out
    assert "layer 0 ktr_ring.webm 2" in out and "layer 3 ktr_scoop.webm 2" in out
    before = sum((2 + 4 + 6) * 1000000 * f + 10000000 * f + 25000000 * f for f in (1, 2, 3, 4))
    assert "KISSED THE RING: %d, mode total %d" % (before, 2 * before) in out
    # the finale: the kiss, the window and the title, the total counted up, the champion's lines, the end
    order = ["KISSED THE RING", "layer 0 ktr_window.webm 2", "text 5 THE RING IS YOURS",
             "sound se_VO_GF_Narrator_KissTheRingChampion1", "> " + ramp, "score 500000",    # a tribute shot
             "count 2 %d %d" % (before, 2 * before + 500000), "sound se_Fanfare_WizardMode_Honor_PointsTally",
             "sound se_VO_GF_Narrator_TheGrandChampionWellDone", "end", "over (its code): WON, 4 of 4 families down",
             "linger 2500"]
    at = [out.index(x, out.index("KISSED THE RING")) for x in order]
    assert at == sorted(at), out
    assert out.count("> " + scoop) == 1 and out.strip().endswith("total %d" % (2 * before + 500000))
    port = json.load(open(os.path.join(RIG, "modes", "ports", LABEL + ".json"), encoding="utf-8"))
    src = open(os.path.join(PACK, "kiss_the_ring.cpp")).read()
    names = set(re.findall(r'"((?:d?switch|lp|ls|se|coil|font)_[A-Za-z0-9_]+)"', src))
    coils = {c["symbol"] for c in port["coils"] if c.get("pulse")}
    assert names <= (set(port["switches"]) | set(port["lamps"]) | set(port["lamp_groups"]) | set(port["sounds"])
                     | coils | set(port["fonts"]))
    # every file its code shows is one the pack makes or carries
    made = {l.split(" = ")[1].split(" | ")[0] for l in open(os.path.join(PACK, "pack.cfg"), encoding="utf-8")
            if l.startswith("from_game")} | set(os.listdir(PACK))
    assert set(re.findall(r'"(ktr_[a-z0-9_]+\.(?:webm|png))"', src)) <= made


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


def test_the_modes_tab_offers_the_pack_on_godfather_and_adds_it(tmp_path, monkeypatch):
    """The tab lists a game's packs, and Add puts the pack into the person's modes from the
    extract folder the tab already knows (Hear sounds from)."""
    from tests.webui_harness import web_app
    from tests.test_webui_modes_jjp import select_card, _jjp, _svc
    from pinball_decryptor.core import preview
    from pinball_decryptor.plugins.jjp import custom_modes as CM, mode_packs as MP
    monkeypatch.setattr(preview, "enabled", lambda feature: feature == "modes")
    _fake_ffmpeg(MP, monkeypatch, [])
    with web_app(tmp_path, mfr="jjp") as w:
        w.call("ui.select_tab", "modes")
        assert not select_card(w, "Wonka-v03.03").get("packs")        # a game without packs: no button
        j = select_card(w, "Godfather-v02.03")
        assert [(p["id"], p["name"], p["added"]) for p in j["packs"]] == [("kiss_the_ring", "Kiss the Ring", False)]
        extract = _fake_extract(MP, tmp_path / "extract")
        svc = _svc(w)
        monkeypatch.setattr(svc, "jjp_build_code", lambda: None)        # no g++ in a test
        w.run(lambda: svc.jjp_set_sounds(extract))
        assert w.run(lambda: svc.jjp_add_pack("kiss_the_ring")) is True
        j = _jjp(w)
        assert j["packs"][0]["added"] and j["pack"]["ok"] and j["open"] == "kiss_the_ring.mode"
        assert j["form"]["game_type"] == "KISS THE RING"
        assert "ktr_window.png" in os.listdir(CM.title_dir("Godfather-v02.03"))
        # with a file of the game missing it says which, and adds nothing more
        os.remove(os.path.join(extract, "graphics", "Attract Mode", "Kiss the Ring Progress", "Kiss_the_Ring_Red.webm"))
        assert w.run(lambda: svc.jjp_add_pack("kiss_the_ring")) is False
        assert "Kiss_the_Ring_Red.webm" in _jjp(w)["pack"]["missing"][0]


def test_the_windows_installer_ships_a_packs_own_pictures():
    """tools/jjp_emu's [Files] line leaves every .png out (proof shots); a pack's own picture is part
    of the pack, so the packs' pictures have a line of their own."""
    iss = open(os.path.join(ROOT, "installer", "pinball_decryptor.iss"), encoding="utf-8").read()
    line = next(l for l in iss.splitlines() if l.startswith("Source:") and "modes/packs/*.png".replace("/", chr(92)) in l)
    assert "DestDir: \"{app}/tools/jjp_emu/modes/packs\"".replace("/", chr(92)) in line
    after = iss[iss.index(line):].splitlines()[1]
    assert "recursesubdirs" in after and "Excludes" not in after
    assert os.path.isfile(os.path.join(PACK, "ktr_frame.png"))


# ---------------------------------------------------------------- the recording (record.sh)
def test_the_runtime_reads_a_long_line_and_the_check_refuses_a_longer_one(tmp_path):
    """The preview's sound_files line is over 1200 characters: the runtime cut it there and six
    narrator lines never played."""
    mm = _load("mkjjpmodes")
    src = open(os.path.join(RIG, "jjpmodes.c"), encoding="utf-8").read()
    assert "#define MAX_CFG_LINE %d " % mm.MAX_CFG_LINE in src
    assert "char line[MAX_CFG_LINE]" in src and src.count("char buf[MAX_CFG_LINE]") == 2
    assert "char buf[1024]; snprintf(buf, sizeof buf, \"%s\", v);" not in src
    assert 'code: lamp %s %06x' in src and 'code: lamp %s off' in src        # the recording's lamp strip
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


def test_the_recording_s_strip_reads_lamps_coils_and_the_sound_s_place(tmp_path):
    pytest.importorskip("PIL")
    spec = importlib.util.spec_from_file_location("ktrvideo", os.path.join(RIG, "proof", "pad1948", "ktrvideo.py"))
    kv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(kv)
    swap = kv.read_map(os.path.join(PACK, "preview_GunsNRoses-v03.03.map"))
    assert swap["ls_hotrail_l"] == "ls_left_hot_rail" and swap["switch_drop_target"] == "switch_target_jam"
    cpp = open(os.path.join(PACK, "kiss_the_ring.cpp"), encoding="utf-8").read()
    names = [n for _h, items in kv.GROUPS for _l, n in items]
    assert len(names) == len(set(names)) == 24 and all('"%s"' % n in cpp for n in names)   # all the code drives
    (tmp_path / "jjpmodes.log").write_text(
        "[jjpmodes 100.000] game type menu OPEN (both flipper buttons held a second): 1 game type(s)\n"
        '[jjpmodes 108.000] "Kiss the Ring" STARTED (no clock: one ball left ends it)\n'
        '[jjpmodes 108.100] "Kiss the Ring" code: lamp ls_gi 991212\n'
        '[jjpmodes 108.200] "Kiss the Ring" code: lamp ls_left_hot_rail ff2020\n'
        '[jjpmodes 109.000] "Kiss the Ring" code: lamp ls_left_hot_rail off\n'
        '[jjpmodes 109.500] "Kiss the Ring" its code: PULSE coil_motor_shaker 100 ms (the game\'s own pulse is the most)\n'
        '[jjpmodes 109.600] "Kiss the Ring" its code: coil_flash_bulb_topper NOT fired (the game is driving it)\n'
        '[jjpmodes 200.000] "Kiss the Ring": its stage is off the screen\n')
    log = kv.read_log(str(tmp_path / "jjpmodes.log"))
    ran_as = {swap.get(n, n): n for n in names}
    lamps, coils = kv.events(log, ran_as)
    assert [(ran_as[n], rgb) for _t, n, rgb in lamps] == [("ls_gi", 0x991212), ("ls_hotrail_l", 0xff2020), ("ls_hotrail_l", None)]
    assert [n for _t, n in coils] == ["coil_motor_shaker"]             # a coil the game refused is not shown
    assert kv.window(log) == (97.5, 201.5)
    (tmp_path / "sound.txt").write_text(
        "# stream 20:00:00: format 1, 2 ch, 44100 Hz, 32 bit\n# wav /x/sound.1.wav\n# its 32-bit samples are floats\n"
        + "".join("%.2f 0.0100 \n" % (1000 + k / 10.0) for k in range(100)))
    assert kv.sound_at(str(tmp_path), 1004.0) == ("/x/sound.1.wav", 4.0)
    assert kv.sound_at(str(tmp_path), 5000.0) == (None, 0.0)
    base, boxes = kv.draw_strip(kv.GROUPS, (kv.ImageFont.load_default(), kv.ImageFont.load_default()))
    assert base.size == (kv.W, kv.H) and set(boxes) == set(names) and max(b[2] for b in boxes.values()) <= kv.W
