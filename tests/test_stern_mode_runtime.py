"""Tests for :mod:`pinball_decryptor.plugins.stern.mode_runtime` (item 127; item 149 uses it).

The app SHIPS the mode runtime as a pinned object (``sdk/prebuilt/mode.so``): no user
builds anything. These pin that the object is an ARM shared object, that it was built
from the SDK sources as they are now (a stale object fails here, naming the builder), that
every port the SDK carries is found by game and version, and - where the cross compiler
is installed - that rebuilding gives the same bytes. Desk only: no card, no rig.
"""

import os
import re
import shutil
import struct
import subprocess
import sys

import pytest

from pinball_decryptor.plugins.stern import mode_runtime as MR

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")

PORTS = [
    ("aerosmith", "1.16"),
    ("aerosmith_le", "1.15"),
    ("aerosmith_le", "1.16"),
    ("avengers_infinity_le", "1.09"),
    ("avengers_infinity_le", "1.10"),
    ("avengers_infinity_le", "1.12"),  # PAD-1555
    ("avengers_infinity_pro", "1.10"),
    ("avengers_infinity_pro", "1.12"),  # PAD-1555
    ("batman", "1.13"),
    ("batman", "1.14"),
    ("beatles", "1.29"),
    ("deadpool_le", "1.14"),
    ("deadpool_le", "1.16"),
    ("deadpool_pro", "1.16"),
    ("dungeons_and_dragons_le", "1.00"),
    ("dungeons_and_dragons_le", "1.10"),
    ("dungeons_and_dragons_le", "1.11"),  # PAD-1555
    ("dungeons_and_dragons_pro", "1.10"),
    ("dungeons_and_dragons_pro", "1.11"),  # PAD-1555
    ("elvira3", "1.13"),
    ("foo_fighters_le", "1.04"),
    ("foo_fighters_le", "1.05"),  # PAD-1555
    ("foo_fighters_pro", "1.04"),
    ("foo_fighters_pro", "1.05"),  # PAD-1555
    ("godzilla_le", "1.16"),
    ("godzilla_le", "1.17"),          # PAD-2185
    ("godzilla_pro", "1.15"),
    ("godzilla_pro", "1.16"),
    ("godzilla_pro", "1.17"),         # PAD-2185
    ("guardians", "1.15"),
    ("guardians_le", "1.14"),
    ("guardians_le", "1.15"),
    ("iron_maiden_le", "1.16"),
    ("iron_maiden_le", "1.18"),
    ("iron_maiden_pro", "1.18"),
    ("james_bond_60th_le", "1.11"),
    ("james_bond_le", "1.06"),
    ("james_bond_pro", "1.06"),
    ("jaws_le", "1.02"),
    ("jaws_pro", "1.02"),
    ("john_wick_le", "1.01"),
    ("john_wick_le", "1.02"),
    ("john_wick_pro", "1.02"),
    ("jurassic_park_le", "1.16"),
    ("jurassic_park_pro", "1.16"),
    ("jurassic_park_the_pin", "1.05"),
    ("king_kong_le", "0.97"),
    ("king_kong_le", "1.00"),  # PAD-1555
    ("king_kong_le", "1.01"),  # PAD-1555
    ("king_kong_pro", "0.97"),
    ("king_kong_pro", "1.01"),  # PAD-1555
    ("led_zeppelin_le", "1.22"),
    ("led_zeppelin_pro", "1.22"),
    ("mando_le", "1.44"),
    ("mando_le", "1.45"),
    ("mando_pro", "1.45"),
    ("metallica_spike", "1.03"),
    ("metallica_spike", "1.04"),
    ("metallica_spike", "1.05"),  # PAD-1555
    ("munsters_le", "1.28"),
    ("munsters_pro", "1.28"),
    ("rush_le", "1.18"),
    ("rush_le", "1.19"),
    ("rush_pro", "1.19"),
    ("star_wars_elg", "1.10"),
    ("star_wars_le", "1.30"),
    ("star_wars_le", "1.31"),
    ("star_wars_pro", "1.31"),
    ("stranger_things", "1.13"),
    ("stranger_things_le", "1.12"),
    ("stranger_things_le", "1.13"),
    ("sword_of_rage_le", "1.18"),
    ("sword_of_rage_le", "1.19"),
    ("sword_of_rage_pro", "1.19"),
    ("turtles_le", "1.59"),
    ("turtles_pro", "1.58"),
    ("turtles_pro", "1.59"),
    ("uncanny_xmen_le", "0.98"),
    ("uncanny_xmen_pro", "0.98"),
    ("venom_le", "1.07"),
    ("venom_pro", "1.07"),
]


def test_sdk_dir_is_the_checkouts():
    assert os.path.normcase(os.path.realpath(MR.sdk_dir())) == os.path.normcase(os.path.realpath(SDK))


def test_prebuilt_object_is_an_arm_shared_object():
    path = MR.prebuilt_object()
    with open(path, "rb") as f:
        head = f.read(52)
    assert head[:4] == b"\x7fELF"
    assert head[4] == 1, "ELFCLASS32"
    assert head[5] == 1, "little endian"
    e_type, e_machine = struct.unpack_from("<HH", head, 16)
    assert e_type == 3, "ET_DYN (a shared object the game preloads)"
    assert e_machine == 40, "EM_ARM"


def test_prebuilt_object_is_current():
    reasons = MR.stale_reasons()
    assert not reasons, "the pinned mode runtime is STALE: " + "; ".join(reasons)
    assert MR.prebuilt_is_current()


def test_sources_file_lists_every_source_and_the_compiler():
    sums, compiler = MR.recorded()
    for name in MR.SOURCES + ("mode.so",):
        assert re.fullmatch(r"[0-9a-f]{64}", sums.get(name, "")), name
    assert "arm-linux-gnueabihf-gcc" in compiler


def test_prebuilt_a64_object_is_an_aarch64_shared_object():
    # PAD-1269: the Spike 3 machine is 64-bit ARM, so its pinned runtime is an aarch64 .so.
    path = MR.prebuilt_object("a64")
    with open(path, "rb") as f:
        head = f.read(52)
    assert head[:4] == b"ELF"
    assert head[4] == 2, "ELFCLASS64"
    assert head[5] == 1, "little endian"
    e_type, e_machine = struct.unpack_from("<HH", head, 16)
    assert e_type == 3, "ET_DYN (a shared object the game preloads)"
    assert e_machine == 183, "EM_AARCH64"


def test_prebuilt_a64_object_is_current():
    reasons = MR.stale_reasons("a64")
    assert not reasons, "the pinned Spike 3 mode runtime is STALE: " + "; ".join(reasons)
    assert MR.prebuilt_is_current("a64")


def test_a64_sources_file_lists_every_source_including_the_hook_layer():
    sums, compiler = MR.recorded("a64")
    for name in MR.SOURCES_A64 + ("mode64.so",):
        assert re.fullmatch(r"[0-9a-f]{64}", sums.get(name, "")), name
    assert "hook_a64.h" in MR.SOURCES_A64
    assert "aarch64" in compiler


def _copy_sdk(tmp_path):
    sdk = tmp_path / "sdk"
    (sdk / "prebuilt").mkdir(parents=True)
    for name in MR.SOURCES:
        shutil.copy(os.path.join(SDK, name), sdk / name)
    for name in ("mode.so", "SOURCES.sha256"):
        shutil.copy(os.path.join(SDK, "prebuilt", name), sdk / "prebuilt" / name)
    return sdk


def test_a_changed_source_is_stale_and_names_the_builder(tmp_path, monkeypatch):
    sdk = _copy_sdk(tmp_path)
    monkeypatch.setattr(MR, "sdk_dir", lambda: str(sdk))
    assert MR.prebuilt_is_current()
    with open(sdk / "mode_file.c", "ab") as f:
        f.write(b"\n/* an edit */\n")
    reasons = MR.stale_reasons()
    assert len(reasons) == 1 and "mode_file.c" in reasons[0]
    assert "build_prebuilt.sh" in reasons[0]
    assert not MR.prebuilt_is_current()


def test_a_crlf_checkout_of_unchanged_sources_is_current(tmp_path, monkeypatch):
    sdk = _copy_sdk(tmp_path)
    monkeypatch.setattr(MR, "sdk_dir", lambda: str(sdk))
    for name in ("pad_mode.h", "pad_mode_runtime.c", "mode_file.c"):
        data = (sdk / name).read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        (sdk / name).write_bytes(data)
    assert MR.stale_reasons() == []


def test_a_swapped_object_is_stale(tmp_path, monkeypatch):
    sdk = _copy_sdk(tmp_path)
    monkeypatch.setattr(MR, "sdk_dir", lambda: str(sdk))
    with open(sdk / "prebuilt" / "mode.so", "ab") as f:
        f.write(b"\0")
    reasons = MR.stale_reasons()
    assert reasons and "build_prebuilt.sh" in reasons[0]


def test_a_missing_object_names_the_builder(tmp_path, monkeypatch):
    sdk = _copy_sdk(tmp_path)
    os.remove(sdk / "prebuilt" / "mode.so")
    monkeypatch.setattr(MR, "sdk_dir", lambda: str(sdk))
    with pytest.raises(FileNotFoundError, match="build_prebuilt.sh"):
        MR.prebuilt_object()


@pytest.mark.parametrize("game_dir,version", PORTS)
def test_port_file_finds_every_port(game_dir, version):
    path = MR.port_file(game_dir, version)
    assert path and os.path.isfile(path)
    assert os.path.basename(path) == "%s-%s.port" % (game_dir, version)
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    assert re.search(r"^game\s+%s\s*$" % re.escape(game_dir), text, re.M)
    assert re.search(r"^version\s+%s\s*$" % re.escape(version), text, re.M)


def test_port_file_reads_a_card_titles_version():
    want = MR.port_file("godzilla_pro", "1.15")
    for v in ("1_15_0", "1.15.0", "1_15"):
        assert MR.port_file("godzilla_pro", v) == want


def test_port_file_is_none_for_a_build_without_one():
    assert MR.port_file("godzilla_pro", "1.99") is None
    assert MR.port_file("no_such_game", "1.15") is None
    assert MR.port_file("godzilla_pro", "1.15.1") is None
    assert MR.port_file("", "1.15") is None
    assert MR.port_file("godzilla_pro", None) is None


def test_ports_lists_what_the_sdk_carries():
    assert MR.ports() == sorted(PORTS)


# key -> the runtime's #define that sizes its table (pad_mode_runtime.c)
_PORT_TABLES = {"site": "N_SITES", "data": "N_DATA", "value": "N_VALUES", "shot": "N_SHOTS",
                "callout": "N_ROLES", "scene": "N_ROLES", "text": "N_TEXTS", "event": "N_EVENTS",
                "lamp": "N_LAMPS", "switch": "N_SWITCHES"}


@pytest.mark.parametrize("game_dir,version", PORTS)
def test_every_port_fits_the_runtimes_tables(game_dir, version):
    """Two features merged into one port (the mode-leds lamp lines and the item 154 display lines
    went into both Godzilla ports at once) must still fit: the runtime reads up to PORT_MAX bytes
    of a port and keeps each kind of line in a fixed table, and a line past a full table is lost
    to the game (the boot log names it). A port that outgrows a table fails here, named."""
    with open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8") as f:
        src = f.read()
    cap = {k: int(re.search(r"#define %s\s+(\d+)" % d, src).group(1)) for k, d in _PORT_TABLES.items()}
    port_max = int(re.search(r"#define PORT_MAX\s+(\d+)", src).group(1))
    path = MR.port_file(game_dir, version)
    with open(path, "rb") as f:
        raw = f.read()
    assert len(raw) <= port_max, "%s is %d bytes; the runtime reads %d" % (path, len(raw), port_max)
    count = {}
    for line in raw.decode("utf-8").splitlines():
        words = line.split("#", 1)[0].split()
        if words and words[0] in cap:
            count[words[0]] = count.get(words[0], 0) + 1
    for key, n in count.items():
        assert n <= cap[key], "%s has %d %s lines; the runtime keeps %d (%s)" % (
            os.path.basename(path), n, key, cap[key], _PORT_TABLES[key])


# ---- the runtime's port reader, on the host (the integration of mode-leds and item 154 display) ------
_READER = r"""
#include <stdio.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include "pad_mode.h"
typedef unsigned pm_addr;            /* PAD-1269: the 32-bit build's address and register types */
typedef unsigned pm_reg;
static unsigned long game_base;      /* PAD-1269: a PIE's load address, 0 on Spike 2 */
static const char *PORT_FILES[2];
static int events, lamps, rules;
static void event_line(const char *s) { events++; }
static void lamp_line(const char *s) { lamps++; }
static int cabs;
static void cab_line(const char *s) { cabs++; }   /* PAD-1040: `cablamp` lines, the cabinet's lights */
static void rule_line(const char *s) { rules++; }      /* item 160: `rule` lines, the stock rules section */
static void gshot_line(const char *s) { }              /* PAD-2153: `gshot` lines, the game's own shot bits */
@HELPERS@
@SECTION@
int main(int argc, char **argv)
{
    int ok;
    PORT_FILES[0] = PORT_FILES[1] = argv[1];
    ok = port_load();
    printf("ok=%d game=%s version=%s site=%d data=%d value=%d shot=%d text=%d scene=%d callout=%d "
           "event=%d lamp=%d dropped=%d too_long=%d last_site=%s\n", ok, port.game, port.version, port.n_site,
           port.n_data, port.n_value, port.n_shot, port.n_text, port.n_scene, port.n_callout, events, lamps,
           port.dropped, port.too_long, port.n_site ? port.site[port.n_site - 1].name : "-");
    return 0;
}
"""


def _c_function(src, signature_re):
    m = re.search(signature_re, src)
    assert m, signature_re
    i, depth = src.index("{", m.start()), 0
    for j in range(i, len(src)):
        depth += {"{": 1, "}": -1}.get(src[j], 0)
        if depth == 0:
            return src[m.start():j + 1]
    raise AssertionError(signature_re)


@pytest.fixture(scope="module")
def port_reader(tmp_path_factory):
    if os.name == "nt" or sys.platform == "darwin":
        pytest.skip("the harness needs a host ELF C toolchain")
    cc = next((c for c in ("gcc", "cc", "clang") if shutil.which(c)), None)
    if not cc:
        pytest.skip("no host C compiler")
    with open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8") as f:
        src = f.read()
    start = src.index("/* The port is read in PORT_CHUNK pieces")
    end = src.index("static struct site *site(const char *name)")
    helpers = "\n".join(_c_function(src, r) for r in (
        r"static int str_eq\(", r"static void str_copy\(", r"static int hexval\(", r"static uint64_t number\("))
    d = tmp_path_factory.mktemp("port_reader")
    (d / "reader.c").write_text(_READER.replace("@HELPERS@", helpers).replace("@SECTION@", src[start:end]))
    exe = d / "reader"
    r = subprocess.run([cc, "-std=gnu17", "-O1", "-Wall", "-Wno-unused-function", "-Wno-unused-parameter",
                        "-Wno-unused-variable", "-I", SDK, "-o", str(exe), str(d / "reader.c")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr

    def read(path):
        out = subprocess.run([str(exe), str(path)], capture_output=True, text=True, check=True).stdout.split()
        return dict(w.split("=", 1) for w in out)
    return read


@pytest.mark.parametrize("game_dir,version", [("godzilla_le", "1.16"), ("godzilla_pro", "1.15")])
def test_the_reader_takes_every_line_of_a_merged_port(port_reader, game_dir, version):
    """Both Godzilla ports carry the display lines, 86-88 lamp lines and then the stock-rule lines past
    16 KB, in 4 KB chunks: the reader takes every line, whatever chunk boundary it straddles."""
    path = MR.port_file(game_dir, version)
    with open(path, encoding="utf-8") as f:
        lines = [l.split("#", 1)[0].split() for l in f]
    want = {k: sum(1 for w in lines if w and w[0] == k) for k in ("site", "data", "value", "event", "lamp")}
    got = port_reader(path)
    assert got["ok"] == "1" and got["game"] == game_dir and got["version"] == version
    for k, n in want.items():
        assert int(got[k]) == n, (k, got[k], n)
    assert got["dropped"] == "0" and got["too_long"] == "0"
    last = [w[1] for w in lines if w and w[0] == "site"][-1]
    assert got["last_site"] == last                        # the file's own last site line, whatever comes after the lamps


def test_the_reader_says_what_it_could_not_take(port_reader, tmp_path):
    src = os.path.join(SDK, "pad_mode_runtime.c")
    with open(src, encoding="utf-8") as f:
        text = f.read()
    n_sites = int(re.search(r"#define N_SITES\s+(\d+)", text).group(1))
    port_max = int(re.search(r"#define PORT_MAX\s+(\d+)", text).group(1))
    full = tmp_path / "full.port"
    full.write_text("game g\nversion 1\n" + "".join("site s%d 0x%x 0 0\n" % (i, 0x1000 + 4 * i)
                                                  for i in range(n_sites + 2)) + "lamp 1 0 LAST")
    got = port_reader(full)
    assert (got["site"], got["dropped"], got["lamp"], got["too_long"]) == (str(n_sites), "2", "1", "0")
    long_ = tmp_path / "long.port"
    body = "game g\n" + "# padding\n" * (port_max // 10) + "lamp 1 0 CUT BY THE LIMIT\n"
    long_.write_text(body)
    got = port_reader(long_)
    assert got["too_long"] == "1" and got["lamp"] == "0" and got["game"] == "g"


def test_git_never_line_ending_converts_the_object():
    """The object is committed and shipped, and ``tools/spike2_emu/.gitattributes`` says
    ``* text eol=lf`` for its whole folder. A ``binary`` line in the ROOT file lost to that
    (a deeper file wins): git reported ``text: set`` for mode.so, so a rebuild whose bytes
    held a CR LF pair would have been committed with the CR taken out. Skips where this is
    not a git checkout git can read (a Windows worktree seen from WSL)."""
    git = shutil.which("git")
    if not git:
        pytest.skip("no git")
    rel = "tools/spike2_emu/modes/sdk/prebuilt/mode.so"
    try:
        r = subprocess.run([git, "-C", ROOT, "check-attr", "text", "--", rel],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        pytest.skip("git could not run: %s" % e)
    if r.returncode != 0 or rel not in r.stdout:
        pytest.skip("not a git checkout git can read here: %s" % (r.stderr or r.stdout).strip())
    assert r.stdout.strip() == rel + ": text: unset", r.stdout


def _cross_gcc():
    return shutil.which("arm-linux-gnueabihf-gcc")


@pytest.mark.skipif(sys.platform == "win32" or not _cross_gcc() or not shutil.which("bash"),
                    reason="needs arm-linux-gnueabihf-gcc (the PAD-Runtime distro has it)")
def test_rebuilding_gives_the_same_bytes(tmp_path):
    _sums, compiler = MR.recorded()
    have = subprocess.run([_cross_gcc(), "--version"], capture_output=True, text=True).stdout
    have = have.splitlines()[0] if have else ""
    if have.strip() != compiler.strip():
        pytest.skip("this compiler (%s) is not the one the object was pinned with (%s)"
                    % (have, compiler))
    out = tmp_path / "rebuilt"
    r = subprocess.run(["bash", os.path.join(SDK, "build_prebuilt.sh"), "-o", str(out)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    with open(MR.prebuilt_object(), "rb") as a, open(out / "mode.so", "rb") as b:
        assert a.read() == b.read(), "a rebuild of the same sources differs from prebuilt/mode.so"
    with open(MR.sources_file(), "rb") as a, open(out / "SOURCES.sha256", "rb") as b:
        assert a.read().replace(b"\r", b"") == b.read()


def test_a_port_value_can_be_negative():
    """Item 163: `value countdown_step -1` (Star Wars ELG, Munsters, Jurassic Park Pin count their
    number requests DOWN). The runtime's port number reader took no minus sign, so the line was
    dropped and every countdown number went to the "one" request's own list."""
    rt = open(os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk",
                           "pad_mode_runtime.c"), encoding="utf-8").read()
    body = rt[rt.index("static uint64_t number(const char **p, int *ok)"):]
    body = body[:body.index("\n}\n")]
    assert "if (s[0] == '-') { neg = 1; s++; }" in body and "return neg ? (uint64_t)0 - x : x;" in body


def test_stack_no_never_waits_for_the_base_play_a_port_names():
    """PAD-420: John Wick's locations (cmode_location_john_wicks_house, ...) start a few shots into a ball - past the
    ball-start window that marks Venom's mini modes as base play - and one runs for nearly all of every ball, so a
    `stack no` mode that waited for them would hardly ever start. `text stack_base_names` lists class-name prefixes
    the generic route skips; a multiball is never skipped."""
    src = open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8").read()
    body = src[src.index("static int stock_named_base(const char *nm)"):]
    body = body[:body.index("\n}\n") + 3]
    assert 'pm_port_text("stack_base_names")' in body and "*q != ','" in body
    gen = src[src.index("static int stock_generic(unsigned kinds)"):]
    gen = gen[:gen.index("\n}\n") + 3]
    assert "if (c == 1 && stock_named_base(nm)) continue;" in gen
    for key in ("john_wick_le-1.02", "john_wick_pro-1.02"):
        port = open(os.path.join(SDK, "ports", key + ".port"), encoding="utf-8").read()
        assert re.search(r"^text stack_base_names +cmode_location_$", port, re.M), key


def test_a_port_can_ask_for_the_bus_ids_its_build_fires():
    """PAD-420: `value event_census 1` logs, every 2 s, the dispatch's ids since the last look - how a port finds a
    build's own event ids (Jaws Pro 1.02: its dispatch ran, none of Jaws LE's named ids came). Off unless asked."""
    src = open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8").read()
    body = src[src.index("static void event_census(void)\n{"):]
    body = body[:body.index("\n}\n") + 3]
    assert 'if (!pm_port_value("event_census", 0) || pm_ms() < next) return;' in body
    assert "d = event_fired[id] - seen[id];" in body
    assert "event_census();                           /* PAD-420: `value event_census 1` */" in src


def test_a64_build_fails_on_a_narrowed_log_format():
    """PAD-1273: on Spike 3 a pm_addr / pm_reg is 64 bits, and a log line that printed one through %x
    showed only its low 32 bits. The runtime's lines print them through PMA / PMU ("lx" / "lu" on
    a64, the "x" / "u" they always had on Spike 2), and the a64 build makes -Wformat an error so a
    new line that narrows an address fails to build instead of logging the wrong address."""
    with open(os.path.join(SDK, "build_mode.sh"), encoding="utf-8") as f:
        a64 = next(l for l in f if l.strip().startswith("a64)"))
    assert 'ARCHWARN="-Werror=format"' in a64 and "Wno-error=format" not in a64
    with open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8") as f:
        src = f.read()
    assert re.search(r'#if PM_A64\s+#define PMA "lx"\s+#define PMU "lu"\s+#else\s+#define PMA "x"\s+#define PMU "u"', src)


def test_runtime_keeps_crash_records_and_rotates_its_log():
    """PAD-1788: the runtime records every game crash, start and hang in /dump/pad_crashes, and mode.log rotates
    at 4 MB into .1 to .3 instead of stopping at a line cap. crash_test_mode.c is the rig proof's crasher."""
    sdk = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spike2_emu", "modes", "sdk")
    src = open(os.path.join(sdk, "pad_mode_runtime.c"), encoding="utf-8").read()
    for want in ("cr_arm", "pad_rec_crash_feed", "pad_rec_tick", "log_rotate"):
        assert want in src, want
    # PAD-1787: the records themselves moved to the flight recorder, so a card without modes has them too
    assert "cr_on_signal" not in src and "cr_watch" not in src
    rec = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pinball_decryptor",
                            "resources", "remote", "pad-rec.c"), encoding="utf-8").read()
    for want in ('"/dump/pad_crashes"', "cr_on_signal", "cr_watch", "restart.why", "pad_rec_crash_feed", "MARK_CRASH"):
        assert want in rec, want
    assert "LOG_ROTATE_BYTES" in src and "log_lines > 40000" not in src
    test_mode = open(os.path.join(sdk, "crash_test_mode.c"), encoding="utf-8").read()
    assert "PM_REGISTER" in test_mode and '"crash_test"' in test_mode
