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
    assert len(have) == 53                                         # the latest build of every title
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
    assert "r1 < 4096" in wrap and wrap.count("wqr_game(") == 2               # anything else goes on as it came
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


def test_the_tick_is_for_spike_2_games():
    from types import SimpleNamespace as NS
    from pinball_decryptor.plugins.stern import wifi_qr as WQ
    assert WQ.title_refusal(None) == WQ.NO_TITLE
    assert WQ.title_refusal(NS(arch="a64")) == WQ.SPIKE3
    assert WQ.title_refusal(NS(arch="arm")) == ""
    assert WQ.cfg_text(True).splitlines()[-2:] == ["wifiqr on", "only"] and "only" not in WQ.cfg_text(False)
