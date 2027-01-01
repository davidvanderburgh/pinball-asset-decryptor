"""Score relay for the score feed on Stern Spike 1 and Stern SAM machines.

The machine sends one line of JSON after each game out of a serial port. This program listens to that line and
posts it to your server. With one more wire on a Spike 1 it also passes back the players' names and handicaps, which the app
answers with. The same file runs on an ESP32 or an ESP8266 with MicroPython (save it there as main.py) and on
a Raspberry Pi or a PC with Python 3. README.md, beside this file, has the parts and the wiring.
"""
import json
import socket
import sys
import time

# ---- your settings ---------------------------------------------------------------------------------------------------
URL = "http://192.168.1.50:8080/scores"     # your server's address

# ESP32 or ESP8266 only
WIFI_NAME = ""
WIFI_PASSWORD = ""

# ESP32 only (an ESP8266 always listens on GPIO 13, marked D7)
RX_PIN = 16                                 # the pin the adapter's TX goes to
TX_PIN = 17                                 # the pin that goes to the adapter's RX, for names and handicaps

# Raspberry Pi or PC only
PORT = "/dev/serial0"                       # Windows: "COM3" or so (needs: pip install pyserial)
# ----------------------------------------------------------------------------------------------------------------------

BAUD = 115200                               # the machine's speed: 115200 for Spike 1, 57600 for SAM
LINE_MAX = 2048                             # longer than any report: noise is dropped, never kept
LIVE = ("game_start", "mode_start", "mode_result", "mode_end", "score", "game_end")   # what happens in a game: old news if it waits
KEEP = 20                                   # reports kept while the server is away; the oldest goes first
RETRY_S = 10
TIMEOUT_S = 5
ANSWER_MAX = 2048                           # the longest answer with names in it


def report_in(line):
    """True when *line* (bytes) is a whole report of the machine's."""
    try:
        got = json.loads(line.decode())
    except (ValueError, UnicodeError):
        return False
    return isinstance(got, dict) and got.get("source") == "PAD score feed" and isinstance(got.get("scores"), list)


def is_live(line):
    """True when *line* is about a game being played, not a report of a finished one."""
    return json.loads(line.decode()).get("event") in LIVE


def hears(line):
    """How the machine that sent *line* hears: None when it cannot (a SAM, or a card without this), "" when nothing reached
    it yet, "names", or "levels" when its card has the Handicap option too."""
    got = json.loads(line.decode()).get("hears")
    return got if got in ("", "names", "levels") else None


def crc16(data):
    """CRC-16 (CCITT, from FFFF), as the machine's tools/padvm/s1/s1_names.h works it out."""
    c = 0xFFFF
    for b in data:
        c ^= b << 8
        for _ in range(8):
            c = ((c << 1) ^ 0x1021 if c & 0x8000 else c << 1) & 0xFFFF
    return c


def names_line(answer=b""):
    """What the machine is told of the app's *answer* to its post: ``PAD1|rev|levels|name|name|name|name|CRC``. An answer with
    no names makes the line that says there are none."""
    try:
        got = json.loads(answer.decode())
    except (ValueError, UnicodeError):
        got = None
    got = got if isinstance(got, dict) else {}
    show, levels, rev = got.get("show"), got.get("levels"), got.get("rev")
    show = show if isinstance(show, list) else []
    levels = levels if isinstance(levels, list) else []
    names, by = [], []
    for i in range(4):
        name = show[i] if i < len(show) and isinstance(show[i], str) else ""
        names.append("".join([c for c in name if " " <= c <= "~" and c != "|"])[:24].strip())
        level = levels[i] if i < len(levels) and isinstance(levels[i], int) else 0
        by.append("%d" % max(-3, min(3, level)))
    rev = rev if isinstance(rev, int) and 0 < rev < 2 ** 31 and any(names) else 0
    line = ("PAD1|%d|%s|%s|" % (rev, ",".join(by) if rev else "0,0,0,0", "|".join(names))).encode()
    return b"\n" + line + ("%04X\n" % crc16(line)).encode()


def split_url(url):
    """``http://host:port/path`` as (host, port, path)."""
    if not url.startswith("http://"):
        raise ValueError("URL must start with http://")
    # split, not partition: an ESP8266's MicroPython has no partition
    host, path = (url[7:].split("/", 1) + [""])[:2]
    host, port = (host.split(":", 1) + ["80"])[:2]
    return host, int(port), "/" + path


ASK = {"names": "X-PAD-Names: plain\r\n", "levels": "X-PAD-Names: plain\r\nX-PAD-Levels: 1\r\n"}     # as the other makers' feeds


def body_of(s, got):
    """The rest of an answer that began with *got*: its body, b"" when there is none or it does not come whole."""
    try:
        while b"\r\n\r\n" not in got:
            more = s.recv(256)
            if not more or len(got) > ANSWER_MAX:
                return b""
            got += more
        head, body = got.split(b"\r\n\r\n", 1)
        size = 0
        for line in head.lower().split(b"\r\n"):
            if line.startswith(b"content-length:"):
                size = int(line[15:].strip())
        if not 0 < size <= ANSWER_MAX:
            return b""
        while len(body) < size:
            more = s.recv(256)
            if not more:
                return b""
            body += more
        return body[:size]
    except (OSError, ValueError):
        return b""                          # the report was taken: it is not sent again for this


def post(url, body, hear=""):
    """Post *body* (bytes); True when the server answered with a 2xx status. *hear*: the machine takes "names", or "levels"
    with them, and the answer's body comes back in place of True (b"" when there is none)."""
    host, port, path = split_url(url)
    s = socket.socket()
    try:
        s.settimeout(TIMEOUT_S)
        s.connect(socket.getaddrinfo(host, port)[0][-1])
        out = ("POST %s HTTP/1.0\r\nHost: %s:%d\r\nUser-Agent: PAD-score-feed\r\nContent-Type: application/json\r\n"
               "%sContent-Length: %d\r\nConnection: close\r\n\r\n"
               % (path, host, port, ASK.get(hear, ""), len(body))).encode() + body
        while out:
            out = out[s.send(out):]
        head = b""
        while b"\n" not in head and len(head) < 256:
            got = s.recv(64)
            if not got:
                break
            head += got
        words = head.split(b"\n")[0].split()
        ok = len(words) > 1 and words[0].startswith(b"HTTP/") and words[1][:1] == b"2" and len(words[1]) == 3
        return body_of(s, head) if ok and hear else ok
    finally:
        s.close()


class Relay:
    """Takes the port's bytes, keeps the reports in them, and posts them in order."""

    def __init__(self, url, post=post, say=print, tell=None):
        """*tell*: writes bytes to the machine; a wire that is not there takes them too, and nobody hears."""
        self.url, self.post, self.say, self.tell = url, post, say, tell
        self.buf, self.waiting, self.next_try = b"", [], 0

    def take(self, data):
        self.buf += data
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            line = line[max(line.find(b"{"), 0):].strip()
            if not line:
                continue
            if not report_in(line):
                self.say("ignored a line that is not a whole report")
                continue
            self.say("got a report: %s" % line.decode())
            if self.tell and hears(line) == "":
                self.tell(names_line())     # its next line says whether this got there
            self.waiting.append(line)
            if len(self.waiting) > KEEP:
                self.waiting.pop(0)
                self.say("too many reports are waiting: the oldest was dropped")
        # a report starts with a brace: what comes before it is noise (some machines make it at power-on)
        self.buf = self.buf[self.buf.find(b"{"):] if b"{" in self.buf else b""
        if len(self.buf) > LINE_MAX:
            self.buf = b""

    def step(self, now):
        """Post the oldest report when it is time to; True when the server took it."""
        if now < self.next_try:
            self.waiting = [line for line in self.waiting if not is_live(line)]
        if not self.waiting or now < self.next_try:
            return False
        why = "the server did not accept it"
        try:
            hear = hears(self.waiting[0]) if self.tell else None
            if hear:
                answer = self.post(self.url, self.waiting[0], hear)
                ok = answer is not False
                if ok:
                    self.tell(names_line(answer))
            else:
                ok = self.post(self.url, self.waiting[0])
        except (OSError, ValueError) as e:
            ok, why = False, str(e)
        if ok:
            self.waiting.pop(0)
            self.next_try = 0
            self.say("sent to %s" % self.url)
            return True
        self.next_try = now + RETRY_S
        self.waiting = [line for line in self.waiting if not is_live(line)]
        self.say("not sent, trying again in %d s: %s" % (RETRY_S, why))
        return False


# ---- the ports -------------------------------------------------------------------------------------------------------
def join_wifi():
    """The function that keeps a board on the Wi-Fi; it returns True while the board is on it."""
    import network
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    said = [None, 0]

    def online():
        if wlan.isconnected():
            if said[0] is not True:
                said[0] = True
                print("on the Wi-Fi, address", wlan.ifconfig()[0])
            return True
        if said[0] is not False or time.time() >= said[1]:
            said[0], said[1] = False, time.time() + 20
            print("joining the Wi-Fi", WIFI_NAME)
            try:
                wlan.disconnect()
                wlan.connect(WIFI_NAME, WIFI_PASSWORD)
            except OSError as e:
                print("the Wi-Fi did not start:", e)
        return False
    return online


def open_esp32():
    """``(read, write, online, light)`` of an ESP32."""
    import machine
    online = join_wifi()
    uart = machine.UART(1, baudrate=BAUD, rx=RX_PIN, tx=TX_PIN, rxbuf=4 * LINE_MAX)
    return (lambda: uart.read() or b""), uart.write, online, (lambda _well: None)


def open_esp8266():
    """``(read, write, online, light)`` of an ESP8266. It sends from GPIO 15, marked D8.

    Its only port that can receive is the one its USB plug and Thonny use. The port moves to GPIO 13 here, away from the
    board's own USB chip, so nothing printed after that is seen: the blue light says how it goes instead."""
    import machine
    import os
    online = join_wifi()
    print("Thonny loses the board in 5 seconds. Press Stop (Ctrl+C) now to keep it.")
    time.sleep(5)
    os.dupterm(None, 1)
    uart = machine.UART(0, baudrate=BAUD, tx=machine.Pin(15), rx=machine.Pin(13), rxbuf=LINE_MAX)
    led = machine.Pin(2, machine.Pin.OUT)

    def light(well):
        led.value(0 if well else 1 - led.value())       # 0 is lit
    return (lambda: uart.read() or b""), uart.write, online, light


def open_computer():
    """``(read, write, online, light)`` of a Raspberry Pi or a PC."""
    try:
        import serial
    except ImportError:
        serial = None
    if serial:
        port = serial.Serial(PORT, BAUD, timeout=0, write_timeout=1)

        def send(data):
            try:
                port.write(data)
            except serial.SerialException:
                pass                        # names are an extra: the scores go on
        return (lambda: port.read(4096)), send, (lambda: True), (lambda _well: None)
    try:
        import os
        import termios
        import tty
    except ImportError:
        raise SystemExit("This needs pyserial: pip install pyserial")
    fd = os.open(PORT, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    tty.setraw(fd)
    mode = termios.tcgetattr(fd)
    mode[2] = (mode[2] | termios.CLOCAL | termios.CREAD) & ~getattr(termios, "CRTSCTS", 0)
    mode[4] = mode[5] = getattr(termios, "B%d" % BAUD)
    termios.tcsetattr(fd, termios.TCSANOW, mode)

    def read():
        try:
            return os.read(fd, 4096)
        except BlockingIOError:
            return b""

    def write(data):
        try:
            os.write(fd, data)
        except OSError:
            pass                            # names are an extra: the scores go on
    return read, write, (lambda: True), (lambda _well: None)


def main():
    split_url(URL)
    if sys.platform == "esp8266":
        read, write, online, light = open_esp8266()
    elif sys.implementation.name == "micropython":
        read, write, online, light = open_esp32()
    else:
        read, write, online, light = open_computer()
    relay = Relay(URL, tell=write)
    print("score relay ready, sending to", URL)
    while True:
        relay.take(read())
        up = online()
        if up:
            relay.step(time.time())
        light(up and not relay.waiting)
        time.sleep(0.1)


if __name__ == "__main__":
    main()
