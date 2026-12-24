"""Multi-boot tab, American Pinball and Pinball Brothers (PAD-2374): the same tab builds one update
of the maker's own kind through tools/ap_emu/mkapmulti.py or tools/pbio_emu/mkpbmulti.py.

Pure, like tests/test_multiboot_dp.py: the argv each step would run, the images.conf the preview
draws from, what the plan's rows parse to, the names and words the page uses.  The builders' own
tests are test_mkapmulti.py and test_mkpbmulti.py, and the machine side is proven on the rig
(docs/validation/2026-12-24-pad-2374-*).
"""
import re

import pytest

from pinball_decryptor.webui import multiboot_core as mt
from pinball_decryptor.webui.multiboot_backend import AP, PB, STERN, backend_for
from pinball_decryptor.webui.multiboot_core import ImageRow, MultibootForm, wsl

CASES = {
    "ap": dict(be=AP, tool="tools/ap_emu/mkapmulti.py", ensure="tools/ap_emu/ensureapselect.sh",
               sel="/var/tmp/apselect", flag="--pkg", first="C:/up/lov-gamecode_24.02.20.pkg",
               other="C:/up/lov-gamecode_24.02.20-my_mod.pkg", out="C:/up/multi/lov-gamecode_multi.pkg"),
    "pb": dict(be=PB, tool="tools/pbio_emu/mkpbmulti.py", ensure="tools/pbio_emu/ensurepbselect.sh",
               sel="/var/tmp/pbselect", flag="--upd", first="C:/up/pbap141.upd",
               other="C:/up/pbap145.upd", out="C:/up/multi/pbap_multi.upd"),
}


@pytest.fixture(params=sorted(CASES))
def case(request):
    return dict(CASES[request.param], key=request.param)


def form_of(c, **kw):
    rows = [ImageRow(path=c["first"], title="ONE", subtitle="a"), ImageRow(path=c["other"], title="TWO", subtitle="b")]
    base = dict(images=rows, out=c["out"], platform=c["key"], timeout=10, default=0, volume=50)
    base.update(kw)
    return MultibootForm(**base)


def _value(args, flag):
    return args[args.index(flag) + 1]


def test_backend_and_capability(case, manufacturers_by_key):
    be = case["be"]
    assert backend_for(case["key"]) is be and be is not STERN
    assert manufacturers_by_key[case["key"]].capabilities.multiboot is True
    assert be.update_file and not be.flash and not be.emulate and be.root_steps == frozenset()


def test_the_limit_is_the_builders():
    import os
    src = open(os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "diffmulti.py"),
               encoding="utf-8").read()
    n = int(re.search(r"max_images = (\d+)", src).group(1))
    assert AP.max_cards == PB.max_cards == n


@pytest.mark.parametrize("key,name,want", [
    ("ap", "lov-gamecode_24.02.20.pkg", ("LEGENDS OF VALHALLA", "Version 24.02.20")),
    ("ap", "hotwheels-gamecode_21.10.25-my_mod.pkg", ("HOT WHEELS", "Version 21.10.25-my mod")),
    ("ap", "lov-gamecode.pkg", ("LEGENDS OF VALHALLA", "")),
    ("ap", "whatever.pkg", ("whatever", "")),
    ("pb", "pbap145.upd", ("ABBA", "Version 1.4.5")),
    ("pb", "pbap412.upd", ("ALIEN", "Version 4.1.2")),
    ("pb", "pbap412-my_mod.upd", ("ALIEN", "Version 4.1.2 my mod")),
    ("pb", "pbq0210G.upd", ("QUEEN", "Version 2.10G")),
    ("pb", "pbq0210G_quiet.upd", ("QUEEN", "Version 2.10G quiet")),
])
def test_a_row_starts_with_the_games_name_and_version(key, name, want):
    assert backend_for(key).suggest_title("C:\\some folder\\" + name) == want


@pytest.mark.parametrize("key,name,want,rule", [
    ("ap", "lov-gamecode_24.02.20.pkg", "lov-gamecode_multi.pkg", r"lov-gamecode[A-Za-z0-9._-]*\.pkg$"),
    ("ap", "HotWheels-gamecode 21 my mod.pkg", "hotwheels-gamecode_multi.pkg", r"hotwheels-gamecode[A-Za-z0-9._-]*\.pkg$"),
    ("pb", "pbap145.upd", "pbap_multi.upd", r"pb[A-Za-z0-9._-]*\.upd$"),
    ("pb", "pbq0210G my mod.upd", "pbq_multi.upd", r"pb[A-Za-z0-9._-]*\.upd$"),
    ("pb", "abba.upd", "pb_multi.upd", r"pb[A-Za-z0-9._-]*\.upd$"),
])
def test_the_output_has_a_name_the_machine_takes(key, name, want, rule):
    be = backend_for(key)
    assert be.output_name("/x/" + name) == want and re.match(rule, want)
    # and it keeps that name when the output goes into the project's folder
    assert mt.default_output_path("/x/" + name, key, "/p/My project").replace("\\", "/").endswith(
        "/multi/" + want)


def test_every_step_goes_to_the_makers_builder_as_the_user(case):
    form = form_of(case, media_dir="C:/m")
    build = mt.build_args(form)
    assert build[:2] == [case["tool"], "build"]
    assert _value(build, "--primary") == wsl(case["first"]) and _value(build, "--extra") == wsl(case["other"])
    assert _value(build, "--out") == wsl(case["out"]) and _value(build, "--selector-dir") == case["sel"]
    assert _value(build, "--titles") == "ONE;TWO"
    assert mt.plan_args(form)[:2] == [case["tool"], "plan"]
    assert mt.verify_args(form)[:4] == [case["tool"], "verify", case["flag"], wsl(case["out"])]
    cmds = dict(mt.build_commands(form, cwd="/repo", prepare=True))
    assert list(cmds) == ["selector", "prepare", "plan", "build", "verify"]
    assert not any("sudo" in argv[:3] for argv in cmds.values())
    assert mt.install_selector_line("", wsl(case["first"]), platform=case["key"]) == \
        "bash %s %s %s" % (case["ensure"], wsl(case["first"]), case["sel"])
    assert mt.platform_selector_dir("/var/tmp/dpselect", case["be"]) == case["sel"]


def test_the_preview_reads_the_same_conf(case):
    lines = mt.write_preview_conf(form_of(case)).splitlines()
    assert any(ln.startswith("image=stock|ONE|a") for ln in lines)
    assert any(ln.startswith("image=version1|TWO|b") for ln in lines)
    assert "font=%s/font.ttf" % case["sel"] in lines


PLAN = """== game code versions
  0  stock  pbap141.upd  1.4.1  (the first game, whole)
  1  1.4.5  pbap145.upd  1.4.5  (22 files differ, 0 gone)
== bytes in the update
image-size 0 stock 2325553474 pbap141.upd, whole
image-size 1 1.4.5 5564218 the 22 files of pbap145.upd that differ (0.02 GB unpacked)
image-size overhead 3500000 the menu, its pictures and the launcher
zip-size 2334617692 estimated multi-boot update
machine-free 40000000 about 0.04 GB free on the machine's drive: the other versions' own files
fat32: fits (one file on a FAT32 stick holds at most 4.29 GB)
fits USB 8G stick size 7700000000: YES (spare 5365382308)
fits USB 16G stick size 15400000000: YES (spare 13065382308)
"""


def test_the_size_line_says_what_the_machine_needs(case):
    info = mt.parse_plan(PLAN, case["key"])
    assert info["bytes"] == 2334617692 and info["overhead"] == 3500000 and info["machine_free"] == 40000000
    view = mt.card_size_view(info, case["key"])
    assert view["need"] == "8 GB" and view["detail"].endswith("The machine's drive needs 0.04 GB free.")
