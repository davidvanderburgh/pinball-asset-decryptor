r"""PAD-2770 proof: the Emulate tabs with a project open (its changes played without a Write).

    python scripts/shot_pad2770.py <out_dir> <before|after> <images folder> <ap project> <bof project>

Pinball Brothers gets a made-up project folder; nothing is started and the images are only read.
"""

import json
import os
import shutil
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
import webui_shot  # noqa: E402


def main():
    out, when, images, ap, bof = [os.path.abspath(a) if n != 1 else a for n, a in enumerate(sys.argv[1:6])]
    scratch = tempfile.mkdtemp(prefix="pad2770_shot_")
    pb = os.path.join(scratch, "Predator")
    os.makedirs(pb)
    with open(os.path.join(pb, ".checksums.md5"), "w", encoding="utf-8") as f:
        f.write("d41d8cd98f00b204e9800998ecf8427e *game/readme.txt\n")
    rows = [("ap", "emulate_ap", "ap_emulate_pkg", os.path.join(images, "AP", "houdini-gamecode_21.10.25.pkg"), ap),
            ("bof", "emulate_bof", "bof_emulate_fun", os.path.join(images, "BoF", "dune.fun"), bof),
            ("pb", "emulate_pb", "pb_emulate_file",
             os.path.join(images, "Pinball Brothers", "pbpp_predator_game_1_0.upd"), pb)]
    for r in rows:
        assert os.path.isfile(r[3]) and os.path.isdir(r[4]), r
    settings = os.path.join(scratch, "settings.json")
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PAD_UI_NO_UPDATE_CHECK": "1", "PAD_LIBRARY_URL": "http://127.0.0.1:9/index.json"}
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge")
            for maker, ns, field, image, project in rows:
                with open(settings, "w", encoding="utf-8") as f:
                    json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False,
                               "last_manufacturer": maker,
                               "manufacturers": {maker: {"extract_input": image, "write_original": image,
                                                         "write_assets": project, "extract_output": project,
                                                         field: image}}}, f)
                side = os.path.join(scratch, maker)
                os.makedirs(side)
                url = webui_shot.start_server(settings, side, extra_env=env)[1]
                page = b.new_page(viewport={"width": 1300, "height": 860})
                page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                     " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
                page.goto(url)
                page.wait_for_function("window.__padReady === true", timeout=60000)
                webui_shot.api(url, "ui.select_tab", ns)
                webui_shot.api(url, "ui.set", ns, {"ap": "pkg", "bof": "fun"}.get(maker, "file"), image)
                time.sleep(6)
                page.mouse.move(2, 500)
                time.sleep(.5)
                page.screenshot(path=os.path.join(out, "%s_emulate_%s.png" % (when, maker)))
                st = webui_shot.state(url)
                print(maker, st["shell"].get("tab"), {k: st[ns].get(k) for k in ("pkg", "fun", "file", "project")})
                page.close()
                webui_shot.stop_all()
            b.close()
    finally:
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
