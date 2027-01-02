"""PAD-2815: the house rules' library goes on a Chicago Gaming card with Remote access, beside the score feed and the remote
buttons, and comes off again: the app's own step (plugins/cgc/remote_access.py) on a small Linux partition made here.

``prove_pad2815_card.py <folder with the game's own init.sh and service.sh>``, in a WSL distribution with debugfs."""
import os
import shlex
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DISTRO = os.environ.get("PAD_PROOF_DISTRO", "PAD-Runtime")
ROOT = "/home/debian/emumm"


class Shell:
    def __init__(self, folder):
        self.folder = folder

    def to_exec_path(self, path):
        path = os.path.abspath(path).replace("\\", "/")
        return "/mnt/%s%s" % (path[0].lower(), path[2:])

    def run(self, cmd, timeout=600):
        script = os.path.join(self.folder, "cmd.sh")
        with open(script, "w", newline="\n", encoding="utf-8") as f:
            f.write(cmd + "\n")
        got = subprocess.run(["wsl", "-d", DISTRO, "-u", "root", "-e", "bash", self.to_exec_path(script)],
                             capture_output=True, timeout=timeout)
        return (got.stdout + got.stderr).decode("utf-8", "replace")


class Pipe:
    def __init__(self, shell):
        self.executor, self._written_inodes = shell, set()

    def _log(self, text, _level="info"):
        print("    log:", text[:110])

    def _card_file(self, image, path, dest, timeout=600):
        self.executor.run("debugfs -R %s %s" % (shlex.quote('dump "%s" "%s"' % (path, self.executor.to_exec_path(dest))),
                                                shlex.quote(image)))


def main(source):
    from pinball_decryptor.core import ssh_cgc as C
    from pinball_decryptor.plugins.cgc import remote_access as RA
    on = {"enabled": True, "public_keys": "ssh-ed25519 AAAA test\n"}
    bad = 0
    with tempfile.TemporaryDirectory(prefix="PAD-2815-card-") as folder:
        shell = Shell(folder)
        pipe, card = Pipe(shell), shell.to_exec_path(os.path.join(folder, "card.ext4"))
        shell.run("set -e\nT=$(mktemp -d)\nmkdir -p $T%s $T/etc $T/usr/local $T/root $T/var/lib $T/lib $T/usr/lib $T/bin $T/sbin\n"
                  "cp %s/init.sh %s/service.sh $T%s/\nchmod 755 $T%s/*.sh\nmkfs.ext4 -q -d $T %s 64M\nrm -r $T"
                  % (ROOT, source, source, ROOT, ROOT, card))
        fs = RA._Fs(pipe, card)
        start, lib = C.start_path(ROOT), C.house_files(ROOT)["house-lib"]
        stock = fs.read(start)
        off = dict(on, enabled=False)
        for what, want in (("remote access alone", dict(config=on, network=None, feed=None)),
                           ("with the feed and the buttons", dict(config=on, network=None, feed="post http://192.0.2.9/x\n", buttons=True)),
                           ("written once more", dict(config=on, network=None, feed="post http://192.0.2.9/x\n", buttons=True)),
                           ("all off", dict(config=off, network=None, feed="", buttons=False))):
            print("==", what)
            RA.apply(pipe, card, want, "mm_remake", {}, ROOT)
            text, there = fs.read(start), fs.read(lib)
            # the line itself, run by a shell on the machine's side, with the libraries in place
            lines = [ln.decode() for ln in text.splitlines() if b"LD_PRELOAD" in ln and b"PAD" in ln]
            say = "\n".join(lines).replace("[ -f ", "[ -n ") + '\necho "$LD_PRELOAD"'
            loaded = shell.run(say).split()
            expect = {"remote access alone": 1, "all off": 0}.get(what, 3)
            good = (len(loaded) == expect and len(set(loaded)) == expect and (lib in loaded) == bool(expect)
                    and (there == RA.house_library() if expect else there is None) and (expect or text == stock))
            bad += not good
            print("    %s | the game starts with: %s" % ("PASS" if good else "FAIL", " ".join(os.path.basename(p) for p in loaded) or "nothing of PAD's"))
        check = shell.run("e2fsck -fn %s; echo code $?" % card).strip().splitlines()
        print("== the partition afterwards:", check[-2][-90:], "|", check[-1])
        bad += check[-1] != "code 0"
        fs.close()
    return bad


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
