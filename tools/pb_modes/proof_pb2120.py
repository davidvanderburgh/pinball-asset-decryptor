"""proof_pb2120.py <out> <label> <url> - PAD-2120 proof, step 1 (Windows or Linux): the score feed set up the way the
Network tab sets it (plugins/pb/score_feed.py, live on) for <label> in a scratch modes folder <out>/modes, then the
update's mode folder staged from it the way a Modes-tab write does (custom_modes.stage) into <out>/<label>/vm.
proof_pb2120.sh plays a game with that folder and checks the reports reach a test server.

proof_pb2120.py sink <port> <file> - the test server: every POST body is written to <file>, one line each, HTTP 200."""
import os
import sys


def prep(out, label, url):
    os.environ["PAD_PB_MODES_DIR"] = os.path.abspath(os.path.join(out, "modes"))
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
    from pinball_decryptor.plugins.pb import custom_modes as CM, score_feed as PF
    assert PF.title_refusal(label) == "", PF.title_refusal(label)
    PF.save(label, True, url)
    PF.save_live(label, True)
    vm = os.path.abspath(os.path.join(out, label, "vm"))
    os.makedirs(vm, exist_ok=True)
    print(CM.stage(label, vm))
    for n in sorted(os.listdir(vm)):
        print("--- %s\n%s" % (n, open(os.path.join(vm, n), encoding="utf-8").read().rstrip()))


def sink(port, path):
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            with open(path, "ab") as f:
                f.write(body.replace(b"\n", b" ") + b"\n")
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *a):
            pass

    HTTPServer(("127.0.0.1", int(port)), H).serve_forever()


if __name__ == "__main__":
    if sys.argv[1] == "sink":
        sink(*sys.argv[2:4])
    else:
        prep(*sys.argv[1:4])
