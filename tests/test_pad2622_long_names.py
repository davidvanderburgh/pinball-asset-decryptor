"""PAD-2622: a blocks variable's or timer's name may be 48 characters, and two long saved ones never share a value."""
import json
import pathlib
import re

import pytest

from pinball_decryptor.core import block_vars as BV
from pinball_decryptor.core.video_mode import document as VD
from pinball_decryptor.plugins.jjp import block_modes as JB
from pinball_decryptor.plugins.stern import block_modes as BM
from pinball_decryptor.plugins.stern import video_mode_build as VMB

REPO = pathlib.Path(__file__).resolve().parents[1]
ONE = "ramp shots made while the whole city is on fire1"
TWO = ONE[:-1] + "2"


def _program(names, reset="saved", timers=()):
    return {"name": "M", "vars": [{"name": n, "reset": reset} for n in names], "timers": [{"name": t} for t in timers],
            "scripts": [{"hat": {"kind": "mode_start"},
                         "do": [{"op": "change", "var": n, "by": {"k": "num", "v": 1}} for n in names]}]}


def _name_lines(program):
    return [ln for ln in BM.problems(program) if "name" in ln]


def test_48_characters_pass_and_49_do_not():
    assert len(ONE) == 48 == BV.NAME_MAX
    assert not _name_lines(_program([ONE, TWO], timers=[ONE]))
    long = _name_lines(_program([ONE + "x"], timers=[ONE + "x"]))
    assert len(long) == 2 and all("(48 at most)" in ln for ln in long)


def test_the_page_stops_at_the_same_length():
    js = (REPO / "pinball_decryptor/webui/static/js/tabs/modes_blocks.js").read_text(encoding="utf-8")
    assert int(re.search(r"const NAME_MAX = (\d+);", js).group(1)) == BV.NAME_MAX
    assert js.count("maxLength=${NAME_MAX}") == 2


def test_jjp_keeps_the_whole_name():
    p = JB.normalize(_program([ONE, TWO], timers=[ONE]))
    assert [v["name"] for v in p["vars"]] == [ONE, TWO] and p["timers"] == [{"name": ONE}]


@pytest.mark.parametrize("key", [BM.saved_key, JB.saved_key])
def test_long_saved_names_keep_separate_keys(key):
    slug = "a_mode_with_quite_a_long_name"
    a, b = key(slug, ONE), key(slug, TWO)
    assert a != b
    for k in (a, b):
        assert len(k) <= 47 and re.fullmatch(r"[a-z0-9_]+:[a-z0-9_]+", k)


@pytest.mark.parametrize("n", [1, 12, 24])
def test_a_name_of_24_or_fewer_keeps_the_key_it_had(n):
    slug, name = "x" * 40, ("Maser won in the city now")[:n]
    was = ("%s:%s" % (slug[:22], re.sub(r"[^a-z0-9]", "_", name.lower())))[:47]
    assert BM.saved_key(slug, name) == JB.saved_key(slug, name) == was
    assert BM.saved_key(slug, name, shared=True) == "shared:" + re.sub(r"[^a-z0-9]", "_", name.lower())


def test_both_long_names_reach_the_c():
    c = BM.to_c(_program([ONE, TWO]), "a_mode_with_quite_a_long_name")
    keys = re.search(r"SAVED_KEYS\[N_SAVED\] = \{(.*?)\};", c).group(1).split(", ")
    assert len(keys) == len(set(keys)) == 2


@pytest.mark.parametrize("name", ["wins", "x" * 38, ONE])
def test_a_video_mode_writes_the_whole_key(name):
    key = VMB.shared_key(name)
    assert key == BM.saved_key("any", name, shared=True)
    assert '"%s"' % key in VMB._c_names("VM_PAY_NAMES", [key], BV.SAVED_KEY_LEN)
    src = (REPO / "pinball_decryptor/plugins/stern/video_mode_build.py").read_text(encoding="utf-8")
    assert '_c_names("VM_PAY_NAMES", [shared_key(n) for n in names], BV.SAVED_KEY_LEN)' in src


def test_a_video_mode_may_name_a_48_character_value():
    schema = json.loads(pathlib.Path(VD.SCHEMA_PATH).read_text(encoding="utf-8"))
    assert schema["$defs"]["pays"]["properties"]["awards"]["items"]["properties"]["name"]["maxLength"] == BV.NAME_MAX


def test_the_machines_store_keeps_both_long_names_apart(tmp_path):
    """The runtime's own store (its C, lifted) takes every key a long name gives and finds each one's own value."""
    from tests import test_pad1402_saved_progress as S
    src = S.RUNTIME.read_text(encoding="utf-8")
    size = int(re.search(r"#define SAVED_KEY_MAX\s+(\d+)", src).group(1))
    assert size == BV.SAVED_KEY_LEN + 1
    slug = "a_mode_with_quite_a_long_name"
    keys = [BM.saved_key(slug, ONE), BM.saved_key(slug, TWO), BM.saved_key(slug, ONE, True), BM.saved_key(slug, TWO, True)]
    code = r"""
#include <stdio.h>
#include <string.h>
#define pm_snprintf snprintf
#define SAVED_KEY_MAX %d
#define SAVED_OWNER_MAX 40
%s
int main(void)
{
    static const char *const K[] = { %s };
    static char b[1025];
    long n = 0;
    long long v;
    unsigned i;
    for (i = 0; i < 4; i++) { n = sv_put_in(b, n, 1024, "all", K[i], 5 + i); b[n > 0 ? n : 0] = 0; }
    for (i = 0; i < 4; i++) printf("%%d %%lld\n", sv_key_ok(K[i]), sv_get_in(b, n, "all", K[i], &v) ? v : -1LL);
    return 0;
}
""" % (size, "\n".join(S.R._lift(src, sig + "\n{") for sig in S.FNS), ", ".join('"%s"' % k for k in keys))
    assert S.R._host_run(tmp_path, code).split("\n")[:4] == ["1 5", "1 6", "1 7", "1 8"]
