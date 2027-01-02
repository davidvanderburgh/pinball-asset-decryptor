"""The local HTTP server the web UI runs on.

Bound to 127.0.0.1 on a free port.  Everything but the static files needs
the session token the host puts in the page's URL, so no other program on
the machine can drive the app or read files through it.

Routes
  GET  /                      the page (static/index.html)
  GET  /static/<path>         the page's css, js, fonts, images
  POST /api                   one call: {"m": "ns.method", "a": [...], "k": {...}}
  POST /api/prefs             the page's saved pad.* keys: {"set": {...}, "del": [...]}
  POST /api/reply             a modal's answer: {"id": ..., "v": ...}
  POST /api/refresh           the Refresh button: does the app answer (refresh.py); off the loop
  POST /api/restart           close the app and start it again, whether it answers or not
  POST /api/splash            the loading screen is drawn / has the ball (splash_handover.py)
  GET  /api/state             the whole UI state and the event number it is at
  GET  /events?since=N        Server-Sent Events after N (or ?poll=1: JSON)
  GET  /media?p=<path>        a local file (audio, video, picture) with Range
  GET  /thumb?p=&w=&h=        a small copy of a picture file for a list cell (core/thumb_cache.py)
  GET  /clip?p=&w=&h=[&strip=1&d=]  a clip's first frame, or a sheet of frames through it (core/clip_strip.py)

CALLS HAVE A PORT OF THEIR OWN (PAD-2819).  A browser engine opens about six connections to one address and port, and a
paused player can keep one for as long as it is on the page: with the last one taken no click reached the app, which looked
like a freeze.  The same routes answer on a second port, which the page uses for its calls once it has found it open, so
players can never take their place.
"""

import json
import os
import re
import select
import socket
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from ..core import clip_strip, thumb_cache
from . import refresh, ui_prefs

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "static")

# What the page's files and the media it plays are served as.  A table of
# our own, not the mimetypes module: its first guess_type (or add_type)
# reads the whole Windows registry, 50 ms on the startup path (PAD-797).
CONTENT_TYPES = {
    ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css",
    ".html": "text/html", ".htm": "text/html", ".json": "application/json",
    ".map": "application/json", ".txt": "text/plain", ".md": "text/markdown",
    ".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf",
    ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp",
    ".ico": "image/x-icon", ".bmp": "image/bmp",
    ".wav": "audio/wav", ".ogg": "audio/ogg", ".flac": "audio/flac",
    ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac",
    ".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm",
    ".mov": "video/quicktime", ".mkv": "video/x-matroska",
}


def content_type(path):
    """The Content-Type *path* is served with (by extension, or
    ``application/octet-stream``)."""
    ext = os.path.splitext(path)[1].lower()
    return CONTENT_TYPES.get(ext, "application/octet-stream")

_RANGE = re.compile(r"bytes=(\d*)-(\d*)")
#: PAD-2638: a player on Chromium (the Windows window) asks for a file from here to its end, reads what it needs and leaves
#: the answer open, for as long as it exists.  The window has six connections to this server and the event stream has one:
#: five paused players, and no click reached the app any more.  Such a player is given this much and asks again for more,
#: so its connection is free in between.  Small enough to be taken whole by a player that has stopped reading.
MEDIA_PIECE = 512 * 1024


def _keep(query):
    """The Cache-Control for a picture asked for with *query*: kept (and asked about) only when it names a version."""
    return "no-cache" if (query.get("v") or ["0"])[0] not in ("", "0") else "no-store"


#: what the page's calls port is told to it with
CALLS_MARKER = "<!--pad-calls-->"


class _Handler(BaseHTTPRequestHandler):
    server_version = "PAD"
    protocol_version = "HTTP/1.1"

    # quiet: the app's own log says what matters
    def log_message(self, fmt, *args):          # noqa: D401
        return

    @property
    def app(self):
        return self.server.pad

    # ------------------------------------------------------------------
    def _authorised(self, query):
        token = self.headers.get("X-PAD-Token") or \
            (query.get("t") or [""])[0]
        return token == self.app.token

    def _send(self, status, body=b"", ctype="application/json",
              headers=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in dict({"Cache-Control": "no-store"}, **(headers or {})).items():
            self.send_header(k, v)
        page = self._page_origin()
        if page:
            self.send_header("Access-Control-Allow-Origin", page)
            self.send_header("Vary", "Origin")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _page_origin(self):
        """On the calls port: the app's own page, when it is the one asking.  No other site may read an answer."""
        port, origin = self.server.page_port, self.headers.get("Origin") or ""
        return origin if port and origin in ("http://127.0.0.1:%d" % port, "http://localhost:%d" % port) else ""

    def _json(self, obj, status=HTTPStatus.OK):
        self._send(status, json.dumps(obj, separators=(",", ":")))

    def _read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            return json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            return None

    # ------------------------------------------------------------------
    def do_GET(self):                               # noqa: N802
        url = urlparse(self.path)
        query = parse_qs(url.query)
        path = url.path
        if path in ("/", "/index.html"):
            return self._index()
        if path.startswith("/static/"):
            return self._static(unquote(path[len("/static/"):]))
        if path == "/favicon.ico":
            icon = os.path.join(os.path.dirname(STATIC_DIR), "..", "icon.png")
            icon = os.path.normpath(icon)
            if os.path.isfile(icon):
                with open(icon, "rb") as f:
                    return self._send(HTTPStatus.OK, f.read(), "image/png")
            return self._send(HTTPStatus.NO_CONTENT, b"", "image/png")
        if not self._authorised(query):
            return self._send(HTTPStatus.FORBIDDEN, b'{"error":"token"}')
        if path == "/api/here":
            return self._json({"ok": True})
        if path == "/api/state":
            return self._json(self.app.state_snapshot())
        if path == "/events":
            if (query.get("poll") or [""])[0]:
                return self._poll_events(query)
            return self._sse(query)
        if path == "/media":
            return self._media((query.get("p") or [""])[0], _keep(query))
        if path == "/thumb":
            return self._thumb((query.get("p") or [""])[0], query)
        if path == "/clip":
            return self._clip((query.get("p") or [""])[0], query)
        if path == "/screen":
            return self._screen()
        if path == "/camera":
            return self._moving(self._frames("video", "record_frame"))
        if path == "/testcard":
            return self._moving(self._frames("testcard", "preview_frame"))
        return self._send(HTTPStatus.NOT_FOUND, b'{"error":"not found"}')

    do_HEAD = do_GET

    def do_POST(self):                              # noqa: N802
        url = urlparse(self.path)
        query = parse_qs(url.query)
        if not self._authorised(query):
            return self._send(HTTPStatus.FORBIDDEN, b'{"error":"token"}')
        payload = self._read_json()
        if payload is None:
            return self._json({"ok": False, "error": "bad json"},
                              HTTPStatus.BAD_REQUEST)
        if url.path == "/api":
            return self._json(self.app.registry.dispatch(payload))
        if url.path == "/api/prefs":
            return self._json({"ok": ui_prefs.apply(payload)})
        if url.path == "/api/refresh":
            return self._json(refresh.check(self.app, bool(payload.get("first"))))
        if url.path == "/api/restart":
            return self._json({"ok": refresh.restart(self.app)})
        if url.path == "/api/splash":
            return self._json(self.app.splash.step(payload))
        if url.path == "/api/reply":
            ok = self.app.dialogs.reply(payload.get("id"), payload.get("v"))
            return self._json({"ok": ok})
        return self._send(HTTPStatus.NOT_FOUND, b'{"error":"not found"}')

    # ------------------------------------------------------------------
    def _index(self):
        """PAD-2114: the page, with what it remembers from earlier launches."""
        with open(os.path.join(STATIC_DIR, "index.html"), encoding="utf-8") as f:
            html = f.read()
        splash = getattr(self.app, "splash", None)
        if splash is not None:
            html = splash.page(html)
        calls = self.server.calls_port
        html = html.replace(CALLS_MARKER, "<script>window.__padCalls = %d;</script>" % calls if calls else "", 1)
        self._send(HTTPStatus.OK, ui_prefs.page(html), "text/html; charset=utf-8")

    def _static(self, rel):
        rel = rel.replace("\\", "/").lstrip("/")
        full = os.path.normpath(os.path.join(STATIC_DIR, rel))
        if not full.startswith(STATIC_DIR) or not os.path.isfile(full):
            return self._send(HTTPStatus.NOT_FOUND, b"not found",
                              "text/plain")
        ctype = content_type(full)
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        with open(full, "rb") as f:
            body = f.read()
        self._send(HTTPStatus.OK, body, ctype)

    def _poll_events(self, query):
        since = int((query.get("since") or ["0"])[0] or 0)
        wait = float((query.get("wait") or ["0"])[0] or 0)
        if wait > 0:
            self.app.bus.wait(since, min(wait, 25.0))
        events, gap = self.app.bus.since(since)
        body = '{"gap":%s,"last":%d,"events":[%s]}' % (
            "true" if gap else "false", self.app.bus.last_seq,
            ",".join('{"seq":%d,"e":%s}' % (s, t) for s, t in events))
        self._send(HTTPStatus.OK, body)

    def _sse(self, query):
        since = int((query.get("since") or ["0"])[0] or 0)
        last_id = self.headers.get("Last-Event-ID")
        if last_id and last_id.isdigit():
            since = max(since, int(last_id))
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        self.app.client_connected()
        try:
            events, gap = self.app.bus.since(since)
            if gap:
                self.wfile.write(b"event: gap\ndata: {}\n\n")
            for seq, text in events:
                self.wfile.write(("id: %d\ndata: %s\n\n" % (seq, text))
                                 .encode("utf-8"))
                since = seq
            self.wfile.flush()
            last_ping = time.monotonic()
            while not self.app.bus.closed:
                if self.app.bus.wait(since, 10.0):
                    events, gap = self.app.bus.since(since)
                    if gap:
                        self.wfile.write(b"event: gap\ndata: {}\n\n")
                    chunk = []
                    for seq, text in events:
                        chunk.append("id: %d\ndata: %s\n\n" % (seq, text))
                        since = seq
                    if chunk:
                        self.wfile.write("".join(chunk).encode("utf-8"))
                        self.wfile.flush()
                if time.monotonic() - last_ping > 10:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    last_ping = time.monotonic()
        except (BrokenPipeError, ConnectionResetError,
                ConnectionAbortedError, OSError):
            pass
        finally:
            self.app.client_disconnected()

    def _screen(self):
        """PAD-1467: the Network tab's live view of the machine's screen, as a picture that keeps changing
        (``multipart/x-mixed-replace``: an ordinary ``<img>`` plays it).  The frames are the Network service's
        (``live_frame``); this only hands each new one on, and ends when the live view does or the page goes."""
        return self._moving(self._frames("network", "live_frame"))

    def _frames(self, tab, name):
        """Where the live pictures of *tab* come from, or None."""
        try:
            return getattr(self.app.window.service(tab), name, None)
        except Exception:                           # noqa: BLE001 - no such tab: nothing to show
            return None

    def _moving(self, frames):
        """``frames(number, seconds)`` as one picture that keeps changing.  PAD-2602: "Record a clip" shows its camera
        this way too (``/camera``).  PAD-2726: a PNG is a screen that came to rest, and goes twice: a browser shows a
        picture only once the next one starts to arrive."""
        if frames is None:
            return self._send(HTTPStatus.NOT_FOUND, b'{"error":"not found"}')
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=padframe")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        seq = 0
        try:
            while not self.app.bus.closed:
                got = frames(seq, 5.0)
                if got is None:
                    break
                new, jpeg = got
                if jpeg is None or new == seq:
                    continue
                seq = new
                rests = jpeg[:4] == b"\x89PNG"
                for _ in range(2 if rests else 1):
                    self.wfile.write(b"--padframe\r\nContent-Type: image/%s\r\nContent-Length: %d\r\n\r\n"
                                     % (b"png" if rests else b"jpeg", len(jpeg)))
                    self.wfile.write(jpeg)
                    self.wfile.write(b"\r\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass

    # PAD-2282: a picture's answer names the file it was made from (ETag), so an unchanged one costs a 304. The browser
    # may keep a copy only when the address says which version it is (&v=, ui.js thumbUrl): within one page a browser
    # can show its copy for an address without asking, and WebKit does so more readily for no-cache than for no-store.
    # Sound and video stay no-store: a media player keeps a buffer of its own.
    def _unchanged(self, etag, keep):
        """True when the browser's copy is *etag*, and it has been told so."""
        have = [t.strip() for t in (self.headers.get("If-None-Match") or "").split(",")]
        if etag not in have and "*" not in have:
            return False
        self.send_response(HTTPStatus.NOT_MODIFIED)
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", keep)
        self.end_headers()
        return True

    @staticmethod
    def _box(query):
        def side(name):
            try:
                return max(16, min(512, int((query.get(name) or ["64"])[0])))
            except ValueError:
                return 64
        return side("w"), side("h")

    def _clip(self, raw_path, query):
        """PAD-2345: the pictures a Video row shows under the pointer."""
        path = os.path.normpath(raw_path) if raw_path else ""
        w, h = self._box(query)
        sheet = (query.get("strip") or ["0"])[0] == "1"
        try:
            st = os.stat(path)
            dur = float((query.get("d") or ["0"])[0])
        except (OSError, ValueError):
            return self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")
        keep = _keep(query)
        etag = '"c%d-%s-%dx%d-%d"' % (clip_strip.VERSION, clip_strip.stamp(st), w, h, sheet)
        if self._unchanged(etag, keep):
            return None
        data = (clip_strip.strip(path, w, h, dur if 0 < dur < 1e6 else 0.0, wanted=self._still_there) if sheet
                else clip_strip.first(path, w, h))
        if data is None:
            return self._send(HTTPStatus.NOT_FOUND, b"no picture", "text/plain")
        return self._send(HTTPStatus.OK, data, "image/jpeg", {"ETag": etag, "Cache-Control": keep})

    def _still_there(self):
        """False when the page has dropped the request (the pointer moved on before its turn came)."""
        try:
            gone, _w, _x = select.select([self.connection], [], [], 0)
            return not gone or bool(self.connection.recv(1, socket.MSG_PEEK))
        except (OSError, ValueError):
            return False

    def _thumb(self, raw_path, query):
        path = os.path.normpath(raw_path) if raw_path else ""
        w, h = self._box(query)
        try:
            st = os.stat(path)
        except (OSError, ValueError):
            return self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")
        keep = _keep(query)
        etag = '"t%d-%s-%dx%d"' % (thumb_cache.VERSION, thumb_cache.stamp(st), w, h)
        if self._unchanged(etag, keep):
            return None
        data = thumb_cache.get(path, w, h)
        if data is None:                # small already, moving, or not one Pillow reads
            return self._media(raw_path, keep, etag)
        return self._send(HTTPStatus.OK, data, "image/png", {"ETag": etag, "Cache-Control": keep})

    def _media(self, raw_path, keep="no-store", etag=None):
        path = os.path.normpath(raw_path or "")
        if not os.path.isfile(path):        # an address quoted twice; a real name with a %41 in it comes first
            path = os.path.normpath(unquote(raw_path or ""))
        if not path or not os.path.isfile(path):
            return self._send(HTTPStatus.NOT_FOUND, b"not found",
                              "text/plain")
        st = os.stat(path)
        size = st.st_size
        ctype = content_type(path)
        if ctype.startswith("image/"):
            etag = etag or '"%s"' % thumb_cache.stamp(st)
            if self._unchanged(etag, keep):
                return None
        else:
            etag = None
        start, end = 0, size - 1
        status = HTTPStatus.OK
        rng = self.headers.get("Range")
        if_range = self.headers.get("If-Range")
        if if_range and if_range.strip() != etag:
            rng = None                  # the rest of a file that has changed since: all of it, from the start
        if rng:
            m = _RANGE.match(rng.strip())
            if m:
                if m.group(1):
                    start = int(m.group(1))
                    if m.group(2):
                        end = min(int(m.group(2)), size - 1)
                    elif not etag and "Chrome/" in (self.headers.get("User-Agent") or ""):
                        end = min(start + MEDIA_PIECE, size) - 1
                elif m.group(2):
                    start = max(0, size - int(m.group(2)))
                if start > end or start >= size:
                    return self._send(
                        HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE, b"",
                        "text/plain",
                        {"Content-Range": "bytes */%d" % size})
                status = HTTPStatus.PARTIAL_CONTENT
        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", keep if etag else "no-store")
        if etag:
            self.send_header("ETag", etag)
        if status == HTTPStatus.PARTIAL_CONTENT:
            self.send_header("Content-Range",
                             "bytes %d-%d/%d" % (start, end, size))
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            with open(path, "rb") as f:
                f.seek(start)
                left = length
                while left > 0:
                    chunk = f.read(min(65536, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError,
                ConnectionAbortedError, OSError):
            pass


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    # Callers that may queue while the app is busy starting. Python's own 5 is fewer than a page asks for at once: Windows
    # turned the next one away, and with one script missing the app never came up in its window (PAD-2541: 1 start in 70).
    request_queue_size = 128
    #: on the page's server, the port its calls may use; on that one, the page's.  0 when there is only one server.
    calls_port = page_port = 0

    def server_bind(self):
        # HTTPServer.server_bind looks the host name up (socket.getfqdn),
        # which on macOS can reach for mDNS and raise the "find devices on
        # local networks" permission prompt.  The name is never used here.
        import socketserver
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = host
        self.server_port = port

    def handle_error(self, request, client_address):
        # a page that reloads or closes drops its event stream mid-write:
        # that is normal, not an error worth a traceback on the console
        import sys
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionAbortedError, ConnectionResetError,
                            BrokenPipeError)):
            return
        super().handle_error(request, client_address)


class WebServer:
    """Owns the HTTP server thread.  ``pad`` is the host context the handler
    reads: token, registry, dialogs, bus, state_snapshot(), client hooks."""

    def __init__(self, pad, host="127.0.0.1", port=0):
        self._httpd = _Server((host, port), _Handler)
        self._httpd.pad = pad
        self._threads = []
        # no second port is no reason not to start: calls then share the first
        try:
            self._calls = _Server((host, 0), _Handler)
        except OSError:
            self._calls = None
        else:
            self._calls.pad = pad
            self._calls.page_port, self._httpd.calls_port = self.port, self._calls.server_address[1]

    @property
    def port(self):
        return self._httpd.server_address[1]

    def start(self):
        for httpd, name in ((self._calls, "pad-calls"), (self._httpd, "pad-http")):
            if httpd is not None:
                t = threading.Thread(target=httpd.serve_forever, name=name, daemon=True)
                t.start()
                self._threads.append(t)

    def stop(self):
        for httpd in (self._httpd, self._calls):
            try:
                if httpd is not None:
                    httpd.shutdown()
                    httpd.server_close()
            except Exception:                       # noqa: BLE001
                pass
