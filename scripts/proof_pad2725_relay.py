"""PAD-2725 proof: gives each emulated machine an address of its own.

    python scripts/proof_pad2725_relay.py <app port> <listen address> <port>=<address> [<port>=<address> ...]

The app tells machines apart by where their posts come from, and two emulators on one computer post from the same
place. What arrives on <listen address>:<port> goes to the app on 127.0.0.1 from <address> (127.0.0.2, 127.0.0.3 ...),
byte for byte. PAD2725_POSTS=<file> also keeps every post there, a JSON line [seconds, address, post] each:
shot_pad2725.py plays them again."""
import json
import os
import socket
import sys
import threading
import time

POSTS = os.environ.get("PAD2725_POSTS")
START = time.time()


def keep(source, said):
    head, _, body = said.partition(b"\r\n\r\n")
    if POSTS and head.startswith(b"POST /scores"):
        with open(POSTS, "a", encoding="utf-8") as f:
            f.write(json.dumps([round(time.time() - START, 3), source, json.loads(body)]) + "\n")


def pump(a, b, source=None):
    said = b""
    try:
        while got := a.recv(65536):
            b.sendall(got)
            if source:
                said += got
                head, _, body = said.partition(b"\r\n\r\n")
                size = [int(x.split(b":")[1]) for x in head.split(b"\r\n") if x.lower().startswith(b"content-length")]
                if size and len(body) >= size[0]:
                    keep(source, said)
                    said = b""
        b.shutdown(socket.SHUT_WR)
    except OSError:
        pass


def serve(app, listen, port, source):
    s = socket.create_server((listen, port))
    while True:
        c, _at = s.accept()
        try:
            out = socket.create_connection(("127.0.0.1", app), 5, (source, 0))
        except OSError:
            c.close()
            continue

        def both(c=c, out=out):
            t = threading.Thread(target=pump, args=(c, out, source), daemon=True)
            t.start()
            pump(out, c)
            t.join(5)
            c.close()
            out.close()
        threading.Thread(target=both, daemon=True).start()


def main():
    app, listen = int(sys.argv[1]), sys.argv[2]
    for pair in sys.argv[3:]:
        port, source = pair.split("=")
        threading.Thread(target=serve, args=(app, listen, int(port), source), daemon=True).start()
    print("relaying", flush=True)
    threading.Event().wait()


if __name__ == "__main__":
    main()
