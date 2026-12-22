"""PAD-2260 round 2 proof: modes only the project's log remembers, on a real project.

    python scripts/proof_pad2260_log.py old <SCRATCH project copy> <card> <v1.915.2 source tree>
    python scripts/proof_pad2260_log.py new <SCRATCH project copy> <this repo>

"old" runs the v1.915.2 code: it picks the project's music modes again one by one, as a user does
(so the app logs them), names the songs from the DJ Mixer and then changes one loudness. "new"
opens the project in this version, answers Yes and compares. The copy is renamed in place, so
never point it at a real project.
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path


def slots_of(project):
    with open(os.path.join(project, ".staged_changes.json"), encoding="utf-8") as f:
        got = (json.load(f).get("sound_modes") or {}).get("slots") or {}
    return {r.rpartition("/")[2][:7]: v for r, v in got.items()}, sorted(got)


def main():
    how, project, repo = sys.argv[1], os.path.abspath(sys.argv[2]), os.path.abspath(sys.argv[-1])
    sys.path.insert(0, repo)
    import pinball_decryptor
    print("code:", os.path.dirname(pinball_decryptor.__file__))
    from pinball_decryptor.webui import compat
    from tests.test_gui_audio_rename import _load
    from tests.webui_harness import web_app
    want_file = os.path.join(project, "wanted.json")
    said = []

    def ask(title, text, **_k):
        said.append((title, text))
        return True
    tmp = Path(tempfile.mkdtemp(prefix="p2260-"))

    def wait(w, fn, timeout=300):
        end = time.time() + timeout
        while time.time() < end:
            if fn():
                return
            time.sleep(0.2)
        raise SystemExit("timed out; dialogs: %r" % said)

    if how == "old":
        path = os.path.join(project, ".staged_changes.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        want = data.pop("sound_modes")
        data["sound_modes"] = {"names": want["names"], "slots": {}, "levels": {}}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
            json.dump({"input_path": sys.argv[3], "input_name": os.path.basename(sys.argv[3])}, f)
    with web_app(tmp, mfr="stern", era="spike2") as w:
        compat.messagebox.askyesno = ask
        compat.messagebox.showinfo = lambda t, m, **k: said.append((t, m))
        svc = _load(w, project)
        idle = lambda: not w.state("audio")["scanning"]      # noqa: E731
        wait(w, idle)
        if how == "old":
            for rel, files in want["slots"].items():
                for m, f in files.items():
                    svc._ask_audio_files = lambda title, f=f: [f]
                    assert w.run(lambda: svc._mode_action("mode_pick:" + m, rel)), (rel, m)
            with open(want_file, "w", encoding="utf-8") as f:
                json.dump({r[6:13]: v for r, v in want["slots"].items()}, f)
            print("picked modes on", len(svc._modes), "sounds")
            w.call("audio.name_mixer_songs")
            wait(w, lambda: any("Named" in m for _t, m in said) or len(said) > 3)
            time.sleep(3)
            wait(w, idle)
            print("after naming, held in memory:", len(svc._modes))
            rel = next(r for r in svc._by_rel if "idx0100" in r)
            w.run(lambda: (svc._level.update({rel: 3}), svc._save_staged_changes()))
        else:
            wait(w, lambda: svc._modes and idle(), 120)
    print("dialogs:", said)
    got, names = slots_of(project)
    print(len(got), "sounds have modes in the settings:", names[:4])
    if how == "new":
        with open(want_file, encoding="utf-8") as f:
            want = json.load(f)
        bad = {k: (want[k], got.get(k)) for k in want if want[k] != got.get(k)}
        print("same files on the same sounds as before:", not bad, bad)


if __name__ == "__main__":
    main()
