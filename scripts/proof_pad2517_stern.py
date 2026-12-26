"""PAD-2517 rig proof, the Windows half for Stern Spike 2 and Spike 3: a mode that came in a shared game.

    python scripts/proof_pad2517_stern.py <out dir> <name> <card image>

Two project folders of the same card stand in for two PCs. The sender makes PACK PROOF and exports the game; the
receiver, which has no modes, imports it, and the app's own Try it build is made from what the receiver has.
<out>/<name>/run.env is what Try it adds to the launch. proof_pad2517_stern.sh plays it."""
import json
import os
import shlex
import shutil
import sys
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)


def project(d, card):
    os.makedirs(d)
    with open(os.path.join(d, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card)}, f)
    open(os.path.join(d, ".checksums.md5"), "w").close()                # an extract with nothing changed
    return d


def spike3_try(proj, card, work):
    """As webui/modes_tryit.py _tryit_prepare_s3 builds it: the runtime, the port and the mode files."""
    from pinball_decryptor.plugins.stern import mode_tryit as MT, spike3_card, spike3_modes as S3M
    from pinball_decryptor.plugins.stern.ext4 import Ext4Reader
    files = os.path.join(work, "files")
    os.makedirs(files)
    vol = spike3_card.open_games(card)
    try:
        reader = Ext4Reader(vol, 0, vol.size)
        plan = S3M.plan(proj, reader, work, log=lambda m, *_a, **_k: print("   ", m), real_card=False)
        S3M.stage_try_it_sounds(reader, plan, files)
        S3M.stage_try_it_scenes(plan, files)
    finally:
        vol.close()
    for name, src, _mode in plan.files():
        if name != "mode.so":
            shutil.copyfile(src, os.path.join(files, name))
    return ["PAD_S3_MODE_SO=" + MT._wsl_path(plan.payload["so"]), "PAD_S3_MODE_FILES=" + MT._wsl_path(files)], files


def main(out, name, card):
    from pinball_decryptor.core import game_file, preview
    from pinball_decryptor.plugins.stern import mode_project as MP, mode_tryit as MT
    d = os.path.join(os.path.abspath(out), name)
    shutil.rmtree(d, ignore_errors=True)
    a, b = project(os.path.join(d, "sender"), card), project(os.path.join(d, "receiver"), card)
    with mock.patch.object(preview, "enabled", lambda f: True):
        p = MP.project_profile(a, probe=True)[1]
        spec = MP.blank_spec(p, "PACK PROOF")
        spec.seconds = 15
        slug, _spec = MP.new_mode(a, spec=spec)
        head = game_file.export_game(a, os.path.join(d, "pack.zip"), name="Pack Proof")
        assert not MP.list_modes(b)[0], "the receiver has modes already"
        got = game_file.import_game(os.path.join(d, "pack.zip"), b)
        shutil.rmtree(a)                                                # nothing of the sender's is left to be read
        found, broken = MP.list_modes(b)
        assert [s for s, _m in found] == [slug] and not broken, (found, broken)
        print(name, p.key, "| sent", head["modes"], "| received", got["modes"], "| starts on", spec.start_shot)
        if "_spike3" in os.path.basename(card):
            env, files = spike3_try(b, card, os.path.join(d, "try"))
        else:
            ts = MT.build_set(b, card, base=os.path.join(d, "try"), log=lambda m: print("   ", m))
            env, files = MT.run_env(ts) + ["STAGE=" + MT._wsl_path(ts.stage_dir)], ts.stage_dir
    with open(os.path.join(d, "run.env"), "w", encoding="utf-8", newline="\n") as f:
        f.writelines("export %s=%s\n" % (k, shlex.quote(v)) for k, v in (e.split("=", 1) for e in env))
    print(env, sorted(os.listdir(files)))


if __name__ == "__main__":
    main(*sys.argv[1:4])
