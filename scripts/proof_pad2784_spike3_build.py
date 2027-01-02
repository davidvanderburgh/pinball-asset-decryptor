"""PAD-2784 proof on Spike 3, the card: Star Wars ELG 1.10 with one clip and one sound replaced.

    python scripts/proof_pad2784_spike3_build.py <work> <stock.raw> <full extract of it>

Saved in <work>: s3.raw with its build record, s3.log, s3_sound.wav, s3_clip.mov, s3_stock.wav."""
import glob
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from proof_pad2784_build import clip, tune          # noqa: E402  (puts the repo on the path too)

CLIP, SOUND = "AM_SCENE_035.mov", 973               # request 155 plays idx0973


def main():
    work, stock, ext = sys.argv[1:4]
    from pinball_decryptor.core.extract_source import write_extract_source
    from pinball_decryptor.plugins.stern import spike3_write
    proj = os.path.join(work, "s3proj")
    for d in ("audio", "video"):
        os.makedirs(os.path.join(proj, d))
    write_extract_source(proj, stock)
    shutil.copy(os.path.join(ext, ".checksums.md5"), proj)
    was = glob.glob(os.path.join(ext, "audio", "idx%04d*.wav" % SOUND))[0]
    new = os.path.join(proj, "audio", os.path.basename(was))
    tune(was, new, (880, 1175, 988, 1319, 740))
    clip(os.path.join(ext, "video", CLIP), os.path.join(proj, "video", CLIP), "NEW CLIP", "darkred")
    with open(os.path.join(ext, "video", "manifest.txt"), encoding="utf-8") as f:
        rows = [line for line in f if line.split("\t")[0] == CLIP]
    with open(os.path.join(proj, "video", "manifest.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.writelines(rows)
    shutil.copy(was, os.path.join(work, "s3_stock.wav"))
    shutil.copy(new, os.path.join(work, "s3_sound.wav"))
    shutil.copy(os.path.join(proj, "video", CLIP), os.path.join(work, "s3_clip.mov"))
    t = time.time()
    with open(os.path.join(work, "s3.log"), "w", encoding="utf-8") as lf:
        def log(text, *_a, **_k):
            lf.write("%5.0f %s\n" % (time.time() - t, text))
            lf.flush()
        try:
            log("DONE %r" % (spike3_write.write_card(stock, proj, os.path.join(work, "s3.raw"), log=log),))
        except BaseException as e:
            log("FAILED %r" % (e,))
            raise


if __name__ == "__main__":
    main()
