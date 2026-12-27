"""PAD-2496: the co-op awards and characters of Spooky's Unity games: PadCards.cs and the list on Mono, and the places
PadModes.cs calls them. The rigs' proof is scripts/proof_pad2496.sh."""
import os
import re
import shutil
import subprocess

import pytest

UNITY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spooky_emu", "modes", "unity")

PROGRAM = r"""
using System;
using System.Collections.Generic;
using System.Linq;
using PadModes;
public static class CardsProgram {
  static void Say(string s) { Console.WriteLine(s); }
  static void Load(string words, bool coop) {
    var d = words.Split('\n').Select(l => l.Split(new[] { '=' }, 2)).ToDictionary(x => x[0].Trim(), x => x[1].Trim());
    Cards.Load(k => { string v; return d.TryGetValue(k, out v) ? v : ""; }, coop, Say);
  }
  public static void Main() {
    Load("awards = points, longest_ball: Iron  thumbs\ncharacters = on\ncharacter1 = Ash | more_time | Boomstick\ncharacter2 = Linda | ball_save", true);
    Say(string.Join("|", Cards.Choices().Select(i => Cards.Head(1, i)).ToArray()));
    Cards.Take(0, 1);
    Say(string.Join(",", Cards.Choices().Select(i => Cards.Chars[i].Name).ToArray()) + " " + Cards.Ability(0) + " " + Cards.Ability(1));
    Cards.Count("longest_ball", 0, 40); Cards.Count("longest_ball", 0, 12);
    Cards.GameOver(new long[] { 5000, 5000, 100, 0 }, 3, Say);
    foreach (var c in Cards.Queue) Say(c.Title + "/" + c.Who + "/" + c.Foot);
    Cards.GameOver(new long[] { 5000, 5000, 0, 0 }, 2, Say); Say(Cards.Queue[0].Who);
    Cards.GameOver(new long[] { 5000, 0, 0, 0 }, 1, Say); Say("one player " + Cards.Queue.Count);
    Say(Cards.Scale(30, "more_time", false) + " " + Cards.Scale(5, "fewer_shots", true) + " " + Cards.Scale(1, "fewer_shots", true) + " " + Cards.Scale(0, "more_time", false));
    Cards.NewGame(); Say("new " + Cards.Ability(0) + " " + Cards.Queue.Count);
    Load("awards = on\ncharacters = on", false); Say("off " + Cards.Awards.Count + " " + Cards.Chars.Count);
    Load("awards = best hair", true);
    var g = new StandIn(); g.P = new BPlayer(g, new List<IBMode>()); g.BallLive = true; SMode.Now = 5;
    g.P.ListOpen(null, "", new List<string> { "ASH", "LINDA" }, 1, new[] { "left", "right", "go" }, 20, false, at => Say("took " + at), new List<string> { "H1", "H2" });
    Say(g.P.MenuView().Title); g.P.MenuDown("right"); Say(g.P.MenuView().Title); g.P.MenuDown("go");
  }
}
"""


def test_the_rules_and_the_list(tmp_path):
    if not shutil.which("mcs") or not shutil.which("mono"):
        pytest.skip("needs Mono's compiler (mcs) and mono")
    (tmp_path / "c.cs").write_text(PROGRAM, encoding="utf-8")
    got = subprocess.run(["mcs", "-nologo", "-main:CardsProgram", "-out:" + str(tmp_path / "c.exe"), str(tmp_path / "c.cs")] +
                         [os.path.join(UNITY, n) for n in ("PadBlocks.cs", "PadCode.cs", "PadCards.cs", "BlocksStandIn.cs")],
                         capture_output=True, text=True)
    assert got.returncode == 0, got.stdout + got.stderr
    got = subprocess.run(["mono", str(tmp_path / "c.exe")], capture_output=True, text=True, timeout=60)
    assert got.stdout.splitlines() == [
        "co-op: 2 award(s), 2 character(s)",
        "PLAYER 2: BOOMSTICK|PLAYER 2: CHOOSE",
        "ASH ball_save none",
        "co-op: award MOST POINTS: PLAYERS 1+2 with 5000", "co-op: award IRON THUMBS: PLAYER 1 with 40 as LINDA",
        "MOST POINTS/PLAYERS 1+2/5,000", "IRON THUMBS/PLAYER 1/40  LINDA",
        "co-op: award MOST POINTS: ALL PLAYERS with 5000", "co-op: award IRON THUMBS: PLAYER 1 with 40 as LINDA", "ALL PLAYERS",
        "one player 0", "38 4 1 0", "new none 0",
        "co-op: 4 award(s), 4 character(s) - the co-op row is off, so none show", "off 0 0",
        "title.cfg awards = best hair: not a list of awards; none",
        "H1", "H2", "took 1"], got.stdout + got.stderr


def _cs(name):
    return open(os.path.join(UNITY, name), encoding="utf-8-sig").read().replace("\r\n", "\n")


def _body(src, head):
    at = src.index(head)
    return src[at:src.index("\n    }\n", at)]


def test_a_mode_keeps_no_part_of_an_ability_and_double_points_is_ours_only():
    src = _cs("PadModes.cs")
    lv = _body(src, "    void ApplyLevels(CMode m) {")
    assert lv.index("m.BallSave = m.BallSave0") < lv.index('"mode_save"') and "BallSave0 =" not in lv
    assert "Cards.Times" in _body(src, "    public long Score(long points) {") and src.count("Cards.Times") == 1


def test_the_games_own_save_changes_once_a_ball_on_every_game():
    src = _cs("PadModes.cs")
    own = _body(src, "    void OwnSave(float now) {")
    assert own.index("saveDone = true;") < own.index("Glue.BallSaveSet(to)")
    assert "saveDone = false" in _body(src, "    public void OnBallStart() {").replace("validSeen = saveDone", "saveDone")
    for f, n in (("glue_bj.cs", 1), ("glue_ed.cs", 1), ("glue_scooby.cs", 1), ("glue_pc.cs", 2)):      # Chainsaw's and the others'
        assert len(re.findall(r"public static double BallSaveLeft\(\)", _cs(f))) == n, f
        assert len(re.findall(r"public static void BallSaveSet\(double secs\)", _cs(f))) == n, f
