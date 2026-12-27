"""PAD-2383: the score feed on Chicago Gaming games, the app's side and the library it ships.

The library in a running game (whole two-player games on all five titles, against a real listener) is proven on the
emulator: docs/validation/2026-12-24-pad-2383-cgc-remote-access.md."""
import importlib.util
import os
import struct
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pinball_decryptor.plugins.cgc import score_feed as SF             # noqa: E402
from pinball_decryptor.plugins.cgc import video_modes as VM            # noqa: E402

URL = "http://192.168.1.50:8080/scores"
KEYS = ("mm_remake", "afm_remake", "mb_remake", "pulp_fiction", "cactus_canyon")


def _build_feed():
    spec = importlib.util.spec_from_file_location("cgc_build_feed", os.path.join(SF.tools_dir(), "build_feed.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_shipped_library_is_built_from_the_source_here():
    with open(os.path.join(SF.tools_dir(), "cgc_feed.sha256"), encoding="ascii") as f:
        assert f.read().strip() == _build_feed().source_hash(), "run tools/cgc_emu/build_feed.py and commit both files"


def test_the_shipped_library_loads_on_the_machine():
    so = SF.library()
    assert so[:4] == b"\x7fELF" and so[4] == 1 and struct.unpack_from("<H", so, 18)[0] == 40      # 32-bit ARM
    assert struct.unpack_from("<I", so, 36)[0] & 0x400                                             # hard-float
    needs = {tuple(int(n) for n in v.split(b"\0")[0].split(b".")) for v in so.split(b"GLIBC_")[1:]}
    assert needs and max(needs) <= (2, 13)


@pytest.mark.parametrize("key", KEYS)
def test_the_machine_gets_the_address_the_title_and_live_only_when_ticked(tmp_path, key):
    project = str(tmp_path)
    assert SF.wanted(project) == ""
    SF.save(project, True, URL)
    lines = SF.cfg_text(project, key).splitlines()
    assert lines[0] == "feed " + URL and lines[1].startswith("title ") and lines[2] == "port " + SF.SHORT[key]
    assert "live" not in lines
    SF.save(project, False, URL)
    assert SF.wanted(project) == ""
    assert set(SF.SHORT) == set(KEYS)


def test_an_address_no_machine_can_post_to_is_not_sent(tmp_path):
    try:
        SF.save(str(tmp_path), True, "not an address")
    except Exception:
        pass
    assert SF.wanted(str(tmp_path)) == ""


def test_video_modes_and_player_rules_go_in_the_script_the_machine_runs(tmp_path):
    """The line was only in launch.sh, which a real Medieval Madness never runs: init.sh starts service.sh."""
    t = VM.TITLES["mm_10.rom"]
    (tmp_path / "launch.sh").write_text("x")
    assert VM.launch_scripts(str(tmp_path), t) == ["launch.sh"]
    (tmp_path / "service.sh").write_text("x")
    assert VM.launch_scripts(str(tmp_path), t) == ["launch.sh", "service.sh"]
    sys.path.insert(0, os.path.join(SF.tools_dir(), "modes"))
    try:
        import mkcgcmodes as MK
    finally:
        sys.path.pop(0)
    assert MK.start_scripts(str(tmp_path)) == ["launch.sh", "service.sh"]
    assert MK.start_scripts(str(tmp_path), {"rom": "cc_g11.1_3"}) == ["service.sh"]      # Cactus Canyon: once


def test_the_network_page_promises_only_what_these_machines_have():
    from pinball_decryptor.core import machine_care as MC
    from pinball_decryptor.webui.tabs import network as N
    assert "Insider" not in N.CGC_INTRO and "Wi-Fi" not in N.CGC_INTRO
    assert MC.PROFILES["cgc"]["backup"] is None
    with open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "network.js"),
              encoding="utf-8") as f:
        js = f.read()
    assert "if (isCgc(n) || n.spike1) return html`<${ScoreFeed} s=${s} n=${n} />`;" in js            # no co-op, no mode boards
    assert "${!records ? null : html`<${GameHistory}" in js                              # no game history
    assert 'const records = n.maker === "stern" || TRACE_MAKERS.includes(n.maker);' in js
    makers = js[js.index("const TRACE_MAKERS = "):]
    assert '"cgc"' not in makers[:makers.index("]")]
    does = js[js.index("const CGC_DOES"):js.index("const SETTINGS = ")]
    assert not any(w in does for w in ("co-op", "boards", "settings and high", "own screen"))
