"""Run the tests a change actually touches, instead of all 3450.

David, 2026-09-01: "when I'm making spike two emulator changes, there's no
reason for any JJP tests to run."  This maps changed files to test ZONES and
runs only the union - falling back to the FULL suite the moment anything
shared is in the diff, because a wrong "unaffected" verdict is a silently
thinner gate and this repo yanks releases over exactly that.

Usage:
    python scripts/testpick.py                  # zones from git diff vs HEAD
                                                # (working tree + staged)
    python scripts/testpick.py --since v0.176.0 # zones from REF..working tree
    python scripts/testpick.py spike2 jjp       # named zones, git not asked
    python scripts/testpick.py --list           # show every zone's tests
    python scripts/testpick.py --dry            # print the verdict, run nothing
    python scripts/testpick.py --full           # the whole suite, regardless
    python scripts/testpick.py spike2 -- -k coil  # after --, args go to pytest

The RELEASE GATE still runs everything, on purpose - this is a dev-loop
tool.  Selection here is path-based and conservative, not coverage-based:
a zone owns whole test files, sources are matched by prefix, and any
changed file no rule recognises promotes the run to FULL and says so.
pytest itself still applies pytest.ini, so zone runs are parallel too.

PAD-1536: a core/ change, app.py, __main__.py, or a Python file with no
zone no longer runs everything outright.  Those were 49 of the 54 full
runs in the last 220 commits, and two tickets' full runs at once filled
David's CPU.  They now run the tests within two imports of the file
(scripts/testgraph.py: its own tests and the tests of the modules that
use it), and still go FULL when conftest.py imports the file, when no
test reaches a core file at all, or when most of the suite is reached
anyway.
"""

import argparse
import glob
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testgraph  # noqa: E402

# FULL reasons the import graph may narrow (PAD-1536): Python files only.
# When no test reaches one of these at all, the run stays FULL: a reach
# the graph cannot see is likelier than an untested core module.
GRAPH_TRIGGERS = ("pinball_decryptor/core/", "pinball_decryptor/app.py",
                  "pinball_decryptor/__main__.py")
# more than this share of the suite reached = just say FULL
GRAPH_MOST = 0.75

# ---------------------------------------------------------------------------
# The zone table.  ORDER MATTERS: the first zone whose source prefix matches
# a changed file claims it, so specific rows (a single tab file, a plugin
# subdir) sit above general ones (the whole webui/ or plugins/stern/ tree).
#
# tests are glob patterns under tests/.  A source that maps to NO zone
# promotes the whole run to FULL - that is the safety net, not an error.
# ---------------------------------------------------------------------------

ZONES = [
    # -- Spike 2 rig: the emulator, its tab, the Multi-boot tab ------------
    ("spike2", ["tools/spike2_emu/",
                "pinball_decryptor/plugins/stern/spike2/",
                "pinball_decryptor/webui/emulate_core.py",
                "pinball_decryptor/webui/emulate_rig.py",
                "pinball_decryptor/webui/tabs/emulate.py",
                "pinball_decryptor/webui/emu_cache.py",
                "pinball_decryptor/webui/runtime_prompt.py",
                "pinball_decryptor/webui/rig.py",
                "pinball_decryptor/webui/multiboot",      # multiboot_*.py
                "pinball_decryptor/webui/tabs/multiboot.py",
                "pinball_decryptor/webui/preview_audio.py"],
     ["test_spike2_*.py", "test_emulate_*.py", "test_webui_emulate.py",
      # item 90: the Multi-boot tab and the two rig tools it drives
      "test_multiboot_*.py", "test_webui_multiboot.py", "test_preview_audio.py",
      "test_mkmulticard.py", "test_selectmedia.py", "test_mkapmulti.py",
      "test_pad2514_*.py"]),
    # -- Spike 1 rig -------------------------------------------------------
    ("spike1", ["tools/spike1_emu/",
                "pinball_decryptor/plugins/stern/spike1",   # spike1*.py
                "pinball_decryptor/webui/emulate_spike1_core.py",
                "pinball_decryptor/webui/emulate_jjp_spike1view.py",
                "pinball_decryptor/webui/tabs/emulate_spike1.py"],
     ["test_spike1_*.py", "test_webui_emulate_spike1.py",
      "test_rig_leaf_imports.py"]),
    # -- Stern plugin core: formats, engine, radium, sidx, compare... ------
    # Both rigs sit on it, so its zone pulls their tests in too.
    ("stern", ["pinball_decryptor/plugins/stern/"],
     ["test_stern_*.py", "test_spike1_*.py", "test_spike2_*.py",
      "test_emulate_*.py", "test_scene_*.py", "test_plugins.py", "test_rig_leaf_imports.py",
      "test_multiboot_*.py", "test_mkmulticard.py", "test_selectmedia.py",
      "test_app_run_logic_modes.py", "test_webui_modes.py"]),
    # -- JJP: plugin, rig, tab --------------------------------------------
    ("jjp", ["pinball_decryptor/plugins/jjp/", "tools/jjp_emu/",
             "pinball_decryptor/webui/emulate_jjp_core.py",
             "pinball_decryptor/webui/emulate_jjp_common.py",
             "pinball_decryptor/webui/tabs/emulate_jjp.py"],
     ["test_jjp_*.py", "test_webui_emulate_jjp.py", "test_plugins.py",
      "test_rig_leaf_imports.py"]),
    # -- The small plugins -------------------------------------------------
    ("bof",     ["pinball_decryptor/plugins/bof/", "tools/bof_emu/",
                 "pinball_decryptor/webui/emulate_bof_core.py",
                 "pinball_decryptor/webui/tabs/emulate_bof.py"],
     ["test_bof_*.py", "test_webui_emulate_bof.py", "test_plugins.py",
      "test_rig_leaf_imports.py"]),
    # PAD-262: the shared fake P-ROC (AP, Dutch Pinball, Spooky rigs build on it)
    ("proc_emu", ["tools/proc_emu/"], ["test_proc_emu.py"]),
    # PAD-265: the apiav-era American Pinball rig (BBQ on), on proc_emu's board
    ("ap_apiav", ["tools/ap_emu/apiav/"], ["test_ap_apiav_emu.py"]),
    ("cgc",     ["pinball_decryptor/plugins/cgc/", "tools/padvm/padpage.h", "tools/padvm/padquiet_sdl.h"],
     ["test_cgc_*.py", "test_pad2519_*.py", "test_pad2545_*.py", "test_plugins.py", "test_rig_leaf_imports.py"]),
    ("spooky",  ["pinball_decryptor/plugins/spooky/", "tools/spooky_emu/",
                 "pinball_decryptor/webui/emulate_spooky_core.py",
                 "pinball_decryptor/webui/tabs/emulate_spooky.py"],
     ["test_spooky_*.py", "test_webui_emulate_spooky.py", "test_plugins.py",
      "test_rig_leaf_imports.py"]),
    ("williams", ["pinball_decryptor/plugins/williams/"],
     ["test_williams_*.py", "test_plugins.py", "test_rig_leaf_imports.py"]),
    ("pinball2000", ["pinball_decryptor/plugins/pinball2000/", "tools/p2k_emu/",
                     "pinball_decryptor/webui/emulate_pinball2000_core.py",
                     "pinball_decryptor/webui/tabs/emulate_pinball2000.py"],
     ["test_pad2571_*.py", "test_plugins.py", "test_rigboard.py", "test_rig_leaf_imports.py"]),
    ("dp",      ["pinball_decryptor/plugins/dp/", "tools/dp_emu/", "tools/padvm/padquiet_sdl.h",
                 "pinball_decryptor/core/clock_zone.py",
                 "pinball_decryptor/webui/emulate_dp_core.py",
                 "pinball_decryptor/webui/tabs/emulate_dp.py"],
     ["test_dp_*.py", "test_webui_emulate_dp.py", "test_pad2516_*.py", "test_pad2545_*.py", "test_plugins.py",
      "test_rig_leaf_imports.py"]),
    ("ap",      ["pinball_decryptor/plugins/ap/", "tools/ap_emu/",
                 "pinball_decryptor/webui/emulate_ap_core.py",
                 "pinball_decryptor/webui/tabs/emulate_ap.py"],
     ["test_ap_*.py", "test_mkapmulti.py", "test_webui_emulate_ap.py", "test_plugins.py",
      "test_rig_leaf_imports.py"]),
    # PAD-315: Alien and ABBA's I/O-board rig shares the Emulate PB tab
    ("pb",      ["pinball_decryptor/plugins/pb/", "tools/pb_emu/",
                 "tools/pbio_emu/",
                 "pinball_decryptor/webui/emulate_pb_core.py",
                 "pinball_decryptor/webui/tabs/emulate_pb.py"],
     ["test_pb_*.py", "test_pbio_*.py", "test_mkpbmulti.py", "test_webui_emulate_pb.py",
      "test_plugins.py", "test_rig_leaf_imports.py"]),
    # PAD-2523: the container a savable game runs in, one for six makers
    ("xbox",    ["tools/xbox_emu/", "pinball_decryptor/webui/box_saves.py"],
     ["test_pad2523_save_states.py", "test_webui_emulate_*.py", "test_pad2510_*.py"]),
    ("pedretti", ["tools/pedretti_emu/", "pinball_decryptor/plugins/cgc/padrules_z5.c",
                  "pinball_decryptor/plugins/cgc/padrules_page.h", "tools/padvm/padpage.h", "tools/padvm/padquiet_sdl.h",
                  "pinball_decryptor/webui/emulate_pedretti_core.py",
                  "pinball_decryptor/webui/tabs/emulate_pedretti.py"],
     ["test_pad2384_*.py", "test_pad2510_*.py", "test_pad2519_*.py", "test_pad2545_*.py", "test_rigboard.py"]),
    ("cgc",     ["tools/cgc_emu/", "tools/cgcpf_emu/",
                 "pinball_decryptor/webui/emulate_cgc_core.py",
                 "pinball_decryptor/webui/tabs/emulate_cgc.py"],
     ["test_cgc_*.py", "test_cgcpf_*.py", "test_webui_emulate_cgc.py", "test_rigboard.py"]),
    ("pinmame", ["pinball_decryptor/plugins/pinmame_classic/",
                 "pinball_decryptor/webui/emulate_sam_core.py",
                 "pinball_decryptor/webui/tabs/emulate_sam.py"],
     ["test_pinmame_*.py", "test_pad2512_*.py", "test_plugins.py", "test_rig_leaf_imports.py"]),
    # -- The web UI: the shell, every tab, the page ------------------------
    # The rows above claim their own tabs first; this is everything else
    # under webui/ (the shell, compat, the host, the other tabs, the page's
    # static files) plus the dev launcher.  All in-process: about a minute.
    ("webui", ["pinball_decryptor/webui/", "pinball_decryptor/worktree_picker.py"],
     ["test_webui_*.py", "test_app_run_logic*.py", "test_gui_*.py",
      "test_log_pane_freeze.py", "test_worktree_*.py", "test_desktop_*.py",
      "test_installer.py", "test_preview_switch.py"]),
]
# (No `updater` zone: pinball_decryptor/core/ is a FULL trigger and the
# updater lives inside it - core changes run everything, on purpose.)

# A changed file matching any of these promotes the run to FULL outright.
FULL_TRIGGERS = [
    "pinball_decryptor/core/",       # shared by everything
    "pinball_decryptor/app.py",
    "pinball_decryptor/__init__.py",
    "pinball_decryptor/__main__.py",
    "tests/conftest.py",
    "pytest.ini",
    "requirements",
    ".github/",
]

# Changes here run NOTHING (docs and planning never execute).
NO_TEST_SUFFIXES = (".md", ".png", ".txt", ".json.example")
NO_TEST_PREFIXES = ("docs/", "plans/", "images/", "scripts/take_screenshots",
                    "scripts/shot_", "scripts/testpick")


def changed_files(since):
    """Working tree + staged changes; with --since, everything after REF."""
    base = ["git", "-C", REPO, "diff", "--name-only"]
    names = set()
    if since:
        names |= set(subprocess.check_output(
            base + [since], text=True).splitlines())
    else:
        names |= set(subprocess.check_output(base + ["HEAD"],
                                             text=True).splitlines())
        names |= set(subprocess.check_output(
            base + ["--cached"], text=True).splitlines())
        # new files never added (a ticket's new test file, PAD-1533's)
        names |= set(subprocess.check_output(
            ["git", "-C", REPO, "ls-files", "--others", "--exclude-standard"],
            text=True).splitlines())
    return sorted(n.strip().replace("\\", "/") for n in names if n.strip())


def classify(path):
    """-> ('zone', name) | ('full', why) | ('none', None) | ('self', path)"""
    # FULL triggers come FIRST: tests/conftest.py is a test file, but it is
    # also every test's fixtures - editing it must run everything.
    for trig in FULL_TRIGGERS:
        if path.startswith(trig):
            return ("full", trig)
    if path.startswith("tests/") and os.path.basename(path).startswith("test_"):
        return ("self", path)
    if path.endswith(NO_TEST_SUFFIXES) or path.startswith(NO_TEST_PREFIXES):
        return ("none", None)
    for name, sources, _tests in ZONES:
        if any(path.startswith(s) for s in sources):
            return ("zone", name)
    return ("full", "no zone rule for %s" % path)


def graph_eligible(path, why):
    """A FULL verdict the import graph may narrow: a file with no zone rule,
    or a core/app/__main__ trigger.  conftest.py, pytest.ini, requirements
    and .github/ stay FULL whatever the graph says."""
    return why.startswith("no zone rule") or why in GRAPH_TRIGGERS


def graph_pick(paths, graph=None, depth=None):
    """-> (test files, full_why or None, notes) for *paths* via the graph."""
    g = graph or testgraph.Graph(REPO)
    depth = testgraph.DEPTH if depth is None else depth
    picked, notes = set(), []
    for path in paths:
        if not g.known(path):        # deleted, or a name no string can say
            return set(), "%s (not in the import graph)" % path, notes
        tests, conf = g.tests_reaching(path, depth)
        if conf:
            return set(), "%s (conftest.py imports it)" % path, notes
        if not tests:
            # untested Python outside core is simply untested; a core file
            # or a data file nobody names is more likely reached some way
            # the graph cannot see (a glob, a folder walk): run it all
            if path.startswith(GRAPH_TRIGGERS) or not path.endswith(
                    (".py", ".pyw")):
                return set(), "%s (no test reaches it)" % path, notes
            notes.append("%s: no test reaches it" % path)
            continue
        notes.append("%s: %d test file(s) within %d imports"
                     % (path, len(tests), depth))
        picked |= tests
    if len(picked) > GRAPH_MOST * len(g.test_files()):
        return set(), "%s reach most of the suite (%d test files)" % (
            ", ".join(paths), len(picked)), notes
    return picked, None, notes


def zone_tests(names):
    out = []
    for zname, _sources, patterns in ZONES:
        if zname not in names:
            continue
        for pat in patterns:
            out.extend(sorted(glob.glob(os.path.join(REPO, "tests", pat))))
    return sorted(set(out))


def main(argv):
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("zones", nargs="*", help="zone names; empty = from git diff")
    ap.add_argument("--since", help="diff against this ref instead of HEAD")
    ap.add_argument("--dry", action="store_true", help="print, do not run")
    ap.add_argument("--list", action="store_true", help="show the zone table")
    ap.add_argument("--full", action="store_true", help="run the whole suite")
    if "--" in argv:
        cut = argv.index("--")
        argv, extra = argv[:cut], argv[cut + 1:]
    else:
        extra = []
    args = ap.parse_args(argv)

    if args.list:
        for name, sources, patterns in ZONES:
            files = zone_tests({name})
            print("%-9s %3d test files   sources: %s"
                  % (name, len(files), ", ".join(sources)))
        return 0

    known = {z[0] for z in ZONES}
    if args.zones:
        bad = [z for z in args.zones if z not in known]
        if bad:
            print("unknown zone(s): %s   (known: %s)"
                  % (", ".join(bad), ", ".join(sorted(known))))
            return 2
        picked, full_why, self_tests = set(args.zones), None, []
    elif args.full:
        picked, full_why, self_tests = set(), "--full", []
    else:
        picked, self_tests, full_why = set(), [], None
        graph_paths = []
        changes = changed_files(args.since)
        if not changes:
            print("no changes found - nothing to test.")
            return 0
        for path in changes:
            kind, val = classify(path)
            if kind == "full" and graph_eligible(path, val):
                graph_paths.append(path)
            elif kind == "full" and full_why is None:
                full_why = "%s (matched %s)" % (path, val)
            elif kind == "zone":
                picked.add(val)
            elif kind == "self":
                self_tests.append(os.path.join(REPO, val))
        print("changed: %d file(s)" % len(changes))
        if graph_paths and not full_why:
            got, full_why, notes = graph_pick(graph_paths)
            for line in notes:
                print("  " + line)
            self_tests.extend(os.path.join(REPO, t) for t in sorted(got))

    if full_why:
        print("FULL suite: %s" % full_why)
        cmd = [sys.executable, "-m", "pytest", "tests/"] + extra
    else:
        files = zone_tests(picked) + sorted(set(self_tests))
        if not files:
            print("zones: %s -> no tests to run." % (sorted(picked) or "none"))
            return 0
        print("zones: %s -> %d test file(s)"
              % (", ".join(sorted(picked)) or "(changed tests only)",
                 len(files)))
        # relative to the repo it runs in: 300+ absolute paths overflow
        # Windows' 32K command line (WinError 206)
        cmd = [sys.executable, "-m", "pytest"] + [
            os.path.relpath(f, REPO) for f in files] + extra
    print(" ".join(cmd[:6]) + (" ..." if len(cmd) > 6 else ""))
    if args.dry:
        return 0
    return subprocess.call(cmd, cwd=REPO)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
