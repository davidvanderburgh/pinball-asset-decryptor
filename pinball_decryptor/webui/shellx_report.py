"""The Report a problem window (PAD-780; ``shellx`` service).

The top bar's Report a problem button, the gear menu's entry and the link
on every error box open one window: what happened in the user's words,
the facts the developer always asks for next (version, system, card,
project history, the log's tail), an optional picture, a preview of the
whole record, and Send or Save as a file.  The record itself is
``core/problem_report.py``; this mixin is the glue: gathering the facts
off the window, the picture (a file, or a shot of the app's own window),
the send off the UI loop, and the fallback to a .zip when the service is
out of reach.

No address is asked for.  The app keeps the id the service answered each
report with, asks after them at startup (and when the window opens, when
the last ask is old) and, when one has been addressed in a release or
closed, shows a notice at the top (the ``report_answer`` banner) and the
developer's message under Your reports in the window.

Your reports is a board of its own (PAD-914, the ``reports`` window): each
report in the column of where it is in the developer's queue, with its
ticket and how far the work is, drawn by ``static/js/report_board.js`` -
the same script the developer's tracker draws the ticket's copy with.

A question from the developer (PAD-972) comes the same way: the report's
stage is ``question`` with its words, the notice at the top says so, and
the board's window shows the question with a box to answer it in, words
and files (``report_reply_attach`` / ``report_reply_send``).  While any
report is open the app asks after them every
``problem_report.STATUS_AFTER``, so a question reaches a running app.

State: ``shellx.report`` = ``{"available", "busy", "last", "picture",
"capture", "mine", "replies"}``.  Settings (``settings.json`` ``report``): ``name``
and ``hide_paths``, what the form remembers, through the
``on_report_change`` callback; the reports themselves in
``reports_cache.json`` beside settings.json.

One report per problem (PAD-1254): Report a problem asks what it is about,
"Something new" or one of the user's filed reports (the one waiting on
their answer picked).  About a report, the send is a follow-up on it
(``problem_report.send_reply(follow_up=True)``): the words, and as files
the record (facts and the three log tails, ``record_file``) and the
picture, so it lands on that report's ticket instead of filing a new one.
The answer box sends the same record with the answer unless "Include the
app's logs" is unticked.
"""

import logging
import os
import platform
import sys
import threading
import time
import urllib.error

from .. import __version__
from ..core import config, lineage, problem_report, report_machine
from .rpc import RpcError, rpc

log = logging.getLogger(__name__)

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep",
           "Oct", "Nov", "Dec")


def _when(ts):
    try:
        t = time.localtime(float(ts))
    except (TypeError, ValueError, OverflowError):
        return ""
    return "%d %s %d" % (t.tm_mday, _MONTHS[t.tm_mon - 1], t.tm_year)


class ReportMixin:
    """Mixed into ``ShellExtras``; ``_report_init`` runs from its
    ``__init__`` once the window's callbacks are known."""

    def _report_init(self):
        self._rep_settings = dict(self.window.cb.get("initial_report") or {})
        self._rep_path = problem_report.cache_path(config.SETTINGS_FILE)
        self._rep_cache = problem_report.load_cache(self._rep_path)
        self._rep_picture = None        # {"name", "type", "data"}
        self._rep_busy = False
        self._rep_last = None
        self._rep_checking = False
        # answers being put together, per report id: {"files", "busy",
        # "error"}
        self._rep_replies = {}
        # PAD-1795: the machine's logs (core/report_machine.py): which
        # machine, whether it answers, whether they go, the zip once read
        self._rep_m = {"address": "", "state": "none", "include": False,
                       "busy": "", "error": "", "bundle": None, "kept": None,
                       "looked": 0.0, "gen": 0}
        self._rep_m_sending = False
        self._publish_report()
        # the notice, once the window has published its own first state
        # (a banner set during the services' construction is overwritten)
        self.ctx.loop.after_idle(self._report_show_news)
        if self._report_url() and not (
                os.environ.get("PAD_UI_NO_UPDATE_CHECK")
                and not os.environ.get("PAD_REPORTS_URL")):
            self._report_check_status()
            self._report_tick_later()
            # PAD-1795: machine logs that had not gone when the app closed
            if report_machine.waiting(self._rep_cache):
                self._report_machine_retry_later(15)

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _report_url():
        return config.REPORTS_URL

    def _report_mine_view(self):
        out = []
        for m in self._rep_cache.get("mine") or ():
            out.append({"id": m.get("id"), "title": m.get("title") or "",
                        "when": _when(m.get("at")),
                        "state": m.get("state") or "received",
                        "words": problem_report.state_words(m),
                        "message": m.get("message") or "",
                        "seen": m.get("seen", True),
                        "waiting": problem_report.waiting(m),
                        "followable": problem_report.followable(m),
                        "ticket": m.get("ticket") or "",
                        "board": problem_report.board_entry(m)})
        return out

    def _report_replies_view(self):
        out = {}
        for rid, r in self._rep_replies.items():
            out[rid] = {"busy": bool(r.get("busy")), "error": r.get("error"),
                        "files": [{"name": f["name"],
                                   "kb": (len(f["data"]) + 1023) // 1024,
                                   "trimmed": bool(f.get("trimmed"))}
                                  for f in r.get("files") or ()]}
        return out

    def _publish_report(self):
        p = self._rep_picture
        self.set(report={
            "available": bool(self._report_url()),
            "busy": self._rep_busy,
            "last": self._rep_last,
            "picture": ({"name": p["name"], "kb": (len(p["data"]) + 512) // 1024}
                        if p else None),
            "capture": self._report_can_capture(),
            "mine": self._report_mine_view(),
            "checking": self._rep_checking,
            "checked_at": float(self._rep_cache.get("checked_at") or 0),
            "replies": self._report_replies_view(),
            "machine": self._report_machine_view()})

    def _save_report_settings(self, **changes):
        self._rep_settings.update(changes)
        fn = self.window.cb.get("on_report_change")
        if fn is not None:
            fn(dict(self._rep_settings))

    def _report_can_capture(self):
        host = getattr(self.ctx, "host", None)
        return bool(sys.platform in ("win32", "darwin")
                    and host is not None and getattr(host, "window", None))

    def _report_facts(self):
        """The facts as ``[label, value]`` pairs, in the order the record
        shows them.  Everything here is already on the window; nothing
        opens a card."""
        facts = [["App", "v%s" % __version__],
                 ["System", "%s (%s), Python %s" % (
                     platform.platform(), sys.platform,
                     platform.python_version())]]
        mfr = getattr(self.window, "current_mfr", None)
        if mfr is not None:
            era = getattr(mfr, "current_era", "") or ""
            facts.append(["Manufacturer", mfr.display + (
                " (%s)" % era if era else "")])
        tab = ""
        try:
            tab = self.window.current_tab_key()
        except Exception:                               # noqa: BLE001
            pass
        if tab:
            facts.append(["Tab", tab])
        card = ""
        var = self._var_or_none("extract_input_var")
        if var is not None:
            card = (var.get() or "").strip()
        if card:
            words = card
            pr = None
            try:
                pr = lineage.card_print(card)
            except Exception:                           # noqa: BLE001
                pr = None
            if pr and pr.get("print"):
                words += "  print %s" % pr["print"]
                if pr.get("label"):
                    words += "  (%s%s)" % (
                        "official " if pr.get("official") else "",
                        pr["label"])
            facts.append(["Card", words])
        folder = ""
        var = self._var_or_none("write_assets_var")
        if var is not None:
            folder = (var.get() or "").strip()
        if folder:
            facts.append(["Project", folder])
            lin = lineage.read_lineage(folder)
            if lin:
                line, history = lineage.describe(lin)
                if line:
                    facts.append(["Build", line])
                for h in history[-6:]:
                    facts.append(["History", h])
        return facts

    def discord_facts(self):
        """``(facts, paths)`` for a question taken to Discord from the agent panel (PAD-2632): the version, the system,
        the game and the tab, and the paths the post leaves out."""
        system = {"win32": "Windows", "darwin": "macOS"}.get(sys.platform, "Linux")
        facts = [("PAD", "v%s" % __version__), ("System", "%s %s" % (system, platform.release()))]
        mfr = getattr(self.window, "current_mfr", None)
        if mfr is not None:
            era = getattr(mfr, "current_era", "") or ""
            facts.append(("Manufacturer", mfr.display + (" (%s)" % era if era else "")))
        var = self._var_or_none("extract_input_var")
        card = (var.get() or "").strip() if var is not None else ""
        if card:
            facts.append(("Card", os.path.basename(card.replace("\\", "/"))))
        try:
            facts.append(("Tab", self.window.current_tab_key()))
        except Exception:                               # noqa: BLE001
            pass
        return facts, self._report_paths()

    def _report_paths(self):
        """The card's and the projects' paths as typed, which the record
        hides whole when asked: a regex cannot tell where a path with a
        space in it ends (PAD-929)."""
        out = []
        for name in ("extract_input_var", "write_assets_var",
                     "extract_output_var"):
            var = self._var_or_none(name)
            path = (var.get() or "").strip() if var is not None else ""
            if path:
                out.append(path)
        return out

    def _report_record(self, text, name, hide_paths, kind=""):
        tab = ""
        try:
            tab = self.window.current_tab_key()
        except Exception:                               # noqa: BLE001
            pass
        install = problem_report.install_id(self._rep_cache)
        return {"app_version": __version__, "platform": sys.platform,
                "install": install,
                "facts": self._report_facts(),
                "log": problem_report.log_tail(),
                "vpx_log": problem_report.vpx_log_tail(tab),
                "vpx_run_log": dict(zip(("name", "lines"),
                                        problem_report.vpx_run_log_tail(tab))),
                "text": text or "", "name": name or "",
                "hide_paths": bool(hide_paths),
                "paths": self._report_paths(),
                "picture": self._rep_picture, "at": time.time(),
                "kind": kind, **self._report_machine_part()}

    def _report_entry(self, rid):
        for m in self._rep_cache.get("mine") or ():
            if m.get("id") == rid:
                return m
        return None

    def _report_default_about(self):
        """The report Report a problem is about when it opens: the newest
        one waiting on the user's answer, else none (Something new)."""
        asks = [m.get("id") for m in self._rep_cache.get("mine") or ()
                if problem_report.waiting(m) and problem_report.followable(m)]
        return asks[-1] if asks else ""

    # -------------------------------------------------------------- calls
    @rpc
    def report_open(self, prefill=""):
        """The window opened: the facts to show, the log's size, what the
        form remembers and the words an error box handed over.  An old
        ask after the app's own reports is repeated."""
        age = time.time() - float(self._rep_cache.get("checked_at") or 0)
        if age > problem_report.BOARD_STATUS_AFTER:
            self._report_check_status()
        # PAD-1795: does the machine answer?  Its logs are ticked when it does
        self.report_machine_look()
        facts = self._report_facts()
        # the table under the form follows the box too (PAD-929): the
        # same redaction the record gets when it is ticked
        known = self._report_paths()
        hidden = [[label, problem_report.redact(str(value), known=known)]
                  for label, value in facts]
        return {"facts": facts, "facts_hidden": hidden,
                "log_lines": len(problem_report.log_tail()),
                "name": self._rep_settings.get("name") or "",
                "hide_paths": bool(self._rep_settings.get("hide_paths", True)),
                "prefill": prefill or "",
                "about": self._report_default_about(),
                "picture": self.get("report", {}).get("picture"),
                "capture": self._report_can_capture()}

    @rpc
    def report_preview(self, text="", name="", hide_paths=True, about=""):
        """The record exactly as it would be sent."""
        report = self._report_record(text, name, hide_paths,
                                     "follow_up" if about else "")
        return {"text": problem_report.as_text(report)}

    @rpc
    def report_picture(self, mode="pick"):
        """Add a picture to the report: ``pick`` a file, ``clear`` it."""
        if mode == "clear":
            self._rep_picture = None
            self._publish_report()
            return {"picture": None}
        path = self.window.ask_open(
            "report_picture", "Add a picture to the report",
            filetypes=[("Pictures", "*.png *.jpg *.jpeg *.gif *.webp *.bmp"),
                       ("All files", "*.*")])
        if not path:
            return {"picture": self.get("report", {}).get("picture")}
        try:
            data, kind = problem_report.shrink_picture(path)
        except ValueError as e:
            raise RpcError(str(e))
        self._rep_picture = {"name": os.path.basename(path), "type": kind,
                             "data": data}
        self._publish_report()
        return {"picture": self.get("report", {}).get("picture")}

    @rpc
    def report_paste(self, data="", rid=""):
        """Ctrl+V in the window (PAD-975): *data* is the picture the page
        read off the paste, base64; empty, the clipboard is read here (a
        webview that hands the page no picture).  *rid* empty, it becomes
        the report's picture; otherwise a file of the answer to *rid*'s
        question.  ``{"picture": None}``-style answers when there is no
        picture to paste, so the page can let a text paste through."""
        if data:
            try:
                raw = problem_report.decode_pasted(data)
            except ValueError as e:
                raise RpcError(str(e))
        else:
            raw = problem_report.clipboard_picture()
        if not raw:
            return {"pasted": False}
        try:
            pic, kind = problem_report.shrink_picture(raw)
        except ValueError as e:
            raise RpcError(str(e))
        if not rid:
            self._rep_picture = {"name": "pasted picture", "type": kind,
                                 "data": pic}
            self._publish_report()
            return {"pasted": True,
                    "picture": self.get("report", {}).get("picture")}
        if not self._report_waiting(rid):
            raise RpcError("This question is no longer open.")
        r = self._report_reply(rid)
        if len(r["files"]) >= problem_report.REPLY_FILES:
            raise RpcError("At most %d files go with an answer."
                           % problem_report.REPLY_FILES)
        room = problem_report.REPLY_MAX_BYTES - sum(
            len(f["data"]) for f in r["files"])
        if len(pic) > room:
            raise RpcError("The answer can't carry another picture: remove "
                           "a file first.")
        n = sum(1 for f in r["files"]
                if f["name"].startswith("pasted picture")) + 1
        r["error"] = None
        r["files"].append({"name": "pasted picture%s.jpg" % (
            "" if n == 1 else " %d" % n), "type": kind, "data": pic,
            "size": len(pic), "trimmed": False})
        self._publish_report()
        return {"pasted": True, "reply": self._report_replies_view().get(rid)}

    @rpc(loop=False)
    def report_capture(self):
        """A shot of the app's own window, taken a moment after the window
        hid its own dialog (the page unmounts it first).  Off the loop so
        the wait does not freeze the app."""
        host = getattr(self.ctx, "host", None)
        win = getattr(host, "window", None) if host is not None else None
        if win is None:
            raise RpcError("Couldn't take a picture of the window. Add a "
                           "file instead.")
        time.sleep(0.4)
        try:
            from PIL import ImageGrab
            x, y, w, h = int(win.x), int(win.y), int(win.width), int(win.height)
            if sys.platform == "win32":
                im = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
            else:
                im = ImageGrab.grab(bbox=(x, y, x + w, y + h))
            import io
            buf = io.BytesIO()
            im.save(buf, "PNG")
            data, kind = problem_report.shrink_picture(buf.getvalue())
        except Exception as e:                          # noqa: BLE001
            log.info("window capture failed: %s", e)
            raise RpcError("Couldn't take a picture of the window. Add a "
                           "file instead.")
        self._rep_picture = {"name": "the app window", "type": kind,
                             "data": data}
        self.ctx.loop.post(self._publish_report)
        return {"picture": {"name": "the app window",
                            "kb": (len(data) + 512) // 1024}}

    @rpc
    def report_send(self, text="", name="", hide_paths=True, about=""):
        """Send the report.  Bad input is an :class:`RpcError` with the
        words the form shows.  The send runs off the loop: reached, the
        report joins Your reports and a toast says so; unreachable, the
        window is told and offers the file.  *about* a report of the
        user's, it is a follow-up on that one (PAD-1254)."""
        if self._rep_busy:
            raise RpcError("A report is already on its way.")
        report = self._report_record(text, name, hide_paths,
                                     "follow_up" if about else "")
        try:
            problem_report.validate(report)
        except ValueError as e:
            raise RpcError(str(e))
        if self._rep_m["include"] and self._rep_m["busy"]:
            raise RpcError("The machine's logs are still being collected. "
                           "Wait a moment, or untick them to send without.")
        if about:
            return self._report_follow_up(about, report, hide_paths)
        self._save_report_settings(name=report["name"],
                                   hide_paths=bool(hide_paths))
        url = self._report_url()
        if not url:
            raise RpcError("No report service is configured. Save the "
                           "report as a file instead.")
        self._rep_busy = True
        self._rep_last = None
        self._publish_report()
        key = config.REPORTS_APP_KEY

        def _run():
            try:
                out = problem_report.send(url, key, report)
            except problem_report.ReportError as e:
                self.ctx.loop.post(self._report_failed, str(e), False)
                return
            except (urllib.error.URLError, OSError, ValueError) as e:
                log.info("problem report not sent: %s", e)
                self.ctx.loop.post(
                    self._report_failed,
                    "The report service can't be reached right now. Save "
                    "the report as a file and attach it to a message "
                    "instead.", True)
                return
            self.ctx.loop.post(self._report_sent, report, out)
        threading.Thread(target=_run, daemon=True,
                         name="pad-problem-report").start()
        return {"sent": True}

    def _report_follow_up(self, rid, report, hide_paths):
        """Report a problem about one of the user's reports: the words go
        as the follow-up's message, the record and the picture as its
        files, off the loop."""
        m = self._report_entry(rid)
        if m is None or not problem_report.followable(m):
            raise RpcError("That report can't take a follow-up. Pick "
                           "Something new to send this as a report of its "
                           "own.")
        self._save_report_settings(name=report["name"],
                                   hide_paths=bool(hide_paths))
        url = self._report_url()
        if not url:
            raise RpcError("No report service is configured. Save the "
                           "report as a file instead.")
        files = []
        room = problem_report.REPLY_MAX_BYTES
        p = report.get("picture")
        if p and p.get("data"):
            ext = ".jpg" if (p.get("type") or "").endswith("jpeg") else ".png"
            files.append({"name": "picture" + ext, "type": p.get("type") or "",
                          "data": p["data"], "size": len(p["data"]),
                          "trimmed": False})
            room -= len(p["data"])
        try:
            files.insert(0, problem_report.record_file(report, room))
        except ValueError as e:
            raise RpcError(str(e))
        self._rep_busy = True
        self._rep_last = None
        self._publish_report()
        key = config.REPORTS_APP_KEY
        message = report["text"]

        def _run():
            try:
                problem_report.send_reply(url, key, rid, message, files,
                                          follow_up=True)
            except problem_report.ReportError as e:
                self.ctx.loop.post(self._report_failed, str(e), False)
                return
            except (urllib.error.URLError, OSError, ValueError) as e:
                log.info("follow-up not sent: %s", e)
                self.ctx.loop.post(
                    self._report_failed,
                    "The report service can't be reached right now. Save "
                    "the report as a file and attach it to a message "
                    "instead.", True)
                return
            self.ctx.loop.post(self._report_followed, rid, report)
        threading.Thread(target=_run, daemon=True,
                         name="pad-problem-follow-up").start()
        return {"sent": True}

    def _report_followed(self, rid, report=None):
        self._rep_busy = False
        self._rep_picture = None
        report = report or {}
        m = self._report_entry(rid) or {}
        self._rep_last = {"ok": True, "id": rid, "follow_up": True,
                          "title": m.get("title") or "",
                          "ticket": m.get("ticket") or ""}
        if report.get("machine_bundle"):
            self._rep_last["machine"] = True
        self._report_machine_queue(rid, report)
        # a follow-up that answers a question is that answer
        self._rep_replies.pop(rid, None)
        problem_report.note_follow_up_sent(self._rep_cache, rid)
        problem_report.save_cache(self._rep_path, self._rep_cache)
        self._publish_report()
        self._report_show_news()
        self.toast("Added to your report. Thank you.", "success")

    def _report_sent(self, report, out):
        self._rep_busy = False
        self._rep_picture = None
        self._rep_last = {"ok": True, "id": str(out.get("id") or "")}
        if report.get("machine_bundle"):
            self._rep_last["machine"] = True
        if out.get("id"):
            problem_report.remember(self._rep_cache, report, out)
            self._report_machine_queue(out["id"], report)
            problem_report.save_cache(self._rep_path, self._rep_cache)
        self._publish_report()
        self.toast("Report sent. Thank you.", "success")

    def _report_failed(self, message, offline):
        self._rep_busy = False
        self._rep_last = {"ok": False, "error": message, "offline": offline}
        self._publish_report()
        self.toast(message, "warning")

    @rpc
    def report_save(self, text="", name="", hide_paths=True):
        """The same bundle as a .zip the user picks a place for."""
        report = self._report_record(text, name, hide_paths)
        try:
            problem_report.validate(report)
        except ValueError as e:
            raise RpcError(str(e))
        self._save_report_settings(name=report["name"],
                                   hide_paths=bool(hide_paths))
        path = self.window.ask_save(
            "report_zip", "Save the report",
            initialfile=problem_report.default_zip_name(report["at"]),
            filetypes=[("Zip files", "*.zip")], defaultextension=".zip")
        if not path:
            return {"path": ""}
        try:
            problem_report.save_zip(report, path)
        except OSError as e:
            raise RpcError("Couldn't write the file: %s" % e)
        self.toast("Report saved: %s" % os.path.basename(path), "success")
        return {"path": path}

    # ---------------------------------------------------------- the answer
    def _report_tick_later(self):
        self.ctx.loop.after(int(problem_report.STATUS_AFTER * 1000),
                            self._report_tick)

    def _report_tick(self):
        """The background ask, while the app runs: only when a report is
        still open (so a question reaches the user without a restart)."""
        try:
            self._report_check_status()
        finally:
            self._report_tick_later()

    def _report_check_status(self):
        """Ask the service after the app's own reports that have no last
        word yet, off the loop.  One at a time; nothing to ask, no call."""
        url = self._report_url()
        if not url or self._rep_checking:
            return False
        ids = [m["id"] for m in self._rep_cache.get("mine") or ()
               if not problem_report.answered(m)]
        if not ids:
            return False
        self._rep_checking = True
        self._publish_report()
        key = config.REPORTS_APP_KEY

        def _run():
            rows = None
            try:
                rows = problem_report.fetch_status(url, key, ids)
            except (urllib.error.URLError, OSError, ValueError,
                    problem_report.ReportError) as e:
                log.info("report status not reachable: %s", e)
            self.ctx.loop.post(self._report_status_in, rows)
        threading.Thread(target=_run, daemon=True,
                         name="pad-report-status").start()
        return True

    def _report_status_in(self, rows):
        self._rep_checking = False
        if rows is None:
            self._publish_report()
            return
        news = problem_report.apply_status(self._rep_cache, rows)
        self._rep_cache["checked_at"] = time.time()
        problem_report.save_cache(self._rep_path, self._rep_cache)
        self._publish_report()
        if news:
            self._report_show_news()

    def _report_show_news(self):
        """The notice at the top for every report with news the user has
        not seen yet: a question waiting on them first, then the release
        that addressed one, or that it closed."""
        news = [m for m in self._rep_cache.get("mine") or ()
                if m.get("seen") is False]
        if not news:
            self.window.set_banner("report_answer", None)
            return
        asks = [m for m in news if problem_report.waiting(m)]
        m = (asks or news)[-1]
        title = m.get("title") or "your report"
        if asks:
            text = "A question about your report \"%s\"." % title
            if len(news) > 1:
                text += " (%d reports have news.)" % len(news)
            self.window.set_banner("report_answer", {
                "kind": "info", "text": text,
                "actions": [{"id": "view", "label": "Answer it",
                             "primary": True}]})
            return
        if m.get("state") == "released":
            text = "Your report \"%s\" is addressed in v%s." % (
                title, m.get("version") or "?")
        elif m.get("state") == "unknown":
            text = "Your report \"%s\" is no longer on record." % title
        else:
            text = "Your report \"%s\" was looked at and closed." % title
        if len(news) > 1:
            text += " (%d reports have news.)" % len(news)
        if m.get("message"):
            text += " " + m["message"]
        self.window.set_banner("report_answer", {
            "kind": "info", "text": text,
            "actions": [{"id": "view", "label": "Your reports",
                         "primary": True}]})

    def _report_banner_action(self, action):
        if action == "view":
            # a question opens the board at it
            asks = [m.get("id") for m in self._rep_cache.get("mine") or ()
                    if m.get("seen") is False and problem_report.waiting(m)]
            if asks:
                self._open_dialog("reports", focus=asks[-1])
            else:
                self._open_dialog("reports")
            return True
        self.report_mine_seen()
        return True

    @rpc
    def report_mine_seen(self):
        """The user looked: the news is no longer new."""
        changed = False
        for m in self._rep_cache.get("mine") or ():
            if m.get("seen") is False:
                m["seen"] = True
                changed = True
        if changed:
            problem_report.save_cache(self._rep_path, self._rep_cache)
            self._publish_report()
        self.window.set_banner("report_answer", None)
        return True

    @rpc
    def report_board_open(self):
        """Your reports opened: ask after the open ones when the last ask
        is more than a few minutes old, so the board is current."""
        age = time.time() - float(self._rep_cache.get("checked_at") or 0)
        if age > problem_report.BOARD_STATUS_AFTER:
            self._report_check_status()
        return True

    @rpc
    def report_refresh(self):
        """The window's own ask after the reports."""
        return self._report_check_status()

    # --------------------------------------------- the answer to a question
    def _report_reply(self, rid):
        return self._rep_replies.setdefault(rid, {"files": [], "busy": False,
                                                  "error": None})

    def _report_waiting(self, rid):
        for m in self._rep_cache.get("mine") or ():
            if m.get("id") == rid:
                return m if problem_report.waiting(m) else None
        return None

    @rpc
    def report_reply_attach(self, rid=""):
        """Attach files to the answer to *rid*'s question.  Each must fit
        what the answer can still carry; a log too big keeps its tail and
        says so.  The words for a file that cannot go are an RpcError."""
        if not self._report_waiting(rid):
            raise RpcError("This question is no longer open.")
        r = self._report_reply(rid)
        paths = self.window.ask_open(
            "report_reply", "Attach files to your answer",
            filetypes=[("All files", "*.*")], multiple=True)
        if not paths:
            return self._report_replies_view().get(rid)
        if isinstance(paths, str):
            paths = [paths]
        r["error"] = None
        problems = []
        for path in paths:
            if len(r["files"]) >= problem_report.REPLY_FILES:
                problems.append("At most %d files go with an answer."
                                % problem_report.REPLY_FILES)
                break
            room = problem_report.REPLY_MAX_BYTES - sum(
                len(f["data"]) for f in r["files"])
            try:
                f = problem_report.reply_file(path, room)
            except ValueError as e:
                problems.append(str(e))
                continue
            r["files"].append(f)
            if f["trimmed"]:
                self.toast("%s is too big to send whole, so its last part "
                           "goes (the end of a log is the part that "
                           "matters)." % f["name"], "info")
        self._publish_report()
        if problems:
            raise RpcError(" ".join(problems))
        return self._report_replies_view().get(rid)

    @rpc
    def report_reply_remove(self, rid="", index=0):
        r = self._report_reply(rid)
        try:
            del r["files"][int(index)]
        except (IndexError, TypeError, ValueError):
            pass
        self._publish_report()
        return self._report_replies_view().get(rid)

    @rpc
    def report_reply_send(self, rid="", message="", logs=True):
        """Send the answer to *rid*'s question off the UI loop.  Sent, the
        card says so and the report is back to being worked on; a question
        no longer open says so and asks after the reports again.  *logs*
        (PAD-1254, on unless the box is unticked): the record a report
        carries, its facts and three log tails, goes as one more file."""
        if not self._report_waiting(rid):
            raise RpcError("This question is no longer open.")
        r = self._report_reply(rid)
        if r["busy"]:
            raise RpcError("Your answer is already on its way.")
        message = (message or "").strip()
        if not message and not r["files"]:
            raise RpcError("Write an answer or attach a file.")
        if len(message) > problem_report.MAX_REPLY:
            raise RpcError("The answer is too long: keep it under %d "
                           "characters, or attach it as a file."
                           % problem_report.MAX_REPLY)
        url = self._report_url()
        if not url:
            raise RpcError("No report service is configured.")
        files = list(r["files"])
        if logs:
            if len(files) >= problem_report.REPLY_FILES:
                raise RpcError("At most %d files go with an answer: remove "
                               "one, or untick Include the app's logs."
                               % problem_report.REPLY_FILES)
            room = problem_report.REPLY_MAX_BYTES - sum(
                len(f["data"]) for f in files)
            report = self._report_record(
                message, self._rep_settings.get("name") or "",
                self._rep_settings.get("hide_paths", True), "answer")
            report["picture"] = None        # the answer's own files carry those
            try:
                files.append(problem_report.record_file(report, room))
            except ValueError:
                raise RpcError("The files leave no room for the app's logs: "
                               "remove one, or untick Include the app's "
                               "logs.")
        r["busy"] = True
        r["error"] = None
        self._publish_report()
        key = config.REPORTS_APP_KEY

        def _run():
            try:
                problem_report.send_reply(url, key, rid, message, files)
            except problem_report.QuestionClosed as e:
                self.ctx.loop.post(self._report_reply_failed, rid, str(e),
                                   True)
                return
            except problem_report.ReportError as e:
                self.ctx.loop.post(self._report_reply_failed, rid, str(e),
                                   False)
                return
            except (urllib.error.URLError, OSError, ValueError) as e:
                log.info("answer not sent: %s", e)
                self.ctx.loop.post(
                    self._report_reply_failed, rid,
                    "The report service can't be reached right now. Try "
                    "again in a while: your answer stays here.", False)
                return
            self.ctx.loop.post(self._report_reply_sent, rid)
        threading.Thread(target=_run, daemon=True,
                         name="pad-report-reply").start()
        return {"sent": True}

    def _report_reply_sent(self, rid):
        self._rep_replies.pop(rid, None)
        problem_report.note_answer_sent(self._rep_cache, rid)
        problem_report.save_cache(self._rep_path, self._rep_cache)
        self._publish_report()
        self._report_show_news()
        self.toast("Answer sent. Thank you.", "success")

    def _report_reply_failed(self, rid, message, closed):
        r = self._report_reply(rid)
        r["busy"] = False
        r["error"] = message
        self._publish_report()
        self.toast(message, "warning")
        if closed:
            self._report_check_status()

    # ------------------------------------------------ the machine's logs
    # PAD-1795: Include my machine's logs.  The zip is read when the box is
    # ticked, so the window shows what is in it and its size before Send;
    # it goes onto the report as its own message once the service takes it
    # (core/report_machine.py).
    #: how often a zip that could not go yet is tried again
    MACHINE_RETRY_S = 120

    def _report_machine_view(self):
        st = getattr(self, "_rep_m", None)
        if st is None:
            return None
        b = st["bundle"]
        return {"machines": [{"address": m["address"], "label": m["label"]}
                             for m in report_machine.machines()],
                "address": st["address"], "state": st["state"],
                "include": st["include"], "busy": st["busy"],
                "error": st["error"], "kept": st["kept"],
                "bundle": ({k: b[k] for k in ("kb", "contents", "cuts",
                                              "source", "label")}
                           if b else None),
                "waiting": len(report_machine.waiting(self._rep_cache))}

    def _report_machine_part(self):
        """What the machine adds to a record: nothing unless ticked and
        read."""
        st = getattr(self, "_rep_m", None)
        if not st or not st["include"] or not st["bundle"]:
            return {}
        b = st["bundle"]
        return {"machine_bundle": b, "machine_zip": b["data"],
                "machine_logs": report_machine.describe(b)}

    def _report_machine_label(self, address):
        return next((m["label"] for m in report_machine.machines()
                     if m["address"] == address), address)

    @rpc
    def report_machine_look(self, address="", again=False):
        """Ask the machine (the one picked, else the first known) whether it
        answers, off the loop: answering, its logs are ticked and read;
        not, what this computer holds of it is offered instead."""
        st = self._rep_m
        known = [m["address"] for m in report_machine.machines()]
        address = address or st["address"] or (known[0] if known else "")
        if not address:
            st.update(state="none")
            self._publish_report()
            return False
        same = address == st["address"]
        if same and not again and st["state"] in ("looking", "on", "off") \
                and time.time() - st["looked"] < 120:
            return True
        st["gen"] += 1
        gen = st["gen"]
        st.update(address=address, state="looking", include=False, busy="",
                  error="", bundle=None, kept=None, looked=time.time())
        self._publish_report()

        def _run():
            ok = report_machine.answers(address)
            kept = None if ok else report_machine.kept_summary(address)
            self.ctx.loop.post(self._report_machine_answered, gen, ok, kept)
        threading.Thread(target=_run, daemon=True,
                         name="pad-report-machine-look").start()
        return True

    def _report_machine_answered(self, gen, ok, kept):
        st = self._rep_m
        if gen != st["gen"]:
            return
        st.update(state="on" if ok else "off", kept=kept)
        if ok:
            self.report_machine_include(True)
        else:
            self._publish_report()

    @rpc
    def report_machine_include(self, on=True):
        """Tick or untick the machine's logs; ticked, they are read now (from
        the machine when it answers, else from this computer's copy)."""
        st = self._rep_m
        st["include"] = bool(on)
        st["error"] = ""
        if not on or st["bundle"] or st["busy"] or st["state"] not in ("on", "off"):
            self._publish_report()
            return True
        st["gen"] += 1
        gen = st["gen"]
        address, online = st["address"], st["state"] == "on"
        label = self._report_machine_label(address)
        st["busy"] = ("Collecting the logs from %s…" % label if online
                      else "Reading what this computer kept of %s…" % label)
        self._publish_report()

        def _run():
            bundle, error = None, ""
            try:
                if online:
                    from ..core import remote_send
                    m = remote_send.connect(address, look=False)
                    try:
                        bundle = report_machine.gather(m, label)
                    finally:
                        m.close()
                else:
                    bundle = report_machine.gather_kept(address, label)
                    if bundle is None:
                        error = "This computer holds nothing of that machine yet."
            except Exception as e:                      # noqa: BLE001 - said in the window
                log.info("report: machine logs not read: %s", e)
                error = "Couldn't collect the machine's logs: %s" % e
            self.ctx.loop.post(self._report_machine_read, gen, bundle, error)
        threading.Thread(target=_run, daemon=True,
                         name="pad-report-machine").start()
        return True

    def _report_machine_read(self, gen, bundle, error):
        st = self._rep_m
        if gen != st["gen"]:
            return
        st.update(busy="", bundle=bundle, error=error)
        if error:
            st["include"] = False
        self._publish_report()

    def _report_machine_queue(self, rid, report):
        """The report went: its machine logs wait for the service to take
        them, and are tried now.  The window starts afresh next time."""
        b = report.get("machine_bundle")
        if not b or not rid:
            return
        report_machine.queue(self._rep_cache, self._rep_path, rid, b)
        problem_report.save_cache(self._rep_path, self._rep_cache)
        st = self._rep_m
        st["gen"] += 1
        st.update(state="none", include=False, bundle=None, busy="",
                  looked=0.0)
        self._report_machine_send()

    def _report_machine_retry_later(self, seconds=None):
        s = seconds if seconds is not None else float(
            os.environ.get("PAD_REPORT_MACHINE_RETRY_S") or self.MACHINE_RETRY_S)
        self.ctx.loop.after(int(s * 1000), self._report_machine_send)

    def _report_machine_send(self):
        """Try every machine-logs zip still waiting, off the loop."""
        url = self._report_url()
        if not url or self._rep_m_sending \
                or not report_machine.waiting(self._rep_cache):
            return False
        self._rep_m_sending = True
        mine = {"machine_logs": report_machine.waiting(self._rep_cache)}
        key = config.REPORTS_APP_KEY
        path = self._rep_path

        def _run():
            try:
                res = report_machine.send_waiting(mine, path, url, key)
            except Exception as e:                      # noqa: BLE001
                log.info("report: machine logs not sent: %s", e)
                res = []
            self.ctx.loop.post(self._report_machine_sent, res)
        threading.Thread(target=_run, daemon=True,
                         name="pad-report-machine-send").start()
        return True

    def _report_machine_sent(self, res):
        self._rep_m_sending = False
        waiting = self._rep_cache.setdefault("machine_logs", {})
        for rid, said in res:
            if said != "wait":
                waiting.pop(rid, None)
            if said == "sent":
                log.info("report %s: the machine's logs went onto it", rid)
        problem_report.save_cache(self._rep_path, self._rep_cache)
        self._publish_report()
        if any(said == "sent" for _, said in res):
            self.toast("Your machine's logs went onto your report.", "success")
        if waiting:
            self._report_machine_retry_later()
