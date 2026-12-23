"""See it in the game on the makers whose games cannot be asked for one of their own assets (PAD-2289).

A Stern Spike 2 game takes a request for one sound or clip (``plugins/stern/see_in_game.py``). The other
makers' games do not, but the app's custom modes play in all of them: so the project's file is put in a
folder with one small mode that plays it when a ball starts, and the stock game runs with that folder in
the maker's Emulate tab, as the Modes tab's Try it runs a mode.

:data:`MAKERS` has one adapter per maker, :func:`plan` finds the game and says why not, and
:func:`prepare` makes the folder. No UI here; the run is ``webui/see_over_game.py``.
"""
import json
import os
import random
import re
import shutil
import string
import subprocess

from ..core import see_in_game as SIG

#: the mode-file key and the checker's kind of file, per kind of asset
KEYS = {SIG.AUDIO: ("sound_start", "sound_file"), SIG.IMAGE: ("picture", "picture_file"),
        SIG.VIDEO: ("video", "video_file")}
#: how long the mode runs: the asset and a little, between these
SHORTEST_S, LONGEST_S, PICTURE_S = 15, 180, 30

NO_SOURCE = "The app does not know which game file this project came from. Extract it again, then retry."
SOURCE_GONE = "The game file this project came from is not on this computer: %s"
NO_PORT = "The app cannot run its own modes in %s yet, so it has no way to play this over the game."
CANNOT = {
    SIG.AUDIO: "%s only plays the sounds on its own card, so the app has no way to play this over the game.",
    SIG.VIDEO: "%s only shows its own clips, so the app has no way to play this over the game.",
    SIG.IMAGE: "%s only shows its own pictures, so the app has no way to show this over the game.",
}
NO_DISK = "Pick the machine's disk image on this tab first, then click See it in the game again."
NOT_READ = "%s could not be read, so there is nothing to play."


class Cannot(Exception):
    """This asset cannot be shown in this game; the text is what the app says."""


class _Maker:
    """One maker: its modes module, how its folder is staged and how its Emulate tab is started."""
    service = ""                         # the Emulate tab's service
    says_sound = False                   # its runtime logs that a mode's own sound went out
    says_clip = False                    # ... and that its clip was started

    def __init__(self, key):
        self.key = key

    def cm(self):
        import importlib
        return importlib.import_module("pinball_decryptor.plugins.%s.custom_modes" % self.key)

    def label(self, project, source):
        """The port report of the project's game, or ""."""
        return self.cm().label_for_card(source)

    def port(self, label):
        return self.cm().load_port(label) or {}

    def name(self, label):
        return self.cm().display_name(label)

    def exts(self, port, media):
        """The file endings this game's runtime plays; () when it cannot at all."""
        return self.cm().ms().media_exts(port, media)

    def check(self, d, port):
        return self.cm().mk().check(d, port)[1]

    def write(self, d, name, p, fn, seconds):
        """The mode in *d*, beside its file *fn*."""
        for fn2, text in (("title.cfg", ""), ("1_see.mode", mode_text(name, p.kind, fn, seconds))):
            with open(os.path.join(d, fn2), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)

    def stage(self, d, out, port, source, run):
        """*d* made into what the Emulate tab's start takes -> that."""
        return self.cm().mk().stage(d, out, port)

    def needs(self, emu):
        """What the Emulate tab still has to be given before it can start; "" when nothing."""
        return ""

    def launch(self, emu, source, staged):
        raise NotImplementedError


class _Bof(_Maker):
    service = "emulate_bof"

    def launch(self, emu, source, staged):
        return emu.launch_fun(source, pad_dir=staged)


class _Pb(_Maker):
    service = "emulate_pb"

    def stage(self, d, out, port, source, run):
        shutil.rmtree(out, ignore_errors=True)
        self.cm().mk().build_cfg(d, port, out)
        return out

    def launch(self, emu, source, staged):
        return emu.launch_file(source, vm_dir=staged)


class _Spooky(_Maker):
    service = "emulate_spooky"

    def label(self, project, source):
        return self.cm().label_for_card(source) or self.cm().label_for_extract(project)

    def exts(self, port, media):
        return self.cm().mk().media_exts(port, media)

    def check(self, d, port):
        return self.cm().mk().check_modes(d, port)[1]

    def stage(self, d, out, port, source, run):
        return self.cm().mk().stage(d, out, port, source)

    def launch(self, emu, source, staged):
        return emu.launch_file(source, pad_overlay=staged)


class _Proc(_Spooky):
    """American Pinball and Dutch Pinball: Spooky's P-ROC runtime."""

    def __init__(self, key):
        super().__init__(key)
        self.service = "emulate_" + key

    def cm(self):
        from . import proc_modes
        return proc_modes.maker(self.key)

    def label(self, project, source):
        return self.cm().label_for_card(source)

    def needs(self, emu):
        return NO_DISK if self.key == "dp" and not emu.img_path() else ""

    def exts(self, port, media):
        if port.get("screen") == "apiav" and media != "sound_file":
            return ()
        return self.cm().mk().ms().media_exts(port, media)

    def check(self, d, port):
        return self.cm().mk().check(d, port)[1]

    def launch(self, emu, source, staged):
        start = emu.launch_pkg if self.key == "ap" else emu.launch_update
        return start(source, pad_overlay=staged)


class _Jjp(_Maker):
    service = "emulate_jjp"

    def port(self, label):
        port = super().port(label)
        return port if port.get("can_run_modes") else {}

    def exts(self, port, media):
        return self.cm().mk().MEDIA_EXTS[media]

    def check(self, d, port):
        return self.cm().mk().check_modes(d, port)[1]

    def stage(self, d, out, port, source, run):
        """``(runtime, folder)``: the runtime is built against the ISO's own system, once per ISO."""
        cm = self.cm()
        runtime = cm.runtime_path(source)
        if not os.path.isfile(runtime):
            from ..webui import multiboot_core as MC
            os.makedirs(os.path.dirname(runtime), exist_ok=True)
            argv = MC.root_command(cm.runtime_args(source, runtime, MC.wsl))
            rc, text = run(argv([]) if callable(argv) else argv)
            if rc != 0 or not os.path.isfile(runtime):
                lines = [ln for ln in text.splitlines() if ln.strip()]
                refused = [ln[len("refused:"):].strip() for ln in lines if ln.startswith("refused:")]
                raise Cannot("The part that plays modes in this game could not be built: %s"
                             % (refused or lines or ["no answer"])[-1])
        return runtime, d

    def launch(self, emu, source, staged):
        return emu.launch_iso(source, modes=staged)


class _Spike3(_Maker):
    """Stern Spike 3: the folder is a small project of its own with one mode in it, made from the same card,
    and it runs as the Modes tab's Try it runs one (plugins/stern/spike3_modes.py)."""
    service = "emulate"
    says_sound = says_clip = True
    SLUG = "see"
    #: how far into the ball a clip plays, in seconds. Pokemon starts a clip of its own on the same screen right
    #: after the ball starts, and a clip started with the ball was off the screen after a tenth of a second.
    CLIP_AFTER_S = 5
    #: the part of a title's profile that says a mode there cannot carry the kind
    PARTS = {"video_file": "clip", "picture_file": "screen"}

    def cm(self):
        from .stern import mode_project
        return mode_project

    def label(self, project, source):
        prof = self.cm().project_profile(project, probe=True)[1]
        return prof.key if prof is not None else ""

    def port(self, label):
        return {"profile": self.cm().profile(label)}

    def name(self, label):
        return self.cm().profile(label).label

    def exts(self, port, media):
        if self.PARTS.get(media) in dict(port["profile"].cannot):
            return ()
        return {"sound_file": ("wav",), "picture_file": ("png",), "video_file": ("mp4", "mov", "mkv")}[media]

    def write(self, d, name, p, fn, seconds):
        mp = self.cm()
        spec = mp.blank_spec(mp.profile(p.label), name=name)
        spec.starts_on = "event ball_start"
        spec.seconds, spec.countdown, spec.game_modes = seconds, False, "stack"
        if p.kind == SIG.AUDIO:
            spec.sound_start = fn
            from .stern.spike3_modes import ANY_CALL
            with open(os.path.join(d, ANY_CALL), "w", encoding="utf-8") as f:
                f.write("One run in the emulator: any call of the game may carry the sound.\n")
        elif p.kind == SIG.IMAGE:
            spec.screen_art = fn
        else:
            # the mode's last act, with no screen of its own over the footage
            spec.clip, spec.clip_file, spec.clip_when = "file", fn, "end"
            spec.seconds, spec.screen = self.CLIP_AFTER_S, False
        mp.save(d, self.SLUG, spec)
        os.replace(os.path.join(d, fn), os.path.join(mp.mode_folder(d, self.SLUG), fn))
        from ..core.extract_source import read_extract_source
        with open(os.path.join(d, ".extract_source.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(read_extract_source(p.project), f)

    def check(self, d, port):
        folder = self.cm().mode_folder(d, self.SLUG)
        return self.cm().validate(self.cm().load(os.path.join(folder, self.cm().MODE_FILE)), folder)

    def stage(self, d, out, port, source, run):
        return d

    def launch(self, emu, source, staged):
        from ..webui.modes_tryit import run_spike3_project
        emu.emulate_card_var.set(source)
        # known for a Spike 3 card already: started on its rig at once, not after the card's own probe
        emu._spike3_probed, emu._spike3, emu._spike3_why = emu._card(), True, ""
        return run_spike3_project(emu.window, staged, walk_setup=True)


MAKERS = {m.key: m for m in (_Bof("bof"), _Pb("pb"), _Spooky("spooky"), _Proc("ap"), _Proc("dp"), _Jjp("jjp"),
                             _Spike3("spike3"))}


class Plan(SIG.Plan):
    """An :class:`SIG.Plan` with what the over-a-game run needs."""
    maker = None
    source = ""
    label = ""
    project = ""
    exts = ()

    @property
    def target(self):
        return self.targets[0]


def plan(key, project, kind, rel):
    """What the app can do for *rel* of *project* on maker *key*'s games."""
    from ..core.extract_source import read_extract_source
    m = MAKERS[key]
    p = Plan(kind, rel, os.path.splitext(os.path.basename(rel))[0])
    p.maker = m
    p.project = project
    p.source = (read_extract_source(project) or {}).get("input_path") or ""
    if not p.source:
        p.why = NO_SOURCE
        return p
    if not os.path.isfile(p.source):
        p.why = SOURCE_GONE % p.source
        return p
    p.label = m.label(project, p.source) or ""
    port = m.port(p.label) if p.label else {}
    if not port:
        p.why = NO_PORT % (m.name(p.label) if p.label else os.path.basename(p.source))
        return p
    p.exts = tuple(m.exts(port, KEYS[kind][1]))
    if not p.exts:
        p.why = CANNOT[kind] % m.name(p.label)
        return p
    p.targets = [SIG.Target(SIG.OVER_GAME, p.name)]
    return p


def mode_name(name, rng=random):
    """The mode's name: the asset's, in letters every game's font has, and two letters of its own, so an
    older run's log is never taken for this one's."""
    words = " ".join(re.findall(r"[A-Za-z0-9]+", name)).upper()[:18].strip() or "ASSET"
    return "%s %s" % (words, "".join(rng.choice(string.ascii_uppercase) for _ in range(2)))


def mode_text(name, kind, fn, seconds):
    return "\n".join(("name = %s" % name, "start_on = ball_start", "seconds = %d" % seconds,
                      "%s = %s" % (KEYS[kind][0], fn))) + "\n"


def seconds_for(kind, path):
    if kind == SIG.IMAGE:
        return PICTURE_S
    from ..core import audio, video
    try:
        n = (audio.probe_duration if kind == SIG.AUDIO else video.probe_video_duration)(path) or 0
    except Exception:                                    # noqa: BLE001 - a length is a nicety
        n = 0
    return int(max(SHORTEST_S, min(LONGEST_S, float(n) + 3)))


def _convert(kind, src, dst):
    """*src* written as *dst*'s kind of file, at its own size and rate."""
    from ..core import audio, image, video
    if kind == SIG.AUDIO:
        return audio.transcode_to(src, dst, audio.detect_audio_info(src))
    if kind == SIG.IMAGE:
        return image.transcode_image_to(src, dst, image.detect_image_info(src), keep_size=True)[0]
    return video.transcode_video_to(src, dst, video.detect_video_info(src))[0]


def write_mode(p, src, d):
    """The one-mode folder *d* that plays *src* -> the mode's name."""
    if not os.path.isfile(src) or not os.path.getsize(src):
        raise Cannot(NOT_READ % p.name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    ext = os.path.splitext(src)[1].lower().lstrip(".")
    fn = "asset." + (ext if ext in p.exts else p.exts[0])
    dst = os.path.join(d, fn)
    if ext in p.exts:
        shutil.copyfile(src, dst)
    elif not _convert(p.kind, src, dst) or not os.path.isfile(dst):
        raise Cannot(NOT_READ % p.name)
    name = mode_name(p.name)
    p.maker.write(d, name, p, fn, seconds_for(p.kind, dst))
    return name


def run_quiet(argv):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    r = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       creationflags=flags)
    return r.returncode, r.stdout.decode("utf-8", "replace")


def prepare(p, src, base, run=run_quiet):
    """*src* staged to play over *p*'s game, in *base* -> ``(mode name, what launch takes)``."""
    d = os.path.join(base, p.maker.key, "modes")
    port = p.maker.port(p.label)
    name = write_mode(p, src, d)
    problems = p.maker.check(d, port)
    if problems:
        raise Cannot("%s could not be put in the game: %s" % (p.name, problems[0].split(": ", 1)[-1]))
    return name, p.maker.stage(d, os.path.join(base, p.maker.key, "pad"), port, p.source, run)
