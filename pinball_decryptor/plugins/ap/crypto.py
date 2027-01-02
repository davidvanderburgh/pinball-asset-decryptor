"""AES-256-CBC encryption/decryption for American Pinball .pkg files.

American Pinball game-code updates ("*-gamecode_*.pkg") use the same
length-prefixed AES-CBC container as Spooky's P-ROC titles — both descend
from the ``pkgprocess`` helper shipped on their Linux game images:

    [8B origsize LE uint64][16B IV][AES-256-CBC ciphertext]

The plaintext is a ZIP of the game tree.  Decryption truncates the output to
``origsize`` to drop the block padding (pkgprocess never inspects the padding
bytes — it just ``truncate``\\s to the declared size).
"""

import os
import struct

from Crypto.Cipher import AES

from .games import AP_AES_KEY, AES_CHUNK_SIZE


def decrypt_aes_pkg(in_path, out_path, key=AP_AES_KEY, progress_cb=None):
    """Decrypt an American Pinball AES-256-CBC .pkg to a ZIP archive on disk.

    Args:
        in_path: Path to the .pkg file.
        out_path: Path to write the decrypted ZIP.
        key: AES-256 key (32 bytes); defaults to the universal AP key.
        progress_cb: Optional callback(bytes_done, total_bytes).

    Raises:
        ValueError: if the output isn't a valid ZIP (wrong key / corrupt input).
    """
    file_size = os.path.getsize(in_path)
    with open(in_path, "rb") as infile:
        origsize = struct.unpack("<Q", infile.read(8))[0]
        iv = infile.read(16)
        decryptor = AES.new(key, AES.MODE_CBC, iv)

        total = file_size - (8 + 16)
        bytes_done = 0
        with open(out_path, "wb") as outfile:
            while True:
                chunk = infile.read(AES_CHUNK_SIZE)
                if not chunk:
                    break
                outfile.write(decryptor.decrypt(chunk))
                bytes_done += len(chunk)
                if progress_cb:
                    progress_cb(bytes_done, total)
            outfile.truncate(origsize)

    # Validate ZIP magic — the cheapest correctness check that the key fit.
    with open(out_path, "rb") as f:
        magic = f.read(4)
    if magic != b"PK\x03\x04":
        raise ValueError(
            f"Decryption produced invalid ZIP (magic: {magic.hex()}). "
            "Wrong key or corrupt input.")


class AesPkgReader:
    """A read-only, seekable file of the plaintext inside a ``.pkg``,
    decrypted only where it is read (PAD-2127).

    CBC decrypts any block from its own ciphertext and the block before it,
    so ``zipfile`` can open the package's ZIP in place: the central directory
    at the end and the members asked for are all that is decrypted, instead of
    the whole multi-GB archive written out first.  Shared with Spooky's P-ROC
    packages, which use the same container."""

    _WINDOW = 1 << 20          # decrypt a MB at a time: zipfile reads 4 KB

    def __init__(self, path, key=AP_AES_KEY):
        self._f = open(path, "rb")
        try:
            self.size = struct.unpack("<Q", self._f.read(8))[0]
            self._iv = self._f.read(16)
        except Exception:
            self._f.close()
            raise
        self._key = key
        self._pos = 0
        self._win = (0, b"")

    # -- file protocol ------------------------------------------------------
    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self._pos

    def seek(self, off, whence=0):
        if whence == 1:
            off += self._pos
        elif whence == 2:
            off += self.size
        self._pos = max(0, off)
        return self._pos

    def _window(self, pos):
        start = pos - pos % self._WINDOW
        if self._win[0] == start and self._win[1]:
            return self._win
        if start == 0:
            prev = self._iv
        else:
            self._f.seek(24 + start - 16)
            prev = self._f.read(16)
        self._f.seek(24 + start)
        data = self._f.read(self._WINDOW)
        data = data[:len(data) - len(data) % 16]
        plain = AES.new(self._key, AES.MODE_CBC, prev).decrypt(data)
        self._win = (start, plain)
        return self._win

    def read(self, n=-1):
        end = self.size if n is None or n < 0 else min(self.size,
                                                        self._pos + n)
        out = []
        while self._pos < end:
            start, plain = self._window(self._pos)
            if not plain:
                break
            piece = plain[self._pos - start:end - start]
            if not piece:
                break
            out.append(piece)
            self._pos += len(piece)
        return b"".join(out)

    def close(self):
        self._f.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def encrypt_aes_pkg(in_path, out_path, key=AP_AES_KEY, progress_cb=None):
    """Encrypt a ZIP archive into an American Pinball AES-256-CBC .pkg.

    Args:
        in_path: Path to the ZIP file.
        out_path: Path to write the .pkg.
        key: AES-256 key (32 bytes); defaults to the universal AP key.
        progress_cb: Optional callback(bytes_done, total_bytes).
    """
    origsize = os.path.getsize(in_path)
    iv = os.urandom(16)
    encryptor = AES.new(key, AES.MODE_CBC, iv)

    total = origsize
    bytes_done = 0
    with open(out_path, "wb") as outfile:
        # Header: [8B origsize LE][16B IV]
        outfile.write(struct.pack("<Q", origsize))
        outfile.write(iv)

        with open(in_path, "rb") as infile:
            while True:
                chunk = infile.read(AES_CHUNK_SIZE)
                if not chunk:
                    break
                # Only the final chunk can be short (AES_CHUNK_SIZE is a
                # multiple of 16).  pkgprocess space-pads it to the block
                # size; the size header lets the machine truncate it back.
                if len(chunk) % 16 != 0:
                    chunk += b" " * (16 - len(chunk) % 16)
                outfile.write(encryptor.encrypt(chunk))
                bytes_done += len(chunk)
                if progress_cb:
                    progress_cb(bytes_done, total)


class AesPkgWriter:
    """A ``.pkg`` encrypted as its plaintext is written, front to back (PAD-2768).

    It is made as ``<path>.partial`` and takes the name *path* once it is
    whole, so a build that stops leaves nothing behind and the update it is
    made from may be the one it replaces.  As a context manager: an exception
    throws the partial away, a clean exit puts it in place (close every reader
    of *path* before that)."""

    def __init__(self, path, key=AP_AES_KEY, pad=b" "):
        self._pad = pad                                 # a space, as pkgprocess does; Spooky's packages take a zero
        self.path, self.partial = path, path + ".partial"
        if os.path.exists(path):                        # one that cannot be replaced says so now, not at the end
            open(path, "r+b").close()
        iv = os.urandom(16)
        self._aes = AES.new(key, AES.MODE_CBC, iv)
        self._buf, self._held, self._pos = [], 0, 0
        self._f = open(self.partial, "wb")
        self._f.write(struct.pack("<Q", 0) + iv)        # the size is known at the end

    def tell(self):
        return self._pos

    def write(self, data):
        self._buf.append(data)
        self._held += len(data)
        self._pos += len(data)
        if self._held >= AES_CHUNK_SIZE:
            self._flush()
        return len(data)

    def _flush(self, last=False):
        data = b"".join(self._buf)
        whole = len(data) - len(data) % 16
        rest = data[whole:]
        if last and rest:
            data, whole, rest = data + self._pad * (16 - len(rest)), whole + 16, b""
        self._buf, self._held = [rest] if rest else [], len(rest)
        if whole:
            self._f.write(self._aes.encrypt(memoryview(data)[:whole]))

    def commit(self):
        self._flush(last=True)
        self._f.seek(0)
        self._f.write(struct.pack("<Q", self._pos))
        self._f.close()
        os.replace(self.partial, self.path)

    def abort(self):
        self._f.close()
        try:
            os.remove(self.partial)
        except OSError:
            pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *_exc):
        if exc_type is None:
            try:
                self.commit()
                return
            except BaseException:
                self.abort()
                raise
        self.abort()


class CbcReader:
    """A read-only, seekable file over a ``.pkg``'s PLAINTEXT (PAD-2140).

    CBC decrypts any block from itself and the block before it, so a few
    kilobytes anywhere in a multi-gigabyte package read without decrypting
    the rest: ``zipfile.ZipFile(CbcReader(path))`` lists the package and
    reads one member in milliseconds (the Defaults tab reads its two settings
    files this way)."""

    def __init__(self, path, key=AP_AES_KEY):
        self._f = open(path, "rb")
        self._key = key
        head = self._f.read(24)
        if len(head) < 24:
            self._f.close()
            raise ValueError("not an AES package: %s" % path)
        self.size = struct.unpack("<Q", head[:8])[0]
        self._iv = head[8:24]
        self._pos = 0

    def _cipher(self, block, n):
        """*n* ciphertext blocks from block index *block*, and the block
        before them (the IV for block 0)."""
        if block == 0:
            prev = self._iv
            self._f.seek(24)
        else:
            self._f.seek(24 + (block - 1) * 16)
            prev = self._f.read(16)
        return prev, self._f.read(n * 16)

    def read(self, n=-1):
        if self._pos >= self.size:
            return b""
        end = self.size if n is None or n < 0 else min(self.size,
                                                       self._pos + n)
        first, last = self._pos // 16, (end + 15) // 16
        prev, data = self._cipher(first, last - first)
        data = data[:len(data) - len(data) % 16]
        plain = AES.new(self._key, AES.MODE_CBC, prev).decrypt(data)
        skip = self._pos - first * 16
        out = plain[skip:skip + (end - self._pos)]
        self._pos += len(out)
        return out

    def seek(self, off, whence=0):
        if whence == 1:
            off += self._pos
        elif whence == 2:
            off += self.size
        self._pos = max(0, off)
        return self._pos

    def tell(self):
        return self._pos

    def seekable(self):
        return True

    def readable(self):
        return True

    def close(self):
        self._f.close()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()


def looks_like_ap_pkg(path, key=AP_AES_KEY):
    """Return True if *path* is an AES .pkg that decrypts to a ZIP with *key*.

    A key-validated probe: it reads only the header + first ciphertext block,
    so it's cheap enough to run during auto-detect.  Because the AP key won't
    turn another maker's ciphertext into ``PK\\x03\\x04``, this never
    false-claims (e.g.) a Spooky package.
    """
    try:
        with open(path, "rb") as f:
            head = f.read(8 + 16 + 16)
    except OSError:
        return False
    if len(head) < 8 + 16 + 16:
        return False
    # Sanity-check the declared plaintext size against the file size before
    # firing up AES.  Real packages have origsize ≈ filesize - 24, padded up
    # to a 16-byte multiple — cheap to verify, and ~no real .pkg from any
    # maker will pass this and then *also* decrypt to PK\x03\x04 with our key.
    try:
        file_size = os.path.getsize(path)
    except OSError:
        return False
    origsize = struct.unpack("<Q", head[:8])[0]
    expected = 8 + 16 + ((origsize + 15) & ~15)
    if origsize == 0 or expected != file_size:
        return False
    try:
        plain = AES.new(key, AES.MODE_CBC, head[8:24]).decrypt(head[24:40])
    except (ValueError, KeyError):
        return False
    return plain[:4] == b"PK\x03\x04"
