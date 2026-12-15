"""What the page remembers between launches (PAD-2114).

The page keeps small things in the browser's localStorage under ``pad.*``
keys: the My machines hint once Got it is pressed, the log panel's height,
dialog sizes, pane widths.  But the server takes a new port on every launch,
the port is part of the page's origin, and localStorage is kept per origin:
each launch started with an empty one, so the hint came back every time.

So those keys are kept here, in ``ui_prefs.json`` beside settings.json.  The
server writes them into the page it serves (:func:`boot_script`), which puts
them back into localStorage before the app's own scripts run, and sends every
later change of a ``pad.*`` key to ``POST /api/prefs`` (:func:`apply`).
"""

import json
import logging
import os
import threading

from ..core import config

log = logging.getLogger(__name__)

PREFIX = "pad."
MAX_KEYS = 500
MAX_VALUE = 64 * 1024
_LOCK = threading.Lock()


def path():
    """Read at call time, so a moved SETTINGS_FILE (tests) moves this too."""
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "ui_prefs.json")


def _ok(key, value):
    return (isinstance(key, str) and key.startswith(PREFIX)
            and isinstance(value, str) and len(value) <= MAX_VALUE)


def load():
    try:
        with open(path(), encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        log.warning("could not read %s", path(), exc_info=True)
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if _ok(k, v)}


def apply(payload):
    """``{"set": {key: value}, "del": [key]}`` -> True when it was saved."""
    if not isinstance(payload, dict):
        return False
    put = payload.get("set") or {}
    drop = payload.get("del") or []
    if not isinstance(put, dict) or not isinstance(drop, list):
        return False
    with _LOCK:
        data = load()
        before = dict(data)
        for k in drop:
            if isinstance(k, str):
                data.pop(k, None)
        for k, v in put.items():
            if _ok(k, v) and (k in data or len(data) < MAX_KEYS):
                data[k] = v
        if data == before:
            return True
        target = path()
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            tmp = target + ".tmp"
            with open(tmp, "w", encoding="utf-8", newline="") as f:
                json.dump(data, f, indent=1, sort_keys=True)
            os.replace(tmp, target)
        except OSError:
            log.warning("could not save %s", target, exc_info=True)
            return False
    return True


# Runs before the app's modules (a classic script runs before a deferred
# module): puts the saved keys back, then sends on each later change of a
# pad.* key, batched, and at once when the page goes away.
_BOOT = """<script>(function () {
  var saved = %s, ls;
  try { ls = window.localStorage; for (var k in saved) ls.setItem(k, saved[k]); } catch (e) { return; }
  var token = new URLSearchParams(location.search).get("t") || "", put = {}, del = [], timer = 0;
  function flush() {
    timer = 0;
    var body = JSON.stringify({ set: put, del: del });
    put = {}; del = [];
    try { fetch("/api/prefs", { method: "POST", keepalive: true, body: body,
      headers: { "Content-Type": "application/json", "X-PAD-Token": token } }); } catch (e) { /* kept for this run only */ }
  }
  function note(k, v) {
    if (typeof k !== "string" || k.slice(0, 4) !== "pad.") return;
    var i = del.indexOf(k);
    if (i >= 0) del.splice(i, 1);
    if (v === null) { delete put[k]; del.push(k); } else put[k] = String(v);
    if (!timer) timer = setTimeout(flush, 300);
  }
  var S = Storage.prototype, setItem = S.setItem, removeItem = S.removeItem;
  S.setItem = function (k, v) { setItem.call(this, k, v); if (this === ls) note(k, v); };
  S.removeItem = function (k) { removeItem.call(this, k); if (this === ls) note(k, null); };
  addEventListener("pagehide", function () { if (timer) { clearTimeout(timer); flush(); } });
})();</script>"""

MARKER = "<!--pad-prefs-->"


def boot_script():
    data = json.dumps(load(), separators=(",", ":"))
    # nothing in a value may close the script tag early
    data = data.replace("<", "\\u003c").replace(">", "\\u003e")
    return _BOOT % data


def page(html):
    """index.html with the boot script in place of its marker."""
    return html.replace(MARKER, boot_script(), 1)
