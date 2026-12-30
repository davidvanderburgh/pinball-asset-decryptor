"""tools/bof_emu/mkbofmulti.py, the Barrels of Fun multi-boot builder (PAD-342).

The pure parts everywhere: the two patches to the machine's own startup scripts (anchored
on the vendor's exact lines, refused without them), the images.conf, the delta writer and
its checker.  Where gpg and tar are on the PATH (Linux CI, WSL), a whole build from two
synthetic .fun files: plan, build, inspect and a quick verify, and the archive's shape -
exactly ONE *.x86_64 (what the machine's updater requires), the scripts and the menu at the
front.  The real-file proof (Labyrinth's stock and Sarah .fun, the machine's own updater and
profile run unmodified) is tools/bof_emu/machine_sim.sh.
"""
import hashlib
import io
import json
import os
import random
import shutil
import subprocess
import sys
import tarfile
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "tools", "bof_emu"))
import mkbofmulti as mb  # noqa: E402
from mkmulticard import Refused  # noqa: E402

# a profile with the two lines the patches anchor on - written for the test, the shape of
# Labyrinth's (the loop that starts the game, and its self-repair copy)
PROFILE = """#
# ~/.bash_profile
#
[[ -f ~/.bashrc ]] && . ~/.bashrc
SESSION_TYPE="console"
while true
do
 if [[ $ORIGINALGAMESIZE -ne $PRODGAMESIZE ]]
 then
   cp -rf /home/pinball/extracted/decrypt/GDCraze.x86_64 /home/pinball/craze/GDCraze.x86_64
 fi
 ./startgame
break;
done
"""
UPDATE_SH = """#!/bin/bash
cp -rf /home/pinball/extracted/decrypt/update/.bash_profile /home/pinball/.bash_profile
sync
sudo rm -rf /home/pinball/extracted/decrypt/update
"""


# ---------------------------------------------------------------------------- the patches
def test_profile_gets_the_hook_before_the_loop_and_rm_before_the_repair():
    out = mb.patch_profile(PROFILE)
    lines = out.splitlines()
    loop = lines.index("while true")
    hook = [i for i, ln in enumerate(lines) if mb.HOOK_MARK in ln]
    assert hook and hook[0] < loop
    assert lines[loop - 2] == "fi"           # the hook block ends just before the loop
    assert "/bin/bash %s/padselect.sh < /dev/null" % mb.PADSELECT_DIR in out
    assert ("   rm -f /home/pinball/craze/GDCraze.x86_64; cp -rf /home/pinball/extracted/decrypt/"
            "GDCraze.x86_64 /home/pinball/craze/GDCraze.x86_64") in lines
    # everything else is the vendor's, line for line: take the hook block and the rm -f
    # back out and the profile is what it was
    i = hook[0]
    unhooked = lines[:i] + lines[i + len(mb.HOOK_BLOCK) + 1:]
    assert "\n".join(unhooked).replace(mb.HEAL_RM, "") + "\n" == PROFILE


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="runs the profile in bash (Linux)")
def test_the_hook_block_hands_padmenu_to_the_game(tmp_path):
    """PAD-1309: the profile's loop starts the game with padmenu.so preloaded when the update
    carries it (EXIT held 5 s restarts into the menu), and with nothing when it does not."""
    home = tmp_path / "home"
    pad = home / "extracted" / "decrypt" / "padselect"
    pad.mkdir(parents=True)
    (home / "craze").mkdir()
    (pad / "padselect.sh").write_text("exit 0\n")
    start = home / "startgame"
    start.write_text('#!/bin/sh\necho "PRE=$LD_PRELOAD"\n')
    start.chmod(0o755)
    prof = mb.patch_profile(PROFILE).replace("/home/pinball", str(home))

    def game_env():
        r = subprocess.run(["bash", "-c", prof], cwd=str(home), capture_output=True, text=True,
                           env={"HOME": str(home), "PATH": "/usr/bin:/bin"})
        return [ln for ln in r.stdout.splitlines() if ln.startswith("PRE=")]

    assert game_env() == ["PRE="]
    (pad / "padmenu.so").write_bytes(b"")        # ld.so skips a bad object with a warning
    assert game_env() == ["PRE=%s/padmenu.so" % pad]


def test_profile_patch_keeps_crlf_and_refuses_what_it_does_not_know():
    crlf = mb.patch_profile(PROFILE.replace("\n", "\r\n"))
    assert "\r\n" in crlf and "\n" not in crlf.replace("\r\n", "")
    with pytest.raises(Refused, match="while true"):
        mb.patch_profile(PROFILE.replace("while true", "while :"))
    with pytest.raises(Refused, match="self-repair"):
        mb.patch_profile(PROFILE.replace("cp -rf", "cp -f"))
    with pytest.raises(Refused, match="already carries"):
        mb.patch_profile(mb.patch_profile(PROFILE))


def test_update_sh_runs_the_install_step_first():
    out = mb.patch_update_sh(UPDATE_SH).splitlines()
    assert out[0] == "#!/bin/bash"
    assert mb.INSTALL_LINE in out
    assert out.index(mb.INSTALL_LINE) < [i for i, ln in enumerate(out) if ".bash_profile" in ln][0]
    with pytest.raises(Refused, match="does not copy"):
        mb.patch_update_sh("#!/bin/bash\nsync\n")
    with pytest.raises(Refused, match="already runs"):
        mb.patch_update_sh(mb.patch_update_sh(UPDATE_SH))


#: the shape of Labyrinth's updater (PAD-1585): it empties extracted/ before anything else
UPDATECODE_SH = "#!/bin/bash\n\nrm -rf /home/pinball/extracted/*\nmkdir /home/pinball/extracted/decrypt\nsync\n"


def test_updatecode_carries_the_update_guard_before_it_empties_extracted():
    """PAD-1585: a normal update over a PAD multi-boot install would empty extracted/ (the menu and every build);
    the guard goes in before that line."""
    out = mb.patch_updatecode(UPDATECODE_SH).splitlines()
    assert out[0] == "#!/bin/bash"
    assert out.index(mb.GUARD_BEGIN) < next(i for i, ln in enumerate(out) if ln.startswith("rm -rf /home/pinball"))
    body = "\n".join(out)
    assert mb.PADSELECT_DIR in body and "'^%s'" % mb.GUARD_PASS in body and "'^%s/'" % mb.PADSELECT in body
    assert "exit 0" in body and mb.GUARD_NOTE in body
    crlf = mb.patch_updatecode(UPDATECODE_SH.replace("\n", "\r\n"))
    assert "\r\n" in crlf and mb.GUARD_BEGIN in crlf
    with pytest.raises(Refused, match="has not been read"):
        mb.patch_updatecode("#!/bin/bash\nsync\n")
    with pytest.raises(Refused, match="already carries"):
        mb.patch_updatecode(mb.patch_updatecode(UPDATECODE_SH))


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="runs the guard under bash")
def test_the_guard_refuses_a_normal_update_and_lets_a_pad_one_or_the_pass_file_in(tmp_path):
    """The guard block run for real; a stand-in gpg hands tar a tarball of the names given."""
    home, stick, bin_ = tmp_path / "home", tmp_path / "stick", tmp_path / "bin"
    pad = home / "extracted" / "decrypt" / "padselect"
    pad.mkdir(parents=True)
    stick.mkdir()
    bin_.mkdir()
    (stick / "lab.fun").write_text("x")
    script = mb.patch_updatecode(UPDATECODE_SH).replace("/home/pinball", str(home))
    (tmp_path / "updatecode.sh").write_text(script)
    listing = tmp_path / "listing.tgz"
    gpg = bin_ / "gpg"
    gpg.write_text("#!/bin/bash\ncat %s\n" % listing)
    gpg.chmod(0o755)

    def run(names):
        with tarfile.open(listing, "w:gz") as t:
            for n in names:
                t.addfile(tarfile.TarInfo(n), io.BytesIO())
        env = dict(os.environ, PATH="%s:%s" % (bin_, os.environ["PATH"]))
        subprocess.run(["bash", str(tmp_path / "updatecode.sh"), str(stick)], env=env, check=False)
        return pad.exists()
    assert run(["GDCraze.x86_64", "update/update.sh"]) is True            # refused: the menu stays
    assert "was not installed" in (stick / mb.GUARD_NOTE).read_text()
    (stick / mb.GUARD_NOTE).unlink()
    assert run(["padselect/images.conf", "GDCraze.x86_64"]) is False      # PAD's own: it goes through
    pad.mkdir(parents=True)
    (stick / "BOF-UPDATE-OK.txt").write_text("")
    assert run(["GDCraze.x86_64"]) is False                               # the pass file: it goes through
    assert not (stick / mb.GUARD_NOTE).exists()


# ---------------------------------------------------------------------------- the conf
def test_conf_names_the_programs_and_the_switches():
    sw = mb.TITLES["labyrinth"]["switches"]
    text = mb.render_conf(["GDCraze.x86_64", "pad_image1.bin"], ["LABYRINTH", "SARAH"], ["Stock", ""],
                          1, 10, [], None, None, None, sw, heading="PICK ONE")
    lines = text.splitlines()
    assert "image=GDCraze.x86_64|LABYRINTH|Stock" in lines and "image=pad_image1.bin|SARAH|" in lines
    for want in ("default=1", "timeout=10", "heading=PICK ONE", "switch_left=15", "switch_right=22",
                 "switch_start=14,20", "font=%s/font.ttf" % mb.PADSELECT_DIR):
        assert want in lines, want
    assert not any(ln.startswith(("sound_", "media=")) for ln in lines)
    back = mb.parse_conf(text)
    assert back["images"] == [("GDCraze.x86_64", "LABYRINTH", "Stock"), ("pad_image1.bin", "SARAH", "")]
    # PAD-1309: no back_hold= line unless one was given
    assert not any(ln.startswith("back_hold") for ln in lines) and back["back_hold"] is None
    assert back["default"] == 1 and back["switches"]["switch_start"] == "14,20"
    with pytest.raises(Refused):
        mb.render_conf(["a", "b"], ["x|y"], [], 0, 10, [], None, None, None, sw)
    with pytest.raises(Refused):
        mb.render_conf(["a", "b"], [], [], 2, 10, [], None, None, None, sw)


def test_conf_back_hold_round_trips_and_is_range_checked():
    """PAD-1309: back_hold=N right after timeout= when given, read back as an int; a negative
    or an over-long hold is refused like a negative timeout."""
    sw = mb.TITLES["labyrinth"]["switches"]
    text = mb.render_conf(["a", "b"], [], [], 0, 10, [], None, None, None, sw, back_hold=4)
    lines = text.splitlines()
    assert lines[lines.index("timeout=10") + 1] == "back_hold=4"
    assert mb.parse_conf(text)["back_hold"] == 4
    for bad in (-1, 61):
        with pytest.raises(Refused, match="back_hold"):
            mb.render_conf(["a", "b"], [], [], 0, 10, [], None, None, None, sw, back_hold=bad)


def test_conf_random_cards_and_sounds_round_trip():
    """A random card over images that keep their own cards (at the top, shuffling), one that
    stands in its members' place, the sounds - written as the Stern card writes them and read
    back the same."""
    sw = mb.TITLES["labyrinth"]["switches"]
    rows = [("art0.png", "", "music0.wav", ""), ("", "", "", "confirm1.wav"), ("", "", "", ""), ("", "", "", "")]
    groups = [{"title": "RANDOM", "subtitle": "any build", "members": [0, 1], "keep": True, "pos": 0,
               "roll": "shuffle", "media": ("gart0.png", "", "gmusic0.wav", "")},
              {"title": "MODS", "subtitle": "", "members": [2, 3], "keep": False, "pos": None}]
    text = mb.render_conf(["GDCraze.x86_64", "pad_image1.bin", "pad_image2.bin", "pad_image3.bin"],
                          ["STOCK", "SARAH", "OTHER", "FOURTH"], [], 0, 15, rows, "move.wav", "confirm.wav", 60,
                          sw, groups=groups, default_card=0)
    lines = [ln for ln in text.splitlines() if not ln.startswith("#")]
    assert lines[:6] == ["group=+shuffle:0-1|RANDOM|any build|gart0.png||gmusic0.wav|",
                         "image=GDCraze.x86_64|STOCK||art0.png||music0.wav|",
                         "image=pad_image1.bin|SARAH|||||confirm1.wav",
                         "group=2-3|MODS|||||",
                         "image=pad_image2.bin|OTHER|||||",
                         "image=pad_image3.bin|FOURTH|||||"]
    for want in ("default_card=0", "sound_move=move.wav", "sound_confirm=confirm.wav", "volume=60",
                 "media=%s" % mb.MEDIA_DIR):
        assert want in lines, want
    back = mb.parse_conf(text)
    assert [(g["members"], g["keep"], g["roll"], g["pos"], g["title"]) for g in back["groups"]] == \
        [([0, 1], True, "shuffle", 0, "RANDOM"), ([2, 3], False, "not-last", 2, "MODS")]
    assert back["groups"][0]["media"][0] == "gart0.png" and back["default_card"] == 0
    assert back["media"][1][3] == "confirm1.wav"
    # what the menu cannot honour is refused here, not on the machine
    two = ["GDCraze.x86_64", "pad_image1.bin"]
    with pytest.raises(Refused, match="primary must keep"):
        mb.render_conf(two, [], [], 0, 15, [], None, None, None, sw,
                       groups=[{"title": "R", "members": [0, 1], "keep": False}])
    with pytest.raises(Refused, match="at least 2"):
        mb.render_conf(two, [], [], 0, 15, [], None, None, None, sw,
                       groups=[{"title": "R", "members": [1], "keep": True}])
    with pytest.raises(Refused, match="default_card"):
        mb.render_conf(two, [], [], 0, 15, [], None, None, None, sw,
                       groups=[{"title": "R", "members": [0, 1], "keep": True}], default_card=3)


def _fake_prepare(got, out):
    """selectmedia.main's stand-in: records the argv and writes the manifest selectmedia
    would, the sources being whatever it was handed."""
    def main(argv):
        got["argv"] = argv
        pairs = list(zip(argv, argv[1:]))
        rows = []

        def val(flag, i):
            return ([v for k, v in pairs if k == flag and v.startswith("%d=" % i)] or ["%d=none" % i])[0][2:]
        for i in range(2):
            art, anim, music = val("--art", i), val("--anim", i), val("--music", i)
            rows.append({"art": None if art == "none" else "art%d.png" % i,
                         "anim": None if anim == "none" else "anim%d.gif" % i,
                         "music": None if music == "none" else "music%d.wav" % i,
                         "art_source": art, "anim_source": anim, "music_source": music})
        move = dict(pairs).get("--sound-move", "none")
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "media.json"), "w") as f:
            json.dump({"images": rows, "groups": [], "sound_move": "move.wav", "sound_move_source": move}, f)
        return 0
    return main


def test_media_takes_each_builds_own_clip_and_maps_the_rest(monkeypatch, tmp_path):
    """'auto' art is a still of the build's own attract clip and 'auto' animation is the clip
    (own_media); the stills are the logos a random card's STYLE is drawn from, so a style
    needs every member's; media.json records 'auto' again.  'auto' music and sounds are the
    game's own (own_audio), and where it has none, no bed and the synthetic sound.  No
    --visual-only unless asked."""
    import selectmedia
    got, need = {}, {}
    out = str(tmp_path / "m")
    monkeypatch.setattr(selectmedia, "main", _fake_prepare(got, out))
    own = {0: ("/c/title.ogv", "/c/title@4.png")}

    def own_media(images, cache, n):
        need["n"] = set(n)
        return {i: v for i, v in own.items() if i in n}
    monkeypatch.setattr(mb, "own_media", own_media)
    aud = {"music": {}, "move": None, "confirm": None}
    asked = {}

    def own_audio(images, cache, music_need, sounds):
        asked.update(music=set(music_need), sounds=sounds)
        return {"music": {i: f for i, f in aud["music"].items() if i in music_need},
                "move": aud["move"] if sounds else None, "confirm": aud["confirm"] if sounds else None}
    monkeypatch.setattr(mb, "own_audio", own_audio)
    p0, p1 = str(tmp_path / "a" / "lab.fun"), str(tmp_path / "b" / "lab.fun")
    args = ["media", "--primary", p0, "--extra", p1, "--out", out, "--cards", "3",
            "--art", "0=auto", "--anim", "0=auto@2", "--anim", "1=auto", "--music", "0=auto",
            "--music", "1=/x/song.wav", "--sound-move", "auto", "--sound-confirm", "auto",
            "--sound-confirm", "1=auto", "--group-members", "0=0,1", "--group-art", "0=fan",
            "--group-anim", "0=/x/r.gif", "--group-music", "0=auto", "--group-confirm", "0=auto"]
    assert mb.main(args) == 0
    assert need["n"] == {0, 1}                  # image 0's auto art + both members of a style
    assert asked == {"music": {0}, "sounds": True}
    pairs = list(zip(got["argv"], got["argv"][1:]))
    for want in (("--cards", "3"), ("--art", "0=/c/title@4.png"), ("--anim", "0=/c/title.ogv@2"),
                 ("--anim", "1=none"), ("--logo", "0=/c/title@4.png"), ("--music", "0=none"),
                 ("--music", "1=/x/song.wav"), ("--sound-move", "synth"), ("--sound-confirm", "synth"),
                 ("--sound-confirm", "1=synth"), ("--group-members", "0=0,1"),
                 # image 1 has no picture of its own, so the fan has nothing to fan: its words
                 ("--group-art", "0=none"),
                 ("--group-anim", "0=/x/r.gif"), ("--group-music", "0=none"), ("--group-confirm", "0=synth")):
        assert want in pairs, want
    assert "--visual-only" not in got["argv"]
    man = json.load(open(os.path.join(out, "media.json")))
    assert (man["images"][0]["art_source"], man["images"][0]["anim_source"]) == ("auto", "auto@2")
    assert man["images"][1]["anim_source"] == "none"        # nothing came of it: not 'auto'
    assert man["images"][0]["music_source"] == "none" and man["sound_move_source"] == "synth"
    # every member with its own picture: the style is drawn from them; and the game's own sound
    own[1] = ("/c/intro.ogv", "/c/intro@0.6.png")
    aud.update(music={0: "/c/theme.wav"}, move="/c/menu_down.wav", confirm="/c/clock_bell.wav")
    need.clear()
    assert mb.main(args) == 0
    pairs = list(zip(got["argv"], got["argv"][1:]))
    assert ("--group-art", "0=fan") in pairs and ("--logo", "1=/c/intro@0.6.png") in pairs
    assert ("--anim", "1=/c/intro.ogv") in pairs
    for want in (("--music", "0=/c/theme.wav"), ("--music", "1=/x/song.wav"),
                 ("--sound-move", "/c/menu_down.wav"), ("--sound-confirm", "/c/clock_bell.wav"),
                 ("--sound-confirm", "1=/c/clock_bell.wav"), ("--group-confirm", "0=/c/clock_bell.wav")):
        assert want in pairs, want
    man = json.load(open(os.path.join(out, "media.json")))
    assert man["images"][0]["music_source"] == "auto" and man["sound_move_source"] == "auto"
    assert man["images"][1]["music_source"] == "/x/song.wav"      # a file stays the file
    got.clear()
    assert mb.main(["media", "--primary", p0, "--extra", p1, "--out", out, "--visual-only"]) == 0
    assert "--visual-only" in got["argv"] and ("--sound-move", "none") in zip(got["argv"], got["argv"][1:])
    assert asked["sounds"] is False            # the preview's half asks the game for no sounds


def test_pick_clip_takes_a_mods_own():
    e = lambda m: {"md5": m}                                           # noqa: E731
    table = [("t.ogv", 4.0), ("intro.ogv", 0.6), ("ball.ogv", 1.5)]
    base = {"t.ogv": e(b"1"), "intro.ogv": e(b"2"), "ball.ogv": e(b"3")}
    assert mb.pick_clip(table, base, base, 0) == ("t.ogv", 4.0, False)
    # the Sarah build: the title as stock, its own intro
    mod = dict(base, **{"intro.ogv": e(b"X")})
    assert mb.pick_clip(table, base, mod, 1) == ("intro.ogv", 0.6, True)
    # a mod that changed none of them shows the title like the stock card
    assert mb.pick_clip(table, base, base, 1) == ("t.ogv", 4.0, False)
    # one it ADDED counts as its own; one missing is skipped
    assert mb.pick_clip(table, {"t.ogv": e(b"1")}, {"t.ogv": e(b"1"), "ball.ogv": e(b"3")}, 2) == \
        ("ball.ogv", 1.5, True)
    assert mb.pick_clip(table, base, {"intro.ogv": e(b"2")}, 0) == ("intro.ogv", 0.6, False)
    assert mb.pick_clip(table, base, {"other.ogv": e(b"9")}, 1) is None


def test_a_missing_sample_decoder_is_the_fallback_sound_not_a_failed_build(monkeypatch, tmp_path):
    """COOLTOY's Mac (2026-10-05): the container carried the pack reader but not
    plugins.bof.source_converter, and the media step died on the ImportError.  Now
    the sound is simply not the game's own (the caller falls back to the synth)."""
    # `from pkg import mod` takes the package's attribute when an earlier test on this
    # worker already imported it, so hide that too, not just the sys.modules entry
    import pinball_decryptor.plugins.bof as bof_pkg
    monkeypatch.setitem(sys.modules, "pinball_decryptor.plugins.bof.source_converter", None)
    monkeypatch.delattr(bof_pkg, "source_converter", raising=False)
    assert mb._sound_out("prog", None, {}, "res", "assets/sounds/sfx/x.wav", str(tmp_path)) is None


def test_copy_out_checks_the_md5(tmp_path):
    prog = tmp_path / "prog"
    prog.write_bytes(b"ENGINE" + b"PCKHDR" + b"hello clip" + b"tail")
    d = types.SimpleNamespace(pck_off=6, base=6)
    good = {"ofs": 0, "size": 10, "md5": hashlib.md5(b"hello clip").digest()}
    out = tmp_path / "c.ogv"
    mb._copy_out(str(prog), d, good, str(out))
    assert out.read_bytes() == b"hello clip"
    bad = dict(good, md5=hashlib.md5(b"other").digest())
    with pytest.raises(Refused, match="does not match its md5"):
        mb._copy_out(str(prog), d, bad, str(tmp_path / "d.ogv"))
    assert not (tmp_path / "d.ogv").exists() and not (tmp_path / "d.ogv.part").exists()


def test_titles_not_read_yet_are_refused_by_name(tmp_path):
    for name, why in (("dune.fun", "one game program and nothing else"), ("winchester.fun", "no startup scripts"),
                      ("bon-jovi_2026.10.01.fun", "signed disk image")):
        p = tmp_path / name
        p.write_bytes(b"x")
        with pytest.raises(Refused, match=why):
            mb.identify(str(p))


# ---------------------------------------------------------------------------- the delta
def test_delta_round_trip_and_the_check_catches_a_bad_one(tmp_path):
    rnd = random.Random(7)
    a = bytes(rnd.getrandbits(8) for _ in range(3 << 20))
    b = a[:(1 << 20)] + b"x" * 5000 + a[(1 << 20) + 5000:]
    pa, pb, pd = tmp_path / "a", tmp_path / "b", tmp_path / "d"
    pa.write_bytes(a)
    pb.write_bytes(b)
    ops = mb.delta_ops(str(pa), str(pb))
    assert sum(n for op, _o, n in ops if op == "C") == 2 << 20
    assert mb.delta_data_bytes(ops) == 1 << 20
    mb.write_delta(ops, str(pa), str(pb), str(pd))
    assert mb.apply_delta_md5(str(pa), str(pd)) == (hashlib.md5(b).hexdigest(), len(b))
    pa.write_bytes(a + b"!")
    with pytest.raises(Refused, match="was not made against"):
        mb.apply_delta_md5(str(pa), str(pd))


# ---------------------------------------------------------------------------- a whole build
HAVE_TOOLS = bool(shutil.which("gpg") and shutil.which("tar")) and sys.platform != "win32"


def _fun(path, program, data, profile=PROFILE, update=UPDATE_SH):
    """A synthetic Labyrinth update: a gpg-symmetric (funkey) gzip tarball."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, body, mode in (("update/.bash_profile", profile, 0o644), ("update/update.sh", update, 0o755),
                                 ("update/updatecode.sh", UPDATECODE_SH, 0o755), (program, data, 0o755)):
            body = body.encode() if isinstance(body, str) else body
            ti = tarfile.TarInfo(name)
            ti.size, ti.mode = len(body), mode
            tf.addfile(ti, io.BytesIO(body))
    subprocess.run(["gpg", "--batch", "--yes", "--pinentry-mode", "loopback", "--passphrase", "funkey",
                    "--symmetric", "--output", str(path)], input=buf.getvalue(), check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


@pytest.mark.skipif(not HAVE_TOOLS, reason="needs gpg and tar (Linux)")
def test_a_whole_build_from_two_synthetic_updates(tmp_path, capsys):
    rnd = random.Random(342)
    stock = bytes(rnd.getrandbits(8) for _ in range(2 << 20))
    mod = stock[:1 << 20] + b"MOD" * 1000 + stock[(1 << 20) + 3000:]
    (tmp_path / "stock").mkdir()
    (tmp_path / "mod").mkdir()
    f0, f1 = tmp_path / "stock" / "lab.fun", tmp_path / "mod" / "lab.fun"
    _fun(f0, "GDCraze_linux_20260130.x86_64", stock)
    _fun(f1, "GDCraze_linux_20260130.x86_64", mod)
    sel = tmp_path / "sel"
    sel.mkdir()
    for n in ("bofselect", "paddelta", "padselect.sh", "pad_install.sh", "font.ttf"):
        (sel / n).write_bytes(b"stand-in " + n.encode())
    cache, out = tmp_path / "cache", tmp_path / "multi" / "lab.fun"
    out.parent.mkdir()
    common = ["--primary", str(f0), "--extra", str(f1), "--cache-dir", str(cache)]
    assert mb.main(["plan"] + common) == 0
    plan = capsys.readouterr().out
    assert "fat32: fits" in plan and "image-size 1 pad_image1.bin" in plan and "2026.01.30" in plan
    assert mb.main(["build"] + common + ["--out", str(out), "--selector-dir", str(sel),
                                         "--titles", "STOCK;MOD", "--timeout", "7", "--back-hold", "4",
                                         "--own-scores", ";sarah", "--hiscores", ""]) == 0
    # the archive as the machine's updater sees it
    dec = subprocess.run(["gpg", "--batch", "--quiet", "--pinentry-mode", "loopback", "--passphrase", "funkey",
                          "-d", str(out)], stdout=subprocess.PIPE, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(dec), mode="r:gz") as tf:
        names = tf.getnames()
        programs = tf.extractfile("padselect/programs").read().decode()
        profile = tf.extractfile("update/.bash_profile").read().decode()
        conf = tf.extractfile("padselect/images.conf").read().decode()
    assert [n for n in names if n.endswith(".x86_64")] == ["GDCraze_linux_20260130.x86_64"]
    assert names[0].startswith("update") and names[-1] == "GDCraze_linux_20260130.x86_64"
    assert "pad_image1.delta" in names and "padselect/bofselect" in names and "padselect/build.json" in names
    assert mb.HOOK_MARK in profile and "timeout=7" in conf and "back_hold=4" in conf.splitlines()
    md5s = dict((ln.split()[1], ln.split()[3]) for ln in programs.splitlines())
    assert md5s == {"GDCraze.x86_64": hashlib.md5(stock).hexdigest(),
                    "pad_image1.bin": hashlib.md5(mod).hexdigest()}
    capsys.readouterr()
    assert mb.main(["inspect", "--fun", str(out), "--json"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert [i["title"] for i in rep["images"]] == ["STOCK", "MOD"] and rep["hook"] and rep["install_step"]
    assert mb.main(["verify", "--fun", str(out), "--quick"]) == 0
    # a new menu, written over the same file
    assert mb.main(["inject", "--fun", str(out), "--titles", "ONE;TWO", "--cache-dir", str(cache)]) == 0
    capsys.readouterr()
    assert mb.main(["inspect", "--fun", str(out), "--json"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert [i["title"] for i in rep["images"]] == ["ONE", "TWO"] and rep["timeout"] == 7
    assert [i["own_scores"] for i in rep["images"]] == ["", "sarah"]     # PAD-2500: kept by an inject without the flag
    assert rep["back_hold"] == 4                 # an inject without --back-hold keeps the card's
    # a RANDOM CARD over both, at the top, as the tab sends it (--group-over ...@0): the
    # conf carries it, inspect reports it, and an inject keeps it
    assert mb.main(["build"] + common + ["--group-over", "0-1@0|SURPRISE|", "--group-roll", "0=any",
                                         "--default-card", "0", "--out", str(out), "--force",
                                         "--selector-dir", str(sel), "--titles", "STOCK;MOD"]) == 0
    dec = subprocess.run(["gpg", "--batch", "--quiet", "--pinentry-mode", "loopback", "--passphrase", "funkey",
                          "-d", str(out)], stdout=subprocess.PIPE, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(dec), mode="r:gz") as tf:
        conf = tf.extractfile("padselect/images.conf").read().decode()
    body = [ln for ln in conf.splitlines() if not ln.startswith("#")]
    assert body[0] == "group=+any:0-1|SURPRISE|" and "default_card=0" in body
    assert not any(ln.startswith("back_hold") for ln in body)   # a build without the flag: no line
    assert mb.main(["inject", "--fun", str(out), "--titles", "A;B", "--cache-dir", str(cache)]) == 0
    capsys.readouterr()
    assert mb.main(["inspect", "--fun", str(out), "--json"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert [(g["title"], g["members"], g["keep"], g["roll"]) for g in rep["groups"]] == \
        [("SURPRISE", [0, 1], True, "any")] and rep["default_card"] == 0
    assert [i["title"] for i in rep["images"]] == ["A", "B"]


# ------------------------------------------------------------------------------- the games back out (PAD-2699)
@pytest.mark.parametrize("nl", ["\n", "\r\n"])
def test_the_scripts_come_back_as_the_maker_wrote_them(nl):
    for text, on, off in ((PROFILE, mb.patch_profile, mb.unpatch_profile),
                          (UPDATE_SH, mb.patch_update_sh, mb.unpatch_update_sh),
                          (UPDATECODE_SH, mb.patch_updatecode, mb.unpatch_updatecode)):
        text = text.replace("\n", nl)
        assert on(text) != text and off(on(text)) == text
    # an update made before the guard (PAD-1585) has nothing of ours in its updater
    assert mb.unpatch_updatecode(UPDATECODE_SH) == UPDATECODE_SH
    with pytest.raises(Refused, match="where PAD puts"):
        mb.unpatch_profile(PROFILE)


def _tree(fun, where):
    """{name: (kind, rights, bytes)} of an update"""
    where.mkdir()
    mb.unpack(str(fun), "funkey", str(where))
    out = {}
    for d, _dirs, files in os.walk(where):
        for n in files:
            p = os.path.join(d, n)
            out[os.path.relpath(p, where)] = (os.stat(p).st_mode & 0o777, open(p, "rb").read())
    return out


@pytest.mark.skipif(not HAVE_TOOLS, reason="needs gpg and tar (Linux)")
def test_the_games_come_back_out(tmp_path, capsys):
    a = bytes(range(256)) * 9000
    b = a[:1000000] + b"THE MOD" + a[1000007:] + b"tail"
    funs = []
    for d, name, data in (("one", "GDCraze20250811.x86_64", a), ("two", "GDCraze20250901.x86_64", b)):
        (tmp_path / d).mkdir()
        funs.append(tmp_path / d / "lab.fun")
        _fun(funs[-1], name, data)
    sel = tmp_path / "sel"
    sel.mkdir()
    for n, (_m, required) in mb.SELECTOR_FILES.items():
        if required or n == "font.ttf":
            (sel / n).write_bytes(b"x")
    out = tmp_path / "multi" / "lab.fun"
    out.parent.mkdir()
    cache = ["--cache-dir", str(tmp_path / "cache")]
    assert mb.main(["build", "--primary", str(funs[0]), "--extra", str(funs[1]), "--out", str(out),
                    "--selector-dir", str(sel)] + cache) == 0
    assert [i["recoverable"] for i in mb.inspect_fun(str(out))["images"]] == [True, True]
    was = out.read_bytes()
    capsys.readouterr()
    assert mb.main(["extract", "--fun", str(out), "--out-dir", str(tmp_path / "back")] + cache) == 0
    assert "[extract] done: 2 image(s)" in capsys.readouterr().out
    # the machine looks for lab.fun, so both keep the name, in a folder each
    for n, fun in enumerate(funs, 1):
        back = tmp_path / "back" / ("Game %d" % n) / "lab.fun"
        assert _tree(back, tmp_path / ("got%d" % n)) == _tree(fun, tmp_path / ("want%d" % n))
    assert out.read_bytes() == was
    assert not [n for n in os.listdir(tmp_path / "cache") if n.startswith("bofextract")]
    # an ordinary update holds no games to take out
    assert mb.main(["extract", "--fun", str(funs[0]), "--out-dir", str(tmp_path / "none")] + cache) == 2
    assert "not a multi-boot" in capsys.readouterr().out
