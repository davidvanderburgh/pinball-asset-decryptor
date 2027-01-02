"""PAD-2780 emulator proof: a mix made at the Mix desk plays in a Spike 2 game, at the loudness of the songs it replaces.

    python scripts/proof_pad2780_rig.py <out dir> --slot N --project <sounds of a Spike 2 card> --whole <rel> --cut <rel>

The app is served headless from this tree on rig slot N (muted, hidden; take the slot with riglock.sh first).  The card is
booted twice through "See it in the game": as it is, and with the medley of shot_pad2780.py used in both slots through the
desk's own calls.  --whole plays all of the medley, --cut has "Cut to the original's length" on.  Each time the game is asked
for both songs and what its sound card was given is cut out of the rig's capture, measured by proof_pad2710_rig.measure().

Saved in <out>: result.json, <run>_<whole|cut>.wav, the medley's file, mode logs.
"""
import json
import os
import re
import shutil
import site
import subprocess
import sys
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import proof_pad2710_rig as P  # noqa: E402
import rig_scratch  # noqa: E402
import webui_shot  # noqa: E402
from shot_pad2780 import medley, sounds  # noqa: E402

P.HELPER = P.HELPER.replace("PAD-2710", "PAD-2780").replace("made sounds proof", "mix desk proof")
say, win_to_wsl, RATE = P.say, P.win_to_wsl, P.RATE


def lufs(path, at, seconds):
    """The loudness of a stretch of a WAV, as ffmpeg's EBU R 128 meter reads it."""
    from pinball_decryptor.core.audio import find_ffmpeg
    err = subprocess.run([find_ffmpeg(), "-hide_banner", "-nostats", "-ss", str(at), "-t", str(seconds), "-i", path, "-af", "ebur128",
                          "-f", "null", "-"], capture_output=True, text=True, errors="replace").stderr
    return float(err.rsplit("I:", 1)[1].split("LUFS")[0])


def rms(path, at, seconds):
    import numpy as np
    x = P.read(path)[int(at * RATE):int((at + seconds) * RATE)]
    return round(10 * float(np.log10(np.mean(x * x) + 1e-12)), 1)


def main():
    out = os.path.abspath(sys.argv[1])
    opt = lambda name: sys.argv[sys.argv.index(name) + 1]           # noqa: E731
    slot, project = opt("--slot"), os.path.abspath(opt("--project"))
    rels = {"whole": opt("--whole"), "cut": opt("--cut")}
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: --slot must be a rig slot of 1 to 5, taken with riglock.sh")
        return 2
    os.makedirs(out, exist_ok=True)
    rig = P.Rig(slot, out)
    there = rig("up").strip()
    if there:
        print("refused: a game is already running in rig %s: %s" % (slot, there))
        return 3
    from pinball_decryptor.core import mix_desk
    from pinball_decryptor.plugins.stern import engine, see_in_game
    stock = {k: shutil.copy(os.path.join(project, r.replace("/", os.sep)), os.path.join(out, "original_%s.wav" % k)) for k, r in rels.items()}
    asks = {k: see_in_game.resolve(project, "audio", r)[1].targets[-1].args[1:] for k, r in rels.items()}
    say("asks", asks)
    result = {"asks": asks, "slots": rels, "runs": {}}
    scratch = rig_scratch.make("pad2780rig-")
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P.LAUNCHER % REPO)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "manufacturers": {
            "stern": {"extract_output": project, "write_assets": project}}}, f)
    cfg, tmp = os.path.join(scratch, "cfg", "pinball_decryptor"), os.path.join(scratch, "tmp")
    os.makedirs(cfg)
    os.makedirs(tmp)
    with open(os.path.join(cfg, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env={
        "PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "", "PAD_UI_NO_PREREQS": "1",
        "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-2780", "PAD_HIDDEN": "1", "PAD_AUDIO": "0"})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    emu = lambda: webui_shot.state(url).get("emulate", {}) or {}    # noqa: E731
    aud = lambda: webui_shot.state(url)["audio"]                    # noqa: E731

    def until(what, test, seconds):
        end = time.time() + seconds
        while not test():
            if time.time() > end:
                raise SystemExit("gave up on " + what)
            time.sleep(.5)

    def stop():
        if emu().get("up") or emu().get("running"):
            api("emulate.toggle")
        end = time.time() + 20
        while rig("up").strip() and time.time() < end:
            time.sleep(2)
        left = rig("stop").strip()
        say("stopped" if not left else "STILL UP: " + left)

    def run(name, refs):
        say(name, "see:", api("audio.menu_action", "see_game", rels["whole"]))
        t0, texts = time.time(), []
        while time.time() - t0 < 1500:
            see = emu().get("see") or {}
            if see.get("text") and (not texts or texts[-1] != see["text"]):
                texts.append(see["text"])
                say("  card:", see["text"])
            if texts and not see.get("busy"):
                break
            time.sleep(3)
        rows = result["runs"][name] = {"card": texts, "heard": {}}
        time.sleep(5)
        rig("shot", win_to_wsl(os.path.join(out, name + "_frame.png")))
        moved = engine.read_override_manifest(os.path.join(tmp, "spike2_overrides")).get("sound_keys")
        time.sleep(25)                                              # the game starts its own theme as the ball goes into play
        for kind, (request, *key) in asks.items():
            request, *key = see_in_game.moved_args(("sound", request, *key), moved)[1:]
            secs = 47
            for _ in range(3):
                before, since = len(rig("modelog").splitlines()), rig.size()
                rig("ask", request, *key)
                time.sleep(secs)
                theirs = [ln for ln in rig("modelog").splitlines()[before:] if re.search(r"\] sound \d+ ", ln)][1:]
                if not theirs:
                    break
                say("   the game started a sound of its own, asking again:", theirs[0].strip())
            wav = os.path.join(out, "%s_%s.wav" % (name, kind))
            raw = wav[:-4] + ".raw"
            rig("cut", str(since), str((secs + 1) * RATE * 4), win_to_wsl(raw))
            with open(raw, "rb") as f, wave.open(wav, "wb") as w:
                w.setnchannels(2)
                w.setsampwidth(2)
                w.setframerate(RATE)
                data = f.read()
                w.writeframes(data[:len(data) // 4 * 4])
            os.remove(raw)
            m = P.measure(refs[kind], wav)
            m["lufs"], m["rms_db"] = lufs(wav, m["at_s"], m["heard_s"]), rms(wav, m["at_s"], m["heard_s"])
            m["log"] = [ln.strip() for ln in rig("modelog").splitlines()[before:] if "sound" in ln][:6]
            rows["heard"][kind] = m
            say("  ", kind, m)
        with open(os.path.join(out, name + "_mode.log"), "w", encoding="utf-8") as f:
            f.write(rig("modelog"))

    ours = True
    try:
        time.sleep(3)
        api("ui.pick_manufacturer", "stern")
        api("ui.set_era", "spike2")
        api("ui.select_tab", "audio")
        until("the list", lambda: aud().get("rows") and not aud().get("scanning") and "still checking" not in (aud().get("status") or ""), 180)
        run("stock", stock)
        stop()
        recipe, refs = medley(sounds(os.path.join(scratch, "mine"))), {}
        for kind, rel in rels.items():
            mix_desk.save_draft(project, rel, recipe)
            assert api("audio.mix_open", rel)
            ready = lambda: (lambda d: d and not d["busy"] and not d["play"]["busy"] and d["play"]["path"])(aud().get("mix_desk"))      # noqa: E731
            until("the desk", ready, 60)
            assert len(aud()["mix_desk"]["parts"]) == 3 and api("audio.mix_use") is True
            until("the mix", lambda: not aud().get("mix_desk"), 60)
            until("the replacement", lambda: rel in _audio(project), 30)
            refs[kind] = _audio(project)[rel]
        ticked = api("audio.menu_action", "cut_one", rels["cut"])
        say("cut tick:", ticked)
        assert ticked
        shutil.copy(refs["whole"], os.path.join(out, "medley.wav"))
        # the cut one is heard for as long as the original
        with wave.open(stock["cut"]) as w:
            seconds = w.getnframes() / w.getframerate()
        with wave.open(refs["cut"]) as r, wave.open(os.path.join(out, "medley_cut.wav"), "wb") as w:
            w.setparams(r.getparams())
            w.writeframes(r.readframes(int(seconds * r.getframerate())))
        refs["cut"] = os.path.join(out, "medley_cut.wav")
        time.sleep(3)
        with open(os.path.join(project, ".staged_changes.json"), encoding="utf-8") as f:
            shutil.copyfileobj(f, open(os.path.join(out, "staged.json"), "w", encoding="utf-8"))
        run("mix", refs)
    except P.LostSlot as e:
        ours = False
        say("STOPPED:", e)
    finally:
        if ours:
            stop()
        proc.terminate()
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1)
    say("RESULT", json.dumps({n: {k: [h[x] for x in ("match", "heard_s", "level_db", "rms_db", "lufs")] for k, h in r["heard"].items()}
                              for n, r in result["runs"].items()}))
    return 0


def _audio(project):
    from pinball_decryptor.core import staged_changes
    return (staged_changes.load(project) or {}).get("audio") or {}


if __name__ == "__main__":
    sys.exit(main())
