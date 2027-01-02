"""PAD-2784 proof on a Spike 2 rig: a Send of one clip and one sound goes in beside a game in play.

    python3 proof_pad2784_rig.py <work> <linux work> <slot> <out> live|restart|stay      (root, in WSL; <linux work> not under /var/tmp, which the rig covers)

The rig plays Godzilla LE 1.17 off a loop mounted copy of the card's own game partition, and the "machine" is a chroot of
the card's own system partition with that same mount as /games and the rig game's own /proc (its PID namespace, so a stop
can only reach this rig's game).  The app's real send() runs against it: every command is the card's own shell and
tools; only the network is missing.  Build 1 goes in by a Send first, with no game up.  live: build 2 over build 1, game in play.  restart: build 3 over build 2."""
import json
import os
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
RIG = os.path.join(REPO, "tools", "spike2_emu")
STOCK = "/mnt/d/Pinball/images/Stern/spike2/godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw"
T0 = time.time()


def say(text):
    print("%6.1f %s" % (time.time() - T0, text), flush=True)


def run(*cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def must(*cmd):
    r = run(*cmd)
    if r.returncode:
        raise SystemExit("%s: %s" % (" ".join(cmd), r.stderr.strip()))
    return r.stdout


class Sftp:
    """The file half of the connection, on the chroot's folder."""

    def __init__(self, root):
        self.root = root

    def _p(self, path):
        """*path* as the machine sees it: a link is followed inside the machine, never out to this computer."""
        cur, todo = "/", [x for x in path.split("/") if x]
        for _ in range(200):
            if not todo:
                return self.root + cur
            part = todo.pop(0)
            nxt = os.path.normpath(os.path.join(cur, part))
            if os.path.islink(self.root + nxt):
                t = os.readlink(self.root + nxt)
                cur, todo = ("/" if t.startswith("/") else cur), [x for x in t.split("/") if x] + todo
            else:
                cur = nxt
        raise OSError("too many links: %s" % path)

    def open(self, path, mode="rb"):
        f = open(self._p(path), mode if "b" in mode else mode + "b")

        class F:
            def __getattr__(self, n):
                return getattr(f, n)

            def readv(self, chunks):
                for off, n in chunks:
                    f.seek(off)
                    yield f.read(n)

            def set_pipelined(self, *_a):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *_a):
                f.close()
        return F()

    def stat(self, path):
        return os.stat(self._p(path))

    def chown(self, path, uid, gid):
        os.chown(self._p(path), uid, gid)

    def chmod(self, path, mode):
        os.chmod(self._p(path), mode)

    def truncate(self, path, size):
        os.truncate(self._p(path), size)

    def utime(self, path, times):
        os.utime(self._p(path), times)

    def readlink(self, path):
        return os.readlink(self.root + path)

    def listdir_attr(self, path):
        out, real = [], self._p(path)
        for name in os.listdir(real):
            st = os.lstat(os.path.join(real, name))
            out.append(type("A", (), {"filename": name, "st_mode": st.st_mode, "st_size": st.st_size,
                                      "st_uid": st.st_uid, "st_gid": st.st_gid, "st_mtime": st.st_mtime}))
        return out

    def close(self):
        pass


def machine(root, game_pid, marks):
    from pinball_decryptor.core import remote_send as RS

    class StandIn(RS.SshMachine):
        def __init__(self):
            self.host, self.port, self.user, self.sftp = "stand-in", 0, "root", Sftp(root)
            self._lanes, self._parked, self._wide, self._wide_port, self._widened = [], None, None, None, True
            _rc, out = self.sh("cat /proc/sys/kernel/random/boot_id", check=False)
            self._boot = out.strip()

        def _alive(self):
            return True

        def close(self):
            pass

        def widen(self, log=None):
            pass

        def sh(self, script, stdin=b"", timeout=600, check=True):
            full = "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\nexport PATH\n" + script
            if game_pid and os.path.exists("/proc/%d" % game_pid):
                cmd = ["nsenter", "-t", str(game_pid), "-p", "chroot", root]
            else:                                   # the game's namespace went with it: a machine with no game
                cmd = ["unshare", "-p", "-f", "bash", "-c",
                       'umount -l "$0/proc" 2>/dev/null; mount -t proc proc "$0/proc"; exec chroot "$0" "$@"', root]
            name = "/run/cmd-%d.sh" % time.monotonic_ns()
            with open(root + name, "wb") as f:
                f.write(full.encode("utf-8", "surrogateescape"))
            # a file for the answer, not a pipe: what a script leaves running must not hold this up
            with open(root + name + ".out", "w+b") as o, open(root + name + ".err", "w+b") as e:
                rc = subprocess.run(cmd + ["/bin/sh", name], input=stdin, stdout=o, stderr=e, timeout=timeout).returncode
                o.seek(0), e.seek(0)
                text, err = o.read().decode("utf-8", "replace"), e.read().decode("utf-8", "replace")
            if rc and "-v" in sys.argv:
                say("sh rc=%d %s | %s" % (rc, script.strip().splitlines()[0][:80], err[:200]))
            if check and rc:
                raise RS.SendError("The machine refused a step (%s): %s" % (script.strip().splitlines()[0][:60],
                                                                           (err or text)[:300]))
            return rc, text

        def _put(self, path, fileobj, size, callback=None):
            done = 0
            with open(self.sftp._p(path), "wb") as f:
                while True:
                    b = fileobj.read(32768)
                    if not b:
                        break
                    f.write(b)
                    done += len(b)
                    if callback:
                        callback(done, size)
            marks.append(("last byte of " + os.path.basename(path), time.time()))

        def write_ranges(self, path, ranges):
            marks.append(("sound write starts", time.time()))
            super().write_ranges(path, ranges)
            marks.append(("sound write done", time.time()))

        def commit(self, renames, links, deletes):
            super().commit(renames, links, deletes)
            marks.append(("files renamed into place", time.time()))

        def reboot(self):
            marks.append(("reboot asked", time.time()))

    return StandIn()


def part(img, n):
    from pinball_decryptor.core import remote_send as RS
    return [p for p in RS._partitions(img) if p[0] == n][0]


def setup(work, lw):
    """The stock card's system and game partitions as files, mounted as the machine has them: read only."""
    root = lw + "/root"
    os.makedirs(root, exist_ok=True)
    for n in (2, 3):
        p = part(STOCK, n)
        img = "%s/p%d.img" % (lw, n)
        if not os.path.exists(img):
            must("dd", "if=" + STOCK, "of=" + img, "iflag=skip_bytes,count_bytes", "skip=%d" % p[2],
                 "count=%d" % p[3], "bs=4M", "conv=sparse")
        must("mount", "-o", "loop,rw", img, root if n == 2 else root + "/games")
    for d in ("dev", "run", "tmp"):                 # /tmp is a link on the card: followed inside it
        p = Sftp(root)._p("/" + d)
        os.makedirs(p, exist_ok=True)
        must("mount", "-t", "tmpfs", "tmpfs", p)
    for d in ("null", "zero", "urandom", "random"):
        open(root + "/dev/" + d, "w").close()
        must("mount", "--bind", "/dev/" + d, root + "/dev/" + d)
    os.makedirs(lw + "/data", exist_ok=True)
    must("mount", "--bind", lw + "/data", root + "/data")
    for d in ("", "/games"):
        must("mount", "-o", "remount,ro", root + d)
        must("mount", "-o", "remount,bind,rw", root + d)       # the card is read only, this mount of it is not
    return root


def job(line, timeout=900):
    """One line in rigjob.sh's shell."""
    return run("bash", "-c", '. "$RIG/rigjob.sh"; JOB_OUT=$PROOF_OUT; KEY=godzilla_le-1.17; GAME=godzilla_le; '
               'DUMP=$ROOT/dump; LIST=$DUMP/tables/$GAME/switch_list.txt; JOB_T0=$(date +%s); ' + line, timeout=timeout)


def env(name):
    return job('echo "$%s"' % name).stdout.strip()


def score(addr):
    r = run("python3", RIG + "/guestmem.py", "read", hex(addr), hex(addr + 4))
    return (r.stdout + r.stderr).strip()[-80:]


def game_pid(root):
    """This rig's game: the process named "game" that runs in this rig's root."""
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                s = open("/proc/%s/stat" % d).read()
                if " (game) " in s and root + "/" in open("/proc/%s/mountinfo" % d).read() + os.readlink("/proc/%s/root" % d) + "/":
                    return int(d)
            except OSError:
                pass
    return 0


def plan_of(build):
    from pinball_decryptor.core import remote_send as RS
    from pinball_decryptor.plugins.stern import engine
    rec = engine.read_build_manifest(build)
    rec["stock"]["path"] = STOCK
    return RS._open_spike2(build, rec, lambda *_a, **_k: None)


def boot(rig_root, root):
    """A game in play with a score, and this machine's /proc on it: its process number."""
    r = job('gs_wait_show() { sleep 5; }; job_boot 30; job_wait_attract 400 && job_start_game; echo "WHY $JOB_WHY"')
    say(r.stdout.strip()[-900:])
    pid = game_pid(rig_root)
    if not pid:
        raise SystemExit("no game: " + r.stderr[-400:])
    must("nsenter", "-t", str(pid), "-p", "mount", "-t", "proc", "proc", root + "/proc")
    say("game pid %d" % pid)
    job('sw() { grep -i "$1" "$LIST" | grep -oE "[0-9]+" | head -1; }; '
        'for i in 1 2 3 4; do job_press "$(sw sling)"; job_press "$(sw "pop bumper")"; job_sleep 1; done')
    return pid


def main():
    work, lw, slot, out, what = sys.argv[1:6]
    os.makedirs(out, exist_ok=True)
    os.environ.update(PAD_SLOT=slot, PAD_LABEL="PAD-2784", PAD_HIDDEN="1", PAD_AUDIO="0", PAD_PLAYFIELD="0",
                      RIG=RIG, PROOF_OUT=out, PAD_OPEN_LOG="2", PAD_SOUNDLOG="1", PAD_GL_WIN_EVERY="1",
                      PAD_SOUNDLOG_STAGE=lw + "/stage", PAD_GAME_DIR=lw + "/root/games/godzilla_le")
    for k in ("PAD_CARD", "PAD_GAME", "PAD_CARD_IMAGE"):
        os.environ.pop(k, None)
    from pinball_decryptor.core import remote_send as RS
    from pinball_decryptor.plugins.stern import mode_runtime as MR
    import shutil
    os.makedirs(lw + "/stage", exist_ok=True)
    from pinball_decryptor.plugins.stern import mode_tryit as MT
    shutil.copyfile(MR.prebuilt_object("arm"), lw + "/stage/" + MT.OBJECT_NAME)
    shutil.copyfile(RIG + "/modes/sdk/ports/godzilla_le-1.17.port", lw + "/stage/" + MT.PORT_NAME)
    open(lw + "/stage/soundlog.only", "w").write("PAD-2784\n")
    root = setup(work, lw)
    rig_root, dump = env("ROOT"), env("DUMP")
    say("machine at %s, rig at %s" % (root, rig_root))
    res = {"what": what}
    if not os.path.exists(lw + "/data/pad/remote_send.json"):
        with plan_of(work + "/b1.raw") as plan:
            say("build 1: " + RS.send(plan, machine(root, 0, []), log=lambda t, *_a, **_k: say("SEND " + str(t))))
    try:
        pid = boot(rig_root, root)

        def ask(tag):
            got = {}
            for kind, arg in (("sound", "188"), ("clip", "fighter_award2")):
                raw = dump + "/audio.raw"
                a = os.path.getsize(raw) if os.path.exists(raw) else 0
                n = os.path.getsize(dump + "/mode.log")
                run("bash", RIG + "/modes/tryit.sh", "startmode", kind, arg)
                time.sleep(1.5)
                if kind == "clip":
                    for i in range(3):
                        job('job_shot "%s/%s_%d.png"' % (out, tag, i), timeout=60)
                time.sleep(4.5)
                with open(dump + "/mode.log", "rb") as f:
                    f.seek(n)
                    got[kind] = [x for x in f.read().decode("utf-8", "replace").splitlines() if "start a mode" in x]
                if kind == "sound" and os.path.exists(raw):
                    with open(raw, "rb") as f, open("%s/%s.raw" % (out, tag), "wb") as g:
                        f.seek(a // 4 * 4)
                        g.write(f.read())
            say("%s: %s" % (tag, got))
            res[tag] = got

        if what == "stay":                                       # a game kept up, to look at by hand
            while not os.path.exists(out + "/end"):
                time.sleep(1)
            return
        ask("before")
        res["score_before"] = score(0x793c18)
        build = work + ("/b2.raw" if what == "live" else "/b3.raw")
        marks, lines = [], []

        def log(text, *_a, **_k):
            lines.append("%6.1f %s" % (time.time() - T0, text))
            say("SEND " + str(text))
        m = machine(root, pid, marks)
        say("machine sees game pids %s; mounts %s" % (m.game_pids(), [x for x in m.mounts() if x[1] in ("/", "/games")]))
        t = time.time()
        with plan_of(build) as plan:
            res["open_s"] = round(time.time() - t, 1)
            t = time.time()
            res["said"] = RS.send(plan, m, log=log)
        end = time.time()
        res["send_s"] = round(end - t, 1)
        res["marks"] = [(k, round(w - t, 2)) for k, w in marks]
        last = [w for k, w in marks if "byte" in k or k == "sound write done"]
        res["last_byte_to_done_s"] = round(end - max(last), 2) if last else None
        res["score_after"] = score(0x793c18)
        res["same_pid"] = game_pid(rig_root) == pid
        res["mounts_after"] = [x for x in open("/proc/mounts").read().splitlines() if x.split()[1] in (root, root + "/games")]
        res["send_log"] = lines
        say(json.dumps({k: v for k, v in res.items() if k != "send_log"}, indent=1))
        if not res["same_pid"]:                                     # held and ended: the machine comes back on the files
            job("job_stop")
            pid = boot(rig_root, root)
        if pid:
            ask("after")
            res["score_end"] = score(0x793c18)
            res["same_pid_end"] = game_pid(rig_root) == pid
        logs = env("PAD_LOGDIR")
        for f in ("gzwatch.log", "padvid.log"):
            for d in (logs, dump):
                if os.path.exists(d + "/" + f):
                    shutil.copyfile(d + "/" + f, out + "/" + f)
        shutil.copyfile(dump + "/mode.log", out + "/mode.log")
        res["sidx_opens"] = [x for x in open(out + "/gzwatch.log", errors="replace") if "sidx" in x][:5] \
            if os.path.exists(out + "/gzwatch.log") else None
    finally:
        job("job_stop")
        with open(out + "/result.json", "w") as f:
            json.dump(res, f, indent=1)
        say("result saved; rig stopped; " + run("umount", "-R", root).stderr.strip())


if __name__ == "__main__":
    main()
