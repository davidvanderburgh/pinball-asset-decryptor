#!/usr/bin/env python3
"""encore.py ROOT - the Encore Pinball 2000 emulator, fetched from its own
release page the first time it is wanted.

Encore (github.com/ThomazPom/Encore-Pinball2000) states no licence, so PAD
carries no copy of it: each PC fetches the one release below, and it is used
only if it is that file to the byte.  Only the emulator program is taken out.

    stdout  progress N, then emulator=<path>
    exit    0 ok, 3 no space, 8 it could not be fetched

P2K_ENCORE_FILE=<the .tar.gz> uses a copy already on this PC (checked too).
"""
import hashlib
import io
import os
import shutil
import sys
import tarfile
import urllib.request

VERSION = "0.20261111.64"
URL = ("https://github.com/ThomazPom/Encore-Pinball2000/releases/download/"
       "v%s/encore-pinball2000-linux-x86_64.tar.gz" % VERSION)
SHA256 = "4524d6e1b4fe8952d17e938cb7963136c633ff85983a65891cab99d8b896c0a6"
MEMBER = "Encore-Pinball2000/qemu-system-i386"
MOST = 64 << 20


class NotFetched(Exception):
    pass


def fetch(tell=lambda pct: None):
    """The release's bytes, checked."""
    have = os.environ.get("P2K_ENCORE_FILE")
    try:
        if have:
            with open(have, "rb") as fh:
                data = fh.read(MOST)
        else:
            with urllib.request.urlopen(URL, timeout=30) as src:
                size = int(src.headers.get("Content-Length") or 0)
                parts, done = [], 0
                while done < MOST:
                    part = src.read(1 << 16)
                    if not part:
                        break
                    parts.append(part)
                    done += len(part)
                    if size:
                        tell(min(done * 100 // size, 100))
                data = b"".join(parts)
    except (OSError, ValueError) as e:
        raise NotFetched("the emulator could not be downloaded (%s)" % e)
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise NotFetched("the downloaded emulator is not the expected file")
    return data


def install(root, tell=lambda pct: None):
    """The emulator program's path, fetched when it is not there yet."""
    folder = os.path.join(root, "encore", VERSION)
    path = os.path.join(folder, "qemu-system-i386")
    if os.path.isfile(path):
        return path
    data = fetch(tell)
    os.makedirs(folder, exist_ok=True)
    new = "%s.%d.tmp" % (path, os.getpid())
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar, \
                open(new, "wb") as out:
            shutil.copyfileobj(tar.extractfile(MEMBER), out)
        os.chmod(new, 0o755)
        os.replace(new, path)
    finally:
        if os.path.exists(new):
            os.remove(new)
    return path


def main(argv):
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        path = install(argv[0], lambda p: print("progress %d" % p, flush=True))
    except NotFetched as e:
        print("encore.py: %s" % e, file=sys.stderr)
        return 8
    except OSError as e:
        print("encore.py: %s" % e, file=sys.stderr)
        return 3
    print("emulator=" + path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
