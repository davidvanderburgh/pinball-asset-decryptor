"""PAD-1669 emulator proof: the match check through the app's own buttons, on a real game in the emulator.

    python scripts/proof_pad1669_rig.py <out dir> --slot N [--repo DIR] [--only a,b] [--no-try] [--shots DIR]

Serves the app from <repo> (default: this tree) hidden and muted on rig slot N (never David's own), on a scratch
project of Godzilla LE 1.16 holding the worked example, Night Harbour, and the starter mode of every game kind (each
in a folder with a dash, as the app names them), all with original placeholder art. Then, in the page (Edge):

 1. Try on the machine on Night Harbour: Try it builds and boots the card, a game is started, the video mode starts
    and plays to its end on its own (nothing pressed): the page's line says how it ended;
 2. for each mode and recording (Night Harbour's win and loss; each kind's bot win): the recording replayed in the
    player (its hash must be the native engine's), then the Match check button: the player's frames, the machine's
    play held at each step for glshot, the verdict and the pairs, copied to <out>/<mode>_<run>/;
 3. with --shots DIR: the after shots (after_vmodes_page.png with the machine's line, after_vmodes_match.png).

<out>/summary.json: per mode and run, the verdict, each step's mean difference and areas, the machine's END against
the app's, and the machine's numbers. A served tree with a runtime broken on purpose (--repo) must give Differs.
"""
import base64
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import webui_shot  # noqa: E402
import rig_scratch  # noqa: E402  (PAD-1706: the scratch is removed when the run ends)
import vm_demo_art  # noqa: E402
from proof_pad1030_rig import LAUNCHER  # noqa: E402

CARD = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"
LABEL = "Godzilla LE 1.16"


def say(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def progress(pct, text, step=None, count=None):
    cmd = [sys.executable, r"C:\Users\david\Documents\development\pad-triage\padtriage_cli.py", "progress", "PAD-1669"]
    cmd += [str(pct)] if pct is not None else []
    cmd += [text]
    if step:
        cmd += ["--step", step]
    if count:
        cmd += ["--count", count]
    import subprocess
    try:  # the dashboard's bar only: a slow or absent triage app never stops a proof
        subprocess.run(cmd, capture_output=True, timeout=30)
    except Exception as e:
        say("  (progress not posted: %s)" % type(e).__name__)


def make_project(project, only):
    from pinball_decryptor.core.video_mode import document as D
    from pinball_decryptor.core.video_mode import kinds as K
    modes = []
    if not only or "night-harbour" in only:
        vm_demo_art.make_mode(os.path.join(project, "modes", "night-harbour"))
        modes.append("night-harbour")
    for kind in K.KINDS:
        slug = "k-" + kind
        if only and slug not in only:
            continue
        md = os.path.join(project, "modes", slug)
        os.makedirs(md)
        doc, art = K.new_doc(kind, slug, K.KINDS[kind]["label"])
        K.write_files(md, doc, art)
        D.save(os.path.join(md, "video_mode.json"), doc)
        modes.append(slug)
    return modes


def recordings(project, slug, scratch):
    """``{run: {"data": bytes, "hash", "steps", "outcome"}}``: the bot's win, and for Night Harbour nothing pressed."""
    from pinball_decryptor.plugins.stern import video_mode_build as VMB
    from pinball_decryptor.plugins.stern import video_mode_match as V
    from pinball_decryptor.core.video_mode import document as D
    md = os.path.join(project, "modes", slug)
    comp, _ = VMB.compile_for_machine(md, D.load(os.path.join(md, "video_mode.json")))
    pack = os.path.join(scratch, slug + ".pack")
    with open(pack, "wb") as f:
        f.write(comp.pack)
    out = {}
    for run, bot in (("win", True), ("loss", False)):
        if run == "loss" and slug != "night-harbour":
            continue
        p = os.path.join(scratch, "%s_%s.inputs" % (slug, run))
        end, _ev = V.record(pack, p, bot=bot)
        with open(p, "rb") as f:
            out[run] = {"data": f.read(), "hash": end["hash"], "steps": int(end["steps"]), "outcome": end["outcome"]}
    return out


def wait_state(url, key, ok, seconds, every=5, on=None):
    t0, last = time.time(), None
    while time.time() - t0 < seconds:
        v = (webui_shot.state(url).get("vmodes") or {}).get(key) or {}
        txt = (v.get("state"), v.get("text"))
        if txt != last:
            last = txt
            say("  %s: %s - %s" % (key, v.get("state"), (v.get("text") or "")[:160]))
            if on:
                on(v)
        if ok(v):
            return v
        time.sleep(every)
    return (webui_shot.state(url).get("vmodes") or {}).get(key) or {}


def open_player(pg, url, slug):
    webui_shot.api(url, "vmodes.select", slug)
    t0 = time.time()
    while time.time() - t0 < 60 and (webui_shot.state(url).get("vmodes") or {}).get("slug") != slug:
        time.sleep(0.5)
    time.sleep(1.5)
    pg.click(".vm-page .pagehead button:has-text('Play')")
    pg.wait_for_function("window.__vmPlayer && window.__vmPlayer.ready", timeout=60000)
    time.sleep(1.5)


def close_player(pg):
    try:
        pg.click("button:has-text('Back to editing')", timeout=5000)
    except Exception:  # noqa: BLE001 - the page may already be back
        pg.keyboard.press("Escape")
    time.sleep(1.0)


def main():
    out = os.path.abspath(sys.argv[1])
    slot = sys.argv[sys.argv.index("--slot") + 1] if "--slot" in sys.argv else ""
    repo = os.path.abspath(sys.argv[sys.argv.index("--repo") + 1]) if "--repo" in sys.argv else REPO
    only = sys.argv[sys.argv.index("--only") + 1].split(",") if "--only" in sys.argv else []
    shots = sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else ""
    if slot not in ("1", "2", "3", "4", "5"):        # never the base rig (an empty or 0 slot is David's own)
        print("refused: --slot must be a rig slot of 1 to 5 taken for PAD-1669, not %r" % slot)
        return 2
    os.makedirs(out, exist_ok=True)
    scratch = rig_scratch.make("pad1669rig-")
    project = os.path.join(scratch, "%s Extract" % LABEL)
    os.makedirs(os.path.join(project, "modes"))
    modes = make_project(project, only)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.16"}, f)
    recs = {m: recordings(project, m, scratch) for m in modes}
    say("modes:", ", ".join(modes))
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher = os.path.join(scratch, "launch1669.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes, "theme": "dark",
                   "emulate_card": CARD, "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                                                     "write_output": scratch}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")      # a rig run is always muted
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "",
           "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-1669",
           "PAD_HIDDEN": "1", "PAD_AUDIO": "0", "PAD_PWLIB": r"C:\tmp\pwlib"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    say("server", url.split("?")[0], "scratch", scratch, "repo", repo)
    summary = {"card": LABEL, "repo": repo, "modes": {}}
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"])
            pg = b.new_page(viewport={"width": 1600, "height": 1000})
            pg.on("pageerror", lambda e: say("PAGE ERROR:", e))
            pg.goto(url)
            pg.wait_for_function("window.__padReady === true", timeout=90000)
            webui_shot.api(url, "ui.select_tab", "vmodes")
            t0 = time.time()
            while time.time() - t0 < 60 and not (webui_shot.state(url).get("vmodes") or {}).get("modes"):
                time.sleep(0.5)
            try:
                pg.click("button:has-text('Hide log')", timeout=3000)
            except Exception:  # noqa: BLE001
                pass
            first = modes[0]
            if "--no-try" not in sys.argv:
                # 1. Try on the machine: built, booted, a game, the mode at once, played to its end on its own
                webui_shot.api(url, "vmodes.select", first)
                time.sleep(2)
                progress(55, "Proof: Try on the machine on %s (Try it builds and boots Godzilla LE 1.16)" % first)
                pg.click(".vm-page .pagehead button:has-text('Try on the machine')")
                seen = []
                v = wait_state(url, "vm_machine", lambda v: v.get("state") in ("ended", "failed"), 3600,
                               on=lambda v: seen.append([v.get("state"), v.get("text")]))
                summary["try"] = {"final": v, "seen": seen}
                if shots:
                    pg.screenshot(path=os.path.join(shots, "after_vmodes_page.png"))
                if v.get("state") != "ended":
                    say("Try on the machine failed:", v.get("text"))
                    return 2
            # 2. the match check on each mode and recording
            todo = [(m, run) for m in modes for run in recs[m]]
            for k, (m, run) in enumerate(todo):
                r = recs[m][run]
                say("match:", m, run, r["steps"], "steps, hash", r["hash"])
                progress(None, "%s %s: match check on the machine" % (m, run), step="match", count="%d/%d" % (k, len(todo)))
                open_player(pg, url, m)
                rec = {"data": base64.b64encode(r["data"]).decode("ascii"), "seed": 1, "level": 0, "card": -1,
                       "audio_offset": 0, "steps": r["steps"], "hash": r["hash"]}
                pg.evaluate("r => { window.__vmPlayer.run.speed = 8; window.__vmPlayer.replay(r); }", rec)
                pg.wait_for_function("window.__vmPlayer.verdict()", timeout=600000)
                verdict = pg.evaluate("window.__vmPlayer.verdict()")
                pg.click(".vmp-dock button:has-text('Match check')")
                res = wait_state(url, "vm_match", lambda v: v.get("state") in ("done", "failed"), 3600, every=5)
                mach = (webui_shot.state(url).get("vmodes") or {}).get("vm_machine") or {}
                dst = os.path.join(out, "%s_%s" % (m, run))
                os.makedirs(dst, exist_ok=True)
                for row in res.get("steps") or []:
                    if row.get("pair") and os.path.isfile(row["pair"]):
                        shutil.copy(row["pair"], dst)
                summary["modes"]["%s_%s" % (m, run)] = {
                    "app_verdict": verdict, "ok": res.get("ok"), "text": res.get("text"), "same_end": res.get("same_end"),
                    "end": res.get("end"), "app_hash": res.get("app_hash"), "stats": res.get("stats") or mach.get("stats"),
                    "steps": [{k2: row.get(k2) for k2 in ("step", "ok", "mean", "areas", "text")} for row in res.get("steps") or []]}
                say("  ->", res.get("state"), res.get("ok"), res.get("text"))
                if shots and m == "night-harbour" and run == "loss":
                    pg.screenshot(path=os.path.join(shots, "after_vmodes_match.png"))
                    rows = pg.locator(".vmp-mrow")
                    if rows.count():
                        rows.nth(rows.count() - 2 if rows.count() > 1 else 0).click()
                        time.sleep(1.5)
                        pg.screenshot(path=os.path.join(shots, "after_vmodes_match_pair.png"))
                        pg.keyboard.press("Escape")
                        time.sleep(0.5)
                close_player(pg)
                with open(os.path.join(out, "summary.json"), "w", encoding="utf-8") as f:
                    json.dump(summary, f, indent=1, default=str)
            progress(None, "match checks done", step="match", count="%d/%d" % (len(todo), len(todo)))
            b.close()
        return 0
    finally:
        with open(os.path.join(out, "summary.json"), "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=1, default=str)
        try:
            webui_shot.api(url, "ui.select_tab", "emulate")
            st = webui_shot.state(url).get("emulate", {})
            if st.get("up") or st.get("running"):
                webui_shot.api(url, "emulate.toggle")
                time.sleep(20)
        except Exception as e:                        # noqa: BLE001
            print("stop:", e, flush=True)
        proc.terminate()
        try:
            proc.wait(timeout=30)
        except Exception:                             # noqa: BLE001
            pass
        shutil.rmtree(scratch, ignore_errors=True)    # the built card: 3.6 GB a run, on a C: that fills


if __name__ == "__main__":
    sys.exit(main() or 0)
