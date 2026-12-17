"""PAD-2192 proof: a Write with a longer callout kept whole AND a song with a file in turn, no MODE n LOUDNESS row.

    python scripts/proof_pad2192.py <out>

The reporter's case (Led Zeppelin LE 1.22): replacements longer than their sounds made the Write size the sound
bank's room, and that room overwrote the music files' loudness headroom (both were called ``_room``), so the files in
turn were levelled against a ``_BankRoom`` and the Write stopped with "'_BankRoom' object has no attribute 'get'".

The card's audio is extracted once into <out>/proj (kept for the next run), then the project gets idx 21 at twice its
length and idx 13 (GOOD TIMES BAD TIMES) a second file in turn, and engine.write_image writes <out>/card.raw, which is
deleted at the end. Saved in <out>: write.log, result.json."""
import json
import os
import shutil
import sys
import time
import traceback
import wave

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
CARD = r"D:\Pinball\images\Stern\spike2\led_zeppelin_le-1_22_0.Release.8G.sdcard.raw"
CALLOUT, SONG, SONG2 = 21, 13, 29


def _wav(project, idx):
    d = os.path.join(project, "audio")
    return os.path.join(d, next(n for n in os.listdir(d) if n.startswith("idx%04d" % idx) and n.endswith(".wav")))


def main():
    out = os.path.abspath(sys.argv[1])
    project = os.path.join(out, "proj")
    from pinball_decryptor.core import checksums, staged_changes
    from pinball_decryptor.core.extract_source import write_extract_source
    from pinball_decryptor.plugins.stern import engine
    from pinball_decryptor.plugins.stern.formats import linux_partitions
    if not os.path.isfile(os.path.join(project, ".checksums.md5")):
        os.makedirs(project, exist_ok=True)
        engine.extract_all(CARD, linux_partitions(CARD), project, log=lambda *a, **k: None,
                           do_video=False, do_images=False, do_text=False, music_banks=False)
        checksums.generate_checksums(project)
        write_extract_source(project, CARD)
        orig = os.path.join(out, "orig")
        os.makedirs(orig, exist_ok=True)
        for idx in (CALLOUT, SONG2):
            shutil.copy2(_wav(project, idx), orig)
    # the callout at twice its length (kept whole: the default), so the Write sizes the bank's room
    src = os.path.join(out, "orig", os.path.basename(_wav(project, CALLOUT)))
    with wave.open(src, "rb") as r:
        prm, frames = r.getparams(), r.readframes(r.getnframes())
    with wave.open(_wav(project, CALLOUT), "wb") as w:
        w.setparams(prm)
        w.writeframes(frames + frames)
    # a second file in turn on the song, outside the project's idx walk
    turn = os.path.join(out, "turn_files", "song2.wav")
    os.makedirs(os.path.dirname(turn), exist_ok=True)
    shutil.copy2(os.path.join(out, "orig", os.path.basename(_wav(project, SONG2))), turn)
    rel = os.path.relpath(_wav(project, SONG), project).replace("\\", "/")
    data = staged_changes.load(project) if hasattr(staged_changes, "load") else {}
    data["sound_modes"] = {"names": [], "slots": {}, "turns": {rel: [turn.replace("\\", "/")]}}
    staged_changes.save(project, data)
    card = os.path.join(out, "card.raw")
    lines, result, t0 = [], {}, time.time()

    def log(msg, *a, **k):
        lines.append(str(msg))
    try:
        engine.write_image(CARD, project, card, log=log, update=False)
        result["ok"] = True
    except Exception as e:  # noqa: BLE001 - the proof records it
        result["ok"] = False
        result["error"] = "%s: %s" % (type(e).__name__, e)
        lines.append(traceback.format_exc())
    finally:
        with open(os.path.join(out, "write.log"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        for p in (card, card + ".pad-build.json", card + ".p2.md5"):
            if os.path.exists(p):
                os.remove(p)
    result["write_secs"] = round(time.time() - t0)
    result["lines"] = [x[:200] for x in lines if any(w in x for w in (
        "in turn", "kept whole", "sound bank", "Longer sounds", "error", "Error"))][:12]
    with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
