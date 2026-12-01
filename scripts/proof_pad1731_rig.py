"""PAD-1731 GUI proof: an emptied Replace Text box blanks the line, and a Pinball Brothers
Clonezilla .iso extract builds a game update.

    python scripts/proof_pad1731_rig.py <repo to serve> <out dir> <before|after>

Serves <repo> (this branch, or a main checkout for the before shots) on scratch settings and
captures two screens into <out>:

* ``text``  - a Metallica Remastered-like project (its two-line song titles), "FLAME" selected,
  the New text box emptied and Applied.  Before: the row reverts.  After: it reads (blank).
* ``write`` - a Queen Clonezilla extract with one replaced song, Build pressed.  Before:
  "Cannot identify game".  After: pbq-...-modified.upd built.
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

ROWS = [("MOTH    INTO", 96), ("FLAME", 96), ("MOTH INTO FLAME", 96),
        ("IF    DARKNESS", 96), ("HAD    A    SON", 96), ("IF DARKNESS HAD A SON", 96),
        ("SPIT    OUT", 96), ("THE    BONE", 96), ("SPIT OUT THE BONE", 96),
        ("CREEPING", 96), ("DEATH", 96), ("CREEPING DEATH", 96)]


def main():
    repo, out, which = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, repo)
    from pinball_decryptor.core import text_manifest
    from pinball_decryptor.core.checksums import generate_checksums
    scratch = tempfile.mkdtemp(prefix="pad1731-")

    met = os.path.join(scratch, "Metallica Project")
    text_manifest.save(met, [{"path": "/metallica_spike/game", "original": o, "replacement": "",
                              "budget": b, "grow": True} for o, b in ROWS])

    queen = os.path.join(scratch, "Queen Extract")
    songs = os.path.join(queen, "game", "queen", "audio", "Audio_Master_Files", "Song_Modes")
    os.makedirs(songs)
    for n in ("Who_Wants_To_Live_Forever_11.ogg", "Under_Pressure_04.ogg"):
        with open(os.path.join(songs, n), "wb") as f:
            f.write(b"OggS " + n.encode())
    generate_checksums(queen)
    with open(os.path.join(songs, "Who_Wants_To_Live_Forever_11.ogg"), "wb") as f:
        f.write(b"OggS the user's Under Pressure")
    iso = os.path.join(scratch, "clonezilla-live-queen20d.iso")
    open(iso, "wb").close()
    build = os.path.join(scratch, "Queen PAD Build")
    os.makedirs(build)

    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"write_assets": met, "extract_output": met}}}, f)
    # the once-only donation window would cover the Write Complete dialog
    os.makedirs(os.path.join(scratch, "cfg", "pinball_decryptor"), exist_ok=True)
    open(os.path.join(scratch, "cfg", "pinball_decryptor", "donations_prompted"), "w").close()
    # the host module of <repo>, whatever folder the server is started in
    boot = ("import sys, runpy; sys.path.insert(0, %r); "
            "runpy.run_module('pinball_decryptor.webui.host', run_name='__main__')" % repo)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, "-c", boot],
                                        # the scratch APPDATA hides --user installs (Crypto, PIL)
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

            api("ui.pick_manufacturer", "stern")
            api("ui.set", "write", "assets", met)
            api("ui.select_tab", "text")
            for _ in range(60):
                st = webui_shot.state(url).get("text", {})
                if not st.get("scanning") and st.get("total"):
                    break
                time.sleep(0.5)
            rows = webui_shot.state(url)["text"]["rows"]
            i = next(n for n, r in enumerate(rows) if r["o"] == "FLAME")
            api("text.select", i)
            api("text.apply", "")
            time.sleep(1.5)
            st = webui_shot.state(url)["text"]
            result["text"] = {"row": st["rows"][i], "saved": text_manifest.changed(met)}
            page.screenshot(path=os.path.join(out, "%s_text.png" % which))

            api("ui.pick_manufacturer", "pb")
            api("ui.set", "write", "assets", queen)
            api("ui.set", "write", "upd", iso)
            api("ui.set", "write", "output", build)
            api("ui.set", "write", "filename", "")
            api("ui.select_tab", "write")
            time.sleep(1.5)
            result["write_hint"] = webui_shot.state(url)["write"].get("filename_hint")
            result["write_filename"] = webui_shot.state(url)["write"].get("filename")
            api("write.primary")
            for _ in range(60):
                if not webui_shot.state(url)["write"].get("running"):
                    break
                time.sleep(0.5)
            time.sleep(2)
            result["built"] = sorted(os.listdir(build))
            page.screenshot(path=os.path.join(out, "%s_write.png" % which))
            browser.close()
    finally:
        proc.terminate()
    with open(os.path.join(out, "%s_result.json" % which), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
