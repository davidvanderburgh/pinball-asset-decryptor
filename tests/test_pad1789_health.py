"""PAD-1789: the health numbers sampled on the machine (pad_mode_runtime.c "the health numbers", MODE_SDK.md "Health
numbers", pinball_decryptor/core/machine_care.py health_rows).

The runtime's readers of /proc and /sys are lifted verbatim and run on the host against real answers; the runtime's
shape (every mode callback timed under its name, the card written once a minute) is read from its source; the app's
side turns the machine's latest sample into the status rows Machine care shows."""
import pathlib
import re

from pinball_decryptor.core import machine_care as mc
from tests import test_spike2_mode_roster as R

ROOT = pathlib.Path(__file__).resolve().parents[1]
SDK = ROOT / "tools" / "spike2_emu" / "modes" / "sdk"
RUNTIME = SDK / "pad_mode_runtime.c"

STAT = ("cpu  4705 150 1120 16250 520 0 30 0 0 0\ncpu0 1000 50 300 4000 100 0 10 0 0 0\n"
        "cpu1 1200 30 280 4100 140 0 5 0 0 0\nintr 1234\nctxt 99\n")
SELF = "812 (game (main)) S 1 812 812 0 -1 4194560 1200 0 3 0 4321 765 0 0 20 0 9 0 300 1000000 2000\n"
MEMINFO = "MemTotal:        1015636 kB\nMemFree:          402112 kB\nMemAvailable:     611204 kB\nBuffers: 1 kB\n"
DISKSTATS = ("   1       0 ram0 0 0 0 0 0 0 0 0 0 0 0\n"
             " 179       0 mmcblk0 9000 10 720000 5000 3100 200 48800 9000 0 7000 14000\n"
             " 179       1 mmcblk0p1 10 0 80 1 5 0 4000 1 0 2 2\n"
             " 179      32 mmcblk0boot0 1 0 8 0 0 0 0 0 0 0 0\n")
WIRELESS = ("Inter-| sta-|   Quality        |   Discarded packets\n face | tus | link level noise |  nwid  crypt\n"
            " wlan0: 0000   54.  -56.  -256        0      0      0      0     35        0\n")
WIRELESS_BYTE = " wlan0: 0000   54.  200.  -256        0      0      0      0     35        0\n"
MOUNTS = ("rootfs / rootfs rw 0 0\n/dev/root / ext4 ro,relatime 0 0\nproc /proc proc rw 0 0\n"
          "/dev/mmcblk0p3 /games ext4 rw 0 0\n/dev/mmcblk0p4 /dump ext4 rw 0 0\n/dev/mmcblk0p4 /dump ext4 rw 0 0\n"
          "tmpfs /run tmpfs rw 0 0\n")

MAIN = r"""
#include <stdio.h>
@FNS@
int main(void)
{
    unsigned long long total, idle;
    unsigned cores = hl_cpu(@STAT@, &total, &idle);
    char mnt[8][24];
    int n, i;
    printf("cpu %u %llu %llu\n", cores, total, idle);
    printf("self %llu\n", hl_self_cpu(@SELF@));
    printf("mem %ld %ld %ld %ld\n", hl_key(@MEM@, "MemTotal:"), hl_key(@MEM@, "MemFree:"),
           hl_key(@MEM@, "MemAvailable:"), hl_key(@MEM@, "SwapFree:"));
    printf("load %u %u\n", hl_load("1.07 0.80 0.52 2/90 812\n"), hl_load("12.5 1 1 1/1 1\n"));
    printf("wr %llu %d\n", hl_card_writes(@DISK@), hl_card_writes("   1 0 ram0 0 0 0 0 0 0 0 0\n") == ~0ull);
    printf("wifi %d %d %d\n", hl_wifi_level(@WIFI@), hl_wifi_level(@WIFI2@), hl_wifi_level("nothing\n"));
    n = hl_mounts(@MOUNTS@, mnt, 8);
    printf("mounts %d", n);
    for (i = 0; i < n; i++) printf(" %s", mnt[i]);
    printf("\n");
    return 0;
}
"""


def _c(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def _run(tmp_path):
    src = RUNTIME.read_text(encoding="utf-8")
    fns = "\n".join(R._lift(src, sig) for sig in (
        "static int str_eq(const char *a, const char *b)",
        "static void str_copy(char *dst, unsigned cap, const char *src, unsigned n)",
        "static unsigned long long hl_num(const char **p)",
        "static const char *hl_at(const char *b, const char *key)",
        "static unsigned hl_cpu(const char *b, unsigned long long *total, unsigned long long *idle)",
        "static unsigned long long hl_self_cpu(const char *b)",
        "static long hl_key(const char *b, const char *key)",
        "static unsigned hl_load(const char *b)",
        "static unsigned long long hl_card_writes(const char *b)",
        "static int hl_wifi_level(const char *b)",
        "static int hl_mounts(const char *b, char out[][24], int cap)"))
    code = MAIN.replace("@FNS@", fns)
    for k, v in (("@STAT@", STAT), ("@SELF@", SELF), ("@MEM@", MEMINFO), ("@DISK@", DISKSTATS),
                 ("@WIFI2@", WIRELESS_BYTE), ("@WIFI@", WIRELESS), ("@MOUNTS@", MOUNTS)):
        code = code.replace(k, _c(v))
    return dict(l.split(" ", 1) for l in R._host_run(tmp_path, code).splitlines())


def test_the_machine_readers_on_real_answers(tmp_path):
    out = _run(tmp_path)
    assert out["cpu"] == "2 %d %d" % (4705 + 150 + 1120 + 16250 + 520 + 0 + 30 + 0, 16250 + 520)
    assert out["self"] == str(4321 + 765)          # utime + stime, past a name holding a space and a ')'
    assert out["mem"] == "1015636 402112 611204 -1"
    assert out["load"] == "107 1250"
    assert out["wr"] == "24400 1"                  # the whole card's written sectors / 2; no card: unknown
    assert out["wifi"] == "-56 -56 0"              # dBm, or the unsigned byte a driver gives
    assert out["mounts"] == "3 / /games /dump"     # the card's partitions once each, no tmpfs


SAMPLE = [
    "# pad_health 1 start 1796179082 godzilla_pro 1.16 cores=4 memtotal=1015636",
    "s 1796179133 up=6080 load=107 cpu=510 game=342 free=402112 avail=611204 rss=852216 rss0=736476 temp=61500 "
    "wr=24400 wifi=-56 drops=2 frame=16700/86403/598 slow=16 tick=16748/75468/604 late=12 xrun=3 pad=27903 "
    "self=2093 games=4 balls=11 ballms=95000 sw=812 disk=/games:1843200/3145728",
    "m 1796179133 calls=604 us=2723804 max=6099 over=3309 refused=1 logs=6 heap=0 name=burn test",
    "m 1796179133 calls=604 us=1557 max=34 over=0 refused=0 logs=0 heap=56760 name=leak_test",
]


def test_the_sample_parses_and_a_mode_name_keeps_its_spaces():
    sample, modes = mc.parse_health(SAMPLE)
    assert sample["cpu"] == "510" and sample["disk"] == "/games:1843200/3145728"
    assert [m["name"] for m in modes] == ["burn test", "leak_test"]
    assert modes[1]["heap"] == "56760"


def test_the_rows_say_the_numbers_in_words():
    rows = dict(mc.health_rows(SAMPLE))
    assert rows["Processor"] == "51% busy, the game 34% of it, load 1.07"
    assert rows["Processor temperature"] == "62 °C"
    assert rows["Memory"] == "596.9 MB free, the game uses 832.2 MB (113.0 MB more than at its first sample)"
    assert rows["Display"].startswith("60 frames a second, the longest 86.4 ms. 16 frames over 50 ms")
    assert rows["Game tick"].endswith("12 late ticks since the game started.")
    assert rows["Sound"] == "3 underruns since the game started"
    assert rows["Written to the card"] == "23.8 MB since the machine was switched on"
    assert rows["Wi-Fi drop-outs"] == "2 drop-outs since the game started"
    assert rows["Games since switched on"] == "4 games started, 11 balls played, 1 min 35 s a ball on average"
    burn, leak = rows["Each mode's cost"]
    assert burn.startswith("burn test: 4.5 ms a call on average, the longest 6.1 ms, 3309 calls over 2 ms")
    assert "1 start refused" in burn and "6 log lines in 10 s" in burn
    assert leak.endswith("keeps 55.4 KB of memory")
    assert rows["Taking these numbers"] == "costs 0.02% of the processor"


def test_a_number_the_machine_does_not_give_is_left_out():
    rows = dict(mc.health_rows([SAMPLE[1].replace("temp=61500", "temp=-").replace("game=342", "game=-")
                                .replace("wr=24400", "wr=-").replace("frame=16700/86403/598", "frame=-")]))
    assert "Processor temperature" not in rows and "Written to the card" not in rows and "Display" not in rows
    assert rows["Processor"] == "51% busy, load 1.07"
    assert mc.health_rows([]) == []


def test_the_status_reads_the_latest_sample_and_shows_its_rows():
    assert "/run/pad-health.now" in mc.STATUS
    text = "game godzilla_pro-1_16_0/godzilla_pro\n" + "".join("health %s\n" % l for l in SAMPLE)
    rows = mc.parse_status(text)
    names = [r[0] for r in rows]
    assert "Processor" in names and "Each mode's cost" in names
    assert names.index("Processor") < names.index("From PAD on this card")


def test_grab_logs_takes_the_ring_and_the_latest():
    for f in ("/dump/pad_health", "/dump/pad_health.1", "/run/pad-health.now"):
        assert f in mc.LOG_LIST
    assert "dump/pad_health" in mc.README


def test_every_mode_callback_is_timed_under_its_name():
    src = RUNTIME.read_text(encoding="utf-8")
    assert len(re.findall(r"HL_CB\(", src)) >= 8                     # the macro and its 7 sites
    unwrapped = [ln for ln in src.splitlines()
                 if re.search(r"\b(m|order\[i\])->(init|tick|ball_end|shot|event)\(", ln) and "HL_CB" not in ln]
    assert unwrapped == [], unwrapped
    assert "void pm_as(const struct pm_mode *m) { if (m) current = m, hl_as(m); }" in src
    assert re.search(r"void pm_log\(const char \*fmt, \.\.\.\)[^}]*hl_log_note\(\)", src, re.S)


def test_the_card_is_written_once_a_minute_at_most():
    src = RUNTIME.read_text(encoding="utf-8")
    every = int(re.search(r"#define HL_EVERY_MS (\d+)u", src).group(1))
    flush = int(re.search(r"#define HL_FLUSH (\d+)u", src).group(1))
    assert every * flush >= 60000
    assert re.search(r'#define HL_NOW "/run/', src)                  # every sample goes to RAM only
    assert src.count("open(HL_FILE") == 2                             # the minute's write (and its rotation)
    assert "if (++hl_samples % HL_FLUSH == 0) hl_flush();" in src


def test_a_mode_calling_malloc_is_still_refused():
    """The runtime has its own malloc now (it counts each mode's allocations), so the rule is checked on each mode's
    own code on Spike 2 as well as Spike 3."""
    sh = (SDK / "build_mode.sh").read_text(encoding="utf-8")
    assert 'if [ -n "${RUNTIME:-}" ]; then' in sh
    # PAD-2277: read from the modes' own objects, the runtime's (the first linked) left out
    assert 'ruled=$("$NM" --undefined-only "${linked[@]:1}"' in sh


# PAD-1802: the flight recorder's coil, switch and fault counts in the health sample
REC_C = ROOT / "pinball_decryptor" / "resources" / "remote" / "pad-rec.c"


def _fields(src, name):
    body = re.search(r"struct %s \{(.*?)\};" % name, src, re.S).group(1)
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    return re.findall(r"(\w+)(?:\[\d+\])?\s*[,;]", re.sub(r"\b(u32|unsigned)\b", "", body))


def test_the_runtime_and_the_recorder_agree_on_the_counts():
    rt = _fields(RUNTIME.read_text(encoding="utf-8"), "hl_rec_counts")
    rec = _fields(REC_C.read_text(encoding="utf-8"), "pad_rec_counts")
    assert rt == rec and rt[0] == "size" and "top_id" in rt


def test_the_recorder_counts_become_rows():
    line = ("s 1700000000 up=60 coils=40/120/3 coil=9.5:12,8.3:9 edges=812 faults=2/5 rec=0/0/0/88 bus=300 "
            "disk=/:1/2")
    rows = dict(mc.parse_status("health %s\n" % line))
    assert rows["Coils"].startswith("160 fires since the game started. Fired most:")   # PAD-1820: 40 + 120 by rule
    assert rows["Coils"].endswith("flippers, slingshots and pop bumpers, are not counted.")
    assert "board 9 coil 5 (12), board 8 coil 3 (9)" in rows["Coils"]
    assert rows["Switch changes"] == "812 since the game started"
    assert rows["Board faults"] == "2 board faults and 5 resent commands since the game started"
    assert rows["Flight recorder"] == "Nothing missed"


def test_without_the_recorder_there_are_no_coil_rows():
    rows = dict(mc.parse_status("health s 1700000000 up=60 coils=- coil=- edges=- faults=- rec=- bus=- disk=-\n"))
    assert "Coils" not in rows and "Flight recorder" not in rows


def test_a_card_without_modes_shows_the_recorder_status_file():
    assert "/run/pad-rec.now" in mc.STATUS
    text = ("rec format 1\nrec lost_bytes 2048\nrec dropped_records 1\nrec coil_fires 7\nrec coil_rules 0\n"
            "rec coil_offs 0\nrec switch_edges 3\nrec faults 0\nrec retries 0\nrec coil_top 4.1:7\n")
    rows = dict(mc.parse_status(text))
    assert rows["Coils"] == ("7 fires since the game started. Fired most: board 4 coil 1 (7). Coils a switch fires on "
                             "its own, like the flippers, slingshots and pop bumpers, are not counted.")
    assert rows["Board faults"] == "None since the game started"
    assert rows["Flight recorder"] == "Missed 2.0 KB of board traffic and 1 record"


def test_the_health_line_carries_the_recorder_fields():
    src = RUNTIME.read_text(encoding="utf-8")
    assert 'dlsym((void *)0, "pad_rec_counts")' in src
    assert " coils=- coil=- edges=- faults=- rec=- bus=-" in src


def test_the_nvram_chip_copy_hands_the_game_calls_on_through_the_recorder():
    """PAD-1802: the runtime re-points the game's open, read, write and close (PAD-1808). Handing them on with
    RTLD_NEXT skipped the recorder, which comes first in LD_PRELOAD, so with modes on it saw no bus at all."""
    rec = REC_C.read_text(encoding="utf-8")
    for sym in ("open", "open64", "close", "write", "read"):
        assert 'alias("%s"))) ' % sym in rec and " pad_rec_%s(" % sym in rec
    src = RUNTIME.read_text(encoding="utf-8")
    body = src[src.index("static void *chip_slot("):]
    body = body[:body.index("\n}")]
    assert '"pad_rec_"' in body and body.index("dlsym((void *)0, rec)") < body.index("RTLD_NEXT")


def test_the_recorder_rows_come_before_what_sampling_costs():
    text = "".join("health %s\n" % l for l in SAMPLE).replace(" disk=", " coils=3/0/1 coil=9.5:3 edges=4 faults=0/0 "
                                                                    "rec=0/0/0/1 bus=2 disk=")
    names = [r[0] for r in mc.parse_status(text)]
    assert "Coils" in names and names.index("Coils") < names.index("Taking these numbers")


# PAD-1819: "23860 min 55 s a ball" - one ball timed at -1 ms wrapped the 32-bit total, 3 balls averaged 2^32/3 ms
BALLS_MAIN = r"""
#include <stdio.h>
static unsigned long fake_ms;
static unsigned fired[3];
static unsigned long pm_ms(void) { return fake_ms; }
static int pm_event(const char *name) { return name[0] == 'g' ? 0 : name[5] == 's' ? 1 : 2; }
static unsigned event_count(int id) { return fired[id]; }
static int hl_ev_gs = -2, hl_ev_bs, hl_ev_be;
@STATE@
@FN@
static void at(unsigned long ms, int game, int start, int end)
{
    fake_ms = ms, fired[0] += game, fired[1] += start, fired[2] += end;
    hl_games_tick();
}
int main(void)
{
    at(1000, 1, 1, 1);          /* a ball that starts and ends in one tick, on an even clock */
    at(2000, 0, 1, 0);          /* a ball of 30 s */
    at(32000, 0, 0, 1);
    at(40000, 0, 1, 0);         /* its end and the next ball's start in one tick */
    at(70000, 0, 1, 1);
    at(100000, 0, 0, 1);
    at(110000, 0, 1, 0);        /* a ball whose end never came, then a new game */
    at(200000, 1, 1, 0);
    at(230000, 0, 0, 1);
    printf("%u %u\n", hl_balls, hl_ball_ms);
    return 0;
}
"""


def test_a_ball_is_never_timed_below_nothing(tmp_path):
    src = RUNTIME.read_text(encoding="utf-8")
    state = "\n".join(ln for ln in src.splitlines()
                      if ln.startswith(("static unsigned hl_gs_seen", "static unsigned hl_bs_seen", "static int hl_ball_on")))
    code = BALLS_MAIN.replace("@STATE@", state).replace("@FN@", R._lift(src, "static void hl_games_tick(void)"))
    assert R._host_run(tmp_path, code).split() == ["4", "120000"]      # 30 s each; the one-tick ball is not counted


def test_a_wrapped_ball_total_from_an_older_card_gives_no_average():
    rows = dict(mc.health_rows([SAMPLE[1].replace("games=4 balls=11 ballms=95000", "games=1 balls=3 ballms=1431655765")]))
    assert rows["Games since switched on"] == "1 game started, 3 balls played"


# PAD-1820: the no-modes fallback on the rig. Godzilla LE 1.16 with the flight recorder and no mode library
# (LD_PRELOAD=/run/pad-rec.so:/lib/hwshim.so), the app's STATUS script run inside the game's root with the card's
# own shell after a game and six slingshot presses. This is what it answered (no health lines: no runtime). The
# emulator's own coil counters read 25 fires, 49 offs, 1 by rule at the flush, the same as the recorder.
RIG_NO_MODES = """game godzilla_le/game
system SPIKE v2.7.0
up 54294
rec format 1
rec ms 205425
rec bus_bytes 3707440
rec lost_bytes 0
rec dropped_records 0
rec throttled 53544
rec copy_us 5997487
rec thread_us 578960
rec written_bytes 26464
rec writes 4
rec coil_fires 25
rec coil_rules 1
rec coil_offs 49
rec switch_edges 95
rec faults 0
rec retries 0
rec coil_top 1.0:4,8.1:3,1.2:2,8.4:2,9.2:2
"""


def test_the_rig_without_modes_shows_the_recorder_totals():
    rows = dict(mc.parse_status(RIG_NO_MODES))
    assert rows["Coils"] == ("26 fires since the game started. Fired most: board 1 coil 0 (4), board 8 coil 1 (3), "
                             "board 1 coil 2 (2), board 8 coil 4 (2), board 9 coil 2 (2). Coils a switch fires on its "
                             "own, like the flippers, slingshots and pop bumpers, are not counted.")
    assert rows["Switch changes"] == "95 since the game started"
    assert rows["Board faults"] == "None since the game started"
    assert rows["Flight recorder"] == "Nothing missed"
