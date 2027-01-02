"""PAD-1204: the score feed - each game's final scores posted to the owner's own server (pad_mode_runtime.c "the score
feed", plugins/stern/score_feed.py).

C0untDeM0net (Pinside): "a high score display external from the games running on a TV ... capture the end game scores
and user info if logged in, then push them to an external server separate from IC". The runtime's pure parts (the
address, the JSON, the next-game witness, the answer's status) are lifted verbatim and run on the host; the rest is the
app's: the address check, the sidecar, scorefeed.cfg, the build's gate and the Modes tab's tick."""
import json
import pathlib
import re

import pytest

from tests import test_spike2_mode_roster as R

ROOT = pathlib.Path(__file__).resolve().parents[1]
SDK = ROOT / "tools" / "spike2_emu" / "modes" / "sdk"
RUNTIME = SDK / "pad_mode_runtime.c"
PORTS = SDK / "ports"

MAIN = r"""
#include <stdio.h>
#include <stdint.h>
#include <stdarg.h>
#include <string.h>
@FNS@
static void url(const char *u)
{
    char host[96], path[160];
    unsigned port = 0;
    int ok = feed_parse_url(u, host, sizeof host, &port, path, sizeof path);
    if (ok) printf("url %s -> %s %u %s\n", u, host, port, path);
    else printf("url %s -> no\n", u);
}

int main(void)
{
    unsigned char ip[4];
    struct feed_report r;
    char out[2048];
    unsigned n;
    uint64_t kept[4] = { 500, 900, 0, 0 }, same[4] = { 500, 950, 0, 0 }, zeroed[4] = { 0, 900, 0, 0 };
    url("http://192.168.1.50:8080/scores");
    url("http://192.168.1.50");
    url("http://10.0.0.2/a/b?x=1");
    url("http://10.0.0.2:0/");
    url("http://10.0.0.2:70000/");
    url("https://10.0.0.2/");
    url("http://:80/");
    url("http://a b/");
    url("http://10.0.0.2/a b");
    printf("ip %d", feed_ipv4("192.168.1.50", ip));
    printf(" %u.%u.%u.%u", ip[0], ip[1], ip[2], ip[3]);
    printf(" %d %d %d %d\n", feed_ipv4("256.1.1.1", ip), feed_ipv4("1.2.3", ip), feed_ipv4("pinball.local", ip),
           feed_ipv4("1.2.3.4.5", ip));
    memset(&r, 0, sizeof r);
    r.players = 2;
    r.number = 3;
    r.scores[0] = 123456780ull;
    r.scores[1] = 98765430000ull;
    r.has_id[0] = 1;
    for (n = 0; n < 16; n++) r.ids[0][n] = (unsigned char)(0x10 + n);
    n = feed_json(out, sizeof out, &r, "Godzilla \"LE\" 1.16\\", "godzilla_le 1.16", 1794326400l);
    printf("json %u %s\n", n, out);
    n = feed_json(out, sizeof out, &r, "x", "y", 0);
    printf("json0 %u %s\n", n, out);
    strcpy(r.type, "challenge");                                   /* PAD-1344 */
    strcpy(r.challenge, "The Shark \"Is\" Broken");
    n = feed_json(out, sizeof out, &r, "x", "y", 0);
    printf("jsonc %u %s\n", n, out);
    r.challenge[0] = 0;
    printf("jsonc0 %s\n", feed_json(out, sizeof out, &r, "x", "y", 0) ? out : "-");
    strcpy(r.type, "competition");
    strcpy(r.challenge, "left over");
    printf("jsonk %s\n", feed_json(out, sizeof out, &r, "x", "y", 0) ? out : "-");
    strcpy(r.type, "standard");
    printf("jsons %s\n", feed_json(out, sizeof out, &r, "x", "y", 0) ? out : "-");
    r.type[0] = 0;
    r.players = 4;
    for (n = 0; n < 4; n++) { r.scores[n] = 18446744073709551615ull; r.has_id[n] = 1; }
    memset(r.challenge, 'x', sizeof r.challenge - 1);
    r.challenge[sizeof r.challenge - 1] = 0;
    memset(r.type, 'y', sizeof r.type - 1);
    r.type[sizeof r.type - 1] = 0;
    printf("big %u\n", feed_json(out, sizeof out, &r, "Godzilla Premium/LE 1.16 with a long name of sixty-three chars",
                                  "godzilla_le 1.16", 1794326400l));
    r.players = 2;
    r.type[0] = 0;
    r.challenge[0] = 0;
    {
        int was, set, seen;
        printf("rank");
        for (was = 0; was <= FEED_RANK_CHALLENGE; was++)
            for (set = 0; set <= FEED_RANK_CHALLENGE; set++)
                for (seen = 0; seen <= 1; seen++)
                    printf(" %d,%d,%d=%d", was, set, seen, feed_rank_of(was, set, seen));
        printf("\n");
    }
    r.players = 4;
    printf("small %u\n", feed_json(out, 40, &r, "x", "y", 0));
    /* PAD-1479: online co-op - the campaign's fields and the game's counts */
    memset(&r, 0, sizeof r);
    r.players = 1;
    r.number = 4;
    r.scores[0] = 777;
    strcpy(r.campaign, "Kaiju War");
    strcpy(r.team, "Team \"G\"");
    strcpy(r.machine, "Dave");
    printf("addok %d %d %d", feed_count_add(&r, "cities_saved", 2), feed_count_add(&r, "cities_saved", 1),
           feed_count_add(&r, "bad name", 1));
    printf(" %d %d\n", feed_count_add(&r, "", 1), feed_count_add(&r, "a23456789012345678901234", 1));
    printf("online %s\n", feed_json(out, sizeof out, &r, "x", "y", 0) ? out : "-");
    for (n = 0; n < 8; n++) {
        char nm[8] = { 'c', (char)('0' + n), 0 };
        printf("%d", feed_count_add(&r, nm, 1));
    }
    printf(" full %u\n", r.n_counts);
    memset(&r, 0, sizeof r);
    r.players = 1;
    feed_count_add(&r, "pokemon", 5);
    printf("countsonly %s\n", feed_json(out, sizeof out, &r, "x", "y", 0) ? out : "-");
    printf("fell %d %d\n", feed_scores_fell(kept, same, 2), feed_scores_fell(kept, zeroed, 2));
    printf("status %d %d %d %d %d\n", feed_status("HTTP/1.1 200 OK\r\n", 17), feed_status("HTTP/1.0 404 Not", 16),
           feed_status("HTTP/1.1 20", 11), feed_status("SSH-2.0-OpenSSH", 15), feed_status("HTTP/1.1 2x0 OK", 15));
    return 0;
}
"""


def _struct(src, name):
    i = src.index("struct %s {" % name)
    return src[i:src.index("};", i) + 2]


def _run(tmp_path):
    src = RUNTIME.read_text(encoding="utf-8")
    i = src.index("#define FEED_TYPES ")
    fns = "\n".join(["#define NM_NAME_MAX 100", src[i:src.index("\n", src.index("#define FEED_RANK_CHALLENGE", i))], _struct(src, "feed_report")]
                    + [R._lift(src, sig) for sig in (
        "static int str_eq(const char *a, const char *b)",
        "static int str_starts(const char *s, const char *prefix)\n{",
        "static int feed_parse_url(const char *u, char *host, unsigned hcap, unsigned *port, char *path, unsigned pcap)",
        "static int feed_ipv4(const char *s, unsigned char out[4])",
        "static int feed_fmt(char *b, unsigned long cap, const char *f, ...)",
        "static unsigned feed_json_str(char *out, unsigned cap, const char *s)",
        "static int nm_json(char *out, unsigned cap, const char name[4][NM_NAME_MAX], unsigned n)",
        "static unsigned feed_json(char *out, unsigned cap, const struct feed_report *r, const char *title,",
        "static int feed_count_name_ok(const char *s)",
        "static int feed_count_add(struct feed_report *r, const char *name, long long n)",
        "static int feed_scores_fell(const uint64_t *kept, const uint64_t *now, unsigned players)",
        "static int feed_status(const char *resp, unsigned len)",
        "static int feed_rank_of(int was, int set, int seen)")])
    return R._host_run(tmp_path, MAIN.replace("@FNS@", fns)).splitlines()


def test_the_runtime_reads_an_http_address(tmp_path):
    out = _run(tmp_path)
    assert "url http://192.168.1.50:8080/scores -> 192.168.1.50 8080 /scores" in out
    assert "url http://192.168.1.50 -> 192.168.1.50 80 /" in out
    assert "url http://10.0.0.2/a/b?x=1 -> 10.0.0.2 80 /a/b?x=1" in out
    for bad in ("http://10.0.0.2:0/", "http://10.0.0.2:70000/", "https://10.0.0.2/", "http://:80/", "http://a b/",
                "http://10.0.0.2/a b"):
        assert "url %s -> no" % bad in out, bad


def test_the_runtime_posts_to_an_ipv4_address_only(tmp_path):
    """A name lookup would hold the game up: the machine takes an IP address."""
    assert "ip 1 192.168.1.50 0 0 0 0" in _run(tmp_path)


def test_the_report_is_json_with_every_player(tmp_path):
    out = _run(tmp_path)
    line = next(l for l in out if l.startswith("json "))
    n, text = line.split(" ", 2)[1:]
    assert int(n) == len(text)
    doc = json.loads(text)
    assert doc == {"source": "PAD score feed", "game": 'Godzilla "LE" 1.16\\', "port": "godzilla_le 1.16",
                   "game_number": 3, "game_type": None, "challenge": None, "time": 1794326400, "players": 2, "scores": [123456780, 98765430000],
                   "insider": ["10111213-1415-1617-1819-1a1b1c1d1e1f", None]}
    doc0 = json.loads(next(l for l in out if l.startswith("json0 ")).split(" ", 2)[2])
    assert doc0["time"] is None                                       # the machine's clock was never set
    assert "small 0" in out                                           # a report that does not fit is not cut short


def _doc(out, tag):
    return json.loads(next(l for l in out if l.startswith(tag + " ")).split(" ", 2 if tag in ("jsonc", "json0") else 1)[-1])


def test_the_report_says_what_the_start_menu_made_the_game(tmp_path):
    """PAD-1344 (C0untDeM0net: the mini games started from the game selection menu, like "the shark is broken" on
    Jaws, were indistinguishable from standard games): game_type and the challenge's name."""
    out = _run(tmp_path)
    c = _doc(out, "jsonc")
    assert c["game_type"] == "challenge" and c["challenge"] == 'The Shark "Is" Broken'
    assert list(c)[:6] == ["source", "game", "port", "game_number", "game_type", "challenge"]
    assert _doc(out, "jsonc0")["challenge"] is None                    # a challenge whose name is not known
    k = _doc(out, "jsonk")
    assert k["game_type"] == "competition" and k["challenge"] is None  # a name only rides with a challenge game
    assert _doc(out, "jsons")["game_type"] == "standard"
    big = int(next(l for l in out if l.startswith("big ")).split()[1])
    assert 0 < big < 1024 - 1                                          # the longest report still fits FEED_JSON_MAX
    assert _doc(out, "json0")["game_type"] is None                     # the flags could not be read


def test_the_game_type_rule(tmp_path):
    """The strongest type whose flag is set (a challenge over every type line, then the lines' order); none set but
    the flags readable is standard; nothing readable is unknown (null); a type seen once is kept, or raised."""
    line = next(l for l in _run(tmp_path) if l.startswith("rank "))
    got = {tuple(map(int, k.split(","))): int(v) for k, v in (t.split("=") for t in line.split()[1:])}
    src = RUNTIME.read_text(encoding="utf-8")
    types = int(re.search(r"#define FEED_TYPES\s+(\d+)", src).group(1))
    top = types + 2
    assert got[(0, 0, 0)] == 0 and got[(0, 0, 1)] == 1                # unknown; standard
    assert got[(0, 5, 1)] == 5 and got[(0, top, 0)] == top           # a set type, whether or not others read
    assert got[(top, 0, 1)] == top and got[(5, 1, 1)] == 5            # kept for the game
    assert got[(5, top, 1)] == top and got[(1, 5, 1)] == 5            # raised
    from pinball_decryptor.plugins.stern import score_feed as SF
    assert SF.MAX_TYPES == types


def test_scorefeed_cfg_names_the_game_types(monkeypatch):
    """PAD-1344: the start menu's game types, each its flag's id read off the card's own flag names, strongest first
    (Jaws LE 1.02's own numbering)."""
    from pinball_decryptor.plugins.stern import coop_play as CP
    from pinball_decryptor.plugins.stern import portchallenge as PC
    from pinball_decryptor.plugins.stern import score_feed as SF
    monkeypatch.setattr(CP, "insider_users", lambda elf: None)
    monkeypatch.setattr(PC, "Elf", lambda data: data)
    names = ["FG_X%d" % i for i in range(30)]
    names[0] = "FG_INVALID"
    for i, n in ((16, "TOURNAMENT_MODE_ON_START"), (17, "COMPETITION_MODE"), (18, "CHALLENGE_MODE"), (19, "COOP_MODE"),
                 (20, "JUKEBOX_MODE"), (22, "TEAM_2P"), (23, "TEAM_3P"), (25, "HEAD_TO_HEAD")):
        names[i] = "FG_PLAYER_%s_ACTIVE" % n
    monkeypatch.setattr(PC, "flag_names", lambda e: names)
    want = ["type 18 challenge", "type 17 competition", "type 16 tournament", "type 25 head_to_head", "type 22 team",
            "type 23 team", "type 19 cooperation"]
    assert SF.type_lines(b"elf") == want
    lines = SF.cfg_text("http://10.0.0.7/", "x", b"elf", only=True).splitlines()
    assert lines[lines.index(want[0]):lines.index(want[0]) + len(want)] == want and lines[-1] == "only"
    monkeypatch.setattr(PC, "flag_names", lambda e: [])
    assert SF.type_lines(b"elf") == [] and "type " not in SF.cfg_text("http://10.0.0.7/", "x", b"elf", only=True)

    def bad(data):
        raise ValueError("not an ELF")
    monkeypatch.setattr(PC, "Elf", bad)
    assert SF.type_lines(b"elf") == []


def test_the_runtime_reads_the_type_lines():
    src = RUNTIME.read_text(encoding="utf-8")
    arm = R._lift(src, "static void feed_arm(void)")
    assert 'str_starts(raw + i, "type ")' in arm and "feed.n_types < FEED_TYPES" in arm
    tick = R._lift(src, "static void on_feed_tick(pm_reg *regs)")
    assert "feed_type_sample();" in tick and tick.count("feed.rank = 0;") == 2


def test_a_lower_score_at_a_ball_start_is_the_next_game(tmp_path):
    """The game zeroes the scores for a new game; a ball of the same game only adds."""
    assert "fell 0 1" in _run(tmp_path)


def test_the_answers_status(tmp_path):
    assert "status 200 404 0 0 0" in _run(tmp_path)


def _section(src):
    return src[src.index("/* ---- PAD-1204: the score feed"):src.index("/* ---- PAD-1052: TEAM PLAY")]


def test_it_never_waits_on_the_network_inside_the_game():
    """MODE_SDK.md rules 1 and 2 (build_mode.sh refuses pthread_*, sleeping, poll and select): the send is stepped on
    the game's tick with a non-blocking socket, and a hang-up never signals the game."""
    sec = _section(RUNTIME.read_text(encoding="utf-8"))
    code = re.sub(r"/\*.*?\*/", "", sec, flags=re.S)
    for banned in ("pthread_", "sleep(", "nanosleep", "poll(", "select(", "getaddrinfo", "malloc"):
        assert banned not in code, banned
    assert "0x800" in code and "SOCK_NONBLOCK" in sec                  # the socket never blocks
    assert "0x4000 | 0x40" in code and "MSG_NOSIGNAL" in sec            # nor does a send, nor a hang-up's SIGPIPE
    tick = R._lift(sec, "static void on_feed_tick(pm_reg *regs)")
    assert "feed_send_step();" in tick
    for weak in ("socket", "connect", "send", "__errno_location"):
        assert re.search(r"extern [^;]*\b%s\(.*__attribute__\(\(weak\)\);" % re.escape(weak), sec), weak


def test_it_arms_before_the_score_gate_and_alone_keeps_insider_connected():
    src = RUNTIME.read_text(encoding="utf-8")
    assert src.index("feed_arm();") < src.index("if (!insider_arm())")
    assert "(cabs_only && n_cabs))\n         || feed_cfg_only() || acc_cfg_only() || mset_cfg_only() || smc_cfg_only() || icn_cfg_only()" in src   # PAD-1589: and accessibility; 2026-12-09: the service menu alone
    arm = R._lift(src, "static void feed_arm(void)")
    assert 'hook(bus->addr, on_feed_dispatch)' in arm and 'hook(fn("tick"), on_feed_tick)' in arm
    assert 'event_bus_id("game_over")' in arm


def test_the_end_of_a_game(tmp_path):
    """game_over where the port names it; else play stopped for FEED_QUIET_MS with no new ball."""
    sec = _section(RUNTIME.read_text(encoding="utf-8"))
    tick = R._lift(sec, "static void on_feed_tick(pm_reg *regs)")
    assert 'feed_queue(&r, "the game\'s game_over")' in tick
    assert "!feed.over_named && feed.pending && pm_ms() - feed.fall_ms >= FEED_QUIET_MS" in tick
    assert "feed_scores_fell(feed.kept.scores, now, feed.kept.players)" in tick
    assert "#define FEED_QUIET_MS   30000ul" in sec


def _port(path):
    from pinball_decryptor.plugins.stern import mode_project as MP
    return MP.read_port(str(path))


def test_every_port_but_one_can_see_a_games_end():
    from pinball_decryptor.plugins.stern import score_feed as SF
    refused = [p.name for p in sorted(PORTS.glob("*.port")) if not SF.port_ok(_port(p))]
    assert len(refused) <= 1, refused
    assert SF.port_ok(_port(PORTS / "godzilla_le-1.16.port"))
    assert SF.port_ok(_port(PORTS / "beatles-1.29.port"))             # 32-bit scores


@pytest.mark.parametrize("url,ok", [
    ("http://192.168.1.50:8080/scores", True),
    ("http://10.0.0.7", True),
    (" http://10.0.0.7/x ", True),
    ("", False),
    ("https://192.168.1.50/scores", False),
    ("ftp://192.168.1.50/", False),
    ("http://pinball.local/scores", False),
    ("http://127.0.0.1:8080/", False),
    ("http://0.0.0.0/", False),
    ("http://192.168.1.300/", False),
    ("http://192.168.1.50:99999/", False),
    ("http://192.168.1.50/a b", False),
    ("http://192.168.1.50/" + "x" * 200, False),
])
def test_the_address_check(url, ok):
    from pinball_decryptor.plugins.stern import score_feed as SF
    assert (SF.url_problem(url) == "") is ok, (url, SF.url_problem(url))


def test_the_tick_and_the_address_are_kept_in_the_project(tmp_path):
    from pinball_decryptor.plugins.stern import score_feed as SF
    p = str(tmp_path)
    assert SF.load(p) == (False, "")
    assert SF.save(p, True, "http://10.0.0.7:9000/s") == (False, "")
    assert SF.load(p) == (True, "http://10.0.0.7:9000/s") and SF.wanted(p) == "http://10.0.0.7:9000/s"
    assert SF.save(p, False) == (True, "http://10.0.0.7:9000/s")
    assert SF.load(p) == (False, "http://10.0.0.7:9000/s") and SF.wanted(p) == ""   # the address kept for next time
    SF.save(p, True, "https://x/")
    assert SF.wanted(p) == ""                                          # ticked, but nothing the machine can post to
    SF.save(p, False, "")
    from pinball_decryptor.core import staged_changes
    assert SF.STAGED_KEY not in staged_changes.load(p)


def test_scorefeed_cfg(monkeypatch):
    from pinball_decryptor.plugins.stern import coop_play as CP
    from pinball_decryptor.plugins.stern import score_feed as SF
    monkeypatch.setattr(CP, "insider_users", lambda elf: (0x7bf878, 0x160, 0x164))
    text = SF.cfg_text(" http://10.0.0.7:9000/s ", "Godzilla  Premium/LE 1.16", b"elf", only=True)
    assert text.splitlines()[1:] == ["feed http://10.0.0.7:9000/s", "title Godzilla Premium/LE 1.16",
                                     "users 0x007bf878 0x160 0x164", "only"]
    monkeypatch.setattr(CP, "insider_users", lambda elf: None)
    assert "users" not in SF.cfg_text("http://10.0.0.7/", "x", b"elf", only=False)
    assert "only" not in SF.cfg_text("http://10.0.0.7/", "x", b"elf", only=False).split()
    with pytest.raises(SF.ScoreFeedError):
        SF.cfg_text("https://10.0.0.7/", "x", b"elf", only=True)


def test_scorefeed_cfg_rides_with_the_runtime():
    import importlib.util
    spec = importlib.util.spec_from_file_location("mode_install", ROOT / "tools" / "spike2_emu" / "mode_install.py")
    mi = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mi)
    assert ("scorefeed.cfg", 0o100644) in mi.EXTRA_FILES and "scorefeed.cfg" in mi.STANDALONE_FILES
    for sh in ("cardmodes.sh", "tryit.sh"):
        assert "scorefeed.cfg" in (ROOT / "tools" / "spike2_emu" / "modes" / sh).read_text(encoding="utf-8"), sh
    src = RUNTIME.read_text(encoding="utf-8")
    assert '"/usr/local/padmode/scorefeed.cfg", "/dump/scorefeed.cfg"' in src


def test_mode_write_puts_scorefeed_cfg_beside_the_runtime(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import coop_play as CP
    from pinball_decryptor.plugins.stern import mode_project as MP
    from pinball_decryptor.plugins.stern import mode_write as MW
    monkeypatch.setattr(CP, "insider_users", lambda elf: (0x7bf878, 0x160, 0x164))
    prof = next(p for p in MP.profiles().values() if MP.port_path(p).endswith("godzilla_le-1.16.port"))
    plan = MW.ModePlan(project=str(tmp_path), profile=prof, port=MP.port_path(prof), build=None)
    MW.feed_into(plan, b"elf", str(tmp_path / "scratch"), "http://192.168.1.50:8080/scores", only=True)
    lines = pathlib.Path(plan.scorefeed_file).read_text(encoding="utf-8").splitlines()
    assert lines[1] == "feed http://192.168.1.50:8080/scores" and lines[-1] == "only"
    assert "users 0x007bf878 0x160 0x164" in lines and lines[2] == "title %s" % prof.label
    assert any(l.startswith("score feed: at the end of each game") for l in plan.lines)
    with pytest.raises(MW.ModeWriteError):
        MW.feed_into(plan, b"elf", str(tmp_path / "scratch2"), "http://pinball.local/", only=True)
    # the staging copies it beside the runtime
    src = (ROOT / "pinball_decryptor" / "plugins" / "stern" / "mode_write.py").read_text(encoding="utf-8")
    assert 'if getattr(result, "scorefeed_file", ""):' in src


def test_the_build_leaves_it_out_with_one_warning(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.plugins.stern import score_feed as SF
    said = []
    log = lambda text, level="info": said.append((level, text))   # noqa: E731
    p = str(tmp_path)
    assert E._feed_for_build(p, False, log) == (None, "", None)
    assert said == []                                                 # not asked for: not a word
    SF.save(p, True, "https://10.0.0.7/")
    assert E._feed_for_build(p, False, log) == (None, "", None)
    assert said[-1][0] == "warning" and "https://" in said[-1][1]
    SF.save(p, True, "http://10.0.0.7:9000/s")
    assert E._feed_for_build(p, True, log) == (None, "", None)
    assert "direct-SD" in said[-1][1]
    monkeypatch.setattr(SF, "project_title", lambda project, probe=False: "PROF")
    monkeypatch.setattr(SF, "title_refusal", lambda prof: "")
    monkeypatch.setattr("pinball_decryptor.plugins.stern.mode_write.host_refusal", lambda: "")
    assert E._feed_for_build(p, False, log, ext4_available=lambda: (True, "")) == ("PROF", "http://10.0.0.7:9000/s", None)
    assert said[-1] == ("info", "Score feed: %s." % (SF.HOW % "http://10.0.0.7:9000/s"))


def test_the_modes_tab_tick_and_its_address(tmp_path, monkeypatch):
    from pinball_decryptor.core import staged_changes
    from pinball_decryptor.plugins.stern import score_feed as SF
    from pinball_decryptor.webui.tabs import modes as M
    svc = M.ModesTab.__new__(M.ModesTab)
    state, said = {}, []
    monkeypatch.setattr(svc, "set", lambda **kw: state.update(kw), raising=False)
    monkeypatch.setattr(svc, "project", lambda: str(tmp_path), raising=False)
    monkeypatch.setattr(svc, "_say", lambda text: said.append(text), raising=False)
    monkeypatch.setattr(SF, "project_title", lambda project, probe=False: object())
    monkeypatch.setattr(SF, "title_refusal", lambda prof: "")
    from pinball_decryptor.plugins.stern import mode_write as MW
    monkeypatch.setattr(MW, "host_refusal", lambda platform=None: "")      # PAD-2173: as on Windows or Linux
    staged_changes.save(str(tmp_path), {"audio": {"x": "y"}})
    assert svc.set_score_feed(True) is True                         # ticked, no address yet: says what to type
    assert state["feed_shown"] is True and state["feed_on"] is True and state["feed_note_kind"] == "err"
    assert svc.set_score_feed(True, "http://192.168.1.50:8080/scores") is True
    assert staged_changes.load(str(tmp_path))[SF.STAGED_KEY] == {"on": True, "url": "http://192.168.1.50:8080/scores"}
    assert state["feed_url"] == "http://192.168.1.50:8080/scores" and state["feed_note"] == SF.NOTE
    assert "posting to http://192.168.1.50:8080/scores" in said[-1]
    assert svc.set_score_feed(True, "http://pinball.local/") is True
    assert state["feed_note_kind"] == "err" and "IP address" in state["feed_note"]
    assert svc.set_score_feed(False) is True and state["feed_on"] is False and state["feed_note"] == ""
    monkeypatch.setattr(SF, "title_refusal", lambda prof: "no port")
    svc._publish_feed(str(tmp_path))
    assert state["feed_shown"] is False                              # a game whose end it cannot see: hidden
    js = (ROOT / "pinball_decryptor" / "webui" / "static" / "js" / "tabs" / "network.js").read_text(encoding="utf-8")
    assert 'call("modes.set_score_feed", v)' in js and 'call("modes.set_score_feed", true, v)' in js
    assert state["feed_contract"]["fields"][0]["name"] == "source"           # the API contract rides the state


def test_what_keeps_insider_connected_has_a_tab_of_its_own():
    """David: "users see the banner at the top and assume they lose IC access", then "this layout is too crammed ...
    move these items to a separate tab": Handicap per player, Prolonged Competition, the score feed and inactivity
    pausing the timers are on the Play options tab, which says Insider Connected keeps working; the Modes banner names
    that tab, and co-op play (which holds the reports back) stays on the Modes tab."""
    from pinball_decryptor.plugins.stern import mode_project as MP
    from pinball_decryptor.webui import tabs as T
    from pinball_decryptor.webui.tabs import playopts as PO
    assert ("playopts", "playopts", "Play Options", "Play options", "Make", "gear") in T.TABS
    order = [t[0] for t in T.TABS]          # beside Defaults; PAD-1658 put Video modes between them on purpose
    assert order[order.index("defaults") + 1:order.index("playopts")] == ["vmodes"]
    assert "Play options tab" in MP.INSIDER_TAB_NOTE and "modes or co-op play" in MP.INSIDER_TAB_NOTE
    assert "stays on Insider Connected" in MP.KEEPS_IC_NOTE
    for text in (MP.INSIDER_TAB_NOTE, MP.KEEPS_IC_NOTE, PO.INTRO):
        assert "\u2014" not in text
    tab = (ROOT / "pinball_decryptor" / "webui" / "tabs" / "modes.py").read_text(encoding="utf-8")
    assert "insider_note = MP.INSIDER_TAB_NOTE" in tab
    win = (ROOT / "pinball_decryptor" / "webui" / "window.py").read_text(encoding="utf-8")
    assert '"Play Options": g("modes"),' in win
    page = (ROOT / "pinball_decryptor" / "webui" / "static" / "js" / "tabs" / "playopts.js").read_text(encoding="utf-8")
    for call in ("modes.set_handicap", "modes.set_prolonged_comp", "modes.set_idle_pause"):
        assert call in page, call
    # Simon (2026-12-01): "Online coop ... would be a sub category of "Play Option"" - co-op has a page of its own
    # under the tab (Co-op & Teams, with Nathan Hestley's grid), and the banner says what it costs Insider Connected
    assert "modes.set_coop" in page and "p.coop_ic" in page and "off Insider Connected" in PO.COOP_IC_NOTE
    # PR #38 review (David): the score feed moved to the Network tab, beside remote access - both only matter on
    # the owner's home network, and neither changes how the game plays
    assert "modes.set_score_feed" not in page and "FeedContract" not in page
    net = (ROOT / "pinball_decryptor" / "webui" / "static" / "js" / "tabs" / "network.js").read_text(encoding="utf-8")
    assert "modes.set_score_feed" in net and "FeedContract" in net and "network.configure" in net
    assert ("network", "network", "Network", "Network", "Make", "globe") in T.TABS
    assert [t[0] for t in T.TABS].index("network") == [t[0] for t in T.TABS].index("playopts") + 1
    # PAD-1399: the tab shows for remote access (SSH) on Spike 2 and Spike 3 as well as for the score feed
    assert '"Network": g("modes") or g("spike1_modes") or g("sam_feed") or g("whitestar_feed") or g("jjp_modes") or g("spooky_modes") or g("pb_modes") or g("bof_modes") or g("ap_modes") or g("dp_modes") or g("ped_feed") or _ssh_offered(mfr),' in win
    assert "Network tab's score feed" in MP.INSIDER_TAB_NOTE
    js = (ROOT / "pinball_decryptor" / "webui" / "static" / "js" / "tabs" / "modes.js").read_text(encoding="utf-8")
    assert "playopts.open_sub" in js and "modes.set_coop" not in js   # Simon (2026-12-02): co-op's home is Play options
    for call in ("modes.set_handicap", "modes.set_prolonged_comp", "modes.set_score_feed", "modes.set_idle_pause"):
        assert call not in js, call
    from pinball_decryptor.webui import help_content as HD
    assert [t for t, _b in HD.sections_for("Play Options")] == [
        "What it's for", "Handicap per player", "Game difficulty", "Prolonged Competition", "Inactivity pauses timers",
        "Phone Wi-Fi QR codes", "Lamp colors"]   # PAD-1894, PAD-2609
    assert [t for t, _b in HD.sections_for("Network")] == [
        "What it's for", "Score feed", "Initials with each score on Jersey Jack", "Score feed on Stern Spike 1", "Score feed on Stern SAM", "Score feed on Stern Whitestar", "Mode boards", "Speaker", "Room lights", "Remote access (SSH)", "Building and changing remote access",
        "Wi-Fi start-up", "5 GHz", "How fast Send to machine is"]                # PAD-1480: the Wi-Fi notes


def test_the_play_options_tab_asks_the_modes_service_to_publish(monkeypatch):
    from pinball_decryptor.webui.tabs import playopts as PO
    said, state = [], {}

    class Modes:
        def project(self):
            return "P"

        def __getattr__(self, name):
            if name.startswith("_publish_"):
                return lambda project: said.append((name, project))
            raise AttributeError(name)

    tab = PO.PlayOptionsTab.__new__(PO.PlayOptionsTab)
    monkeypatch.setattr(tab, "set", lambda **kw: state.update(kw), raising=False)
    tab.window = type("W", (), {"service": lambda self, ns: Modes() if ns == "modes" else None})()
    shown = []
    tab.bot = type("Bot", (), {"show": lambda self: shown.append(1)})()     # PAD-2738: its bot is made with the tab
    tab.on_show()
    assert shown
    assert sorted(said) == sorted([("_publish_handicap", "P"), ("_publish_comp", "P"), ("_publish_ask", "P"),
                                   ("_publish_timed", "P"), ("_publish_idle", "P"), ("_publish_access", "P"),
                                   ("_publish_coop", "P"), ("_publish_wifi_qr", "P")]) and state["project"] == "P"   # Simon: the co-op pages; PAD-1894


def test_the_network_tab_asks_the_modes_service_for_the_score_feed(monkeypatch):
    """PR #38 review: the score feed is drawn on the Network tab from the Modes service's state, as Play options
    drew it before."""
    from pinball_decryptor.webui.tabs import network as NT
    said, state = [], {}

    class Modes:
        def project(self):
            return "P"

        def _publish_feed(self, project):
            said.append(project)

    class Var:
        def get(self):
            return ""

    tab = NT.NetworkTab.__new__(NT.NetworkTab)
    monkeypatch.setattr(tab, "set", lambda **kw: state.update(kw), raising=False)
    # PAD-1399/1427: publishing reads the tab's own state back (the machine's address), and showing it looks for
    # cards and the machine found - none of which this test is about
    monkeypatch.setattr(tab, "get", lambda key, default=None: state.get(key, default), raising=False)
    monkeypatch.setattr(tab, "_show_machine", lambda: None, raising=False)
    monkeypatch.setattr(tab, "refresh_cards", lambda: None, raising=False)
    monkeypatch.setattr(tab, "_publish_subs", lambda: None, raising=False)      # PAD-2273: the left menu's pages
    tab.window = type("W", (), {"service": lambda self, ns: Modes() if ns == "modes" else None,
                                "write_assets_var": Var(), "write_upd_var": Var()})()
    monkeypatch.setattr(NT.NetworkTab, "mfr", None, raising=False)
    # PAD-1546: the feed is read while the tab is the one on screen, as it is in on_show
    monkeypatch.setattr(tab, "shown", lambda: True, raising=False)
    tab.on_show()
    assert said == ["P"] and "home network" in NT.INTRO


def test_the_api_contract_is_what_the_machine_sends():
    """David: "I'd like to see the sample API contract for the scores API". The sample is the runtime's own format:
    the same keys in the same order as feed_json writes them, and a request the machine would send."""
    import json as _json
    from pinball_decryptor.plugins.stern import score_feed as SF
    c = SF.contract("http://10.0.0.7:9000/pinball/scores")
    head, body = c["request"].split("\n\n", 1)
    lines = head.split("\n")
    assert lines[0] == "POST /pinball/scores HTTP/1.0" and "Host: 10.0.0.7:9000" in lines
    assert "Content-Type: application/json" in lines and "Content-Length: %d" % len(body) in lines
    assert _json.loads(body) == SF.SAMPLE == _json.loads(c["body"])
    src = RUNTIME.read_text(encoding="utf-8")
    fmt = R._lift(src, "static unsigned feed_json(char *out, unsigned cap, const struct feed_report *r, const char *title,")
    fmt = fmt.replace("nm_json(", '\\"names\\":')                       # PAD-2467: written by a function of its own
    keys = list(dict.fromkeys(re.findall(r'\\"([a-z_]+)\\":', fmt)))     # "time" twice: a number, or null
    assert keys == [f["name"] for f in c["fields"]] == list(SF.SAMPLE)
    assert SF.contract("https://bad/")["request"].startswith("POST /scores HTTP/1.0\nHost: 192.168.1.50:8080")
    assert "2xx" in c["answer"] and "3 tries" in c["answer"]


def test_pad1479_online_fields_and_counts_ride_in_the_report(tmp_path):
    """PAD-1479: a card in an online co-op campaign names the campaign, team, machine and join key, and carries the
    game's counts (pm_online_add); a card that is not online but whose mode counted carries the counts alone."""
    import json as _json
    out = _run(tmp_path)
    assert "addok 1 1 0 0 0" in out
    doc = _json.loads(next(l for l in out if l.startswith("online "))[7:])
    assert doc["campaign"] == "Kaiju War" and doc["team"] == 'Team "G"' and doc["machine"] == "Dave"
    assert doc["key"] == "" and doc["counts"] == {"cities_saved": 3} and doc["scores"] == [777]
    assert "11111110 full 8" in out           # cities_saved + 7 more: the 9th name is refused
    only = _json.loads(next(l for l in out if l.startswith("countsonly "))[11:])
    assert only["counts"] == {"pokemon": 5} and "campaign" not in only


def test_on_a_mac_the_score_feed_box_is_the_same_for_a_spike3_card(tmp_path, monkeypatch):
    """PAD-2173 said under the box that a Spike 3 card written on a Mac goes without the feed;
    PAD-2175: a Mac puts it on that card too, so the box reads as on any other computer."""
    import types
    from pinball_decryptor.plugins.stern import mode_write as MW, score_feed as SF
    from pinball_decryptor.webui.tabs import modes as M
    svc = M.ModesTab.__new__(M.ModesTab)
    state = {}
    monkeypatch.setattr(svc, "set", lambda **kw: state.update(kw), raising=False)
    monkeypatch.setattr(svc, "project", lambda: str(tmp_path), raising=False)
    monkeypatch.setattr(svc, "_say", lambda text: None, raising=False)
    monkeypatch.setattr(SF, "project_title", lambda project, probe=False: types.SimpleNamespace(arch="a64"))
    monkeypatch.setattr(SF, "title_refusal", lambda prof: "")
    monkeypatch.setattr(MW, "sys", types.SimpleNamespace(platform="darwin"))
    assert not hasattr(SF, "MAC_NOTE")
    svc._publish_feed(str(tmp_path))
    assert state["feed_shown"] is True and state["feed_note_kind"] == ""
    assert svc.set_score_feed(True, "http://192.168.1.50:8080/scores") is True
    assert state["feed_note"] == SF.NOTE and state["feed_note_kind"] == ""
    assert svc.set_score_feed(True, "http://pinball.local/") is True       # a bad address still says what is wrong
    assert "IP address" in state["feed_note"] and state["feed_note_kind"] == "err"
