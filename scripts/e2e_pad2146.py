"""PAD-2146 proof: a Spike 3 card carries the project it was built from, and an Extract gives it back.

    python scripts/e2e_pad2146.py <work dir> [steps...] [--card <Spike 3 card image>]

Steps (all, in order, when none are named):
  write     a scratch project (a colour-blind preset staged, level Standard) written onto a copy of the card
            through the Write tab's pipeline: the built card must carry the settings bundle
  settings  Extract of the built card with "restore its settings": the preset is back in the new project
  full      the whole project put on the built card (as a Full Write does): no undo data, the original named
  stock     Extract with "restore the project" from the original card: the author's own file is back
  minimum   a Minimum Write's clear: the card carries no project afterwards
Nothing but <work dir> is written. The built card is <work dir>/built.raw (about 60 GB).
"""
import json
import os
import shutil
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from pinball_decryptor.core import project_bundle as PB, staged_changes  # noqa: E402
from pinball_decryptor.plugins.stern import accessibility as AC, engine  # noqa: E402
from pinball_decryptor.plugins.stern import project_on_card as POC  # noqa: E402
from pinball_decryptor.plugins.stern import spike3_extract as X, spike3_write as W  # noqa: E402

CARD = r"D:\Pinball\images\Stern\spike3\pokemon_le-0_88_0_spike3.Release.64G.sdcard-secure.raw"
NO_MEDIA = {"audio": False, "video": False, "images": False, "scenes": False, "godot": False}
NOTE = "my own notes, put on the card with the whole project\n"


def progress(pct, text):
    subprocess.run([sys.executable, r"C:\Users\david\Documents\development\pad-triage\padtriage_cli.py",
                    "progress", "PAD-2146", str(pct), text], stdin=subprocess.DEVNULL, check=False)


def log(msg, level="info"):
    if level in ("warning", "error", "success") or "project" in msg or "settings" in msg.lower():
        print("  [%s] %s" % (level, msg), flush=True)


def run(p):
    res = {}
    p._done = lambda ok, msg: res.update(ok=ok, msg=msg)
    p.run()
    print("  done:", res, flush=True)
    return res


def pipe_cbs():
    return (log, lambda *a: None, lambda *a: None, lambda ok, msg: None)


def main():
    sys.stdout.reconfigure(errors="replace")
    args = [a for a in sys.argv[1:]]
    card = CARD
    if "--card" in args:
        i = args.index("--card")
        card = args[i + 1]
        del args[i:i + 2]
    work = os.path.abspath(args[0])
    steps = args[1:] or ["write", "settings", "full", "stock", "minimum"]
    proj, out = os.path.join(work, "proj"), os.path.join(work, "built.raw")
    fails = []

    def check(what, ok):
        print("CHECK %-62s %s" % (what, "ok" if ok else "FAIL"), flush=True)
        if not ok:
            fails.append(what)

    if "write" in steps:
        progress(55, "Proof: writing Pokemon LE 0.88 with a Standard project (copies the 58 GB card)")
        shutil.rmtree(proj, ignore_errors=True)
        os.makedirs(proj)
        with open(os.path.join(proj, ".extract_source.json"), "w", encoding="utf-8") as f:
            json.dump({"input_path": card, "input_name": os.path.basename(card)}, f)
        AC.save_cvd(proj, True, "blue_yellow")
        os.makedirs(os.path.join(proj, "notes"))
        with open(os.path.join(proj, "notes", "mine.txt"), "w", encoding="utf-8") as f:
            f.write(NOTE)
        POC.set_level(proj, "standard")
        if os.path.exists(out):
            os.remove(out)
        res = run(W.Spike3WritePipeline(card, proj, out, *pipe_cbs()))
        check("the Write finished", res.get("ok") is True)
        check("its summary says the card carries the settings", "The card carries its settings" in res.get("msg", ""))
        man = POC.card_manifest(out)
        print("  manifest:", json.dumps(man)[:400], flush=True)
        check("the built card carries a settings bundle", bool(man) and man.get("kind") == "settings")
        check("the bundle carries colour_blind", bool(man) and "colour_blind" in (man.get("settings") or []))
        rec = engine.read_build_manifest(out) or {}
        check("the build record names the project", rec.get(POC.SWITCH_KEY, {}).get("level") == "standard")
        check("the build record names the original's size", rec.get("original_size") == os.path.getsize(card))

    if "settings" in steps:
        progress(65, "Proof: extracting the built card with its settings restored")
        dst = os.path.join(work, "x_settings")
        shutil.rmtree(dst, ignore_errors=True)
        p = X.Spike3ExtractPipeline(out, dst, *pipe_cbs(), extract_categories=NO_MEDIA)
        p.restore_project = {"built": out, "settings": True}
        res = run(p)
        check("the settings extract finished", res.get("ok") is True)
        check("its summary says the settings are restored", "settings are restored" in res.get("msg", ""))
        got = staged_changes.load(dst).get(AC.CVD_KEY) or {}
        check("the colour-blind preset is back", got.get("on") is True and got.get("preset") == "blue_yellow")
        check("the author's own file did not come with Standard", not os.path.exists(os.path.join(dst, "notes")))

    if "full" in steps:
        progress(72, "Proof: putting the whole project on the built card")
        note = POC.put_on_card(out, proj, log=log, lvl="full")
        print("  note:", note, flush=True)
        man = POC.card_manifest(out) or {}
        check("the card now carries the whole project", man.get("kind") != "settings" and bool(man.get("files")))
        check("with no undo data (Spike 3)", not man.get("undo"))
        orig = man.get("original") or {}
        check("the original is named by name and size", orig.get("name") == os.path.basename(card)
              and orig.get("size") == os.path.getsize(card))

    if "stock" in steps:
        progress(80, "Proof: extracting the original card with the built card's whole project restored")
        dst = os.path.join(work, "x_full")
        shutil.rmtree(dst, ignore_errors=True)
        p = X.Spike3ExtractPipeline(out, dst, *pipe_cbs(), extract_categories=NO_MEDIA)
        p.restore_project = {"built": out, "stock": card}
        res = run(p)
        check("the whole-project extract finished", res.get("ok") is True)
        check("it extracted the original card", os.path.normcase(p.input_path) == os.path.normcase(card))
        mine = os.path.join(dst, "notes", "mine.txt")
        check("the author's own file is back", os.path.isfile(mine) and open(mine, encoding="utf-8").read() == NOTE)
        got = staged_changes.load(dst).get(AC.CVD_KEY) or {}
        check("the colour-blind preset is back", got.get("on") is True and got.get("preset") == "blue_yellow")

    if "minimum" in steps:
        progress(85, "Proof: a Minimum Write takes the project off the card")
        check("clear says the card had one", POC.clear_from_card(out, log=log) is True)
        check("the card carries no project now", not POC.carries_project(out))

    print("FAILS:", fails, flush=True)
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
