"""PAD-2343 proof: a real card built after going back is the card built that day, byte for byte
(a zip update: member for member, since a zip is stamped with the time it was made).

    python scripts/e2e_pad2343.py <work dir> <original card> <maker key> [extract] [cards]

The app itself runs (no window): its Extract, its Write, its Change history.  <work dir>/p is the scratch project and
``states.py`` beside it says what "yesterday" and "today" change (yesterday(p, src), today(p, src)).  Every build has
the same name and is deleted once its checksum is taken.  Nothing else is written.
"""
import hashlib
import importlib.util
import json
import os
import pathlib
import sys
import time
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ["PAD_TIME_KEEPER"] = "1"

T0 = time.time()


def say(*a):
    print("%6.0fs" % (time.time() - T0), *a, flush=True)


class Yes(list):
    """Answers every question with yes (or the first button that goes on)."""

    def __init__(self, w):
        super().__init__()
        self.w = w

    def __bool__(self):
        return True

    def pop(self, _i=0):
        spec = self.w.asked[-1]
        ids = [b["id"] for b in spec.get("buttons") or [{"id": "ok"}]]
        got = next((i for i in ("yes", "ok") if i in ids), ids[0])
        say("  asked: %s | %s -> %s" % (spec.get("title"), " ".join(str(spec.get("message", "")).split())[:300], got))
        return got


def wait(w, pred, what, limit=5400):
    end = time.time() + limit
    while time.time() < end:
        w.drain(60)
        if pred():
            return
        time.sleep(0.25)
    raise SystemExit("timed out: " + what)


def digest(path):
    """The file's checksum; a zip (stamped with the time it was made) by what it holds: every name and its bytes."""
    h = hashlib.sha256()
    if str(path).lower().endswith(".zip"):
        with zipfile.ZipFile(path) as z:
            for i in sorted(z.infolist(), key=lambda i: i.filename):
                h.update(("%s|%d|%08x\n" % (i.filename, i.file_size, i.CRC)).encode())
        return h.hexdigest()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def main():
    from pinball_decryptor.core import project_file, staged_changes, time_machine as TM
    from tests.webui_harness import web_app
    work, card, key = pathlib.Path(sys.argv[1]).resolve(), os.path.normpath(sys.argv[2]), sys.argv[3]
    steps = sys.argv[4:] or ["extract", "cards"]
    p, out = work / "p", work / "out"
    out.mkdir(parents=True, exist_ok=True)
    spec = importlib.util.spec_from_file_location("states", str(work / "states.py"))
    with web_app(work / "home", mfr=key) as w:
        win = w.app.window
        real = win.append_log

        def log(text, level="info", *a, **k):
            if level in ("error", "warning", "success"):
                say("  [%s] %s" % (level, str(text)[:260]))
            return real(text, level, *a, **k)
        win.append_log = log
        w.answers = Yes(w)
        idle = lambda: not win._is_running() and not w.state("shellx").get("job")     # noqa: E731

        if "extract" in steps:
            w.run(win.extract_input_var.set, card)
            w.run(win.extract_output_var.set, str(p))
            w.run(w.app._start_extract)
            wait(w, idle, "extract")
            say("extracted", sorted(os.listdir(p)))
        if "cards" not in steps:
            return
        states = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(states)

        def open_it():
            staged_changes.look_again()
            w.run(w.app._apply_project_folder, str(p), project_file.load_anchor(str(p)))
            w.drain(60)

        def build(name):
            for f in out.iterdir():
                f.unlink()
            w.run(win.write_upd_var.set, card)
            w.run(win.write_assets_var.set, str(p))
            w.run(win.write_output_var.set, str(out))
            t = time.time()
            w.run(w.app._start_write)
            wait(w, idle, "build " + name)
            files = sorted(f for f in out.iterdir() if f.is_file() and f.stat().st_size > 100000)
            got = {f.name: digest(f) for f in files}
            say("BUILD", name, "%.0fs" % (time.time() - t), {k: (v[:16], (out / k).stat().st_size) for k, v in got.items()})
            return got

        def go(pid):
            asked = len(w.asked)
            w.call("shellx.tm_open")
            wait(w, lambda: not (w.state("shellx").get("tm") or {"busy": 1}).get("busy"), "list")
            w.call("shellx.tm_go", pid)
            wait(w, lambda: len(w.asked) > asked and idle(), "going back")
            w.drain(60)

        res = {}
        states.yesterday(str(p), str(work))
        open_it()
        res["A"] = build("yesterday")
        res["A again"] = build("yesterday again")
        day = next(q["id"] for q in TM.points(str(p)))
        say("yesterday's point", day, [m["why"] for m in TM.point(str(p), day).get("marks", [])])
        states.today(str(p), str(work))
        open_it()
        res["B"] = build("today")
        go(day)
        res["A back"] = build("yesterday, gone back to")
        back = next(q["id"] for q in TM.points(str(p)) if q.get("safety"))
        go(back)
        res["B back"] = build("today, returned to")
        ok = True
        for a, b, same in (("A", "A again", True), ("A", "B", False), ("A", "A back", True), ("B", "B back", True)):
            good = bool(res[a]) and (res[a] == res[b]) is same
            ok &= good
            say("%s  %s %s %s" % ("ok  " if good else "FAIL", a, "==" if same else "!=", b))
        for f in out.iterdir():
            f.unlink()
        say("kept copies: %.1f MB in %d points" % (TM.usage(str(p)) / 1e6, len(TM.points(str(p)))))
        say("ALL OK" if ok else "NOT THE SAME")
        (work / "result.json").write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
