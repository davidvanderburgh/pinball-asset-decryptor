"""PAD-1894: the game joins Wi-Fi from the share code a phone shows, as well as Stern's own.

Stern's Scan WiFi QR Code reads only Stern's layout ("S:<name>;P:<password>;" fields split on ';'). A phone's code is
"WIFI:S:<name>;T:WPA;P:<password>;H:false;;" (Android puts S: first, which Stern's parser misses), with \\ ; , : and "
escaped. portwifi.py finds the framework's store of the scanned text on each build; the runtime wraps it and hands a
phone's code on in Stern's layout."""
import glob
import os
import pathlib
import re

import pytest

from pinball_decryptor.plugins.stern import portgen, portwifi
from tests import test_spike2_mode_roster as R

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORTS = ROOT / "tools" / "spike2_emu" / "modes" / "sdk" / "ports"
RUNTIME = ROOT / "tools" / "spike2_emu" / "modes" / "sdk" / "pad_mode_runtime.c"


def _site(port):
    for line in port.read_text(encoding="utf-8").splitlines():
        p = line.split("#")[0].split()
        if len(p) >= 5 and p[:2] == ["site", "wifi_qr_store"]:
            return [int(x, 16) for x in p[2:5]]
    return None


def test_the_line_is_generated_per_build():
    # read off each build's own program: never carried from a reference, not in a recipe's hash
    assert portgen.generated("site", "wifi_qr_store  0x003d6a28 0xe3520000 0xe3000000")


def test_every_latest_port_has_the_store():
    have = {p.stem: _site(p) for p in PORTS.glob("*.port") if _site(p)}
    assert len(have) == 55                                         # the latest build of every title; PAD-2185: + Godzilla 1.17 beside 1.16
    assert have["godzilla_pro-1.16"][0] == 0x003D6A28             # found by hand in the game's program
    for name, (at, w0, w1) in have.items():
        assert w0 == portwifi.CMP_R2_0, name                      # cmp r2, #0 ; movw ip, "T"
        assert w1 & 0xFFF0F000 == 0xE300C000, name


def test_derived_ports_and_older_cards_get_the_line():
    src = (ROOT / "pinball_decryptor" / "plugins" / "stern" / "port_derive.py").read_text(encoding="utf-8")
    assert "portwifi.lines(b)" in src
    mw = (ROOT / "pinball_decryptor" / "plugins" / "stern" / "mode_write.py").read_text(encoding="utf-8")
    assert "portwifi.lines(" in mw                                 # a shipped older port, topped up from the card


def test_no_store_in_a_build_without_the_parser():
    from pinball_decryptor.plugins.stern.portchallenge import Elf
    from tests import test_pad1017_coop_lines as L
    assert portwifi.find(Elf(L._elf([0xE1A00000] * 16)))[0] is None


ELFS = sorted(p for d in os.environ.get(
    "PAD_GAME_ELFS", "C:/Users/david/Documents/development/pad-triage/work/artifacts/PAD-1894/elfs").split(";")
    for p in glob.glob(os.path.join(d, "*.elf")))


@pytest.mark.skipif(not ELFS, reason="no shipped game programs here (PAD_GAME_ELFS)")
def test_the_finder_reads_every_shipped_program():
    for p in ELFS:
        got, why = portwifi.lines(open(p, "rb").read())
        assert got, (p, why)
        port = PORTS / (re.sub(r"\.0\.elf$", "", os.path.basename(p)) + ".port")
        if port.exists():
            assert got[0].split()[2] == "0x%08x" % _site(port)[0], port.name


REWRITE_MAIN = r"""
#include <stdio.h>
#include <string.h>
@FN@
int main(void)
{
    static const char *cases[] = {
        "WIFI:S:Home Net;T:WPA;P:secret123;H:false;;",   /* Android: S: first */
        "WIFI:T:WPA;S:Home;P:pa\\;ss;;",                  /* a ';' of its own: Stern's layout cannot say it */
        "WIFI:T:WPA;S:Caf\\\\e\\:1;P:a\\,b\\\"c;;",       /* escapes are the characters themselves */
        "wifi:s:\"Quoted\";p:x;;",                        /* any case; quotes are not the value's */
        "WIFI:T:nopass;S:Open;;",                         /* an open network */
        "WIFI:T:WPA;P:nosid;;",                           /* no name */
        "REG:T:WPA;S:x;P:y;",                             /* Stern's own: as it came */
        "WIFI:S:Net;T:SAE;R:1;P:pw:with:colons;H:true;;",
        "WIFI:",
        "WIFI:S:Hidden;T:WPA;P:abc;H:true",               /* no closing ;; */
        0 };
    char out[600];
    int i;
    for (i = 0; cases[i]; i++) {
        int m = wqr_rewrite(cases[i], strlen(cases[i]), out, sizeof out);
        printf("%d|%s\n", m, m < 0 ? "" : out);
    }
    return 0;
}
"""


def test_a_phones_code_is_rewritten_into_sterns_layout(tmp_path):
    fn = R._lift(RUNTIME.read_text(encoding="utf-8"),
                 "static int wqr_rewrite(const char *s, unsigned n, char *out, unsigned cap)")
    out = R._host_run(tmp_path, REWRITE_MAIN.replace("@FN@", fn)).splitlines()
    assert out == ["23|S:Home Net;P:secret123;", "-1|", '18|S:Caf\\e:1;P:a,b"c;', "13|S:Quoted;P:x;",
                   "10|S:Open;P:;", "-1|", "-1|", "23|S:Net;P:pw:with:colons;", "-1|", "15|S:Hidden;P:abc;"]


def test_the_store_is_wrapped_whenever_the_port_names_it():
    src = RUNTIME.read_text(encoding="utf-8")
    arm = R._lift(src, "static void wqr_arm(void)")
    assert 'hook_wrap_at(fn("wifi_qr_store"), (void *)wqr_wrap, 0)' in arm     # opens with cmp, not a push
    wrap = R._lift(src, "static unsigned long wqr_wrap(")
    assert "len < 4096" in wrap and wrap.count("wqr_game(") == 2              # anything else goes on as it came
    assert "r1 & 0xffffu" in wrap and "r2 & 1u" in wrap                        # PAD-2143: Spike 3's u16 length, bool
    assert "wqr_arm();" in src and "wqr_cfg_only()" in src


@pytest.mark.skipif(not any(p.endswith("godzilla_pro-1.16.0.elf") for p in ELFS),
                    reason="no Godzilla Pro 1.16 program here (PAD_GAME_ELFS)")
def test_an_older_port_gets_the_line_from_the_cards_own_program(tmp_path):
    from pinball_decryptor.plugins.stern import mode_write as MW
    elf = open(next(p for p in ELFS if p.endswith("godzilla_pro-1.16.0.elf")), "rb").read()
    text = (PORTS / "godzilla_pro-1.16.port").read_text(encoding="utf-8")
    old = tmp_path / "old.port"                                   # a shipped port from before the line
    old.write_text("\n".join(l for l in text.splitlines() if "wifi_qr_store" not in l), encoding="utf-8")
    got = MW.with_wifi_qr(str(old), elf, str(tmp_path / "scratch"))
    assert got != str(old) and _site(pathlib.Path(got))[0] == 0x003D6A28
    assert MW.with_wifi_qr(str(PORTS / "godzilla_pro-1.16.port"), elf, str(tmp_path / "s2")) \
        == str(PORTS / "godzilla_pro-1.16.port")                 # one that has it: as it is


def test_the_tick_is_for_spike_2_and_spike_3_games():
    from types import SimpleNamespace as NS
    from pinball_decryptor.plugins.stern import mode_project as MP, wifi_qr as WQ
    assert WQ.title_refusal(None) == WQ.NO_TITLE
    pok = MP.profiles()["pokemon_le_0_88_spike3"]
    assert WQ.title_refusal(pok) == ""                                    # PAD-2143: a Spike 3 title with a port
    none = NS(arch="a64", port=MP.SPIKE3_PORT_PREFIX + "no_such_title-0.01.port", label="No Such Title 0.01")
    assert WQ.title_refusal(none) == WQ.NO_PORT % "No Such Title 0.01"     # no port: no runtime there
    acdc = MP.profiles()["ac_dc_remastered_0_87_spike3"]
    assert WQ.title_refusal(acdc) == ""                                   # PAD-2150 gave it a port
    assert WQ.title_refusal(NS(arch="arm")) == ""
    assert WQ.cfg_text(True).splitlines()[-2:] == ["wifiqr on", "only"] and "only" not in WQ.cfg_text(False)


SPIKE3_PORTS = PORTS / "spike3"


def test_every_latest_spike_3_port_has_the_store():
    # PAD-2143: read off each build's program by portwifi.lines_a64; older builds get it from the card at Write
    have = {p.stem: _site(p) for p in SPIKE3_PORTS.glob("*.port") if _site(p)}
    assert set(have) == {"ac_dc_remastered-0.87",   # PAD-2378
                         "fallout_le-0.82", "fallout_le-0.83", "pokemon_le-0.88", "pokemon_pro-0.88", "star_wars_2025_le-0.96",
                         "star_wars_2025_le-0.98",   # PAD-2204: carried from 0.96 and 0.82
                         "star_wars_2025_pro-0.84", "star_wars_2025_pro-0.98", "star_wars_elg-1.10", "transformers_mtmte_le-0.96", "transformers_mtmte_le-1.00",
                         "walking_dead_remastered_le-0.92", "walking_dead_remastered_le-0.95"}   # PAD-2204: 0.95
    assert have["pokemon_le-0.88"][0] == 0x007ED130                       # found by hand in the game's program
    for name, (at, w0, w1) in have.items():
        assert w0 & 0x9F000000 == 0x90000000, name                        # opens with adrp (moved by hook_a64)


def test_the_spike_3_finder_refuses_what_is_not_a_game():
    from tests import test_pad1017_coop_lines as L
    got, why = portwifi.lines(L._elf([0xE1A00000] * 16))                 # a 32-bit program goes the Spike 2 way
    assert not got and why
    assert not portwifi._is_a64(b"not an elf at all")


GAMES = sorted(glob.glob(os.path.join(os.environ.get("PAD_SPIKE3_GAMES", "C:/tmp/PAD-2143/progs"), "*.game")))


@pytest.mark.skipif(not GAMES, reason="no Spike 3 game programs here (PAD_SPIKE3_GAMES)")
def test_the_spike_3_finder_reads_every_title():
    for p in GAMES:
        got, why = portwifi.lines(open(p, "rb").read())
        assert got, (p, why)
        stem = re.sub(r"-(\d+)_(\d+)_0\.game$", r"-\1.\2", os.path.basename(p))
        port = SPIKE3_PORTS / (stem + ".port")
        if port.exists():
            assert got[0].split()[2] == "0x%08x" % _site(port)[0], port.name
