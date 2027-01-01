"""PAD-2032: custom rule modes on Pinball Brothers games (tools/pb_modes, tools/padvm/pbmodes.h, the Modes tab).

Tk-free: the port reports, the checker's PB answers, padmodes.cfg, the update Build writes, the card -> title match
and the tab's mixin on a stand-in window. The runtime itself is proven on the emulator (tools/pb_modes/proof_pbmodes.sh).
"""
import io
import json
import os
import tarfile

import pytest

from pinball_decryptor.plugins.pb import custom_modes as PM
from pinball_decryptor.plugins.pb import video_modes as PV

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLES = os.path.join(ROOT, "tools", "pb_modes", "examples", "queen-2.1G")


@pytest.fixture
def mk():
    return PM.mk()


@pytest.fixture
def queen():
    return PM.load_port("queen-2.1G")


def test_every_title_and_version_has_a_port():
    """Mode features go on every version of every PB title the library holds (Alien 4.1.2 is stripped: its port is
    read with 4.1.1's help)."""
    have = set(PM.labels())
    for want in ("queen-2.1G", "abba-1.45", "abba-1.41", "alien-4.1.1", "alien-4.1", "predator-1.0.1",
                 "predator-1.0"):
        assert want in have


@pytest.mark.parametrize("label", PM.labels())
def test_a_port_holds_what_the_runtime_needs(label, mk):
    p = PM.load_port(label)
    assert p["engine"] == "freewpc" and p["proto"] in ("io", "fast")
    for k in ("score", "sound", "sol", "lamp_set", "in_game", "in_tilt", "in_bonus", "player_up", "ball_up",
              "valid_playfield", "scores", "lamp_modes"):
        assert int(p["addr"][k], 16) > 0, k
    assert p["prog_size"] > 0 and len(p["prog_fnv"]) == 16
    assert len(p["switches"]) > 40 and len(p["lamps"]) > 100 and len(p["coils"]) > 10 and len(p["sounds"]) > 300
    assert p["start_events"] == mk.START_EVENTS
    # a switch name is one word, lower case (a mode line is a list of them)
    assert all(n == n.lower() and " " not in n for n in p["switches"])


def test_the_example_modes_pass_the_check(mk, queen):
    modes, problems = mk.check(EXAMPLES, queen)
    assert problems == [] and len(modes) == 2


def test_the_check_says_why_in_pb_words(tmp_path, mk, queen):
    (tmp_path / "title.cfg").write_text("game = queen\n")
    (tmp_path / "1_x.mode").write_text("name = X\nstart = left_orbit_top\ncoil_hold = RIGHT_ORBIT_POST 900\n"
                                       "penalty = left_vuk 100\ncoil_start = BEACON_TOPPER 200\n"
                                       "multiball_on = code\n")
    _modes, problems = mk.check(str(tmp_path), queen)
    text = "\n".join(problems)
    assert "penalty" in text                            # a PB mode can only add points
    assert "write the coil's name alone" in text
    assert "coil_hold is off on this title until title.cfg says coil_holds = on" in text
    assert "multiball_on" in text                       # a switch's name, or nothing: no "code" on a PB game
    assert "DMD" not in text and "Spike 2" not in text


#: PAD-2034: the 20 keys the PB runtime learned (Spooky's MODES.md)
NEW_KEYS = ("multiball", "multiball_on", "add_ball", "ball_save", "coil_hold", "coil_hold_on", "lamp_color",
            "lamp_blink", "sound_channel", "music", "picture", "picture_at", "video", "video_at", "video_loop",
            "start_after", "inside", "font_title", "font_value", "font_timer")


@pytest.mark.parametrize("label", PM.labels())
def test_every_port_runs_all_twenty_keys(label, mk):
    p = PM.load_port(label)
    assert p["keys_not_here"] == []
    for k in ("ball_set", "save_add", "tm_running", "ball_save_mode", "live_balls", "sol_general", "sol_stop",
              "music_off", "music_on", "lamp_colors"):
        assert int(p["addr"][k], 16) > 0, k
    assert p["coil_holds"] and set(p["coil_holds"]) <= set(p["coils"])
    assert p["game_modes"] and set(p["game_modes"]) == set(p["game_mode_addr"])
    assert all(kind in ("timed", "mb") for kind, _a in p["game_mode_addr"].values())
    assert p["fonts"] and all(f.lower().endswith(".ttf") for f in p["fonts"])
    shown = {k for _g, ks in PM.FORM_GROUPS for k in ks}
    assert set(NEW_KEYS) <= shown


def test_the_twenty_keys_reach_padmodes_cfg(tmp_path, mk, queen):
    d = tmp_path / "m"
    d.mkdir()
    (d / "title.cfg").write_text("game = queen\ncoil_holds = on\nlamp_color = ff8000\nlamp_blink = 2\n")
    for f in ("tune.ogg", "hit.wav", "pic.png", "clip.mp4"):
        (d / f).write_bytes(b"x")
    (d / "1_big.mode").write_text(
        "name = big\ntitle = BIG\nstart = right_ramp_made\nshots = captive_ball\nseconds = 30\n"
        "multiball = 3 8\nmultiball_on = right_orbit_top\nadd_ball = left_orbit_top 2\nball_save = 10\n"
        "coil_hold = RIGHT_ORBIT_POST 1500 10\ncoil_hold_on = start\nlamps = SHOOT_AGAIN INSTRUMENT_1\n"
        "music = tune.ogg\nsound_start = hit.wav\nsound_channel = speech\npicture = pic.png\n"
        "picture_at = 10 10 30 30\nvideo = clip.mp4\nvideo_at = 50 0 50 50\nvideo_loop = no\n"
        "font_title = AvenirBlack.ttf\nfont_value = AvenirBlack.ttf\nfont_timer = AvenirBlack.ttf\n")
    (d / "2_inner.mode").write_text("name = inner\ninside = big\nstart = left_ramp_made\nstart_after = championmb\n"
                                    "lamps = SHOOT_AGAIN\nlamp_color = 00ff00\nlamp_blink = 0\n")
    out = tmp_path / "out"
    p, modes = mk.build_cfg(str(d), queen, str(out))
    text = open(p, encoding="utf-8").read()
    sw, co = queen["switch_ids"], queen["coil_ids"]
    for line in ("multiball 3 8", "multiball_on %d" % sw["right_orbit_top"], "add_ball 2 %d" % sw["left_orbit_top"],
                 "ball_save 10", "hold %d 1500 10" % co["RIGHT_ORBIT_POST"], "hold_on 1", "lamp_mode 3",
                 "lamp_rgb f0800", "lamp_mode 1", "lamp_rgb f00", "sound_channel 2", "snd_start_file modes_hit.wav",
                 "music modes_tune.ogg", "picture modes_pic.png", "picture_at 10 10 30 30", "video modes_clip.mp4",
                 "video_at 50 0 50 50", "video_loop 0", "font_title AvenirBlack.ttf", "font_timer AvenirBlack.ttf",
                 "inside 0", "after m %s" % queen["game_mode_addr"]["championmb"][1]):
        assert "\n%s\n" % line in text, line
    for f in ("tune.ogg", "hit.wav", "pic.png", "clip.mp4"):         # the media go beside the cfg, into pad/vm
        assert (out / ("modes_" + f)).is_file()


def test_start_after_any_is_every_game_mode(tmp_path, mk, queen):
    (tmp_path / "title.cfg").write_text("game = queen\n")
    (tmp_path / "1_a.mode").write_text("name = a\nstart_after = any\n")
    modes, problems = mk.check(str(tmp_path), queen)
    assert problems == []
    assert mk.cfg_text(modes, queen).count("\nafter ") == len(queen["game_modes"])


def test_lamp_blink_and_colour_in_the_games_own_terms(mk):
    assert [mk.blink_mode(n) for n in (0, 1, 2, 4, 10)] == [1, 2, 3, 4, 5]
    assert mk.lamp_rgb("ff8000") == 0xf0800 and mk.lamp_rgb("000000") == 0


def test_the_runtime_runs_the_twenty_keys():
    h = open(os.path.join(ROOT, "tools", "padvm", "pbmodes.h"), encoding="utf-8").read()
    for k in ("\"inside\"", "\"after\"", "\"multiball\"", "\"multiball_on\"", "\"add_ball\"", "\"ball_save\"",
              "\"hold\"", "\"hold_on\"", "\"lamp_mode\"", "\"lamp_rgb\"", "\"sound_channel\"", "\"music\"",
              "\"picture\"", "\"video\"", "\"picture_at\"", "\"video_at\"", "\"video_loop\"", "\"font_title\"",
              "\"font_value\"", "\"font_timer\""):
        assert "!strcmp(k, %s)" % k in h, k
    assert "HOOK int Mix_AllocateChannels" in h and "gst_app_sink_try_pull_sample" in h and "IMG_Load" in h


def test_padmodes_cfg_names_the_games_own_ids(tmp_path, mk, queen):
    p, modes = mk.build_cfg(EXAMPLES, queen, str(tmp_path))
    text = open(p, encoding="utf-8").read()
    assert "\nprog %d %s\n" % (queen["prog_size"], queen["prog_fnv"]) in text
    for name in ("score", "sound", "sol", "lamp_set", "lamp_modes"):
        assert "addr %s %s" % (name, queen["addr"][name]) in text
    sw = queen["switch_ids"]
    assert "start %d" % sw["left_ramp_made"] in text
    assert "title RAMP FRENZY" in text


def _stand_in(tmp_path, label, prog=b"\x7fELF stand-in game program"):
    """A port of *label* re-pinned to a stand-in program, and a pb*.upd carrying it."""
    port = dict(PM.load_port(label), prog_size=len(prog), prog_fnv="%016x" % PM.mk().fnv64(prog))
    ports = tmp_path / "ports"
    ports.mkdir(exist_ok=True)
    (ports / (label + ".json")).write_text(json.dumps(port))
    upd = tmp_path / port["update_name"]
    with tarfile.open(upd, "w:gz") as tf:
        where = "opt/game/pinprog" if port["proto"] == "fast" else "game/%s/pinprog" % port["game"]
        for n, data in ((where, prog), (where.replace("pinprog", "vidprog"), b"vid")):
            ti = tarfile.TarInfo(n)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    return str(ports), str(upd)


@pytest.fixture
def modes_home(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_PB_MODES_DIR", str(tmp_path / "home"))
    return tmp_path / "home"


def test_build_writes_a_small_update_with_the_runtime_and_modes(tmp_path, monkeypatch, modes_home):
    ports, upd = _stand_in(tmp_path, "queen-2.1G")
    monkeypatch.setattr(PM, "ports_dir", lambda: ports)
    assert PM.label_for_card(upd) == "queen-2.1G"
    out = str(tmp_path / "out" / PM.IO_OUT_NAME)
    os.makedirs(os.path.dirname(out))
    PM.build("queen-2.1G", upd, out)
    with tarfile.open(out) as tf:
        names = tf.getnames()
        conf = tf.extractfile("etc/pinball.conf").read().decode()
        cfg = tf.extractfile("game/queen/pad/vm/padmodes.cfg").read().decode()
    assert "game/queen/pad/padvm_pbio.so" in names and "game/queen/pad/pinprog.md5" in names
    assert "LD_PRELOAD=$gamedir/pad/padvm_pbio.so" in conf
    assert "mode" in cfg and not any(n.endswith(".vmcfg") for n in names)


def test_build_on_predator_is_the_next_delta(tmp_path, monkeypatch, modes_home):
    ports, upd = _stand_in(tmp_path, "predator-1.0.1")
    monkeypatch.setattr(PM, "ports_dir", lambda: ports)
    (modes_home / "predator-1.0.1").mkdir(parents=True)
    (modes_home / "predator-1.0.1" / "title.cfg").write_text("game = predator\n")
    p = PM.load_port("predator-1.0.1")
    (modes_home / "predator-1.0.1" / "1_a.mode").write_text("name = A\nstart = %s\nshots = %s\n"
                                                           % (p["switches"][10], p["switches"][11]))
    assert PM.check("predator-1.0.1")[1] == []
    out = PM.default_out("predator-1.0.1", upd, str(tmp_path / "o"))
    assert out.endswith("pbpp_predator_game_1_0_1_1.upd")
    os.makedirs(os.path.dirname(out))
    PM.build("predator-1.0.1", upd, out)
    with tarfile.open(out) as tf:
        names = tf.getnames()
    assert "opt/game/pad/vm/padmodes.cfg" in names and "opt/game/pinprog.pad" in names


def test_build_refuses_another_build_of_the_program(tmp_path, monkeypatch, modes_home):
    ports, _upd = _stand_in(tmp_path, "queen-2.1G")
    monkeypatch.setattr(PM, "ports_dir", lambda: ports)
    (tmp_path / "x").mkdir()
    _p2, other = _stand_in(tmp_path / "x", "queen-2.1G", prog=b"another program")
    with pytest.raises(ValueError, match="another build"):
        PM.build("queen-2.1G", other, str(tmp_path / "pbpad_modes.upd"))


def test_the_update_writers_take_modes_without_a_video_mode(tmp_path):
    vm = tmp_path / "vm"
    vm.mkdir()
    with pytest.raises(ValueError, match="no video mode or custom modes"):
        PV.write_update(str(vm), "queen", b"prog", str(tmp_path / "pbpad_x.upd"))
    (vm / PV.MODES_CFG).write_text("prog 1 0\n")
    (vm / "padmodes.shared").write_bytes(b"\0" * 8)
    names = PV.write_update(str(vm), "queen", b"prog", str(tmp_path / "pbpad_x.upd"))
    assert "game/queen/pad/vm/padmodes.cfg" in names
    assert not any(n.endswith("padmodes.shared") for n in names)


def test_a_title_folder_is_seeded_from_the_examples(modes_home):
    files = [m["file"] for m in PM.list_modes("queen-2.1G")]
    assert files == ["1_ramp_frenzy.mode", "2_orbit_rush.mode"]
    fn = PM.new_mode("queen-2.1G", "Jet Blast")
    assert fn == "3_jet_blast.mode"
    assert PM.read_mode("queen-2.1G", fn)["title"] == "JET BLAST"
    PM.delete_mode("queen-2.1G", fn)
    assert PM.read_title("queen-2.1G")["game"] == "queen"


def test_the_form_shows_only_keys_the_runtime_runs(mk):
    shown = {k for _g, ks in PM.FORM_GROUPS for k in ks} | set(PM.TITLE_FORM)
    assert not shown & set(PM.ms().keys_not_here(PM.load_port("queen-2.1G")))
    assert shown <= set(PM.ms().KEYS) | set(PM.ms().TITLE_KEYS)


# ---------------------------------------------------------------------------- the tab
class _Var:
    def __init__(self, v=""):
        self.v = v

    def get(self):
        return self.v

    def trace_add(self, *_a):
        pass


class _Caps:
    pb_modes = True


class _Mfr:
    capabilities = _Caps()


class _Window:
    def __init__(self, card):
        self.current_mfr = _Mfr()
        self.extract_input_var = _Var(card)
        self.write_output_var = _Var("")


def _tab(card):
    from pinball_decryptor.webui.modes_pb import PbModesMixin

    class Tab(PbModesMixin):
        _change_saved = lambda self, *_a: None              # noqa: E731 - PAD-2746: no game of this is up
        _blocks_clock = lambda self, *_a: None              # noqa: E731 - PAD-2665: nothing was balanced here
        def __init__(self):
            self.window, self.app, self.state = _Window(card), object(), {}

        def set(self, **kw):
            self.state.update(kw)

        def get(self, k):
            return self.state.get(k)

        def _watch_show(self):
            pass
    return Tab()


def test_the_tab_opens_the_selected_updates_title(tmp_path, monkeypatch, modes_home):
    ports, upd = _stand_in(tmp_path, "queen-2.1G")
    monkeypatch.setattr(PM, "ports_dir", lambda: ports)
    t = _tab(upd)
    assert t._pb_on()
    t.pb_refresh()
    st = t.state["pb"]
    assert st["ns"] == "pb" and st["label"] == "queen-2.1G" and st["can_run"]
    assert [m["file"] for m in st["modes"]] == ["2_orbit_rush.mode", "1_ramp_frenzy.mode"]   # PAD-2265: by name
    assert st["check"]["ok"] and st["build"]["iso"] == upd
    assert st["build"]["out"].endswith(os.path.join("PAD modes", "pbpad_modes.upd"))
    assert "left_ramp_made" in st["names"]["switches"]
    groups = [g["title"] for g in st["groups"]]
    assert groups == ["Mode", "Starts", "Sounds", "Picture and video", "Lamps", "Screen", "Balls", "Coils", "Online co-op",
                      "Rules from Spike 2", "Wizard mode", "Challenge game", "High score table", "Operator settings"]    # PAD-2366, PAD-2367
    t.pb_set("points", "750000")
    assert t.state["pb"]["form"]["points"] == "750000"
    with pytest.raises(ValueError):
        t.pb_set("no_such_key", "1")


def test_an_unknown_update_names_no_title(tmp_path, modes_home):
    other = tmp_path / "pbzz999.upd"
    other.write_bytes(b"not an update")
    t = _tab(str(other))
    t.pb_refresh()
    assert t.state["pb"]["label"] == "" and t.state["pb"]["card_name"] == "pbzz999.upd"


def test_the_emulate_tab_passes_the_modes_folder():
    src = open(os.path.join(ROOT, "pinball_decryptor", "webui", "tabs", "emulate_pb.py"), encoding="utf-8").read()
    assert "def launch_file(self, path, vm_dir=None)" in src
    assert '"PADVM_DIR=%s" % _rig.wsl_path(vm_dir)' in src


def test_the_runtime_carries_the_modes_engine():
    c = open(os.path.join(ROOT, "tools", "padvm", "padvm_pbio.c"), encoding="utf-8").read()
    assert '#include "pbmodes.h"' in c and "pm_tick();" in c and "pm_edge(sw, on)" in c
    b = open(os.path.join(ROOT, "tools", "padvm", "build.py"), encoding="utf-8").read()
    assert "pbmodes.h" in b


def _elf(sections, pad=b""):
    """a minimal ELF64 file: *pad* (stands for what patchelf moves) then *sections* {name: bytes} and their table"""
    import struct
    names = b"\0" + b"".join(n + b"\0" for n in list(sections) + [b".shstrtab"])
    body, offs = bytearray(b"\0" * 64 + pad), []
    for n, d in sections.items():
        offs.append((names.index(n + b"\0"), len(body), len(d)))
        body += d
    offs.append((names.index(b".shstrtab\0"), len(body), len(names)))
    body += names
    shoff = len(body)
    body += b"\0" * 64
    for name, off, size in offs:
        body += struct.pack("<IIQQQQIIQQ", name, 1, 0, 0, off, size, 0, 0, 1, 0)
    body[:4] = b"\x7fELF"
    body[4] = 2
    struct.pack_into("<Q", body, 0x28, shoff)
    struct.pack_into("<HHH", body, 0x3A, 64, len(offs) + 1, len(offs))
    return bytes(body)


def test_the_program_is_also_known_by_its_code_strings_and_tables(mk):
    """The emulator gives Predator's program another loader path (patchelf): the file changes, its .text, .rodata
    and .data don't, and the runtime knows its program by those too."""
    secs = {b".text": b"\x90" * 40, b".rodata": b"strings", b".data": b"tables"}
    a, b = mk.text_id(_elf(secs)), mk.text_id(_elf(secs, pad=b"/lib64/ld-linux-x86-64.so.2"))
    assert a == b == (len(b"\x90" * 40 + b"stringstables"), mk.fnv64(b"\x90" * 40 + b"stringstables"))
    assert mk.text_id(_elf({**secs, b".text": b"\xc3" * 40})) != a          # other code: another program
    assert mk.text_id(b"not an elf") is None


@pytest.mark.parametrize("label", PM.labels())
def test_every_port_and_its_cfg_carry_the_code_id(label, tmp_path, mk):
    port = PM.load_port(label)
    size, fnv = port["text_id"].split()
    assert int(size) > 0 and len(fnv) == 16
    assert ("text %s %s" % (size, fnv)) in mk.cfg_text([], port).splitlines()


def test_the_runtime_hashes_the_same_sections(mk):
    src = open(os.path.join(ROOT, "tools", "padvm", "pbmodes.h"), encoding="utf-8").read()
    assert 'secs[] = {%s}' % ", ".join('"%s"' % n.decode() for n in mk.TEXT_ID_SECTIONS) in src
    assert 'strcmp(k, "text")' in src
