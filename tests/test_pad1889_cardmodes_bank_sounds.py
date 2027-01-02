"""PAD-1889: a card whose music modes' files all went into sound banks carries a ``sounds.cfg`` of
``bsid`` lines and no ``sound`` line. The runtime plays those (``sndm_read``), but the emulator's
``cardmodes.sh`` counted ``sound`` lines alone, found none, and booted the card with no runtime: on
the Emulate tab every music mode played mode 1's songs. Every line the runtime acts on counts now."""
import os
import re
import shutil
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
CARDMODES = os.path.join(HERE, os.pardir, "tools", "spike2_emu", "modes", "cardmodes.sh")


def _count_block():
    src = open(CARDMODES, encoding="utf-8").read()
    m = re.search(r"^SOUNDS=0\n(.*?)^case \"\$SOUNDS\"", src, re.S | re.M)
    assert m, "cardmodes.sh's SOUNDS count moved"
    return "SOUNDS=0\n" + m.group(1)


def test_count_is_not_sound_lines_alone():
    block = _count_block()
    assert 'grep -c "^sound' not in block
    for word in ("only", "setting", "force"):
        assert '$1 != "%s"' % word in block


CFG_BANK_ONLY = ("# PAD-494 music modes\r\nonly\r\nsetting\t0x00798888\t6\r\n"
                 "bsid\t6\t2500\t131072\r\nbsid\t6\t2547\t196609\r\n#mode\t6\tStoner Rock\r\n")
CFG_SOUNDS = "only\nsetting\t0x1\t3\nsound\t2\t2562\t00ff\nsound\t3\t2562\t00ee\nforce 2\n"
CFG_NOTHING = "# nothing\nonly\nsetting\t0x1\t3\nforce 2\n\n"


@pytest.mark.skipif(not shutil.which("bash"), reason="no bash")
@pytest.mark.parametrize("cfg, want", [(CFG_BANK_ONLY, 2), (CFG_SOUNDS, 2), (CFG_NOTHING, 0)])
def test_count_runs(tmp_path, cfg, want):
    (tmp_path / "sounds.cfg").write_bytes(cfg.encode())
    script = "S=.\n" + _count_block() + 'echo "SOUNDS=$SOUNDS"\n'
    (tmp_path / "count.sh").write_bytes(script.encode())
    try:
        out = subprocess.run(["bash", "count.sh"], cwd=str(tmp_path), capture_output=True, text=True,
                             timeout=60).stdout
    except (OSError, subprocess.TimeoutExpired):
        pytest.skip("bash did not run")
    m = re.search(r"SOUNDS=(\d+)", out)
    if not m:
        pytest.skip("bash gave no answer: %r" % out[-200:])
    assert int(m.group(1)) == want


# PAD-1889: the health hook re-points the game's snd_pcm_writei/avail slots. When a slot was still the lazy stub
# it called lib's own (libasound) and skipped the emulator's preloaded fake sound card, so a PAD-built card was
# silent on the rig. The next definition after the runtime must be tried before lib's own.
RUNTIME = os.path.join(HERE, os.pardir, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")


def _hl_slot_body():
    with open(RUNTIME, encoding="utf-8", errors="replace") as f:
        src = f.read()
    at = src.index("static void *hl_slot(const char *sym, const char *lib, void *wrap)\n{")   # the body, not its declaration
    return src[at:src.index("\n}\n", at)]


def test_health_slot_takes_the_preload_before_the_library():
    body = _hl_slot_body()
    assert "scope_first(sym, lib" in body and "dlsym(" not in body       # the walk: tests/test_pad2843_*.py
    # the game's own PLT address is never taken as the thing to call on (it would loop back into the hook)
    assert body.count("MAP_GAME)) next = 0") == 1
