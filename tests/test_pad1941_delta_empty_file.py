"""PAD-1941 (David: "PAD update takes long when a security key is plugged
in").  The key was not the cause.  v1.721.0 brought the key server's tray
icon and with it pystray, whose ``REQUESTED`` file is EMPTY.  An empty file
had no bytes in the release's pack, so the quick update asked GitHub for the
range ``bytes=N-(N-1)``, GitHub answered 501 "Unsupported client range", and
the update fell back to the whole installer: about 35 s behind the update
window instead of about 6.

Both halves are fixed here: the app makes an empty file without asking for
it, and the release packer stores one as a tiny compressed blob, so apps
without this fix also get the quick update on later releases.
"""

import hashlib
import os
import re
import urllib.error

import pytest

from pinball_decryptor.core import update_delta as ud
from tests.test_pad1519_delta_update import (
    REPO, _Releases, _Resp, _asset, _release, _tree_of, _write, md)

EMPTY = "python/Lib/site-packages/pystray-0.19.5.dist-info/REQUESTED"


class _GitHub(_Releases):
    """The stand-in GitHub, refusing an empty range as the real one does."""

    def __call__(self, req, timeout=None):
        rng = req.get_header("Range")
        if rng:
            a, b = map(int, re.match(r"bytes=(\d+)-(\d+)", rng).groups())
            if b < a:
                self.requests.append(("refused", rng))
                raise urllib.error.HTTPError(req.full_url, 501,
                                             "Unsupported client range",
                                             {}, None)
        return super().__call__(req, timeout)


V1 = {"pinball_decryptor/__init__.py": '__version__ = "1.0.0"\n',
      "pinball_decryptor/app.py": "print('one')\n" * 20}
V2 = dict(V1, **{"pinball_decryptor/__init__.py": '__version__ = "2.0.0"\n',
                 "pinball_decryptor/keyserver/tray.py": "TRAY = 1\n",
                 EMPTY: b""})


def _old_compress(path):
    """make_delta's packing before this fix: an empty file is no bytes."""
    import zlib
    raw = open(path, "rb").read()
    packed = zlib.compress(raw, 9)
    return ((md.DEFLATED, packed) if len(packed) < len(raw)
            else (md.STORED, raw))


def _releases(tmp_path, monkeypatch, old_packer):
    rel = _GitHub(str(tmp_path / "releases"))
    if old_packer:
        monkeypatch.setattr(md, "_compress", _old_compress)
    m1, _ = _release(rel, "1.0.0", _write(tmp_path / "t1", V1))
    m2, _ = _release(rel, "2.0.0", _write(tmp_path / "t2", V2), previous=m1)
    monkeypatch.undo()
    return rel, m2


def _row(manifest, path):
    return next(r for r in manifest["files"] if r[0] == path)


def _build(rel, m2, app, target):
    manifest = ud.fetch_manifest(_asset(m2, "2.0.0"), "2.0.0", rel)
    rel.requests.clear()
    return ud.build_tree(manifest, str(app), str(target), opener=rel,
                         repo=REPO)


def _old_client_fetches(rel, m2, app, target, monkeypatch):
    """build_tree as it was before this fix: every missing file, empty or
    not, goes through a range request."""
    src = open(ud.__file__, encoding="utf-8").read()
    start = src.index("        if not clen:\n            # PAD-1941")
    end = src.index("            continue\n", start) + len(
        "            continue\n")
    old = src[:start] + src[end:]
    ns = {"__name__": "pinball_decryptor.core._pre_pad1941_update_delta",
          "__package__": "pinball_decryptor.core"}
    exec(compile(old, ud.__file__, "exec"), ns)   # noqa: S102
    manifest = ns["fetch_manifest"](_asset(m2, "2.0.0"), "2.0.0", rel)
    rel.requests.clear()
    return ns["build_tree"](manifest, str(app), str(target), opener=rel,
                            repo=REPO)


def test_the_release_that_was_slow_reproduces_the_501(tmp_path, monkeypatch):
    """A release packed the old way, read by the app as it was: the empty
    file's range is refused and the quick update gives up, which is the
    installer's turn (the slow update David watched)."""
    rel, m2 = _releases(tmp_path, monkeypatch, old_packer=True)
    assert _row(md.read_manifest(m2), EMPTY)[5] == 0
    with pytest.raises(Exception, match="could not be downloaded.*501"):
        _old_client_fetches(rel, m2, _write(tmp_path / "PAD", V1),
                            tmp_path / "PAD.next", monkeypatch)
    assert ("refused", rel.requests[-1][1]) == rel.requests[-1]


def test_the_app_makes_an_empty_file_without_asking_for_it(tmp_path,
                                                         monkeypatch):
    """The same old-style release, read by the fixed app: the empty file is
    made on the spot, nothing is refused, and the folder is the release."""
    rel, m2 = _releases(tmp_path, monkeypatch, old_packer=True)
    nxt = tmp_path / "PAD.next"
    took = _build(rel, m2, _write(tmp_path / "PAD", V1), nxt)
    assert (nxt / EMPTY).read_bytes() == b""
    assert EMPTY in took["changed"]
    assert not [r for r in rel.requests if r[0] == "refused"]
    assert md.verify(str(nxt), md.read_manifest(m2)) == []
    assert _tree_of(nxt) == {k: (v if isinstance(v, bytes) else v.encode())
                             for k, v in V2.items()}


def test_new_releases_pack_an_empty_file_as_bytes(tmp_path, monkeypatch):
    """The fixed packer gives the empty file a few compressed bytes, so even
    an app without the fix fetches it with a range GitHub accepts."""
    rel, m2 = _releases(tmp_path, monkeypatch, old_packer=False)
    row = _row(md.read_manifest(m2), EMPTY)
    assert row[5] > 0 and row[6] == md.DEFLATED
    nxt = tmp_path / "PAD.next"
    _old_client_fetches(rel, m2, _write(tmp_path / "PAD", V1), nxt,
                        monkeypatch)
    assert (nxt / EMPTY).read_bytes() == b""
    assert md.verify(str(nxt), md.read_manifest(m2)) == []


def test_a_zero_length_entry_of_an_earlier_release_is_packed_again(
        tmp_path, monkeypatch):
    """v1.721.0's manifest already lists the empty file with no bytes.  The
    next release must not reuse that entry, or apps without the fix would
    keep asking for the empty range."""
    rel = _GitHub(str(tmp_path / "releases"))
    monkeypatch.setattr(md, "_compress", _old_compress)
    m1, _ = _release(rel, "1.0.0", _write(tmp_path / "t1", V2))
    monkeypatch.undo()
    assert _row(md.read_manifest(m1), EMPTY)[5] == 0
    v3 = dict(V2, **{"pinball_decryptor/__init__.py": "V = 3\n"})
    m3, _ = _release(rel, "3.0.0", _write(tmp_path / "t3", v3), previous=m1)
    m = md.read_manifest(m3)
    row = _row(m, EMPTY)
    assert row[5] > 0 and m["packs"][row[3]]["tag"] == "v3.0.0"
    # files with bytes are still reused from the earlier pack
    app = _row(m, "pinball_decryptor/app.py")
    assert m["packs"][app[3]]["tag"] == "v1.0.0"


def test_a_zero_length_entry_for_a_file_with_bytes_is_refused(tmp_path):
    with pytest.raises(ud.DeltaUnavailable, match="no bytes for"):
        ud._write_empty(str(tmp_path), "a/b.py", 5,
                        hashlib.sha256(b"hello").hexdigest())
    with pytest.raises(ud.DeltaUnavailable, match="no bytes for"):
        ud._write_empty(str(tmp_path), "a/b.py", 0, "0" * 64)
    ud._write_empty(str(tmp_path), "a/c.txt", 0, ud._EMPTY_SHA)
    assert os.path.getsize(tmp_path / "a" / "c.txt") == 0
