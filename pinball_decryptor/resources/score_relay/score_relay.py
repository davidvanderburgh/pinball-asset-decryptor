"""Score relay for the score feed on Stern Spike 1 machines.

The machine sends one line of JSON after each game out of a USB serial adapter. This program listens to that line and
posts it to your server. The same file runs on an ESP32 with MicroPython (save it there as main.py) and on a Raspberry
Pi or a PC with Python 3. README.md, beside this file, has the parts and the wiring.
"""
import json
import socket
import sys
import time

# ---- your settings ---------------------------------------------------------------------------------------------------
URL = "http://192.168.1.50:8080/scores"     # your server's address

# ESP32 only
WIFI_NAME = ""
WIFI_PASSWORD = ""
RX_PIN = 16                                 # the pin the adapter's TX goes to
TX_PIN = 17                                 # not wired, but the board wants one named

# Raspberry Pi or PC only
PORT = "/dev/serial0"                       # Windows: "COM3" or so (needs: pip install pyserial)
# ----------------------------------------------------------------------------------------------------------------------

BAUD = 115200
LINE_MAX = 2048                             # longer than any report: noise is dropped, never kept
KEEP = 20                                   # reports kept while the server is away; the oldest goes first
RETRY_S = 10
TIMEOUT_S = 5


def report_in(line):
    """True when *line* (bytes) is a whole report of the machine's."""
    try:
        got = json.loads(line.decode())
    except (ValueError, UnicodeError):
        return False
    return isinstance(got, dict) and got.get("source") == "PAD score feed" and isinstance(got.get("scores"), list)


def split_url(url):
    """``http://host:port/path`` as (host, port, path)."""
    if not url.startswith("http://"):
        raise ValueError("URL must start with http://")
    host, slash, path = url[7:].partition("/")
    host, colon, port = host.partition(":")
    return host, int(port) if colon else 80, "/" + path


def post(url, body):
    """Post *body* (bytes); True when the server answered with a 2xx status."""
    host, port, path = split_url(url)
    s = socket.socket()
    try:
        s.settimeout(TIMEOUT_S)
        s.connect(socket.getaddrinfo(host, port)[0][-1])
        out = ("POST %s HTTP/1.0\r\nHost: %s:%d\r\nUser-Agent: PAD-score-feed\r\nContent-Type: application/json\r\n"
               "Content-Length: %d\r\nConnection: close\r\n\r\n" % (path, host, port, len(body))).encode() + body
        while out:
            out = out[s.send(out):]
        head = b""
        while b"\n" not in head and len(head) < 256:
            got = s.recv(64)
            if not got:
                break
            head += got
        words = head.split(b"\n")[0].split()
        return len(words) > 1 and words[0].startswith(b"HTTP/") and words[1][:1] == b"2" and len(words[1]) == 3
    finally:
        s.close()


class Relay:
    """Takes the port's bytes, keeps the reports in them, and posts them in order."""

    def __init__(self, url, post=post, say=print):
        self.url, self.post, self.say = url, post, say
        self.buf, self.waiting, self.next_try = b"", [], 0

    def take(self, data):
        self.buf += data
        while b"\n" in self.buf:
            line, _nl, self.buf = self.buf.partition(b"\n")
            line = line.strip()
            if not line:
                continue
            if not report_in(line):
                self.say("ignored a line that is not a whole report")
                continue
            self.say("got a report: %s" % line.decode())
            self.waiting.append(line)
            if len(self.waiting) > KEEP:
                self.waiting.pop(0)
                self.say("too many reports are waiting: the oldest was dropped")
        if len(self.buf) > LINE_MAX:
            self.buf = b""

    def step(self, now):
        """Post the oldest report when it is time to; True when the server took it."""
        if not self.waiting or now < self.next_try:
            return False
        try:
            ok, why = self.post(self.url, self.waiting[0]), "the server did not accept it"
        except (OSError, ValueError) as e:
            ok, why = False, str(e)
        if ok:
            self.waiting.pop(0)
            self.next_try = 0
            self.say("sent to %s" % self.url)
            return True
        self.next_try = now + RETRY_S
        self.say("not sent, trying again in %d s: %s" % (RETRY_S, why))
        return False


# ---- the ports -------------------------------------------------------------------------------------------------------
def open_esp32():
    """``(read, before_post)`` of an ESP32."""
    import machine
    import network
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    uart = machine.UART(1, baudrate=BAUD, rx=RX_PIN, tx=TX_PIN, rxbuf=4 * LINE_MAX)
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

    return (lambda: uart.read() or b""), online


def open_computer():
    """``(read, before_post)`` of a Raspberry Pi or a PC."""
    try:
        import serial
    except ImportError:
        serial = None
    if serial:
        port = serial.Serial(PORT, BAUD, timeout=0)
        return (lambda: port.read(4096)), (lambda: True)
    try:
        import os
        import termios
        import tty
    except ImportError:
        raise SystemExit("This needs pyserial: pip install pyserial")
    fd = os.open(PORT, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
    tty.setraw(fd)
    mode = termios.tcgetattr(fd)
    mode[2] = (mode[2] | termios.CLOCAL | termios.CREAD) & ~getattr(termios, "CRTSCTS", 0)
    mode[4] = mode[5] = termios.B115200
    termios.tcsetattr(fd, termios.TCSANOW, mode)

    def read():
        try:
            return os.read(fd, 4096)
        except BlockingIOError:
            return b""
    return read, lambda: True


def main():
    split_url(URL)
    read, online = open_esp32() if sys.implementation.name == "micropython" else open_computer()
    relay = Relay(URL)
    print("score relay ready, sending to", URL)
    while True:
        relay.take(read())
        if online():
            relay.step(time.time())
        time.sleep(0.1)


if __name__ == "__main__":
    main()
