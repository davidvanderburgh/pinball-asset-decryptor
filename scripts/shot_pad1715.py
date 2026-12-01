"""PAD-1715 proof shots: a blocks mode's challenge hat names its start menu folder, and the mystery award is an event,
on a Godzilla LE 1.16 project.

    python scripts/shot_pad1715.py <repo> <out_dir> <prefix>

<repo> is the source tree to serve (the ticket branch, or a ``git archive`` of main for the "before" shots).
Writes <out_dir>/<prefix>_blocks_challenge.png: the blocks mode TITAN CLASH - When the player picks the challenge (a new
challenge of its own, in the menu's folder VIDEO MODES on the branch) start this mode - and When a mystery award is
given (the game's own event on the branch; before it the event is not one Godzilla's port offers).
"""

import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad232 as S  # noqa: E402

CARD = "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"


def main():
    repo = os.path.abspath(sys.argv[1])
    out_dir = os.path.abspath(sys.argv[2])
    prefix = sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    sys.path.insert(0, repo)
    from pinball_decryptor.plugins.stern import block_modes as BM
    print("serving", repo, "folder field:", hasattr(BM, "challenge_folder"), flush=True)
    scratch = tempfile.mkdtemp(prefix="pad1715-")
    project = S._project(scratch, "Godzilla LE 1.16 Extract")
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": os.path.join(project, CARD), "input_name": CARD, "card_version": "1.16.0"}, f)
    bslug, _bpath = BM.new_blocks_mode(project, "TITAN CLASH")
    scripts = [
        {"hat": {"kind": "challenge", "challenge": BM.CHALLENGE_NEW, "launch": "player", "folder": "VIDEO MODES"},
         "do": [{"op": "start_mode"}]},
        {"hat": {"kind": "event", "event": "mystery_award", "when": "idle"}, "do": [{"op": "start_mode"}]},
        {"hat": {"kind": "mode_start"}, "do": [{"op": "log", "text": "TITAN CLASH: the challenge plays"}]},
    ]
    BM.save(project, bslug, {"name": "TITAN CLASH", "seconds": 0, "screen": False, "scripts": scripts})
    proc, url = S._serve(repo, scratch, project)
    try:
        def blocks(page):
            import webui_shot
            webui_shot.api(url, "modes.select", bslug, "code")
            time.sleep(4)
            page.evaluate("""() => { const all = [...document.querySelectorAll('.bk-script')];
                const ch = all.find((e) => e.textContent.includes('picks the challenge'));
                if (ch) ch.scrollIntoView({ block: 'start' }); }""")
            time.sleep(1)
            out = os.path.join(out_dir, "%s_blocks_challenge.png" % prefix)
            page.screenshot(path=out)
            print("shot", out, flush=True)
        S._shoot(url, blocks, height=1000)
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
