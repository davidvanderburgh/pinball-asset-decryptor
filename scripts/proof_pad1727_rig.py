"""PAD-1727 emulator proof: spoken scores on Pokemon LE 0.87 (Spike 3), its carriers from the census.

    python scripts/proof_pad1727_rig.py <games.ext4> <out dir> [pokemon_pro_0_87_spike3]

<games.ext4> is the card's games volume as a plain ext4 image (its raw card has left the library; the stored card's
``games`` folder packed with ``mkfs.ext4 -d``). A scratch project with SPOKEN SCORES ticked is planned as Try it plans
a Spike 3 card (the Modes tab's _tryit_prepare_s3: spike3_modes.plan from the card's own program, real_card=False),
the words' records staged in <out>/files/games.patch (stage_try_it_sounds), every planned file but mode.so and the
program in <out>/files, the 64-bit runtime as <out>/mode.so. The rig side boots the stored card with those
(tools/spike3_emu/proofs/s3proof.sh, PROOF=game, then the ball drained): the runtime's mode.log says each word and
the carrier lookup taking its record. The third argument stages another build the same way (PAD-1727 proved Pokemon
Pro 0.87 with its corrected ``sound_requests`` too).
"""
import json
import os
import shutil
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
CARDS = {"pokemon_le_0_87_spike3": "pokemon_le-0_87_0_spike3.Release.64G.sdcard-secure.raw",
         "pokemon_pro_0_87_spike3": "pokemon_pro-0_87_0_spike3.Release.64G.sdcard-secure.raw"}


def say(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def main(ext4, out, key="pokemon_le_0_87_spike3"):
    card = CARDS[key]
    from pinball_decryptor.plugins.stern import accessibility as AC, clip_variants as CV, handicap as HC
    from pinball_decryptor.plugins.stern import mode_project as MP, spike3_modes as S3M
    from pinball_decryptor.plugins.stern.ext4 import Ext4Reader
    from pinball_decryptor.plugins.stern.spike3_music import PROGRAM_NAME
    prof = MP.profiles()[key]
    say("title:", prof.label, "| carriers", AC.carrier_calls(prof), "| refusal", repr(AC.title_refusal(prof, "spoken")))
    # the project names a card no longer in the library: its title is the build's own profile
    HC.project_title = CV.project_title = lambda p, probe=False: prof
    project = os.path.join(out, prof.label + " Extract")
    shutil.rmtree(project, ignore_errors=True)
    os.makedirs(os.path.join(project, "modes"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": card, "card_version": "0.87.0"}, f)
    AC.save_spoken(project, True)
    work, files = os.path.join(out, "work"), os.path.join(out, "files")
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(files, ignore_errors=True)
    with open(ext4, "rb") as vol:
        reader = Ext4Reader(vol, 0, os.path.getsize(ext4))
        mplan = S3M.plan(project, reader, work, log=say, real_card=False, sound_ok=(True, ""))
        if mplan is None:
            raise SystemExit("the plan carried nothing")
        own = S3M.stage_try_it_sounds(reader, mplan, files)
        shown = S3M.stage_try_it_scenes(mplan, files)
    os.makedirs(files, exist_ok=True)
    names = []
    for name, src, _mode in mplan.files():
        if name not in ("mode.so", PROGRAM_NAME):
            shutil.copyfile(src, os.path.join(files, name))
            names.append(name)
    shutil.copyfile(mplan.payload["so"], os.path.join(out, "mode.so"))
    for line in mplan.lines:
        say("plan:", line)
    say("files:", ", ".join(sorted(names)), "| sound containers", own, "| scenes", shown)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
