"""PAD-2343 proof: Project > Change history, on a scratch Godzilla project with three days of changes.

    python scripts/shot_pad2343.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings, opens the dialog and shoots <prefix>_history.png. With points to go back to
(after): picks an older one, shoots <prefix>_history-confirm.png, goes back in the real app and checks the project's
files, the tabs and the way back again. Prints ok / FAIL a line per check.
"""
import json
import os
import site
import sys
import tempfile
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad2265 import CARD, LAUNCHER  # noqa: E402

DAY = 86400


def wav(path, tone, secs=1):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(bytes((i * tone) % 251 for i in range(16000 * secs)))


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def make_project(repo, scratch):
    """Three days of work on a small extraction. Returns ``(project, edit(day))``."""
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums, history_log, staged_changes
    project = os.path.join(scratch, "Godzilla Extract")
    mine = os.path.join(scratch, "My sounds")
    for i in range(1, 9):
        wav(os.path.join(project, "audio", "idx%04d.wav" % i), i)
    put(os.path.join(project, "text", "strings.tsv"), "id\toriginal\treplacement\n1\tGODZILLA\t\n2\tMOTHRA\t\n")
    put(os.path.join(project, ".extract_source.json"),
        json.dumps({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.16.0"}))
    checksums.generate_checksums(project)
    for n, tone in (("roar.wav", 31), ("theme.wav", 47), ("theme louder.wav", 53)):
        wav(os.path.join(mine, n), tone, 2)
    now = time.time()
    lines = []

    def log(when, *events):
        for ev in events:
            lines.append("%s  %s" % (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(when)), ev))
        put(history_log.path_for(project), "\n".join(lines) + "\n")

    def pick(**kw):
        d = staged_changes.load(project)
        for k, v in kw.items():
            d.setdefault(k, {}).update(v)
        staged_changes.save(project, d)

    def day(n):
        """What was done *n* (0, 1 or 2); returns ``(when, why)`` of the moment after it."""
        if n == 0:
            pick(audio={"audio/idx0001.wav": os.path.join(mine, "roar.wav")})
            log(now - 2 * DAY, "audio  audio/idx0001.wav  replacement picked: " + os.path.join(mine, "roar.wav"))
            return now - 2 * DAY + 60, ""
        if n == 1:
            pick(audio={"audio/idx0002.wav": os.path.join(mine, "theme.wav")}, audio_levels={"audio/idx0002.wav": -3.0})
            put(os.path.join(project, "text", "strings.tsv"),
                "id\toriginal\treplacement\n1\tGODZILLA\tGOJIRA\n2\tMOTHRA\t\n")
            log(now - DAY, "audio  audio/idx0002.wav  replacement picked: " + os.path.join(mine, "theme.wav"),
                "text  GODZILLA -> GOJIRA", "write  build finished: godzilla-mine.raw")
            return now - DAY + 60, "Built godzilla-mine.raw"
        pick(audio={"audio/idx0002.wav": os.path.join(mine, "theme louder.wav")})
        put(os.path.join(project, "text", "strings.tsv"),
            "id\toriginal\treplacement\n1\tGODZILLA\tKING OF THE MONSTERS\n2\tMOTHRA\tQUEEN\n")
        put(os.path.join(project, "modes", "drop_targets", "blocks.json"),
            json.dumps({"name": "drop_targets", "seconds": 30, "scripts": [], "vars": []}))
        log(now - 3600, "audio  audio/idx0002.wav  replacement changed to: %s  (was: %s)"
            % (os.path.join(mine, "theme louder.wav"), os.path.join(mine, "theme.wav")),
            "text  GODZILLA: GOJIRA -> KING OF THE MONSTERS", "text  MOTHRA -> QUEEN")
        return now - 3500, ""
    return project, day


def state(project):
    """Every file a build of the project reads, but for the times."""
    out = {}
    for base, dirs, files in os.walk(project):
        dirs[:] = [d for d in dirs if d not in (".timemachine", ".write_cache")]
        for n in files:
            rel = os.path.relpath(os.path.join(base, n), project).replace("\\", "/")
            if rel in (".history.log", ".hashcache.json", ".pinproj"):
                continue
            with open(os.path.join(base, n), "rb") as f:
                data = f.read()
            if n == ".staged_changes.json":
                data = json.dumps({k: v for k, v in json.loads(data).items()
                                   if v and not k.endswith("_filter")}, sort_keys=True).encode()
            out[rel] = data
    return out


def check(ok, what, more=""):
    print("%s  %s%s" % ("ok  " if ok else "FAIL", what, "" if ok else "  " + str(more)), flush=True)


def differing(a, b):
    return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))


def go_back(page, project, shot, api):
    row = page.locator(".sx-tm-row")

    def go(at):
        row.nth(at).get_by_role("button", name="Go back to this point").click()
        page.wait_for_selector("text=This changes:")
        time.sleep(0.4)

    def finish(n_before):
        page.get_by_role("button", name="Yes").click()
        page.wait_for_function("n => document.querySelectorAll('.sx-tm-row').length > n && "
                               "document.querySelectorAll('.sx-tm-row.now').length === 1", arg=n_before, timeout=30000)
        time.sleep(1.5)

    today = state(project)
    n = row.count()
    go(2)
    page.screenshot(path=shot)
    finish(n)
    then = state(project)
    picks = json.loads(then[".staged_changes.json"])
    check(picks["audio"].get("audio/idx0002.wav", "").endswith("theme.wav"), "yesterday's sound is picked again", picks)
    check(b"GOJIRA" in then["text/strings.tsv"] and b"QUEEN" not in then["text/strings.tsv"], "yesterday's text")
    check("modes/drop_targets/blocks.json" not in then, "today's mode is gone")
    page.screenshot(path=shot.replace("confirm", "back"))
    page.get_by_role("button", name="Close", exact=True).last.click()
    time.sleep(1)
    page.screenshot(path=shot.replace("confirm", "tab"))
    check("theme.wav" in page.inner_text("body"), "the Audio tab shows yesterday's pick")
    check("theme louder.wav" not in page.inner_text("body"), "and no longer today's")
    for tab in ("images", "text", "modes", "defaults", "color", "scenes", "write", "audio"):
        api("ui.select_tab", tab)               # each tab shown (what it holds is saved as it goes)
        time.sleep(0.7)
    api("shellx.change_history")
    page.wait_for_function("document.querySelectorAll('.sx-tm-row.now').length === 1")
    again = state(project)
    check(not differing(then, again), "no tab wrote today's state back", [(then[k].decode()[:900], again[k].decode()[:900]) for k in differing(then, again)])
    n = row.count()
    texts = [row.nth(i).inner_text() for i in range(n)]
    at = next((i for i, t in enumerate(texts) if "Before going back" in t), None)
    check(at is not None, "how it was before going back is in the list", texts)
    go(at)
    finish(n)
    back = state(project)
    check(not differing(today, back), "returning gives today's project", differing(today, back))


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2343-")
    project, day = make_project(repo, scratch)
    try:
        from pinball_decryptor.core import time_machine
    except ImportError:
        time_machine = None
    for n in range(3):
        when, why = day(n)
        if time_machine:
            time_machine.take(project, why, now=when)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "write_original": CARD, "extract_input": "", "era": "spike2"}}}, f)
    _proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_TIME_KEEPER": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1300, "height": 900})
            page.set_default_timeout(15000)
            page.on("pageerror", lambda e: print("FAIL page error", e, flush=True))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            api("ui.set_era", "spike2")
            api("ui.select_tab", "audio")
            time.sleep(3)
            if page.get_by_role("button", name="Got it").count():
                page.get_by_role("button", name="Got it").first.click()
            api("shellx.change_history")
            time.sleep(2)
            if prefix != "before":
                page.wait_for_function("document.querySelectorAll('.sx-tm-row.now').length === 1")
            page.screenshot(path=os.path.join(out, "%s_history.png" % prefix))
            if prefix != "before":
                go_back(page, project, os.path.join(out, "%s_history-confirm.png" % prefix), api)
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
