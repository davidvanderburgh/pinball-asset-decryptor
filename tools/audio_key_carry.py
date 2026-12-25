"""Print the carry entries that let an edit to the Stern audio encoder's code keep
every project's kept sound encodes (PAD-2063).

The audio caches are keyed on the encoder's own code (engine._audio_encoder_fingerprint
for the per-sound caches, engine._audio_chain_fingerprint for the sound banks). An edit
to that code moves the keys, and after the update every project encodes all its
sounds again: 47 minutes for a Godzilla project with music-mode banks. When the edit
leaves every encode it was kept under as it was (a new kind of sound, a key
fix, a refactor), add the entries this prints to engine._ENCODER_KEY_CARRIED and
engine._CHAIN_KEY_CARRIED, and the new code finds the released code's entries.

    python tools/audio_key_carry.py v1.781.8            # the working tree to v1.781.8
    python tools/audio_key_carry.py v1.781.6 --new v1.781.8

Run it on every Python the app ships on (the code digests cover bytecode): the
Windows app's own Python 3.12 is the one that counts most.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_PARTS = r'''
import hashlib, json, os, sys, types
sys.path.insert(0, sys.argv[1])
from pinball_decryptor.plugins.stern import engine as E, bank_build
from pinball_decryptor.core.code_digest import reached_code_digests
here = os.path.dirname(os.path.abspath(E.__file__))
enc = {}
for rel in E._AUDIO_ENCODER_MODULES:
    with open(os.path.join(here, *rel.split("/")), "rb") as f:
        enc[rel] = hashlib.sha1(E._source_code_digest(f.read())).hexdigest()
mine = E._code_closure_digest(E, E._AUDIO_ENCODER_ROOTS,
                              skip=getattr(E, "_AUDIO_CACHE_PLUMBING", ()))
tail = E._audio_chain_code_part(E, bank_build, here, reached_code_digests, types)
files, pos = {}, 0
for rel in [r for r in E._AUDIO_ENCODER_MODULES if r.startswith("spike2/")]:
    pos += len(rel) + 1
    files[rel] = tail[pos:pos + 20].hex()
    pos += 20
print(json.dumps({"enc": enc, "mine": mine, "files": files,
                  "bank": tail[pos:pos + 32].decode(), "me": tail[pos + 32:].decode(),
                  "modules": list(E._AUDIO_ENCODER_MODULES)}))
'''


def parts(src):
    """The code parts of both audio keys for the package tree under *src*."""
    out = subprocess.run([sys.executable, "-c", _PARTS, src], capture_output=True,
                         text=True, check=True, cwd=src)
    return json.loads(out.stdout.strip().splitlines()[-1])


def tree(ref, work):
    """A directory holding ``pinball_decryptor`` as of git *ref* (None: the working tree)."""
    if ref is None:
        return ROOT
    dest = os.path.join(work, ref.replace("/", "_"))
    os.makedirs(dest)
    arc = subprocess.run(["git", "archive", ref, "pinball_decryptor"], cwd=ROOT,
                         capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", dest], input=arc, check=True)
    return dest


def enc_code(p):
    return (b"".join(r.encode() + b"\0" + bytes.fromhex(p["enc"][r]) for r in p["modules"])
            + p["mine"].encode())


def chain_code(p):
    return (b"".join(r.encode() + b"\1" + bytes.fromhex(d) for r, d in p["files"].items())
            + p["bank"].encode() + p["me"].encode())


def entries(new, old):
    """``(encoder entry, chain entry)``: the key of *new*'s code and the parts of
    *old*'s that differ, or None for a key the edit left alone."""
    enc = chain = None
    if enc_code(new) != enc_code(old):
        val = {}
        files = {r: d for r, d in old["enc"].items() if new["enc"].get(r) != d}
        files.update({r: None for r in new["enc"] if r not in old["enc"]})   # a new module
        if files:
            val["files"] = files
        if new["mine"] != old["mine"]:
            val["mine"] = old["mine"]
        enc = (hashlib.sha1(enc_code(new)).hexdigest(), val)
    if chain_code(new) != chain_code(old):
        val = {}
        files = {r: d for r, d in old["files"].items() if new["files"].get(r) != d}
        files.update({r: None for r in new["files"] if r not in old["files"]})   # a new module
        if files:
            val["files"] = files
        for k in ("bank", "me"):
            if new[k] != old[k]:
                val[k] = old[k]
        chain = (hashlib.sha1(chain_code(new)).hexdigest(), val)
    return enc, chain


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("old", help="the released git ref whose kept encodes the new code takes")
    ap.add_argument("--new", help="the git ref of the new code (default: the working tree)")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="audio_key_carry_") as work:
        new, old = parts(tree(a.new, work)), parts(tree(a.old, work))
    enc, chain = entries(new, old)
    py = "%d.%d" % sys.version_info[:2]
    if enc is None and chain is None:
        print("Python %s: the edit leaves both audio keys as they were; nothing to carry." % py)
        return
    if enc:
        print("# _ENCODER_KEY_CARRIED, %s to %s on Python %s" % (a.new or "this tree", a.old, py))
        print("    %r:\n        %r," % enc)
    if chain:
        print("# _CHAIN_KEY_CARRIED, %s to %s on Python %s" % (a.new or "this tree", a.old, py))
        print("    %r:\n        %r," % chain)


if __name__ == "__main__":
    main()
