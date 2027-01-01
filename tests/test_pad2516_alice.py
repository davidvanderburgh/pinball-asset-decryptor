"""PAD-2516: custom modes on Dutch Pinball's Alice's Adventures in Wonderland 1.05, and the update Write builds for it.

Write makes a zip for the machine's own USB updater (plugins/dp/alice.py): the changed assets, the modes' library and
the start script that loads it (tools/dp_emu/modes/mkaaiwmodes.py)."""

import hashlib
import json
import os
import re
import zipfile

import pytest

from pinball_decryptor.core import machine_page as MP
from pinball_decryptor.core.checksums import generate_checksums
from pinball_decryptor.plugins import proc_modes, title_store
from pinball_decryptor.plugins.dp import aaiw, alice, pipeline
from pinball_decryptor.plugins.dp.manufacturer import DutchPinballManufacturer
from tests import synthetic
from tests._runner import run_pipeline_sync

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools", "dp_emu", "modes")
EXAMPLES = os.path.join(TOOLS, "examples", "AAIW")
M = proc_modes.maker("dp")
MK = M.rules_mk()
LABEL = "AAIW"
START = b"""#!/bin/sh
cd /opt/
./update.sh
chmod +x pinterface
./pinterface >> /tmp/j&
while true
do
    if pidof pinterface &> /dev/null
    then
        sleep 1
    else
        ./pinterface >> /tmp/j&
    fi
done
"""
NOP = [lambda *a, **k: None] * 4


@pytest.fixture
def home(tmp_path, monkeypatch):
    """An empty modes folder of its own."""
    monkeypatch.setenv("PAD_DP_MODES_DIR", str(tmp_path / "home"))
    return tmp_path / "home"


@pytest.fixture
def program(monkeypatch):
    """The builder accepts the made-up program, and only that one."""
    def check(path, port=None):
        with open(path, "rb") as f:
            if f.read() != b"PROGRAM 1.05":
                raise MK.Refused("this is not version 1.05 of the game")
    monkeypatch.setattr(MK, "check_program", check)
    monkeypatch.setattr(MK, "label_for_extract", lambda folder: LABEL)


@pytest.fixture
def project(tmp_path):
    p = tmp_path / "project"
    for rel, data in (("audio/mu/song.wav", b"song"), ("pictures/logo.png", b"logo"), ("videos/a.mp4", b"movie"),
                      ("videos/b.mp4", b"other")):
        (p / rel).parent.mkdir(parents=True, exist_ok=True)
        (p / rel).write_bytes(data)
    generate_checksums(str(p))
    (p / "opt").mkdir()
    (p / "opt" / "pinterface").write_bytes(b"PROGRAM 1.05")
    (p / "opt" / "run.sh").write_bytes(START)
    alice.note_movies(str(p), ["videos/a.mp4"])
    return p


def write(project, out):
    return run_pipeline_sync(alice.AliceWritePipeline("", str(project), str(out), *NOP))


def add_modes(home):
    folder = home / LABEL
    folder.mkdir(parents=True)
    for name in os.listdir(EXAMPLES):
        with open(os.path.join(EXAMPLES, name), "rb") as f:
            (folder / name).write_bytes(f.read())


# ---------------------------------------------------------------------------------------------------- the port


def test_alice_is_offered_beside_the_big_lebowski():
    labels = [t["label"] for t in M.titles()]
    assert LABEL in labels and any("lebowski" in t for t in labels)
    assert M.label_for_name(r"C:\x\AAIW_1.05_full_image.img") == LABEL
    assert title_store.engine("dp", LABEL) == "padrules"
    assert not MP.has_page(title_store.engine("dp", LABEL))    # so no row is promised in the service menu


def test_the_starter_modes_pass_and_no_coil_the_game_may_not_fire_is_offered(home):
    add_modes(home)
    modes, problems = M.check(LABEL)
    assert not problems and sorted(m["name"] for m in modes) == ["Eat Me", "Tea Party"]


def test_the_built_library_is_from_these_sources():
    """A change to the library's source needs a new build of tools/dp_emu/modes/prebuilt/aaiw_rules.so."""
    with open(os.path.join(TOOLS, "prebuilt", "aaiw_sources.json"), encoding="utf-8") as f:
        made_from = json.load(f)
    assert made_from.get("sources", made_from) == MK.source_sums()
    with open(os.path.join(TOOLS, "prebuilt", "aaiw_rules.so"), "rb") as f:
        assert f.read(5) == b"\x7fELF\x02"


# ----------------------------------------------------------------------------------------------- the start script


def test_the_start_script_loads_the_modes_at_both_places_and_goes_back():
    new = MK.run_sh(START)
    assert new.count(b"LD_PRELOAD=/opt/pad_rules.so ./pinterface >>") == 2
    assert MK.run_sh(new) == new                              # a project from a machine that has modes already
    assert MK.run_sh(new, modes=False) == START
    assert MK.run_sh(START, modes=False) == START


def test_a_start_script_that_starts_no_game_is_refused():
    with pytest.raises(MK.Refused):
        MK.run_sh(b"#!/bin/sh\necho hello\n")


# ------------------------------------------------------------------------------------------------------- Write


def test_write_makes_the_machines_update(home, program, project, tmp_path):
    add_modes(home)
    (project / "pictures" / "logo.png").write_bytes(b"my logo")
    (project / "videos" / "a.mp4").write_bytes(b"my movie")      # Extract made it from a .mov: the game wants that
    (project / "videos" / "b.mp4").write_bytes(b"my other")
    out = tmp_path / "my update.zip"
    r = write(project, out)
    assert r.success, r.summary
    with zipfile.ZipFile(out) as z:
        assert set(z.namelist()) == {
            "update/pinball/assets/alice/pictures/logo.png", "update/pinball/assets/alice/videos/b.mp4",
            "update/pinball/pad_rules.so", "update/pinball/pad_feed/scorefeed.cfg", "update/pinball/run.sh"}
        assert z.read("update/pinball/assets/alice/pictures/logo.png") == b"my logo"
        assert z.read("update/pinball/run.sh") == MK.run_sh(START)
        lib = z.read("update/pinball/pad_rules.so")
        assert lib[:4] == b"\x7fELF" and b"TEA PARTY" in lib
        assert (z.getinfo("update/pinball/run.sh").external_attr >> 16) & 0o777 == 0o755
    assert "1 changed movie(s) were left out" in r.summary and "2 custom modes" in r.summary
    assert "as my-update.zip" in r.summary                       # the machine's script takes no space in the name
    assert not list(tmp_path.glob("*.part")) and alice.is_update(str(out))


def test_captions_go_in_with_no_mode_at_all(home, program, project, tmp_path):
    """PAD-2489: the callouts' words are at the library's end, where aaiw_captions.h looks."""
    (home / LABEL).mkdir(parents=True)
    (home / LABEL / "title.cfg").write_text("captions = on\n", encoding="utf-8")
    (project / "callouts.csv").write_text("folder,file,seconds,classification,text\n"
                                          "audio/mu,song.wav,2.5,speech,Off with their heads!\n", encoding="utf-8")
    out = tmp_path / "alice-update.zip"
    r = write(project, out)
    assert r.success, r.summary
    with zipfile.ZipFile(out) as z:
        lib = z.read("update/pinball/pad_rules.so")
        assert z.read("update/pinball/run.sh") == MK.run_sh(START)
    end = len(lib) - MK.TAIL.size
    at, size, mark = MK.WORDS.unpack(lib[end - MK.WORDS.size:end])
    assert mark == b"PADCAPTN" and lib[at:at + size] == b"audio/mu/song.wav\t2500\tOff with their heads!\n"
    add = home / LABEL / "title.cfg"
    add.write_text("captions = off\n", encoding="utf-8")
    assert MK.captions(str(home / LABEL)) == b""


def test_write_without_modes_puts_the_games_own_start_script_back(home, program, project, tmp_path):
    out = tmp_path / "alice-update.zip"
    r = write(project, out)
    assert r.success and "takes out any the machine has" in r.summary
    with zipfile.ZipFile(out) as z:
        assert z.namelist() == ["update/pinball/run.sh"] and z.read("update/pinball/run.sh") == START


def test_a_project_from_before_this_says_to_extract_again(home, program, project, tmp_path):
    (project / "opt" / "run.sh").unlink()
    r = write(project, tmp_path / "x.zip")
    assert not r.success and alice.AGAIN in r.summary and not (tmp_path / "x.zip").exists()


def test_modes_are_refused_on_another_version_but_assets_are_not(home, program, project, tmp_path):
    (project / "opt" / "pinterface").write_bytes(b"PROGRAM 2.00")
    assert write(project, tmp_path / "a.zip").success
    add_modes(home)
    r = write(project, tmp_path / "b.zip")
    assert not r.success and "not version 1.05" in r.summary


def test_the_real_check_refuses_an_unknown_program(tmp_path):
    p = tmp_path / "pinterface"
    p.write_bytes(b"\x7fELF" + bytes(4096))
    with pytest.raises(MK.Refused):
        MK.check_program(str(p), MK.load_port(LABEL))


# ------------------------------------------------------------------------------------------------- the module


def test_the_module_sends_alice_to_her_own_write_and_usb_page(home, program, project, tmp_path):
    m = DutchPinballManufacturer()
    img = tmp_path / "AAIW_1.05_full_image.img"
    synthetic.make_aaiw_img(str(img))
    out = tmp_path / "alice-update.zip"
    assert isinstance(m.make_write_pipeline(str(img), str(project), str(out), *NOP), alice.AliceWritePipeline)
    assert write(project, out).success
    usb = m.usb_update(str(out), str(img))
    assert usb and not getattr(usb, "why", "")
    other = tmp_path / "other.zip"
    with zipfile.ZipFile(other, "w") as z:
        z.writestr("readme.txt", "x")
    assert getattr(m.usb_update(str(other), str(img)), "why", "") and not alice.is_update(str(other))


@pytest.mark.parametrize("name", ("alice-update.zip", "my alice (2).zip", "", "...zip", "\u00e9t\u00e9.zip"))
def test_the_sticks_name_is_one_the_machine_takes(name):
    assert re.fullmatch(alice.NAME, alice.stick_name(name))


def test_the_extract_keeps_the_program_and_the_start_script(tmp_path):
    class Out:
        def __init__(self, data):
            import io
            self.stdout, self.wait = io.BytesIO(data), lambda: 0

    class Box:
        def popen_binary(self, cmd):
            return Out(b"PROGRAM" if "pinterface" in cmd else START)
    aaiw.keep_program(Box(), "/mnt/x", str(tmp_path))
    assert (tmp_path / "opt" / "run.sh").read_bytes() == START
    assert hashlib.sha256((tmp_path / "opt" / "pinterface").read_bytes()).hexdigest() == hashlib.sha256(
        b"PROGRAM").hexdigest()


def test_the_converted_movies_are_remembered(tmp_path):
    alice.note_movies(str(tmp_path), {"b.mp4", "a.mp4"})
    assert pipeline.read_build_meta(str(tmp_path)) == {alice.MOVIES: ["a.mp4", "b.mp4"]}
