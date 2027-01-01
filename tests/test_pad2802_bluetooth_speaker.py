"""PAD-2802: a phone's music over Bluetooth, and the screen that moves to it: the two ticks, what a card gets, the
script that starts the card's Bluetooth, and the beat finder (sdk/music_screen.h) on a made-up song."""
import array
import math
import os
import re
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.core import speaker as SPK
from pinball_decryptor.plugins.stern import machine_speaker as MS
from tests.test_pad2714_speaker_page import godzilla                 # noqa: F401 - the fixture
from tests.test_pad2714_speaker_script import Rig

HERE = os.path.dirname(os.path.abspath(__file__))
SPEAKER = os.path.join(HERE, "..", "pinball_decryptor", "resources", "speaker")
EMU = os.path.join(HERE, "..", "tools", "spike2_emu")


def test_the_two_ticks_are_kept_with_the_project(godzilla):          # noqa: F811
    w, proj = godzilla
    w.call("network.speaker_on", True)
    st = w.state("network")["speaker"]
    assert (st["bluetooth"], st["screen"]) == (False, True)           # an adapter is needed for the one, nothing for the other
    w.call("network.speaker_option", "bluetooth", True)
    w.call("network.speaker_option", "screen", False)
    st = w.state("network")["speaker"]
    assert (st["bluetooth"], st["screen"]) == (True, False)
    assert SPK.options(proj) == {"bluetooth": True, "screen": False} and SPK.load(proj) == (True, "")
    w.call("network.speaker_name", "Loud")                            # the name leaves the ticks alone
    assert SPK.options(proj) == {"bluetooth": True, "screen": False}


@pytest.mark.parametrize("bluetooth", [False, True])
@pytest.mark.parametrize("screen", [False, True])
def test_a_card_gets_what_is_ticked(tmp_path, bluetooth, screen):
    files = MS.write_files(str(tmp_path), "Godzilla", b"", True, {"bluetooth": bluetooth, "screen": screen})
    with open(files[0], encoding="utf-8") as f:
        cfg = f.read().splitlines()
    assert ("bluetooth" in cfg, "screen" in cfg) == (bluetooth, screen)
    names = {os.path.basename(f) for f in files}
    bt = set(SPK.bt_payload("armv7"))
    assert {"bt-speaker", "btusb.ko"} < bt and any(n.endswith("_fw.bin") for n in bt)
    assert names & bt == (bt if bluetooth else set())


def test_the_card_writer_knows_every_file():
    """mode_install.py refuses a name it does not know: the build would stop at the last step."""
    with open(os.path.join(EMU, "mode_install.py"), encoding="utf-8") as f:
        src = f.read()
    sys.path.insert(0, EMU)
    try:
        import mode_install
    finally:
        sys.path.remove(EMU)
    assert "bt-speaker" in src
    known = {name for name, _mode in mode_install.EXTRA_FILES}
    assert set(SPK.bt_payload("armv7")) <= known, set(SPK.bt_payload("armv7")) - known


def test_nothing_of_the_cards_settings_is_written_to():
    """/etc is the card's own: changed copies are mounted over the files, and only Bluetooth's."""
    with open(os.path.join(SPEAKER, "speaker.sh"), encoding="utf-8") as f:
        src = re.sub(r"(?m)^\s*#.*$", "", f.read())
    assert not re.search(r">\s*/etc|sed -i|cp [^\n]*/etc", src)


def test_the_screen_alone_is_enough_to_draw_a_frame():
    """On the rig the log said it was up while the game's own picture stayed: the frame was skipped as having nothing of ours."""
    with open(os.path.join(EMU, "modes", "sdk", "pad_mode_runtime.c"), encoding="utf-8") as f:
        src = f.read()
    frame = src[:src.index("mvz_draw();\n")]
    assert "mvz_up" in re.findall(r"int draw = ([^;]*);", frame)[-1]


linux = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("ip"),
                           reason="runs the machine's shell script")


@linux
@pytest.mark.parametrize("ticked", [False, True])
def test_without_an_adapter_only_the_network_plays(tmp_path, ticked):
    """The ticked card in a machine with no adapter: AirPlay and DLNA run, the Bluetooth receiver waits for one."""
    if os.path.isdir("/sys/class/bluetooth/hci0") or os.geteuid() == 0:
        pytest.skip("would use this computer's own Bluetooth")
    d = tmp_path / "card"
    d.mkdir()
    (d / "bt-speaker").write_text("#!/bin/sh\necho up >> %s\n" % (d / "log.bt"))
    (d / "bt-speaker").chmod(0o755)
    rig = Rig(d)
    try:
        rig.p.terminate()
        rig.p.wait(10)
        if ticked:
            with open(rig.path("speaker.cfg"), "a") as f:
                f.write("bluetooth\n")
        os.path.exists(rig.log) and os.remove(rig.log)
        rig.p = rig.start()
        rig.until(lambda: rig.lines() and rig.lines(".dlna"), 20, 1)
        assert rig.lines(".bt") == []
    finally:
        rig.p.terminate()
        rig.p.wait(10)


SONG = r"""
#include <stdio.h>
#include "music_screen.h"
static short s[65536 * 2];
int main(int c, char **v)
{
    FILE *f = fopen(v[1], "rb");
    unsigned wr = 0, n, lit = 0, k;
    (void)c;
    mvz_init();
    for (n = 0; ; n++) {
        unsigned at = (unsigned)(n * 1470.0);
        while (wr < at + 4096) { if (fread(s + 2 * (wr & 65535), 4, 1, f) != 1) { printf("lit %u\n", lit); return 0; } wr++; }
        mvz_hear(s, 65535, at);
        if (mvz_step(33.333f)) printf("%.3f\n", n / 30.0);
        for (k = 0; k < sizeof mvz.px; k++) lit += ((unsigned char *)mvz.px)[k] > 200;
    }
}
"""


def _song(beats, secs, rate=44100):
    """A kick at each of *beats* over a steady chord, S16 stereo."""
    out = array.array("h")
    for i in range(int(secs * rate)):
        t = i / rate
        v = 2200 * (math.sin(6.2832 * 440 * t) + math.sin(6.2832 * 660 * t))
        for b in beats:
            if 0 <= t - b < 0.18:
                v += 15000 * math.exp(-(t - b) * 22) * math.sin(6.2832 * 62 * (t - b))
        out.extend((int(v), int(v)))
    return out.tobytes()


@pytest.mark.skipif(os.name == "nt" or not (shutil.which("gcc") or shutil.which("cc")), reason="needs a C compiler")
def test_the_ball_is_kicked_on_the_beat(tmp_path):
    beats = [1 + 0.5 * i for i in range(10)]
    (tmp_path / "t.c").write_text(SONG, encoding="utf-8")
    (tmp_path / "song").write_bytes(_song(beats, 6.5))
    subprocess.run([shutil.which("gcc") or shutil.which("cc"), "-O1", "-I", os.path.join(EMU, "modes", "sdk"), "-o",
                    str(tmp_path / "t"), str(tmp_path / "t.c"), "-lm"], check=True)
    out = subprocess.run([str(tmp_path / "t"), str(tmp_path / "song")], check=True, capture_output=True, text=True).stdout.split("\n")
    heard = [float(x) for x in out if re.fullmatch(r"[\d.]+", x)]
    found = [b for b in beats if any(abs(h - b) < 0.1 for h in heard)]
    assert len(found) >= 9 and len(heard) <= len(beats) + 2, heard
    assert int(out[-2].split()[1]) > 1000                            # and something is drawn
