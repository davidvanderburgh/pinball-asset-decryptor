"""PAD-1686 (PR #56) proof: the Select card tab's "Existing extraction" box on a real card.

    python scripts/shot_pad1686.py extract <card> <project dir>
        a real Extract of <card> into <project dir> through the served app; waits until the
        extraction's record carries the whole-card hash (card_sha256) the PR adds
    python scripts/shot_pad1686.py shots <repo> <out dir> <card> <project dir> [<other card>] [--prefix after|before]
        the Select card tab with <card> picked.  before: as main has it (no box).  after: the box
        on an empty folder (not viable), on <project dir> (viable, with what changed) and, with
        <other card> picked, on <project dir> again (another card's extraction).

Scratch settings and app data (webui_shot), so David's own settings, hash cache and recent
projects are never touched.  Writes <prefix>_card*.png and verdicts.json (the box's state per step).
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
if __name__ == "__main__":         # the sound decoder's spawned workers import this file
    sys.argv = ["host"] + sys.argv[1:]
    sys.exit(host.main())
'''


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def _serve(repo, card, project, scratch):
    launcher = os.path.join(scratch, "launch1686.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "theme": "dark",
                   "manufacturers": {"stern": {"extract_input": card, "extract_output": project,
                                               "write_assets": project,
                                               "write_output": os.path.join(scratch, "build")}}}, f)
    import site
    return webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                   extra_env={"PYTHONPATH": site.getusersitepackages()})


def _wait(what, ok, seconds=120, every=0.5):
    t0 = time.time()
    while time.time() - t0 < seconds:
        got = ok()
        if got:
            return got
        time.sleep(every)
    raise SystemExit("timed out waiting for " + what)


def extract(card, project):
    repo = os.path.dirname(HERE)
    scratch = tempfile.mkdtemp(prefix="pad1686-x-")
    os.makedirs(project, exist_ok=True)
    proc, url = _serve(repo, card, project, scratch)
    rec = os.path.join(project, ".extract_source.json")
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        time.sleep(3)
        print("start:", webui_shot.api(url, "extract.start"), flush=True)
        t0 = time.time()

        def done():
            try:
                with open(rec, encoding="utf-8") as f:
                    return json.load(f).get("card_sha256")
            except (OSError, ValueError):
                return None
        digest = _wait("the extraction's card hash", done, seconds=3600, every=5)
        print("extracted in %.0f s; card_sha256 %s" % (time.time() - t0, digest), flush=True)
    finally:
        proc.terminate()
        print("server log:", os.path.join(scratch, "server.log"))


def shots(repo, out, card, project, other, prefix):
    after = prefix == "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1686-s-")
    empty = os.path.join(scratch, "empty folder")
    os.makedirs(empty)
    proc, url = _serve(repo, card, project, scratch)
    verdicts = {}

    def existing():
        return (webui_shot.state(url).get("extract") or {}).get("existing") or {}

    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge")
            pg = b.new_page(viewport={"width": 1400, "height": 1000})
            pg.goto(url)
            pg.wait_for_function("window.__padReady === true", timeout=90000)
            webui_shot.api(url, "ui.select_tab", "card")
            time.sleep(6)

            def shot(name):
                time.sleep(1.5)
                box = pg.locator(".c-page").first.bounding_box()
                pg.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)),
                              clip={"x": box["x"], "y": box["y"], "width": box["width"],
                                    "height": min(box["height"], 1000 - box["y"])})

            if after:
                # the open project (the settings name it) is checked by itself (PAD-421's follow)
                verdicts["opened"] = _wait("the open project's check", lambda: existing().get(
                    "state") in ("viable", "bad") and "Counting" not in (existing().get("changes") or "x")
                    and existing(), seconds=600)
            shot("card")
            if not after:
                return
            webui_shot.api(url, "extract.check_existing", empty)
            verdicts["empty"] = _wait("the empty folder's answer", lambda: existing().get(
                "state") == "bad" and existing())
            shot("card_not_viable")
            webui_shot.api(url, "extract.check_existing", project)
            verdicts["project"] = _wait("the project's answer", lambda: existing().get(
                "state") == "viable" and "Counting" not in (existing().get("changes") or "x")
                and existing(), seconds=600)
            shot("card_viable")
            if other:
                verdicts["other_card"] = other_card(url, other, project, existing)
                # the card switch offers "New project for this card" (PAD-435): close it
                pg.keyboard.press("Escape")
                time.sleep(1)
                shot("card_other")
            b.close()
    finally:
        with open(os.path.join(out, "%s_verdicts.json" % prefix), "w", encoding="utf-8") as f:
            json.dump(verdicts, f, indent=1)
        proc.terminate()


def other_card(url, other, project, existing):
    """Pick *other* as the card (the tab's own recent-path rpc), then check *project* against it."""
    webui_shot.api(url, "extract.use_recent", "input", other)
    _wait("the other card picked", lambda: existing().get("card") != other or True, seconds=5)
    time.sleep(4)
    webui_shot.api(url, "extract.check_existing", project)
    return _wait("the other card's answer", lambda: existing().get("card") == other and existing().get(
        "state") in ("bad", "viable") and existing(), seconds=600)


if __name__ == "__main__":
    if sys.argv[1] == "extract":
        extract(os.path.abspath(sys.argv[2]), os.path.abspath(sys.argv[3]))
    else:
        a = [x for x in sys.argv[2:] if not x.startswith("--") and x not in ("after", "before")]
        shots(os.path.abspath(a[0]), os.path.abspath(a[1]), a[2], a[3], a[4] if len(a) > 4 else "",
              _arg("--prefix", "after"))
