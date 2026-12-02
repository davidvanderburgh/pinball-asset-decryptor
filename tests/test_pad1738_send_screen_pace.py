"""PAD-1738 (David: "i want the screen on the pinball machine while it's updating to show more than just percentage.
ETA, speed, connection type (5GHz , 2.4GHz) etc. so we have confidence it is moving well"): the machine's screen
during a Send says the time left, the amount, the speed, the Wi-Fi band and signal (or wired), read from the
current link, never a scan.  PAD-1782 put it all on one page that never changes shape, with a progress bar and a
spinner."""
from pinball_decryptor.core import remote_send as R

GB = 1 << 30
MB = 1 << 20


def lines(text):
    return [text[i:i + 16].strip() for i in range(0, 64, 16)]


def rows(text):
    """The four lines as the machine shows them, sixteen wide."""
    return [text[i:i + 16].ljust(16) for i in range(0, 64, 16)]


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def steady(clock, pace, total, rate, seconds, kind="RECEIVING"):
    """A Send moving *rate* bytes a second for *seconds*, counted every second; returns the bytes done."""
    done = 0
    for _ in range(int(seconds)):
        pace.add(done, total, kind)
        clock.t += 1
        done += rate
    pace.add(done, total, kind)
    return done


def test_the_band_comes_from_wpa_supplicants_current_link():
    link = R.parse_link("dev=wlan0\nwifi=1\nRSSI=-52\nLINKSPEED=433\nNOISE=9999\nFREQUENCY=5180\nfreq=5180\n")
    assert link == {"kind": "wifi", "mhz": 5180, "dbm": -52, "mbit": 0}
    assert R.link_words(link) == "5G 96%"                  # PAD-1782: band and signal on one line
    two = R.parse_link("dev=wlan0\nwifi=1\nfreq=2437\n")
    assert R.link_words(two) == "WIFI 2.4G"               # no signal said: the band alone
    assert R.link_words(R.parse_link("wifi=1\nfreq=2437\nRSSI=-60\n")) == "2.4G 80%"


def test_iw_iwconfig_and_proc_net_wireless_answer_when_wpa_cli_does_not():
    assert R.parse_link("wifi=1\n\tfreq: 5745\n\tsignal: -67 dBm\n") == {
        "kind": "wifi", "mhz": 5745, "dbm": -67, "mbit": 0}
    assert R.parse_link("wifi=1\nFrequency:2.412 GHz\nSignal level=-71\n")["mhz"] == 2412
    assert R.parse_link("wifi=1\nlevel=-60.\n")["dbm"] == -60
    assert R.parse_link("wifi=1\nlevel=0.\n")["dbm"] is None          # a driver's "not known"
    assert R.link_words(R.parse_link("wifi=1\nfreq=5955\n")) == "WIFI 6G"
    assert R.link_words(R.parse_link("wifi=1\n")) == "WIFI"
    assert R.link_words(R.parse_link("wifi=1\nRSSI=-70\n")) == "WIFI 60%"


def test_a_wired_machine_and_a_silent_probe():
    wired = R.parse_link("dev=eth0\nwired=100\n")
    assert R.link_words(wired) == "LAN 100M" and R.link_words(R.parse_link("wired=1000\n")) == "LAN 1G"
    assert R.link_words(R.parse_link("dev=eth0\nwired=\n")) == "LAN"
    assert R.link_words(R.parse_link("")) == "LINK OK" == R.link_words({})


def test_the_probe_never_scans():
    """David's rule: never scan Wi-Fi over a remote shell."""
    probe = R.LINK_PROBE
    assert "scan" not in probe and "nmcli" not in probe
    for asked in ("signal_poll", "status", "iw dev $dev link", "/proc/net/wireless", "SSH_CONNECTION"):
        assert asked in probe


def test_speed_and_time_left_from_the_counts():
    c = Clock()
    p = R.SendPace(clock=c)
    p.add(0, 23 * GB, "RECEIVING")
    c.t += 2
    p.add(8 * MB, 23 * GB, "RECEIVING")
    assert p.eta_words() == "ETA --" and p.speed_words() == "--MB/S"
    done = steady(c, p, 23 * GB, 4 * MB, 300)
    assert p.speed_words() == "4.0MB/S"
    left = (23 * GB - done) / (4 * MB)
    assert abs(p.left() - left) / left < 0.05
    assert p.eta_words() == "ETA %dM" % round(left / 60)


def test_a_send_that_stops_moving_shows_its_speed_falling():
    c = Clock()
    p = R.SendPace(clock=c)
    steady(c, p, GB, 2 * MB, 60)
    c.t += 25                                              # nothing for 25 s
    assert p.speed_words() == "0KB/S"
    assert p.eta_words().startswith("ETA")                 # the last two minutes still say when
    c.t += 200
    assert p.eta_words() == "WAITING"


def test_a_new_phase_measures_again():
    c = Clock()
    p = R.SendPace(clock=c)
    steady(c, p, GB, MB, 30)
    p.add(0, 2 * GB, "UPDATING")
    assert p.speed_words() == "--MB/S"


def test_short_words():
    assert R._short_time(40) == "40 SEC" and R._short_time(3110) == "52 MIN" and R._short_time(4860) == "1H 21M"
    assert R._short_time(500 * 3600) == "99H+"
    assert R._short_rate(850 * 1024) == "850KB/S" and R._short_rate(150 * MB) == "150MB/S"
    assert R._short_rate(int(3.94 * MB)) == "3.9MB/S" and R._short_rate(5000 * MB) == "999MB/S"
    assert R._short_size(int(4.2 * GB), 23 * GB) == "4.2/23G"
    assert R._short_size(int(0.3 * GB), int(3.1 * GB)) == "0.3/3.1G"
    assert R._short_size(5 * MB, 300 * MB) == "5.0/300M"
    assert R._short_size(998 * GB, 999 * GB) == "998/999G"
    assert R._eta_time(45) == "45S" and R._eta_time(18 * 60) == "18M" and R._eta_time(99 * 60) == "99M"
    assert R._eta_time(100 * 60) == "2H" and R._eta_time(500 * 3600) == "99H"
    assert R.progress_bar(0) == "[----------]  0%" and R.progress_bar(42) == "[####------] 42%"
    assert R.progress_bar(100) == "[##########]100%"


def test_one_page_every_fact_in_a_fixed_place_and_the_spinner_turns():
    """PAD-1782: one page that never changes shape; every line sixteen wide, so nothing re-centres."""
    c = Clock()
    p = R.SendPace(clock=c)
    done = steady(c, p, 23 * GB, 4 * MB, 300)
    link = R.parse_link("wifi=1\nRSSI=-52\nFREQUENCY=5180\n")
    st = {"pct": 5, "what": "RECEIVING", "tick": 0, "done": done, "total": 23 * GB, "pace": p, "t0": 0.0,
          "link": link}
    text = R.send_screen(st)
    assert p.eta_words().startswith("ETA ")
    assert rows(text) == ["KEEP POWER ON  |", "[----------]  5%", "1.2/23G  4.0MB/S",
                          p.eta_words().ljust(7) + "   5G 96%"]
    spins = []
    for tick in range(5):
        st["tick"] = tick
        r = rows(R.send_screen(st))
        assert r[1:] == rows(text)[1:]                       # only the spinner moved
        spins.append(r[0][15])
    assert spins == ["|", "/", "-", "\\", "|"]


def test_checking_says_how_long_it_has_run_not_a_percentage():
    st = {"pct": 99, "what": "CHECKING", "tick": 2, "t0": 0.0, "link": R.parse_link("wired=1000\n")}
    assert rows(R.send_screen(st, now=250.0)) == ["KEEP POWER ON  -", "CHECKING FILES  ", "4 MIN SO FAR    ",
                                                    "          LAN 1G"]
    st["what"] = "STARTING"
    assert lines(R.send_screen(st, now=5.0))[1:3] == ["GETTING READY", "5 SEC SO FAR"]


def test_every_line_is_exactly_sixteen_characters():
    c = Clock()
    p = R.SendPace(clock=c)
    steady(c, p, 999 * GB, 150 * MB, 30)
    links = ("", "wifi=1\nfreq=2412\nRSSI=-30\n", "wifi=1\nfreq=2412\n", "wired=10000\n", "wired=100\n")
    for what in ("STARTING", "CHECKING", "RECEIVING", "UPDATING", "FINISHING", "WORKING"):
        for link in links:
            for tick in range(4):
                for pct in (0, 7, 100):
                    st = {"pct": pct, "what": what, "tick": tick, "done": 998 * GB, "total": 999 * GB, "pace": p,
                          "t0": 0.0, "link": R.parse_link(link)}
                    text = R.send_screen(st, now=99 * 3600.0)
                    assert len(text) <= 64
                    r = rows(text)
                    assert all(len(ln) == 16 for ln in r) and r[0].startswith("KEEP POWER ON")
                    assert all(ln.strip() for ln in r[:3])
                    assert len(text[48:].rstrip()) <= 16


class _Sh:
    """An SshMachine whose shell answers the link probe and records the rest."""

    def __init__(self, probe):
        self.ran, self.probe = [], probe

    def sh(self, cmd, check=True, timeout=None, stdin=None):
        self.ran.append(cmd)
        return 0, (self.probe if cmd == R.LINK_PROBE else "")


def test_the_machine_reads_its_link_and_a_failed_probe_says_link_ok():
    m = _Sh("dev=wlan0\nwifi=1\nfreq=5200\n")
    assert R.SshMachine._read_link(m)["mhz"] == 5200

    class Broken(_Sh):
        def sh(self, *a, **k):
            raise R.SendError("gone")
    assert R.link_words(R.SshMachine._read_link(Broken(""))) == "LINK OK"


def test_progress_feeds_the_pace():
    m = _Sh("")
    m._paused = True
    m._screen = {"pct": 0, "what": "STARTING", "tick": 0, "pace": R.SendPace(), "t0": 0.0, "link": {}}
    R.SshMachine.screen_progress(m, 5 * MB, 10 * MB, "Uploading game.bin")
    assert m._screen["what"] == "RECEIVING" and m._screen["done"] == 5 * MB and m._screen["total"] == 10 * MB
    assert m._screen["pace"].points[-1][1] == 5 * MB
