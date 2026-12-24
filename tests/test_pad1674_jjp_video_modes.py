"""PAD-1674: video modes on JJP games - the build (plugins/jjp/video_modes.py), the checker and stager
(tools/jjp_emu/mkjjpmodes.py), the cabinet's button words (core/video_mode/compiler.py), the runtime's API and its
build (tools/jjp_emu/jjp_vmode.c, buildmods.sh) and the Modes / Video modes tabs on a JJP title.

The play itself is proven in the emulator on Wonka 03.03 (scripts/proof_pad1674_rig.py, docs/plans/video_mode_maker.md
"PAD-1674")."""
import json
import os
import re

import pytest

from pinball_decryptor.core.video_mode import compiler as C
from pinball_decryptor.core.video_mode import document as D
from pinball_decryptor.core.video_mode import kinds as K
from pinball_decryptor.plugins.jjp import custom_modes as CM
from pinball_decryptor.plugins.jjp import video_modes as JV

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(REPO, "tools", "jjp_emu")
WONKA, GNR = "Wonka-v03.03", "GunsNRoses-v03.03"


@pytest.fixture
def modes_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_JJP_MODES_DIR", str(tmp_path / "jjp_modes"))
    return tmp_path / "jjp_modes"


def _mk():
    import sys
    sys.path.insert(0, EMU)
    import mkjjpmodes
    return mkjjpmodes


# ------------------------------------------------------------------------------------ the cabinet's buttons
def test_start_button_words_swap_only_the_third_buttons_words():
    plain = C.fixed_strings()
    assert plain == C.FIXED_STRINGS
    start = C.fixed_strings(C.START_BUTTON_WORDS)
    assert len(start) == len(plain)
    changed = {a: b for a, b in zip(plain, start) if a != b}
    assert changed == {"ACTION  FIRE": "START  FIRE", "ACTION": "START", "MASH ACTION!": "MASH START!",
                       "HOLD ACTION": "HOLD START", "A": "S"}


def test_a_start_cabinet_compiles_its_own_prompts_and_nothing_else():
    doc, _art = K.new_doc("mash", "masher", "Masher")
    a = C.compile_doc(doc)
    b = C.compile_doc(doc, words=C.START_BUTTON_WORDS)
    assert a.ok and b.ok
    assert a.pack != b.pack
    assert b"MASH START!" in b.pack and b"MASH ACTION!" not in b.pack
    assert b"MASH ACTION!" in a.pack


def test_every_title_names_its_third_button_from_its_own_switches():
    for label, want in ((WONKA, "START"), ("ToyStory-v02.04", "START"), ("DialedIn-v02.02", "START"),
                        ("WizardOfOz-v08.02", "START"), (GNR, "ACTION"), ("Godfather-v02.03", "ACTION"),
                        ("EltonJohn-v02.03", "ACTION"), ("Pirates-v01.01", "ACTION"), ("Hobbit-v04.02", "ACTION"),
                        ("CHAKAs_LOTLJ_V1.0_GNR_LE_3.03", "ACTION")):
        sw, word = JV.third_button(label)
        assert word == want, label
        assert sw == ("dswitch_start" if want == "START" else "dswitch_action_button")
        assert JV.button_words(label) == ({} if want == "ACTION" else C.START_BUTTON_WORDS)


def test_each_title_that_runs_modes_has_a_ball_holder_to_start_from():
    for label in (WONKA, GNR, "Godfather-v02.03", "Hobbit-v04.02", "ToyStory-v02.04", "EltonJohn-v02.03",
                  "Pirates-v01.01", "DialedIn-v02.02", "WizardOfOz-v08.02", "CHAKAs_LOTLJ_V1.0_GNR_LE_3.03"):
        h = JV.holder_switches(label)
        assert h, label
        assert not any("trough" in s or "lockup" in s for s in h)
    assert JV.holder_switches(WONKA)[0].startswith("switch_vuk_")          # a VUK first
    assert "switch_vuk_tv" in JV.holder_switches(WONKA)


def test_the_place_says_the_screens_and_their_bars():
    pl = JV.place(WONKA)
    assert pl["button"] == "START" and pl["kind"] == "jjp"
    by = {(s["w"], s["h"]): s for s in pl["screens"]}
    assert by[(1360, 768)]["scale"] == 1.0 and by[(1360, 768)]["bars"] == "none"
    # 1920x1080 is 16:9 and the stage 1360:768 (a hair narrower): 1080/768, with 4 px left and right
    assert by[(1920, 1080)]["scale"] == 1.4062 and by[(1920, 1080)]["bars"] == "4 px left and right"
    assert by[(1680, 1050)]["scale"] == 1.2353 and by[(1680, 1050)]["bars"] == "51 px top and bottom"
    assert by[(1366, 768)]["bars"] == "3 px left and right"


# ------------------------------------------------------------------------------------ the build
def _starter(label, kind="mash", title="Masher"):
    slug, fn = JV.new_video_mode(label, title, kind)
    return slug, fn


def test_new_video_mode_writes_its_document_and_the_mode_that_plays_it(modes_dir):
    slug, fn = _starter(WONKA)
    assert os.path.isfile(JV.doc_path(WONKA, slug))
    v = CM.read_mode(WONKA, fn)
    assert v["video_mode"] == slug and v["start"] == JV.holder_switches(WONKA)[0]
    assert v["game_modes"] == "hold" and v["complete"] == "0"
    rows = {m["file"]: m for m in CM.list_modes(WONKA)}
    assert rows[fn]["kind"] == "video" and rows[fn]["video"] == slug
    assert CM.mode_kind(WONKA, fn) == "video"
    assert JV.mode_file_of(WONKA, slug) == fn
    assert JV.video_slugs(WONKA) == [slug]


def test_the_build_writes_what_the_runtime_reads_and_the_check_passes(modes_dir):
    slug, fn = _starter(WONKA)
    modes, problems = CM.check(WONKA)            # the check builds it first
    assert problems == [], problems
    root = CM.title_dir(WONKA)
    files = JV.machine_files(WONKA, slug)
    assert slug + ".vmpack" in files and slug + ".vmcfg" in files and slug + ".quiet.wav" in files
    cfg = open(os.path.join(root, slug + ".vmcfg"), encoding="utf-8").read().splitlines()
    assert "action dswitch_start" in cfg and "seed 1" in cfg
    pics = [ln.split() for ln in cfg if ln.startswith("pic ")]
    assert pics and all(os.path.isfile(os.path.join(root, w[2])) for w in pics)
    assert any(int(w[1]) >= C.FONT_ATLAS_BASE for w in pics)               # its font sheet too
    for ln in cfg:
        w = ln.split()
        if w and w[0] == "sound":
            assert w[2] in ("bed", "call", "callout") and os.path.isfile(os.path.join(root, w[3]))
    pack = open(os.path.join(root, slug + ".vmpack"), "rb").read()
    comp, _ = JV.compile_for_machine(WONKA, slug, D.load(JV.doc_path(WONKA, slug)))
    assert pack == comp.pack                                              # the player's compile for this title
    assert b"MASH START!" in pack
    staged = [n for n, _ in _mk().folder_files(root)]
    for n in files + [fn]:
        assert n in staged, n
    assert not any(n.endswith(".json") for n in staged)                  # the document stays home
    stamp = json.load(open(os.path.join(JV.doc_dir(WONKA, slug), JV.STAMP_DIR, "build.json")))
    assert stamp["button"] == "START" and stamp["pack_bytes"] == len(pack)
    assert JV.build(WONKA, slug) is False                                 # the same inputs: nothing written again


def test_an_action_cabinet_builds_with_its_action_words(modes_dir):
    slug, _fn = _starter(GNR)
    JV.refresh(GNR)
    root = CM.title_dir(GNR)
    assert "action dswitch_action_button" in open(os.path.join(root, slug + ".vmcfg")).read()
    assert b"MASH ACTION!" in open(os.path.join(root, slug + ".vmpack"), "rb").read()


def test_a_broken_document_is_a_check_problem_not_a_crash(modes_dir):
    slug, _fn = _starter(WONKA)
    with open(JV.doc_path(WONKA, slug), "w") as f:
        f.write("{ not json")
    _modes, problems = CM.check(WONKA)
    assert any("video_mode.json does not load" in p for p in problems)


def test_the_checker_names_a_missing_built_file(modes_dir):
    slug, fn = _starter(WONKA)
    JV.refresh(WONKA)
    root = CM.title_dir(WONKA)
    first = sorted(n for n in JV.machine_files(WONKA, slug) if n.endswith(".png"))[0]
    os.remove(os.path.join(root, first))
    _m, problems = _mk().check_modes(str(root), CM.load_port(WONKA))
    assert any(first in p for p in problems)
    os.remove(os.path.join(root, slug + ".vmpack"))
    _m, problems = _mk().check_modes(str(root), CM.load_port(WONKA))
    assert any(slug + ".vmpack is not in the mode folder" in p for p in problems)


def test_deleting_the_mode_takes_its_video_mode_with_it(modes_dir):
    slug, fn = _starter(WONKA)
    JV.refresh(WONKA)
    assert JV.machine_files(WONKA, slug)
    CM.delete_mode(WONKA, fn)
    assert not JV.machine_files(WONKA, slug)
    assert not os.path.exists(JV.doc_dir(WONKA, slug))


# ------------------------------------------------------------------------------------ the runtime
def test_the_api_header_and_the_runtime_agree_on_the_video_calls():
    h = open(os.path.join(EMU, "modes", "sdk", "jjp_mode.h"), encoding="utf-8").read()
    rt = open(os.path.join(EMU, "jjp_vmode.c"), encoding="utf-8").read()
    api = re.search(r"#define JM_API (\d+)\b", h)
    assert api and int(api.group(1)) >= 3   # the video calls came in API 3; later APIs keep them
    for fn in ("jm_video_outcome", "jm_video_score", "jm_video_paid", "jm_video_playing"):
        assert re.search(r"\b%s\(void\);" % fn, h), fn
        assert re.search(r"JMAPI [a-z ]+%s\(void\)" % fn, rt), fn
    main = open(os.path.join(EMU, "jjpmodes.c"), encoding="utf-8").read()
    assert '#include "jjp_vmode.c"' in main
    for k in ("video_mode", "video_hold"):
        assert '"%s"' % k in main and k in _mk().KEYS


def test_buildmods_links_the_app_players_engine():
    sh = open(os.path.join(EMU, "buildmods.sh"), encoding="utf-8").read()
    assert "core/video_mode/engine" in sh and "vm_engine.c" in sh and '"$VMOBJ"' in sh
    eng = os.path.join(REPO, "pinball_decryptor", "core", "video_mode", "engine")
    assert os.path.isfile(os.path.join(eng, "vm_engine.c"))
    assert os.path.normpath(os.path.join(EMU, "..", "..", "pinball_decryptor", "core", "video_mode", "engine")) == os.path.normpath(eng)


def test_a_changed_runtime_or_engine_builds_the_runtime_again(tmp_path, monkeypatch):
    iso = tmp_path / "Wonka-v03.03.iso"
    iso.write_bytes(b"x")
    monkeypatch.setenv("PAD_JJP_MODES_DIR", str(tmp_path / "m"))
    a = CM.runtime_path(str(iso))
    real_open = open
    def fake_open(p, *a2, **kw):
        if str(p).endswith("jjp_vmode.c"):
            import io
            return io.BytesIO(b"changed")
        return real_open(p, *a2, **kw)
    monkeypatch.setattr("builtins.open", fake_open)
    assert CM.runtime_path(str(iso)) != a


def test_the_runtime_draws_the_list_as_the_backend_contract_says():
    rt = open(os.path.join(EMU, "jjp_vmode.c"), encoding="utf-8").read()
    # normal blend ONE, INVERSE_ALPHA; add ONE, ONE; premultiplied tints; one uniform scale, centred
    assert "b == PM_BLEND_ADD ? 1 /*ONE*/ : 3 /*INVERSE_ALPHA*/" in rt
    assert "float s = W / sw < H / sh ? W / sw : H / sh, ox = (W - sw * s) / 2, oy = (H - sh * s) / 2;" in rt
    assert "a = (float)(c & 0xff) / 255.0f * alpha" in rt
    assert "gx_end();" in rt                      # the game's blender and transform put back
    assert "strtol" not in re.sub(r"/\*.*?\*/", "", rt, flags=re.S)    # glibc 2.38+ names __isoc23_strtol


# ------------------------------------------------------------------------------------ the tabs
def test_the_video_modes_tab_on_a_jjp_title(modes_dir, tmp_path):
    from tests.webui_harness import web_app
    with web_app(tmp_path / "app") as w:
        vm = w.window.service("vmodes")
        w.run(lambda: vm.use_jjp(WONKA))
        w.drain()
        assert vm._folder() == CM.title_dir(WONKA)
        assert vm._words() == C.START_BUTTON_WORDS
        st = w.state("vmodes")
        assert st["machine"] == "jjp" and st["place"]["game"] and st["place"]["button"] == "START"
        slug = w.run(lambda: vm.new_mode("Tug of War", "tug"))
        w.drain()
        assert slug and JV.mode_file_of(WONKA, slug)
        assert os.path.isfile(JV.doc_path(WONKA, slug))
        assert [m["slug"] for m in w.state("vmodes")["modes"]] == [slug]
        comp = vm._compile(vm._doc)
        assert comp.ok
        w.run(vm.use_stern)
        w.drain()
        assert w.state("vmodes")["place"] is None and w.state("vmodes")["machine"] == "spike2"


# ------------------------------------------------------------------------------------ every title, statically
def test_the_port_reports_video_section_names_what_a_play_needs():
    import sys
    sys.path.insert(0, EMU)
    import jjpport

    class E:
        def __init__(self, names):
            self.syms = {n: (0x1000, 8) for n in names}
    full = ["_Z28jjpe_is_left_flipper_pressedv", "_Z29jjpe_is_right_flipper_pressedv", "_Z20jjpe_flippers_activeb",
            "_ZN7Flipper13realtime_workEv", "_ZN7Flipper11get_flipperEi", "_ZN7Flipper17get_flipper_countEv",
            "_Z29ball_search_pause_ball_searchv", "_ZN4HookI9HookTilt_iE4listE", "_ZN3VUK4kickEi",
            "_ZN15MultiballDevice4kickEi", "dswitch_start", "_Z28jjpe_is_start_button_pressedv"]
    v = jjpport.video(E(full), set(jjpport.VIDEO_ALLEGRO))
    assert v["can_play"] and v["missing"] == []
    assert v["kick_classes"] == ["MultiballDevice", "VUK"] and v["third_button"] == "dswitch_start"
    assert v["third_button_level"] == "_Z28jjpe_is_start_button_pressedv"
    v = jjpport.video(E([n for n in full if "flippers_active" not in n and "kick" not in n]), {"al_load_bitmap"})
    assert not v["can_play"]
    assert "flippers_off" in v["missing"] and "hold" in v["missing"] and "al_clone_bitmap" in v["missing"]
    # every symbol the report checks is one the runtime asks the game for
    rt = (open(os.path.join(EMU, "jjp_vmode.c"), encoding="utf-8").read()
          + open(os.path.join(EMU, "jjpmodes.c"), encoding="utf-8").read())
    for names in jjpport.VIDEO_PIECES.values():
        for n in names:
            assert '"%s"' % n in rt, n
    for n in jjpport.VIDEO_ALLEGRO:
        assert n in rt or n in open(os.path.join(EMU, "jjpmodes.c"), encoding="utf-8").read(), n


def test_a_clips_own_sound_goes_beside_it(tmp_path):
    import shutil
    import subprocess
    from pinball_decryptor.core.video_mode import sound as SND
    ff = SND._ffmpeg()
    if not shutil.which(ff) and not os.path.isfile(ff):
        pytest.skip("no ffmpeg")
    quiet, loud = str(tmp_path / "quiet.mp4"), str(tmp_path / "loud.mp4")
    subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=blue:s=64x36:d=1", "-pix_fmt", "yuv420p", quiet],
                   check=True)
    subprocess.run([ff, "-v", "error", "-y", "-i", quiet, "-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-shortest",
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", loud], check=True)
    assert JV._clip_sound(quiet, str(tmp_path / "q.wav")) == ""
    assert not os.path.exists(tmp_path / "q.wav")
    out = JV._clip_sound(loud, str(tmp_path / "l.wav"))
    import wave
    with wave.open(out) as w:
        assert (w.getframerate(), w.getnchannels()) == (48000, 2) and w.getnframes() > 40000
    rt = open(os.path.join(EMU, "jjp_vmode.c"), encoding="utf-8").read()
    assert "vm_clip_sound(ev->a, 1)" in rt and "v->clip_wav[c]" in rt


def test_a_button_with_no_level_read_reports_its_releases_for_the_play():
    rt = open(os.path.join(EMU, "jjp_vmode.c"), encoding="utf-8").read()
    assert "#define VMJ_SW_FLAGS 0x20" in rt
    assert "if (vmp.edges) return vmp.act_down;" in rt
    assert "vm_edges(1);" in rt and "vm_edges(0);" in rt          # set when a play begins, put back when it ends
    assert "(*f & 0xc0) || !(*f & 0x02)" in rt                      # only on flags laid out as Wonka's
    import collections
    sizes = collections.Counter()
    for label in ("Wonka-v03.03", "GunsNRoses-v03.03", "EltonJohn-v02.03", "Godfather-v02.03", "Pirates-v01.01",
                  "ToyStory-v02.04", "Hobbit-v04.02", "DialedIn-v02.02", "WizardOfOz-v08.02"):
        sizes[(CM.load_port(label) or {}).get("switch_object_bytes")] += 1
    assert list(sizes) == [104]                                     # one Switch class on every title


def test_a_play_started_with_the_ball_rolling_waits_for_a_holder_with_the_flippers_live():
    """PAD-1785: a play that began with no holder holding the ball (a mode's award, Start mode now) kept the flippers
    off over a live ball. It waits now: the flippers the player's, shots counted, nothing drawn, until a holder's
    switch sees the ball; ended first, it was not played and the flippers were never touched."""
    rt = open(os.path.join(EMU, "jjp_vmode.c"), encoding="utf-8").read()
    mods = open(os.path.join(EMU, "jjpmodes.c"), encoding="utf-8").read()
    begin = rt[rt.index("static void vm_begin(pm_t *m)"):rt.index("static void vm_go(vmode_t *v)\n{")]
    go = rt[rt.index("static void vm_go(vmode_t *v)\n{"):rt.index("static void vm_ball_came(int si)")]
    assert "fl_set(FL_VIDEO, 1" not in begin and "fl_set(FL_VIDEO, 1" in go
    assert "vmp.waiting = 1;" in begin and begin.index("vmp.waiting = 1;") < begin.index("vm_go(v);")
    # a holder counts only when its switch just saw the ball, a named one too
    pick = rt[rt.index("static void *vm_pick_holder"):rt.index("static long vm_go_seed")]
    assert pick.count("now_ms() - vm_last_sw_at < 3000") == 1 and "(!*v->hold || !strcmp(vm_holders[i].name, v->hold))" in pick
    # while it waits: the game's shots count, the third button is the game's, no engine step,
    # and nothing drawn but, when the mode asked for it, the SHOOT THE SCOOP banner over the game's screen (PAD-1801)
    assert "static int vmp_on_any(void) { return vmp.on && !vmp.waiting; }" in rt
    assert "if (si != vmp.act_si || !vmp.on || vmp.waiting) return 0;" in rt
    assert "if (!vmp.on || vmp.waiting || vmp.m != m) return;" in rt
    assert "if (vmp.waiting) { vm_draw_prompt(v, m); return; }" in rt[rt.index("static void vm_frame(pm_t *m)"):]
    prompt = rt[rt.index("static void vm_draw_prompt("):rt.index("static void vm_frame(pm_t *m)")]
    assert '"SHOOT THE SCOOP"' in prompt and "gx_begin" in prompt and "gx_end" in prompt
    assert prompt.index("if (!v->wait_banner)") < prompt.index("gx_begin")      # off unless the mode asks
    assert 'else if (!strcmp(k, "wait_banner")) v->wait_banner =' in rt
    assert "the banner comes down - the play starts" in rt and "the banner comes down - it ended unplayed" in rt
    # the holder's switch starts it, before the game handles the shot
    sw = mods[mods.index("static void on_switch(int si)"):]
    assert sw.index("vm_ball_came(si)") < sw.index("if (vmp_on_any()) return;")
    fin = rt[rt.index("static void vm_finish(const char *why, int outside)"):]
    assert fin.index("if (vmp.waiting)") < fin.index("vm_say_end(why);")
    assert "not played - %s while it waited for the ball" in fin


def test_a_waiting_play_sees_its_ball_land_in_any_playfield_holder():
    """PAD-1800: on Wonka the waiting play never started: a holder's switch reaches vm_ball_came only through the
    switch wrappers, and only the shots and the third button were wrapped. Every playfield holder's switch is wrapped
    now, before the wrapping loop; the game's own places (system_*, the trough) are not, so a drain or a ball in the
    shooter lane never starts a play. Proven on the rig: Night Harbour from the TV target, ball into the TV VUK."""
    rt = open(os.path.join(EMU, "jjp_vmode.c"), encoding="utf-8").read()
    mods = open(os.path.join(EMU, "jjpmodes.c"), encoding="utf-8").read()
    inst = rt[rt.index("static void vm_install(void)"):]
    inst = inst[:inst.index("\n}\n")]
    wrap = inst[inst.index("for (int i = 0; i < vm_nholders; i++)"):]
    wrap = wrap[:wrap.index("sw_index(vm_holders[i].sw);")]
    assert 'strncmp(vm_holders[i].name, "system_", 7)' in wrap and '!strstr(vm_holders[i].name, "trough")' in wrap
    assert inst.index("hb_install();") < inst.index("sw_index(vm_holders[i].sw);")   # the places found first
    hb = rt[rt.index("static void hb_install(void)"):]
    assert "walk_dynsym(cb_holders);" in hb[:hb.index("\n}\n")]
    start = mods[mods.index("vm_install();"):]
    assert start.index("vm_install();") < start.index("for (int i = 0; i < nwsw; i++)")   # wrapped with the shots


# ------------------------------------------------------------------------------- every title's verdict, as shipped
def _ports():
    d = os.path.join(EMU, "modes", "ports")
    for f in sorted(os.listdir(d)):
        if f.endswith(".json") and not f.endswith(".live.json"):
            yield f[:-5], json.load(open(os.path.join(d, f), encoding="utf-8"))


def test_every_title_that_runs_modes_carries_its_video_verdict():
    """The Video modes editor says whether a title can play one from its port report's ``video`` section (read off the
    title's own root by jjpport.py --video-into); a title without it shows nothing, so every mode-running title has it,
    its third button is the one the prompts and the editor name, and the plan's table is filled in for it."""
    plan = open(os.path.join(REPO, "docs", "plans", "pad1674_video_modes_on_jjp.md"), encoding="utf-8").read()
    assert "{{" not in plan
    table = plan.split("## The verdict per title", 1)[1].split("## Decisions", 1)[0]
    seen = 0
    for label, p in _ports():
        v = p.get("video")
        if not p.get("can_run_modes"):
            assert v is None or not v.get("can_play"), label
            continue
        seen += 1
        assert v is not None, label + ": no video section"
        assert isinstance(v["can_play"], bool) and v["can_play"] == (not v["missing"]), label
        assert v["third_button"] == JV.third_button(label)[0], label
        assert JV.place(label)["can_play"] is v["can_play"], label
    assert seen == 10
    assert table.count("| **plays** |") + table.count("| does not play") == seen
