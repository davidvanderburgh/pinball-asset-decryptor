"""soundset.py <card> <set dir> [<project dir>] - the override set turnjob.sh (MODE=turn) or musicjob.sh (MODE=music)
plays, built by Write's own code (PAD-1555's lost C:/tmp/PAD-1555/turn/mk.py + req.py + msteps.py, re-made for PAD-2185).

    MODE=turn  python soundset.py <card> <set dir> [<project dir>]
    MODE=music python soundset.py <card> <set dir> [<project dir>]

  <card>         the stock Spike 2 card (.raw) the set is bound over
  <set dir>      the set (engine.write_overrides' out dir); its modes' files go in <set dir>-modes (sounds.cfg,
                 game.port...), what this build found in <set dir>.txt and the build log in <set dir>.log
  <project dir>  the scratch project it makes (default <set dir>-project): emptied and made again on every run

The slot: a sound the game's request table plays alone - a request whose one sound id names one record of the sound
bank that no other request plays, 0.6-3 s long (then looser: 0.35-6 s, shared ids), mono before stereo. Each request's
records are read through the game's own resolver (clip_sounds.resolve_requests on the in-process codec emulator, as an
extract names them); the first CANDIDATES that fit are tried in turn until a Write takes one. The project holds that
slot alone (`audio/idxNNNN.wav`, its `.checksums.md5` baseline a silence of the slot's shape, `.extract_source.json`
naming the card), the slot replaced by a 500 Hz tone, and in `.staged_changes.json`:

  MODE=turn   sound_modes {"turns": {rel: [1000 Hz, 2000 Hz]}}                      (files 2 / 3 in turn)
  MODE=music  sound_modes {"names": [3 names], "slots": {rel: {"2": 1000 Hz, "3": 2000 Hz}}}, editions {"names":
              [2 names]}, service_menu {"on": ["music_mode", "edition"]}              (without the ticks Write leaves
              both rows off)

PAD_STERN_TURNS_ANY=1 and PAD_STERN_MODES_ANY=1 are set (a build not yet in TURN_PROVEN / menu_settings.PROVEN is
offered them, as the proof sweeps build). <set dir>.txt names KEY, SLOT (idx, request, sound ids, length), REQ, and
for MODE=music the menu walk: PAGE, RANK, ROW, EDROW and STEPS (service_menu.walk(rank, row) from service_menu.pages on
the project's program), the STEPS also written to <set dir>.steps for musicjob.sh's STEPSFILE. Exit 0 when the set
carries what the job needs (a `turn` line in sounds.cfg, or `tsid` lines naming the request's sound id when the files
go into the app's sound bank; for music both rows placed on one Machine Settings page).
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import traceback
import wave

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
if REPO not in sys.path:
    sys.path.insert(0, REPO)
os.environ.setdefault("PAD_STERN_TURNS_ANY", "1")
os.environ.setdefault("PAD_STERN_MODES_ANY", "1")

#: how many slots are tried before giving up
CANDIDATES = 8
#: (file, Hz): the slot's replacement, then its files 2 and 3 (in turn, or music modes 2 and 3)
TONES = (("Tone A 500.wav", 500), ("Tone B 1000.wav", 1000), ("Tone C 2000.wav", 2000))
MODE_NAMES = ["Standard", "Test Two", "Test Three"]
EDITION_NAMES = ["Edition One", "Edition Two"]


def wav(path, hz, secs, chans):
    t = np.arange(int(44100 * secs)) / 44100.0
    a = (0.5 * np.sin(2 * np.pi * hz * t)) if hz else np.zeros_like(t)
    s = (a * 32767).astype("<i2")
    if chans == 2:
        s = np.repeat(s, 2)
    with wave.open(path, "wb") as w:
        w.setnchannels(chans)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(s.tobytes())


def candidates(card, work, log):
    """``(key, [(request, idx, chan, secs, sids), ...])``: the slots one request plays alone, best first."""
    from pinball_decryptor.plugins.stern import clip_sounds as CS
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.plugins.stern.formats import linux_partitions
    from pinball_decryptor.plugins.stern.info import container_counts
    from pinball_decryptor.plugins.stern.spike2.emulator import Spike2Emu
    with open(card, "rb") as disk:
        gr, img, _r, _f, _i = E._extract_inputs(disk, linux_partitions(card), work, log)
    params = E._params_for(gr, img, log, None)
    byidx = {p["idx"]: p for p in params}
    fw = open(gr, "rb").read()
    with open(img, "rb") as f:
        fragments = container_counts(f.read(0x100))[0]
    _n, lists, _t, _r = CS.request_table(fw, fragments)
    emu = Spike2Emu(gr, img)
    emu.boot()
    try:
        idx_of = CS.resolve_requests(emu, params, lists, fw)
    finally:
        emu.close()
    plays = {}
    for req, idxs in idx_of.items():
        for i in idxs:
            plays.setdefault(i, set()).add(req)
    sid_reqs = {}
    for req, sids in enumerate(lists):
        for s in sids:
            sid_reqs.setdefault(s, set()).add(req)
    out, seen = [], set()
    # strictest first: one sound id of its own naming one record no other request plays, then looser
    for own, lo, hi in ((True, 0.6, 3.0), (False, 0.6, 3.0), (False, 0.35, 6.0)):
        for want_chan in (1, 2):
            for req in sorted(idx_of):
                idxs = idx_of[req]
                if len(idxs) != 1 or idxs[0] in seen:
                    continue
                if own and (len(lists[req]) != 1 or len(plays[idxs[0]]) != 1
                            or len(sid_reqs.get(lists[req][0], ())) != 1):
                    continue
                p = byidx.get(idxs[0])
                if not p or p.get("chan") != want_chan or not p.get("findkey"):
                    continue
                secs = int(p.get("length", 0) or 0) / 44100.0
                if lo <= secs <= hi:
                    seen.add(idxs[0])
                    out.append((req, idxs[0], want_chan, secs, list(lists[req])))
    return out


def make_project(proj, card, rel, secs, chan, mode, tones):
    shutil.rmtree(proj, ignore_errors=True)
    os.makedirs(os.path.join(proj, "audio"))
    slot = os.path.join(proj, *rel.split("/"))
    wav(slot, 0, secs, chan)                               # the "extract": a silence of the slot's shape
    md5 = hashlib.md5(open(slot, "rb").read()).hexdigest()
    with open(os.path.join(proj, ".checksums.md5"), "w", newline="\n") as f:
        f.write("%s\t%s\n" % (rel, md5))
    st = os.stat(card)
    name = os.path.basename(card)
    version = ".".join(name.split("-", 1)[1].split(".")[0].split("_spike")[0].split("_")[:3])
    with open(os.path.join(proj, ".extract_source.json"), "w") as f:
        json.dump({"input_path": card, "input_name": name, "size": st.st_size, "mtime": int(st.st_mtime),
                   "card_version": version}, f, indent=2)
    shutil.copyfile(tones[0], slot)                        # file 1: the slot's replacement
    from pinball_decryptor.core import staged_changes as SC
    if mode == "turn":
        data = {"sound_modes": {"names": [], "slots": {}, "turns": {rel: tones[1:]}}}
    else:
        data = {"sound_modes": {"names": MODE_NAMES, "slots": {rel: {"2": tones[1], "3": tones[2]}}},
                "editions": {"names": EDITION_NAMES},
                "service_menu": {"on": ["music_mode", "edition"]}}
    SC.save(proj, data)


def menu_walk(proj):
    """``(page name, rank, music row, edition row)`` of the rows a Write places, or raise saying why not."""
    from pinball_decryptor.plugins.stern import service_menu as SM
    elf, _src = SM.find_program(proj)
    rows = SM.wanted(proj)
    menu = SM.pages(elf, rows)
    if menu.get("refused"):
        raise RuntimeError("the menu refuses %s" % menu["refused"])
    for page in menu["pages"]:
        keys = [r.get("key") for r in page["rows"]]
        if "music_mode" in keys:
            if page.get("rank") is None or "edition" not in keys:
                raise RuntimeError("MUSIC MODE is on %s (rank %s) without EDITION beside it: %s"
                                   % (page.get("path"), page.get("rank"), keys))
            return page["path"], page["rank"], keys.index("music_mode"), keys.index("edition")
    raise RuntimeError("no page carries MUSIC MODE")


def main():
    mode = os.environ.get("MODE", "")
    if mode not in ("turn", "music") or len(sys.argv) < 3:
        sys.exit(__doc__)
    card, setdir = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    proj = os.path.abspath(sys.argv[3]) if len(sys.argv) > 3 else setdir + "-project"
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.plugins.stern import sound_modes as SMo
    os.makedirs(os.path.dirname(setdir), exist_ok=True)
    t0 = time.time()
    logf = open(setdir + ".log", "w", encoding="utf-8")

    def log(m, *a, **k):
        line = "%7.1fs %s" % (time.time() - t0, m)
        print(line, flush=True)
        logf.write(line + "\n")
        logf.flush()
    report = {}
    tones_dir = setdir + "-tones"
    os.makedirs(tones_dir, exist_ok=True)
    work = tempfile.mkdtemp(prefix="soundset_", dir=os.path.dirname(setdir))
    try:
        cands = candidates(card, work, log)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if not cands:
        sys.exit("no request plays one short record of its own on %s" % card)
    log("candidates: %s" % ", ".join("req %d idx %d (%.2f s)" % (r, i, s) for r, i, _c, s, _s in cands[:CANDIDATES]))
    err = None
    for req, idx, chan, secs, sids in cands[:CANDIDATES]:
        rel = "audio/idx%04d.wav" % idx
        log("trying request %d -> idx %d (%s, %.2f s, sound id(s) %s)"
            % (req, idx, "mono" if chan == 1 else "stereo", secs, sids))
        tones = []
        for name, hz in TONES:
            tones.append(os.path.join(tones_dir, name))
            wav(tones[-1], hz, min(1.0, secs * 0.9), chan)
        make_project(proj, card, rel, secs, chan, mode, tones)
        try:
            walk = menu_walk(proj) if mode == "music" else None
            E.write_overrides(card, proj, setdir, log=log, progress=lambda *a, **k: None)
            cfg = os.path.join(setdir + E.OVERRIDE_MODES_SUFFIX, SMo.CFG_NAME)
            if not os.path.isfile(cfg):
                raise RuntimeError("the set carries no sounds.cfg")
            text = open(cfg, encoding="utf-8", errors="replace").read()
            live = [ln.split("\t") for ln in text.splitlines() if ln and not ln.startswith("#") and ln != "only"]
            if not live:
                raise RuntimeError("sounds.cfg names nothing for the slot")
            if mode == "turn":
                # files in turn in image.bin: `turn` lines (the record lookup); in the app's sound bank (PAD-749,
                # every file a bank can hold): `tsid <file> <key> <game sid> <bank sid>`, the sid this request plays
                turn = [ln for ln in live if ln[0] == "turn"]
                tsid = [ln for ln in live if ln[0] == "tsid"]
                if not turn and not tsid:
                    raise RuntimeError("sounds.cfg has no turn or tsid line")
                stray = {int(ln[3]) for ln in tsid} - set(sids)
                if stray:
                    raise RuntimeError("its files in turn are played by sound id(s) %s, not the request's %s"
                                       % (sorted(stray), sids))
        except Exception as e:                             # noqa: BLE001 - the next candidate
            err = "%s: %s" % (type(e).__name__, e)
            log("idx %d refused: %s" % (idx, err))
            traceback.print_exc()
            continue
        key = os.path.basename(card).split("_spike")[0].replace("-", " ").split()
        report = {"KEY": "%s-%s" % (key[0], ".".join(key[1].split("_")[:2])), "MODE": mode, "CARD": card,
                  "SET": setdir, "SLOT": "idx %d request %d sids %s %s %.2f s" % (
                      idx, req, ",".join(map(str, sids)), "mono" if chan == 1 else "stereo", secs),
                  "REQ": str(req), "GAP": "2" if secs < 1.5 else "5"}
        if mode == "music":
            path, rank, row, ed = walk
            from pinball_decryptor.plugins.stern import service_menu as SM
            steps = " ".join(SM.walk(rank, row))
            with open(setdir + ".steps", "w", newline="\n") as f:
                f.write(steps + "\n")
            report.update(PAGE=path, RANK=str(rank), ROW=str(row), EDROW=str(ed - row), STEPS=steps, GAP="5")
        report["CFG"] = " | ".join(" ".join(ln) for ln in live)
        break
    else:
        sys.exit("no candidate took (last: %s)" % err)
    with open(setdir + ".txt", "w", newline="\n") as f:
        for k, v in report.items():
            f.write("%s %s\n" % (k, v))
    log("DONE " + json.dumps(report))


if __name__ == "__main__":
    main()
