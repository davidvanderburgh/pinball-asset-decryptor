"""PAD-2367: the shipped mode runtimes match their sources, and every refused key says why."""
import glob
import importlib.util
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODES = os.path.join(ROOT, "tools", "spooky_emu", "modes")


def _load(name, folder=MODES):
    sys.path.insert(0, folder)
    try:
        spec = importlib.util.spec_from_file_location("pad2367_" + name, os.path.join(folder, name + ".py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path.remove(folder)


@pytest.mark.parametrize("folder", ["unity", "pinheck"])
def test_the_prebuilt_runtime_is_built_from_these_sources(folder):
    st = _load("prebuilt_stamp")
    assert st.current(folder), ("%s's sources changed: run its build.sh for every title, then "
                                "python tools/spooky_emu/modes/prebuilt_stamp.py --write" % folder)


def test_ultraman_and_halloween_are_each_built_against_their_own_game():
    """The two share a glue file, and Ultraman's runtime once came out compiled against Halloween's code."""
    own = {"ultraman": b"\0UltraBrothers\0", "halloween_78": b"\0TheNight\0"}
    for title in own:
        with open(os.path.join(MODES, "unity", "prebuilt", title, "PadModes.dll"), "rb") as f:
            dll = f.read()
        assert [t for t in own if own[t] in dll] == [title]


def _ports():
    for d in ("spooky_emu/modes", "pb_modes", "bof_emu/modes", "proc_modes"):
        for f in sorted(glob.glob(os.path.join(ROOT, "tools", *d.split("/"), "ports", "*.json"))):
            with open(f, encoding="utf-8") as fh:
                yield os.path.basename(f), json.load(fh)


def test_no_refusal_says_yet():
    """A key a game cannot carry is refused with the reason, not a promise."""
    mk = _load("mkspkmodes")
    assert set(mk.MJ.KEYS) - set(mk.KEYS) == set(mk.JJP_ONLY)
    ports = list(_ports())
    assert len(ports) >= 26
    for name, port in ports:
        for k in mk.keys_not_here(port):
            for v in ("yes", "x"):
                assert " yet" not in (mk._not_here(k, port, v) or ""), (name, k)
        for k in mk.JJP_ONLY:
            assert port["title"] in mk._unknown(k, port) and " yet" not in mk._unknown(k, port)
