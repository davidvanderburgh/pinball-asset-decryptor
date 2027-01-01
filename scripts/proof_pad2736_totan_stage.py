"""PAD-2736 rig proof, staging on the PC: Arabian Nights updates as the app's Write makes them, with the score feed on.

    python scripts/proof_pad2736_totan_stage.py <stock update.zip> <work dir>

named.zip: the feed and one timed mode, ALPHA (30 s, the genie standup starts it), with an operator's handicap row of +1
and -1, so a name's own level shows in the mode's seconds.  feedonly.zip: the feed and no mode.  Each posts to
10.27.36.1:8765, where the proof runs its server beside the game."""
import os
import shutil
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ZIP, WORK = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
os.environ["PAD_PGM_MODES_DIR"] = os.path.join(WORK, "home")
from pinball_decryptor.core.checksums import generate_checksums  # noqa: E402
from pinball_decryptor.plugins.pedretti import score_feed, totan  # noqa: E402

ALPHA = ("name = Alpha\ntitle = ALPHA MODE\nstart = genie_standup\nstart_count = 1\nshots = left_loop right_inlane\n"
         "points = 250000\nseconds = 30\ncomplete = 30\ncomplete_points = 2000000\n")

proj, home = os.path.join(WORK, "project"), os.path.join(WORK, "home", "TOTAN")
for d in (proj, home):
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
with zipfile.ZipFile(ZIP) as z:
    z.extractall(proj)
generate_checksums(proj)
score_feed.save(proj, True, "http://10.27.36.1:8765/scores")
score_feed.save_live(proj, True)
for name in ("feedonly", "named"):
    if name == "named":
        from pinball_decryptor.plugins import padrules_modes as RM
        folder = RM.maker("pgm").title_dir("TOTAN", seed=False)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "alpha.mode"), "w", newline="\n") as f:
            f.write(ALPHA)
        with open(os.path.join(folder, "title.cfg"), "w", newline="\n") as f:
            f.write("game = Tales of the Arabian Nights\nhandicap = 1 -1\n")
    done = []
    totan.TotanWritePipeline(ZIP, proj, os.path.join(WORK, name + ".zip"), lambda s, *a: print("  ", s), lambda *a: None,
                             lambda *a: None, lambda ok, msg: done.append((ok, msg))).run()
    print(name, done[-1][0], done[-1][1].replace("\n", " | "))
    if not done[-1][0]:
        sys.exit(1)
