"""PAD-2091: padagent, Insider Connected answered on the machine with no Stern server.

The game listens on an abstract unix socket and talks libagent protocol 6 to its agent (docs/plans/
pad2091_offline_insider.md). Here a stand-in game speaks the game's side of that link to padagent built for this PC:
the handshake, a Home Team login, a player's progression kept and handed back at the next login, a D&D save kept and
read back, the achievement list, and an earned achievement. Linux only (abstract sockets, gcc)."""
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "tools", "spike2_emu", "insider", "padagent.c")

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"),
                                reason="abstract unix sockets and gcc: Linux only")

MAGIC = 0x4D506143
ANN = "3f0c1d2e-5a6b-4c7d-8e9f-0a1b2c3d4e5f"
TITLE = "dungeons_and_dragons_le"


@pytest.fixture(scope="module")
def agent_bin(tmp_path_factory):
    out = tmp_path_factory.mktemp("bin") / "padagent"
    subprocess.run(["gcc", "-std=gnu11", "-O1", "-Wall", "-Werror", "-o", str(out), SRC], check=True)
    return str(out)


def _s(b):
    b = b.encode() if isinstance(b, str) else b
    return struct.pack("<I", len(b)) + b


class Game:
    """The game's end of the link: it listens, ACKs each data message and sends its own one at a time."""

    def __init__(self, name):
        self.lsock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.lsock.bind(b"\0" + name.encode() + b"\0")
        self.lsock.listen(1)
        self.lsock.settimeout(10)
        self.c = None
        self.tx = 1

    def accept(self):
        self.c, _ = self.lsock.accept()
        self.c.settimeout(10)
        self.tx = 1

    def _read(self, n):
        d = b""
        while len(d) < n:
            k = self.c.recv(n - len(d))
            if not k:
                raise EOFError("padagent closed the link")
            d += k
        return d

    def frame(self):
        magic, n, typ, mid = struct.unpack("<IIBB", self._read(10))
        assert magic == MAGIC
        return typ, mid, self._read(n)

    def recv(self):
        """The next data message from the agent, ACKed."""
        while True:
            typ, mid, body = self.frame()
            if typ >= 4:
                self.c.sendall(struct.pack("<IIBB", MAGIC, 0, 1, mid))
                return typ, body

    def send(self, typ, body=b""):
        self.c.sendall(struct.pack("<IIBB", MAGIC, len(body), typ, self.tx) + body)
        typ2, mid, _ = self.frame()
        assert (typ2, mid) == (1, self.tx), "the agent must ACK message %d" % self.tx
        self.tx = self.tx % 255 + 1

    def response(self):
        typ, body = self.recv()
        assert typ == 22
        req, http, kind, has, result = struct.unpack_from("<QIHBB", body)
        i = 16
        n, = struct.unpack_from("<I", body, i)
        ep = body[i + 4:i + 4 + n].decode()
        i += 4 + n
        n, = struct.unpack_from("<I", body, i)
        js = body[i + 4:i + 4 + n].decode()
        return {"req": req, "http": http, "kind": kind, "result": result, "endpoint": ep,
                "json": json.loads(js) if js else None}

    def handshake(self, network=True):
        typ, body = self.recv()
        assert typ == 4 and struct.unpack("<H", body)[0] == 6
        self.send(4, struct.pack("<H", 6))
        self.send(6, _s("device-stern") + _s("device-stern1234"))
        # network settings are taken when they come but never waited for (bit 2 is not in the "still needed" mask)
        assert self.recv() == (10, struct.pack("<II", 1, 0x08))
        if network:
            self.send(7, b"\0" * 16)
            assert self.recv() == (10, struct.pack("<II", 2, 0x08))
        title = (uuid.UUID("11111111-2222-4333-8444-555555555555").bytes
                 + b"".join(_s(x) for x in ("SN1", "CFG", "pkg", "1.11.0", TITLE, "540", "UNUSED")))
        self.send(8, title)
        assert self.recv() == (10, struct.pack("<II", 3, 0))
        self.send(12)
        typ, body = self.recv()
        assert typ == 15
        kind, status, n = struct.unpack_from("<III", body)
        assert (kind, status) == (1, 0x2F)
        return json.loads(body[12:12 + n])

    def post(self, req, endpoint, obj):
        self.send(41, struct.pack("<Q", req) + _s(endpoint) + _s(json.dumps(obj)))
        return self.response()

    def get(self, req, endpoint, **args):
        body = struct.pack("<QBB", req, 16, len(args)) + _s(endpoint)
        for k in args:
            body += struct.pack("<B", 4) + _s(k)
        body += struct.pack("<Q", 0) + b"".join(_s(v) for v in args.values())
        self.send(42, body)
        return self.response()

    def login(self, who):
        self.send(23, uuid.UUID(who).bytes)
        return self.response()


@pytest.fixture
def rig(agent_bin, tmp_path):
    cfg, store = tmp_path / "cfg", tmp_path / "store"
    (cfg / "achievements").mkdir(parents=True)
    (cfg / "padinsider.cfg").write_text("user %s ANN Ann Smith\n" % ANN)
    (cfg / "achievements" / (TITLE + ".json")).write_text(json.dumps({
        "descriptor_version": "1", "achievement_descriptors": [{"key": "PAD_DND_1", "objective": "OB_SYS_EXTRA_BALL"}]}))
    name = "pad2091-test-%d-%s" % (os.getpid(), tmp_path.name)
    game = Game(name)
    procs = []

    def start():
        p = subprocess.Popen([agent_bin, "-c", str(cfg), "-s", str(store), "-l", str(tmp_path / "agent.log"),
                              "-u", name, "-d", str(tmp_path / "cache") + "/", "-1"])
        procs.append(p)
        game.accept()
        return game

    yield start, store, tmp_path / "agent.log"
    for p in procs:
        p.kill()
        p.wait()
    game.lsock.close()


def test_handshake_names_the_home_team(rig):
    start, _store, log = rig
    status = start().handshake()
    # the game stays offline unless the model is one of the framework's codes (X8, X9, 06, 0A, 0B ...), and the
    # TITLE model is "UNUSED" on a machine Stern never registered, so it is never taken from there
    assert status["machine"]["game_model"]["number"] == "X8"
    assert status["team"] == [ANN]
    # a Pro Location (a verified public site) has Home Team switched off
    assert status["machine"]["is_at_verified_location"] is False
    assert TITLE in log.read_text()


def test_a_game_with_no_network_still_gets_comms(rig):
    # Spike 3 Pokemon with no network up sends security and title only, then waits for nothing more before comms
    start, _store, _log = rig
    assert start().handshake(network=False)["team"] == [ANN]


def test_the_model_code_can_be_set(rig):
    start, _store, _log = rig
    cfg = _log.parent / "cfg" / "padinsider.cfg"
    cfg.write_text("model 0B\n" + cfg.read_text())
    assert start().handshake()["machine"]["game_model"]["number"] == "0B"


def test_the_clock_is_answered_and_new_players_start_empty(rig):
    start, _store, _log = rig
    g = start()
    g.handshake()
    # unanswered, the game holds its whole queue for three minutes ("Outgoing Queue Stuck")
    g.send(39)
    typ, body = g.recv()
    n, = struct.unpack_from("<I", body)
    clock = json.loads(body[4:4 + n])
    assert typ == 40 and clock["server_timezone"] == "UTC" and len(clock["datetime"]) == 19
    # a player with nothing saved gets empty lists for their own id; a 404 reads to the game as "invalid user"
    r = g.get(3, "/api/v2/game/player_properties", user_uuid=ANN, game_title=TITLE)
    assert (r["kind"], r["http"], r["json"]["user_uuid"]) == (9, 200, ANN)
    assert r["json"]["player_properties"] == {"property_list": {}, "property_list_verified": {}}


def test_progress_from_the_games_events_comes_back_at_login(rig):
    start, store, _log = rig
    g = start()
    g.handshake()
    g.login(ANN)
    meta = {"session_id": 1, "game_title_code": TITLE}
    events = [{"evt": "SYS_PLAYER_GAME_START", "ball_ms": 0},
              {"evt": "PROP_DND_CLASS_WIZARD_UNLOCKED", "value": 1},
              {"evt": "PROP_DND_LIFETIME_TREASURE_CHEST", "value": 12}]
    assert g.post(4, "/ingest/v1/game/game_events",
                  {"events": events, "metadata": meta, "user_uuid": ANN, "machine_uuid": "0"})["http"] == 200
    # a later report changes one value and keeps the other; a guest's events are nobody's progress
    g.post(5, "/ingest/v1/game/game_events", {"events": [{"evt": "PROP_DND_LIFETIME_TREASURE_CHEST", "value": 15}],
                                              "metadata": meta, "user_uuid": ANN})
    g.post(6, "/ingest/v1/game/game_events", {"events": [{"evt": "PROP_DND_X", "value": 9}], "user_uuid": "0"})
    want = {"dnd_class_wizard_unlocked": 1, "dnd_lifetime_treasure_chest": 15}
    r = g.get(7, "/api/v2/game/player_properties", user_uuid=ANN, game_title=TITLE)
    assert r["json"]["player_properties"] == {"property_list": want, "property_list_verified": want}
    g.c.close()
    g = start()
    g.handshake()
    assert g.login(ANN)["json"]["user"]["persistent_player_data"]["property_list"] == want
    assert not (store / TITLE / "properties" / "0.json").exists()


def test_login_progress_saves_and_achievements_survive_a_restart(rig):
    start, store, _log = rig
    g = start()
    g.handshake()
    r = g.login(ANN)
    assert (r["kind"], r["req"], r["http"]) == (2, 0, 200)
    u = r["json"]["user"]
    assert r["json"]["authorized"] and u["profile"]["user_uuid"] == ANN
    assert u["profile"]["initials"] == "ANN" and u["first_name"] == "Ann Smith"
    assert "persistent_player_data" not in u          # nothing kept yet
    acct = u["profile"]["account_hash"]

    assert g.post(5, "/api/v3/game/session_start", {"metadata": {}})["json"]["session_id"] > 0
    props = {"property_list": {"dnd_lifetime_kill_goblins": 40}, "property_list_verified": {"dnd_lifetime_kill_goblins": 40}}
    r = g.post(6, "/api/v2/game/player_properties", {"game_title": TITLE, "user_uuid": ANN, "player_properties": props,
                                                     "property_checksum": "123456789", "property_checksum_old": "0"})
    assert (r["kind"], r["req"], r["json"]["success"], r["json"]["property_checksum"]) == (8, 6, True, 123456789)

    key = "DND-%s-GS03" % acct
    save = {"slot": 3, "party": [{"class": "wizard", "xp": 900}], "checksum": "4242"}
    assert g.post(7, "/api/v1/game/data_store", {"key": key, "payload": save, "checksum": "4242"})["json"] == \
        {"success": True, "key": key}
    assert g.post(8, "/api/v1/game/data_retrieve", {"key": key})["json"] == {key: save}
    assert g.post(9, "/api/v1/game/data_retrieve", {"key": "DND-nobody-GS01"})["http"] == 404
    r = g.get(10, "/api/v2/game/player_properties", user_uuid=ANN, game_title=TITLE)
    assert (r["kind"], r["json"]["player_properties"]) == (9, props)

    g.send(28, b"\0")
    r = g.response()
    assert r["kind"] == 7 and r["json"]["achievement_descriptors"][0]["key"] == "PAD_DND_1"
    # the game reports what it awarded; a repeat report is kept once
    done = {"user_uuid": ANN, "achievements": [
        {"achievement_key": "PAD_DND_1", "available": True, "code": "7", "completed": True, "progress": 1},
        {"achievement_key": "PAD_DND_2", "available": True, "code": "8", "completed": False, "progress": 0}]}
    for req in (11, 12):
        assert g.post(req, "/api/v2/game/session_update", done)["kind"] == 8
    g.c.close()
    assert list((store / TITLE / "achievements").iterdir()) == [store / TITLE / "achievements" / (ANN + ".txt")]
    assert (store / TITLE / "achievements" / (ANN + ".txt")).read_text() == "PAD_DND_1 7\n"

    # the machine restarts: the next login hands the progression back
    g = start()
    g.handshake()
    u = g.login(ANN)["json"]["user"]
    assert u["persistent_player_data"] == props and u["property_checksum"] == 123456789
    assert len(u["achievements"]) == 1 and u["achievements"][0]["achievement_key"] == "PAD_DND_1"
    assert u["achievements"][0]["completed"] and u["achievements"][0]["code"] == "7"
    assert g.post(11, "/api/v1/game/data_retrieve", {"key": key})["json"] == {key: save}


def test_a_scanned_stranger_logs_in_too(rig):
    start, _store, log = rig
    g = start()
    g.handshake()
    who = "9a8b7c6d-1111-4222-9333-444455556666"
    u = g.login(who)["json"]["user"]
    assert u["profile"]["user_uuid"] == who and u["profile"]["initials"] == "9A8"
    assert "not on the roster" in log.read_text()


def test_names_outside_the_store_are_refused(rig):
    start, store, _log = rig
    g = start()
    g.handshake()
    r = g.post(3, "/api/v1/game/data_store", {"key": "../../etc/passwd", "payload": {"x": 1}})
    assert r["http"] == 400
    assert not any(p.name == "passwd" for p in store.rglob("*"))


def test_the_list_on_the_card_is_used_when_the_game_has_no_title(rig):
    start, _store, log = rig
    cfg = log.parent / "cfg"
    shutil.rmtree(cfg / "achievements")
    (cfg / "achievements.json").write_text(json.dumps({
        "descriptor_version": "1", "achievement_descriptors": [{"key": "PAD_CARD_1", "property": "x"}]}))
    g = start()
    g.handshake()
    g.send(28, b"\0")
    r = g.response()
    assert r["kind"] == 7 and r["json"]["achievement_descriptors"][0]["key"] == "PAD_CARD_1"


def test_pokemon_progress_is_kept_under_the_games_own_names_and_added_up(rig, tmp_path):
    """Pokemon (Spike 3) names a property PROP_POK_BERRIES_COLLECTED in its events but reads back only its table's
    pok_pk_berries_collected; a 0x80 counter's events are steps, each added to the saved total; and
    the game drops a player_properties reply whose game_title is not its own code (POK), not the agent's title."""
    start, store, _log = rig
    (tmp_path / "cfg" / "properties.txt").write_text("pok_pk_pokemon_scanned 253\npok_pk_berries_collected 16636\n")
    g = start()
    g.handshake()
    g.login(ANN)
    game = {"game_settings": {"game_title_code": "POK"}, "machine_uuid": "0"}

    def play(req, *counts):
        g.post(req, "/api/v3/game/session_start", game)
        for i, (berries, scanned) in enumerate(counts):
            g.post(req + 1 + i, "/ingest/v1/game/game_events", {"user_uuid": ANN, "metadata": {"game_title_code": "POK"},
                   "events": [{"evt": "PROP_POK_BERRIES_COLLECTED", "value": berries},
                              {"evt": "PROP_POK_POKEMON_SCANNED", "value": scanned}]})
        return g.get(req + 9, "/api/v2/game/player_properties", user_uuid=ANN, game_title="POK")["json"]

    r = play(10, (3, 1), (5, 1))
    assert r["game_title"] == "POK"
    assert r["player_properties"]["property_list"] == {"pok_pk_berries_collected": 8, "pok_pk_pokemon_scanned": 2}
    r = play(30, (5, 1))
    assert r["player_properties"]["property_list"] == {"pok_pk_berries_collected": 13, "pok_pk_pokemon_scanned": 3}
    assert (store / TITLE / "game_code").read_text() == "POK"


def test_an_avatar_fetch_is_answered_failed_at_once(rig):
    # Pokemon asks the agent to fetch each Home Team player's avatar and shows a spinner until it hears back;
    # "failed" (state 2 in the status) makes it show its own default avatar (PAD-2091, PokeyCat)
    start, _store, _log = rig
    g = start()
    g.handshake()
    url, path = "http://127.0.0.1:9/pad-no-avatar.png", "/connectivity/cache/Connectivity/Avatars/pad-no-avatar.png"
    g.send(33, struct.pack("<QQIII", 7, 0, 1, 1, 0) + _s(url) + _s(path))
    typ, body = g.recv()
    assert typ == 34
    rid, done, _a, _b, _c, http, _d, state, _e = struct.unpack_from("<QQQQIIIII", body)
    assert (rid, done, http, state) == (7, 0, 404, 2)
    k = struct.calcsize("<QQQQIIIII")
    n, = struct.unpack_from("<I", body, k)
    assert body[k + 4:k + 4 + n].decode() == url
    m, = struct.unpack_from("<I", body, k + 4 + n)
    assert body[k + 8 + n:k + 8 + n + m].decode() == path


def test_players_carry_an_avatar_link(rig):
    # an empty avatar_url leaves the player a spinner for good on Pokemon's Home Team screen
    start, _store, _log = rig
    g = start()
    g.handshake()
    r = g.login(ANN)
    prof = r["json"]["user"]["profile"]
    assert prof["avatar_url"].startswith("http://127.0.0.1:9/") and len(prof["avatar_sha256"]) == 64


def test_the_cards_title_code_answers_before_any_game_report(rig):
    """PAD-2839: Pokemon asks for its players' progress at start-up and drops an answer naming another title, and
    with it every catch of the first game. The card names the code; a report naming another one still wins."""
    start, _store, log = rig
    with open(log.parent / "cfg" / "padinsider.cfg", "a") as f:
        f.write("title POK\n")
    g = start()
    assert g.handshake()["team"] == [ANN]
    assert g.get(1, "/api/v2/game/player_properties", user_uuid=ANN)["json"]["game_title"] == "POK"
    g.post(2, "/api/v3/game/session_start", {"game_settings": {"game_title_code": "PKM"}})
    assert g.get(3, "/api/v2/game/player_properties", user_uuid=ANN)["json"]["game_title"] == "PKM"


def _fetch(g, url, path):
    g.send(33, struct.pack("<QQIII", 7, 0, 1, 1, 0) + _s(url) + _s(path))
    typ, body = g.recv()
    assert typ == 34
    f = struct.unpack_from("<QQQQIIIII", body)
    return f[1], f[5], f[7]                       # bytes, http, state (5 done, 2 failed)


def test_an_achievements_icon_is_put_where_the_game_asks(rig):
    start, _store, log = rig
    icons, cache = log.parent / "cfg" / "icons", log.parent / "cache"
    icons.mkdir()
    (icons / "pad_ach_1.png").write_bytes(b"picture")
    (icons / "pad_ach_2.png").write_bytes(b"second")
    (log.parent / "cfg" / "secret").write_text("x")
    base = "http://127.0.0.1:9/pad-icons/"
    g = start()
    g.handshake()
    to = cache / "Connectivity" / "Achievements" / "pad_ach_1.png"
    for _ in range(2):                            # the second time it is there already
        assert _fetch(g, base + "pad_ach_1.png", str(to)) == (7, 200, 5)
        assert to.read_bytes() == b"picture"
        # the game never asks for the list's first picture, so the others on the card come along
        assert (to.parent / "pad_ach_2.png").read_bytes() == b"second"
    outside = log.parent / "outside.png"
    for url, path in ((base + "pad_ach_1.png", str(outside)), (base + "pad_ach_1.png", "%s/../outside.png" % cache),
                      (base + "../secret", str(cache / "s.png")), (base + "pad_ach_9.png", str(cache / "n.png")),
                      (base, str(cache / "e.png")), ("http://127.0.0.1:9/other.png", str(cache / "o.png")),
                      (base + "pad_ach_1.png", "")):
        assert _fetch(g, url, path) == (0, 404, 2), (url, path)
    assert not outside.exists() and [p.name for p in cache.iterdir()] == ["Connectivity"]


def test_a_best_score_never_drops_and_a_set_of_bits_only_grows(rig, tmp_path):
    start, _store, _log = rig
    (tmp_path / "cfg" / "properties.txt").write_text("x_best 256\nx_seen 2048\nx_last 12\n")
    g = start()
    g.handshake()
    g.login(ANN)

    def play(req, *values):
        events = [{"evt": "PROP_X_" + n, "value": v} for n, v in values]
        g.post(req, "/ingest/v1/game/game_events", {"user_uuid": ANN, "events": events})
        return g.get(req + 1, "/api/v2/game/player_properties", user_uuid=ANN)["json"]["player_properties"]["property_list"]

    assert play(1, ("BEST", 50), ("BEST", 20), ("SEEN", 1), ("SEEN", 4), ("LAST", 9), ("LAST", 3)) == {
        "x_best": 50, "x_seen": 5, "x_last": 3}
    assert play(5, ("BEST", 40), ("SEEN", 2), ("LAST", 1)) == {"x_best": 50, "x_seen": 7, "x_last": 1}
