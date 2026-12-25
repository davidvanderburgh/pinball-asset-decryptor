"""A stand-in for a WLED light (PAD-2465), for the tests and the emulator proof: ``/json/info`` and ``/json/state`` as WLED
0.15 answers them, with every change kept with its time. Not a test module.

    python tests/wled_stand_in.py --port 8181 --log lights.jsonl [--slow 2.0] [--bind 0.0.0.0]
"""
import argparse
import copy
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STATE = {"on": True, "bri": 128, "transition": 7, "ps": -1, "pl": -1, "nl": {"on": False, "dur": 60}, "lor": 0, "mainseg": 0,
         "seg": [{"id": 0, "start": 0, "stop": 20, "len": 20, "grp": 1, "spc": 0, "of": 0, "on": True, "frz": False,
                  "bri": 255, "cct": 127, "n": "shelf (left)", "col": [[255, 160, 0], [0, 0, 0], [0, 0, 0]], "fx": 0,
                  "sx": 128, "ix": 128, "pal": 0, "sel": True, "rev": False, "mi": False},
                 {"id": 1, "start": 20, "stop": 30, "len": 10, "grp": 1, "spc": 0, "of": 0, "on": True, "frz": False,
                  "bri": 200, "cct": 127, "col": [[0, 90, 255], [0, 0, 0], [0, 0, 0]], "fx": 9, "sx": 60, "ix": 128,
                  "pal": 3, "sel": False, "rev": False, "mi": False}]}


class Wled:
    def __init__(self, port=0, bind="127.0.0.1", slow=0.0, log=None, state=None, brand="WLED"):
        self.state = copy.deepcopy(state or STATE)
        self.first = copy.deepcopy(self.state)
        self.changes = []                       # (time, body, state after)
        self.bad = []                           # bodies WLED would refuse
        self.reads = 0
        self.slow, self.brand = slow, brand
        self._log = open(log, "a", encoding="utf-8", buffering=1) if log else None
        self._lock = threading.Lock()
        me = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj):
                raw = json.dumps(obj, separators=(",", ":")).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                time.sleep(me.slow)
                if self.path == "/json/info":
                    return self._send(200, {"ver": "0.15.0", "leds": {"count": 30}, "name": "Shelf", "brand": me.brand})
                if self.path != "/json/state":
                    return self._send(404, {"error": 4})
                me.reads += 1
                me.write({"read": True})
                self._send(200, me.state)

            def do_POST(self):
                at = time.time()
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                time.sleep(me.slow)
                try:
                    body = json.loads(raw)
                    with me._lock:
                        me.apply(body)
                        me.changes.append((at, body, copy.deepcopy(me.state)))
                        me.write({"body": body, "at": at, "on": me.state["on"], "bri": me.state["bri"],
                                  "seg": [[s["col"][0], s["fx"], s["bri"], s["on"]] for s in me.state["seg"]]})
                except ValueError:
                    me.bad.append(raw)
                    me.write({"bad": raw.decode("latin-1")})
                    return self._send(400, {"error": 9})
                self._send(200, {"success": True})

        self.server = ThreadingHTTPServer((bind, port), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.address = "127.0.0.1:%d" % self.port

    def write(self, d):
        if self._log:
            self._log.write(json.dumps(dict({"at": time.time()}, **d)) + "\n")

    def apply(self, body):
        for k in ("on", "bri", "transition"):
            if k in body:
                self.state[k] = body[k]
        if "ps" in body:
            self.state["ps"] = body["ps"]
        for i, s in enumerate(body.get("seg", ()) if isinstance(body.get("seg"), list) else [body.get("seg", {})]):
            if not s:
                continue
            mine = next((x for x in self.state["seg"] if x["id"] == s.get("id", i)), None)
            if mine is None:
                continue
            if "fx" in s:
                self.state["pl"] = -1
            mine.update({k: v for k, v in s.items() if k != "id"})

    def as_first(self):
        """On, brightness and segments are what they were at the start."""
        return all(self.state[k] == self.first[k] for k in ("on", "bri", "seg"))

    def start(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8181)
    p.add_argument("--bind", default="127.0.0.1")
    p.add_argument("--slow", type=float, default=0.0)
    p.add_argument("--log")
    a = p.parse_args()
    Wled(a.port, a.bind, a.slow, a.log).server.serve_forever()
