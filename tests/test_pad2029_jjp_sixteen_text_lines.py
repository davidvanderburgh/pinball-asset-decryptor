"""PAD-2029: a JJP mode's stage has 16 text lines (0-15), not 8, from mode API 13.

Kiss the Ring needs 8 lines for its board and 8 more to name the family's lit shots.  Every
line call takes any line 0-15; a mode built for an older API still loads (the runtime takes
1 to JM_API) and its lines 0-7 behave as before."""
import os
import re

RIG = os.path.join(os.path.dirname(__file__), "..", "tools", "jjp_emu")


def _read(*p):
    return open(os.path.join(RIG, *p), encoding="utf-8").read()


def test_the_stage_has_sixteen_lines_and_every_line_call_takes_them():
    src = _read("jjpmodes.c")
    assert re.search(r"^#define ST_LINES 16\b", src, re.M)
    assert "st_line_t ln[ST_LINES]" in src
    # one bounds check, shared by every line call, says 0-15 when a line is out of range
    assert 'if (line < 0 || line >= ST_LINES) { lg("\\"%s\\" code: %s: no text line %d (0-%d)"' in src
    for fn in ("jm_text", "jm_text_at", "jm_text_look", "jm_text_under", "jm_text_fade", "jm_text_count"):
        body = src[src.index("JMAPI void %s(" % fn):]
        body = body[:body.index("\n}\n")]
        assert 'jm_ln("%s", line)' % fn in body, fn
    # setup, clearing and drawing walk every line
    assert src.count("for (int i = 0; i < ST_LINES; i++)") >= 3


def test_api_13_says_sixteen_and_older_modes_still_load():
    h = _read("modes", "sdk", "jjp_mode.h")
    assert int(re.search(r"#define JM_API (\d+)", h).group(1)) >= 13 and "13 (PAD-2029): 16 text lines (0-15)" in h
    assert "16 text lines (0-15) are drawn over the layers" in h and "8 text lines" not in h
    src = _read("jjpmodes.c")
    assert "(*def)->api < 1 || (*def)->api > JM_API" in src
    doc = _read("MODES.md")
    assert "16 **text lines** (0-15" in doc and "8 **text lines**" not in doc
