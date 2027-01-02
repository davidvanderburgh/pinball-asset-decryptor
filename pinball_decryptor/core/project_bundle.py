"""The project a card was built from, carried on the card itself.

Simon (2026-12-04): "I don't really understand how on earth we can lose settings etc.. when the entire build was
created by PAD itself. Can we fix this?" - a card holds what PAD BUILT (pictures fitted and profiled, a patched game
program, compiled settings files), not the project it was built from, so extracting it gives back the pictures and
sounds but not the choices behind them. A Write that carries its project puts the project on the card as well, and
an Extract of that card can restore it as the author had it.

This module makes the bundle (:func:`assemble`) and reads it back (:func:`restore_files`); putting it on a card and
taking it off is the manufacturer's (plugins/stern/project_on_card.py for Stern Spike 2).

A bundle is a folder of PIECES, each named by the SHA-256 of its bytes (the same file is one piece however often it
is used, and a network Send only uploads the pieces the machine does not have), and a ``manifest.json`` listing them:

- ``files``: every file of the project folder that is not simply the extraction - its settings (``.staged_changes
  .json``), its edits, its mode folders, its music mode / random clip / attract / shared picture files, the extracted
  files it changed in place - each as ``{rel, piece, size}``. The extracted files it only REPLACED from a picked file
  are not carried: the restored project stages them again from the picked file, which travels as an outside file.
- ``outside``: every file the settings name somewhere else on the author's computer, carried under a neutral name;
  the settings name it as ``@outside/<name>`` and a restore points them at its copy.
- ``undo``: added after the Write (the manufacturer's): the original bytes of what the Write changed on the card.

Privacy (Simon: "It is important that the authors file locations, name, personal info is NOT included"):

- no file location: a path into the project becomes ``@project/<rel>``, one outside it ``@outside/<name>``, one
  that is no longer there ``@missing``; outside files get neutral names;
- left out: the history log, logs, backups, team files, the SSH keys (``extras``), online co-op and score-feed
  connection details, the computer's name in the lineage, the extraction's own record of where the card was;
- every picture, video and sound goes in without hidden data (core/hidden_data);
- :func:`privacy_problems` searches the finished bundle for the user's home folder, user name (in a path), computer
  name and e-mail address, and :func:`assemble` refuses to finish when it finds one.
"""
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

FORMAT = 1
MANIFEST = "manifest.json"
#: Where on the card's games partition a Stern Spike 2 bundle goes (outside the game's own folder, which the game
#: checks; the game never looks here)
CARD_DIR = ".pad_project"

# the project folder's own files and folders that never travel
SKIP_DIRS = frozenset({"build", "logs", "Backups", ".orig", ".write_cache", ".hydrate", ".uncorrected", "card_files",
                       ".pad_game", "Team files", ".git", ".hg", ".svn", "__pycache__", ".from_card",
                       ".timemachine"})
SKIP_FILES = frozenset({".history.log", ".hashcache.json", ".probecache.json", ".zipcrc.json", ".team_sync.json", "fl_decrypted.dat",
                        ".pinproj", ".extract_source.json", ".checksums.md5", ".extract_dirs", ".modpack.json",
                        "hidden_data_checked.json", "desktop.ini", "Thumbs.db", ".DS_Store",
                        # source control's own files (core.project_vcs, PAD-2108)
                        ".gitignore", ".gitattributes", ".hgignore", ".p4ignore"})
SKIP_EXTS = frozenset({".img", ".raw", ".part", ".tmp", ".stage"})
# sidecar keys that never travel: the SSH keys and remote-access settings
SIDECAR_DROP = frozenset({"extras", "mode_boards", "room_lights"})
# connection details inside a sidecar record: dropped, the rest of the record kept
CONNECTION_KEYS = frozenset({"url", "key", "token", "machine", "secret", "password", "campaign", "team", "host",
                             "address", "user", "email", "server", "join_key", "code", "relay"})
CONNECTION_RECORDS = frozenset({"online_coop", "score_feed", "duel"})
# sounds stored losslessly compressed (the same sound, about half the size)
FLAC_EXTS = frozenset({".wav", ".aif", ".aiff"})
#: files named outside the project that travel: pictures, clips and sounds (core/hidden_data), and these
OUTSIDE_EXTS = frozenset({".ttf", ".otf", ".fnt", ".json", ".txt", ".tsv", ".csv", ".c", ".h", ".lua", ".srt", ".ass"})
#: card images: never carried (a setting naming one is ``@card``: the card being restored)
CARD_EXTS = frozenset({".raw", ".img", ".iso", ".bin", ".sdcard", ".dd", ".vhd", ".vhdx"})
TEXT_EXTS = frozenset({".json", ".tsv", ".txt", ".cfg", ".csv", ".ini", ".xml", ".yaml", ".yml", ".md"})

_FLAGS = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
# an absolute path in text: C:\..., C:/..., \\server\..., /home/..., /Users/... (to the next quote, tab or line end)
# PAD-1905 review: never from inside a word or a URL - a game's "response:\n" (escaped line end) read as drive e:
_ABS_PATH = re.compile(r'(?<![\w/\\.:])(?:[A-Za-z]:[\\/]|\\\\[^\\/"\t\r\n]+[\\/]|/(?:home|Users|mnt|media|Volumes)/)'
                       r'(?:\\\\|\\"|[^"\t\r\n<>|])*')


class BundleError(Exception):
    """The bundle could not be made; the message says why, in plain words."""


# ---------------------------------------------------------------- making it

def assemble(project, out_dir, replaced=(), log=None, keep=None):
    """Make the bundle of *project* in *out_dir* (made empty first). *replaced*: the project rels a Write stages from
    a picked file (not carried: the picked file is). *keep* (core/kept_bundle.Kept, *out_dir* its folder): the bundle
    of the last build is there, and only what changed since is packed. Returns the manifest (also written as
    ``out_dir/manifest.json``). Raises :class:`BundleError` when personal details would go into it."""
    log = log or (lambda *a, **k: None)
    project = os.path.abspath(project)
    if keep is None:
        if os.path.isdir(out_dir):
            shutil.rmtree(out_dir)
        os.makedirs(out_dir)
    pieces = _Pieces(out_dir, keep)
    todo = _Todo()
    _walk(project, todo, replaced)
    again = pieces.prepare(todo.files)
    files, outside = _walk(project, pieces, replaced)
    from .. import __version__
    manifest = {"format": FORMAT, "app": __version__, "made": time.strftime("%Y-%m-%d"),
                "files": files, "outside": outside.entries, "undo": None}
    _write_json(os.path.join(out_dir, MANIFEST), manifest)
    if keep is None:
        why = privacy_problems(out_dir)
    else:
        keep.sweep({e["piece"] for e in files + outside.entries} | {MANIFEST})
        words = personal_words()
        why = privacy_problems(out_dir, words, keep.clean(words))
        keep.save()
    if why:
        raise BundleError("The project was not put on the card: %s" % why)
    log("Project for the card: %d file(s) of the project and %d picked file(s), %s."
        % (len(files), len(outside.entries), _size_words(pieces.total)), "info")
    if keep is not None and keep.had:
        log(("1 of them changed since the last build and was packed again." if again == 1 else
             "%d of them changed since the last build and were packed again." % again) if again else
            "None of them changed since the last build, so none was packed again.", "info")
    return manifest


def assemble_kept(project, work, replaced=(), log=None):
    """:func:`assemble` in the project's kept bundle (core/kept_bundle), or in the folder *work* when none can be
    kept. Returns ``(manifest, bundle folder, keep)``; close *keep* (None for *work*) once the bundle is used."""
    from . import kept_bundle
    keep = kept_bundle.open_for(project)
    if keep is not None:
        try:
            todo = _Todo()
            _walk(os.path.abspath(project), todo, replaced)
            need = sum(os.path.getsize(p) for p, media in todo.files if keep.get(p, media) is None)
            if keep.room_for(need):
                return assemble(project, keep.dir, replaced=replaced, log=log, keep=keep), keep.dir, keep
            keep.drop()                                 # the room it takes is what the drive is short of
        except BundleError:
            keep.close()
            raise
        except OSError:                                 # the folder cannot be written or read: made anew elsewhere
            keep.drop()
        except BaseException:
            keep.close()
            raise
    return assemble(project, work, replaced=replaced, log=log), work, None


def size_floor(project, replaced=()):
    """PAD-1939: the least room :func:`assemble`'s bundle of *project* can take, worked out without copying, hashing
    or converting a file: a sound stored as FLAC counts nothing, any other picture, clip or sound 1 MB less than its
    size (the hidden data a clean copy leaves out), and files of the same size once (they may be one piece).
    Bundling a Godzilla project of 19 GB to find it did not fit a card with 1 GB free took 8 minutes of a build."""
    pieces = _Measure()
    _walk(os.path.abspath(project), pieces, replaced)
    return pieces.total


def _walk(project, pieces, replaced):
    """The project's files and the picked files its settings name, into *pieces*: ``(entries, outside)``."""
    from . import checksums, hidden_data
    replaced = {r.replace("\\", "/") for r in replaced}
    try:
        baseline = checksums.read_checksums(project) or {}
    except Exception:                                   # noqa: BLE001 - no baseline: every file is the project's
        baseline = {}
    try:
        # PAD-1905 review: the exact check, not quick=True's whole-second mtime shortcut, which takes a file edited
        # in the same second as the extract for untouched and would leave that edit off the card. The Write has just
        # hashed the project, so the hash cache answers for nearly every file.
        changed = set(checksums.all_changed(project, baseline=baseline)) if baseline else set()
    except Exception:                                   # noqa: BLE001
        changed = set()
    outside = _Outside(project, pieces)
    files = []
    for rel, path in _project_files(project):
        if rel in baseline and rel not in changed:
            continue                                    # the extraction itself: the restore extracts it again
        if rel in replaced:
            continue                                    # staged again from the picked file
        ext = os.path.splitext(rel)[1].lower()
        if rel == ".staged_changes.json":
            data = _sidecar_bytes(path, project, outside)
            entry = pieces.add_bytes(data, rel)
        elif rel == ".pad-lineage.json":
            entry = pieces.add_bytes(_lineage_bytes(path), rel)
        elif ext in TEXT_EXTS:
            entry = pieces.add_bytes(_text_bytes(path, project, outside), rel)
        elif hidden_data.kind_of(path):
            entry = pieces.add_media(path, rel)
        else:
            entry = pieces.add_file(path, rel)
        files.append(entry)
    return files, outside


def _project_files(project):
    for root, dirs, names in os.walk(project):
        rel_root = os.path.relpath(root, project).replace("\\", "/")
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS
                         and not (rel_root == "." and _is_nested_project(os.path.join(root, d))))
        for n in sorted(names):
            if n in SKIP_FILES or os.path.splitext(n)[1].lower() in SKIP_EXTS or n.endswith(".bak"):
                continue
            rel = n if rel_root == "." else rel_root + "/" + n
            yield rel, os.path.join(root, n)


def _is_nested_project(path):
    """A whole other extraction kept inside the project folder (it has its own baseline): never carried."""
    return os.path.isfile(os.path.join(path, ".checksums.md5"))


class _Pieces:
    """The bundle's pieces: each stored once, named by the SHA-256 of its bytes. With *keep* (core/kept_bundle.Kept,
    whose folder *out_dir* is) what the last build packed is used again."""

    def __init__(self, out_dir, keep=None):
        self.dir = out_dir
        self.total = 0
        self.keep = keep
        self._have = set()
        self._made = {}                                 # (path, media): entry, from prepare
        self._lock = threading.Lock()
        self._parts = 0

    def prepare(self, files):
        """Pack *files* (``[(path, media)]``) now, several at once, for the :meth:`add_file` / :meth:`add_media` that
        ask for them after. Returns how many were not kept from the last build."""
        from concurrent.futures import ThreadPoolExecutor
        todo = []
        for path, media in files:
            entry = self.keep.get(path, media) if self.keep else None
            if entry is None:
                todo.append((path, media))
            else:
                self._made[(path, media)] = entry
                self.again(entry["piece"], os.path.getsize(os.path.join(self.dir, entry["piece"])))
        if todo:
            pool = ThreadPoolExecutor(max_workers=max(1, min(8, (os.cpu_count() or 2) // 2)))
            try:
                for key, entry in zip(todo, pool.map(lambda f: self._pack(*f), todo)):
                    self._made[key] = entry
            finally:
                pool.shutdown(cancel_futures=True)
        return len(todo)

    def _claim(self, piece, size):
        """True for the first to bring *piece*."""
        with self._lock:
            if piece in self._have:
                return False
            self._have.add(piece)
            self.total += size
            return True

    def _part(self):
        with self._lock:
            self._parts += 1
            return os.path.join(self.dir, "%d.part" % self._parts)

    def _bring(self, part, piece, size):
        if self._claim(piece, size):
            self._land(part, piece)
        else:
            os.remove(part)

    def _land(self, part, piece):
        """The finished *part* becomes *piece*: never a half-written file under a piece's name."""
        os.replace(part, os.path.join(self.dir, piece))
        if self.keep:
            self.keep.stored(piece)

    def _store(self, data, name_ext=""):
        h = hashlib.sha256(data).hexdigest()
        if self._claim(h, len(data)) and not (self.keep and self.keep.has(h)):
            part = self._part()
            with open(part, "wb") as f:
                f.write(data)
            self._land(part, h)
        return h

    def _store_file(self, path):
        h = _sha256(path)
        if h in self._have:
            return h
        part = self._part()
        h, size = _copy_hashed(path, part)              # named by what was copied: the file may just have changed
        self._bring(part, h, size)
        return h

    def again(self, piece, size):
        """The kept *piece* is part of this bundle too."""
        self._claim(piece, size)

    def add_bytes(self, data, rel):
        return {"rel": rel, "piece": self._store(data), "size": len(data)}

    def add_chunks(self, chunks):
        """The bytes *chunks* come to, as one piece: ``(piece, size)``."""
        part = self._part()
        h, size = _write_hashed(chunks, part)
        self._bring(part, h, size)
        return h, size

    def add_file(self, path, rel):
        return self._entry(path, False, rel)

    def add_media(self, path, rel):
        """A picture, clip or sound, without its hidden data; a WAV / AIFF stored as FLAC (the same sound)."""
        return self._entry(path, True, rel)

    def _entry(self, path, media, rel):
        return dict(self._made.get((path, media)) or self._pack(path, media), rel=rel)

    def _pack(self, path, media):
        """Make *path*'s piece; returns its entry without the ``rel``."""
        from . import kept_bundle
        before = kept_bundle.stamp(path) if self.keep else None
        entry, sure = self._pack_media(path) if media else (
            {"piece": self._store_file(path), "size": os.path.getsize(path)}, True)
        if self.keep and sure:
            self.keep.put(path, media, before, entry)
        return entry

    def _pack_media(self, path):
        """``(entry, whether it is as it should be)``: one that could not be cleaned or made into FLAC goes as it is,
        and is tried again at the next build."""
        from . import hidden_data
        from . import pad_temp
        tmpd = pad_temp.mkdtemp(prefix="pad_bundle_")
        try:
            clean = os.path.join(tmpd, "f" + os.path.splitext(path)[1].lower())
            r = hidden_data.clean_copy(path, clean)
            sure = r.sure and not r.problem
            src = clean if os.path.isfile(clean) and not r.problem else path
            entry = {"size": os.path.getsize(src)}
            if os.path.splitext(path)[1].lower() in FLAC_EXTS:
                flac = os.path.join(tmpd, "f.flac")
                pcm = _pcm_codec(src)
                if pcm and _to_flac(src, flac):
                    entry["piece"] = self._store_file(flac)
                    entry["flac"] = pcm
                    entry["sha256"] = _sha256(src)
                    return entry, sure
                sure = False
            entry["piece"] = self._store_file(src)
            return entry, sure
        finally:
            shutil.rmtree(tmpd, ignore_errors=True)


#: What a clean copy of a picture, clip or sound may leave out at most, for :func:`size_floor`.
MEDIA_SLACK = 1 << 20


class _Measure:
    """:class:`_Pieces` for :func:`size_floor`: nothing stored, the least room each piece takes summed."""

    def __init__(self):
        self.total = 0
        self._sizes = set()

    def _count(self, n):
        if n > 0 and n not in self._sizes:
            self._sizes.add(n)
            self.total += n

    def _entry(self, path, rel, n):
        return {"rel": rel, "size": n,
                "piece": hashlib.sha256(os.path.normcase(os.path.abspath(path)).encode("utf-8")).hexdigest()}

    def add_bytes(self, data, rel):
        self._count(len(data))
        return {"rel": rel, "piece": "", "size": len(data)}

    def add_file(self, path, rel):
        n = os.path.getsize(path)
        self._count(n)
        return self._entry(path, rel, n)

    def add_media(self, path, rel):
        n = os.path.getsize(path)
        self._count(0 if os.path.splitext(path)[1].lower() in FLAC_EXTS else n - MEDIA_SLACK)
        return self._entry(path, rel, n)


class _Todo(_Measure):
    """:class:`_Pieces` that only notes the files the bundle packs, each once: ``[(path, media)]``."""

    def __init__(self):
        super().__init__()
        self._noted = {}

    @property
    def files(self):
        return list(self._noted)

    def add_file(self, path, rel):
        self._noted[(path, False)] = True
        return super().add_file(path, rel)

    def add_media(self, path, rel):
        self._noted[(path, True)] = True
        return super().add_media(path, rel)


class _Outside:
    """Files the settings name outside the project: carried under neutral names, the settings pointed at them."""

    def __init__(self, project, pieces):
        self.project = os.path.normcase(project)
        self.root = project
        self.pieces = pieces
        self.entries = []
        self._by_path = {}

    def token(self, path):
        """What a path in a setting becomes: ``@project/<rel>``, ``@outside/<name>`` or ``@missing``."""
        p = os.path.abspath(path.replace("/", os.sep) if os.sep == "\\" else path)
        n = os.path.normcase(p)
        if n == self.project or n.startswith(self.project + os.sep):
            rel = os.path.relpath(p, self.root).replace("\\", "/")
            return "@project/" + rel
        ext = os.path.splitext(p)[1].lower()
        if ext in CARD_EXTS:
            return "@card"                              # a card image: the restore has its own card in hand
        if not os.path.isfile(p) or not (_is_media(p) or ext in OUTSIDE_EXTS):
            return "@missing"
        if n in self._by_path:
            return self._by_path[n]
        ext = os.path.splitext(p)[1].lower()
        entry = self.pieces.add_media(p, "") if _is_media(p) else self.pieces.add_file(p, "")
        name = "file-%s%s" % (entry["piece"][:12], ".wav" if entry.get("flac") else ext)
        out = {"name": name, "piece": entry["piece"], "size": entry["size"]}
        if entry.get("flac"):
            out["flac"] = entry["flac"]
            out["sha256"] = entry.get("sha256")
        if all(e["name"] != name for e in self.entries):
            self.entries.append(out)
        tok = "@outside/" + name
        self._by_path[n] = tok
        return tok


def _is_media(path):
    from . import hidden_data
    return bool(hidden_data.kind_of(path))


def _rewrite(obj, outside):
    """*obj* (parsed JSON) with every absolute path in a string swapped for its token."""
    if isinstance(obj, dict):
        return {k: _rewrite(v, outside) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_rewrite(v, outside) for v in obj]
    if isinstance(obj, str):
        # A SETTING THAT IS A PATH, wherever it points: the pattern below only knows the usual homes, and a Linux or
        # macOS pick from /tmp, /opt, /srv, /data... was left as it was (and not carried) - found by PR #66's CI
        s = obj.strip()
        if s and s == obj and _whole_path(s, outside):
            return outside.token(s)
        return _rewrite_text(obj, outside)
    return obj


def _whole_path(s, outside):
    """Whether the string *s* is itself an absolute path to the project or to a file that exists."""
    if not os.path.isabs(s) or "\n" in s or "\t" in s:
        return False
    n = os.path.normcase(os.path.abspath(s))
    return n == outside.project or n.startswith(outside.project + os.sep) or os.path.isfile(s)


def _rewrite_text(text, outside):
    def swap(m):
        return outside.token(m.group(0).rstrip())
    return _ABS_PATH.sub(swap, text)


def _sidecar_bytes(path, project, outside):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict):
        data = {k: v for k, v in data.items() if k not in SIDECAR_DROP}
        for k in CONNECTION_RECORDS:
            rec = data.get(k)
            if isinstance(rec, dict):
                data[k] = {kk: vv for kk, vv in rec.items() if kk not in CONNECTION_KEYS}
    return json.dumps(_rewrite(data, outside), indent=1, sort_keys=True, ensure_ascii=False).encode("utf-8")


def _lineage_bytes(path):
    """The project's history without the computers it was built on, or where its cards were."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)

    def strip(o):
        if isinstance(o, dict):
            return {k: strip(v) for k, v in o.items() if k not in ("host", "path", "input_path", "output", "assets")}
        if isinstance(o, list):
            return [strip(v) for v in o]
        return o
    return json.dumps(strip(data), indent=1, sort_keys=True, ensure_ascii=False).encode("utf-8")


def _text_bytes(path, project, outside):
    with open(path, "rb") as f:
        raw = f.read()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw
    if path.lower().endswith(".json"):
        try:
            data = json.loads(text)
        except ValueError:
            return _rewrite_text(text, outside).encode("utf-8")
        return json.dumps(_rewrite(data, outside), indent=1, ensure_ascii=False).encode("utf-8")
    return _rewrite_text(text, outside).encode("utf-8")


def _to_flac(src, dst):
    from . import audio
    ff = audio.find_ffmpeg()
    if not ff:
        return False
    try:
        r = subprocess.run([ff, "-v", "error", "-y", "-i", src, "-map", "0:a:0", "-c:a", "flac",
                            "-compression_level", "8", "-map_metadata", "-1", "-fflags", "+bitexact", dst],
                           capture_output=True, timeout=1800, creationflags=_FLAGS)
    except Exception:                                   # noqa: BLE001
        return False
    return r.returncode == 0 and os.path.isfile(dst) and os.path.getsize(dst) > 0


def _pcm_codec(path):
    """The sample format (ffmpeg's codec name, e.g. ``pcm_s24le``) of WAV / AIFF *path*, or "" (not plain PCM: kept
    as it is)."""
    from . import audio
    probe = audio.find_ffprobe()
    if not probe:
        return ""
    try:
        r = subprocess.run([probe, "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_name",
                            "-of", "default=nw=1:nk=1", path], capture_output=True, text=True, timeout=60,
                           creationflags=_FLAGS)
    except Exception:                                   # noqa: BLE001
        return ""
    c = r.stdout.strip()
    return c if re.match(r"^pcm_[suf]\d+(le|be)?$", c) else ""


def _from_flac(src, dst, pcm):
    """FLAC piece *src* back to a WAV / AIFF at *dst* in its original sample format *pcm* (e.g. ``pcm_s24le``)."""
    from . import audio
    ff = audio.find_ffmpeg()
    if not ff:
        raise BundleError("ffmpeg is needed to restore the project's sounds")
    r = subprocess.run([ff, "-v", "error", "-y", "-i", src, "-c:a", pcm, "-map_metadata", "-1", "-fflags",
                        "+bitexact", dst],
                       capture_output=True, timeout=1800, creationflags=_FLAGS)
    if r.returncode != 0 or not os.path.isfile(dst):
        raise BundleError("a sound of the project could not be restored")


# ---------------------------------------------------------------- privacy

def personal_words():
    """What must never appear in a bundle: ``[(what, text)]`` - the home folder, the user name as part of a path,
    the computer's name and the e-mail addresses git knows (each searched for in any case, as UTF-8 and UTF-16)."""
    out = []
    home = os.path.expanduser("~")
    user = os.environ.get("USERNAME") or os.environ.get("USER") or os.path.basename(home)
    if home and len(home) > 3:
        out += [("your home folder", home.replace("/", "\\")), ("your home folder", home.replace("\\", "/"))]
    if user and len(user) >= 2:
        for lead in ("Users", "home", "Documents and Settings"):
            out += [("your user name", "%s\\%s" % (lead, user)), ("your user name", "%s/%s" % (lead, user))]
    host = os.environ.get("COMPUTERNAME") or socket.gethostname()
    if host and len(host) >= 4 and host.lower() != "localhost":
        out.append(("this computer's name", host))
    for mail in _known_emails():
        out.append(("your e-mail address", mail))
    seen, uniq = set(), []
    for w, t in out:
        if t.lower() not in seen:
            seen.add(t.lower())
            uniq.append((w, t))
    return uniq


def _known_emails():
    out = []
    try:
        r = subprocess.run(["git", "config", "--global", "user.email"], capture_output=True, text=True, timeout=10,
                           creationflags=_FLAGS)
        if r.returncode == 0 and "@" in r.stdout:
            out.append(r.stdout.strip())
    except Exception:                                   # noqa: BLE001
        pass
    return out


def privacy_problems(bundle_dir, words=None, clean=None):
    """"" when no piece of the bundle in *bundle_dir* carries a personal detail, else what was found and where.
    *clean*: a set of the pieces already searched for these *words* and found clean, passed over; those found clean
    now are added. The manifest is searched every time."""
    words = personal_words() if words is None else words
    if not words:
        return ""
    needles = []
    for what, text in words:
        low = text.lower()
        needles.append((what, low.encode("utf-8"), low.encode("utf-16-le")))
    names = {}
    try:
        with open(os.path.join(bundle_dir, MANIFEST), encoding="utf-8") as f:
            man = json.load(f)
        for e in man.get("files") or []:
            names[e["piece"]] = e.get("rel") or "a file"
        for e in man.get("outside") or []:
            names[e["piece"]] = "a picked file"
    except (OSError, ValueError, KeyError):
        pass
    for n in sorted(os.listdir(bundle_dir)):
        path = os.path.join(bundle_dir, n)
        if (clean is not None and n in clean) or not os.path.isfile(path):
            continue
        with open(path, "rb") as f:
            data = f.read().lower()
        for what, b8, b16 in needles:
            if b8 in data or b16 in data:
                where = "the bundle's list" if n == MANIFEST else names.get(n, n)
                return "%s was found in %s." % (what[0].upper() + what[1:], where)
        if clean is not None and n != MANIFEST:
            clean.add(n)
    return ""


# ---------------------------------------------------------------- the settings only ("standard")
#
# Simon (2026-12-05): "Standard - able to extract the card and reform but not project kind of stuff - however this
# would include the ability to change themes properly. Ability to add modes, edit them and so on." and "I do NOT want
# to give end users access to unedited files, graphic assets, videos and audio that are stored on the modder's
# system." The card's own files ARE the project an Extract of it gives (its pictures, videos, sounds, text and scenes
# as built), so the settings bundle carries only what the card cannot tell back: the settings of the features PAD
# builds (SETTINGS_CARRY), trimmed (SETTINGS_TRIM), and the project's own definition folders (SETTINGS_DIRS). Settings
# whose effect is already in the card's files (picks, colour profiles, sizes, trims, scene and text edits) never go:
# put back, they would be applied a second time.

#: the sidecar keys a settings bundle carries: each feature PAD builds into the card that an Extract cannot read back.
#: The card's runtime settings (/usr/local/padmode) are rebuilt as a whole at every Write that has one of them, so
#: they go together or a feature the next Write does not know is wiped. Left out on purpose: music modes, random
#: clips and the jukebox (an Extract reads them back off the card, media_share.readback), the modes (they come back
#: from the card's own pad_modes.zip, plugins/stern/mode_from_card), Wi-Fi QR (it holds the Wi-Fi's details), and
#: everything already in the card's files or game program: picks, colour profiles, sizes, trims, scene and text
#: edits, the screen profile, coin door, final wizard, topper.
SETTINGS_CARRY = frozenset({
    "service_menu", "coop_play", "handicap", "difficulty", "colour_blind", "lamp_colours", "spoken_scores", "captions", "caption_look", "prolonged_comp", "game_history", "quiet_hours",
    "boot_show", "boot_timer", "boot_flip", "editions", "audio_profiles", "picture_settings", "attract_items",
    "online_coop", "score_feed", "speaker", "duel", "idle_pause", "saved_ask", "mode_records", "scene_variants", "cab_shows", "stock_modes",
    "settings", "high_scores", "setting_ranges", "menu_expose_through", "score_colors", "score_colors_written",
    # Simon (2026-12-21, the save audit: "Standard missing settings"): the features added since 5 Dec
    "mode_select", "practice_save", "practice_idle", "battle", "battle_idle", "insider", "own_clips",
    # Simon (2026-12-14/20): the start menu - its timing, the layout PAD draws and the Flipper Techniques lengths
    # (the chosen clip itself stays on the author's PC: without it a rewrite plays the stand-in drawing)
    "start_menu", "practice_menu", "flipper_techniques"})
#: Simon (2026-12-21): records a settings bundle carries in part - the entries :data:`SETTINGS_PART` keeps. A theme's
#: video look is drawn by the card's runtime as the game plays (never baked into a clip), so it goes; every other
#: entry of these records is a clip's profile, baked into that clip on the card.
SETTINGS_PART = {
    "video_color_slots": lambda k: isinstance(k, str) and k.startswith("@") and k.endswith(":theme video"),
    "video_color_profiles": lambda k: isinstance(k, str) and k.startswith("@") and k.endswith(":theme video"),
    "play_times": lambda k: k != "pin",         # PAD-2470: the owner's PIN stays private
}
#: Simon (2026-12-21: "a test that fails whenever a new setting is added without saying whether a Standard card
#: carries it"): every project setting a settings bundle does NOT carry, and why. tests/test_standard_carry.py fails
#: on a setting that is in none of SETTINGS_CARRY, SETTINGS_PART and this.
_BAKED = "its effect is in the card's own files: put back, it would be applied a second time"
_READ_BACK = "an Extract reads it back off the card itself"
SETTINGS_LEFT = {
    **dict.fromkeys((
        "audio", "video", "image", "audio_loop", "audio_keep", "audio_levels", "audio_eq", "audio_cut",
        "audio_cut_rels", "audio_unused", "audio_trim", "grow_keep_whole", "video_trim", "video_no_conversion", "video_best_quality",
        "video_own_sound", "video_own_sound_slots", "video_sound_links", "video_own_sound_done",
        "video_asis_slots", "video_length_slots", "video_keep_size_slots", "video_full_frame_slots", "image_keep_size", "image_place_own",
        "image_sharpen", "video_sharpen",
        "image_color_slots", "image_color_profiles", "color_locked_switches", "replacement_names",
        "coin_door", "final_wizard", "topper"), _BAKED),
    **dict.fromkeys(("sound_modes", "jukebox", "video_variants"), _READ_BACK),
    "image_group_tags": "how the Images tab groups the author's pictures, not a setting of the card",
    "transfers": "a record of the author's own earlier mod transfers",
    "modes_let_go": "what the author was told of lost music modes, from their own log",
    "project_on_card": "the Write's own choice of what goes on the card",
    "project_on_card_coop": "the Write's own choice of what goes on the card",
    "project_on_card_battle": "the Write's own choice of what goes on the card",
    "extras": "private: remote access and its keys",
    "wifi_qr": "private: the Wi-Fi's name and password",
    "room_lights": "private: the addresses of the owner's lights, and the id Home Assistant takes them by",
    "mode_boards": "private: the boards this machine joined, with the secret each one takes its scores by",
    "pokemon_pools": "written into the game program itself; not proven safe to write a second time over a card "
                     "already written with them",
    "jukebox_music": "the game songs a jukebox off Stern plays in place of: a Stern card has none, the other makers' "
                     "carry it (SETTINGS_ELSEWHERE)",
    "card_modes_restored": "what the Extract of a Spike 1 card found, written again at each one",
    "totan_remake": "not a setting: the name PAD knows a Pedretti game by",
}
#: PAD-2482: off Stern an Extract reads none of these back, so the bundle carries them too, with the sounds and clips
#: they name in the form the machine plays (``fn(project) -> (values, [(rel, path)], how many files stayed out)``)
SETTINGS_ELSEWHERE = {
    ("sound_modes", "jukebox", "jukebox_music"): "pinball_decryptor.plugins.mode_sounds:for_card",
    ("video_variants",): "pinball_decryptor.plugins.mode_clips:for_card",
}
_ELSEWHERE_KEYS = frozenset(k for keys in SETTINGS_ELSEWHERE for k in keys)
#: the project folders a settings bundle carries (the lights' recordings: no picture, clip or sound)
SETTINGS_DIRS = ("cab_rec",)
#: the co-op characters' pictures, clips and sounds (plugins/stern/coop_play.PICTURE_DIR): only when the author ticks
#: them in (plugins/stern/project_on_card.coop_media)
COOP_DIR = "coop"
#: the Split Flipper Battle's own pictures, music and sounds (plugins/stern/split_battle.ASSET_DIR): only when the
#: author ticks them in (plugins/stern/project_on_card.battle_media)
BATTLE_DIR = "battle"
#: the parts of a carried record that name the author's files or the card as it was built: left out
SETTINGS_TRIM = {
    # themes: their names, switch and Keep size ticks go; their pictures come back out of the card
    # (plugins/stern/theme_readback.py); a whole-scene variant of the author's own file cannot come back.
    # Simon (2026-12-21): their own clips come back out of the card too (theme_readback.restore_theme_clips)
    "scene_variants": ("images", "scenes", "force", "colour", "clips", "place", "fit", "looks",
                       "scene_carried"),
}


def carries_files(manifest):
    """Whether a settings bundle holds any file beside the settings themselves."""
    return any(e.get("rel") != ".staged_changes.json" for e in manifest.get("files") or ())


def assemble_settings(project, out_dir, log=None, dirs=SETTINGS_DIRS, elsewhere=False, where="card"):
    """Make the settings bundle of *project* in *out_dir* (made empty first): the carried settings and definition
    folders, every path in them pointed into the project (``@project/<rel>``) or dropped (``@missing``), never a file
    from outside the project. Returns the manifest. Raises :class:`BundleError` when personal details would go in."""
    log = log or (lambda *a, **k: None)
    project = os.path.abspath(project)
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    os.makedirs(out_dir)
    pieces = _Pieces(out_dir)
    outside = _NoOutside(project)
    files = []
    side_path = os.path.join(project, ".staged_changes.json")
    carried = []
    not_made = 0
    data = {}
    if os.path.isfile(side_path):
        with open(side_path, encoding="utf-8") as f:
            data = json.load(f)
        handed = []
        keep = settings_only(data if isinstance(data, dict) else {}, project, handed)
        if elsewhere and isinstance(data, dict):
            import importlib
            for keys, ref in SETTINGS_ELSEWHERE.items():
                if any(data.get(k) for k in keys):
                    mod, fn = ref.split(":")
                    values, more, lost = getattr(importlib.import_module(mod), fn)(project)
                    keep.update({k: v for k, v in values.items() if k in keys and v})
                    handed.extend(more)
                    not_made += lost
        carried = sorted(keep)
        files.append(pieces.add_bytes(json.dumps(_rewrite(keep, outside), indent=1, sort_keys=True,
                                                 ensure_ascii=False).encode("utf-8"), ".staged_changes.json"))
        for rel, path in handed:                        # a feature's own files, in the form the card plays them
            if os.path.isfile(path):
                files.append(pieces.add_media(path, rel) if hidden_kind(path) else pieces.add_file(path, rel))
    for top in dirs:
        for rel, path in _project_files(project):
            if not rel.startswith(top + "/") or not os.path.isfile(path):
                continue
            ext = os.path.splitext(rel)[1].lower()
            if ext in TEXT_EXTS:
                files.append(pieces.add_bytes(_text_bytes(path, project, outside), rel))
            elif hidden_kind(path):
                files.append(pieces.add_media(path, rel))
            else:
                files.append(pieces.add_file(path, rel))
    from .. import __version__
    manifest = {"format": FORMAT, "kind": "settings", "app": __version__, "made": time.strftime("%Y-%m-%d"),
                "files": files, "outside": [], "undo": None, "settings": carried,
                "left_out": left_out(data if isinstance(data, dict) else {}, project, dirs, outside.dropped, not_made)}
    _write_json(os.path.join(out_dir, MANIFEST), manifest)
    why = privacy_problems(out_dir)
    if why:
        raise BundleError("The settings were not put on the card: %s" % why)
    if outside.dropped:
        log("Settings for the %s: %d file(s) the settings name are not on the %s and were left out (%s)."
            % (where, len(outside.dropped), where, ", ".join(sorted(outside.dropped)[:5])), "info")
    log("Settings for the %s: %d setting(s) and %d file(s), %s."
        % (where, len(carried), len(files) - (1 if carried else 0), _size_words(pieces.total)), "info")
    return manifest


#: Simon (2026-12-21: "Extract says what it could not restore"): the settings a project can have that a settings
#: bundle never carries, in the words an Extract says them
LEFT_SAY = {
    "pokemon_pools": "the Pokemon encounter pools",
    "wifi_qr": "the Wi-Fi QR code (it holds the Wi-Fi password)",
    "extras": "remote access (it holds its keys)",
}


def _has_files(project, top):
    folder = os.path.join(project, top)
    for _root, _dirs, names in os.walk(folder):
        if any(not n.startswith(".") for n in names):
            return True
    return False


def left_out(data, project, dirs, dropped=(), not_made=0):
    """What *project*'s settings bundle could not carry, as the sentences an Extract of the card says: settings never
    carried (:data:`LEFT_SAY`), the co-op characters' and the battle's own files when they were not ticked in, and
    files the settings name from outside the project."""
    out = [words for k, words in LEFT_SAY.items() if data.get(k)]
    coop = data.get("coop_play")
    if isinstance(coop, dict) and coop.get("on") and COOP_DIR not in dirs and _has_files(project, COOP_DIR):
        out.append("the co-op characters' own pictures, clips and sounds")
    battle = data.get("battle")
    if isinstance(battle, dict) and battle.get("on") and BATTLE_DIR not in dirs and _has_files(project, BATTLE_DIR):
        out.append("the Split Flipper Battle's own pictures, music and sounds (it comes back with plain panels and "
                   "no music)")
    if dropped:                                         # a count only: the card never carries the author's file names
        out.append("%d file(s) the settings name from outside the project" % len(dropped))
    if not_made:
        out.append("%d added sound(s) or clip(s) that could not be converted" % not_made)
    return out


#: settings a feature hands over in a card's form (``module:function(project, value)``): files of the author's pointed
#: at what the card itself holds of them
SETTINGS_FOR_CARD = {
    "attract_items": "pinball_decryptor.plugins.stern.attract_items:settings_for_card",
}


def settings_only(data, project=None, files=None):
    """The carried part of the sidecar *data*: :data:`SETTINGS_CARRY` keys, trimmed, connection details dropped, each
    :data:`SETTINGS_FOR_CARD` feature's own way (the files it hands over appended to *files* as ``(rel, path)``)."""
    import importlib
    out = {}
    for k, v in data.items():
        if k in SETTINGS_PART and isinstance(v, dict):
            v = {kk: vv for kk, vv in v.items() if SETTINGS_PART[k](kk)}
            if v:
                out[k] = v
            continue
        if k not in SETTINGS_CARRY:
            continue
        if k in CONNECTION_RECORDS and isinstance(v, dict):
            v = {kk: vv for kk, vv in v.items() if kk not in CONNECTION_KEYS}
        if k in SETTINGS_TRIM and isinstance(v, dict):
            v = {kk: vv for kk, vv in v.items() if kk not in SETTINGS_TRIM[k]}
        if k in SETTINGS_FOR_CARD and project:
            mod, fn = SETTINGS_FOR_CARD[k].split(":")
            v, more = getattr(importlib.import_module(mod), fn)(project, v)
            if files is not None:
                files.extend(more)
        out[k] = v
    if project:
        for ref in SETTINGS_AFTER:
            mod, fn = ref.split(":")
            getattr(importlib.import_module(mod), fn)(project, out)
    return out


#: Simon (2026-12-21): features that add to the carried settings once they are gathered (``fn(project, out)``)
SETTINGS_AFTER = ("pinball_decryptor.plugins.stern.scene_variants:looks_for_card",)


#: a carried setting's name for a clip the card itself holds (``@clip/<bank name>``): an Extract gives it back as a
#: video file of that name
CLIP_TOKEN = "@clip/"


def _clips_back(obj, project):
    """*obj* with every :data:`CLIP_TOKEN` name pointed at the project's video file of that name ("" when the
    Extract gave none back)."""
    if isinstance(obj, dict):
        return {k: _clips_back(v, project) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_clips_back(v, project) for v in obj]
    if isinstance(obj, str) and obj.startswith(CLIP_TOKEN):
        name = obj[len(CLIP_TOKEN):]
        video = os.path.join(project, "video")
        try:
            hit = sorted(n for n in os.listdir(video) if os.path.splitext(n)[0] == name)
        except OSError:
            hit = []
        return os.path.join(video, hit[0]) if hit else ""
    return obj


def hidden_kind(path):
    from . import hidden_data
    return hidden_data.kind_of(path)


class _NoOutside:
    """A settings bundle's paths: into the project, ``@project/<rel>``; anything else is not carried (``@missing``,
    the file name kept for the log)."""

    def __init__(self, project):
        self.project = os.path.normcase(project)
        self.root = project
        self.dropped = set()
        self.entries = []

    def token(self, path):
        p = os.path.abspath(path.replace("/", os.sep) if os.sep == "\\" else path)
        n = os.path.normcase(p)
        if n == self.project or n.startswith(self.project + os.sep):
            return "@project/" + os.path.relpath(p, self.root).replace("\\", "/")
        if os.path.splitext(p)[1].lower() in CARD_EXTS:
            return "@card"
        self.dropped.add(os.path.basename(p))
        return "@missing"


def restore_settings(bundle_dir, project, log=None, elsewhere=False, where="card"):
    """Lay the settings bundle in *bundle_dir* over *project*, freshly extracted from the card that carried it: the
    carried settings go over the extract's own (the extract's own stay for every key the bundle does not carry), the
    definition folders go back, every ``@project`` path is pointed at this computer's copy (a path to a file the card
    does not give back is emptied, and said). Returns how many settings went back."""
    from . import staged_changes
    log = log or (lambda *a, **k: None)
    man = read_manifest(bundle_dir)
    _check_manifest(man)
    project = os.path.abspath(project)
    side = None
    n_files = 0
    for e in man.get("files") or []:
        dst = os.path.join(project, *e["rel"].split("/"))
        if e["rel"] == ".staged_changes.json":
            tmp = dst[:-len(".json")] + ".card.json"   # a .json name: its paths go back JSON-escaped
            _put_piece(bundle_dir, e, tmp)
            _untoken(tmp, project, {})
            with open(tmp, encoding="utf-8") as f:
                side = json.load(f)
            os.remove(tmp)
            side = _clips_back(side, project)
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        _put_piece(bundle_dir, e, dst)
        n_files += 1
    for e in man.get("files") or []:
        rel = e["rel"]
        if rel != ".staged_changes.json" and os.path.splitext(rel)[1].lower() in TEXT_EXTS:
            _untoken(os.path.join(project, *rel.split("/")), project, {})
    n = 0
    if isinstance(side, dict):
        data = staged_changes.load(project)
        for k, v in side.items():
            if k in SETTINGS_PART and isinstance(v, dict):
                v = {kk: vv for kk, vv in v.items() if SETTINGS_PART[k](kk)}
            elif k not in SETTINGS_CARRY and not (elsewhere and k in _ELSEWHERE_KEYS):
                continue                                # a card can come from anyone: only what a bundle carries
            data[k] = merge_setting(k, data.get(k), v)
            n += 1
        staged_changes.save(project, data)
    log("Restored the %s's settings: %d setting(s) and %d file(s)." % (where, n, n_files), "info")
    left = [w for w in (man.get("left_out") or []) if isinstance(w, str)]
    if left:
        # Simon (2026-12-21): say what the card could not bring back
        log("This %s was written with its settings only (Standard), so these did not come back: %s."
            % (where, "; ".join(left)), "warning")
    return n


def merge_setting(key, extracted, carried):
    """One setting back over what the Extract read off the card itself: the carried value (the settings a bundle
    carries are never ones an Extract reads back); a record carried in part (:data:`SETTINGS_PART`) goes in beside
    the extract's own entries."""
    if key in SETTINGS_PART and isinstance(carried, dict):
        out = dict(extracted) if isinstance(extracted, dict) else {}
        out.update(carried)
        return out
    return carried


# ---------------------------------------------------------------- reading it back

def read_manifest(bundle_dir):
    with open(os.path.join(bundle_dir, MANIFEST), encoding="utf-8") as f:
        man = json.load(f)
    if int(man.get("format") or 0) > FORMAT:
        raise BundleError("This card's project was made by a newer version of PAD (%s). Update PAD to restore it."
                          % man.get("app", "?"))
    return man


def restore_files(bundle_dir, project, log=None):
    """Lay the bundle in *bundle_dir* over the freshly extracted *project*: its files, its picked files (under
    ``Restored files/``), every ``@project`` / ``@outside`` token in the settings pointed at the restored copy.
    Returns how many files were restored."""
    log = log or (lambda *a, **k: None)
    man = read_manifest(bundle_dir)
    project = os.path.abspath(project)
    restored_dir = os.path.join(project, "Restored files")
    tokens = {}
    _check_manifest(man)
    for e in man.get("outside") or []:
        os.makedirs(restored_dir, exist_ok=True)
        dst = os.path.join(restored_dir, e["name"])
        _put_piece(bundle_dir, e, dst)
        tokens["@outside/" + e["name"]] = dst
    n = 0
    for e in man.get("files") or []:
        dst = os.path.join(project, *e["rel"].split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        _put_piece(bundle_dir, e, dst)
        n += 1
    # the settings and text files name restored files by token: point them at this computer's copies
    for e in man.get("files") or []:
        rel = e["rel"]
        if os.path.splitext(rel)[1].lower() in TEXT_EXTS or rel == ".staged_changes.json":
            _untoken(os.path.join(project, *rel.split("/")), project, tokens)
    log("Restored the card's project: %d file(s) and %d picked file(s)." % (n, len(man.get("outside") or [])), "info")
    return n


_PIECE = re.compile(r"^[0-9a-f]{64}$")
_OUTSIDE_NAME = re.compile(r"^file-[0-9a-f]{12}\.[A-Za-z0-9]{1,8}$")
_PCM = re.compile(r"^pcm_[suf]\d+(le|be)?$")


def _safe_rel(rel):
    """True when project path *rel* (from a card, so not trusted) stays inside the project folder."""
    if not isinstance(rel, str) or not rel or "\\" in rel or ":" in rel or rel.startswith("/"):
        return False
    return all(p not in ("", ".", "..") for p in rel.split("/"))


def _check_manifest(man):
    """PAD-1905 review: a card can come from anyone, so its list of files is checked before anything is written:
    every file stays inside the project, every piece is named by its hash, every sound format is a plain one."""
    for e in man.get("files") or []:
        if not _safe_rel(e.get("rel")) or not _PIECE.match(str(e.get("piece"))):
            raise BundleError("this card's project names a file outside the project folder (%r)" % e.get("rel"))
    for e in man.get("outside") or []:
        if not _OUTSIDE_NAME.match(str(e.get("name"))) or not _PIECE.match(str(e.get("piece"))):
            raise BundleError("this card's project names a picked file it should not (%r)" % e.get("name"))
    for e in list(man.get("files") or []) + list(man.get("outside") or []):
        if e.get("flac") and not _PCM.match(str(e["flac"])):
            raise BundleError("this card's project names a sound format PAD does not know (%r)" % e["flac"])


def _put_piece(bundle_dir, entry, dst):
    src = os.path.join(bundle_dir, entry["piece"])
    if not os.path.isfile(src):
        raise BundleError("a piece of the card's project is missing (%s)" % (entry.get("rel") or entry.get("name")))
    if entry.get("flac"):
        _from_flac(src, dst, entry["flac"])
    else:
        shutil.copyfile(src, dst)


def _untoken(path, project, tokens):
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError):
        return
    is_json = path.lower().endswith(".json")

    def real(tok):
        if tok.startswith("@project/"):
            return os.path.join(project, *tok[len("@project/"):].split("/"))
        if tok in ("@missing", "@card"):
            return ""
        return tokens.get(tok, "")

    def swap(m):
        p = real(m.group(0))
        return json.dumps(p)[1:-1] if is_json else p
    new = re.sub(r"@project/[^\"\t\r\n]*|@outside/file-[0-9a-f]{12}\.[A-Za-z0-9]+|@missing|@card", swap, text)
    if new != text:
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(new)


# ---------------------------------------------------------------- small helpers

def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _copy_hashed(src, dst):
    """Copy file *src* to *dst*; returns the SHA-256 and size of the bytes copied."""
    with open(src, "rb") as f:
        return _write_hashed(iter(lambda: f.read(1 << 20), b""), dst)


def _write_hashed(chunks, dst):
    """Write *chunks* to file *dst*; returns their SHA-256 and size."""
    h, size = hashlib.sha256(), 0
    with open(dst, "wb") as out:
        for chunk in chunks:
            h.update(chunk)
            out.write(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def _write_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True, ensure_ascii=False)


def _size_words(n):
    return "%.0f MB" % (n / 1048576.0) if n >= 1048576 else "%d KB" % max(1, n // 1024)


def bundle_size(bundle_dir):
    return sum(os.path.getsize(os.path.join(bundle_dir, n)) for n in os.listdir(bundle_dir)
               if os.path.isfile(os.path.join(bundle_dir, n)))
