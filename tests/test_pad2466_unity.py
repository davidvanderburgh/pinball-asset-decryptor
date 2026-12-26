"""PAD-2466: the champions' photos on Spooky's Unity games. PadModes.cs's Feed and PhotoApp (what is asked of the app, and
which rows of the game's own table are new high scores) compiled with Mono and run against a server that answers as the app."""
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.parse

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_pad2467_names_unity import CS, STAND_IN  # noqa: E402

A, B, C = "a" * 12, "b" * 12, "0123456789ab"
UNITY = os.path.dirname(CS)

PROGRAM = r"""
public static class Program {
  static List<KeyValuePair<string, long>> Rows(string s) {
    return s.Split(';').Where(x => x.Length > 0).Select(x => { int i = x.LastIndexOf('=');
      return new KeyValuePair<string, long>(x.Substring(0, i) == "null" ? null : x.Substring(0, i), long.Parse(x.Substring(i + 1))); }).ToList(); }
  public static void Main(string[] a) {
    if (a[0] == "read") {
      string rev; var ids = PhotoApp.Read(File.ReadAllBytes(a[1]), out rev);
      Console.WriteLine(ids == null ? "none" : rev + "|" + string.Join("|", ids));
      return;
    }
    if (a[0] == "fresh") {      // before now finals house typed done
      foreach (var r in PhotoApp.Fresh(Rows(a[1]), Rows(a[2]), a[3].Split(',').Select(long.Parse).ToList(), a[4].Split(','),
                                       a[5].Split(','), a[6].Split(',').Where(x => x.Length > 0).Select(int.Parse).ToList()))
        Console.WriteLine(r.Key + "|" + r.Value.Key + "|" + r.Value.Value);
      return;
    }
    // run <cfg dir> table|ask <ms> say|quiet: between games for that long, the first photo there is wanted
    Feed.Make(a[1]);
    var app = new PhotoApp(Feed.On.Host, Feed.On.TcpPort, Feed.On.PostPath, Feed.On.Title, a[2] == "table", "1280x720");
    if (a[4] == "say") app.Say(3, 2, "J\"D", 1234567890123);
    System.Threading.Thread.Sleep(400);
    Console.WriteLine("BETWEEN");
    app.Between(true);
    string had = null;
    for (int t = 0; t < int.Parse(a[3]); t += 10) {
      string just; var ids = app.Ids(out just);
      if (just != null) { Console.WriteLine("JUST " + just); had = null; }
      if (had != null && !ids.Contains(had)) { Console.WriteLine("LEFT " + had); had = null; }
      string id = just ?? ids.FirstOrDefault(i => !app.Bad(i));
      if (had == null && id != null) { var g = app.Want(id); if (g != null) { had = id; Console.WriteLine("GOT " + g.Id + " " + g.Data.Length); } }
      System.Threading.Thread.Sleep(10);
    }
  }
}
"""


class _App:
    """The app: *lists* are the answers to GET /champions, one after the other, then the last one again."""
    def __init__(self, lists, picture=(200, b"x" * 300000), post=200):
        app = self
        self.lists, self.gets, self.posts = list(lists), [], []

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                app.gets.append(self.path)
                if self.path.startswith("/champions?"):
                    got = app.lists.pop(0) if len(app.lists) > 1 else app.lists[0]
                    self.answer(*got)
                else:
                    self.answer(*picture)

            def do_POST(self):
                app.posts.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])).decode())))
                self.answer(post, b"")

            def answer(self, code, data):
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


def _list(rev, *ids):
    return 200, ("PADPHOTOS1 %s %d\n" % (rev, len(ids)) + "".join(i + "\n" for i in ids)).encode()


@pytest.fixture(scope="module")
def exe(tmp_path_factory):
    if not shutil.which("mcs") or not shutil.which("mono"):
        pytest.skip("needs Mono's compiler (mcs) and mono")
    src = open(CS, encoding="utf-8-sig").read().replace("\r\n", "\n")
    feed = src[src.index("public class Feed {"):src.index("// ------------------------------------------------------------------ mode boards")]
    app = src[src.index("public class PhotoApp {"):src.index("// The photo on the screen, and the game's own table")]
    app = re.sub(r"ListMs = \d+", "ListMs = 300", app)          # asked 50 times as often
    app = re.sub(r"RetryMs = \d+", "RetryMs = 100", app)
    stand_in = STAND_IN[:STAND_IN.index("public static class Program {")]
    d = tmp_path_factory.mktemp("cs")
    (d / "t.cs").write_text(stand_in + PROGRAM + feed + app, encoding="utf-8")
    got = subprocess.run(["mcs", "-nologo", "-out:" + str(d / "t.exe"), str(d / "t.cs")], capture_output=True, text=True)
    assert got.returncode == 0, got.stdout + got.stderr
    return str(d / "t.exe")


def _run(exe, *args):
    got = subprocess.run(["mono", exe, *args], capture_output=True, encoding="utf-8", timeout=60,
                         env=dict(os.environ, LC_ALL="C.UTF-8"))
    assert got.returncode == 0, got.stdout + got.stderr
    return got.stdout.splitlines()


def _play(exe, d, port, table="table", ms=1500, say="quiet", title="Bob & Tom's 100% Game é"):
    (d / "scorefeed.cfg").write_text("feed http://127.0.0.1:%d/scores\ntitle %s\n" % (port, title), encoding="utf-8")
    return _run(exe, "run", str(d), table, str(ms), say)


@pytest.mark.parametrize("text, want", [
    ("PADPHOTOS1 7f 2\n" + A + "\n" + B + "\n", "7f|" + A + "|" + B),
    ("PADPHOTOS1 0 0\n", "0|"),
    ("PADPHOTOS1 7f 2\n" + A + "\n", "none"),                    # half a list
    ("PADPHOTOS2 7f 1\n" + A + "\n", "none"),
    ("PADPHOTOS1 7f 1\n../../../etc\n", "none"),
    ("PADPHOTOS1 7f -1\n", "none"),
    ("<html>hello</html>", "none"),
    ("", "none"),
])
def test_only_a_whole_list_is_read(exe, tmp_path, text, want):
    (tmp_path / "l").write_bytes(text.encode())
    assert _run(exe, "read", str(tmp_path / "l")) == [want]


def _fresh(exe, before, now, finals, typed="", done="", house="EKS,ADAM,ED,SD,SCOOBY"):
    return _run(exe, "fresh", before, now, finals, house, typed, done)


def test_a_new_row_goes_to_the_player_with_its_score(exe):
    old = "EKS=9000;JON=800;RUS=700"
    assert _fresh(exe, old, "EKS=9000;AMY=5000;JON=800", "10,5000") == ["2|AMY|5000"]
    assert _fresh(exe, old, "AMY=9500;EKS=9000;BOB=5000", "5000,9500") == ["2|AMY|9500", "1|BOB|5000"]
    assert _fresh(exe, old, "EKS=9000;AMY=5000;JON=800", "10,5000", done="2") == []     # told once
    assert _fresh(exe, old, "EKS=9000;AMY=5000;JON=800", "10,20") == []                 # nobody's score here
    assert _fresh(exe, old, old, "9000,800") == []                                      # already there before
    assert _fresh(exe, "AMY=5000", "AMY=5000;AMY=5000", "5000") == ["1|AMY|5000"]       # the same again
    assert _fresh(exe, old, "AMY=5000;BOB=5000", "5000,5000") == ["1|AMY|5000", "2|BOB|5000"]


def test_a_name_not_entered_is_not_told(exe):
    assert _fresh(exe, "", "null=5000", "5000") == []            # Halloween, Ultraman: still being entered, or given up
    assert _fresh(exe, "", "=5000", "5000") == []                # Beetlejuice
    assert _fresh(exe, "", "SCOOBY=5000", "5000") == []          # Scooby-Doo: the character until it is entered
    assert _fresh(exe, "", "EKS=5000", "5000", typed="A") == []  # the game's own, for none
    assert _fresh(exe, "", "AMY   =5000", "5000") == ["1|AMY|5000"]      # Texas Chainsaw and Evil Dead pad it


def test_a_house_name_somebody_did_put_in_is_told(exe):
    assert _fresh(exe, "", "ADAM=5000", "5000", typed="A,AD,ADA,ADAM") == ["1|ADAM|5000"]
    assert _fresh(exe, "", "ED=5000", "5000", typed="E,ED") == ["1|ED|5000"]
    assert _fresh(exe, "", "ADAM=5000", "5000", typed="A,ADAM") == []    # only the letter the entry starts at


def test_the_list_is_asked_for_and_the_picture_fetched(exe, tmp_path):
    app = _App([_list("1", A)])
    out = _play(exe, tmp_path, app.port)
    asked = urllib.parse.urlsplit(app.gets[0])
    assert asked.path == "/champions"
    assert urllib.parse.parse_qs(asked.query, strict_parsing=True) == {"game": ["Bob & Tom's 100% Game é"], "scores": ["table"]}
    assert app.gets.count("/champions/%s/1280x720.jpg" % A) == 1
    assert "GOT %s 300000" % A in out
    assert [x for x in out if x.startswith("LOG photos:")] == ["LOG photos: the app has 1 for this game; new high scores are told to it"]


def test_a_new_photo_and_a_removed_one(exe, tmp_path):
    app = _App([_list("1", A), _list("1", A), _list("2", C, A), _list("2", C, A), _list("3", A)])
    out = _play(exe, tmp_path, app.port, ms=2500)
    got = [x for x in out if x.startswith(("GOT", "JUST", "LEFT"))]
    assert got == ["GOT %s 300000" % A, "JUST " + C, "GOT %s 300000" % C, "LEFT " + C, "GOT %s 300000" % A]
    assert "LOG photos: a new one, " + C in out


def test_a_high_score_is_told_only_to_an_app_that_answers(exe, tmp_path):
    app = _App([(404, b""), (404, b""), _list("1")])
    out = _play(exe, tmp_path, app.port, say="say")
    assert app.posts == [("/scores", {"source": "PAD score feed", "v": 1, "event": "high_score", "game": "Bob & Tom's 100% Game é",
                                      "game_number": 3, "player": 2, "initials": 'J"D', "score": 1234567890123})]
    assert "LOG photos: player 2's high score, J\"D, is told to the app" in out
    assert len(app.gets) >= 3                                    # only after the third answer, a list


@pytest.mark.parametrize("answer", [(404, b""), (200, b"<html>"), None])
def test_no_app_sends_nothing_and_says_nothing(exe, tmp_path, answer):
    app = _App([answer or (404, b"")])
    if answer is None:                                           # nothing listens there
        app.srv.shutdown()
        app.srv.server_close()
    out = _play(exe, tmp_path, app.port, say="say")
    assert app.posts == [] and not [x for x in out if x.startswith(("GOT", "LOG photos"))]


def test_an_app_that_goes_away_takes_the_photos_with_it_and_is_named_once(exe, tmp_path):
    app = _App([_list("1", A), (404, b"")])
    out = _play(exe, tmp_path, app.port, ms=2000)
    assert [x for x in out if x.startswith("LEFT")] == ["LEFT " + A]
    assert out.count("LOG photos: none now - the app's phone page is off") == 1


def test_a_picture_that_never_comes_is_given_up_once(exe, tmp_path):
    app = _App([_list("1", A)], picture=(500, b""))
    out = _play(exe, tmp_path, app.port)
    assert app.gets.count("/champions/%s/1280x720.jpg" % A) == 3
    assert len([x for x in out if "could not be fetched" in x]) == 1


def test_ask_where_the_table_is_not_read(exe, tmp_path):
    app = _App([_list("1")])
    out = _play(exe, tmp_path, app.port, table="ask")
    assert app.gets[0].endswith("&scores=ask")
    assert "LOG photos: the app has 0 for this game; the phone asks for the initials" in out


def test_every_title_reads_its_own_table():
    for f in ("glue_pc", "glue_bj", "glue_scooby", "glue_ed"):
        src = open(os.path.join(UNITY, f + ".cs"), encoding="utf-8-sig").read()
        for word in ("bool HighScores(", "FinalScores()", "bool AttractUp()", "bool EntryUp()", "string Typed()", "HouseNames ="):
            assert word in src, (f, word)
