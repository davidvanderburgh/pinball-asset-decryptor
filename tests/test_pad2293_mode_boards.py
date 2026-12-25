"""PAD-2293: mode boards - one score board per shared custom mode, for machines whose owners invited each other.
docs/plans/mode_boards.md has the design. Here: the server and what it refuses, the rules fingerprint, the board and
invite files, every maker's scorefeed.cfg, and that a machine's key stays out of what is shared."""
import dataclasses
import hashlib
import hmac
import http.client
import json
import os
import shutil
import subprocess
import sys
import threading
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pinball_decryptor import mode_board_server as S                    # noqa: E402
from pinball_decryptor.plugins import mode_boards as MB                 # noqa: E402

URL = "http://192.168.1.60:8091/"
ROW = MB.mode("rush", "KAIJU RUSH", "a" * 16)


@pytest.fixture
def board(tmp_path):
    b = MB.new_board(ROW, URL)
    inv = {n: MB.invite(b, n) for n in ("Shop Godzilla", "Dave's basement")}
    path = str(tmp_path / "board.json")
    MB.save_board(path, b)
    return path, inv


def post(inv, points=5000, scores=None, run="0123456789abcdef", **over):
    r = {"source": S.SOURCE, "v": 1, "board": inv["id"], "machine": inv["machine"], "rules": inv["rules"][0],
         "mode": inv["mode"], "game": "Godzilla LE 1.16", "port": "godzilla_le 1.16", "game_number": 1,
         "game_type": "standard", "time": 0, "run": run, "scores": scores or [points + 1000],
         "results": [{"player": 1, "points": points, "won": True, "seconds": 41}]}
    r.update(over)
    return json.dumps(r).encode()


def send(boards, inv, **kw):
    body = post(inv, **kw)
    return boards.take(body, S.sign(inv["key"], body))


# ---- the server ------------------------------------------------------------------------------------------------------
def test_two_machines_post_to_one_board(board, tmp_path):
    path, inv = board
    a, b = inv.values()
    state = str(tmp_path / "s.json")
    boards = S.Boards([path], state)
    assert send(boards, a, points=5000)[0] == 200
    status, words, news = send(boards, b, points=9000)
    assert status == 200 and "number 1" in words and "Dave's basement leads" in news
    assert send(boards, a, points=100, run="another-game")[0] == 202            # not its best
    rows = boards.public(a["id"])["entries"]
    assert [(r["machine"], r["points"]) for r in rows] == [("Dave's basement", 9000), ("Shop Godzilla", 5000)]
    again = S.Boards([path], state)                                             # kept over a restart
    assert again.public(a["id"])["entries"] == rows


def test_the_best_player_of_a_game_is_the_one_listed(board):
    path, inv = board
    a = inv["Shop Godzilla"]
    boards = S.Boards([path])
    send(boards, a, scores=[900, 8000], results=[{"player": 1, "points": 800, "won": False, "seconds": 3},
                                                 {"player": 2, "points": 7000, "won": True, "seconds": 9}])
    e = boards.public(a["id"])["entries"][0]
    assert (e["player"], e["points"], e["won"], e["seconds"]) == (2, 7000, True, 9)


@pytest.mark.parametrize("over,status", [
    (dict(rules="b" * 16), 409), (dict(v=2), 400), (dict(run="x"), 400), (dict(run=None), 400),
    (dict(game_type="cooperation"), 422), (dict(game_type="team"), 422), (dict(points=S.POINTS_MAX + 1), 422),
    (dict(points=-1), 422), (dict(points=5000, scores=[4999]), 422), (dict(results=[]), 400),
    (dict(results=[{"player": 2, "points": 1}]), 400), (dict(results=[{"player": 1, "points": True}]), 422),
    (dict(results="x"), 400), (dict(scores=["1"]), 400), (dict(board="f" * 16), 403), (dict(machine="Nobody"), 403),
    (dict(board=["x"]), 403), (dict(source="PAD score feed"), 400)])
def test_what_is_refused(board, over, status):
    path, inv = board
    boards = S.Boards([path])
    assert send(boards, inv["Shop Godzilla"], **over)[0] == status
    assert boards.public()[0]["entries"] == []


def test_a_forged_changed_or_replayed_post_is_refused(board):
    path, inv = board
    a, b = inv.values()
    boards = S.Boards([path])
    body = post(a)
    good = S.sign(a["key"], body)
    for sig in ("", None, "0" * 64, "\u00e9", S.sign(b["key"], body)):          # another member cannot post as them
        assert boards.take(body, sig)[:2] == (403, S.NOT_KNOWN)
    assert boards.take(body.replace(b"5000", b"5999"), good)[0] == 403
    assert boards.take(body, good)[0] == 200
    assert boards.take(body, good)[0] == 202                                    # heard twice: once
    for bad in (b"", b"[" * 4000, b"\xff\xfe", b"[]", b"x" * (S.BODY_MAX + 1)):
        assert boards.take(bad, good)[0] == 400


def test_max_points_and_an_entry_its_owner_clears(board):
    path, inv = board
    a = inv["Shop Godzilla"]
    b = MB.load_board(path)
    b["max_points"] = 6000
    MB.save_board(path, b)
    boards = S.Boards([path])
    assert send(boards, a, points=6001)[0] == 422 and send(boards, a, points=6000, run="g" * 8)[0] == 200
    time.sleep(.02)
    assert S.main(["--board", path, "--remove", "shop godzilla"]) == 0
    assert boards.public(a["id"])["entries"] == []                              # the running server saw it
    assert send(boards, a, points=6000, run="g" * 8)[0] == 202                  # a recorded post does not bring it back
    assert boards.public(a["id"])["entries"] == []
    assert send(boards, a, points=10, run="h" * 8)[0] == 200


def test_a_machine_invited_or_removed_while_it_runs(board):
    path, inv = board
    a = inv["Shop Godzilla"]
    boards = S.Boards([path])
    send(boards, a)
    b = MB.load_board(path)
    c = MB.invite(b, "Third")
    MB.uninvite(b, "Shop Godzilla")
    MB.save_board(path, b)
    assert send(boards, c, points=1)[0] == 200
    assert send(boards, a, run="r" * 10)[0] == 403
    assert [e["machine"] for e in boards.public(a["id"])["entries"]] == ["Third"]
    with open(path, "w") as f:
        f.write("{ half")
    assert send(boards, c, points=2, run="r" * 10)[0] == 200                    # a broken file: the board as it was


def test_the_page_over_http_shows_no_key_and_escapes_names(tmp_path, capsys):
    b = MB.new_board(MB.mode("x", "A <b>bold</b> mode", "c" * 16), URL)
    inv = MB.invite(b, "<script>x</script>")
    path = str(tmp_path / "b.json")
    MB.save_board(path, b)
    state = str(tmp_path / "s.json")
    httpd, boards = S.serve([path], 0, state, host="127.0.0.1")
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        def ask(method, where, body=None, **h):
            c = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=10)
            c.request(method, where, body, h)
            r = c.getresponse()
            return r.status, r.read().decode()
        body = post(inv)
        assert ask("POST", "/", body, **{"X-PAD-Sign": S.sign(inv["key"], body)})[0] == 200
        assert ask("POST", "/", body)[0] == 403
        assert ask("POST", "/", b"x" * 5000)[0] == 400
        status, text = ask("GET", "/")
        js = ask("GET", "/board/%s.json" % inv["id"])[1]
        assert status == 200 and "5,000" in text and "<script>" not in text and "<b>" not in text
        assert ask("GET", "/board/ffffffffffffffff.json")[0] == 404 and ask("GET", "/../b.json")[0] == 404
        said = "".join(capsys.readouterr())
        for shown in (text, js, said, open(state).read()):
            assert inv["key"] not in shown
        for i in range(S.RATE_MAX):
            last = ask("POST", "/", b"{}")[0]
        assert last == 429
    finally:
        httpd.shutdown()
        httpd.server_close()


# ---- the fingerprint -------------------------------------------------------------------------------------------------
def test_every_stern_form_field_is_looks_or_rules():
    from pinball_decryptor.plugins.stern import mode_project as MP
    names = {f.name for f in dataclasses.fields(MP.ModeSpec)}
    assert not MB.FORM_LOOKS & MB.FORM_RULES
    assert names - MB.FORM_LOOKS - MB.FORM_RULES == set(), "say in mode_boards whether these change how a mode plays"
    assert (MB.FORM_LOOKS | MB.FORM_RULES) - names == set()


def test_key_and_op_lists_name_real_ones():
    from pinball_decryptor.plugins.stern import block_modes as BM
    from pinball_decryptor.plugins import pb, bof, spooky, jjp                      # noqa: F401
    from pinball_decryptor.plugins.jjp import custom_modes as J
    from pinball_decryptor.plugins.spooky import custom_modes as K
    keys = set()
    for m in (J.mk(), K.mk()):
        keys |= set(m.KEYS) | set(getattr(m, "TITLE_KEYS", ()))
    assert MB.KEY_LOOKS - keys - {"name", "code", "video_mode"} == set()
    assert BM is not None


def test_looks_do_not_change_it_and_rules_do():
    base = {"name": "A", "seconds": 30, "award": 1000, "music": "x.mp3", "extra": {}}
    blank = {"name": "", "seconds": 20, "award": 1000, "music": ""}
    fp = lambda **o: MB.fingerprint("stern godzilla", form=MB.form_rules(dict(base, **o), blank))  # noqa: E731
    assert fp() == fp(name="B", music="")
    assert fp() == fp(seconds=30.0) == fp(extra={"new": 0})
    assert len({fp(), fp(seconds=31), fp(award=2000), fp(extra={"new": 5})}) == 4
    assert MB.fingerprint("stern jaws", form={"a": 1}) != MB.fingerprint("stern godzilla", form={"a": 1})
    keys = {"name": "A", "start": "Left ramp", "seconds": "30", "picture": "a.png"}
    assert MB.key_rules(keys) == MB.key_rules(dict(keys, name="B", picture=""))
    assert MB.key_rules(keys) != MB.key_rules(dict(keys, seconds="40"))
    say = {"op": "callout", "text": "GO"}
    pay = {"op": "score", "points": 5}
    prog = lambda *ops: {"name": "A", "seconds": 30, "scripts": [{"hat": {"kind": "start"}, "do": list(ops)}]}  # noqa: E731
    r = MB.block_rules
    assert r(prog(pay)) == r(prog(say, pay)) == r(dict(prog(pay), screen=True, name="B"))
    assert r(prog(pay)) != r(prog(pay, pay)) and r(prog(pay)) != r(dict(prog(pay), seconds=31))
    src = '#define MODE_NAME "A"\nint x = 5;\n'
    assert MB.source_rules(src) == MB.source_rules(src.replace('"A"', '"B"').replace("\n", "\r\n"))
    assert MB.source_rules(src) != MB.source_rules(src.replace("5", "6"))


# ---- the files -------------------------------------------------------------------------------------------------------
def test_an_invite_joins_and_a_board_file_does_not(board, tmp_path):
    path, inv = board
    a = inv["Shop Godzilla"]
    p = str(tmp_path / "invite.json")
    MB.write_invite(p, a)
    e = MB.read_invite(p)
    s = MB.join(None, e)
    s = MB.join(s, e)
    assert len(s["boards"]) == 1
    with pytest.raises(MB.BoardError, match="own file"):
        MB.read_invite(path)
    with pytest.raises(S.BoardError, match="invite"):
        S.load_board(p)
    for bad in ({}, [], dict(a, key="x"), dict(a, rules=[]), dict(a, machine="a|b"), dict(a, url="https://x/")):
        with pytest.raises(MB.BoardError):
            MB.check_invite(bad)
    for i in range(3):
        s = MB.join(s, dict(e, id="%016x" % i))
    with pytest.raises(MB.BoardError, match="up to 4"):
        MB.join(s, dict(e, id="e" * 16))
    assert len(MB.leave(s, e["id"])["boards"]) == 3
    pub = json.dumps(MB.public(s, [ROW]))
    assert a["key"] not in pub and '"ok": true' in pub
    with pytest.raises(MB.BoardError, match="already"):
        MB.invite(MB.load_board(path), "shop godzilla")


def test_a_board_counts_only_the_copy_with_its_rules():
    b = MB.new_board(ROW, URL)
    s = MB.join(None, MB.check_invite(MB.invite(b, "M")))
    line, = MB.cfg_lines(s, [dict(ROW, name="MY OWN NAME")])                    # renamed: the same mode
    parts = line[6:].split("|")
    assert line.startswith("board http://") and parts[3:] == ["a" * 16, "M", "MY OWN NAME"]
    assert MB.cfg_lines(s, [dict(ROW, rules="b" * 16)]) == [] == MB.cfg_lines(s, [])
    assert "different rules" in MB.matched(s, [dict(ROW, rules="b" * 16)])[0][2]
    assert "not among your modes" in MB.matched(s, [])[0][2]
    two = MB.one_name_each([ROW, dict(ROW, rules="b" * 16)])
    assert all("Two modes" in m["why"] for m in two)


# ---- Stern -----------------------------------------------------------------------------------------------------------
@pytest.fixture
def project(tmp_path):
    from pinball_decryptor.plugins.stern import mode_project as MP
    p = str(tmp_path / "proj")
    os.makedirs(p)
    spec = MP.ModeSpec(name="KAIJU RUSH", title="godzilla_le_1_16", seconds=30, award=1000)
    os.makedirs(os.path.join(p, "modes", "rush"))
    with open(os.path.join(p, "modes", "rush", MP.MODE_FILE), "w") as f:
        json.dump(spec.to_json(), f)
    for slug, src in (("mine", '#define MODE_NAME "MINE"\nvoid f(void){pm_board_result(MODE_NAME,1,2,0,0);}\n'),
                      ("old", '#define MODE_NAME "OLD"\n')):
        os.makedirs(os.path.join(p, "modes", slug))
        with open(os.path.join(p, "modes", slug, slug + ".c"), "w") as f:
            f.write(src)
    return p


def test_stern_modes_and_the_cards_cfg(project, tmp_path):
    from types import SimpleNamespace
    from pinball_decryptor.plugins.stern import mode_boards as SB, mode_project as MP, score_feed as SF
    rows = {m["id"]: m for m in SB.modes(project)}
    assert rows["rush"]["rules"] and rows["mine"]["rules"] and "pm_board_result" in rows["old"]["why"]
    b = MB.new_board(rows["rush"], URL)
    inv = MB.invite(b, "Shop")
    SB.save(project, MB.join(SB.load(project), MB.check_invite(inv)))
    prof = MP.profile("godzilla_le_1_16")
    plan = SimpleNamespace(project=project, profile=prof, scorefeed_file="", lines=[])
    SB.into_plan(plan, None, str(tmp_path / "scratch"))
    text = open(plan.scorefeed_file).read()
    assert "\nfeed " not in text and "title Godzilla" in text and text.count("\nboard ") == 1
    assert "best run" in plan.lines[0] and inv["key"] not in "".join(plan.lines)
    feed = tmp_path / "own.cfg"                                                 # with the feed on: after its lines
    feed.write_text(SF.cfg_text("http://10.0.0.2/s", "G", None, False), encoding="utf-8")
    plan = SimpleNamespace(project=project, profile=prof, scorefeed_file=str(feed), lines=[])
    SB.into_plan(plan, None, str(tmp_path))
    assert "\nfeed http://10.0.0.2/s\n" in feed.read_text() and "\nboard " in feed.read_text()
    path = os.path.join(project, "modes", "rush", MP.MODE_FILE)                 # an edited copy is left out
    doc = json.load(open(path))
    doc["award"] = 999999
    json.dump(doc, open(path, "w"))
    plan = SimpleNamespace(project=project, profile=prof, scorefeed_file="", lines=[])
    SB.into_plan(plan, None, str(tmp_path / "s2"))
    assert not plan.scorefeed_file and "different rules" in plan.lines[0]
    SB.save(project, MB.leave(SB.load(project), b["id"]))
    from pinball_decryptor.core import staged_changes
    assert MB.STAGED_KEY not in staged_changes.load(project)


def test_an_exported_and_imported_mode_is_the_same_mode(project, tmp_path):
    from pinball_decryptor.plugins.stern import mode_boards as SB, mode_project as MP
    out = str(tmp_path / "m.zip")
    MP.export_modes(project, out, ["rush"])
    other = str(tmp_path / "other")
    os.makedirs(other)
    with open(os.path.join(other, ".extract_source.json"), "w") as f:       # the card it was extracted from
        json.dump({"input_name": "godzilla_le-1_16_0.Release.8G.sdcard.raw"}, f)
    MP.import_modes(out, other)
    rules = [next(m["rules"] for m in SB.modes(p) if m["name"] == "KAIJU RUSH") for p in (project, other)]
    assert rules[0] and rules[0] == rules[1]


def test_the_key_stays_out_of_shared_projects_and_cards(project):
    from pinball_decryptor.core import project_bundle as PB, staged_changes
    from pinball_decryptor.plugins.stern import mode_boards as SB
    inv = MB.invite(MB.new_board(ROW, URL), "Shop")
    SB.save(project, MB.join(None, MB.check_invite(inv)))
    side = staged_changes.load(project)
    assert inv["key"] in json.dumps(side)
    assert inv["key"] not in json.dumps(PB.settings_only(side, project))
    path = next(os.path.join(d, f) for d, _s, fs in os.walk(project) for f in fs
                if inv["key"] in open(os.path.join(d, f), errors="replace").read())
    assert inv["key"].encode() not in PB._sidecar_bytes(path, project, {})


# ---- the other makers ------------------------------------------------------------------------------------------------
def _makers():
    from pinball_decryptor.plugins import proc_modes as PM
    from pinball_decryptor.plugins.bof import score_feed as BF
    from pinball_decryptor.plugins.jjp import score_feed as JF
    from pinball_decryptor.plugins.pb import score_feed as PF
    from pinball_decryptor.plugins.spooky import score_feed as KF
    return {"jjp": JF, "spooky": KF, "bof": BF, "pb": PF, "ap": PM.score_feed("ap"), "dp": PM.score_feed("dp")}


@pytest.mark.parametrize("maker", ["jjp", "spooky", "bof", "pb", "ap", "dp"])
def test_every_makers_folder_carries_its_boards(maker, tmp_path, monkeypatch):
    F = _makers()[maker]._F
    cm = F._cm()
    monkeypatch.setattr(cm, "modes_root", lambda: str(tmp_path))
    label = cm.titles()[0]["label"] if hasattr(cm, "titles") else None
    label = label or next(iter(cm.port_labels()))
    folder = cm.title_dir(label)
    for fn in os.listdir(folder):
        if fn.endswith((".mode", ".json")):
            os.remove(os.path.join(folder, fn))
    cm.write_mode(label, "1_rush.mode", {"name": "KAIJU RUSH", "seconds": "30", "start": "x"})
    row, = F.boards_modes(label)
    assert row["rules"], row["why"]
    inv = MB.invite(MB.new_board(row, URL), "Shop")
    F.boards_save(label, MB.join(F.boards_load(label), MB.check_invite(inv)))
    text = open(F.cfg_path(label)).read()
    assert "\nboard %s|%s|%s|%s|Shop|KAIJU RUSH\n" % (URL, inv["id"], inv["key"], row["rules"]) in text
    assert F.read(label) == {"on": False, "url": "", "live": False} and F.wanted(label) == ""
    F.save(label, True, "http://10.0.0.2/s")
    assert "\nboard " in open(F.cfg_path(label)).read() and F.wanted(label) == "http://10.0.0.2/s"
    cm.write_mode(label, "1_rush.mode", {"name": "KAIJU RUSH", "seconds": "99", "start": "x"})
    try:
        cm.check(label)                                 # what every build runs first
    except Exception:                                   # noqa: BLE001 - this mode's start is made up
        pass
    text = open(F.cfg_path(label)).read()
    assert "\nboard " not in text and "\nfeed http://10.0.0.2/s\n" in text
    F.save(label, False, "")
    F.boards_save(label, MB.leave(F.boards_load(label), inv["id"]))
    assert not os.path.exists(F.cfg_path(label)) and not os.path.exists(F.boards_path(label))


@pytest.mark.parametrize("maker", ["ap", "dp"])
def test_american_and_dutch_online_coop_is_kept_in_their_own_folders(maker, tmp_path, monkeypatch):
    """Before PAD-2293 it was saved in Spooky's folders, and never reached their machines."""
    F = _makers()[maker]
    monkeypatch.setattr(F._F._cm(), "modes_root", lambda: str(tmp_path / maker))
    F.online_save("some-title", campaign="Ghost Hunt")
    assert os.path.isfile(str(tmp_path / maker / "some-title" / "onlinecoop.json"))


# ---- the machine's side (mode_board.h) ----
JJP_EMU = os.path.join(ROOT, "tools", "jjp_emu")
SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")


def test_every_maker_has_the_same_header():
    with open(os.path.join(SDK, "mode_board.h"), "rb") as a, open(os.path.join(JJP_EMU, "mode_board.h"), "rb") as b:
        assert a.read().replace(b"\r", b"") == b.read().replace(b"\r", b"")   # a Windows checkout may add CRs


HARNESS = r'''
#include <stdio.h>
#include <string.h>
#define FEED_HOST_MAX 96
#define FEED_PATH_MAX 160
static int str_starts(const char *s, const char *p) { return !strncmp(s, p, strlen(p)); }
%s
#define MB_FMT snprintf
#include "mode_board.h"
int main(int argc, char **argv)
{
    static char body[MB_JSON_MAX];
    long long scores[4] = { 5000000, 90000000, 0, 0 };
    char id[33], sign[65], cut[40];
    unsigned n;
    FILE *f = fopen(argv[1], "rb");
    static char line[MB_LINE_MAX];
    while (fgets(line, sizeof line, f)) {
        const char *bad = mb_line(line + 6);
        printf("line %%s\n", bad ? bad : "kept");
    }
    fclose(f);
    mb_new_game();
    printf("note %%d", mb_note("NOT ON A BOARD", 1, 5, 0, 1));
    printf(" %%d", mb_note(mb.b[0].mode, 1, 1000000, 0, 30));
    printf(" %%d", mb_note(mb.b[0].mode, 1, 900000, 1, 12));
    printf(" %%d", mb_note(mb.b[0].mode, 2, 7000000, 1, 44));
    printf(" %%d\n", mb_note(mb.b[0].mode, 5, 1, 0, 1));
    mb_game_id(id, "seed", 4);
    n = mb_json(body, sizeof body, 0, "Godzilla \"LE\"", "godzilla_le 1.16", 3, "standard", 1790000000l, id, 2, scores);
    mb_sign(0, body, n, sign);
    printf("sign %%s\nbody %%s\n", sign, body);
    printf("small %%u\n", mb_json(cut, sizeof cut, 0, "G", "p", 3, "", 0, id, 2, scores));
    printf("again %%d%%d%%d%%d%%d%%d\n", mb_again(0), mb_again(500), mb_again(429), mb_again(403), mb_again(409), mb_again(200));
    mb_new_game();
    printf("none %%u\n", mb_json(body, sizeof body, 0, "G", "p", 4, "", 0, id, 1, scores));
    return 0;
}
'''


def _lift(src, name):
    """A static function of the runtime, whole."""
    at = src.index("static int %s(" % name)
    depth, i = 0, src.index("{", at)
    while True:
        depth += {"{": 1, "}": -1}.get(src[i], 0)
        i += 1
        if not depth:
            return src[at:i]


def test_the_machines_post_is_one_the_server_takes(tmp_path):
    cc = shutil.which("gcc")
    if not cc or os.name == "nt":
        pytest.skip("needs gcc")
    with open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8") as f:
        parse = _lift(f.read(), "feed_parse_url")
    (tmp_path / "h.c").write_text(HARNESS % parse, encoding="utf-8")
    subprocess.run([cc, "-Wall", "-Werror", "-Wno-unused-function", "-fsanitize=address,undefined", "-I", SDK,
                    "-o", str(tmp_path / "h"), str(tmp_path / "h.c")], check=True)
    row = MB.mode("rush", 'KAIJU "RUSH" \u00e9', "a" * 16)
    board = MB.new_board(row, URL)
    joined = MB.join(None, MB.check_invite(MB.invite(board, "Shop LE")))
    MB.save_board(str(tmp_path / "board.json"), board)
    lines = MB.cfg_lines(joined, [row])
    assert len(lines) == 1
    wrong = [lines[0].replace("http://", "https://"), "board nonsense"]
    (tmp_path / "cfg").write_bytes("".join(ln + "\n" for ln in lines + wrong).encode("utf-8"))
    out = subprocess.run([str(tmp_path / "h"), str(tmp_path / "cfg")], check=True, capture_output=True).stdout.decode("utf-8")
    got = dict(ln.split(" ", 1) for ln in out.splitlines() if not ln.startswith("line"))
    assert [ln for ln in out.splitlines() if ln.startswith("line")] == [
        "line kept", "line its address is not http://", "line the line is not one the app writes"]
    assert got["note"] == "0 1 0 1 0" and got["small"] == "0" and got["none"] == "0" and got["again"] == "111000"
    body = got["body"].encode("utf-8")
    key = joined["boards"][0]["key"]
    assert key not in out
    assert got["sign"] == hmac.new(bytes.fromhex(key), body, hashlib.sha256).hexdigest() == S.sign(key, body)
    post = json.loads(body)
    assert post["game"] == 'Godzilla "LE"' and post["mode"] == row["name"] and post["scores"] == [5000000, 90000000]
    assert post["results"] == [{"player": 1, "points": 1000000, "won": False, "seconds": 30},
                               {"player": 2, "points": 7000000, "won": True, "seconds": 44}]
    boards = S.Boards([str(tmp_path / "board.json")], str(tmp_path / "state.json"))
    assert boards.take(body, got["sign"])[0] == 200
    assert boards.take(body, got["sign"])[0] == 202                          # the same post again counts once
    assert boards.take(body.replace(b"7000000", b"7000001"), got["sign"])[0] == 403
