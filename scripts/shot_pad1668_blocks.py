"""PAD-1668 proof shots: a blocks mode that plays a video mode, in the block editor and on the printable rules sheet.

    python scripts/shot_pad1668_blocks.py <repo> <out_dir> <prefix>

<repo> is the source tree to serve (the ticket branch, or a ``git archive`` of main for the "before" shot). A Godzilla
LE 1.16 project holds the video mode SCOOP RAID (scripts/pad1668_project.py: Night Harbour cut to two phases, original
placeholder art) and the blocks mode VIDEO SCOOP. Writes <out_dir>/<prefix>_blocks_video.png: VIDEO SCOOP's scripts -
the right scoop starts it, it plays SCOOP RAID with a multiplier of 2, and when that is over a multiball of 1 + the
phases won starts and the best points are kept; the palette open at its Video modes group. Main has none of that: its
before shot is the same mode with only what main can say (the scoop starts it, a log line) and the palette as it is.
Also <prefix>_rules_sheet.png: the project's printable rules sheet (after: VIDEO SCOOP plays the video mode, and SCOOP
RAID has a section of its own: its phases and what it pays).
"""

import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad232 as S  # noqa: E402
import webui_shot  # noqa: E402
import pad1668_project as P  # noqa: E402


def _project(scratch, name):
    project = os.path.join(scratch, name)
    os.makedirs(project)
    card = "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": os.path.join(project, card), "input_name": card}, f)
    return project


def main():
    repo = os.path.abspath(sys.argv[1])
    out_dir = os.path.abspath(sys.argv[2])
    prefix = sys.argv[3]
    sys.path.insert(0, repo)
    from pinball_decryptor.plugins.stern import block_modes as BM

    scratch = tempfile.mkdtemp(prefix="pad1668b-")
    project = _project(scratch, "Godzilla LE 1.16 Extract")
    P.make(project)                                   # the video mode, and blocks.json written straight
    full = P.blocks_program("Right scoop")
    slug, _path = BM.new_blocks_mode(project, "VIDEO SCOOP", example="ramps")
    p = BM.load(project, slug)
    has = hasattr(BM, "VIDEO_RESULTS")
    if has:
        for k in ("seconds", "vars", "scripts", "ends_on_drain"):
            p[k] = full[k]
    else:                                             # main: only what it can say
        p["seconds"] = 0
        p["vars"] = []
        p["scripts"] = [{"hat": {"kind": "shot", "shot": "Right scoop", "when": "idle"}, "do": [{"op": "start_mode"}]},
                        {"hat": {"kind": "mode_start"}, "do": [{"op": "log", "text": "VIDEO SCOOP began"}]}]
    BM.save(project, slug, p)
    import shutil
    shutil.rmtree(os.path.join(project, "modes", P.BLOCKS), ignore_errors=True)   # the builder's copy: one VIDEO SCOOP
    proc, url = S._serve(repo, scratch, project)
    try:
        def blocks(page):
            webui_shot.api(url, "modes.select", slug, "code")
            time.sleep(3)
            page.evaluate("""() => { const t = [...document.querySelectorAll('.bk-ws *')].find((e) =>
                  /^(Play the video mode|When the mode starts)$/.test((e.textContent || '').trim()) && e.children.length === 0);
                if (t) t.scrollIntoView({block: 'start'});
                const pal = document.querySelector('.bk-palette'); if (pal) {
                  const h = [...pal.querySelectorAll('*')].find((e) => /^(Video modes|Menus)$/.test(e.textContent || '')
                    && e.children.length === 0); if (h) h.scrollIntoView(); } }""")
            time.sleep(1)
            out = os.path.join(out_dir, "%s_blocks_video.png" % prefix)
            page.screenshot(path=out)
            print("shot", out, flush=True)
        S._shoot(url, blocks, height=1900)
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
