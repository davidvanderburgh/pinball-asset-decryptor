"""PAD-2517 rig proof, the Windows half: a mode that came in a mod pack, on every maker that keeps its modes outside the
project (PAD-2363), and options changed in the app's tabs (PAD-2370).

    python scripts/proof_pad2517_stage.py <out dir> [name ...]

Two settings folders stand in for two PCs. The sender makes PACK PROOF (a mode with a sound of its own) and exports a mod
pack; the receiver, which has no modes, imports it, sets three options in the Play options and Service menu tabs, and the
app's own Try it folder is built from what the receiver has. <out>/<name>/env.sh tells proof_pad2517.sh what to press."""
import math
import os
import pathlib
import shutil
import struct
import sys
import wave
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
#: name: (store key, capability, title, the switch that starts the mode)
KISS = "E:/D-drive backup 2026-12-23/Pinball/images/Stern/spike1/KISS_LE-1_41_0.iso"
GAMES = {"spooky_looney": ("spooky", "spooky_modes", "legends_of_tera-2025.10.08", "spinner"),
         "pb_queen": ("pb", "pb_modes", "queen-2.1G", "guitar_target_low"),
         "bof_labyrinth": ("bof", "bof_modes", "labyrinth-2026.01.30", "inlane_left"),
         "ap_houdini": ("ap", "ap_modes", "houdini-21.10.25", "leftInlane"),
         "dp_tbl": ("dp", "dp_modes", "big_lebowski-1.15", "leftInlane"),
         "jjp_gnr": ("jjp", "jjp_modes", "GunsNRoses-v03.03", ""),
         "jjp_wonka": ("jjp", "jjp_modes", "Wonka-v03.03", ""),
         "jjp_godfather": ("jjp", "jjp_modes", "Godfather-v02.03", ""),
         "cgc_mm": ("cgm", "cgc_modes", "MM", ""),
         "s1_kiss": ("s1m", "spike1_modes", "KISS_LE-1_41_0", "")}
IMAGES = "E:/D-drive backup 2026-12-23/Pinball/images/"
#: the owner's own card or update, which is how PAD tells the title
CARDS = {"spooky_looney": "Spooky/2025.10.08.looney", "bof_labyrinth": "BoF/lab.fun", "ap_houdini": "AP/houdini-gamecode_21.10.25.pkg"}
OPTS = (("difficulty", "hard"), ("idle_pause", "on"), ("colour_blind", "red_green"))


class Env:
    """What the test's PC class asks of pytest's monkeypatch."""

    @staticmethod
    def setenv(k, v):
        os.environ[k] = v


def tone(path):
    with wave.open(path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(44100)
        w.writeframes(b"".join(struct.pack("<hh", *([int(9000 * math.sin(i * .06))] * 2)) for i in range(22050)))


def one(out, name):
    from pinball_decryptor.core import preview
    from pinball_decryptor.plugins import title_store as TS
    from tests.test_pad2363_title_modes import PC as PC_
    from tests.webui_harness import web_app
    key, cap, label, start = GAMES[name]
    d = pathlib.Path(out) / name
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    SM = TS.store(key)
    PC = PC_
    if name in CARDS:
        class PC(PC_):
            def card_name(self, _label):
                return "card.bin"
    from pinball_decryptor.core.extract_source import write_extract_source
    a, b = PC(d, Env, cap, "sender", label), PC(d, Env, cap, "receiver", label)
    if name in CARDS:
        for pc in (a, b):
            write_extract_source(pc.project, IMAGES + CARDS[name])
    a.on()
    old = list(SM.mode_files(label)) if os.path.isdir(SM.title_dir(label)) else []
    like = [SM.read_mode(label, f) for f in old]
    fn = SM.new_mode(label, "Pack Proof")
    v = SM.read_mode(label, fn)
    if start:
        v["start"] = start
    else:                                                               # as one of the app's examples starts
        v["start"] = next(m["start"] for m in like if m.get("start"))
    v.update(start_count="1", seconds="15", complete="0", complete_points="0")
    tone(os.path.join(a.folder, "packproof.wav"))
    if key not in ("cgm", "s1m"):                                       # their games play only their own sounds
        v["sound_start"] = "packproof.wav"
    SM.write_mode(label, fn, v)
    for f in old:                                                       # only ours travels
        os.remove(os.path.join(a.folder, f))
    pack = d / "pack.zip"
    head = a.export(pack)
    assert not b.on().modes() and b.read(fn) is None, "the receiver has modes already"
    got = b.load(pack)
    print(name, "sent", head["modes"], "| received:", got["title_modes"])
    assert b.modes() == a.modes() and b.on().read(fn), (a.modes(), b.modes())
    b.on()
    shutil.rmtree(a.root)                                               # nothing of the sender's is left to be read
    rows = 0
    if key not in ("jjp", "cgm", "s1m"):
        with mock.patch.object(preview, "enabled", lambda f: f == "modes"), \
                mock.patch.object(SM, "label_for_card", lambda p: label if p else ""), web_app(d, mfr=key) as w:
            b.on()
            card = d / "receiver" / "card.pkg"
            card.write_bytes(b"")
            w.run(lambda: w.window.extract_input_var.set(str(card)))
            w.drain()
            for ns in ("titleopts", "pagemenu"):
                w.run(w.window.service(ns).publish)
            for i, (k, val) in enumerate(OPTS):
                ns = ("titleopts", "pagemenu")[i % 2]
                assert w.call(ns + ".set_option", k, val), (label, k, w.state(ns)["error"])
            page = w.state("pagemenu")["page"]
            rows = len(page["rows"])
        with open(d / "preview.txt", "w", encoding="utf-8", newline="\n") as f:
            for r in page["rows"]:
                f.write("%s | %s\n" % (r["heading"], r["values"][r["at"]]))
    b.on()
    rel = lambda p: os.path.relpath(p, d).replace("\\", "/")            # noqa: E731
    pad = SM.title_dir(label)
    if key not in ("jjp", "cgm", "s1m"):
        pad = SM.stage_try(label, str(d / "try"))
        pad = pad if os.path.isdir(pad) else os.path.dirname(pad)
    if key == "cgm":                                                    # what the tab's Try it hands the Emulate tab
        from pinball_decryptor.plugins.cgc import mods
        pad, port = str(d / "try"), SM.load_port(label)
        SM.mk().write_lib(SM.title_dir(label), port, pad)
        mods.write_try(pad, SM.mk().LIB, ["pad_rules.c"], ["include"], port.get("rom", ""))
    if key == "s1m":
        pad = SM.stage_try(label, str(d / "try"), KISS)
        pad = pad if os.path.isdir(pad) else os.path.dirname(pad)
    ids = (SM.load_port(label) or {}).get("switch_ids") or {}
    with open(d / "env.sh", "w", encoding="utf-8", newline="\n") as f:
        f.write("LABEL=%s\nPAD_REL=%s\nMODES_REL=%s\nROWS=%d\nSTART=%s\nSTART_ID=%s\n" % (
            label, rel(pad), rel(SM.title_dir(label)), rows, str(v["start"]).split(",")[0].replace(" ", "_"), ids.get(start, "")))
    print(open(d / "env.sh", encoding="utf-8").read(), sorted(os.listdir(pad))[:12])


if __name__ == "__main__":
    for n in sys.argv[2:] or GAMES:
        one(os.path.abspath(sys.argv[1]), n)
