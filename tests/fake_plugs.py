"""PAD-2601: stand-in smart plugs, one small web server that answers as Home Assistant, a Shelly (old and new) or a plug
running Tasmota does. ``python -m tests.fake_plugs KIND PORT`` runs one by hand."""
import base64
import hashlib
import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

TOKEN, PASSWORD = "ha-token-very-secret", "p&ss w%rd"
REALM, NONCE = "shellyplugus-0", "60dc59c6"


class FakePlug:
    """*kind*: ha, shelly1, shelly2 or tasmota. ``on`` is a list, one per outlet."""

    def __init__(self, kind, password="", outlets=1, port=0):
        self.kind, self.password = kind, password
        self.on = [False] * outlets
        self.follows, self.reachable, self.redirect = True, True, ""
        self.asked = []                                 # (path, Authorization)
        me = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                me.asked.append((self.path, self.headers.get("Authorization") or ""))
                code, doc, head = 302, None, {"Location": me.redirect}
                if not me.redirect:
                    code, doc, head = getattr(me, "_" + kind)(self, body)
                raw = json.dumps(doc).encode()
                self.send_response(code)
                for k, v in head.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            do_POST = do_GET

            def log_message(self, *a):
                pass
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.httpd.daemon_threads = True
        self.address = "127.0.0.1:%d" % self.httpd.server_port
        threading.Thread(target=self.httpd.serve_forever, args=(0.02,), daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def _set(self, n, on):
        if self.follows:
            self.on[n] = on

    def _ha(self, h, body):
        if h.headers.get("Authorization") != "Bearer " + TOKEN:
            return 401, {"message": "Unauthorized"}, {}
        ids = ["switch.machine_%d" % (n + 1) for n in range(len(self.on))]

        def one(n):
            return {"entity_id": ids[n], "attributes": {"friendly_name": "Machine plug %d" % (n + 1)},
                    "state": "unavailable" if not self.reachable else "on" if self.on[n] else "off"}
        if h.path == "/api/states":
            return 200, [one(n) for n in range(len(ids))] + [{"entity_id": "sensor.power", "state": "12", "attributes": {}}], {}
        if h.command == "GET" and h.path.startswith("/api/states/"):
            entity = h.path.rsplit("/", 1)[1]
            return (200, one(ids.index(entity)), {}) if entity in ids else (404, {"message": "Entity not found."}, {})
        got = re.fullmatch(r"/api/services/switch/turn_(on|off)", h.path)
        if h.command == "POST" and got:
            self._set(ids.index(json.loads(body)["entity_id"]), got.group(1) == "on")
            return 200, [], {}
        return 404, {}, {}

    def _shelly1(self, h, _body):
        if h.path == "/shelly":
            return 200, {"type": "SHPLG-S", "auth": bool(self.password)}, {}
        want = "Basic " + base64.b64encode(("admin:" + self.password).encode()).decode()
        if self.password and h.headers.get("Authorization") != want:
            return 401, None, {"WWW-Authenticate": 'Basic realm="shelly"'}
        at = urlsplit(h.path)
        n = int(at.path.rsplit("/", 1)[1])
        if n >= len(self.on):
            return 404, None, {}
        turn = parse_qs(at.query).get("turn")
        if turn:
            self._set(n, turn[0] == "on")
        return 200, {"ison": self.on[n]}, {}

    def _shelly2(self, h, _body):
        if h.path == "/shelly":
            return 200, {"gen": 2, "app": "PlugUS", "auth_en": bool(self.password)}, {}
        if self.password:
            got = dict((k, a or b) for k, a, b in re.findall(r'(\w+)=(?:"([^"]*)"|([^\s,]+))', h.headers.get("Authorization") or ""))

            def sha(text):
                return hashlib.sha256(text.encode()).hexdigest()
            right = sha(":".join((sha("admin:%s:%s" % (REALM, self.password)), NONCE, got.get("nc", ""), got.get("cnonce", ""),
                                  "auth", sha("%s:%s" % (h.command, h.path)))))
            if got.get("response") != right or got.get("uri") != h.path:
                return 401, None, {"WWW-Authenticate": 'Digest qop="auth", realm="%s", nonce="%s", algorithm=SHA-256' % (REALM, NONCE)}
        at = urlsplit(h.path)
        q = parse_qs(at.query)
        n = int(q["id"][0])
        if n >= len(self.on):
            return 500, {"code": -105, "message": "Argument 'id', value %d not found!" % n}, {}
        if at.path == "/rpc/Switch.Set":
            was = self.on[n]
            self._set(n, q["on"][0] == "true")
            return 200, {"was_on": was}, {}
        return 200, {"id": n, "output": self.on[n]}, {}

    def _tasmota(self, h, _body):
        q = parse_qs(urlsplit(h.path).query)
        if self.password and (q.get("user"), q.get("password")) != (["admin"], [self.password]):
            return 401, {"WARNING": "Need user=<username>&password=<password>"}, {}
        got = re.fullmatch(r"power(\d*)(?: (on|off))?", unquote(q["cmnd"][0]).lower())
        n = int(got.group(1) or 1) - 1
        if n >= len(self.on):
            return 200, {"Command": "Unknown"}, {}
        if got.group(2):
            self._set(n, got.group(2) == "on")
        return 200, {"POWER" if len(self.on) == 1 else "POWER%d" % (n + 1): "ON" if self.on[n] else "OFF"}, {}


if __name__ == "__main__":
    plug = FakePlug(sys.argv[1], port=int(sys.argv[2]), outlets=int(sys.argv[3]) if len(sys.argv) > 3 else 1)
    print(plug.address, flush=True)
    threading.Event().wait()
