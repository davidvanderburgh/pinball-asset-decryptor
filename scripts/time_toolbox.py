"""Time how long a Mac waits for the Linux toolbox (PAD-2460), with the app's
own code: a first install, then an update from the version before.

    python scripts/time_toolbox.py

It removes the toolbox images on this machine first.  "update" is skipped when
the registry has no version before this one.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinball_decryptor.webui import multiboot_docker as D  # noqa: E402


def drop_all():
    D._docker(["rm", "-f", D.CONTAINER])
    names = (D._docker(["images", "--format", "{{.Repository}}:{{.Tag}}"]).stdout or "").split()
    for n in names:
        if "pad-multiboot:" in n or D.REMOTE_NAME + ":" in n:
            D._docker(["rmi", "-f", n], timeout=120)


def timed(what):
    log = []

    def say(line):
        log.append(line)
        print("  " + line, flush=True)
    t = time.monotonic()
    D.ensure_image(say)
    secs = time.monotonic() - t
    built = any("building" in line for line in log)
    print("%s: %.0f s%s" % (what, secs, " (BUILT HERE, not downloaded)" if built else ""), flush=True)
    return not built


def main():
    drop_all()
    ok = timed("fresh install")
    drop_all()
    before = D.remote_image().rsplit(":", 1)[0] + ":previous-" + D.ARCH
    r = D._docker(["pull", "--platform", D.PLATFORM, before], timeout=1800)
    if r.returncode:
        print("update: skipped, no version before this one is published")
    else:
        # what the app before this one would have left behind
        D._docker(["tag", before, "pad-multiboot:0"])
        D._docker(["rmi", before])
        ok = timed("update") and ok
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
