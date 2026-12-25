"""PAD-2370 rig proof, the Windows half: title folders whose title.cfg the two tabs wrote, and the page they preview.

    python scripts/proof_pad2370_stage.py <out dir>

For each game: a scratch mode folder, its custom modes (the app's examples, or a New mode), every option set through the tabs' own
calls (webui rpcs), the overlay built by the app's own stage(), and <out>/<name>/preview.txt: a line per row of the
Service menu tab's page. proof_pad2370.sh then boots the overlay and pictures the machine's page row by row."""
import json
import os
import pathlib
import shutil
import sys
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
OPTS = (("handicap", "2 0 -1"), ("difficulty", "hard"), ("coop", "teams"), ("competition", "on"), ("practice", "on"),
        ("idle_pause", "on"), ("colour_blind", "red_green"), ("spoken_scores", "on"))
GAMES = {"spooky_h78": ("spooky", "halloween_78"), "pb_queen": ("pb", "queen"), "bof_labyrinth": ("bof", "labyrinth"),
         "ap_houdini": ("ap", "houdini"), "dp_tbl": ("dp", "big_lebowski")}


def one(out, name, key, start):
    from pinball_decryptor.core import preview
    from pinball_decryptor.plugins import title_store as TS
    from tests.webui_harness import web_app
    d = os.path.join(out, name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    os.environ["PAD_%s_MODES_DIR" % key.upper()] = os.path.join(d, "titles")
    SM = TS.store(key)
    label = [fn[:-5] for fn in sorted(os.listdir(SM.ports_dir())) if fn.startswith(start)][-1]
    card = os.path.join(d, "card.pkg")
    open(card, "wb").close()
    with mock.patch.object(preview, "enabled", lambda f: f == "modes"), \
            mock.patch.object(SM, "label_for_card", lambda p: label if p else ""), \
            web_app(pathlib.Path(d), mfr=key) as w:
        w.run(lambda: w.window.extract_input_var.set(card))
        w.drain()
        td = SM.title_dir(label)
        if not (os.path.isdir(td) and any(fn.endswith(".mode") for fn in os.listdir(td))):
            SM.new_mode(label, "Life")                          # the app starts some titles with example modes
        for ns in ("titleopts", "pagemenu"):
            w.run(w.window.service(ns).publish)
        for i, (k, v) in enumerate(OPTS):                       # half on one tab, half on the other
            ns = ("titleopts", "pagemenu")[i % 2]
            assert w.call(ns + ".set_option", k, v), (label, k, w.state(ns)["error"])
        page = w.state("pagemenu")["page"]
    with open(os.path.join(d, "preview.txt"), "w", encoding="utf-8", newline="\n") as f:
        for r in page["rows"]:
            f.write("%s | %s\n" % (r["heading"], r["values"][r["at"]]))
    base = os.path.join(d, "try")
    from pinball_decryptor.plugins import mode_access
    print(name, mode_access.sync(SM.title_dir(label)), "spoken words")       # as Try it and every Write do first
    got = SM.stage_try(label, base)
    got = got if os.path.isdir(got) else os.path.dirname(got)
    with open(os.path.join(d, "env.sh"), "w", encoding="utf-8", newline="\n") as f:
        rel = lambda p: os.path.relpath(p, d).replace("\\", "/")     # noqa: E731
        f.write("LABEL=%s\nPAD_REL=%s\nMODES_REL=%s\nROWS=%d\n" % (
            label, rel(got), rel(SM.title_dir(label)), len(page["rows"])))
    print(name, label, len(page["rows"]), "rows", rel(got), sorted(os.listdir(got))[:8])


def main():
    out = os.path.abspath(sys.argv[1])
    for name, (key, start) in GAMES.items():
        if len(sys.argv) < 3 or name in sys.argv[2:]:
            one(out, name, key, start)
    if len(sys.argv) < 3 or "jjp" in sys.argv[2:]:
        jjp(out)


def jjp(out):
    """Jersey Jack: the Play options tab and the Modes tab's form write the same title.cfg, byte for byte."""
    from pinball_decryptor.core import preview
    from pinball_decryptor.plugins import title_store as TS
    from tests.webui_harness import web_app
    SM, got = TS.store("jjp"), []
    label = "Avatar-v01.03"
    for how in ("tab", "form"):
        d = os.path.join(out, "jjp_" + how)
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        os.environ["PAD_JJP_MODES_DIR"] = os.path.join(d, "titles")
        card = os.path.join(d, label + ".iso")
        open(card, "wb").close()
        if how == "tab":
            with mock.patch.object(preview, "enabled", lambda f: f == "modes"), web_app(pathlib.Path(d), mfr="jjp") as w:
                w.run(lambda: w.window.extract_input_var.set(card))
                w.drain()
                w.run(w.window.service("titleopts").publish)
                for k, v in OPTS:
                    assert w.call("titleopts.set_option", k, v), w.state("titleopts")["error"]
        else:
            SM.write_title(label, dict(SM.read_title(label), **dict(OPTS)))
        with open(os.path.join(SM.title_dir(label), "title.cfg"), "rb") as f:
            got.append(f.read())
    print("jjp title.cfg the same from both:", got[0] == got[1], json.dumps(got[0].decode()))


if __name__ == "__main__":
    main()
