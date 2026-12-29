"""PAD-2552 emulator proof, the app's side: the real page server, alerts host, watcher and sender, with the phone page off.

    python3 scripts/proof_pad2552_server.py <port> <out dir> "<title>" <the owner's best>

The owner is DAV, whose best on <title> is seeded. The notices go to a stand-in for ntfy on 127.0.0.1:<port + 100>, so
nothing leaves this computer. <out dir>/server.jsonl gets every post a machine makes, every time it asks for its photos,
and every notice as it arrives, with the time."""
import http.server
import json
import os
import sys
import threading
import time
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pinball_decryptor.core import champion_photos, config, phone_alerts, phone_page  # noqa: E402

PORT, OUT, TITLE, BEST = int(sys.argv[1]), sys.argv[2], sys.argv[3], int(sys.argv[4])
os.makedirs(OUT, exist_ok=True)
config.SETTINGS_FILE = os.path.join(OUT, "settings.json")
lock = threading.Lock()


def log(**what):
    with lock, open(os.path.join(OUT, "server.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(dict(t=round(time.time(), 3), **what), ensure_ascii=False) + "\n")


class Ntfy(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        got = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        log(notice={k: got[k] for k in ("title", "message")}, topic_ok=bool(phone_alerts.TOPIC.fullmatch(got["topic"])))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *a):
        pass


phone_alerts.SERVICE = "http://127.0.0.1:%d/" % (PORT + 100)
threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", PORT + 100), Ntfy).serve_forever, daemon=True).start()
with open(os.path.join(OUT, "phone_alerts.json"), "w", encoding="utf-8") as f:
    json.dump({"on": True, "topic": phone_alerts.new_topic(), "mine": ["DAV"],
               "bests": {phone_alerts._key(TITLE): {"best": BEST, "top": BEST}}}, f)

from pinball_decryptor.webui.alerts_host import AlertsHost  # noqa: E402

net = types.SimpleNamespace(set=lambda **k: None, log=lambda text, kind="": log(said=text, kind=kind),
                            ctx=types.SimpleNamespace(loop=types.SimpleNamespace(post=lambda f, *a: f(*a))))
phone = types.SimpleNamespace(trouble=lambda: "", _translate=lambda: lambda text: text)
alerts = AlertsHost(net, phone)


class Hub:
    """What phone_host.py's PhoneHost is to the server while only the alerts are on."""

    def key(self):
        return "proof" + "z" * 20

    def watch(self):
        pass

    unwatch = watch

    def ticked(self):
        alerts.ticked()

    def phone_on(self):
        return False

    league_on = phone_on

    def alerts_on(self):
        return alerts.on

    def names_for(self, address, game, plain=False, levels=False):
        return None

    def score_posted(self, address, doc):
        log(post=doc)
        alerts.heard(address, doc, server.board.players(address))

    def champions(self, address, game, mode):
        log(asked=game, mode=mode)
        alerts.asked(address, game, mode)
        return champion_photos.NOTHING


server = phone_page.PhoneServer(Hub(), port=PORT, bind="127.0.0.1").start()
print("up", flush=True)
while True:
    time.sleep(1)
