"""PAD-2485: a mode as a file, and a mode on another game, for every maker whose modes are a title's own folder.

A Stern project keeps its modes in the project and has had these two for long (tabs/modes.py). Everyone else's modes
are ``key = value`` files in one folder per title, read by runtimes that share one mode-file format
(tools/jjp_emu/MODES.md). So one mode is a :class:`Bundle`: its rows, the files of the person's it names, its blocks or
its C++, its video mode and its notes. Three things are done with one:

* **saved** to a .zip (:func:`save_file`) with a manifest of its own, so a Stern modes file, a mod pack and this are
  never taken for each other;
* **loaded** from one (:func:`open_file`, :func:`clashes`, :func:`load`), beside or over the modes already there;
* **copied** to another title, of the same maker or another (:func:`copy_to`).

Between two titles the mode is fitted first (:func:`fit`): the target's own checker reads it in a scratch folder, and
what that game does not have is left out and listed in plain words. A name is never guessed: one the target lacks is
dropped, and so is a name that is only a number (``switch_12``), which another game has too but means something else by.
Nothing is written to the target's folder until the mode is ready, and a write that fails is taken back.
"""

import collections
import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import zipfile

from . import film_modes, mode_groups, mode_notes, pad_temp, project_backups, staged_modes, title_modes

KIND = "pad-title-modes"
FORMAT = 1
MANIFEST = "pad_title_modes.json"
BLOCKS = ".blocks.json"
BACKUP_DIR = ".backups"
FILE_TYPES = [("PAD modes", "*.zip"), ("All files", "*.*")]

_MAX_ENTRIES = 4000
_MAX_ENTRY = 1 << 30
_MAX_TOTAL = 4 << 30
_MAX_MANIFEST = 4 << 20
_MAX_TEXT = 8 << 20

SOUND_EXTS = ("wav", "ogg", "flac", "opus")
PICTURE_EXTS = ("png", "jpg", "jpeg", "bmp", "tga")
VIDEO_EXTS = ("webm", "ogv", "mp4", "mkv")
_KIND_OF = dict([(e, "sound_file") for e in SOUND_EXTS] + [(e, "picture_file") for e in PICTURE_EXTS]
                + [(e, "video_file") for e in VIDEO_EXTS])
_WHAT = {"sound_file": "sound files", "picture_file": "pictures", "video_file": "videos"}
#: kinds whose value is a list of the game's own names: each is tried by itself
_LISTS = ("switches", "lamps", "events", "after", "played", "in_place")
_COILS = ("coil_pulse", "coil_hold")
_NAMED = _LISTS + _COILS + ("sound", "sound_or_file", "font", "hold_on")
#: JJP only: the build's own list of what a blocks program plays, made again on the target
_MADE = ("sound_files", "music_files")
#: never dropped to make a mode fit
_KEEP = ("name", "code", "video_mode")
#: a name that is only a number: every game has one, and each means its own thing by it
_CODE = re.compile(r"^(?:[a-z]{1,2}|switch|lamp|light|sound|coil)[_-]?\d+[a-z]?\d*$", re.I)
_LINE = re.compile(r"^(?P<fn>[^:]+\.mode):(?P<n>\d+): *(?P<msg>.*)$", re.S)
_WHOLE = re.compile(r"^(?P<fn>[^:]+\.mode): *(?P<msg>.*)$", re.S)
_SLUG = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]{0,58}$")


@contextlib.contextmanager
def _scratch():
    folder = pad_temp.mkdtemp(prefix="pad_modefile_")
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


class ModeFileError(ValueError):
    """A mode that can't be saved, loaded or copied, in words for the person."""


# ============================================================================ the maker's module, whichever it is
def _helper(mod, name):
    """The maker module's *name*, else Spooky's, whose folder and file format Pinball Brothers and BoF share."""
    own = getattr(mod, name, None)
    if own is not None:
        return own
    from ..plugins.spooky import custom_modes as SM
    return getattr(SM, name)


def _tables(mod):
    m = mod.mk()
    return m if hasattr(m, "KEYS") else mod.ms()


def _keys(mod):
    return _tables(mod).KEYS


def _repeats(mod):
    m = _tables(mod)
    return set(getattr(m, "REPEATABLE", {})) or set(getattr(mod.mk(), "REPEATABLE", {}))


def _check(mod, folder, port):
    """The build's own checker on *folder* -> its problem lines."""
    m = mod.mk()
    return list((getattr(m, "check_modes", None) or m.check)(folder, port)[1])


#: PAD-2495: the languages a mode's own code is written in, by its file's ending
LANGS = {".cpp": "C++", ".py": "Python", ".gd": "GDScript", ".cs": "C#", ".c": "C"}


def _code_ext(mod, label):
    """The ending of the code this title's modes can have, or "" (none)."""
    if _is_jjp(mod):
        return ".cpp"
    from ..plugins import mode_code
    lang = mode_code.lang(mod, label)
    return lang.ext if lang else ""


def _source(folder, code):
    """A mode's own code in *folder* -> ``(text, ending)``, or ``(None, "")``."""
    for ext in LANGS:
        text = _text(os.path.join(folder, code + ext))
        if text is not None:
            return text, ext
    return None, ""


def _is_jjp(mod):
    return hasattr(mod, "_free_code")       # its blocks and C++ sit under a code name, not the mode file's


def plays_blocks(mod, label):
    ask = getattr(mod, "plays_blocks", None)
    return True if ask is None else bool(ask(label))


def _video(cap):
    """The maker's video modes module, or None where its games play none."""
    if cap == "jjp_modes":
        from ..plugins.jjp import video_modes as VM
    elif cap == "pb_modes":
        from ..plugins.pb import video_modes as VM
    elif cap in ("spooky_modes", "bof_modes", "ap_modes", "dp_modes"):     # PAD-2492: the last two
        from ..plugins.spooky import video_modes as VM
    else:                                   # parity: the other makers' custom modes run inside the game program and cannot start a video mode
        return None
    return VM


def _plays_video(home):
    VM = _video(home.cap)
    if VM is None:
        return False
    return bool(VM.can_play(home.label)[0]) if hasattr(VM, "can_play") else True


def _name_of(mod, label):
    return title_modes.Home("", mod, label).name


def _family(label):
    return re.split(r"[-_](?=[Vv]?\d)", label)[0].lower()


def same_game(a, b):
    """Whether two :class:`title_modes.Home` are the same game, whatever its version: its numbers mean the same."""
    return a.cap == b.cap and (_family(a.label) == _family(b.label) or bool(a.game) and a.game == b.game)


# ============================================================================ one mode, off a folder
class Bundle:
    """One mode: *fn* its file, *values* its rows (repeated keys a line each), *media* the files it names
    ``{name: path}``, *program* its blocks, *cpp* its own code (a file ending in *ext*: C++ on Jersey Jack), *video* ``(slug, {rel: path})``, *notes* its notes."""

    def __init__(self, fn, values, media=None, program=None, cpp=None, video=None, notes="", ext=".cpp"):
        self.fn, self.values = fn, collections.OrderedDict(values)
        self.media, self.program, self.cpp = dict(media or {}), program, cpp
        self.video, self.notes, self.ext = video, notes, ext or ".cpp"

    @property
    def name(self):
        return self.values.get("name") or self.fn[:-5]

    @property
    def kind(self):
        return ("video" if self.video else "blocks" if self.program is not None
                else ("cpp" if self.ext == ".cpp" else "code") if self.cpp else "form")


def _strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from _strings(v)


def _swap(x, table):
    """*x* (rows' text or a program) with every whole name in *table* replaced."""
    if not table:
        return x
    if isinstance(x, str):
        return _token(table).sub(lambda m: table[m.group(0)], x)
    if isinstance(x, dict):
        return type(x)((k, _swap(v, table)) for k, v in x.items())
    if isinstance(x, list):
        return [_swap(v, table) for v in x]
    return x


def _token(names):
    alt = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.compile(r"(?<![\w.-])(?:%s)(?![\w-]|\.\w)" % alt)


def _text(path):
    try:
        if os.path.getsize(path) > _MAX_TEXT:
            raise ModeFileError("%s is too big to be part of a mode." % os.path.basename(path))
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def _json(path):
    text = _text(path)
    if text is None:
        return None
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        raise ModeFileError("The blocks in %s can't be read." % os.path.basename(path))


def _ext(name):
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def _media_in(folder):
    try:
        return [n for n in os.listdir(folder)
                if _ext(n) in _KIND_OF and os.path.isfile(os.path.join(folder, n))
                and not os.path.islink(os.path.join(folder, n))]
    except OSError:
        return []


def read_bundle(mod, folder, fn):
    """The mode *fn* of *folder* (a title's folder, or an opened file)."""
    path = os.path.join(folder, fn)
    if not os.path.isfile(path):
        raise ModeFileError("The mode %s is not there any more." % fn)
    values = _helper(mod, "read_cfg")(path)
    program, cpp, ext = None, None, ""
    code = values.get("code", "")
    if code and _SLUG.match(code):
        program = _json(os.path.join(folder, code + BLOCKS))
        cpp, ext = _source(folder, code)
    if program is None:
        program = _json(os.path.join(folder, fn[:-5] + BLOCKS))
    if program is not None and not isinstance(program, dict):
        raise ModeFileError("The blocks in %s can't be read." % fn)
    video, slug = None, values.get("video_mode", "")
    if slug and _SLUG.match(slug) and os.path.isfile(os.path.join(folder, slug, "video_mode.json")):
        files = {}
        for d, dirs, names in os.walk(os.path.join(folder, slug)):
            dirs[:] = [x for x in dirs if not os.path.islink(os.path.join(d, x))]
            for n in names:
                p = os.path.join(d, n)
                rel = os.path.relpath(p, folder).replace("\\", "/")
                if title_modes.may_travel(rel) and not rel.endswith(".so") and not os.path.islink(p):
                    files[rel.split("/", 1)[1]] = p
        video = (slug, files)
    media, there = {}, _media_in(folder)
    if there:
        find = _token(there)
        texts = [v for k, v in values.items() if k not in _MADE and k != "name"] + list(_strings(program or {}))
        # C++ names its sounds in its own text, or in the build's lists
        texts += [cpp] if cpp and program is None else []
        texts += [values.get(k, "") for k in _MADE] if program is None else []
        for t in texts:
            for m in find.finditer(t):
                media[m.group(0)] = os.path.join(folder, m.group(0))
    return Bundle(fn, values, media, program, cpp, video,
                  mode_notes.read_notes(mode_notes.notes_path(folder, fn)), ext)


def signature(b):
    """What a mode is, without its file name, its code's name or its media's names: two with the same one are the
    same mode."""
    names = {n: title_modes._md5(p) or n for n, p in b.media.items()}
    rows = sorted((k, _swap(v, names)) for k, v in b.values.items() if k not in _MADE + ("code", "video_mode") and v)
    video = sorted((r, title_modes._md5(p)) for r, p in b.video[1].items()) if b.video else None
    blob = json.dumps([rows, _swap(b.program, names) if b.program is not None else None,
                       _swap(b.cpp, names) if b.cpp and b.program is None else None, video, b.notes],
                      sort_keys=True, ensure_ascii=False)
    return hashlib.md5(blob.encode("utf-8", "replace")).hexdigest()


# ============================================================================ saving
def _files(b, folder):
    """``{name in the folder: path or text}`` of everything the mode is made of."""
    out = {b.fn: os.path.join(folder, b.fn)}
    code = b.values.get("code", "")
    for rel in ([code + BLOCKS] + [code + e for e in LANGS] if code else []) + [b.fn[:-5] + BLOCKS]:
        if os.path.isfile(os.path.join(folder, rel)):
            out[rel] = os.path.join(folder, rel)
    out.update(b.media)
    if b.video:
        out.update(("%s/%s" % (b.video[0], r), p) for r, p in b.video[1].items())
    notes = mode_notes.notes_path(folder, b.fn)
    if os.path.isfile(notes):
        out[os.path.basename(notes)] = notes
    return out


def save_file(home, fns, path):
    """The modes *fns* of *home* (a :class:`title_modes.Home`) in one .zip at *path* -> how many."""
    folder, files, modes = home.folder, {}, []
    for fn in fns:
        b = read_bundle(home.mod, folder, fn)
        files.update(_files(b, folder))
        modes.append({"file": fn, "name": b.name})
    if not modes:
        raise ModeFileError("There is no mode to save.")
    record = {"format": FORMAT, "kind": KIND, "maker": home.cap, "label": home.label, "title": home.name,
              "modes": modes, "files": [], "groups": _groups_of(folder, fns)}
    tmp = path + ".tmp"
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for rel in sorted(files):
                z.write(files[rel], rel, zipfile.ZIP_STORED if _KIND_OF.get(_ext(rel)) == "video_file" else None)
                record["files"].append([rel, os.path.getsize(files[rel]), title_modes._md5(files[rel])])
            z.writestr(MANIFEST, json.dumps(record, indent=1, ensure_ascii=False))
        os.replace(tmp, path)
    except OSError as e:
        raise ModeFileError("The file could not be saved: %s" % e)
    finally:
        if os.path.isfile(tmp):
            os.unlink(tmp)
    return len(modes)


def _groups_of(folder, fns):
    out = []
    for g in mode_groups.load(folder):
        mine = [m for m in g["modes"] if m in fns]
        if mine:
            out.append({"name": g["name"], "modes": mine})
    return out


# ============================================================================ opening a file
class Opened:
    """A modes file, unpacked into a scratch folder of its own: *home* the game it was made on, *bundles* its modes."""

    def __init__(self, scratch, cap, label, title, bundles, groups):
        self.scratch, self.bundles, self.groups = scratch, bundles, groups
        self.home = title_modes.Home(cap, staged_modes.module(cap), label)
        self.title = title

    @property
    def has_code(self):
        return any(b.kind in ("cpp", "code") for b in self.bundles)

    def close(self):
        shutil.rmtree(self.scratch, ignore_errors=True)


def _manifest(z):
    names = set(z.namelist())
    if MANIFEST not in names:
        if any(n.endswith((".mode", "/mode.json")) or n == "mode.json" or n.startswith("modes/") for n in names):
            raise ModeFileError("This file was made by the Modes tab of a Stern Spike 2 or Spike 3 game, whose modes are "
                                "built another way. It can only be loaded there.")
        raise ModeFileError("This is not a modes file. Pick one that was saved from the Modes tab.")
    if z.getinfo(MANIFEST).file_size > _MAX_MANIFEST:
        raise ModeFileError("This modes file is damaged.")
    try:
        rec = json.loads(z.read(MANIFEST).decode("utf-8"))
    except (ValueError, RecursionError, zipfile.BadZipFile):
        raise ModeFileError("This modes file is damaged.")
    if not isinstance(rec, dict) or rec.get("kind") != KIND:
        raise ModeFileError("This is not a modes file. Pick one that was saved from the Modes tab.")
    if not isinstance(rec.get("format"), int) or rec["format"] > FORMAT:
        raise ModeFileError("This modes file was saved by a newer version of the app. Update the app, then load it.")
    if rec.get("maker") not in staged_modes.MODULES or not isinstance(rec.get("label"), str):
        raise ModeFileError("This modes file is for a game this version of the app does not know.")
    return rec


def _wanted(rel):
    ext = _ext(rel)
    return title_modes.may_travel(rel) and rel != "title.cfg" and (
        "/" in rel and not rel.endswith((".so", ".exe", ".dll"))
        or ext in _KIND_OF or rel.endswith((".mode", BLOCKS, ".notes.md") + tuple(LANGS)))


def open_file(path):
    """The modes file at *path* -> :class:`Opened`. Whoever opens it closes it."""
    scratch = pad_temp.mkdtemp(prefix="pad_modefile_")
    try:
        try:
            with zipfile.ZipFile(path) as z:
                rec = _manifest(z)
                rels = [f[0] for f in rec.get("files") or () if isinstance(f, list) and f and isinstance(f[0], str)]
                have, total = {i.filename: i for i in z.infolist()}, 0
                if len(rels) > _MAX_ENTRIES or len({r.lower() for r in rels}) != len(rels):
                    raise ModeFileError("This modes file is damaged.")
                for rel in rels:
                    if rel not in have or not _wanted(rel):
                        continue
                    total += _unpack(z, have[rel], title_modes._path(scratch, rel), _MAX_TOTAL - total)
        except (OSError, zipfile.BadZipFile, zipfile.LargeZipFile, RuntimeError, NotImplementedError, EOFError) as e:
            raise ModeFileError("This file could not be opened: %s" % e)
        mod = staged_modes.module(rec["maker"])
        bundles = []
        for m in rec.get("modes") or ():
            fn = m.get("file") if isinstance(m, dict) else None
            if isinstance(fn, str) and "/" not in fn and fn.endswith(".mode") and os.path.isfile(os.path.join(scratch, fn)):
                bundles.append(read_bundle(mod, scratch, fn))
        if not bundles:
            raise ModeFileError("There are no modes in this file.")
        return Opened(scratch, rec["maker"], rec["label"], str(rec.get("title") or rec["label"])[:80], bundles,
                      mode_groups.clean(rec.get("groups")))
    except BaseException:
        shutil.rmtree(scratch, ignore_errors=True)
        raise


def _unpack(z, info, dst, room):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    n = 0
    with z.open(info) as src, open(dst, "wb") as out:
        for chunk in iter(lambda: src.read(1 << 20), b""):
            n += len(chunk)
            if n > min(_MAX_ENTRY, room):
                raise ModeFileError("This modes file is too big to load.")
            out.write(chunk)
    return n


def clashes(home, opened):
    """What the file and the title's folder both have: ``[{"i", "fn", "name", "same"}]``, a mode of the same name,
    *same* when it is the very same mode."""
    here = {}
    if os.path.isdir(home.folder):
        for fn in home.mod.mode_files(home.label):
            try:
                b = read_bundle(home.mod, home.folder, fn)
            except ModeFileError:
                continue
            here.setdefault(b.name.strip().casefold(), []).append(b)
    out = []
    for i, b in enumerate(opened.bundles):
        found = here.get(b.name.strip().casefold())
        if found:
            twin = next((x for x in found if signature(x) == signature(b)), None)
            out.append({"i": i, "fn": (twin or found[0]).fn, "name": b.name, "same": twin is not None})
    return out


# ============================================================================ fitting a mode to another game
class Fitted:
    """A mode ready for its title: *bundle*, *left* what was left out and *fix* what is left to do, as sentences."""

    def __init__(self, bundle, left, fix):
        self.bundle, self.left, self.fix = bundle, left, fix


def _rows(values, repeats):
    out = []
    for k, v in values.items():
        for one in (str(v or "").splitlines() if k in repeats else [str(v or "")]):
            if one.strip():
                out.append([k, " ".join(one.splitlines()).strip()])
    return out


def _values(rows, repeats):
    out = collections.OrderedDict()
    for k, v in rows:
        out[k] = out[k] + "\n" + v if k in repeats and k in out else v
    return out


def _list_words(kind, value):
    if "," in value or kind in ("played", "in_place"):
        return [w.strip() for w in value.split(",") if w.strip()], ", "
    return value.split(), " "


class _Fit:
    """One mode against one title's checker, in a scratch folder with the title's own title.cfg."""

    def __init__(self, src, dst, bundle, scratch, ffmpeg):
        self.src, self.dst, self.b, self.dir, self.ffmpeg = src, dst, bundle, scratch, ffmpeg
        self.port = dst.mod.load_port(dst.label) or {}
        self.keys, self.repeats = _keys(dst.mod), _repeats(dst.mod)
        self.new_game = not same_game(src, dst)
        self.left, self.fix = [], []
        cfg = os.path.join(dst.folder, "title.cfg")
        if os.path.isfile(cfg):
            shutil.copyfile(cfg, os.path.join(scratch, "title.cfg"))
        else:
            _helper(dst.mod, "write_cfg")(os.path.join(scratch, "title.cfg"), {"game": dst.game}, "scratch")

    # ---- words
    def label(self, key):
        for mod in (self.dst.mod, self.src.mod):
            text = getattr(mod, "LABELS", {}).get(key)
            if text:
                return str(text)
        return key.replace("_", " ").capitalize()

    def out(self, key, what):
        line = "%s: %s" % (self.label(key), what)
        if line not in self.left:
            self.left.append(line)

    def lacks(self, key, names):
        self.out(key, "%s %s not on %s" % (_and(names), "is" if len(names) == 1 else "are", self.dst.name))

    # ---- the checker
    def problems(self, rows):
        """``({row number: message}, [whole-mode messages])`` for *rows* as the mode's file."""
        fn = self.b.fn
        with open(os.path.join(self.dir, fn), "w", encoding="utf-8", newline="\n") as f:
            f.write("".join("%s = %s\n" % (k, v) for k, v in rows))
        lines, whole = {}, []
        for p in _check(self.dst.mod, self.dir, self.port):
            m = _LINE.match(p)
            if m and m.group("fn") == fn:
                lines.setdefault(int(m.group("n")) - 1, m.group("msg"))
                continue
            m = _WHOLE.match(p)
            if m and m.group("fn") == fn and "is not built yet" not in p:   # Check builds it once loaded
                whole.append(m.group("msg"))
        return lines, whole

    def good_names(self, key, names):
        """Those of *names* the title has, each tried on a line of its own."""
        bad, _whole = self.problems([["name", "x"]] + [[key, n] for n in names])
        return [n for i, n in enumerate(names) if i + 1 not in bad]

    # ---- the fit
    def run(self):
        rows = [r for r in _rows(self.b.values, self.repeats | _repeats(self.src.mod)) if r[0] not in _MADE + ("video_mode",)]
        if not _is_jjp(self.dst.mod) and not self.b.cpp:
            rows = [r for r in rows if r[0] != "code"]
        rows = self.numbers(self.unknown(rows))
        for _ in range(60):
            bad, whole = self.problems(rows)
            nxt = self.mend_lines(rows, bad) if bad else self.mend_whole(rows, whole)
            if nxt == rows:
                break
            rows = nxt
        _bad, whole = self.problems(rows)
        for msg in [_bad[i] for i in sorted(_bad)] + whole:
            self.todo(msg)
        return rows

    def unknown(self, rows):
        out = []
        for k, v in rows:
            if k in self.keys or k in _KEEP:
                out.append([k, v])
            else:
                self.out(k, "modes on %s don't have this" % self.dst.name)
        return out

    def numbers(self, rows):
        """Names that are only a number, taken out between two different games."""
        if not self.new_game:
            return rows
        out = []
        for k, v in rows:
            kind = self.keys.get(k)
            if kind in _LISTS:
                names, sep = _list_words(kind, v)
            elif isinstance(kind, str) and kind in _NAMED and v.split():
                names, sep = [v.split()[0] if kind in _COILS else v], " "
            else:
                out.append([k, v])
                continue
            codes = [n for n in names if _CODE.match(n)]
            if not codes:
                out.append([k, v])
                continue
            self.out(k, "%s %s only a number, which means something else on %s"
                     % (_and(codes), "is" if len(codes) == 1 else "are", self.dst.name))
            rest = [n for n in names if n not in codes]
            if rest:
                out.append([k, sep.join(rest)])
        return out

    def mend_lines(self, rows, bad):
        out = []
        for i, (k, v) in enumerate(rows):
            if i not in bad or k in ("name", "code"):
                out.append([k, v])
                continue
            kind = self.keys.get(k)
            if kind in _LISTS:
                names, sep = _list_words(kind, v)
                good = self.good_names(k, names)
                gone = [n for n in names if n not in good]
                if gone and good:
                    self.lacks(k, gone)
                    out.append([k, sep.join(good)])
                elif gone:
                    self.lacks(k, gone)
                else:
                    self.out(k, _plain(bad[i]))
                continue
            if kind in _COILS and len(v.split()) > 1 and self.good_names(k, [v.split()[0]]):
                self.out(k, "its strength or time (%s) is not one %s takes, so the usual one is used"
                         % (" ".join(v.split()[1:]), self.dst.name))
                out.append([k, v.split()[0]])
                continue
            absent = re.match(r"^%s not in [^:]*: *(.+)$" % re.escape(k), bad[i])
            if absent:
                self.lacks(k, [n.strip() for n in absent.group(1).split(",")])
                continue
            score = re.search(r"so it would score ([\d,]+)", bad[i])
            if score:
                out.append(self.rounded(k, v, score.group(1)))
            elif isinstance(kind, str) and kind in _NAMED:
                self.lacks(k, [v.split()[0] if kind in _COILS else v])
            else:
                self.out(k, _plain(bad[i]))
        return out

    def rounded(self, k, v, score):
        score = score.replace(",", "")
        self.out(k, "%s became %s, because %s scores in bigger steps" % (v, score, self.dst.name))
        return [k, score]

    def mend_whole(self, rows, whole):
        have = {k for k, _v in rows}
        for msg in whole:
            m = re.match(r"^([a-z][a-z0-9_]*)\b", msg)
            keys = [m.group(1)] if m and m.group(1) in have else []
            for k in keys:
                if k in _KEEP:
                    continue
                score = re.search(r"so it would score ([\d,]+)", msg)
                if score:
                    return [self.rounded(k, v, score.group(1)) if r == k else [r, v] for r, v in rows]
                self.out(k, _plain(msg))
                return [r for r in rows if r[0] != k]
        return rows

    def todo(self, msg):
        if "is not built yet" in msg:                           # Check builds it, as it does any mode
            return
        if msg.startswith("no start rule"):
            msg = "Nothing starts it on %s yet. Pick what does." % self.dst.name
        else:
            msg = _plain(msg)
            msg = msg[:1].upper() + msg[1:] + ("" if msg.endswith(".") else ".")
        if msg not in self.fix:
            self.fix.append(msg)


def _plain(msg):
    """A checker's message without the ticket numbers and file names meant for whoever writes the file by hand."""
    msg = re.sub(r"\s*\((?:PAD-\d+[^)]*|[^)]*MODES\.md[^)]*)\)", "", msg)
    if re.match(r"complete = \d+ but no shots", msg):
        return "no shot is left to score it"
    return re.sub(r"\s+", " ", msg).strip()


def _and(names):
    names = list(dict.fromkeys(names))
    if len(names) > 6:
        return "%s and %d more" % (", ".join(names[:5]), len(names) - 5)
    return names[0] if len(names) == 1 else "%s and %s" % (", ".join(names[:-1]), names[-1])


def _convert(src, dst, ext, ffmpeg):
    """A sound, picture or clip made into a file the target plays."""
    ff = ffmpeg() if ffmpeg else None
    if not ff:
        raise ModeFileError("%s has to be converted for this game, and that needs ffmpeg. Install ffmpeg, then try "
                            "again." % os.path.basename(src))
    if ext in film_modes.ENCODE:
        args, container = film_modes.encode(ext, ff)
        args = ["-map", "0:V:0"] + args + ["-f", container]
    elif ext == "wav":
        args = ["-map", "0:a:0", "-ar", "44100", "-c:a", "pcm_s16le", "-f", "wav"]
    else:
        args = ["-frames:v", "1", "-c:v", "png", "-f", "image2"]
    from .audio import _CREATE_FLAGS
    try:
        r = subprocess.run([ff, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", src] + args
                           + ["-map_metadata", "-1", dst], capture_output=True, timeout=600, creationflags=_CREATE_FLAGS)
        ok = r.returncode == 0 and os.path.getsize(dst) > 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    if not ok:
        raise ModeFileError("%s could not be converted for this game." % os.path.basename(src))


def _place_media(home, port, bundle, scratch, ffmpeg, taken, left):
    """The mode's own files into *scratch* under names free in the title's folder, converted where the title plays
    another format -> ``(media {name: path}, renamed {old: new}, gone {name})``."""
    media, renamed, gone = {}, {}, set()
    for name in sorted(bundle.media):
        path, ext = bundle.media[name], _ext(name)
        kind = _KIND_OF[ext]
        plays = film_modes.media_exts(home.mod, port, kind)
        want = ext if ext in plays else next((e for e in ("wav", "png", "webm", "ogv", "mp4", "mkv") if e in plays), "")
        if not want:
            line = "%s: %s can't use a mode's own %s" % (name, home.name, _WHAT[kind])
            if line not in left:
                left.append(line)
            gone.add(name)
            continue
        stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", name[:-len(ext) - 1]).strip("._") or "file"
        own = os.path.join(home.folder, name)
        if want == ext and os.path.isfile(own) and title_modes._md5(own) == title_modes._md5(path):
            new = name                                          # the very file is there already
        else:
            new = film_modes.free_name(home.folder, stem, want, taken)
        dst = os.path.join(scratch, new)
        if want == ext:
            shutil.copyfile(path, dst)
        else:
            _convert(path, dst, want, ffmpeg)
        media[new] = dst
        taken.add(new)
        if new != name:
            renamed[name] = new
    return media, renamed, gone


def fit(src, dst, bundle, scratch, ffmpeg=None, taken=None):
    """*bundle* (a mode of *src*) made ready for *dst*, its files in the empty folder *scratch* -> :class:`Fitted`.
    On the title it was made for nothing is left out. Raises :class:`ModeFileError` when the game can't play it."""
    port = dst.mod.load_port(dst.label) or {}
    same = src.cap == dst.cap and src.label == dst.label
    if bundle.kind == "blocks" and not plays_blocks(dst.mod, dst.label):
        raise ModeFileError("%s is made of blocks, and %s can't play a mode made of blocks." % (bundle.name, dst.name))
    if bundle.kind == "video" and not _plays_video(dst):
        raise ModeFileError("%s plays a video mode, and %s can't play one." % (bundle.name, dst.name))
    left = []
    media, renamed, gone = _place_media(dst, port, bundle, scratch, ffmpeg, taken if taken is not None else set(), left)
    values = collections.OrderedDict(bundle.values)
    for k in _MADE:
        if bundle.program is not None:
            values.pop(k, None)                                 # save_blocks lists them again
    if gone:
        rep, find = _repeats(src.mod), _token(gone)
        for k in list(values):
            rows = [r for r in (values[k].splitlines() if k in rep else [values[k]]) if k == "name" or not find.search(r)]
            values[k] = "\n".join(rows)
    values = collections.OrderedDict((k, v if k == "name" else _swap(v, renamed)) for k, v in values.items() if v)
    program = _swap(bundle.program, renamed) if bundle.program is not None else None
    cpp = bundle.cpp if bundle.program is None else None
    new = Bundle(bundle.fn, values, media, program, _swap(cpp, renamed) if cpp else None, bundle.video, bundle.notes, bundle.ext)
    if same:
        return Fitted(new, left, [])
    takes = _code_ext(dst.mod, dst.label) if cpp else ""
    if cpp and takes != new.ext:
        left.append("Its own %s code: %s" % (LANGS[new.ext], "%s runs modes written in %s" % (dst.name, LANGS[takes])
                                             if takes else "%s can't run a mode's own code" % dst.name))
        new.cpp = None
    f = _Fit(src, dst, new, scratch, ffmpeg)
    f.left = left
    if new.program is not None:
        code = new.values.get("code") if _is_jjp(dst.mod) and new.values.get("code") else new.fn[:-5]
        with open(os.path.join(scratch, code + BLOCKS), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(new.program, fh)
    if _is_jjp(dst.mod) and (new.cpp or new.program is not None):
        new.values.setdefault("code", new.fn[:-5])
        with open(os.path.join(scratch, new.values["code"] + ".cpp"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(new.cpp or "")
    elif new.cpp:
        with open(os.path.join(scratch, new.values["code"] + new.ext), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(new.cpp)
    video = new.values.get("video_mode", "")
    rows = f.run()
    new.values = _values(rows, f.repeats)
    if video:
        new.values["video_mode"] = video
        f.fix = [x for x in f.fix if not x.startswith("Nothing starts it")] if new.values.get("start") else f.fix
    if new.program is not None:
        if _is_jjp(dst.mod):
            BM = dst.mod.BM
            for msg in BM.problems(new.program, dst.mod.blocks_names(port, scratch)):
                f.todo(str(msg))
        codes = sorted({s for s in _strings(new.program) if _CODE.match(s)}) if f.new_game else []
        if codes:
            f.fix.append("Its blocks use %s, which %s a number: check what %s on %s."
                         % (_and(codes), "is only" if len(codes) == 1 else "are only", "it is" if len(codes) == 1
                            else "they are", dst.name))
    if new.cpp:
        f.fix.append("Its %s was written for %s: check the names it uses." % (LANGS[new.ext], src.name))
    return Fitted(new, f.left, f.fix)


# ============================================================================ into the title's folder
def _free_mode_name(home, name, taken=()):
    used = {str(m["name"]).strip().casefold() for m in home.mod.list_modes(home.label)} | set(taken)
    new, n = name, 2
    while new.strip().casefold() in used:
        new, n = "%s %d" % (name, n), n + 1
    return new


def install(home, fitted, fn="", name=""):
    """A fitted mode written into the title's folder, its rows last -> its file. *fn* puts it in that mode's place."""
    b, mod, label = fitted.bundle, home.mod, home.label
    folder = mod.title_dir(label)
    if not fn and len(mod.mode_files(label)) >= mod.MAX_MODES:
        raise ModeFileError("%s takes %d modes, and has them all. Delete one first." % (home.name, mod.MAX_MODES))
    values = collections.OrderedDict(b.values)
    values["name"] = name or b.name
    values.move_to_end("name", last=False)
    made = []

    def put(rel, write):
        path = title_modes._path(folder, rel)
        fresh = not os.path.exists(path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if fresh:
            made.append(path)
        write(path)

    def text(s):
        def write(path):
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(s)
        return write

    slug_dir, old = "", ""
    from ..plugins import mode_code
    try:
        old = mode_code.code_of(mod, label, fn) if fn and not _is_jjp(mod) else ""
        fn = fn or _helper(mod, "_next_file")(label, values["name"])
        for n, src in b.media.items():
            if not os.path.isfile(os.path.join(folder, n)):
                put(n, lambda p, src=src: shutil.copyfile(src, p))
        if b.video:
            slug = base = b.video[0]
            n = 2
            while os.path.exists(os.path.join(folder, slug)):
                slug, n = "%s_%d" % (base, n), n + 1
            slug_dir = os.path.join(folder, slug)
            for rel, src in b.video[1].items():
                put("%s/%s" % (slug, rel), lambda p, src=src: shutil.copyfile(src, p))
            values["video_mode"] = slug
        code = fn[:-5]
        if _is_jjp(mod) and (b.program is not None or b.cpp):
            code = values["code"] = mod._free_code(label, values["name"])
        elif b.cpp and b.program is None:
            code = values["code"] = mode_code.free_name(mod, label, values["name"])
        else:
            values.pop("code", None)
        if b.program is not None:
            put(code + BLOCKS, text(json.dumps(b.program, indent=1, ensure_ascii=False)))
        if _is_jjp(mod) and (b.program is not None or b.cpp):
            put(code + ".cpp", text(b.cpp or ""))
        elif b.cpp and b.program is None:
            put(code + b.ext, text(b.cpp))
        if b.notes:
            put(os.path.basename(mode_notes.notes_path(folder, fn)), text(b.notes))
        put(fn, lambda p: mod.write_mode(label, fn, values))
        if b.program is not None:
            mod.save_blocks(label, fn, mod.read_blocks(label, fn))
        if old:
            mode_code.drop(mod, label, old)                     # the code of the mode it took the place of
        return fn
    except BaseException as e:
        for p in reversed(made):
            try:
                os.unlink(p)
            except OSError:
                pass
        if slug_dir:
            shutil.rmtree(slug_dir, ignore_errors=True)
        if isinstance(e, OSError):
            raise ModeFileError("The mode could not be written: %s" % e)
        raise


class Result:
    """What a load or a copy did: *modes* ``[{"fn", "name", "left", "fix"}]``, *skipped* ``[(name, why)]``."""

    def __init__(self):
        self.modes, self.skipped, self.backup = [], [], ""


def copy_to(src, dst, fn, ffmpeg=None):
    """The mode *fn* of *src* on another title -> :class:`Result`."""
    res = Result()
    if src.cap == dst.cap and src.label == dst.label:
        raise ModeFileError("Pick another game. Duplicate makes a copy on this one.")
    b = read_bundle(src.mod, src.folder, fn)
    dst.mod.title_dir(dst.label)                                # the folder, as opening its page makes it
    with _scratch() as tmp:
        f = fit(src, dst, b, tmp, ffmpeg)
        name = _free_mode_name(dst, b.name)
        res.modes.append({"fn": install(dst, f, name=name), "name": name, "left": f.left, "fix": f.fix})
    return res


def backup(home, fns, settings=None):
    """The modes *fns* saved to a dated file in the title's own backups -> its path."""
    folder = os.path.join(home.mod.modes_root(), BACKUP_DIR, home.label)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "Before loading modes %s.zip" % time.strftime("%Y-%m-%d %H.%M.%S"))
    save_file(home, fns, path)
    return project_backups.settle(path, project_backups.keep_of(settings))["path"]


def load(home, opened, choices=None, ffmpeg=None, keep_backup=False, settings=None):
    """The file's modes into *home* -> :class:`Result`. *choices* ``{index: "skip" | "copy" | file to replace}``
    answers :func:`clashes`; a mode not in it goes in beside the others."""
    res, choices = Result(), dict(choices or {})
    mod, label = home.mod, home.label
    folder = mod.title_dir(label)
    replaced = [c for c in choices.values() if c not in ("skip", "copy")]
    if keep_backup and replaced:
        res.backup = backup(home, replaced, settings)
    with _scratch() as tmp:
        ready, taken = [], set()
        for i, b in enumerate(opened.bundles):
            how = choices.get(i, "")
            if how == "skip":
                continue
            d = os.path.join(tmp, str(i))
            os.makedirs(d)
            try:
                ready.append((b, how, fit(opened.home, home, b, d, ffmpeg, taken)))
            except ModeFileError as e:
                res.skipped.append((b.name, str(e)))
        moved = {}
        for b, how, f in ready:
            fn = how if how not in ("", "copy") else ""
            name = f.bundle.name if fn else _free_mode_name(home, f.bundle.name)
            try:
                new = _replace(home, fn, f, name) if fn else install(home, f, name=name)
            except ModeFileError as e:
                res.skipped.append((b.name, str(e)))
                continue
            moved[b.fn[:-5]] = new[:-5]
            res.modes.append({"fn": new, "name": name, "left": f.left, "fix": f.fix})
    _relink(home, [m["fn"] for m in res.modes], {a: b for a, b in moved.items() if a != b})
    groups = mode_groups.load(folder)
    placed = {m for g in groups for m in g["modes"]}
    for g in opened.groups:
        mine = [moved[m[:-5]] + ".mode" for m in g["modes"] if m.endswith(".mode") and m[:-5] in moved]
        mine = [m for m in mine if m not in placed]
        if mine:
            old = next((x for x in groups if x["name"].casefold() == g["name"].casefold()), None)
            if old:
                old["modes"] += mine
            else:
                groups.append({"name": g["name"], "modes": mine})
    if opened.groups:
        mode_groups.save(folder, groups)
    return res


def _replace(home, fn, fitted, name):
    """*fitted* in the place of the mode *fn*, which comes back when the write fails."""
    folder, mod = home.folder, home.mod
    old = read_bundle(mod, folder, fn)
    groups = mode_groups.load(folder)
    with _scratch() as keep:
        files = _files(old, folder)
        for rel, p in files.items():
            dst = title_modes._path(keep, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(p, dst)
        try:
            mod.delete_mode(home.label, fn)
            if old.video and os.path.isdir(os.path.join(folder, old.video[0])) and not any(
                    mod.read_mode(home.label, f).get("video_mode") == old.video[0] for f in mod.mode_files(home.label)):
                shutil.rmtree(os.path.join(folder, old.video[0]), ignore_errors=True)
            new = install(home, fitted, fn=fn, name=name)
        except BaseException:
            for rel in files:
                dst = title_modes._path(folder, rel)
                if not os.path.exists(dst):
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copyfile(title_modes._path(keep, rel), dst)
            mode_groups.save(folder, groups)
            raise
    mode_groups.save(folder, groups)
    return new


def _relink(home, fns, moved):
    """Modes that start or end one another (by file name) follow the names they were given here."""
    if not moved:
        return
    mod, label = home.mod, home.label
    for fn in fns:
        values = mod.read_mode(label, fn)
        new = collections.OrderedDict((k, v if k in ("name", "title", "code") else _swap(v, moved)) for k, v in values.items())
        if new != values:
            mod.write_mode(label, fn, new)
        if mod.mode_kind(label, fn) == "blocks":
            prog = mod.read_blocks(label, fn)
            again = _swap(prog, moved)
            if again != prog:
                mod.save_blocks(label, fn, again)


# ============================================================================ where a mode can go
def targets(home):
    """``[{"maker": cap, "titles": [{"label", "name"}]}]``: every other title whose modes run, this maker's first."""
    out = []
    for cap in [home.cap] + [c for c in staged_modes.MODULES if c != home.cap]:
        mod = staged_modes.module(cap)
        try:
            rows = [{"label": t["label"], "name": t.get("name") or t["label"]} for t in mod.titles()
                    if t.get("can_run") and not (cap == home.cap and t["label"] == home.label)]
        except Exception:                                   # noqa: BLE001 - one maker's reports missing: offer the rest
            continue
        if rows:
            out.append({"maker": cap, "titles": rows})
    return out


def offered(mfr):
    """Whether *mfr*'s modes can be saved, loaded and copied here (a Stern project has its own of all three)."""
    return bool(staged_modes.capability(mfr))


def summary(res, title, verb):
    """``{"head", "modes": [{"name", "left", "fix"}], "skipped"}`` for the page's result dialog."""
    n = len(res.modes)
    if n == 0:
        head = "Nothing was %s." % verb
    elif n == 1:
        head = "%s was %s to %s." % (res.modes[0]["name"], verb, title)
    else:
        head = "%d modes were %s to %s." % (n, verb, title)
    return {"head": head, "modes": [m for m in res.modes if m["left"] or m["fix"]],
            "skipped": [{"name": a, "why": w} for a, w in res.skipped], "backup": res.backup}
