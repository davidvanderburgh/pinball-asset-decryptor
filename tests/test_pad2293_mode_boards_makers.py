"""PAD-2293: mode boards on the makers other than Stern: each one's own runtime code posts a game's runs, and the board
server (pinball_decryptor/mode_board_server.py) takes them or says why not."""
import http.server
import json
import os
import shutil
import subprocess
import sys
import threading

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pinball_decryptor import mode_board_server as S                    # noqa: E402
from pinball_decryptor.plugins import mode_boards as MB                 # noqa: E402

needs_gcc = pytest.mark.skipif(not (sys.platform.startswith("linux") and shutil.which("gcc")),
                               reason="the harness builds with gcc on Linux")
MODE = MB.mode("rush", "KAIJU RUSH", "a" * 16)


class Server:
    """A real board server on a free port, with the machine's scorefeed.cfg lines for it."""

    def __init__(self, tmp_path, mode=MODE):
        self.mode, self.posts = mode, []
        path = str(tmp_path / "board.json")
        board = MB.new_board(mode, "http://10.0.0.5:8091/")
        self.invites = [MB.invite(board, n) for n in ("Shop", "Basement")]
        MB.save_board(path, board)
        self.boards = S.Boards([path])
        take = self.boards.take

        def seen(body, sign):
            r = take(body, sign)
            self.posts.append((r[0], json.loads(body)))
            return r
        self.boards.take = seen
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), S.make_handler(self.boards))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d/" % self.srv.server_port

    def line(self, k=0, **over):
        i = self.invites[k]
        v = dict(id=i["id"], key=i["key"], rules=self.mode["rules"], machine=i["machine"], name=self.mode["name"])
        v.update(over)
        return "board %s|%s|%s|%s|%s|%s\n" % (self.url, v["id"], v["key"], v["rules"], v["machine"], v["name"])

    def rows(self):
        return [(e["machine"], e["player"], e["points"], e["won"], e["seconds"])
                for e in self.boards.public(self.invites[0]["id"])["entries"]]

    def close(self):
        self.srv.shutdown()


@pytest.fixture
def server(tmp_path):
    s = Server(tmp_path)
    yield s
    s.close()


@pytest.fixture
def server2(tmp_path):
    """Another group's board of the same mode."""
    (tmp_path / "two").mkdir()
    s = Server(tmp_path / "two")
    yield s
    s.close()


# ---- Jersey Jack and Pinball Brothers: jjp_feed.c around a fake game ---------------------------------------------------
@pytest.fixture(scope="module")
def built(tmp_path_factory):
    d, out = tmp_path_factory.mktemp("h"), {}
    for k in ("jjp", "pb"):
        out[k] = str(d / k)
        subprocess.run(["gcc", "-O1", "-Wall", "-Wextra", "-Wno-unused-function", "-Werror", "-o", out[k],
                        os.path.join(ROOT, "tests", "%s_feed_harness.c" % k), "-lpthread"], check=True)
    return out


SCRIPT = {
    "jjp": "start\nball 1\nresult 1 3000 0 12000 %(n)s\nresult 1 5000 1 21500 %(n)s\nplayers 2\nball 2\n"
           "result 2 4000 0 9000 %(n)s\nresult 2 99999 0 9000 Another mode\nscore 1 8000\nscore 2 6000\nattract\n",
    "pb": "tick 1 0 0 1 1 1\nsleep 600\ntick 1 0 0 1 1 1\nresult 1 3000 0 12000 %(n)s\nresult 1 5000 1 21500 %(n)s\n"
          "score 1 8000\ntick 1 0 1 1 1 0\ntick 1 0 0 2 1 1\nsleep 600\ntick 1 0 0 2 1 1\nresult 2 4000 0 9000 %(n)s\n"
          "score 2 6000\ntick 1 0 1 2 1 0\ntick 0 0 1 2 1 0\n",
}


def _play(built, maker, tmp_path, cfg, script=None, name="KAIJU RUSH"):
    d = tmp_path / "modes"
    d.mkdir(exist_ok=True)
    (d / "scorefeed.cfg").write_text(cfg)
    (tmp_path / "s.txt").write_text((script or SCRIPT[maker]) % {"n": name})
    p = subprocess.run([built[maker], str(d), str(tmp_path / "s.txt")], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return p.stderr


@needs_gcc
@pytest.mark.parametrize("maker", ["jjp", "pb"])
def test_two_machines_post_to_one_board_with_the_feed_off(built, server, tmp_path, maker):
    log = _play(built, maker, tmp_path, "off\ntitle T 1.0\nport t 1.0\n" + server.line(0))
    assert "mode boards: armed (no score feed)" in log and "score feed: game 1 posted" not in log
    assert server.rows() == [("Shop", 1, 5000, True, 21)]
    [(status, post)] = server.posts
    assert status == 200 and len(post["scores"]) == 2 and post["game"] == "T 1.0" and post["port"] == "t 1.0"
    assert [r["player"] for r in post["results"]] == [1, 2]
    _play(built, maker, tmp_path, "off\n" + server.line(1), SCRIPT[maker].replace("5000", "7000"))
    assert server.rows() == [("Basement", 1, 7000, True, 21), ("Shop", 1, 5000, True, 21)]
    for i in server.invites:
        assert i["key"] not in log


@needs_gcc
@pytest.mark.parametrize("maker", ["jjp", "pb"])
@pytest.mark.parametrize("over, status, why", [({"key": "0" * 64}, 403, "does not know this machine or its key"),
                                               ({"rules": "b" * 16}, 409, "other rules")])
def test_a_wrong_key_or_an_edited_copy_is_refused_once(built, server, tmp_path, maker, over, status, why):
    log = _play(built, maker, tmp_path, server.line(0, **over))
    assert [p[0] for p in server.posts] == [status] and why in log and "DROPPED" in log and server.rows() == []


@needs_gcc
@pytest.mark.parametrize("maker", ["jjp", "pb"])
def test_a_mode_on_two_boards_posts_to_both(built, server, server2, tmp_path, maker):
    log = _play(built, maker, tmp_path, "off\n" + server.line(0) + server2.line(1))
    assert server.rows() == [("Shop", 1, 5000, True, 21)] and server2.rows() == [("Basement", 1, 5000, True, 21)]
    assert len(server.posts) == len(server2.posts) == 1 and log.count(": 5000, 21 s, won") == 1


@needs_gcc
def test_what_does_not_count(built, server, tmp_path):
    log = _play(built, "jjp", tmp_path, server.line(0), "start\nball 1\nnocount 1 5000 1 9000 %(n)s\nattract\n"
                "type cooperation\nstart\nball 1\nresult 1 5000 1 9000 %(n)s\nattract\n"
                "type practice\nstart\nball 1\nresult 1 5000 1 9000 %(n)s\nattract\n")
    assert server.posts == [] and "does not count - the player has a handicap" in log
    assert "was a cooperation game" in log


@needs_gcc
def test_a_name_longer_than_the_runtime_keeps(built, tmp_path):
    name = "The Very Long Name Of A Challenge Mode That Goes On"
    s = Server(tmp_path, MB.mode("long", name, "c" * 16))
    try:
        _play(built, "jjp", tmp_path, s.line(0), name=name[:47])
    finally:
        s.close()
    assert len(name) > 47 and s.rows() == [("Shop", 1, 5000, True, 21)]


@needs_gcc
def test_the_feed_posts_beside_a_board(built, server, tmp_path):
    got = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            got.append((self.headers.get("X-PAD-Sign"), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        _play(built, "jjp", tmp_path, "feed http://127.0.0.1:%d/s\n" % srv.server_port + server.line(0))
    finally:
        srv.shutdown()
    [(sign, rep)] = got
    assert sign is None and rep["source"] == "PAD score feed" and rep["scores"] == [8000, 6000]
    assert server.rows() == [("Shop", 1, 5000, True, 21)]


def _src(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


def test_the_runtimes_note_each_run_and_rebuild_with_the_header():
    from pinball_decryptor.plugins.jjp import custom_modes as JC
    jm, pb = _src("tools", "jjp_emu", "jjpmodes.c"), _src("tools", "padvm", "pbmodes.h")
    assert "feed_board_result(m->name, sizeof m->name, m->run_player, m->total, won" in jm and "m->run_player = player_now()" in jm
    assert "feed_board_result(m->name, sizeof m->name, m->run_up, m->total, won" in pb and "m->run_up = up" in pb
    assert '"mode_board.h"' in _src("pinball_decryptor", "plugins", "jjp", "custom_modes.py") and JC
    sys.path.insert(0, os.path.join(ROOT, "tools", "padvm"))
    try:
        import build
        assert "mode_board.h" in [os.path.basename(p) for p in build.sources("pbio")]
    finally:
        sys.path.remove(os.path.join(ROOT, "tools", "padvm"))
