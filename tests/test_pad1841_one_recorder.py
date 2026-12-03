"""PAD-1841: with two copies of the flight recorder in a game's preload list, one keeps the crash and hang records.

The first copy took the second's exit() for an older mode library's and stood down, though the mode runtime's feed
and 60 Hz tick (found by name) went to it; the copy that armed watched only the board writes, which go on while the
tick is stuck, so the crash test mode's hang request made no hang record. Proven on the rig (Godzilla LE 1.16).
"""
import os
import re

from pinball_decryptor.core import remote_buttons as B

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'pinball_decryptor', 'resources', 'remote', 'pad-rec.c')
RUN_GAME = os.path.join(ROOT, 'tools', 'spike2_emu', 'run_game.sh')


def _arm_body():
    src = open(SRC, encoding='utf-8').read()
    start = src.index('static void cr_arm(void)')
    return src, src[start:src.index('cr_mkdir(CR_DIR);', start)]


def test_a_later_copy_stands_down_for_an_earlier_fixed_one():
    src, body = _arm_body()
    # the marker is found by name (the first copy's) and compared with this copy's own, taken through a local name:
    # an exported symbol's address inside the library would itself resolve to the first copy's
    assert 'dlsym((void *)0, "pad_rec_one_copy")' in body
    assert '&cr_one_copy' in body and '&pad_rec_one_copy' not in body
    assert re.search(r'static const int cr_one_copy = 1;\s*extern const int pad_rec_one_copy '
                     r'__attribute__\(\(alias\("cr_one_copy"\), visibility\("default"\)\)\);', src)


def test_a_later_copys_exit_is_not_taken_for_an_older_mode_library():
    _, body = _arm_body()
    assert 'dlsym(RTLD_NEXT, "pad_rec_crash_feed")' in body
    assert '!(later && cr_same_lib((unsigned long)nx, (unsigned long)later))' in body


def test_both_shipped_recorders_carry_the_marker():
    assert b'pad_rec_one_copy' in B.rec_bytes()
    assert b'pad_rec_one_copy' in open(B.rec64_path(), 'rb').read()


def test_the_rig_loads_one_recorder_when_a_job_brings_its_own():
    text = open(RUN_GAME, encoding='utf-8').read()
    rule = text.index('case ":${PAD_TRACE_SO:-}:" in')
    assert rule < text.index('if [ "${PAD_REC:-}" != 0 ] && [ -f "$_rec_src" ]')
    assert '*pad-rec*) [ "${PAD_REC:-}" = 1 ] || { PAD_REC=0;' in text[rule:rule + 300]
