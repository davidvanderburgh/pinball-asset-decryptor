"""The score feed kept in a title's mode folder (PAD-2101): Jersey Jack's (:mod:`.jjp.score_feed`) and Spooky's
(:mod:`.spooky.score_feed`).  Stern's is kept in the project (:mod:`.stern.score_feed`); these go to the machine with
the title's custom modes, as ``scorefeed.cfg`` beside them, and the title's mode runtime reads it there.

``scorefeed.cfg``, one setting a line::

    feed http://192.168.1.50:8080/scores     where it posts (an IPv4 http:// address)
    title The Godfather 02.03                 the report's "game"
    port Godfather 02.03                      the report's "port"
    live                                      the events while a game is played too
    off                                       kept, but not sent (the tick is off)

What the machine posts is Stern's, field for field, so one server reads every maker's games."""
import os

from .stern import score_feed as _SF

CFG_NAME = "scorefeed.cfg"


class ModeFolderFeed:
    """The setting for one maker: *cm* returns its ``custom_modes`` module (``modes_root``, ``title_dir``,
    ``load_port``, ``display_name``), *version* a title's version from its label and port."""

    def __init__(self, cm, version):
        self._cm = cm
        self._version = version

    def cfg_path(self, label):
        """Where *label*'s ``scorefeed.cfg`` is kept (its mode folder; not made by asking)."""
        return os.path.join(self._cm().modes_root(), label, CFG_NAME)

    def read(self, label):
        """``{"on", "url", "live"}`` from the file; off with no address when there is none."""
        out = {"on": False, "url": "", "live": False}
        try:
            with open(self.cfg_path(label), encoding="utf-8", errors="replace") as f:
                lines = [ln.strip() for ln in f]
        except OSError:
            return out
        out["on"] = "off" not in lines
        for ln in lines:
            if ln.startswith("feed "):
                out["url"] = ln[5:].strip()
            elif ln == "live":
                out["live"] = True
        return out

    def load(self, label):
        """``(on, url)`` of *label*'s feed."""
        if not label:
            return False, ""
        r = self.read(label)
        return r["on"], r["url"]

    def live_on(self, label):
        """The "Also during the game" tick (kept while the feed itself is off)."""
        return bool(label) and self.read(label)["live"]

    def wanted(self, label):
        """The address when the feed is on and the machine can post to it, else ``""``."""
        on, url = self.load(label)
        return url if on and not _SF.url_problem(url) else ""

    def cfg_text(self, label, on, url, live):
        """``scorefeed.cfg``: the address, the game's name and port for the reports, ``live``, ``off`` when
        unticked."""
        CM = self._cm()
        port = CM.load_port(label) or {}
        title = " ".join(CM.display_name(label, port).split())[:63]
        game, ver = port.get("game") or label, self._version(label, port)
        return ("# PAD-2101: each game's final scores, posted to the owner's own server (the Network tab's Score feed)\n"
                + ("feed %s\n" % url if url else "") + "title %s\n" % title
                + "port %s\n" % (" ".join((game, ver)).strip())[:63]
                + ("live\n" if live else "") + ("" if on else "off\n"))

    def write(self, label, on, url, live):
        path = self.cfg_path(label)
        if not on and not url and not live:
            if os.path.isfile(path):
                os.remove(path)
            return
        self._cm().title_dir(label)                    # the folder, seeded as the Modes tab seeds it
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(self.cfg_text(label, on, url, live))

    def save(self, label, on, url=None):
        """Tick (or untick) it; *url* None keeps the address there was. Returns ``(on, url)`` as it was. The address
        and the live tick are kept when it goes off, so ticking it again needs no retyping."""
        r = self.read(label)
        new_url = r["url"] if url is None else (url or "").strip()
        self.write(label, bool(on), new_url, r["live"])
        return r["on"], r["url"]

    def save_live(self, label, on):
        """Tick (or untick) "Also during the game"; returns how it was."""
        r = self.read(label)
        self.write(label, r["on"], r["url"], bool(on))
        return r["live"]


def contract(url, sample, fields, live_sample, live_fields, live_events_text, live_answer):
    """The Network tab's API contract for a maker's feed, in Stern's shape (:func:`.stern.score_feed.contract`)."""
    import json
    import re
    good = url and not _SF.url_problem(url)
    req = _SF.sample_request(url.strip() if good else _SF.PLACEHOLDER)
    head, _sep, _body = req.partition("\n\n")
    body = json.dumps(sample, separators=(",", ":"))
    head = re.sub(r"Content-Length: \d+", "Content-Length: %d" % len(body), head)
    return {"request": head + "\n\n" + body, "body": json.dumps(sample, indent=2),
            "fields": [{"name": n, "type": t, "what": w} for n, t, w in fields], "answer": _SF.ANSWER,
            "live": {"body": json.dumps(live_sample, indent=2),
                     "fields": [{"name": n, "type": t, "what": w} for n, t, w in live_fields],
                     "events": [{"name": n, "what": w} for n, w in live_events_text], "answer": live_answer}}
