"""PAD-2736: the score feed on Pedretti's Tales of the Arabian Nights, by which the phone page's names, handicaps and
votes reach it, and the Network tab on the makers that have only that."""
import struct

import pytest

from pinball_decryptor.core import phone_page, players, registry, ssh_card, twitch_votes
from pinball_decryptor.plugins.pedretti import score_feed as PF
from tests.test_pad2384_totan_modes import EXAMPLES, MK, _add_modes, _pp, _program, _write, port, project  # noqa: F401
from tests.webui_harness import web_app

URL = "http://192.168.1.50:8765/scores"


def _on(where, live=True):
    PF.save(str(where), True, URL)
    PF.save_live(str(where), live)


def _parts(raw):
    """(the modes' data, the video mode's, the feed's settings) at the end of a built program."""
    at = raw.rindex(b"PRV1")
    rules, video, feed = struct.unpack_from("<3I", raw, at + 4)
    at += 16
    up = lambda n: (n + 15) & ~15                                       # noqa: E731
    return raw[at:at + rules], raw[at + up(rules):][:video], raw[at + up(rules) + up(video):][:feed]


def test_the_settings_as_the_library_reads_them(project):                # noqa: F811
    assert PF.cfg(str(project)) == b""
    _on(project)
    assert PF.cfg(str(project)).decode() == "feed %s\ntitle Tales of the Arabian Nights\nport totan\nlive\n" % URL
    _on(project, live=False)
    assert b"live" not in PF.cfg(str(project))
    PF.save(str(project), True, "not an address")
    assert PF.cfg(str(project)) == b""


def test_write_with_the_feed_alone_and_with_modes(project, port, tmp_path):        # noqa: F811
    _on(project)
    (ok, msg), out = _write(project, tmp_path)
    assert ok and "Custom modes: 0" in msg and "Score feed: on" in msg
    assert _parts(_pp(out)) == (b"", b"", PF.cfg(str(project)))
    _add_modes()
    (ok, msg), out = _write(project, tmp_path)
    assert ok and "Custom modes: 2" in msg
    assert _parts(_pp(out)) == (MK.data(EXAMPLES, port), b"", PF.cfg(str(project)))
    PF.save(str(project), False, URL)
    (ok, msg), out = _write(project, tmp_path)
    assert ok and "Score feed: off" in msg and _pp(out) == MK.embed(_program(), MK.data(EXAMPLES, port), port)


def test_all_three_parts_lie_where_the_library_looks(port):               # noqa: F811
    got = _parts(MK.data(EXAMPLES, port, b"v" * 21, b"feed x\n"))
    assert got == (MK.data(EXAMPLES, port), b"v" * 21, b"feed x\n")


def test_funhouse_is_told_why():
    assert PF.title_refusal(MK.LABEL) == ""
    assert PF.title_refusal("") == PF.NO_TITLE and PF.title_refusal("FH2") == PF.NO_NETWORK


def test_what_is_offered_on_spike_1_and_pedretti():
    ped = registry.get_manufacturer("pedretti")
    for feature in (phone_page, players, twitch_votes):
        assert feature.offered(ped)
    assert not ssh_card.offered(ped)


@pytest.mark.parametrize("maker,era,subs", [
    ("stern", "spike1", {"live", "phone", "league", "trophies"}),
    ("pedretti", None, {"live", "phone", "league", "trophies", "twitch"})])
def test_the_network_tab_has_the_phone_page_and_no_remote_access(tmp_path, maker, era, subs):
    with web_app(tmp_path, mfr=maker) as w:
        if era:
            w.run(w.window.set_era, era)
        net = w.state("network")
        assert net["alone"] and {s["key"] for s in net["subs"]} == subs
        assert next(t for t in w.state("shell")["tabs"] if t["ns"] == "network")["visible"]


def test_a_box_stays_on_the_arabian_nights_dots():
    """The screen is 1920 x 1080, the dots its top 448 rows with 64 free at each side, and nothing is shown under them."""
    import re
    from pathlib import Path
    text = (Path(MK.REPO) / "tools" / "cgc_emu" / "cgc_names.h").read_text(encoding="utf-8")
    ped = text[text.index("#ifdef PED_FEED"):text.index("#else")]
    num = {k: int(v) for k, v in re.findall(r"#define (\w+)\s+(\d+)", text[:text.index("#ifdef PED_FEED")] + ped)}
    assert num["PED_SEEN"] == 448 and num["CV_W"] <= 1920 - 2 * 64 and num["CN_ROW"] >= num["CV_W"]
    assert max(num["CV_H"], num["CN_H"]) + 10 < num["PED_SEEN"] // 2
