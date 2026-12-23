"""PAD-2323 proof: the app's own Send (remote_send.sync) over a program that is running, on a real Linux kernel.

DoomWalrus666's Godzilla refused a 1.17 image with "open /games/godzilla_pro/conagent: text file busy".  Here /games
is a real file system in a private PID and mount namespace, and conagent is a real program kept alive by a loop, as
/etc/init.d/conagent_monitor does on the machine (started again within a second).  The Send runs the networked
machine class's real scripts and the machine's own piece helper (armv7, under qemu); only the parts that need a
machine (its connection, partitions, screen, restart) are stood in for.  Nothing leaves the PC.

A Send writes system files too (/etc/fstab), and a mount namespace alone does not keep those off the PC's own disk.
So everything runs chrooted in an overlay of / whose changes are held in memory and go with the namespace.

Run as root in Linux with qemu-user-static, from the code tree to prove:
    python3 scripts/proof_pad2323_busy.py"""
import errno
import hashlib
import os
import shutil
import subprocess
import sys
import time
import types

sys.path.insert(0, os.getcwd())
from pinball_decryptor.core import remote_send as RS  # noqa: E402

G = "/games/godzilla_pro"
AGENT = G + "/conagent"
HELPER = "/run/pad2323-pieces"
FSTAB = b"/dev/mmcblk0p3 /games ext4 ro 0 2\n"
BOOT = b"boot v1"


class Handle:
    def __init__(self, f):
        self.f = f

    def set_pipelined(self, on):
        pass

    def __getattr__(self, name):
        return getattr(self.f, name)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.f.close()


class Files:
    """The file calls a Send makes, on this file system, with the machine's words for a refused open."""
    truncate = staticmethod(os.truncate)
    chown = staticmethod(os.chown)
    chmod = staticmethod(os.chmod)
    utime = staticmethod(os.utime)
    stat = staticmethod(os.stat)
    readlink = staticmethod(os.readlink)

    def listdir_attr(self, path):
        out = []
        for name in os.listdir(path):
            st = os.lstat(os.path.join(path, name))
            out.append(types.SimpleNamespace(filename=name, st_mode=st.st_mode, st_size=st.st_size,
                                             st_mtime=int(st.st_mtime), st_uid=st.st_uid, st_gid=st.st_gid))
        return out

    def open(self, path, mode="r"):
        try:
            return Handle(open(path, mode if "b" in mode else mode + "b"))
        except OSError as e:
            if e.errno == errno.ETXTBSY:
                raise OSError("open %s: text file busy" % path) from e
            raise


class Tree:
    """What the Send reads an image's partition through: ``{relative path: (data, mode)}`` (data None: a folder)."""

    def __init__(self, files):
        self.nodes = {n: {"mode": (0o40755 if d is None else 0o100000 | m), "uid": 0, "gid": 0, "mtime": 1, "ctime": 1,
                          "size": len(d or b""), "_data": d or b"", "_runs": [], "_target": None}
                      for n, (d, m) in files.items()}
        self.kinds = {n: "dir" if d is None else "file" for n, (d, _m) in files.items()}

    def iter_tree(self):
        for i, n in enumerate(sorted(self.nodes)):
            yield n, self.kinds[n], i + 11, self.nodes[n]

    def mapped_ranges(self, node):
        return node["_runs"]

    def read_file_chunks(self, node):
        return [(0, node["_data"])] if node["_data"] else []

    def read_range(self, node, off, n):
        return node["_data"][off:off + n]

    def read_file_bytes(self, node):
        return node["_data"]


class Image(RS.Target):
    def __init__(self, games):
        root = {"etc": (None, 0), "etc/fstab": (FSTAB, 0o644)}
        super().__init__("godzilla_pro-1_17_0.raw", "stern-spike2",
                         {1: (8192, 16384, 0x0C), 2: (24576, 688128, 0x83), 3: (712704, 1000000, 0x83)},
                         {RS.ROOT: RS._Tree(Tree(root), RS.ROOT), RS.GAMES: RS._Tree(Tree(games), RS.GAMES)},
                         {1: (0, len(BOOT))}, [], None, {"name": "godzilla_pro-1_17_0.raw", "size": 1})

    def raw_chunks(self, num):
        return [(0, BOOT)]


class Machine(getattr(RS, "Ssh" + "Machine")):
    def __init__(self):
        self.sftp, self._lanes, self._pieces = Files(), [], "qemu-arm-static " + HELPER
        self.log = lambda *a, **k: None

    def sh(self, script, stdin=b"", timeout=600, check=True):
        p = subprocess.run(["sh", "-c", script], input=stdin, capture_output=True)
        if check and p.returncode:
            raise RS.SendError(p.stderr.decode()[-300:])
        return p.returncode, p.stdout.decode("utf-8", "surrogateescape")

    # ---- what needs a real machine
    def layout(self):
        return {1: (8192, 16384), 2: (24576, 688128), 3: (712704, 1000000)}

    def mounts(self):
        return [("/dev/root", "/"), ("/dev/mmcblk0p3", "/games")]

    def walk(self, root, skip=()):
        if root == "/":
            return {"/etc": ("dir", 0, 1, 0o755, 0, 0, None),
                    "/etc/fstab": ("file", len(FSTAB), 1, 0o644, 0, 0, None)}
        return super().walk(root, skip)

    def raw_sha1(self, num):
        return hashlib.sha1(BOOT).hexdigest()

    def _alive(self):
        return True

    def pieces_ready(self):
        return True

    def game_held(self):
        return False

    def _nothing(self, *a, **k):
        return None

    remount = stop_game = screen_changing = pause_game = resume_game = reboot = _nothing
    write_ledger = read_ledger = write_hash_cache = read_hash_cache = card_record = _nothing


def agents():
    out = []
    for d in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open("/proc/%s/cmdline" % d, "rb") as f:
                if f.read().startswith(AGENT.encode()):
                    out.append((int(d), os.readlink("/proc/%s/exe" % d)))
        except OSError:
            pass
    return out


def read(path):
    with open(path, "rb") as f:
        return f.read()


def mount(*args):
    subprocess.run(["mount", *args], check=True)


def private_root():
    """Move into an overlay of / kept in memory; only the code tree is bound in, read-only."""
    code, top = os.getcwd(), "/srv"
    mount("--make-rprivate", "/")
    mount("-t", "tmpfs", "-o", "size=400m", "t", top)
    for d in ("up", "work", "root"):
        os.mkdir(top + "/" + d)
    root = top + "/root"
    mount("-t", "overlay", "-o", "lowerdir=/,upperdir=%s/up,workdir=%s/work" % (top, top), "o", root)
    mount("-t", "proc", "proc", root + "/proc")
    mount("--bind", "/dev", root + "/dev")
    os.makedirs(root + code, exist_ok=True)
    mount("--bind", code, root + code)
    mount("-o", "remount,bind,ro", root + code)
    os.chroot(root)
    os.chdir(code)
    with open("/etc/fstab", "wb") as f:
        f.write(FSTAB)
    os.utime("/etc/fstab", (1, 1))


def main():
    private_root()
    os.makedirs(G)
    os.makedirs("/run", exist_ok=True)
    shutil.copy(str(RS.PIECES_DIR / "armv7" / "padpieces"), HELPER)
    os.chmod(HELPER, 0o755)
    old_agent = read("/bin/sleep")
    scene = os.urandom(3 << 20)
    old = {"conagent": (old_agent, 0o755), "scene.radium": (scene, 0o644)}
    # the new agent is still a program that runs
    new = {"conagent": (old_agent + b"version 1.17" * 9000, 0o755),
           "scene.radium": (os.urandom(200000) + scene[200000:], 0o644)}
    for name, (data, mode) in old.items():
        with open(G + "/" + name, "wb") as f:
            f.write(data)
        os.chmod(G + "/" + name, mode)
    inode = os.stat(G + "/scene.radium").st_ino
    loop = subprocess.Popen(["sh", "-c", "while :; do %s 3600; sleep 1; done" % AGENT],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1)
        print("1. the machine's agent runs: %s" % agents())
        games = {"godzilla_pro": (None, 0)}
        games.update({"godzilla_pro/" + n: v for n, v in new.items()})
        try:
            RS.sync(Image(games), Machine(), log=lambda t, level="info": print("   app log: " + t[:150]))
        except (OSError, RS.SendError) as e:
            print("RESULT: the Send failed: %s: %s" % (type(e).__name__, e))
            return 1
        same = all(read(G + "/" + n) == d for n, (d, _m) in new.items())
        print("2. every game file is the image's: %s; the scene changed in place: %s; left over: %s"
              % (same, os.stat(G + "/scene.radium").st_ino == inode, sorted(set(os.listdir(G)) - set(new))))
        print("3. the old agent ran on through the Send: %s" % agents())
        for p, _exe in agents():
            os.kill(p, 9)
        time.sleep(2)
        print("4. started again, it is the new one: %s" % agents())
        good = same and [e for _p, e in agents()] == [AGENT]
        print("RESULT: %s" % ("the Send finished" if good else "WRONG"))
        return 0 if good else 1
    finally:
        loop.kill()
        for p, _exe in agents():
            os.kill(p, 9)


def outside():
    """Run main() as the first process of its own namespaces, and check the PC's own files came through untouched."""
    def own():
        st = os.stat("/etc/fstab")
        return read("/etc/fstab"), st.st_ino, st.st_mtime_ns, os.path.exists("/games")
    before = own()
    code = subprocess.run(["unshare", "--pid", "--fork", "--mount-proc", "--mount",
                           sys.executable, os.path.abspath(__file__), "--inside"]).returncode
    print("5. the PC's own system files are untouched: %s" % (own() == before))
    return code if own() == before else 1


if __name__ == "__main__":
    sys.exit(main() if sys.argv[1:] == ["--inside"] and os.getpid() == 1 else outside())
