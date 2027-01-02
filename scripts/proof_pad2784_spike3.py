"""PAD-2784 proof on a Spike 3 rig: a Send of one clip and one sound goes in beside a Star Wars ELG 1.10 game in play.

    python3 proof_pad2784_spike3.py <work> <linux work> <slot> <out> <stock.raw>       (root, in WSL; hidden, muted)

The "machine" is the rig game's own view: its mount and process namespaces and its root (the card's own system files, its
/games).  The app's real send() runs against it, every command in the card's own shell; only the network is missing.
The card store's copy of this title has no image.bin, so the stock card's own is put in at launch - which also puts it in
the overlay's upper layer, where a write in place reaches the file the game has open."""
import glob
import json
import os
import shutil
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import proof_pad2784_rig as P2                       # noqa: E402  (puts the repo on the path too)

say, REPO = P2.say, P2.REPO
T = os.path.join(REPO, "tools", "spike3_emu")
SDK = os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk")
TITLE, PORT, SCORES = "star_wars_elg", "star_wars_elg-1.10.port", 0x007122C0
REQUEST, CLIP, OTHER = "155", "AM_SCENE_035", "AM_SCENE_009"      # OTHER is not in the Send: played in between, as in a game


def press(slot, *a):
    r = subprocess.run(["python3", T + "/s3press.py", a[0], slot] + list(a[1:]), capture_output=True, text=True)
    return (r.stdout + r.stderr).strip()[-160:]


def wait_log(path, want, secs, every=0.5):
    end = time.time() + secs
    while time.time() < end:
        try:
            text = open(path, encoding="utf-8", errors="replace").read()
            if any(w in text for w in want):
                return True
        except OSError:
            pass
        time.sleep(every)
    return False


def game_pid(sd):
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                if " (game) " in open("/proc/%s/stat" % d).read() and os.readlink("/proc/%s/root" % d) == sd + "/root":
                    return int(d)
            except OSError:
                pass
    return 0


def shot(sd, to):
    """The last whole picture of the screen: the newest can be half written, and old ones are tidied away."""
    fr = sorted(glob.glob(sd + "/frames/frame_*.png"), key=lambda p: int(p.rsplit("_", 1)[1][:-4]))
    if len(fr) > 1:
        shutil.copyfile(fr[-2], to)


def scores(pid):
    base = [int(x.split("-")[0], 16) for x in open("/proc/%d/maps" % pid) if x.rstrip().endswith("/game")]
    if not base:
        return None
    with open("/proc/%d/mem" % pid, "rb") as f:
        f.seek(min(base) + SCORES)
        return list(struct.unpack("<4Q", f.read(32)))


def machine(pid, marks):
    from pinball_decryptor.core import remote_send as RS
    m = P2.machine("/proc/%d/root" % pid, 0, marks)

    def sh(script, stdin=b"", timeout=600, check=True):
        name = "/run/cmd-%d.sh" % time.monotonic_ns()
        root = m.sftp.root
        with open(root + name, "wb") as f:
            f.write(("PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\nexport PATH\n" + script)
                    .encode("utf-8", "surrogateescape"))
        with open(root + name + ".out", "w+b") as o, open(root + name + ".err", "w+b") as e:
            rc = subprocess.run(["nsenter", "-t", str(pid), "-m", "-p", "-r", "-w", "/bin/sh", name], input=stdin,
                                stdout=o, stderr=e, timeout=timeout).returncode
            o.seek(0), e.seek(0)
            text, err = o.read().decode("utf-8", "replace"), e.read().decode("utf-8", "replace")
        if rc:
            say("sh rc=%d %s | %s" % (rc, script.strip().splitlines()[0][:80], err[:200]))
        if check and rc:
            raise RS.SendError("The machine refused a step (%s): %s" % (script.strip().splitlines()[0][:60], (err or text)[:300]))
        return rc, text
    m.sh = sh
    return m


def main():
    work, lw, slot, out, stock = sys.argv[1:6]
    from pinball_decryptor.core import remote_send as RS, ssh_spike3
    from pinball_decryptor.plugins.stern import engine, spike3_card
    from pinball_decryptor.plugins.stern.ext4 import Ext4Reader
    sd = "/var/tmp/pad-s3/slot" + slot
    dump, files = sd + "/connectivity.up/dump", lw + "/files"
    shutil.rmtree(files, ignore_errors=True)
    os.makedirs(files + "/games.patch"), os.makedirs(out, exist_ok=True)
    shutil.copy(SDK + "/prebuilt/mode64.so", lw + "/mode64.so")
    shutil.copy(SDK + "/ports/spike3/" + PORT, files + "/game.port")
    shutil.copy(T + "/proofs/modes/save.cfg", files + "/mode.cfg")
    img = lw + "/image.bin"
    if not os.path.exists(img):
        vol = spike3_card.open_games(stock, key_source=ssh_spike3.key_for(stock))
        rd = Ext4Reader(vol, 0, vol.size)
        node = rd.read_inode(2)
        for name in (TITLE, "image.bin"):
            node = rd.read_inode(next(c for n, c, _t in rd._iter_dir(node) if n == name))
        with open(img + ".part", "wb") as f:
            for _off, b in rd.read_file_chunks(node):
                f.write(b)
        os.rename(img + ".part", img)
        vol.close()
    say("stock image.bin: %d bytes" % os.path.getsize(img))
    os.symlink(img, files + "/games.patch/image.bin")
    with open(files + "/games.patch/patches", "w") as f:
        f.write(TITLE + "/image.bin|whole|image.bin|\n")
    open(files + "/startmode.on", "w").close()       # lets a sound or a clip be asked for by name, as the app's Emulate tab does
    env = dict(os.environ, PAD_LABEL="PAD-2784", PAD_HIDDEN="1", PAD_S3_AUDIO_OUT="1", PAD_HDVIDEO_CONF="/dev/null",
               PAD_GL_FRAME_EVERY="6", PAD_GL_MAX_FRAMES="100000", PAD_S3_MODE_SO=lw + "/mode64.so", PAD_S3_MODE_FILES=files)
    env.pop("PAD_S3_AUDIO", None)
    log, res = dump + "/mode.log", {}
    if os.path.exists(log):
        os.remove(log)                             # an earlier run's in this slot
    runner = subprocess.Popen(["bash", T + "/s3run.sh", stock, "--slot", slot, "--fresh", "--bus", "--bridge", "--secs", "900"],
                              env=env, stdin=subprocess.DEVNULL, stdout=open(out + "/run.out", "w"), stderr=subprocess.STDOUT)
    try:
        end = time.time() + 300
        while time.time() < end and runner.poll() is None and not wait_log(log, ["ready on", "armed"], 1):
            pass
        if not wait_log(log, ["ready on", "armed"], 1):
            raise SystemExit("no runtime: " + open(out + "/run.out").read()[-800:])
        say("runtime up")
        time.sleep(20)
        for k in range(8):
            say("held Start: " + press(slot, "sw", "START BUTTON", "6000"))      # the first-boot GAME SETUP screen takes it
            time.sleep(7)
            say("Start: " + press(slot, "sw", "START BUTTON"))
            if wait_log(log, ["in_game 0 -> 1"], 9):
                break
            shot(sd, "%s/nogame_%d.png" % (out, k))
        else:
            raise SystemExit("no game: " + open(log).read()[-800:])
        for _ in range(6):
            got = press(slot, "plunge")
            say("game started; plunge: " + got)
            if "nothing in the shooter" not in got:
                break
            time.sleep(4)
        time.sleep(3)
        for s in ("LEFT LUKE ORBIT", "HIDDEN TARGET", "CENTER TARGET", "FORCE TARGET TOP"):
            press(slot, "sw", s)
            time.sleep(1)
        pid = game_pid(sd)
        say("game pid %d, scores %s" % (pid, scores(pid)))
        res["image_maps"] = [x.split()[-1] for x in open("/proc/%d/maps" % pid) if "image" in x][:4]
        res["image_fds"] = [x for x in (os.readlink(p) for p in glob.glob("/proc/%d/fd/*" % pid) if os.path.lexists(p)) if "image" in x]

        def held():
            return sorted({os.readlink(x).split("scene.assets/")[-1] for x in glob.glob("/proc/%d/fd/*" % pid)
                           if os.path.lexists(x) and ".asset" in os.readlink(x)})

        def ask(tag, what=(("sound", REQUEST), ("clip", OTHER), ("clip", CLIP))):
            got = {"clips open before": held()}
            for kind, arg in what:
                pcm = {p: os.path.getsize(p) for p in glob.glob(dump + "/pcm.*") if not p.endswith(".fmt")}
                n, vid = os.path.getsize(log), sd + "/padvid.log"
                v = os.path.getsize(vid) if os.path.exists(vid) else 0
                with open(dump + "/startmode.go.tmp", "w") as f:
                    f.write("%s %s\n" % (kind, arg))
                shutil.copyfile(dump + "/startmode.go.tmp", "/proc/%d/root/connectivity/dump/startmode.go" % pid)
                if kind == "clip":
                    for i in range(4):
                        time.sleep(1)
                        shot(sd, "%s/%s_%s_%d.png" % (out, tag, arg, i))
                time.sleep(6 if kind == "sound" else 1)
                kind = kind if kind == "sound" else arg
                got[kind + " open"] = held()
                got[kind] = [x for x in open(log, encoding="utf-8", errors="replace").read()[n:].splitlines()
                             if "start a mode" in x or "clip" in x][:8]
                if os.path.exists(vid):
                    got[kind + "_files"] = [x[-150:] for x in open(vid, errors="replace").read()[v:].splitlines() if "serving" in x][-4:]
                if kind == "sound":
                    for p, a in pcm.items():
                        with open(p, "rb") as f, open("%s/%s_%s.raw" % (out, tag, os.path.basename(p)), "wb") as g:
                            f.seek(a // 4 * 4)
                            g.write(f.read())
            if os.path.exists(dump + "/pcm.fmt"):
                got["fmt"] = open(dump + "/pcm.fmt").read().strip()
            say("%s: %s" % (tag, json.dumps(got, indent=1)))
            res[tag] = got

        ask("before")
        res["score_before"] = scores(pid)
        marks, lines = [], []
        build = work + "/s3.raw"
        if os.path.exists(build + ".pad-build.json") and "--no-send" not in sys.argv:
            rec = engine.read_build_manifest(build)
            rec["source_path"] = stock
            m, t = machine(pid, marks), time.time()
            say("machine sees game pids %s" % (m.game_pids(),))
            # the check for files in use, in this card's own shell: the sound file is mapped, the readme is not
            res["in_use"] = m.sh(RS.OPEN_FN + 'for f in /games/%s/image.bin /games/%s/data/README.TXT; do '
                                 'is_open $f && echo "open $f" || echo "not open $f"; done' % (TITLE, TITLE))[1].split("\n")[:2]

            def slog(text, *_a, **_k):
                lines.append("%6.1f %s" % (time.time() - t, text))
                say("SEND " + str(text))
            with RS._open_spike3(build, rec, slog) as plan:
                res["open_s"] = round(time.time() - t, 1)
                t = time.time()
                res["said"] = RS.send(plan, m, log=slog)
            end = time.time()
            res["send_s"], res["send_log"] = round(end - t, 1), lines
            res["marks"] = [(k, round(w - t, 2)) for k, w in marks]
            last = [w for k, w in marks if "byte" in k or k == "sound write done"]
            res["last_byte_to_done_s"] = round(end - max(last), 2) if last else None
            res["same_pid"], res["score_after"] = game_pid(sd) == pid, scores(pid)
            say(json.dumps({k: v for k, v in res.items() if k not in ("send_log", "before")}, indent=1))
            ask("after")

            res["same_pid_end"], res["score_end"] = game_pid(sd) == pid, scores(pid)
    finally:
        for p, n in ((log, "mode.log"), (sd + "/padvid.log", "padvid.log"), (sd + "/game.err", "game.err")):
            if os.path.exists(p):
                shutil.copyfile(p, out + "/" + n)
        with open(out + "/result.json", "w") as f:
            json.dump(res, f, indent=1)
        subprocess.run(["bash", T + "/s3launch.sh", "--stop", slot], capture_output=True)
        try:
            runner.wait(30)
        except subprocess.TimeoutExpired:
            runner.terminate()
        say("S3-END " + json.dumps({k: res.get(k) for k in ("send_s", "same_pid_end", "score_before", "score_end")}))


if __name__ == "__main__":
    main()
