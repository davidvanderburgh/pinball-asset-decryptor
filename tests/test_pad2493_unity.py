"""PAD-2493: starts_on = select, ends_on and light_shots in the Unity runtime (Spooky's Beetlejuice, Evil Dead, Scooby-Doo,
Halloween, Ultraman and Texas Chainsaw): the list on the real PadBlocks.cs with its stand-in game (Mono), and the rules'
places in PadModes.cs. The rigs' proof is scripts/proof_pad2493.sh."""
import os
import re
import shutil
import subprocess

import pytest

UNITY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spooky_emu", "modes", "unity")

PROGRAM = r"""
using System;
using System.Collections.Generic;
using PadModes;
public static class ListProgram {
  static StandIn g; static SMode m;
  static void Open(bool held) {
    g.P.ListOpen(m, "PICK ONE", new List<string> { "ALPHA", "BETA", "GAMMA" }, 0xffd24a, new[] { "left", "right", "go" }, 10, held,
      at => Console.WriteLine("DONE " + at + " menu " + (g.P.Menu == null ? "shut" : "open")));
  }
  static void Press(string b) { Console.WriteLine("ate " + b + " " + g.P.MenuTakes(b)); g.P.MenuDown(b); }
  public static void Main() {
    g = new StandIn(); m = new SMode { Name = "Alpha", File = "a.mode" }; g.Modes.Add(m);
    g.P = new BPlayer(g, new List<IBMode>()); g.BallLive = true; SMode.Now = 100;
    Open(true); Console.WriteLine("open off " + g.P.FlippersOff() + " sel " + g.P.Menu.Sel);
    Press("left"); Console.WriteLine("sel " + g.P.Menu.Sel);
    Press("right"); Press("right"); Console.WriteLine("sel " + g.P.Menu.Sel);
    Press("spinner");
    Press("go"); Console.WriteLine("off " + g.P.FlippersOff());
    Open(false); Console.WriteLine("open off " + g.P.FlippersOff());
    SMode.Now += 9; g.P.MenuTick(SMode.Now); Console.WriteLine(g.P.Menu == null ? "shut" : "still open");
    SMode.Now += 2; g.P.MenuTick(SMode.Now);
    Open(true); g.P.ListClose("the ball ended"); Console.WriteLine(g.P.Menu == null ? "shut" : "open");
    g.P.ListClose("again");
  }
}
"""


def test_the_list_moves_picks_times_out_and_closes(tmp_path):
    if not shutil.which("mcs") or not shutil.which("mono"):
        pytest.skip("needs Mono's compiler (mcs) and mono")
    (tmp_path / "l.cs").write_text(PROGRAM, encoding="utf-8")
    got = subprocess.run(["mcs", "-nologo", "-main:ListProgram", "-out:" + str(tmp_path / "l.exe"), str(tmp_path / "l.cs"),
                          os.path.join(UNITY, "PadBlocks.cs"), os.path.join(UNITY, "PadCode.cs"), os.path.join(UNITY, "BlocksStandIn.cs")], capture_output=True, text=True)
    assert got.returncode == 0, got.stdout + got.stderr
    got = subprocess.run(["mono", str(tmp_path / "l.exe")], capture_output=True, text=True, timeout=60)
    assert got.stdout.splitlines() == [
        "HOLD on", "FLIPPERS off", "open off True sel 0",
        "ate left True", "sel 2",                                   # it wraps
        "ate right True", "ate right True", "sel 1",
        "ate spinner False",
        "ate go True", "HOLD off", "FLIPPERS on", "DONE 1 menu shut", "off False",
        "open off False", "still open",
        "mode list: the menu's time ran out", "DONE 0 menu shut",
        "HOLD on", "FLIPPERS off", "mode list: closed, nothing picked (the ball ended)", "HOLD off", "FLIPPERS on", "shut"], got.stdout


def _cs(name):
    return open(os.path.join(UNITY, name), encoding="utf-8-sig").read().replace("\r\n", "\n")


def _body(src, head):
    at = src.index(head)
    return src[at:src.index("\n    }\n", at)]


def test_a_carried_mode_has_nothing_of_the_games_until_the_next_ball():
    src = _cs("PadModes.cs")
    assert "HandBack(m)" in _body(src, "    void Carry(CMode m) {") and src.count("HandBack(m);") == 2      # and at its end
    assert "x.Running && !x.Carried" in src and "if (m.Carried) continue;" in src
    assert "m.Running && !m.Carried && asks(m)" in _cs("PadMix.cs")
    on = _body(src, "    void CarryOn() {")
    assert "up != m.RunPlayer" in on and "Files.Music(this, m, true)" in on


def test_the_list_works_with_no_mode_made_of_blocks():
    src = _cs("PadModes.cs")
    assert "if (!HasBlocks) return false;" not in src
    assert re.search(r"if \(HasBlocks\) Blocks\.Tick\(\); else Blocks\.MenuTick\(", src)
