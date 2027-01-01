"""PAD-2717: a relay for Duel, so two machines on different networks can race each other.

    python -m pinball_decryptor.duel_relay [--port 28527] [--bind 0.0.0.0]
    python -m pinball_decryptor.duel_relay --check <host:port>      does the relay there pass packets on, and how fast

PAD has one of its own on the internet (``tools/duel_worker``); this is the same thing to run yourself, on any computer
both machines can reach (at home: with the port forwarded to it). Type its address in the Network tab's Duel card, on
both machines' projects.

Each machine opens ``ws://<host>/v1/duel/<CODE>?m=<its id>`` (sdk/duel_far.h). Machines with one code are in one room,
and each packet one sends goes to the others in it. The relay keeps nothing and writes no scores down. What is not one of Duel's
packets, or comes faster than a machine sends, ends that connection. Only Python's own library.
"""
import argparse
import asyncio
import base64
import hashlib
import re
import secrets
import socket
import sys
import time

PORT = 28527
PATH = re.compile(r"/v1/duel/([A-HJKMNP-Z2-9]{8})\?m=([0-9a-f]{16})")
PACKET = 96
MAGIC = b"PADDUEL"
ROOM_MAX = 8
LINES_MAX = 1000
RATE, BURST = 5.0, 20.0                         # packets a second; a machine sends 3 at most, and a few at once now and then
HELLO_S = 10
SILENT_S = 150                                  # a machine pings each 50 s
WAITING_MAX = 2048                              # bytes a slow machine may have waiting: past it the packet is not for it
GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def accept_key(key):
    return base64.b64encode(hashlib.sha1(key.encode("latin-1") + GUID).digest()).decode()


class Bucket:
    """RATE packets a second, BURST at once."""

    def __init__(self, now):
        self.left, self.at = BURST, now

    def take(self, now):
        self.left = min(BURST, self.left + (now - self.at) * RATE)
        self.at = now
        self.left -= 1
        return self.left >= 0


class Relay:
    def __init__(self, log=lambda text: None):
        self.rooms = {}                         # code -> {machine id: writer}
        self.lines = 0
        self.passed = 0
        self.log = log

    async def serve(self, host="0.0.0.0", port=PORT):
        return await asyncio.start_server(self._client, host, port, limit=8192)

    async def _client(self, reader, writer):
        self.lines += 1
        try:
            await self._line(reader, writer)
        except (OSError, EOFError, ValueError, asyncio.TimeoutError, asyncio.LimitOverrunError):
            pass                                # gone, silent, or no WebSocket: the line just ends
        finally:
            self.lines -= 1
            writer.close()

    async def _line(self, reader, writer):
        head = (await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), HELLO_S)).decode("latin-1").split("\r\n")
        words = head[0].split(" ")
        fields = {k.strip().lower(): v.strip() for k, _, v in (line.partition(":") for line in head[1:])}
        at = PATH.fullmatch(words[1]) if len(words) == 3 and words[0] == "GET" else None
        if not at:
            return self._refuse(writer, "404 Not Found", "This is a relay for Duel (PAD).")
        if fields.get("upgrade", "").lower() != "websocket" or not fields.get("sec-websocket-key"):
            return self._refuse(writer, "426 Upgrade Required", "Only a machine talks here.")
        code, me = at.groups()
        room = self.rooms.setdefault(code, {})
        if self.lines > LINES_MAX or (me not in room and len(room) >= ROOM_MAX):
            if not room:
                del self.rooms[code]
            return self._refuse(writer, "503 Service Unavailable", "This room is full.")
        if me in room:                          # its line died and it is back: the old one is nobody's
            room[me].close()
        room[me] = writer
        self.log("a machine joined (%d in its room)" % len(room))
        try:
            writer.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                          "Sec-WebSocket-Accept: %s\r\n\r\n" % accept_key(fields["sec-websocket-key"])).encode())
            await self._frames(reader, writer, room)
        finally:
            if room.get(me) is writer:
                del room[me]
                self.log("a machine left (%d in its room)" % len(room))
            if not room and self.rooms.get(code) is room:
                del self.rooms[code]

    @staticmethod
    def _refuse(writer, status, text):
        writer.write(("HTTP/1.1 %s\r\nContent-Type: text/plain\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s"
                      % (status, len(text), text)).encode())

    async def _frames(self, reader, writer, room):
        bucket = Bucket(time.monotonic())
        while True:
            first, size = await asyncio.wait_for(reader.readexactly(2), SILENT_S)
            if first & 0x70 or not first & 0x80 or not size & 0x80 or size & 0x7F > 125:
                raise ValueError("not a frame of a machine's")
            mask = await asyncio.wait_for(reader.readexactly(4), HELLO_S)
            body = bytes(b ^ mask[i & 3] for i, b in
                         enumerate(await asyncio.wait_for(reader.readexactly(size & 0x7F), HELLO_S)))
            op = first & 15
            if op == 8:
                return
            if not bucket.take(time.monotonic()):
                raise ValueError("too fast")
            if op == 9:
                self._put(writer, 10, body)
            elif op == 2:
                if len(body) != PACKET or not body.startswith(MAGIC):
                    raise ValueError("not a duel's packet")
                self.passed += 1
                for other in list(room.values()):
                    if other is not writer:
                        self._put(other, 2, body)
            elif op != 10:
                raise ValueError("not a duel's")

    @staticmethod
    def _put(writer, op, body):
        if not writer.is_closing() and writer.transport.get_write_buffer_size() <= WAITING_MAX:
            writer.write(bytes((0x80 | op, len(body))) + body)


async def _run(host, port):
    relay = Relay(lambda text: print(time.strftime("%H:%M:%S"), text, flush=True))
    server = await relay.serve(host, port)
    print("Duel relay on port %d. Stop it with Ctrl+C." % port, flush=True)
    async with server:
        await server.serve_forever()


def check(host, port, timeout=10):
    """Two pretend machines meet on the relay at *host*: the seconds a packet takes through it. OSError or ValueError
    when they do not."""
    code, lines = "".join(secrets.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(8)), []
    try:
        for me in (1, 2):
            s = socket.create_connection((host, port), timeout)
            lines.append(s)
            key = base64.b64encode(secrets.token_bytes(16)).decode()
            s.sendall(("GET /v1/duel/%s?m=%016x HTTP/1.1\r\nHost: %s\r\nUser-Agent: PAD-Duel/1\r\nUpgrade: websocket\r\n"
                       "Connection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: %s\r\n\r\n"
                       % (code, me, host if port == 80 else "%s:%d" % (host, port), key)).encode())
            head = b""
            while not head.endswith(b"\r\n\r\n"):
                c = s.recv(1)
                if not c or len(head) > 4096:
                    raise ValueError("no answer a relay gives")
                head += c
            if head.split(b" ")[1:2] != [b"101"]:
                raise ValueError("it answered: " + head.split(b"\r\n")[0].decode("latin-1"))
        packet = MAGIC + secrets.token_bytes(PACKET - len(MAGIC))
        began = time.perf_counter()
        lines[0].sendall(bytes((0x82, 0x80 | PACKET, 0, 0, 0, 0)) + packet)
        got = b""
        while len(got) < PACKET + 2:
            part = lines[1].recv(PACKET + 2 - len(got))
            if not part:
                raise ValueError("it hung up")
            got += part
        if got != bytes((0x82, PACKET)) + packet:
            raise ValueError("the packet came out changed")
        return time.perf_counter() - began
    finally:
        for s in lines:
            s.close()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="duel_relay", description="A relay for Duel: two machines race over the internet.")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--check", metavar="HOST:PORT", help="try the relay there instead of running one")
    args = ap.parse_args(argv)
    if args.check:
        host, _, port = args.check.rpartition(":")
        try:
            print("The relay works: a packet took %.0f ms through it." % (1000 * check(host, int(port))))
        except (OSError, ValueError) as exc:
            print("The relay does not work: %s" % exc, file=sys.stderr)
            return 1
        return 0
    try:
        asyncio.run(_run(args.bind, args.port))
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        print("The relay cannot use port %d: %s" % (args.port, exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
