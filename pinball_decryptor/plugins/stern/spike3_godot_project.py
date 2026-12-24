"""The Godot game of a Spike 3 card as a Godot editor project: Extract and
Write (PAD-2090).

Pokemon (LE and Pro) runs a Godot 4.4 game from a resource pack on the card
(:mod:`.spike3_godot`, PAD-1621, puts its pictures and clips out as PNGs and
clips).  Here the whole pack becomes a project the stock Godot editor opens:

* **Extract** dumps each pack and recovers it with GDRE Tools (installed in
  PAD-Runtime for the BoF tables) into ``godot_project/`` (one folder per
  pack under it when a card has several): scripts decompiled to ``.gd``,
  scenes to ``.tscn``, textures to PNGs, ``project.godot``.  Stern's build of
  Godot has two classes of its own (the ``VideoPlayerSpi`` node and the
  ``VideoStreamSpi`` clip); small editor stand-ins for them go in
  ``addons/pad_editor_standins/`` so the scripts that extend them parse and
  the scenes that preload clips open.  ``.pad/pack.json`` says which pack of
  the card the folder came from.  ``.godot`` (the editor's import cache, which
  GDRE fills) and ``.pad`` are dot folders, out of the checksum baseline.
* **Write** turns every project file that differs from that baseline back
  into what the pack holds for it: a script compiled to the game's bytecode
  (after a parse check, so a typo never reaches the card), a scene or
  resource to its binary form (with Stern-only parts the editor can't keep
  put back from the card's own copy), ``project.godot`` to
  ``project.binary``, a picture to its texture(s), any other file as it is.
  A new file is added to the pack with the remap or import record the game
  looks it up by.  Files deleted from the project stay in the pack.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import struct
import threading

from . import godot_pck as G

PROJECT_DIR = "godot_project"
META_DIR = ".pad"
META_FILE = "pack.json"
ORIGINAL_DIR = "original"
STANDIN_DIR = "addons/pad_editor_standins"
GDRE = "/opt/gdre_tools/gdre_tools.x86_64"
#: what a Write never puts into a pack: editor metadata, our own stand-ins
_SKIP_NAMES = {"gdre_export.log", "export_presets.cfg", "export_credentials.cfg",
               "icon.svg.import"}
_SKIP_EXTS = (".import", ".remap", ".uid", ".tmp", ".bak", "~")
_PICTURE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tga")
#: font files Godot's dynamic font importer takes (a .fontdata FontFile)
_FONT_EXTS = (".ttf", ".otf", ".woff", ".woff2", ".pfb", ".pfm")
_FONT_IMPORTER = "font_data_dynamic"
_TEXT_RES_EXTS = {".tscn": ".scn", ".tres": ".res"}
#: node and resource classes only Stern's build of Godot has
STERN_TYPES = ("VideoPlayerSpi", "VideoStreamSpi")

_STANDINS = {
    "video_player_spi.gd": '''\
@tool
class_name VideoPlayerSpi
extends VideoStreamPlayer
## Editor stand-in for the video player node built into Stern's game.  PAD
## added it so the game's scripts open in the stock Godot editor; it is never
## written back to the card, where the game's own class runs instead.
''',
    "video_stream_spi.gd": '''\
@tool
class_name VideoStreamSpi
extends VideoStream
## Editor stand-in for the clip type built into Stern's game.  PAD added it
## so the game's scenes and scripts open in the stock Godot editor; it is
## never written back to the card.
''',
    "mp4_loader.gd": '''\
@tool
class_name PadMp4Loader
extends ResourceFormatLoader
## Lets the stock Godot editor load the game's .mp4 clips (as an empty
## stand-in clip), so scenes and scripts that preload them open.  Never
## written back to the card.


func _get_recognized_extensions() -> PackedStringArray:
	return PackedStringArray(["mp4"])


func _handles_type(type: StringName) -> bool:
	return type == &"VideoStream" or type == &"VideoStreamSpi" or type == &"Resource"


func _get_resource_type(path: String) -> String:
	return "VideoStream" if path.get_extension().to_lower() == "mp4" else ""


func _load(path: String, _original_path: String, _sub_threads: bool, _cache_mode: int) -> Variant:
	var s := VideoStreamSpi.new()
	s.file = path
	return s
''',
}
_STANDIN_CLASSES = (("VideoPlayerSpi", "VideoStreamPlayer", "video_player_spi.gd"),
                    ("VideoStreamSpi", "VideoStream", "video_stream_spi.gd"),
                    ("PadMp4Loader", "ResourceFormatLoader", "mp4_loader.gd"))

#: what the stock editor writes out for a node of a class it doesn't have
#: (every one a default value)
_EDITOR_DEFAULTS = frozenset((
    '_import_path = NodePath("")', "unique_name_in_owner = false",
    "process_mode = 0", "process_priority = 0",
    "process_physics_priority = 0", "process_thread_group = 0",
    "physics_interpolation_mode = 0", "auto_translate_mode = 0",
    'editor_description = ""', "script = null"))

_CLASS_CACHE = ".godot/global_script_class_cache.cfg"
_REMAP_PATH_RE = re.compile(r'^path="res://([^"]+)"', re.M)
_IMPORT_PATH_RE = re.compile(r'^path(?:\.\w+)?="res://([^"]+)"', re.M)
_IMPORTER_RE = re.compile(r'^importer="([^"]+)"', re.M)
_UID_RE = re.compile(r'^uid="(uid://[^"]+)"', re.M)
_CLASS_NAME_RE = re.compile(r'^\s*class_name\s+(\w+)', re.M)
_EXTENDS_RE = re.compile(r'^\s*extends\s+(\w+)', re.M)


class ProjectError(G.PckError):
    """A project file that can't go back into the pack (the Write stops)."""


# --------------------------------------------------------------------------
# GDRE Tools (PAD-Runtime; natively on a Mac)
# --------------------------------------------------------------------------

#: where GDRE Tools is in the runner's Linux (:func:`gdre_missing` moves it
#: to the user's own copy on Linux when it fetched one there)
_gdre_dir = os.path.dirname(GDRE)
#: whether the runner has xvfb-run (PAD-Runtime and the BoF setup do)
_xvfb = True


def gdre_prefix():
    import sys
    if sys.platform == "darwin":
        from ...core import gdre_mac
        return gdre_mac.prefix()
    d = shlex.quote(_gdre_dir)
    # xvfb-run only where it is installed (:func:`gdre_missing` looks):
    # --headless needs no X server
    from ...core.gdre_linux import WSL_PATH
    return ((WSL_PATH if sys.platform == "win32" else "") +
            "DISPLAY= WAYLAND_DISPLAY= GODOT_SILENCE_ROOT_WARNING=1 "
            "LD_LIBRARY_PATH=%s %s%s/gdre_tools.x86_64 --headless "
            % (d, "xvfb-run -a " if _xvfb else "", d))


def _executor():
    """The app's Linux runner, in PAD-Runtime (whose GDRE Tools are the
    pinned ones) when it is installed, even before the app has looked."""
    import sys
    from ...core.executor import create_executor
    if sys.platform == "win32":
        from ...core import runtime
        try:
            if runtime.status()[0] == "unknown":
                runtime.status(refresh=True)
        except Exception:                                 # noqa: BLE001
            pass
    return create_executor()


def gdre_missing(executor, log=None):
    """Why GDRE Tools can't run here, or ``None`` when they can.  When the
    runner hasn't got them (a Spike-only setup: only the BoF prerequisites
    install them) the first call fetches the pinned release: on a Mac
    (:mod:`gdre_mac`), on Linux into the user's folder and in WSL into
    /opt/gdre_tools (:mod:`gdre_linux`)."""
    global _gdre_dir, _xvfb
    import sys
    if sys.platform == "darwin":
        from ...core import gdre_mac
        try:
            gdre_mac.ensure(log)
        except gdre_mac.GdreMacError as e:
            return str(e)
        return None
    from ...core import gdre_linux
    try:
        out = executor.run("test -x %s && echo yes || echo no; command -v "
                           "xvfb-run >/dev/null && echo xvfb || true" % GDRE,
                           timeout=120)
    except Exception as e:                                # noqa: BLE001
        return "the Linux runner didn't answer (%s)" % str(e).splitlines()[0]
    _xvfb = "xvfb" in (out or "")
    if "yes" in (out or ""):
        _gdre_dir = os.path.dirname(GDRE)
        return None
    try:
        if sys.platform.startswith("linux"):
            where = gdre_linux.home()
            if not gdre_linux.installed(where):
                gdre_linux.fetch(where, log)
            _gdre_dir = executor.to_exec_path(where)
            return None
        from ...core import pad_temp
        stage = pad_temp.mkdtemp(prefix="pad_gdre_")
        try:
            gdre_linux.install_into_runner(
                executor, gdre_linux.fetch(os.path.join(stage, "gdre"), log))
        finally:
            shutil.rmtree(stage, ignore_errors=True)
    except gdre_linux.GdreLinuxError as e:
        return str(e)
    except Exception as e:                                # noqa: BLE001
        return "GDRE Tools couldn't be put in place (%s)" % (
            str(e).splitlines()[0] if str(e) else type(e).__name__)
    _gdre_dir = os.path.dirname(GDRE)
    return None


def _until_stopped(cmd, stop):
    """*cmd* (a GDRE command) ended within half a second of the file *stop*
    (quoted) appearing: ending wsl.exe would leave GDRE running in Linux.
    Under xvfb-run only GDRE is ended, so that xvfb-run takes its X server
    away itself."""
    import sys
    end = ("pkill -KILL -P $p -f gdre_tools" if "xvfb-run " in cmd
           else "kill -KILL $p")
    head, rest = "{ %s & " % cmd, (
        "p=$!; while kill -0 $p 2>/dev/null; do "
        "if [ -e %s ]; then %s; fi; sleep 0.5; done; wait $p; }" % (stop, end))
    if sys.platform == "win32":
        # wsl.exe hands the line through a shell of its own, which would
        # put nothing in place of each variable
        rest = rest.replace("$", "\\$")
    return head + rest


def _gdre(executor, args, timeout=1800, stop=None):
    """Run GDRE with *args* (already quoted); its output.  The host file
    *stop*, once it is there, ends it early (a :class:`ProjectError`)."""
    from ...core.executor import CommandError
    cmd = gdre_prefix() + args + " 2>&1"
    if stop:
        cmd = _until_stopped(cmd, _q(executor, stop))
    try:
        return executor.run(cmd, timeout=timeout) or ""
    except CommandError as e:
        raise ProjectError("GDRE Tools failed (exit %s): %s"
                           % (e.returncode, _tail(e.output))) from None


def _tail(text, n=6):
    lines = [ln.strip() for ln in (text or "").replace("\r", "\n").splitlines()
             if ln.strip()]
    return " / ".join(lines[-n:])


def _q(executor, host_path):
    return shlex.quote(executor.to_exec_path(os.path.abspath(host_path)))


# --------------------------------------------------------------------------
# Extract
# --------------------------------------------------------------------------

def project_dir(output_dir, card_path, many):
    if not many:
        return os.path.join(output_dir, PROJECT_DIR)
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", card_path.strip("/"))
    return os.path.join(output_dir, PROJECT_DIR, stem)


def _dump(read, pack, dest, cancel):
    end = max([pack.file_base] + [e.offset + e.size for e in pack.entries])
    with open(dest, "wb") as f:
        pos = 0
        while pos < end:
            if cancel():
                return False
            n = min(8 << 20, end - pos)
            b = read(pos, n)
            if not b:
                break
            if pos == 0 and len(b) >= 32:
                # a pack cut out of a program (PAD-2125) may count its
                # file_base from the program's start; on its own it counts
                # from the pack's
                b = bytearray(b)
                struct.pack_into("<Q", b, 24, pack.file_base)
            f.write(b)
            pos += len(b)
    return True


def engine_version(pack):
    _fmt, major, minor, patch = pack.version()
    return "%d.%d.%d" % (major, minor, patch)


def extract_projects(packs, output_dir, log, progress=None, cancel=None,
                     executor=None, standins=True, origins=None):
    """Recover every pack of *packs* (``[(card path, read)]``) into a Godot
    project under ``godot_project/``.  The number of projects made.
    *standins* adds the editor stand-ins for Stern's own node types (Spike 3
    only); *origins* (``{card path: offset}``) is where a pack embedded in a
    program starts in it (PAD-2125)."""
    progress = progress or (lambda *a: None)
    cancel = cancel or (lambda: False)
    executor = executor or _executor() if packs else None
    dumped = _dump_all(packs, output_dir, log, cancel, executor, origins,
                       progress)
    return _recover_all(dumped, output_dir, log, cancel, executor, standins,
                        progress)


class ProjectRun:
    """The projects of dumped packs being recovered on a thread of its own:
    GDRE Tools takes most of a minute for Pokemon's and needs nothing of the
    card, so the rest of the extract goes on beside it (PAD-2325)."""

    def __init__(self, recover, stop_file):
        self._made, self._error = 0, None
        self._stop_file = stop_file

        def run():
            try:
                self._made = recover()
            except Exception as e:                        # noqa: BLE001
                self._error = e
        self._thread = threading.Thread(target=run, name="godot-project",
                                        daemon=True)
        self._thread.start()

    def finish(self):
        """End it if it still runs, and wait until nothing writes into the
        project folder any more."""
        while self._thread.is_alive():
            try:
                open(self._stop_file, "wb").close()
            except OSError:
                pass                    # its folder is gone: about to end
            self._thread.join(1.0)
        # a stop file made while the thread was taking its folder away kept
        # the folder
        shutil.rmtree(os.path.dirname(self._stop_file), ignore_errors=True)

    def result(self, progress=None, cancel=None):
        """The number of projects made, once they are; raises what went
        wrong.  *progress* is told what the wait is for; a *cancel* ends the
        wait and the work."""
        while self._thread.is_alive():
            if cancel and cancel():
                self.finish()
                return 0
            if progress:
                progress(0, 1, "Godot project: finishing")
            self._thread.join(1.0)
        if self._error is not None:
            raise self._error
        return self._made


def start_projects(packs, output_dir, log, progress=None, cancel=None,
                   executor=None):
    """:func:`extract_projects` for a card, not waited for: the packs are
    dumped here, on the caller's thread (the card reader is not safe on
    two), and recovered beside it.  A :class:`ProjectRun`, or ``None`` when
    there is nothing to recover or no GDRE Tools to do it with."""
    cancel = cancel or (lambda: False)
    executor = executor or _executor() if packs else None
    dumped = _dump_all(packs, output_dir, log, cancel, executor, None,
                       progress or (lambda *a: None))
    if not dumped:
        return None
    stop = os.path.join(_tmp_dir(output_dir), "stop")
    return ProjectRun(lambda: _recover_all(dumped, output_dir, log, cancel,
                                           executor, stop=stop), stop)


def _tmp_dir(output_dir):
    return os.path.join(output_dir, ".pad_godot_tmp")


def _dump_all(packs, output_dir, log, cancel, executor, origins, progress):
    """``[(card path, pack, its copy on disk, its project folder)]`` of
    *packs*; none when GDRE Tools is missing or the run was canceled."""
    if not packs:
        return []
    why = gdre_missing(executor, log)
    if why:
        log("Godot project left out: %s." % why, "warning")
        return []
    tmp = _tmp_dir(output_dir)
    os.makedirs(tmp, exist_ok=True)
    out = []
    try:
        for i, (card_path, read) in enumerate(packs):
            pack = G.parse(read, (origins or {}).get(card_path, 0))
            progress(i, len(packs), "Godot project: %s" % card_path)
            pck = os.path.join(tmp, "%d.pck" % i)
            if cancel() or not _dump(read, pack, pck, cancel):
                shutil.rmtree(tmp, ignore_errors=True)
                return []
            out.append((card_path, pack, pck,
                        project_dir(output_dir, card_path, len(packs) > 1)))
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return out


def _recover_all(dumped, output_dir, log, cancel, executor, standins=True,
                 progress=None, stop=None):
    """Recover each of :func:`_dump_all`'s packs in turn, and take the copies
    away again.  The number of projects made.  The file *stop* ends it early;
    a project it cut short is taken away."""
    made = 0
    if not dumped:
        return made
    try:
        for i, (card_path, pack, pck, dest) in enumerate(dumped):
            if cancel():
                break
            if progress:
                progress(i, len(dumped), "Godot project: %s" % card_path)
            log("Godot project: recovering %s (Godot %s, %d files)..."
                % (card_path, engine_version(pack), len(pack.entries)), "info")
            if os.path.isdir(dest):
                shutil.rmtree(dest)
            os.makedirs(dest, exist_ok=True)
            try:
                out = _gdre(executor, "--recover=%s --output=%s"
                            % (_q(executor, pck), _q(executor, dest)),
                            timeout=3600, stop=stop)
            except ProjectError:
                if stop and os.path.exists(stop):
                    shutil.rmtree(dest, ignore_errors=True)
                    break
                raise
            os.remove(pck)
            finish_project(dest, card_path, pack, standins=standins)
            stats = [ln.strip() for ln in out.splitlines()
                     if re.match(r"\s*(Successfully converted|Failed conversions|"
                                 r"Scripts not decompiled)", ln)]
            log("Godot project of %s in %s (%s). Open it with Godot %s."
                % (card_path, os.path.relpath(dest, output_dir).replace(os.sep, "/"),
                   "; ".join(s.replace("  ", "").replace(":", ": ").replace(":  ", ": ")
                             for s in stats) or "recovered",
                   engine_version(pack)), "info")
            made += 1
    finally:
        shutil.rmtree(_tmp_dir(output_dir), ignore_errors=True)
    return made


def finish_project(dest, card_path, pack, standins=True):
    """The PAD parts of a recovered project: ``.pad/pack.json``, the editor
    stand-ins and their entries in the editor's class cache (*standins*:
    only Stern's games have the node types they stand in for)."""
    meta = os.path.join(dest, META_DIR)
    os.makedirs(meta, exist_ok=True)
    log_file = os.path.join(dest, "gdre_export.log")
    if os.path.isfile(log_file):
        os.replace(log_file, os.path.join(meta, "gdre_export.log"))
    with open(os.path.join(meta, META_FILE), "w", encoding="utf-8",
              newline="\n") as f:
        json.dump({"pack": card_path, "engine": engine_version(pack)}, f,
                  indent=1)
    # the scenes as the card has them, for the repair a Write makes to one
    # the stock editor saved (:func:`repair_scene`)
    orig = os.path.join(meta, ORIGINAL_DIR)
    for root, dirs, files in os.walk(dest):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for fn in files:
            if os.path.splitext(fn)[1].lower() in _TEXT_RES_EXTS:
                src = os.path.join(root, fn)
                to = os.path.join(orig, os.path.relpath(src, dest))
                os.makedirs(os.path.dirname(to), exist_ok=True)
                shutil.copyfile(src, to)
                with open(src, encoding="utf-8") as f:
                    text = f.read()
                new = editor_clips(text)
                if new != text:
                    with open(src, "w", encoding="utf-8", newline="\n") as f:
                        f.write(new)
    if not standins:
        fresh_texture_imports(dest)
        return
    sdir = os.path.join(dest, *STANDIN_DIR.split("/"))
    os.makedirs(sdir, exist_ok=True)
    for name, text in _STANDINS.items():
        with open(os.path.join(sdir, name), "w", encoding="utf-8",
                  newline="\n") as f:
            f.write(text)
    fresh_texture_imports(dest)
    cache = os.path.join(dest, *_CLASS_CACHE.split("/"))
    try:
        with open(cache, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        text = "list=[]\n"
    for cls, base, name in _STANDIN_CLASSES:
        text = class_cache_set(text, cls, base, "res://%s/%s" % (STANDIN_DIR, name))
    os.makedirs(os.path.dirname(cache), exist_ok=True)
    with open(cache, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


#: Stern-only types the stock engine can't make, as the project has them:
#: (section, Stern type, stock base, stand-in script, its ext_resource id)
_EDITOR_TYPES = (
    ("sub_resource", "VideoStreamSpi", "VideoStream",
     "res://%s/video_stream_spi.gd" % STANDIN_DIR, "pad_video_stream_spi"),
    ("node", "VideoPlayerSpi", "VideoStreamPlayer",
     "res://%s/video_player_spi.gd" % STANDIN_DIR, "pad_video_player_spi"),
)


_TYPE_MARK = 'metadata/_pad_stern_type = "%s"'


def editor_clips(text):
    """Scene *text* with each Stern-only sub-resource or node (a
    ``VideoStreamSpi`` clip, a ``VideoPlayerSpi`` player: types only the
    game's engine has) made its stock base type running the stand-in
    script, so the stock engine loads and runs the scene instead of
    failing on it or leaving a placeholder.  A node that has a script of
    its own keeps it.  :func:`card_clips` undoes it on Write."""
    for sect, stern, base, script, ext_id in _EDITOR_TYPES:
        head = re.compile(r'^\[%s ([^\n]*?)type="%s"([^\n]*)\]\n'
                          r'((?:(?!\[)[^\n]*\n)*)' % (sect, stern), re.M)
        used = [False]

        def fix(m):
            body = m.group(3)
            mine = 'script = ExtResource("%s")\n' % ext_id
            if re.search(r'^script = null$', body, re.M):
                # GDRE writes every property out, an empty script too
                body = re.sub(r'^script = null\n', mine, body, count=1, flags=re.M)
                used[0] = True
            elif not re.search(r'^script = ', body, re.M):
                body = mine + body
                used[0] = True
            else:
                # its own script (one extending the stand-in): a mark says
                # what it was, for Write (the editor keeps metadata)
                core = body.rstrip("\n")
                body = core + ("\n" if core else "") + _TYPE_MARK % stern \
                    + "\n" * max(1, len(body) - len(core))
            return '[%s %stype="%s"%s]\n%s' % (sect, m.group(1), base,
                                               m.group(2), body)
        text = head.sub(fix, text)
        if not used[0]:
            continue
        ext = '[ext_resource type="Script" path="%s" id="%s"]\n' % (script, ext_id)
        last = None
        for last in re.finditer(r'^\[ext_resource [^\n]*\n', text, re.M):
            pass
        if last is not None:
            text = text[:last.end()] + ext + text[last.end():]
        else:
            first = re.search(r'^\[(sub_resource|node|resource)[ \]]', text, re.M)
            at = first.start() if first else len(text)
            text = text[:at] + ext + "\n" + text[at:]
    return text


def card_clips(text):
    """Scene *text* with the stand-ins of :func:`editor_clips` (as the
    editor saved them too: any ext id) back to Stern's own types, and the
    stand-in scripts' ext_resources gone.  A node gets back the
    ``script = null`` GDRE wrote for it."""
    for sect, stern, base, script, _ in _EDITOR_TYPES:
        text = re.sub(
            r'^\[%s ([^\n]*?)type="%s"([^\n]*)\]\n((?:(?!\[)[^\n]*\n)*?)'
            r'%s\n' % (sect, base, re.escape(_TYPE_MARK % stern)),
            lambda m: '[%s %stype="%s"%s]\n%s' % (
                sect, m.group(1), stern, m.group(2), m.group(3)),
            text, flags=re.M)
        ext = re.compile(r'^\[ext_resource [^\n]*path="%s"[^\n]*\]\n'
                         % re.escape(script), re.M)
        ids = [re.search(r'\bid="([^"]+)"', m.group(0)).group(1)
               for m in ext.finditer(text)]
        if not ids:
            continue
        text = ext.sub("", text)
        for i in ids:
            text = re.sub(
                r'^\[%s ([^\n]*?)type="%s"([^\n]*)\]\n((?:(?!\[)[^\n]*\n)*?)'
                r'script = ExtResource\("%s"\)\n' % (sect, base, re.escape(i)),
                lambda m: '[%s %stype="%s"%s]\n%s%s' % (
                    sect, m.group(1), stern, m.group(2), m.group(3),
                    # in the place of GDRE's null; first = added by Extract
                    "script = null\n" if sect == "node" and m.group(3)
                    else ""),
                text, flags=re.M)
    return text


_IMPORT_DROP = re.compile(r'^(path(\.\w+)?|metadata|dest_files)=')


def fresh_texture_imports(dest):
    """Make every picture of the project import again in the editor.

    The card's pictures were imported for the machine: each ``.import``
    points only at an ETC2 ``.ctex`` yet lists the desktop formats as done,
    so a desktop editor (no ETC2) keeps it and then can't load the texture:
    every ``preload`` of a PNG fails with "Could not preload resource"
    (PAD-2090).  Dropping the import's paths, ``metadata`` and
    ``dest_files`` and the stale ``.ctex``/``.md5`` makes the editor import
    each PNG anew on first open.  The uid and the [params] stay, so scenes
    and scripts keep their references and a picture keeps its settings.
    The number of imports reset."""
    imported = os.path.join(dest, ".godot", "imported")
    count = 0
    for root, dirs, files in os.walk(dest):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for fn in files:
            if not fn.endswith(".import"):
                continue
            path = os.path.join(root, fn)
            try:
                with open(path, encoding="utf-8") as f:
                    text = f.read()
            except (OSError, UnicodeDecodeError):
                continue
            if not re.search(r'^importer="texture"', text, re.M):
                continue
            kept, stale, skip = [], [], False
            for line in text.split("\n"):
                if skip:                    # the rest of a multi-line value
                    skip = not line.rstrip().endswith(("}", "]"))
                    continue
                if _IMPORT_DROP.match(line):
                    stale += re.findall(r'res://\.godot/imported/([^"]+)', line)
                    v = line.split("=", 1)[1].strip()
                    skip = v[:1] in "{[" and not v.endswith(("}", "]"))
                    continue
                kept.append(line)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(re.sub(r"\n{3,}", "\n\n", "\n".join(kept)))
            # and the editor's own name for them (file-md5 of its res path)
            src = "res://" + os.path.relpath(path[:-len(".import")], dest
                                             ).replace(os.sep, "/")
            own = "%s-%s" % (os.path.basename(src),
                             hashlib.md5(src.encode("utf-8")).hexdigest())
            if os.path.isdir(imported):
                stale += [n for n in os.listdir(imported)
                          if n.startswith(own + ".")]
            for name in stale:
                base = os.path.join(imported, name)
                md5 = re.sub(r"(\.\w+)?\.ctex$", ".md5", base)
                for p in (base, md5):
                    if os.path.isfile(p):
                        os.remove(p)
            count += 1
    return count


# --------------------------------------------------------------------------
# The editor's global class cache (text ConfigFile, one ``list=[...]``)
# --------------------------------------------------------------------------

def _class_block(cls, base, res_path):
    return ('{\n"base": &"%s",\n"class": &"%s",\n"icon": "",\n'
            '"is_abstract": false,\n"is_tool": false,\n'
            '"language": &"GDScript",\n"path": "%s"\n}' % (base, cls, res_path))


def class_cache_set(text, cls, base, res_path):
    """*text* (a class cache) with class *cls* at *res_path*, added or its
    entry replaced."""
    blocks = _class_blocks(text)
    blocks = [b for b in blocks if '"class": &"%s"' % cls not in b]
    blocks.append(_class_block(cls, base, res_path))
    return "list=[" + ", ".join(blocks) + "]\n"


def _class_blocks(text):
    m = re.search(r"list=\[(.*)\]", text, re.S)
    if not m:
        return []
    body, out, depth, start = m.group(1), [], 0, None
    instr = False
    for i, ch in enumerate(body):
        if ch == '"' and (i == 0 or body[i - 1] != "\\"):
            instr = not instr
        if instr:
            continue
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start is not None:
                out.append(body[start:i + 1])
    return out


# --------------------------------------------------------------------------
# Write: what changed
# --------------------------------------------------------------------------

def find_projects(assets_dir):
    """``[(project folder, card path, engine)]`` of the Extract's projects."""
    root = os.path.join(assets_dir, PROJECT_DIR)
    out = []
    for d in [root] + ([os.path.join(root, n) for n in sorted(os.listdir(root))]
                       if os.path.isdir(root) else []):
        meta = os.path.join(d, META_DIR, META_FILE)
        if os.path.isfile(meta):
            try:
                with open(meta, encoding="utf-8") as f:
                    m = json.load(f)
                out.append((d, m["pack"], m.get("engine") or "4.4.1"))
            except (OSError, ValueError, KeyError):
                continue
    return out


def skipped(rel):
    """Is project file *rel* one a Write never takes into the pack?"""
    parts = rel.split("/")
    if any(p.startswith(".") for p in parts):
        return True
    if rel == STANDIN_DIR or rel.startswith(STANDIN_DIR + "/"):
        return True
    name = parts[-1]
    return name in _SKIP_NAMES or name.lower().endswith(_SKIP_EXTS)


def changed(assets_dir, baseline, log=None):
    """``{card path: (project folder, engine, [(rel, file)])}`` for project
    files that differ from the Extract baseline or are new."""
    from .engine import _scan_md5
    out = {}
    for proj, card_path, engine in find_projects(assets_dir):
        items = []
        for root, dirs, files in os.walk(proj):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for fn in sorted(files):
                path = os.path.join(root, fn)
                rel = os.path.relpath(path, proj).replace(os.sep, "/")
                if skipped(rel):
                    continue
                key = os.path.relpath(path, assets_dir).replace(os.sep, "/")
                base = baseline.get(key)
                if base is not None and _scan_md5(assets_dir, path) == base:
                    continue
                items.append((rel, path))
        # PAD-2159: the Text tab's edits, laid over the files they change
        from . import godot_text
        items = godot_text.overlay(assets_dir, proj, items, log)
        if items:
            out[card_path] = (proj, engine, items)
    return out


# --------------------------------------------------------------------------
# Write: scene repair
# --------------------------------------------------------------------------

def _sections(text):
    """``[(header line, [body lines])]`` of a text scene (the lines before
    the first header under ``None``)."""
    out = [(None, [])]
    for line in text.split("\n"):
        if line.startswith("[") and line.rstrip().endswith("]") and \
                not line.startswith("[ "):
            out.append((line, []))
        else:
            out[-1][1].append(line)
    return out


def _attr(header, name):
    m = re.search(r'\b%s=("(?:[^"\\]|\\.)*"|\S+?)(?=[ \]])' % name, header or "")
    return m.group(1) if m else None


def _node_key(header):
    return (_attr(header, "name"), _attr(header, "parent"))


def repair_scene(edited, pristine):
    """*edited* (text of a scene the stock editor saved) with what the
    editor can't keep put back from *pristine* (the card's own copy): the
    Stern-only sub-resources it drops and the properties that use them, the
    Stern-only node and resource types, and the clip types of external
    resources.  Returns ``(text, [what was put back])``."""
    fixes = []
    p_secs = _sections(pristine)
    e_secs = _sections(edited)
    e_heads = [h for h, _ in e_secs if h]
    e_ids = {_attr(h, "id") for h in e_heads}
    # 1. the Stern-only sub-resources the editor dropped
    lost = {}
    for h, body in p_secs:
        if h and h.startswith("[sub_resource") and \
                _attr(h, "type") in ('"%s"' % t for t in STERN_TYPES) and \
                _attr(h, "id") not in e_ids:
            lost[_attr(h, "id").strip('"')] = (h, body)
    if lost:
        at = next((i for i, (h, _) in enumerate(e_secs)
                   if h and h.startswith("[node")), len(e_secs))
        add = [(h, list(body) if body and body[-1] == "" else list(body) + [""])
               for h, body in lost.values()]
        e_secs[at:at] = add
        fixes.append("%d clip resource(s)" % len(add))
    # 2. properties that used them, on the same node
    refs = {}
    for h, body in p_secs:
        if not (h and h.startswith("[node")):
            continue
        for line in body:
            m = re.match(r'^(\w[\w/]*) = SubResource\("([^"]+)"\)\s*$', line)
            if m and m.group(2) in lost:
                refs.setdefault(_node_key(h), []).append((m.group(1), line))
    n_props = 0
    for idx, (h, body) in enumerate(e_secs):
        if not (h and h.startswith("[node")):
            continue
        for prop, line in refs.get(_node_key(h), ()):
            if any(ln.startswith(prop + " = ") for ln in body):
                continue
            body.insert(0, line)
            n_props += 1
    if n_props:
        fixes.append("%d clip propert(ies)" % n_props)
    # 3. Stern-only types the editor turned into stock ones
    p_types = {}
    for h, _ in p_secs:
        if h and h.startswith("[node") and _attr(h, "type"):
            p_types[("node",) + _node_key(h)] = _attr(h, "type")
        elif h and h.startswith("[ext_resource") and _attr(h, "path"):
            p_types[("ext", _attr(h, "path"))] = _attr(h, "type")
    n_types = 0
    for idx, (h, body) in enumerate(e_secs):
        if not h:
            continue
        if h.startswith("[node"):
            want = p_types.get(("node",) + _node_key(h))
        elif h.startswith("[ext_resource"):
            want = p_types.get(("ext", _attr(h, "path")))
        else:
            continue
        have = _attr(h, "type")
        if want and have and want != have and want.strip('"') in STERN_TYPES:
            e_secs[idx] = (h.replace("type=%s" % have, "type=%s" % want, 1), body)
            n_types += 1
    if n_types:
        fixes.append("%d Stern-only type(s)" % n_types)
    # 4. the default values the editor writes out on a node it can't load
    p_props = {}
    for h, body in p_secs:
        if h and h.startswith("[node"):
            p_props[_node_key(h)] = {ln.split(" = ", 1)[0] for ln in body
                                     if " = " in ln}
    n_junk = 0
    for idx, (h, body) in enumerate(e_secs):
        if not (h and h.startswith("[node")) or \
                (_attr(h, "type") or "").strip('"') not in STERN_TYPES:
            continue
        keep = p_props.get(_node_key(h), set())
        new = [ln for ln in body
               if not (ln in _EDITOR_DEFAULTS and ln.split(" = ", 1)[0] not in keep)]
        n_junk += len(body) - len(new)
        e_secs[idx] = (h, new)
    lines = []
    for h, body in e_secs:
        if h is not None:
            lines.append(h)
        lines.extend(body)
    return "\n".join(lines), fixes


# --------------------------------------------------------------------------
# Write: the pack entries a project's changed files become
# --------------------------------------------------------------------------

class Build:
    """What a project's changes put into its pack."""

    def __init__(self):
        self.subs = {}          # entry: bytes (replaces)
        self.adds = {}          # entry: bytes (new)
        self.source = {}        # entry: project file it came from
        self.n_script = self.n_scene = self.n_picture = self.n_other = 0
        self.n_new = 0
        self.notes = []


def _read_entry(pack, read, path):
    e = pack.by_path.get(path)
    return read(e.offset, e.size) if e is not None else None


def _remap_target(pack, read, rel):
    data = _read_entry(pack, read, rel + ".remap")
    if data is None:
        return None
    m = _REMAP_PATH_RE.search(data.decode("utf-8", "replace"))
    return m.group(1) if m else None


def _exported_dir(pack):
    for e in pack.entries:
        m = re.match(r"(\.godot/exported/[^/]+)/", e.path)
        if m:
            return m.group(1)
    return ".godot/exported/pad"


def build(pack, read, proj, engine, items, work_dir, log, executor=None,
          cancel=None, lazy=False, cache_dir=None):
    """The :class:`Build` for *items* (``[(rel, file)]``) of project *proj*
    against *pack*.  Raises :class:`ProjectError` for a script that doesn't
    parse or a file that can't go in.  *lazy* (PAD-2166): its pictures are
    left as :class:`.godot_textures.Job` s for the caller to encode, once it
    knows which of two sources of the same texture goes in.  *cache_dir*: where
    what GDRE Tools made of each file is kept, so an unchanged one is not
    converted again (:func:`.godot_textures.cached`)."""
    from . import godot_textures as T
    cancel = cancel or (lambda: False)
    b = Build()
    os.makedirs(work_dir, exist_ok=True)
    need_gdre = any(os.path.splitext(rel)[1].lower()
                    in (".gd", ".tscn", ".tres") + _FONT_EXTS
                    or rel == "project.godot" for rel, _ in items)
    if need_gdre:
        executor = executor or _executor()
        why = gdre_missing(executor, log)
        if why:
            raise ProjectError("the project's changed scripts, scenes and fonts "
                               "need GDRE Tools, and %s" % why)
    class_text = None
    exported = _exported_dir(pack)
    check_scripts(executor, [(r, p) for r, p in items
                             if r.lower().endswith(".gd")],
                  os.path.join(work_dir, "check"), log)

    def conv(kind, rel, src, make, extra=""):
        # PAD-2166: one GDRE run per file; the same input gives the same bytes
        if not cache_dir:
            return make()
        return T.cached(cache_dir, "%s|%s|%s" % (proj, kind, rel),
                        "%s|%s|%s|%s" % (kind, engine, T.md5_of(src), extra), make)

    def put(entry, data, path, new=False):
        if entry in pack.by_path:
            b.subs[entry] = data
        else:
            b.adds[entry] = data
            new = True
        b.source[entry] = path
        return new

    for n, (rel, path) in enumerate(items):
        if cancel():
            return None
        stem, ext = os.path.splitext(rel)
        ext = ext.lower()
        stage = os.path.join(work_dir, "f%d" % n)
        os.makedirs(stage, exist_ok=True)
        if rel == "project.godot":
            put("project.binary", conv("bin", rel, path, lambda: _txt_to_bin(
                executor, path, stage, "project.binary"), "project.binary"), path)
            b.n_other += 1
            continue
        if ext == ".gd":
            target = _remap_target(pack, read, rel)
            if target is None and (rel in pack.by_path
                                   or not compiles_scripts(engine)):
                # the pack keeps this script as text (all of them before
                # Godot 4.3, whose GDRE has no compiler: PAD-2125)
                put(rel, open(path, "rb").read(), path)
            else:
                gdc = conv("gdc", rel, path,
                           lambda: compile_script(executor, path, stage,
                                                  engine))
                if target is None:
                    target = stem + ".gdc"
                    put(rel + ".remap", ('[remap]\n\npath="res://%s"\n'
                                         % target).encode(), path)
                    b.n_new += 1
                put(target, gdc, path)
            with open(path, encoding="utf-8", errors="replace") as f:
                src = f.read()
            cm, em = _CLASS_NAME_RE.search(src), _EXTENDS_RE.search(src)
            if cm:
                if class_text is None:
                    class_text = (_read_entry(pack, read, _CLASS_CACHE)
                                  or b"list=[]\n").decode("utf-8", "replace")
                class_text = class_cache_set(class_text, cm.group(1),
                                             em.group(1) if em else "RefCounted",
                                             "res://" + rel)
            b.n_script += 1
            continue
        if ext in _TEXT_RES_EXTS:
            target = _remap_target(pack, read, rel)
            with open(path, encoding="utf-8") as f:
                text = card_clips(f.read())
            if target is not None:
                pristine = None
                keep = os.path.join(proj, META_DIR, ORIGINAL_DIR, *rel.split("/"))
                try:
                    with open(keep, encoding="utf-8") as f:
                        pristine = f.read()
                except OSError:
                    pass
                if pristine:
                    text, fixes = repair_scene(text, pristine)
                    if fixes:
                        log("Godot project: %s: put back %s the Godot editor "
                            "doesn't keep." % (rel, ", ".join(fixes)), "info")
                else:
                    log("Godot project: %s: no copy of the card's own scene "
                        "(Extract again to get one), so Stern-only parts the "
                        "Godot editor drops (a video player's clip) aren't put "
                        "back." % rel, "warning")
            src = os.path.join(stage, "src_" + os.path.basename(rel))
            with open(src, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            if target is None:
                target = "%s/export-%s-%s%s" % (
                    exported, hashlib.md5(("res://" + rel).encode()).hexdigest(),
                    os.path.basename(stem), _TEXT_RES_EXTS[ext])
                put(rel + ".remap", ('[remap]\n\npath="res://%s"\n'
                                     % target).encode(), path)
                b.n_new += 1
            put(target, conv("bin", rel, src, lambda: _txt_to_bin(
                executor, src, stage, os.path.basename(target)),
                os.path.basename(target)), path)
            b.n_scene += 1
            continue
        imp = _read_entry(pack, read, rel + ".import")
        if imp is not None:
            text = imp.decode("utf-8", "replace")
            importer = (_IMPORTER_RE.search(text) or [None, ""])[1]
            dests = [p for p in _IMPORT_PATH_RE.findall(text) if p in pack.by_path]
            if importer == _FONT_IMPORTER and dests:
                for d in dests:
                    orig = _read_entry(pack, read, d)
                    put(d, conv("font", rel + "|" + d, path,
                                lambda: build_font(executor, path, stage, orig),
                                hashlib.md5(orig).hexdigest()), path)
                b.n_other += 1
                continue
            if importer != "texture" or not dests:
                b.notes.append(rel)
                log("Godot project: %s left out: PAD can't rebuild a %s import "
                    "yet." % (rel, importer or "non-picture"), "warning")
                continue
            for d in dests:
                e = pack.by_path[d]
                put(d, T.Job(path, d, orig=lambda e=e: read(e.offset, e.size),
                             orig_md5=e.md5), path)
            b.n_picture += 1
            continue
        if rel in pack.by_path:
            put(rel, open(path, "rb").read(), path)
            b.n_other += 1
            continue
        if ext in _PICTURE_EXTS:
            uid = _own_uid(path)
            ctex = ".godot/imported/%s-%s.ctex" % (
                os.path.basename(rel),
                hashlib.md5(("res://" + rel).encode()).hexdigest())
            put(ctex, T.Job(path, ctex), path)
            put(rel + ".import", (
                '[remap]\n\nimporter="texture"\ntype="CompressedTexture2D"\n'
                + ('uid="%s"\n' % uid if uid else "")
                + 'path="res://%s"\n' % ctex).encode(), path)
            b.n_picture += 1
            b.n_new += 1
            continue
        if ext in _FONT_EXTS:
            # a new font: the FontFile Godot's importer would make of it
            fontdata = ".godot/imported/%s-%s.fontdata" % (
                os.path.basename(rel),
                hashlib.md5(("res://" + rel).encode()).hexdigest())
            put(fontdata, conv("font", rel, path,
                               lambda: build_font(executor, path, stage, None),
                               "new"), path)
            put(rel + ".import", (
                '[remap]\n\nimporter="%s"\ntype="FontFile"\n' % _FONT_IMPORTER
                + ('uid="%s"\n' % _own_uid(path) if _own_uid(path) else "")
                + 'path="res://%s"\n' % fontdata).encode(), path)
            b.n_other += 1
            b.n_new += 1
            continue
        put(rel, open(path, "rb").read(), path)
        b.n_other += 1
        b.n_new += 1
    if class_text is not None:
        put(_CLASS_CACHE, class_text.encode("utf-8"), proj)
    if not lazy:
        jobs = [v for d in (b.subs, b.adds) for v in d.values()
                if isinstance(v, T.Job)]
        if not T.encode(jobs, cancel=cancel):
            return None
        for d in (b.subs, b.adds):
            for k, v in d.items():
                if isinstance(v, T.Job):
                    d[k] = v.data
    return b


def _own_uid(path):
    """The uid the Godot editor gave new file *path* (its own .import), or None."""
    try:
        with open(path + ".import", encoding="utf-8", errors="replace") as f:
            m = _UID_RE.search(f.read())
    except OSError:
        return None
    return m.group(1) if m else None


#: GDRE (``-s``) makes a font's FontFile as Godot's font importer does: the
#: card's own one with the new font in it (its import settings kept), or a
#: fresh one for a new font
_FONT_MAKER = """extends SceneTree
func _init():
\tvar a := OS.get_cmdline_user_args()
\tvar f: FontFile
\tif a.size() > 2:
\t\tf = ResourceLoader.load(a[2], "", ResourceLoader.CACHE_MODE_IGNORE)
\telse:
\t\tf = FontFile.new()
\tif f == null:
\t\tprinterr("PADFONT-END 1")
\t\tquit()
\t\treturn
\tf.data = FileAccess.get_file_as_bytes(a[0])
\tprinterr("PADFONT-NAME ", f.get_font_name())
\tprinterr("PADFONT-END ", ResourceSaver.save(f, a[1]))
\tquit()
"""


def build_font(executor, path, stage, original):
    """The .fontdata of font file *path*: *original* (the card's own .fontdata
    bytes) with the new font in it, or a fresh FontFile when None."""
    work = os.path.join(stage, "font")
    os.makedirs(work, exist_ok=True)
    maker = os.path.join(work, "pad_font.gd")
    with open(maker, "w", encoding="utf-8", newline="\n") as f:
        f.write(_FONT_MAKER)
    src = os.path.join(work, "new" + os.path.splitext(path)[1].lower())
    shutil.copyfile(path, src)
    out = os.path.join(work, "out.res")      # the binary saver, as .fontdata is
    args = [src, out]
    if original is not None:
        orig = os.path.join(work, "orig.res")
        with open(orig, "wb") as f:
            f.write(original)
        args.append(orig)
    got = _gdre(executor, "-s %s -- %s" % (_q(executor, maker), " ".join(
        _q(executor, a) for a in args)), timeout=600)
    if "PADFONT-END 0" not in got or not os.path.isfile(out):
        raise ProjectError("GDRE Tools didn't make a font of %s: %s"
                           % (os.path.basename(path), _tail(got, 3)))
    with open(out, "rb") as f:
        return f.read()


#: the GDScript checker GDRE runs (``-s``): each script's errors between
#: markers on stderr, where Godot prints them
_CHECKER = """extends SceneTree
func _init():
\tfor a in OS.get_cmdline_user_args():
\t\tprinterr("PADCHECK-BEGIN ", a)
\t\tvar s := GDScript.new()
\t\ts.source_code = FileAccess.get_file_as_string(a)
\t\tvar err := s.reload()
\t\tprinterr("PADCHECK-END ", err)
\tquit()
"""
#: errors that only say the script uses the rest of the game (an autoload, a
#: class, a resource) the lone checker can't see; Godot looks for those only
#: once a script has parsed, so one of these means the syntax is good
_CONTEXT_RE = re.compile(
    r"not declared in the current scope|Could not find (?:type|base class)|"
    r"Could not resolve|Preload file|does not exist|Could not preload|"
    r"is not a valid type|Cannot find|not found", re.I)


def script_errors(output):
    """``{script file: [error, ...]}`` from the checker's *output*, for the
    scripts whose errors are real ones (a typo, a wrong type)."""
    out, cur, errs = {}, None, []
    for ln in (output or "").replace("\r", "\n").splitlines():
        ln = ln.strip()
        if ln.startswith("PADCHECK-BEGIN "):
            cur, errs = ln[len("PADCHECK-BEGIN "):], []
        elif ln.startswith("PADCHECK-END ") and cur is not None:
            if ln.split()[-1] != "0" and errs and \
                    not any(_CONTEXT_RE.search(e) for e in errs):
                out[cur] = errs
            cur = None
        elif cur is not None and "SCRIPT ERROR:" in ln:
            errs.append(ln.split("SCRIPT ERROR:", 1)[1].strip()
                        .replace("Parse Error: ", ""))
    return out


def check_scripts(executor, scripts, stage, log=None):
    """Raise :class:`ProjectError` when one of *scripts* (``[(rel, file)]``)
    has an error."""
    if not scripts:
        return
    os.makedirs(stage, exist_ok=True)
    checker = os.path.join(stage, "pad_check.gd")
    with open(checker, "w", encoding="utf-8", newline="\n") as f:
        f.write(_CHECKER)
    # a hundred at a time: Windows takes no command line over 32,767 characters
    out = "\n".join(_gdre(executor, "-s %s -- %s" % (
        _q(executor, checker),
        " ".join(_q(executor, p) for _r, p in scripts[i:i + 100])), timeout=600)
        for i in range(0, len(scripts), 100))
    if "PADCHECK-END" not in out:
        if log:
            log("Godot project: these GDRE Tools can't check scripts, so %d "
                "changed script(s) go in unchecked." % len(scripts), "warning")
        return
    bad = script_errors(out)
    if bad:
        rel_of = {executor.to_exec_path(os.path.abspath(p)): r for r, p in scripts}
        detail = "; ".join("%s: %s" % (rel_of.get(k, os.path.basename(k)), v[0])
                           for k, v in sorted(bad.items()))
        raise ProjectError("the Godot project's script(s) have an error, so "
                           "nothing was written. %s" % detail)


def compiles_scripts(engine):
    """Whether Godot *engine* ("4.1.2") exports GDScript compiled: from
    4.3 on.  Before it, packs keep the scripts as text."""
    try:
        v = tuple(int(x) for x in str(engine).split(".")[:2])
    except ValueError:
        return True
    return v >= (4, 3)


def compile_script(executor, path, stage, engine):
    """The game's bytecode (.gdc) of GDScript file *path*."""
    src = os.path.join(stage, "src")
    out = os.path.join(stage, "gdc")
    os.makedirs(src, exist_ok=True)
    os.makedirs(out, exist_ok=True)
    one = os.path.join(src, os.path.basename(path))
    shutil.copyfile(path, one)
    _gdre(executor, "--compile=%s --bytecode=%s --output=%s"
          % (_q(executor, one), shlex.quote(engine), _q(executor, out)), timeout=600)
    got = [f for f in os.listdir(out) if f.endswith(".gdc")]
    if len(got) != 1:
        raise ProjectError("GDRE Tools didn't compile %s" % os.path.basename(path))
    with open(os.path.join(out, got[0]), "rb") as f:
        return f.read()


def _txt_to_bin(executor, path, stage, want_name):
    """The binary form of text scene/resource (or project.godot) *path*."""
    out = os.path.join(stage, "bin")
    os.makedirs(out, exist_ok=True)
    if os.path.basename(path) == "project.godot":
        # GDRE takes an argument named project.godot for a project to open
        staged = os.path.join(stage, "project_settings.godot")
        shutil.copyfile(path, staged)
        path = staged
    before = set(os.listdir(out))
    _gdre(executor, "--txt-to-bin=%s --output=%s"
          % (_q(executor, path), _q(executor, out)), timeout=600)
    got = [f for f in os.listdir(out) if f not in before]
    if len(got) != 1:
        raise ProjectError("GDRE Tools didn't convert %s" % os.path.basename(path))
    with open(os.path.join(out, got[0]), "rb") as f:
        return f.read()
