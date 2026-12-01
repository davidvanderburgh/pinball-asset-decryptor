"""PAD-1732 GUI proof: the Text tab for Pinball Brothers games.

    python scripts/proof_pad1732_rig.py <repo to serve> <out dir> <before|after> <project> <upd>

Serves <repo> (this branch, or a main checkout for the before shots) on scratch settings, with
Pinball Brothers picked and a copy of <project> (a Queen extract of <upd>, with no
text/strings.tsv: one extracted before this ticket) as the project, and captures:

* ``text``  - the Text tab: before, Pinball Brothers has no Text tab (the shot shows the tab
  row); after, the game programs' lines listed, "REPLAY AT" edited to "FREE GAME".
* ``write`` - Build pressed with <upd> as the original.  After: the log names the program the
  text edit was patched into.
"""
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402


def _wait(url, ns, key, want, tries=120):
    for _ in range(tries):
        st = webui_shot.state(url).get(ns, {})
        if bool(st.get(key)) == want:
            return st
        time.sleep(0.5)
    return webui_shot.state(url).get(ns, {})


def main():
    repo, out, which, src, upd = (os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]),
                                  sys.argv[3], sys.argv[4], sys.argv[5])
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1732-")
    project = os.path.join(scratch, "Queen Extract")
    shutil.copytree(src, project, ignore=shutil.ignore_patterns("text"))
    build = os.path.join(scratch, "Queen PAD Build")
    os.makedirs(build)

    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "pb",
                   "manufacturers": {"pb": {"write_assets": project,
                                            "extract_output": project}}}, f)
    os.makedirs(os.path.join(scratch, "cfg", "pinball_decryptor"), exist_ok=True)
    open(os.path.join(scratch, "cfg", "pinball_decryptor", "donations_prompted"), "w").close()
    boot = ("import sys, runpy; sys.path.insert(0, %r); "
            "runpy.run_module('pinball_decryptor.webui.host', run_name='__main__')" % repo)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, "-c", boot],
                                        extra_env={"PYTHONUSERBASE": os.path.join(
                                            os.environ["APPDATA"], "Python")})
    result = {}
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api = lambda *a: webui_shot.api(url, *a)       # noqa: E731

            api("ui.pick_manufacturer", "pb")
            api("ui.set", "write", "assets", project)
            tabs = {t["ns"]: t for t in webui_shot.state(url)["shell"]["tabs"]}
            result["text_tab_visible"] = bool(tabs.get("text", {}).get("visible"))
            if result["text_tab_visible"]:
                api("ui.select_tab", "text")
                time.sleep(1)
                st = _wait(url, "text", "scanning", False)
                rows = st.get("rows") or []
                result["rows"] = len(rows)
                i = next(n for n, r in enumerate(rows) if r["o"] == "REPLAY AT")
                api("text.select", i)
                api("text.apply", "FREE GAME")
                time.sleep(1)
                api("ui.set", "text", "search", "REPLAY AT")
                time.sleep(1.5)
                st = webui_shot.state(url)["text"]
                result["row"] = st["rows"][i]
                result["budget"] = st.get("budget")
            else:
                api("ui.select_tab", "extract")
                time.sleep(1.5)
            page.screenshot(path=os.path.join(out, "%s_text.png" % which))

            api("ui.set", "write", "upd", upd)
            api("ui.set", "write", "output", build)
            api("ui.set", "write", "filename", "")
            api("ui.select_tab", "write")
            time.sleep(1.5)
            result["grow_option"] = bool(webui_shot.state(url)["write"].get("text_grow_cap"))
            try:
                api("write.primary")
            except OSError as e:           # a dialog holds the call: shoot it as it is
                result["write_primary"] = repr(e)
            time.sleep(1)
            _wait(url, "write", "running", False, tries=240)
            time.sleep(2)
            result["built"] = sorted(os.listdir(build))
            page.screenshot(path=os.path.join(out, "%s_write.png" % which))
            browser.close()
    finally:
        proc.terminate()
    if result.get("built"):
        import tarfile
        path = os.path.join(build, [b for b in result["built"] if b.endswith(".upd")][0])
        with tarfile.open(path, "r:gz") as t:
            data = t.extractfile("./game/queen/vidprog").read()
        result["upd_has_FREE_GAME"] = b"\0FREE GAME\0" in data
    with open(os.path.join(out, "%s_result.json" % which), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
