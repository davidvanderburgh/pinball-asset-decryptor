"""proof_pad2630_stage.py <maker> <title> <out> [model.txt] - PAD-2630: modes written from sentences by the real model, as the New
mode window saves them, made ready for a maker's emulator (proof_pad2630.sh). <maker>: pb, spk, apm, bof, jjp or s1m (S1_CARD: its card).

Writes <out>/hits.txt: one line a step, "tap <switch> <points it should pay>" or "ends <mode>"; and <out>/modes, <out>/vm (pb),
<out>/pad (spk, apm, bof) or <out>/grown (s1m). PAD_PAYLOAD_DIR: where the model is."""
import os
import sys

key, label, out = sys.argv[1:4]
out = os.path.abspath(out)
VAR = {"jjp": "JJP", "bof": "BOF", "pb": "PB", "spk": "SPOOKY", "apm": "AP", "s1m": "S1M"}[key]
os.environ["PAD_%s_MODES_DIR" % VAR] = os.path.join(out, "modes")
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [REPO, os.path.join(REPO, "tests")]
import test_pad2630_mode_writer_makers as T  # noqa: E402
from pinball_decryptor.core import mode_words as W  # noqa: E402
from pinball_decryptor.plugins import mode_from_words as MW  # noqa: E402

mod = T.MODS[key]
os.makedirs(mod.title_dir(label), exist_ok=True)
for fn in mod.mode_files(label):                # the examples a new folder comes with
    mod.delete_mode(label, fn)
card = MW.Card(key, mod, label)
want = (os.environ.get("SHOTS") or "").split(",")
a, b, c = want if len(want) == 3 else T._shots(card)
real = {n: card.shots[W.Shots(list(card.shots)).real[n]] for n in (a, b, c)}
steps = []


def write(sentence, name):
    program, missing, notes = card.write(sentence)
    print("%s\n   made: %s %s" % (sentence, program is not None, missing or notes), flush=True)
    if missing:
        sys.exit(1)
    fn = card.save(name, program)
    print("   file: %s %s" % (fn, {k: v for k, v in mod.read_mode(label, fn).items() if v and k in (
        "start", "start_count", "shots", "shot_points", "points", "seconds", "complete", "complete_points", "end_shots")}))


write("Hit the %s twice to start. For 45 seconds the %s scores 500,000 and the %s scores 1 million." % (
    a.lower(), b.lower(), c.lower()), "SENTENCE ONE")
steps += ["tap %s 0" % real[a]] * 2 + ["starts SENTENCE ONE", "tap %s 500000" % real[b], "tap %s 1000000" % real[c],
                                       "tap %s 500000" % real[b], "ends SENTENCE ONE"]
if card.blocks:
    if key == "bof":                             # two modes run side by side there: the second starts on a shot of its own
        c = next(n for n in W.Shots(list(card.shots)).real if "orbit" in n.lower() and n not in (a, b, c))
        real[c] = card.shots[W.Shots(list(card.shots)).real[c]]
    write("The %s starts it. 40 seconds: make the %s, then the %s, for 10 million." % (c.lower(), a.lower(), b.lower()), "SENTENCE TWO")
    steps += ["tap %s 0" % real[c], "starts SENTENCE TWO", "tap %s 0" % real[b], "tap %s 0" % real[a], "tap %s 10000000" % real[b],
              "ends SENTENCE TWO"]
ids = card.port.get("switch_ids") or {}
with open(os.path.join(out, "hits.txt"), "w", encoding="utf-8", newline="\n") as f:
    for s in steps:
        w = s.split()
        if w[0] == "tap" and key in ("pb", "s1m", "bof"):
            w[1] = str(ids[w[1]])
        f.write(" ".join(w) + "\n")
if key == "pb":
    os.makedirs(os.path.join(out, "vm"), exist_ok=True)
    mod.stage(label, os.path.join(out, "vm"))
elif key == "s1m":
    from pinball_decryptor.plugins.stern import spike1_video_modes as V
    image = os.environ["S1_CARD"]
    elf = os.path.join(out, "game.stock")
    with open(elf, "wb") as f:
        f.write(V._card_game(image)[0])
    mod.mk().grow(mod.title_dir(label), mod.load_port(label), elf, os.path.join(out, "grown"),
                  log=lambda m, *x: print(m[:200]), card=image)
elif key == "bof":
    mod.stage(label, os.path.join(out, "pad"))
    print("coin %s start %s" % (ids["coin_1"], ids["start"]))
elif key != "jjp":                              # JJP: proof_pad2630_jjp.sh builds them for the game
    mk = mod.mk()
    print(mk.stage(mod.title_dir(label), os.path.join(out, "pad"), card.port))
print("STAGED", open(os.path.join(out, "hits.txt")).read().replace("\n", " | "))
