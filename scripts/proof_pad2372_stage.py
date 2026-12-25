"""PAD-2372 rig proof, the Windows half: title folders whose practice menu the Start Menu tab arranged.

    python scripts/proof_pad2372_stage.py <out dir> [name ...]

For each game: a scratch mode folder with four modes, the menu edited through the tab's own calls (one line moved up,
one renamed, two in a folder, one left off, 45 seconds), the overlay built by the app's own stage(), and
<out>/<name>/want.txt: the lines the tab previews. proof_pad2372.sh (and proof_pad2372_jjp.sh) then boots it and
walks the machine's own menu."""
import json
import os
import pathlib
import shutil
import sys
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
GAMES = {"spooky_h78": ("spooky", "halloween_78"), "pb_queen": ("pb", "queen"), "bof_labyrinth": ("bof", "labyrinth"),
         "ap_houdini": ("ap", "houdini"), "dp_tbl": ("dp", "big_lebowski"), "jjp_gnr": ("jjp", "GunsNRoses-v03.03")}
OURS = ("Alpha", "Bravo", "Charlie", "Delta")


def one(out, name, key, start):
    from pinball_decryptor.core import practice_layout as PL
    from pinball_decryptor.core import preview
    from pinball_decryptor.plugins import title_store as TS
    from tests.webui_harness import web_app
    d = os.path.join(out, name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    os.environ["PAD_%s_MODES_DIR" % key.upper()] = os.path.join(d, "titles")
    SM = TS.store(key)
    label = start if key == "jjp" else [fn[:-5] for fn in sorted(os.listdir(SM.ports_dir())) if fn.startswith(start)][-1]
    card = os.path.join(d, label + (".iso" if key == "jjp" else ".pkg"))
    open(card, "wb").close()
    with mock.patch.object(preview, "enabled", lambda f: f == "modes"), \
            mock.patch.object(SM, "label_for_card", lambda p: label if p else ""), \
            web_app(pathlib.Path(d), mfr=key) as w:
        w.run(lambda: w.window.extract_input_var.set(card))
        w.drain()
        old = SM.mode_files(label)
        for n in OURS:
            fn = SM.new_mode(label, n)
            v = SM.read_mode(label, fn)
            for f in old:                                               # a start and shots, as one of the examples has
                for k in ("start", "shots"):
                    if not v.get(k) and SM.read_mode(label, f).get(k):
                        v[k] = SM.read_mode(label, f)[k]
            SM.write_mode(label, fn, v)
        w.run(w.window.service("titlemenu").publish)

        def call(rpc, *a):
            assert w.call("titlemenu." + rpc, *a), (label, rpc, a, w.state("titlemenu")["error"])
            return w.state("titlemenu")

        def ours(st, n):
            return next(r["key"] for r in st["rows"] + st["unused"]
                        if r["kind"] == "mode" and r["id"].lower().endswith("_" + n.lower()))

        st = call("set_practice", True)
        first = next(r["key"] for r in st["rows"])
        if ours(st, "Delta") != first:
            st = call("move", ours(st, "Delta"), first, False)          # Delta first
        st = call("rename", ours(st, "Delta"), "LAST SHALL BE FIRST")
        st = call("add_folder", "MY FOLDER")
        folder = next(r["key"] for r in st["rows"] if r["kind"] == "folder")
        st = call("move", ours(st, "Delta"), folder, False)             # over the folder
        folder = next(r["key"] for r in st["rows"] if r["kind"] == "folder")
        for n in ("Bravo", "Alpha"):                                    # each lands right under the folder's line
            st = call("move", ours(st, n), next(r["key"] for r in st["rows"] if r["kind"] == "folder"), True)
            if next(r for r in st["rows"] if r["key"] == ours(st, n))["depth"] == 0:
                st = call("into", ours(st, n))
        st = call("leave_off", ours(st, "Charlie"))
        st = call("set_count", 45)
        cfg = SM.read_title(label)
    with open(os.path.join(d, "want.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("%s | %s | %s s\n" % (st["title"], st["normal"], st["count"]))
        for r in st["items"]:
            f.write("%s\n" % json.dumps(r))
        f.write("title.cfg: %s\n" % json.dumps({k: cfg.get(k) for k in PL.KEYS if cfg.get(k)}))
    rel = lambda p: os.path.relpath(p, d).replace("\\", "/")     # noqa: E731
    if key == "jjp":
        got = SM.title_dir(label)
    else:
        got = SM.stage_try(label, os.path.join(d, "try"))
        got = got if os.path.isdir(got) else os.path.dirname(got)
    with open(os.path.join(d, "env.sh"), "w", encoding="utf-8", newline="\n") as f:
        f.write("LABEL=%s\nPAD_REL=%s\nMODES_REL=%s\n" % (label, rel(got), rel(SM.title_dir(label))))
    print("==", name, label)
    print(open(os.path.join(d, "want.txt"), encoding="utf-8").read())


def main():
    out = os.path.abspath(sys.argv[1])
    for name, (key, start) in GAMES.items():
        if len(sys.argv) < 3 or name in sys.argv[2:]:
            one(out, name, key, start)


if __name__ == "__main__":
    main()
