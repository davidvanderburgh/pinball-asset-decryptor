"""PAD-2746 proof shots: the Try it card of the Modes tab for every maker whose Blocks modes it ships for.

    python scripts/shot_pad2746.py <out dir> <before|after> [maker ...]

Serves the app this script lies in (a copy of it in another checkout shows that one) on scratch settings and a scratch
mode, one server a maker, all at the same time. No game is started; that is scripts/rig_pad2392.py --live's job."""
import importlib
import json
import os
import re
import shutil
import site
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad2392 as PP  # noqa: E402
import rig_pad2392 as R  # noqa: E402

GAMES = {"bof": "dune", "pb": "alien", "spooky": "beetlejuice", "ap": "houdini", "dp": "tbl", "jjp": "gnr",
         "pinheck": ""}


def one(who, out, prefix):
    maker, label, stock = R.GAMES[GAMES[who]] if GAMES.get(who) else ("spooky", "rob_zombie-V026", r"Spooky\rzupdate_V26.zip")
    ns, plugin, _core, env_name = R.MAKER[maker]
    scratch = tempfile.mkdtemp(prefix="PAD-2746-shot-")
    own = {env_name: os.path.join(scratch, "modes")}
    os.environ.update(own)
    if maker in ("ap", "dp"):
        from pinball_decryptor.plugins import proc_modes
        M = proc_modes.maker(plugin)
    else:
        M = importlib.import_module("pinball_decryptor.plugins." + plugin)
    folder = M.title_dir(label) if maker == "jjp" else M.title_dir(label, seed=False)
    PP.write_mode(folder, "left_orbit", *([PP.MODE + "code = watch_proof\n"] if maker == "jjp" else []))
    if maker == "jjp":                      # as its editor saves it: the C++ its blocks make lies beside it
        with open(os.path.join(folder, "watch_proof.blocks.json"), encoding="utf-8") as f:
            program = json.load(f)
        M.save_blocks(label, "watch_proof.mode", program)
    settings, launcher = os.path.join(scratch, "settings.json"), os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(R.LAUNCHER % R.REPO)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker}, f)
    _proc, url = R.webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                           extra_env=dict(own, PYTHONPATH=site.getusersitepackages()))
    api = R.webui_shot.api
    try:
        api(url, "ui.pick_manufacturer", maker)
        if stock:
            api(url, "ui.set", "extract", "input", os.path.join(R.IMAGES, stock))
        api(url, "ui.select_tab", "modes")
        time.sleep(3)
        if maker == "jjp":
            api(url, "modes.jjp_set_iso", os.path.join(R.IMAGES, stock))
        api(url, "modes.%s_open" % ns, "watch_proof.mode")
        time.sleep(2)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge")
            page = b.new_page(viewport={"width": 1280, "height": 900})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); "
                                 "localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            card = page.locator(".card", has=page.get_by_role("button", name=re.compile("^(Try it|Let a bot play it)$"))).last
            card.scroll_into_view_if_needed(timeout=30000)
            page.wait_for_timeout(800)
            card.screenshot(path=os.path.join(out, "%s_modes_tryit_%s.png" % (prefix, who)))
            print(who, "|", " ".join(card.inner_text().split())[:400], flush=True)
            b.close()
    finally:
        R.webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


def main():
    out, prefix, makers = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3:] or list(GAMES)
    os.makedirs(out, exist_ok=True)
    if len(makers) == 1:
        return one(makers[0], out, prefix)
    jobs = [subprocess.Popen([sys.executable, __file__, out, prefix, m]) for m in makers]
    return max(j.wait() for j in jobs)


if __name__ == "__main__":
    sys.exit(main())
