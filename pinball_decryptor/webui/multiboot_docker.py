"""Running the Multi-boot tab's steps on macOS, inside a Linux container.

The tab's tools are Linux tools.  Windows runs them in WSL Ubuntu and Linux
runs them natively; macOS has no losetup, no ext4 in the kernel and no
partclone, so ``sudo`` was never the problem there and granting root would
only have moved the failure from "sudo: a password is required" to
"missing tool(s)" (PAD-192).

So macOS gets the same thing the other two have: a Linux with the tools in
it.  The JJP plugin already proves the shape - it runs a ``--privileged``
container on macOS for Direct-SSD extracts - but its image cannot serve this
tab, for one specific reason worth writing down:

    THE MENU PROGRAM IS A GLIBC LINK.  ensurejjpselect.sh compiles jjpselect
    against the card's own libraries with ``-nostdlib -nostartfiles``, the
    host gcc's ``crt1.o``/``crti.o``/``crtbegin.o`` and
    ``$(CC) -print-file-name=libc_nonshared.a``.  ``libc_nonshared.a`` is a
    glibc artefact that musl does not have at all, and musl's crt files are
    the wrong ABI for the card's ``libc.so.6``.  The JJP image is Alpine, so
    ``apk add gcc make`` would NOT fix it - and a writing run hard-fails when
    that compile fails (ensurejjpselect.sh, ``[ "$PREVIEW" = "1" ] || fail``).

This image is therefore Debian, carrying the JJP row of
``installer/install_prerequisites_linux.sh`` - including the ``gcc`` +
``libc6-dev`` pair that file already calls out, because gcc only
*recommends* libc6-dev and the compile needs its headers and crt files.
That makes the container the same kind of Linux the Windows path gets from
WSL Ubuntu, which is the whole idea.

AND IT IS AN X86-64 LINUX, ALWAYS (PAD-193).  A Mac with Apple silicon
builds and runs an image for its OWN architecture unless it is told
otherwise, and an arm64 Debian is the one Linux this tab cannot use:

  * the menu program is a NATIVE x86-64 link (the Makefile's ``PLATFORM=jjp``
    row hardcodes ``CC = gcc``) against the CARD's own
    ``usr/lib/x86_64-linux-gnu``, so an aarch64 gcc fails the link with a
    page of ``ld: skipping incompatible ... libc.so.6``;
  * the preview then RUNS that binary - ``preview_native`` for JJP puts no
    qemu in front of it - so even a cross-compiler would leave the redraw
    with an executable this Linux cannot start.

Hence :data:`PLATFORM` on every ``docker build`` and ``docker run`` here.
On an Apple-silicon Mac that is emulated (Rosetta, or Docker Desktop's
QEMU), which costs time and buys the only architecture that works; on an
Intel Mac it is native and changes nothing.

IT COMES READY-MADE (PAD-2460).  ``docker build`` on the user's Mac ran every
apt-get of it emulated, minutes of it, and again after each update that
changed the list.  .github/workflows/toolbox.yml builds the same Dockerfile
once and publishes it (:func:`remote_image`); :func:`ensure_image` downloads
that, and the engine fetches only the layers it has not got.  Building here is
what is left when the download fails.

NOT TESTED ON A MAC.  There is no Mac on the machine this was written on, so
the toolchain reasoning above is read off the Makefile and the package list
rather than observed, and Docker Desktop's own behaviour (its file sharing
for /Volumes, loop devices inside its LinuxKit VM) is not exercised at all.
Everything that can be checked without one - the argv, the path mapping, the
mount list, the Dockerfile's contents - is covered in
tests/test_multiboot_docker.py.  :func:`unavailable_reason` is the guard: if
Docker is not there, the tab says so and runs nothing.
"""

import contextlib
import hashlib
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time

#: Bumped whenever DOCKERFILE changes.  The tag IS the cache key - ``docker
#: image inspect`` succeeds on a stale image built from an older Dockerfile,
#: so a new package list that kept the old tag would never reach anybody who
#: had already built one.
IMAGE = "pad-multiboot:9"

#: Where the ready-made images are published (.github/workflows/toolbox.yml).
#: The environment variable is for a test against a registry of one's own;
#: padbox.sh and spkbox.sh read the same one.
REGISTRY = "ghcr.io/davidvanderburgh"
REMOTE_NAME = "pad-toolbox"
CONTAINER = "pad-multiboot-worker"

#: Named volume mounted at ``/root`` in the container so the unpacked Stern
#: Spike 2 rootfs (``/root/spike2root``, ~350 MB) and built selector
#: (``/root/emusrc``) survive container restarts and mount updates instead
#: of being re-extracted from the 8 GB card every time a folder is added.
ROOT_VOLUME = "pad-multiboot-root"

#: The architecture the image and the container are built and run for - see
#: the module docstring.  Named on the command line rather than left to the
#: host, because the host is the one thing that must NOT decide it.
PLATFORM = "linux/amd64"

#: ...as ``docker inspect`` spells the same thing back.  A machine that
#: built the image before this was added has an arm64 one under the right
#: tag, which ``docker image inspect`` reports as present and healthy, so
#: the tag alone cannot be the cache key here: the ARCHITECTURE is.
ARCH = "amd64"

#: The JJP row of installer/install_prerequisites_linux.sh, plus what the
#: rig's own scripts shell out to.  ``gcc`` and ``libc6-dev`` are named as a
#: pair on purpose - that file's comment says why ("gcc pulls libc6-dev only
#: as a *recommended* package") and the menu program's link needs the crt
#: files and libc_nonshared.a that come with it.
#:
#: ``gcc-arm-linux-gnueabihf``, ``libc6-dev-armhf-cross`` and
#: ``qemu-user-static`` ARE THE STERN SPIKE 2 MENU AND ITS PREVIEW.
#: ``ensureselect.sh`` cross-compiles the 32-bit ARM ``codeselect`` binary
#: that boots on the machine (``libc6-dev-armhf-cross`` is named beside the
#: cross compiler for the same ``--no-install-recommends`` reason as
#: ``libc6-dev``; see ``tools/spike2_emu/ensurebuild.sh``), and the tab's
#: preview renders its snapshot with ``qemu-arm-static -L ~/spike2root``.
#:
#: ``fonts-dejavu-core`` IS A BUILD TOOL HERE (PAD-194).  A Debian slim image
#: carries no fonts at all, and two separate things then have none:
#: ``make install PLATFORM=jjp`` copies the host's DejaVuSans-Bold.ttf beside
#: the menu program as ``font.ttf`` and simply skips it when the host has
#: none, and ``mkjjpmulti.py build`` then refuses outright ("--selector-dir
#: ... has no font.ttf and /usr/share/fonts/... is not on this host: the
#: selector needs a font").  The preview wants the same file - the conf it
#: writes names ``/var/tmp/jjpselect/jjpe/gen1/padselect/font.ttf`` - so
#: without this package a Mac gets no menu picture either.  --no-install-
#: recommends is what keeps fontconfig and the rest of a desktop out; this
#: is the ~1.5 MB of .ttf on its own.
#:
#: ``ffmpeg`` IS THE MENU'S MEDIA STEP (PAD-203).  ``mkjjpmulti.py media``
#: hands the picked art, music and animations to selectmedia.py, which
#: scales a still with ffmpeg or PIL and needs ffmpeg outright for any music
#: that is not already 44.1 kHz 16-bit, a frame of a video and every GIF.
#: With neither, the first picture refused ("neither ffmpeg nor PIL is
#: available to scale ...") and a Mac could not build a menu with art on it.
#:
#: ``gnupg`` IS A BARRELS OF FUN UPDATE (PAD-342).  A .fun is a GPG-symmetric
#: tarball: ``mkbofmulti.py`` decrypts the two the menu offers and encrypts the
#: one it writes, so without it a Mac's plan stopped at "this needs gpg".
#:
#: ``psmisc`` IS fuser(1) (PAD-1630).  ``mkmulticard.py build --layout store``
#: grows the primary's games partition through a loop mount and asks fuser
#: who still holds it before the unmount, so it refuses up front without one
#: ("missing tool(s): fuser") - the runtime image and the Linux installer
#: carry it for the same reason, and this list never had it.
#:
#: ``qemu-arm-static.arm64`` IS THE MENU PREVIEW ON APPLE SILICON (PAD-1688).
#: The image is x86-64, so on an M-series Mac it runs under Rosetta, and the
#: x86-64 qemu-arm cannot reserve the 32-bit guest there (PAD-1630).  The
#: kernel under the container is arm64, though, and it runs an arm64 static
#: binary as itself, whatever the container's architecture: Debian's own arm64
#: build of the same qemu-arm-static, taken out of its .deb into
#: /usr/local/lib, draws the frame with no Rosetta and no binfmt handler in
#: the way.  The VM's binfmt ARM handler PAD-1630 fell back on is not there on
#: every Mac (Dustin's: "Exec format error"), so this is the route that is.
#: Only the one binary is kept; the arm64 architecture is dropped again so
#: no later apt run in the image goes looking for arm64 package lists.
#:
#: THE ORDER IS WHAT MAKES AN UPDATE SMALL (PAD-2460).  Each RUN is one layer,
#: and a Mac downloads a changed layer and every one after it.  So the big
#: things that never change come first, and A NEW PACKAGE GOES IN A NEW RUN AT
#: THE END, never into a list that is already here.  The base is pinned by its
#: digest for the same reason: a moved base is a whole new image.
DOCKERFILE = """\
FROM debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c
RUN apt-get update && apt-get install -y --no-install-recommends \\
        python3 bash make gcc g++ libc6-dev \\
        gcc-arm-linux-gnueabihf libc6-dev-armhf-cross \\
    && rm -rf /var/lib/apt/lists/*
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \\
    && rm -rf /var/lib/apt/lists/*
RUN apt-get update && apt-get install -y --no-install-recommends \\
        qemu-user-static \\
    && rm -rf /var/lib/apt/lists/*
RUN dpkg --add-architecture arm64 && apt-get update \\
    && cd /tmp && apt-get download qemu-user-static:arm64 \\
    && dpkg-deb --fsys-tarfile qemu-user-static_*_arm64.deb \\
        | tar -xO ./usr/bin/qemu-arm-static > /usr/local/lib/qemu-arm-static.arm64 \\
    && test -s /usr/local/lib/qemu-arm-static.arm64 \\
    && chmod 755 /usr/local/lib/qemu-arm-static.arm64 \\
    && rm -f qemu-user-static_*_arm64.deb && rm -rf /var/lib/apt/lists/* \\
    && dpkg --remove-architecture arm64
RUN apt-get update && apt-get install -y --no-install-recommends \\
        partclone e2fsprogs xorriso pigz gzip coreutils util-linux \\
        procps fonts-dejavu-core gnupg psmisc \\
    && rm -rf /var/lib/apt/lists/*
WORKDIR /tmp
CMD ["bash"]
"""


def remote_image():
    """The published copy of :data:`IMAGE`.  The tag carries the Dockerfile's
    own checksum, so a Dockerfile can never be given an image that was made
    from another one."""
    return "%s/%s:%s-%s" % (
        os.environ.get("PAD_TOOLBOX_REGISTRY") or REGISTRY, REMOTE_NAME,
        IMAGE.rsplit(":", 1)[1],
        hashlib.sha256(DOCKERFILE.encode("utf-8")).hexdigest()[:12])

#: Rigs staged into the cache so the container can run them.  The app bundle
#: itself is NOT bind-mounted: /Applications is not one of the directories
#: Docker Desktop shares by default, and the JJP pipeline already answers
#: this the same way (``_stage_project_file`` copies partclone_to_raw.py
#: into the cache rather than mounting the bundle).
_RIGS = ("jjp_emu", "spike2_emu", "bof_emu", "dp_emu", "spooky_emu", "ap_emu",
         "pbio_emu", "spike1_emu", "cgc_emu", "padvm",
         # PAD-2672: what the rigs' own mode builders load from beside them
         # (mkjjpmodes.py and mkspkmodes.py, mkdpmulti.py, codemodes.py)
         "mode_ties", "proc_modes", "pb_modes")

#: ...and the package's leaf modules a rig imports from a bare python3 (see
#: plugins/__init__.py): mkbofmulti.py reads both programs' Godot pack
#: directories with plugins.bof.pck_directory to make the delta that keeps a
#: BOF multi-boot update under FAT32's 4 GiB (PAD-342).  The app's own copy
#: is inside the bundle's archive, so the build ships these as files
#: (installer/build_macos.sh) and they are staged from there.  'auto' sound
#: decodes the game's own samples with plugins.bof.source_converter (and its
#: QOA decoder): without them a Mac build's media step failed with an
#: ImportError (COOLTOY, 2026-10-05).  Stern Spike 2's mkmulticard.py and
#: selectmedia.py likewise import plugins.stern's validator bypass, sidx,
#: ext4, adjustments, editions, factory_volume, shader_profile, explorer and
#: engine modules (plus their core leaf dependencies) under the container's
#: bare python3.
_PACKAGE_FILES = ("pinball_decryptor/plugins/bof/pck_directory.py",
                  "pinball_decryptor/plugins/bof/aes_py.py",
                  "pinball_decryptor/plugins/bof/source_converter.py",
                  "pinball_decryptor/plugins/bof/qoa_codec.py",
                  "pinball_decryptor/core/atomic_file.py",     # source_alias writes through it
                  "pinball_decryptor/core/audio.py",
                  "pinball_decryptor/core/build_record.py",    # PAD-2332: engine.py imports it
                  "pinball_decryptor/core/card_map.py",       # PAD-2341: rawdevice.py imports it (PAD-2347)
                  "pinball_decryptor/core/card_mark.py",      # v2.76.0: rawdevice.py imports it
                  "pinball_decryptor/core/checksums.py",
                  "pinball_decryptor/core/extract_feed.py",
                  "pinball_decryptor/core/colour_profile.py",
                  "pinball_decryptor/core/ext4_reader.py",     # PAD-2426: explorer.py and ext4.py are built on
                  "pinball_decryptor/core/partition_image.py",  # these two
                  "pinball_decryptor/core/fat_fs.py",  # partition_image imports it
                  "pinball_decryptor/core/ext4_used.py",
                  "pinball_decryptor/core/fast_deflate.py",    # PAD-2767: Spooky's formats.py packs with it
                  "pinball_decryptor/core/longpath.py",
                  "pinball_decryptor/core/pad_temp.py",
                  "pinball_decryptor/core/kept_bundle.py",     # PAD-2705: the one below keeps its pieces through it
                  "pinball_decryptor/core/project_bundle.py",
                  "pinball_decryptor/core/project_carrier.py",  # Spooky's formats.py imports it, and it the one above
                  "pinball_decryptor/core/rawdevice.py",
                  "pinball_decryptor/core/source_alias.py",    # PAD-2022: engine.py imports it
                  "pinball_decryptor/core/zip_patch.py",       # PAD-2811: Spooky's formats.py writes its zips with it
                  "pinball_decryptor/plugins/stern/adjustments.py",
                  "pinball_decryptor/plugins/stern/editions.py",
                  "pinball_decryptor/plugins/stern/engine.py",
                  "pinball_decryptor/plugins/stern/explorer.py",
                  "pinball_decryptor/plugins/stern/ext4.py",
                  "pinball_decryptor/plugins/stern/factory_volume.py",
                  "pinball_decryptor/plugins/stern/formats.py",
                  "pinball_decryptor/plugins/stern/games.py",
                  "pinball_decryptor/plugins/stern/menu_settings.py",
                  "pinball_decryptor/plugins/stern/progreloc.py",
                  "pinball_decryptor/plugins/stern/shader_profile.py",
                  "pinball_decryptor/plugins/stern/sidx.py",
                  "pinball_decryptor/plugins/stern/sidx_append.py",
                  # explorer.CardImage asks every card whether it is a Spike 3
                  # one as it opens it (a function-level import): without
                  # these two every Stern size check, preview and build on a
                  # Mac died on "cannot import name 'spike3'" (PAD-1630)
                  "pinball_decryptor/plugins/stern/spike3.py",
                  "pinball_decryptor/plugins/stern/spike3_keys.py",
                  "pinball_decryptor/plugins/stern/valpatch.py",
                  # mkapmulti.py opens American Pinball's updates with the
                  # plugin's key (PAD-2374)
                  "pinball_decryptor/plugins/ap/games.py",
                  # mks1multi.py opens Spike 1 cards and puts the menu in their
                  # stock program (PAD-2514)
                  "pinball_decryptor/core/staged_changes.py",
                  "pinball_decryptor/core/one_look.py",        # PAD-2581: staged_changes imports it
                  "pinball_decryptor/plugins/stern/spike1.py",
                  "pinball_decryptor/plugins/stern/spike1_boot.py",
                  "pinball_decryptor/plugins/stern/spike1_video_modes.py",
                  # ...and mkcgcmulti.py opens Chicago Gaming's cards
                  "pinball_decryptor/core/sparse_card.py",
                  "pinball_decryptor/plugins/cgc/formats.py",
                  "pinball_decryptor/plugins/cgc/games.py",
                  "pinball_decryptor/plugins/cgc/mapped_edit.py",
                  "pinball_decryptor/plugins/cgc/mods.py",
                  "pinball_decryptor/plugins/cgc/video_modes.py",
                  # Spooky's mkspkmulti.py reads and packs the updates with the
                  # plugin's own detection and GPG layers (PAD-980)
                  "pinball_decryptor/plugins/spooky/formats.py",
                  "pinball_decryptor/plugins/spooky/games.py",
                  "pinball_decryptor/plugins/spooky/gpg.py",
                  # gpg.py looks gpg up with this stdlib-only finder (PAD-2033)
                  "pinball_decryptor/core/host_gpg.py",
                  # mkjjpmodes.py stamps the app's version on what it builds
                  # (PAD-2321)
                  "pinball_decryptor/__init__.py",
                  # jjpmodes.c's room lights are the Spike 2 runtime's (PAD-2529)
                  "tools/spike2_emu/modes/sdk/room_lights.h")

#: ...and folders of C source a rig compiles in the container: buildmods.sh
#: links the video mode engine into the JJP mode runtime (PAD-2321).  Every
#: .c and .h of the folder goes, so a new engine file needs no line here.
_SOURCE_DIRS = ("pinball_decryptor/core/video_mode/engine",)

#: Copied without these - build scratch that is large, useless in the
#: container, and in __pycache__'s case actively wrong (host .pyc files).
_SKIP = shutil.ignore_patterns("__pycache__", "*.pyc", "build", "rootfs",
                               "games", ".git")


def enabled():
    """Whether this module is the way the tab runs its steps."""
    return sys.platform == "darwin"


def cache_root():
    """Host directory bind-mounted as ``/tmp`` in the container.

    Under ~/Library/Caches, i.e. inside /Users, which Docker Desktop shares
    out of the box - unlike /Applications, where the app itself lives.
    """
    d = os.path.expanduser("~/Library/Caches/pinball_decryptor/multiboot")
    os.makedirs(d, exist_ok=True)
    return d


#: Where each engine keeps its Linux disk on the Mac, the first that exists wins (PAD-2113).
#: Docker Desktop's can be moved (Settings, Resources, Advanced): its settings say where.
_ENGINE_DISK_DIRS = ("~/Library/Containers/com.docker.docker/Data", "~/.orbstack", "~/.colima",
                     "~/.lima", "~/.local/share/containers/podman/machine")
_DOCKER_SETTINGS = ("~/Library/Group Containers/group.com.docker/settings-store.json",
                    "~/Library/Group Containers/group.com.docker/settings.json")


def engine_disk_dir():
    """The Mac folder the container engine keeps its Linux disk in: the disk a build's
    /var/tmp work files grow on the Mac's own drive.  The home folder when none is found
    (every engine keeps it under there unless told otherwise)."""
    import json
    if "podman" not in os.path.basename(_cli()).lower():
        for f in _DOCKER_SETTINGS:
            try:
                with open(os.path.expanduser(f), "r", encoding="utf-8") as fh:
                    data = json.load(fh)
            except (OSError, ValueError):
                continue
            for k, v in (data.items() if isinstance(data, dict) else ()):
                if k.lower() in ("datafolder", "diskimagelocation") and isinstance(v, str) \
                        and os.path.isdir(v):
                    return v
    for d in _ENGINE_DISK_DIRS:
        d = os.path.expanduser(d)
        if os.path.isdir(d):
            return d
    return os.path.expanduser("~")


def _mount_point(path):
    p = os.path.realpath(path)
    while not os.path.ismount(p):
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    return p


def host_disk():
    """``FREE:TOTAL:LABEL:WHERE`` for mkjjpmulti's ``--host-disk``: the Mac drive the
    engine's disk sits on, so a JJP build that would fill it is refused before it starts
    rather than dying half way with the disk gone read-only (PAD-2113).  '' when it cannot
    be read."""
    try:
        d = engine_disk_dir()
        u = shutil.disk_usage(d)
    except OSError:
        return ""
    mp = _mount_point(d)
    where = ("this Mac's startup disk" if mp in ("/", "/System/Volumes/Data")
             else "the drive %s" % mp)
    label = "Podman" if "podman" in os.path.basename(_cli()).lower() else "Docker"
    return "%d:%d:%s:%s" % (u.free, u.total, label, where)


def staged_repo():
    """Host path of the staged checkout root: the ``<repo>`` the tab's
    command lines ``cd`` into, so ``tools/jjp_emu/mkjjpmulti.py`` resolves
    under it exactly as it does from a real checkout."""
    return os.path.join(cache_root(), "repo")


def _norm(path):
    """A path in the shape this module compares and emits: forward slashes,
    no trailing one.

    macOS separators ARE forward slashes, so on the only platform this runs
    on the swap is a no-op.  It is here so the mapping can be exercised from
    a machine that is not a Mac - ``os.path.abspath`` on Windows turns
    ``/Volumes/x`` into ``C:\\Volumes\\x``, which would make every test of
    this file a test of Windows instead.
    """
    p = (path or "").replace("\\", "/")
    while len(p) > 1 and p.endswith("/"):
        p = p[:-1]
    return p


def container_path(path):
    """A host path as the container sees it.

    Two rules, and the cache one has to come first: everything under
    :func:`cache_root` is bind-mounted at ``/tmp``, and everything else at
    ``/host`` + its own absolute path.  Same shape as the JJP executor's
    ``to_exec_path``, which is where it was taken from.
    """
    p = _norm(path)
    cache = _norm(cache_root())
    if p == cache:
        return "/tmp"
    if p.startswith(cache + "/"):
        return "/tmp/" + p[len(cache) + 1:]
    return "/host" + p


def host_from_container(path):
    """The reverse of :func:`container_path`, for a path a card recorded."""
    p = _norm(path)
    if p == "/tmp":
        return _norm(cache_root())
    if p.startswith("/tmp/"):
        return _norm(cache_root()) + "/" + p[5:]
    if p.startswith("/host/"):
        return p[5:]
    return p


def staged_path(path, repo_src):
    """*path* in :func:`staged_repo` when it is one of the app's own rig files
    under *repo_src*, else None.

    The container has no view of the app bundle, so a file the app ships (a
    JJP title's port file, PAD-2321) is named by its staged copy.
    """
    p, src = _norm(path), _norm(repo_src)
    for rig in _RIGS:
        if p.startswith("%s/tools/%s/" % (src, rig)):
            return _norm(staged_repo()) + p[len(src):]
    return None


def mount_points(paths):
    """The host directories to bind-mount for a run, from the paths it
    touches.

    DIRECTORIES, never the files themselves: an output ISO does not exist
    when the container starts, and a bind mount of a missing file would
    create a directory in its place.  The cache is mounted separately and is
    dropped here, and a path inside another is dropped too so Docker is not
    handed the same tree twice.
    """
    cache = _norm(cache_root())
    dirs = set()
    for p in paths:
        if not p:
            continue
        p = _norm(p)
        if not p.startswith("/"):
            # A "~/spike2root/..." selector dir is a path INSIDE the
            # container - the rig expands it there, against root's own home.
            # Bind-mounting the literal string would make a directory called
            # "~" next to the app and mount nothing useful.
            continue
        d = p if os.path.isdir(p) else p.rsplit("/", 1)[0]
        if not d or d == "" or "/" not in p:
            continue
        if d == cache or d.startswith(cache + "/"):
            continue            # already there as /tmp
        dirs.add(d)
    out = []
    for d in sorted(dirs):
        if any(d != o and d.startswith(o + "/") for o in dirs):
            continue            # a parent is already being mounted
        out.append(d)
    return out


def stage_rig(repo_src):
    """Copy the rigs out of *repo_src* into :func:`staged_repo`.

    Copied on every run rather than cached: the rig is a couple of megabytes,
    and a stale copy would run yesterday's tool against today's app - the
    kind of difference nobody would think to look for.
    """
    dst_root = staged_repo()
    for rig in _RIGS:
        src = os.path.join(repo_src, "tools", rig)
        if not os.path.isdir(src):
            continue
        dst = os.path.join(dst_root, "tools", rig)
        shutil.copytree(src, dst, ignore=_SKIP, dirs_exist_ok=True)
    for rel in _PACKAGE_FILES:
        src = os.path.join(repo_src, *rel.split("/"))
        if os.path.isfile(src):
            dst = os.path.join(dst_root, *rel.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(src, dst)
    for rel in _SOURCE_DIRS:
        src = os.path.join(repo_src, *rel.split("/"))
        dst = os.path.join(dst_root, *rel.split("/"))
        for name in sorted(os.listdir(src)) if os.path.isdir(src) else ():
            if name.endswith((".c", ".h")):
                os.makedirs(dst, exist_ok=True)
                shutil.copyfile(os.path.join(src, name),
                                os.path.join(dst, name))
    return dst_root


def _cli():
    try:
        from .emulate_core import docker_cli
        return docker_cli() or "docker"
    except Exception:
        return "docker"


def _docker_env():
    try:
        from .emulate_core import docker_env
        return docker_env(cli=_cli())
    except Exception:
        return os.environ.copy()


def _strip_sha256(id_str):
    s = (id_str or "").strip()
    return s[len("sha256:"):] if s.startswith("sha256:") else s


def _docker(args, timeout=30):
    return subprocess.run([_cli()] + list(args), capture_output=True,
                          text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, env=_docker_env())


def unavailable_reason():
    """Why the container cannot be used, or "" when it can.

    A sentence the user can act on, because "Docker is not running" and
    "Docker is not installed" want different things from them.
    """
    cli = _cli()
    name = "Podman" if "podman" in os.path.basename(cli).lower() else "Docker"
    desktop = f"{name} Desktop"
    try:
        r = _docker(["info"], timeout=20)
    except FileNotFoundError:
        return ("On a Mac this runs Linux tools in a container, and Docker or "
                "Podman is not installed. Install Docker Desktop or Podman "
                "and try again.")
    except Exception:                                   # noqa: BLE001
        return (f"Could not ask {name} whether it is running. Start {desktop} "
                "and try again.")
    if r.returncode != 0:
        return ("On a Mac this runs Linux tools in a container, and "
                f"{name} is installed but not "
                f"running. Start {desktop} (or start its machine) and try again.")
    return ""


def _image_field(field, image=""):
    """One ``docker image inspect`` field of *image* (:data:`IMAGE`), or ""
    when the image is not on this machine."""
    r = _docker(["image", "inspect", "-f", "{{%s}}" % field, image or IMAGE],
                timeout=20)
    if r.returncode != 0:
        return ""
    return (r.stdout or "").strip()


def image_ready():
    """Whether the toolbox image is here already.  Never raises: a page that
    only draws a picture asks this so it never starts a wait of minutes."""
    try:
        return _image_field(".Architecture") == ARCH
    except Exception:                                   # noqa: BLE001
        return False


#: How long the image build may take before it is given up on.  On Apple
#: silicon every apt-get in it runs emulated, and a slow network makes the
#: 60 MB qemu-user-static alone a minute or more.
BUILD_TIMEOUT = 3600

#: ...and the download of the ready-made one, before it is built here instead.
#: An overall limit and no "it has gone quiet" one: piped, a pull prints
#: nothing at all while one big layer comes in.
PULL_TIMEOUT = 1800

#: How often a download or a build that is still going says so in the Log.
BUILD_HEARTBEAT = 30

#: The ``docker pull`` / ``docker build`` in flight, so :func:`cancel_build`
#: can stop it.  ``busy`` counts the :func:`ensure_image` calls at work and
#: ``cancel`` tells them to stop: a killed download must not go on to build.
_BUILD = {"proc": None, "busy": 0, "cancel": False}


def _docker_build(args, on_line, timeout):
    """Run ``docker`` + *args*, every output line to *on_line*.  Returns
    ``(returncode, the last 2000 characters it printed)``.

    Streamed rather than captured: :func:`_docker` waits for the end in
    silence, and a build is minutes of it.  Killing the client is what
    stops the build (BuildKit cancels a build whose client went away), so
    :data:`_BUILD` holds it for :func:`cancel_build`.
    """
    proc = subprocess.Popen([_cli()] + list(args), stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace",
                            env=_docker_env())
    _BUILD["proc"] = proc
    if _BUILD["cancel"]:            # canceled while this was being started
        proc.kill()
    timer = threading.Timer(timeout, proc.kill)
    timer.daemon = True
    timer.start()
    tail = []
    try:
        for line in proc.stdout:
            line = line.rstrip("\n")
            tail.append(line)
            if len(tail) > 60:
                del tail[0]
            on_line(line)
        rc = proc.wait()
    finally:
        timer.cancel()
        _BUILD["proc"] = None
    return rc, "\n".join(tail)[-2000:]


def cancel_build():
    """Stop the image download or build in flight, if there is one.  True
    when there was."""
    proc = _BUILD["proc"]
    if proc is None and not _BUILD["busy"]:
        return False
    _BUILD["cancel"] = True
    if proc is not None:
        try:
            proc.kill()
        except Exception:                               # noqa: BLE001
            pass
    return True


def _minutes(secs):
    m, s = divmod(int(secs), 60)
    return "%dm %02ds" % (m, s) if m else "%ds" % s


def _stop_if_cancelled():
    if _BUILD["cancel"]:
        raise Cancelled("getting the Linux toolbox was canceled")


def ensure_image(log=None):
    """Get :data:`IMAGE` if this machine has not got a usable one yet: the
    ready-made one, or one built here when that cannot be downloaded.

    "Usable" is architecture AND tag: an image left over from before
    :data:`PLATFORM` was named is an arm64 Debian under the right tag, and
    inspecting it succeeds.  Tagging over it re-points the tag, so nothing
    is left behind but dangling layers.

    A WORKER THREAD'S JOB (PAD-911).  It is minutes, and run on the app's
    main thread it froze the window for all of them: the Log said nothing,
    macOS called the app not responding, and quitting it cancelled the build
    ("failed to solve: Canceled: context canceled"), so the next Build
    started from nothing again.  So it says it is still going every
    :data:`BUILD_HEARTBEAT` seconds, and :func:`cancel_build` stops it.
    """
    if _image_field(".Architecture") == ARCH:
        return
    if not _BUILD["busy"]:
        _BUILD["cancel"] = False
    _BUILD["busy"] += 1
    try:
        if not _pull_image(log):
            _stop_if_cancelled()
            _build_image(log)
    except Exception:
        _stop_if_cancelled()
        raise
    finally:
        _BUILD["busy"] -= 1
    _drop_old_images()


def _pull_image(log):
    """Download the ready-made image and tag it :data:`IMAGE`.  False, with
    the reason in the Log, when that did not work; never raises, because
    building here is always there to fall back on."""
    remote = remote_image()
    if log:
        log("downloading the Linux toolbox. This is once per app update that "
            "changes it, and only the parts this Mac does not have yet; the "
            "app stays usable and Cancel stops it.")
    start = time.monotonic()
    parts = {}

    def on_line(line):
        # "0f3a...: Pulling fs layer" / "Already exists" / "Pull complete"
        layer, _, what = line.strip().partition(": ")
        if what == "Pulling fs layer":
            parts.setdefault(layer, False)
        elif what in ("Already exists", "Pull complete"):
            parts[layer] = True
    done = threading.Event()

    def beat():
        # its own thread: a pull is silent for as long as a big layer takes
        while not done.wait(BUILD_HEARTBEAT):
            log("still downloading the Linux toolbox (%s)%s"
                % (_minutes(time.monotonic() - start),
                   ": %d of %d parts done" % (sum(parts.values()), len(parts))
                   if parts else ""))
    if log:
        threading.Thread(target=beat, daemon=True).start()
    try:
        rc, tail = _docker_build(["pull", "--platform", PLATFORM, remote],
                                 on_line, PULL_TIMEOUT)
        why = "" if rc == 0 else (tail.strip().splitlines() or [""])[-1]
        if rc == 0:
            arch = _image_field(".Architecture", remote)
            if arch != ARCH:
                rc, why = 1, "it is for %s" % (arch or "another processor")
        if rc == 0:
            r = _docker(["tag", remote, IMAGE], timeout=60)
            rc, why = r.returncode, (r.stderr or "").strip()
        if rc == 0:
            # one name is enough; the layers stay under IMAGE
            _docker(["rmi", remote], timeout=60)
    except Exception as exc:                            # noqa: BLE001
        rc, why = 1, str(exc)
    finally:
        done.set()
    if rc == 0:
        if log:
            log("the Linux toolbox is ready (%s)."
                % _minutes(time.monotonic() - start))
        return True
    if len(why) > 200:
        why = "…" + why[-200:]
    if log and not _BUILD["cancel"]:
        log("the ready-made Linux toolbox could not be downloaded%s. "
            "Building it on this Mac instead."
            % (" (%s)" % why.rstrip(". ") if why else ""))
    return False


def _build_image(log):
    """Build :data:`IMAGE` on this machine.  RuntimeError when it fails."""
    if log:
        log("building the Linux toolbox image. This is once "
            "per app update that changes it, and takes a few minutes (10 "
            "or more on a Mac with Apple silicon); the app stays usable and "
            "Cancel stops it.")
    ctx = os.path.join(cache_root(), "image")
    os.makedirs(ctx, exist_ok=True)
    with open(os.path.join(ctx, "Dockerfile"), "w",
              encoding="utf-8", newline="\n") as fh:
        fh.write(DOCKERFILE)
    start = time.monotonic()
    state = {"said": start, "last": ""}

    def on_line(line):
        if line.strip():
            state["last"] = line.strip()
        now = time.monotonic()
        if log and now - state["said"] >= BUILD_HEARTBEAT:
            state["said"] = now
            log("still building the Linux toolbox image (%s): "
                "%s" % (_minutes(now - start), state["last"][:120]))
    rc, tail = _docker_build(["build", "--platform", PLATFORM, "-t", IMAGE,
                              ctx], on_line, BUILD_TIMEOUT)
    if rc != 0:
        raise RuntimeError("could not build the Linux toolbox image:\n"
                           + tail.strip())
    if log:
        log("the Linux toolbox image is built (%s)."
            % _minutes(time.monotonic() - start))


def _drop_old_images():
    """Remove the toolbox images earlier app versions left (1 GB or so each).

    Only once the new one is here: the layers the two share are what makes an
    update a small download.  Without -f, so one a container is still made
    from stays, and goes the next time a container is started."""
    repo = IMAGE.rsplit(":", 1)[0]
    try:
        r = _docker(["images", repo, "--format", "{{.Repository}}:{{.Tag}}"],
                    timeout=20)
        for name in (r.stdout or "").split():
            # Podman says localhost/pad-multiboot:9
            local = name.rsplit("/", 1)[-1]
            if (local.startswith(repo + ":") and local != IMAGE
                    and not name.endswith("<none>")):
                _docker(["rmi", name], timeout=60)
    except Exception:                                   # noqa: BLE001
        pass


def _running_state():
    """``(image id, {host directories})`` of the running container, or None
    when there is no container.

    The IMAGE ID and not the tag: a container started before this app
    version is still up, still named right and still mounted right, and is
    running the wrong-architecture image the tag used to point at.
    """
    r = _docker(["inspect", "-f",
                 "{{.State.Running}}\n{{.Image}}"
                 "{{range .Mounts}}{{if eq .Type \"bind\"}}\n{{.Source}}"
                 "{{end}}{{end}}",
                 CONTAINER], timeout=20)
    if r.returncode != 0:
        return None
    lines = (r.stdout or "").split("\n")
    # A STOPPED container is no container (PAD-203).  Quitting Docker
    # Desktop or restarting the Mac stops it and leaves it there, still
    # named right, mounted right and on the right image, so the checks
    # below called it "already right" and every step after that died on
    # "Error response from daemon: container ... is not running".
    if len(lines) < 2 or lines[0].strip() != "true" or not lines[1].strip():
        return None
    # Bind mounts only: ROOT_VOLUME at /root is a named volume, whose
    # source is the engine's own storage path (/var/lib/docker/volumes/...
    # on Docker Desktop, /var/home/core/.local/share/... on a rootless
    # Podman machine), never one of the host folders compared against
    # mount_points(paths) | {cache_root()}.  A /var/lib/... source is
    # dropped as well, for an engine that reports a volume the image adds
    # itself (its VOLUME) without a Type: a Mac has no /var/lib of its own
    # to bind.
    return (lines[1].strip(),
            set(x.strip() for x in lines[2:]
                if x.strip() and not x.strip().startswith("/var/lib/")))


#: Left in a folder with nothing in it to look for from inside the
#: container (an output folder, usually), and removed straight after.
_PROBE = ".pad-multiboot-share-check"


def _probe_name(d):
    """``(name, made)``: an entry of host directory *d* to look for in the
    container, and whether it was made for the purpose; ``(None, False)``
    when there is nothing to look for and nothing could be made."""
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return None, False
    if names:
        return names[0], False
    try:
        with open(os.path.join(d, _PROBE), "w"):
            pass
    except OSError:
        return None, False
    return _PROBE, True


def unseen_mounts(dirs):
    """The host directories in *dirs* that the container cannot see.

    A BIND MOUNT OF A FOLDER THE ENGINE DOES NOT SHARE DOES NOT FAIL
    (PAD-885).  The engine's Linux VM has a filesystem of its own, and
    docker mounts the VM's folder of that name, which it makes, empty, when
    the VM has none.  colima - what the Emulate tab's "Set up emulator..."
    installs - shares the home folder and nothing else, so a run against
    ISOs on /Volumes/<disk> started fine and every tool then found nothing:
    no input ISOs, and an output written inside the VM where nobody would
    ever find it.  (Docker Desktop refuses such a mount at ``docker run``,
    "Mounts denied", which already stopped the run.)

    So each mounted folder is looked at from inside: an entry the host has
    there must be in the container's copy too.  An empty folder gets a
    marker file for the length of the check.  A folder this cannot look at,
    or a container that cannot be asked, is left to the steps themselves
    rather than called unshared.
    """
    checks, made = [], []
    for d in dirs:
        name, new = _probe_name(d)
        if name is None:
            continue
        checks.append((d, name))
        if new:
            made.append(os.path.join(d, name))
    try:
        if not checks:
            return []
        line = "; ".join(
            "[ -e %s ] || echo %s"
            % (shlex.quote(container_path(d) + "/" + name), shlex.quote(d))
            for d, name in checks)
        try:
            r = _docker(["exec", CONTAINER, "bash", "-c", line], timeout=30)
        except Exception:                               # noqa: BLE001
            return []
        if r.returncode != 0:
            return []
        out = set(x.strip() for x in (r.stdout or "").split("\n"))
        return [d for d, _ in checks if d in out]
    finally:
        for f in made:
            try:
                os.remove(f)
            except OSError:
                pass


def _engine_name():
    """Which engine docker is talking to: "podman", "colima" / "colima-<profile>"
    (the docker context colima makes, or its VM's name), "docker-desktop",
    or whatever else ``docker info`` calls the machine; "" when neither
    answers.  Lima, under colima, may name the VM "lima-colima[-<p>]".
    The podman CLI is answered before asking it anything: whatever its
    ``context show`` / ``info`` printed would only hide the Podman advice."""
    if "podman" in os.path.basename(_cli()).lower():
        return "podman"
    names = []
    for args in (["context", "show"], ["info", "-f", "{{.Name}}"]):
        try:
            r = _docker(args, timeout=20)
        except Exception:                               # noqa: BLE001
            continue
        if r.returncode == 0 and (r.stdout or "").strip():
            names.append((r.stdout or "").strip())
    for n in names:
        if n.startswith("lima-colima"):
            n = n[len("lima-"):]
        if n == "colima" or n.startswith("colima-"):
            return n
    return names[-1] if names else ""


def _share_roots(unseen):
    """The folders to share so the container sees *unseen*: /Volumes whole
    for anything on it (so the next disk plugged in is seen too), any other
    folder by name, and nothing for what is under home (always shared)."""
    home = _norm(os.path.expanduser("~"))
    roots = []
    for d in unseen:
        if d == home or d.startswith(home + "/"):
            continue                    # the $HOME mount has it
        r = "/Volumes" if d.startswith("/Volumes/") else d
        if r not in roots:
            roots.append(r)
    return roots


def colima_fix(unseen):
    """The commands that make colima share *unseen*: ``[stop, start]``
    argv, or None when the engine is not colima or the command is not
    there.  The start keeps every folder the profile already shares
    (:func:`emulate_core.colima_start_argv`)."""
    from .emulate_core import colima_resource_args, colima_start_argv, which_tool
    engine = _engine_name()
    if not (engine == "colima" or engine.startswith("colima-")):
        return None
    colima = which_tool("colima")
    if not colima:
        return None
    profile = engine[len("colima-"):]
    p = ["-p", profile] if profile else []
    return [[colima, "stop"] + p,
            colima_start_argv(colima, profile, _share_roots(unseen),
                              resources=colima_resource_args())]


#: What an engine says when ``docker run`` refuses a bind mount because its
#: Linux machine has no such folder (PAD-2228).  Podman: "Error: statfs
#: /Volumes/<disk>/...: no such file or directory".  Docker Desktop:
#: "Mounts denied: The path ... is not shared from the host".
_REFUSED_MOUNT = ("statfs", "mounts denied", "is not shared",
                  "no such file or directory")


def refused_mounts(err, want):
    """The folders of *want* that *err*, a failed ``docker run``'s output,
    says the engine could not mount: a folder it does not share.  [] when
    the run failed for some other reason.

    Podman refuses such a mount at ``run`` (PAD-2228: a project on an
    external disk, and Podman shares only the home folder), where colima
    mounts an empty folder instead (:func:`unseen_mounts`).  Either way it
    is the same fault, and the user is told the same way to fix it."""
    low = (err or "").lower()
    if not any(m in low for m in _REFUSED_MOUNT):
        return []
    return [d for d in want if d in (err or "")]


def _podman_machine():
    """``(name, rootful)`` of the Podman machine, so the commands that
    remake it keep both; the defaults when it cannot be asked."""
    import json
    name, rootful = "podman-machine-default", True
    try:
        r = _docker(["machine", "inspect"], timeout=20)
        info = json.loads(r.stdout or "[]") if r.returncode == 0 else []
        if info and isinstance(info, list) and isinstance(info[0], dict):
            name = info[0].get("Name") or name
            rootful = bool(info[0].get("Rootful", rootful))
    except Exception:                                   # noqa: BLE001
        pass
    return name, rootful


class Unshared(RuntimeError):
    """The container cannot see *unseen*; ``str()`` is what to tell the
    user, and ``fix`` the :func:`colima_fix` commands that would share them
    (None when the engine is not colima)."""

    def __init__(self, unseen):
        self.unseen = list(unseen)
        self.fix = colima_fix(self.unseen)
        super().__init__(unshared_reason(self.unseen))


def share_folders(fix, log=None):
    """Run *fix* (:func:`colima_fix`), every line of it into *log*.  True
    when every command succeeded.  Minutes the first time, so a worker
    thread's job."""
    for argv in fix:
        if log:
            log("$ " + " ".join(shlex.quote(a) for a in argv))
        try:
            p = subprocess.Popen(argv, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True,
                                 encoding="utf-8", errors="replace",
                                 env=_docker_env())
        except OSError as exc:
            if log:
                log(str(exc))
            return False
        for line in p.stdout:
            if log:
                log(line.rstrip("\n"))
        if p.wait() != 0:
            return False
    return True


def unshared_reason(unseen):
    """What to tell the user when the container cannot see *unseen*.

    For colima, the commands that share them.  ``--mount`` REPLACES
    colima's mount list rather than adding to it, so home is named as well
    or the cache - and the staged rig with it - would vanish next.
    /Volumes is shared whole, so the next disk plugged in is seen too.
    """
    folders = ", ".join(unseen)
    it, that = (("it", "that folder") if len(unseen) == 1
                else ("them", "those folders"))
    engine = _engine_name()
    if engine == "podman":
        # Podman's machine shares the home folder and nothing else, and a
        # machine's shared folders are fixed when it is made: no setting
        # adds one later, so the machine is made again (PAD-2228).
        name, rootful = _podman_machine()
        n = "" if name == "podman-machine-default" else " " + shlex.quote(name)
        return ("The Linux toolbox cannot see %s: Podman shares only your "
                "home folder with its Linux machine. To share your other "
                "disks too, make the machine again from Terminal:\n\n"
                "    podman machine stop%s\n"
                "    podman machine rm -f%s\n"
                "    podman machine init%s -v \"$HOME:$HOME\" "
                "-v /Volumes:/Volumes%s\n"
                "    podman machine start%s\n\n"
                "then build again. This deletes the containers and images "
                "kept in the machine, and the app makes its own again. Or "
                "move the files into your home folder."
                % (folders, n, n, " --rootful" if rootful else "", n, n))
    if engine == "colima" or engine.startswith("colima-"):
        profile = engine[len("colima-"):]
        p = " -p %s" % shlex.quote(profile) if profile else ""
        roots = _share_roots(unseen)
        mounts = "".join(" --mount %s" % shlex.quote(r + ":w")
                         for r in roots)
        return ("The Linux toolbox cannot see %s: Colima shares only your "
                "home folder with its Linux machine, so the tools would find "
                "%s empty. Share %s by restarting Colima from "
                "Terminal:\n\n    colima stop%s\n    colima start%s "
                "--mount \"$HOME:w\"%s\n\nthen build again. Or move the "
                "files into your home folder."
                % (folders, that, it, p, p, mounts))
    if engine == "docker-desktop":
        return ("The Linux toolbox cannot see %s: Docker Desktop does not "
                "share %s. Add %s under Settings > Resources > File sharing, "
                "then build again. Or move the files into your home folder."
                % (folders, it, it))
    return ("The Linux toolbox cannot see %s: your container engine does "
            "not share %s with its Linux machine, so the tools would find "
            "%s empty. Add %s to the engine's shared folders, then "
            "build again. Or move the files into your home folder."
            % (folders, it, that, it))


# ---------------------------------------------------------------------------
# a file the container SEES but cannot READ (PAD-1630)
# ---------------------------------------------------------------------------
#
# A Mac's engine can list a folder, and stat a file in it, and still hand the
# container nothing of what is IN the file.  Dustin's Iron Maiden card was
# there at /host/... (``[ -f ]`` true, the PAD-885 share check passed) and its
# first sector read as no card at all, so every step said "no MBR signature -
# not a card image?" about a card the app itself had just read: the guest
# filesystem was never unpacked, the menu program could not be compiled, and
# the size check and the Build failed with it.  macOS guards Documents,
# Desktop, Downloads, iCloud Drive and removable disks per app (Privacy &
# Security > Files and Folders), and an iCloud file left in the cloud is only
# a name until something on the Mac opens it; the container engine is not
# the app the person said yes to.  ~/Library/Caches is none of those, and the
# cache is mounted and read from on every run.
#
# So each file a run reads is compared, first sector against first sector,
# with what the Mac reads.  One that differs is CLONED into the cache
# (``cp -c``: APFS clonefile, instant and no extra space on the same volume,
# made by the app, which may read it) and every step reads the clone instead
# (:func:`remap_argv`).  One that cannot be cloned stops the run with what is
# wrong and what to do about it.

#: Host path -> ((size, mtime_ns), clone's host path) for a file the
#: container reads through a clone in the cache.
_CLONES = {}

#: Host path -> (size, mtime_ns) of a file the container was seen to read
#: just as the Mac does.
_READ_OK = {}

#: Clones live here, one folder per original (a hash of its path).
_CLONE_DIR = "readable"

_HEAD_PY = (
    "import sys\n"
    "for p in sys.argv[1:]:\n"
    "    try:\n"
    "        with open(p, 'rb') as f:\n"
    "            b = f.read(512)\n"
    "        print('OK %d %s' % (len(b), b.hex()))\n"
    "    except OSError as e:\n"
    "        print('ERR %s' % (e.strerror or e))\n"
    "    sys.stdout.flush()\n")


class Unreadable(RuntimeError):
    """Files the container cannot read as the Mac does, and no clone helped:
    ``files`` is ``[(host path, what the container read)]``."""

    def __init__(self, files):
        self.files = list(files)
        RuntimeError.__init__(self, unreadable_reason(self.files))


def unreadable_reason(files):
    """The sentence for :class:`Unreadable`."""
    names = ", ".join("%s (%s)" % (os.path.basename(p) or p, seen)
                      for p, seen in files)
    return ("The Linux container this Mac runs the tools in can see %s but "
            "cannot read what is in it, so the tools would take it for no "
            "card at all. macOS lets an app into Documents, Desktop, "
            "Downloads, iCloud Drive and external disks only with your "
            "permission, and the container engine (Docker, OrbStack or "
            "Colima) is a separate app from this one. Give it that access in "
            "System Settings > Privacy & Security > Files and Folders (or "
            "Full Disk Access), or move the file into a folder of its own in "
            "your home folder, and try again. A file kept in iCloud must be "
            "downloaded to this Mac too." % names)


def _stamp(path):
    st = os.stat(path)
    return (st.st_size, st.st_mtime_ns)


def _seen(line):
    """What a :data:`_HEAD_PY` line says the container read, in words."""
    line = (line or "").strip()
    if line.startswith("ERR"):
        return "it will not open there: %s" % (line[3:].strip() or "error")
    parts = line.split(" ", 2)
    try:
        n = int(parts[1])
    except (IndexError, ValueError):
        return "the container gave no answer for it"
    if n == 0:
        return "it reads as empty there"
    data = parts[2] if len(parts) > 2 else ""
    if not data.strip("0"):
        return "it reads as zeros there"
    return "its first bytes read differently there"


def _heads(cpaths):
    """One :data:`_HEAD_PY` line per container path, or None when the
    container could not be asked."""
    if not cpaths:
        return []
    try:
        r = _docker(["exec", CONTAINER, "python3", "-c", _HEAD_PY]
                    + list(cpaths), timeout=90)
    except Exception:                                   # noqa: BLE001
        return None
    lines = [x for x in (r.stdout or "").split("\n") if x.strip()]
    if r.returncode != 0 or len(lines) != len(cpaths):
        return None
    return lines


def _clone_path(path):
    h = hashlib.sha1(_norm(path).encode("utf-8")).hexdigest()[:16]
    return os.path.join(cache_root(), _CLONE_DIR, h,
                        os.path.basename(_norm(path)) or "file")


def _rm_dir(d):
    try:
        for n in os.listdir(d):
            os.remove(os.path.join(d, n))
        os.rmdir(d)
    except OSError:
        pass


def _drop_clone(path):
    """Remove *path*'s clone, if it has one."""
    _CLONES.pop(path, None)
    d = os.path.dirname(_clone_path(path))
    if os.path.isdir(d):
        _rm_dir(d)


def _prune_clones():
    """Clones left by an earlier session that nothing uses now: an
    original rewritten since holds its old blocks, so each would cost the
    card's size."""
    root = os.path.join(cache_root(), _CLONE_DIR)
    keep = set(os.path.dirname(_clone_path(p)) for p in _CLONES)
    try:
        names = os.listdir(root)
    except OSError:
        return
    for n in names:
        d = os.path.join(root, n)
        if d not in keep and os.path.isdir(d):
            _rm_dir(d)


def _clone(path):
    """Clone *path* into the cache; its host path, or None.  Clone only, never
    a full copy: a card is 8 GB or more, written to a cache the person never
    sees."""
    _drop_clone(path)
    dst = _clone_path(path)
    try:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        ok = _clonefile(path, dst)
    except Exception:                                   # noqa: BLE001
        ok = False
    if not ok or not os.path.isfile(dst):
        _rm_dir(os.path.dirname(dst))
        return None
    return dst


def _clonefile(src, dst):
    """APFS clonefile through ``cp -c``, which refuses rather than copies
    when the two are not on one APFS volume.  True when it made *dst*."""
    r = subprocess.run(["/bin/cp", "-c", src, dst], capture_output=True,
                       text=True, timeout=120)
    return r.returncode == 0


def settle_reads(files, log=None):
    """See the comment above: make every file in *files* readable in the
    container as it is on the Mac, cloning where it is not.  Raises
    :class:`Unreadable` for one that stays unreadable.  A file the Mac
    cannot read itself, or a container that cannot be asked, is left to the
    steps."""
    cache = _norm(cache_root())
    todo = []
    for p in files or ():
        p = _norm((p or "").strip().strip('"'))
        if (not os.path.isabs(p) or p == cache
                or p.startswith(cache + "/")):
            continue
        try:
            if not os.path.isfile(p):
                continue
            key = _stamp(p)
            with open(p, "rb") as f:
                head = f.read(512)
        except OSError:
            continue
        if not head or _READ_OK.get(p) == key:
            continue
        c = _CLONES.get(p)
        if c and c[0] == key and os.path.isfile(c[1]):
            continue
        todo.append((p, key, head))
    if not todo:
        return
    lines = _heads([container_path(p) for p, _, _ in todo])
    if lines is None:
        return
    bad = []
    for (p, key, head), line in zip(todo, lines):
        if line.strip() == "OK %d %s" % (len(head), head.hex()):
            _READ_OK[p] = key
            _drop_clone(p)
        else:
            bad.append((p, key, head, _seen(line)))
    if not bad:
        return
    _prune_clones()
    tried = [(p, key, head, seen, _clone(p)) for p, key, head, seen in bad]
    made = [t for t in tried if t[4]]
    lines = _heads([container_path(t[4]) for t in made]) or []
    good = set()
    for t, line in zip(made, lines):
        if line.strip() == "OK %d %s" % (len(t[2]), t[2].hex()):
            good.add(t[0])
    refused = []
    for p, key, head, seen, dst in tried:
        if p in good:
            _CLONES[p] = (key, dst)
            if log:
                log("%s is there in the Linux container but %s (macOS keeps "
                    "the container engine out of that folder), so the tools "
                    "read a clone of it in the app's cache instead: made in "
                    "an instant, and it takes no extra space."
                    % (os.path.basename(p), seen))
        else:
            if dst:
                _drop_clone(p)
            refused.append((p, seen))
    if refused:
        raise Unreadable(refused)


def remap_argv(argv):
    """*argv* (a container exec, its shell line last) with every file
    :func:`settle_reads` cloned named by its clone instead."""
    if not _CLONES or not argv or not isinstance(argv[-1], str):
        return argv
    line = argv[-1]
    for p, (_key, dst) in list(_CLONES.items()):
        to = container_path(dst)
        line = re.sub(re.escape(container_path(p)) + r"(?=$|[\s'\";|&)<>+])",
                      lambda _m, t=to: t, line)
    if line == argv[-1]:
        return argv
    return list(argv[:-1]) + [line]


def ensure_container(paths, repo_src, log=None):
    """Make sure a container is up that can see every path in *paths*.

    Restarted when it does not cover them all: a bind mount is fixed at
    ``docker run``, so a second run against an ISO on another volume would
    otherwise find nothing there.  And when the IMAGE changes, which is how a machine
    that already had an arm64 one stops using it (PAD-193).

    And it has to SEE what it mounts (PAD-885, :func:`unseen_mounts`):
    checked on every run, a container kept from an earlier one included,
    since that one was mounted the same way.  One that cannot is removed
    and the run stops here with the way to share the folders.

    What it sees it must also READ (PAD-1630): the tab calls
    :func:`settle_reads` with the run's input files once this is done.

    A restart ends whatever runs in there, so it is refused (:class:`Busy`)
    while another page's run holds the container (:func:`hold`).

    Under :data:`_LOCK`: a Build asked for while a preview's worker is in
    :func:`ensure_ready_container` would otherwise ``rm -f`` and ``run`` the
    same container name beside it, and one of the two ``docker run`` calls
    fails on the name.
    """
    with _LOCK:
        _ensure_container(paths, repo_src, log)
        _PREVIEW_REFUSED.clear()
        _BUILD_FAILED.clear()
        _PREVIEW_REASON.clear()
        _UNREADABLE_SAID.clear()


def _ensure_container(paths, repo_src, log):
    reason = unavailable_reason()
    if reason:
        raise RuntimeError(reason)
    ensure_image(log)
    if not (held() and repo_src in _STAGED):
        # never rewritten under a run: bash reads its script as it goes
        stage_rig(repo_src)
        _STAGED.add(repo_src)
    want = mount_points(paths)
    kept = _serves(want)
    if not kept:
        _start_container(want)
    unseen = unseen_mounts([cache_root()] + want)
    if unseen and kept and not held():
        # a disk plugged in after the container started is not in its view of
        # the folder above it: one started now has it
        _start_container(want)
        unseen = unseen_mounts([cache_root()] + want)
    if unseen:
        if not held():
            _docker(["rm", "-f", CONTAINER], timeout=30)
        raise Unshared(unseen)


def _serves(want):
    """Whether the container is up, on this image, with every folder of
    *want* mounted: itself or a folder above it.  More than *want* is fine,
    so two pages with different folders do not restart it in turn."""
    have = _running_state()
    if (have is None
            or _strip_sha256(have[0]) != _strip_sha256(_image_field(".Id"))
            or cache_root() not in have[1]):
        return False
    mounts = [m.rstrip("/") + "/" for m in have[1] if m != cache_root()]
    return all(any((d + "/").startswith(m) for m in mounts) for d in want)


def _start_container(want):
    """Start the container with *want* mounted, in place of any there is.
    The folders that one had stay mounted: a restart throws away what a tool
    unpacked in there (a JJP game takes minutes), so two pages with different
    folders must not cause one each time (PAD-2321)."""
    if held():
        raise Busy(want)
    have = _running_state()
    more = sorted(m for m in (have[1] if have else ())
                  if m != cache_root() and m not in want and os.path.isdir(m))
    _docker(["rm", "-f", CONTAINER], timeout=30)
    r = _run_container(want + more)
    if r.returncode != 0 and more:
        _docker(["rm", "-f", CONTAINER], timeout=30)
        r = _run_container(want)        # an old folder is no reason to fail
    if r.returncode != 0:
        err = (r.stderr or r.stdout or "").strip()
        refused = refused_mounts(err, want)
        if refused:
            raise Unshared(refused)
        raise RuntimeError("could not start the Linux toolbox container:\n"
                           + err[-2000:])
    _drop_old_images()      # the container before this one held its image


def _run_container(folders):
    """``docker run`` with *folders* mounted.  -> the finished process."""
    args = ["run", "-d", "--name", CONTAINER, "--privileged",
            "--platform", PLATFORM,
            "-v", "%s:/tmp" % cache_root(),
            "-v", "%s:/root" % ROOT_VOLUME]
    for d in folders:
        args += ["-v", "%s:/host%s" % (d, d)]
    return _docker(args + [IMAGE, "sleep", "infinity"], timeout=60)


class Busy(RuntimeError):
    """The container must restart to reach *folders* and a run is in it."""

    def __init__(self, folders):
        super().__init__(
            "The Linux toolbox is busy with another build. It has to restart "
            "to reach %s, so try again when that build is done."
            % (", ".join(folders) or "your files"))


class Cancelled(RuntimeError):
    """:func:`acquire` was told to stop before the container was up."""


def held():
    """How many runs are using the container now."""
    return _HELD["runs"]


def hold():
    """Keep the container from being restarted until the function this
    returns is called (once or more).  Take it under :data:`_LOCK`, with the
    container just made ready."""
    with _HELD_LOCK:
        _HELD["runs"] += 1
    once = [True]

    def release():
        with _HELD_LOCK:
            if once:
                once.pop()
                _HELD["runs"] -= 1
    return release


def acquire(paths, reads, repo_src, log=None, cancelled=None):
    """Bring the container up for a run and hold it: what a page calls on its
    worker thread before the first ``docker exec`` (PAD-2321: only the
    Multi-boot tab did, and every other page died on "No such container").

    *paths* is every file and folder the run touches, *reads* the files it
    reads.  Pass each command through :func:`remap_argv`, and call what this
    returns when the run is over.  *cancelled* is asked again once the wait
    for the lock and the image build are behind it.  Raises with a sentence
    for the user.  Nothing to do off a Mac.
    """
    if not enabled():
        return lambda: None

    def check():
        if cancelled is not None and cancelled():
            raise Cancelled("canceled")
    with _LOCK:
        check()
        try:
            ensure_container(paths, repo_src, log)
        except Exception:                               # noqa: BLE001
            check()             # the cancel is why the image build failed
            raise
        check()
        settle_reads(reads, log)
        return hold()


@contextlib.contextmanager
def session(paths, reads, repo_src, log=None, cancelled=None):
    """:func:`acquire` as a ``with`` block."""
    release = acquire(paths, reads, repo_src, log, cancelled)
    try:
        yield
    finally:
        release()


def ensure_ready_container(paths, repo_src, log=None):
    """Build :data:`IMAGE` if needed and start or remount the container.
    True when a container that serves *paths* is up afterwards.

    Background warm-up, preview and size-check runs call this on a worker
    thread so the toolbox is ready before the user presses Build.  When the
    container is already up on this image with these folders mounted it
    stops after one ``docker inspect`` and one ``docker image inspect``: no
    ``docker info``, and no copy of the rigs (``tools/spike2_emu`` alone is
    ~50 MB) - :func:`stage_rig` runs once per app session here, and on every
    writing run as before.

    A mount set the engine could not see (:class:`Unshared`) or a failed
    image build is not tried again on the next redraw: that would retry on
    every keystroke.  A writing run (:func:`ensure_container`) clears both.

    The preview then hands its input files to :func:`settle_reads_quietly`.
    """
    want = frozenset(mount_points(paths))
    with _LOCK:
        _PREVIEW_BUSY.pop(want, None)
        try:
            if _serves(want):
                if repo_src not in _STAGED:
                    stage_rig(repo_src)
                    _STAGED.add(repo_src)
                return True
            if want in _PREVIEW_REFUSED or IMAGE in _BUILD_FAILED:
                return False
            if unavailable_reason():
                return False
            if not want:
                # Opening the tab with an empty form warms the image and stages
                # the rig in the background without starting a mountless
                # container that the first picked image would have to replace.
                ensure_image(log)
                if repo_src not in _STAGED:
                    stage_rig(repo_src)
                    _STAGED.add(repo_src)
                return True
            if log:
                log("starting the Linux toolbox container"
                    + (" (mounting %s)..." % ", ".join(sorted(want))
                       if want else "..."))
            _ensure_container(paths, repo_src, log)
        except Busy as exc:
            _PREVIEW_BUSY[want] = str(exc)      # the next redraw asks again
            return False
        except Unshared as exc:
            _PREVIEW_REFUSED.add(want)
            _PREVIEW_REASON[want] = str(exc)
            return False
        except Exception as exc:                        # noqa: BLE001
            _BUILD_FAILED.add(IMAGE)
            _PREVIEW_REASON[None] = (
                "The Linux toolbox could not start, so the preview and the "
                "size check stay blank. The container engine said: %s"
                % (str(exc).strip()[-600:] or type(exc).__name__))
            return False
    return True


def preview_reason(paths):
    """Why :func:`ensure_ready_container` last said False for *paths*: a
    sentence for the Log, or "" when no start was refused (the image is
    simply not built yet).  The preview says it once, where it used to say
    only "the size check failed (exit 1)" (PAD-2228)."""
    want = frozenset(mount_points(paths))
    if want in _PREVIEW_BUSY:
        return _PREVIEW_BUSY[want]
    if want in _PREVIEW_REFUSED:
        return _PREVIEW_REASON.get(want, "")
    if IMAGE in _BUILD_FAILED:
        return _PREVIEW_REASON.get(None, "")
    return ""


def settle_reads_quietly(reads, log=None):
    """:func:`settle_reads` for a preview: never raises, and says a file it
    cannot make readable once per session, not on every redraw."""
    try:
        settle_reads(reads, log)
    except Unreadable as exc:
        msg = str(exc)
        if msg not in _UNREADABLE_SAID:
            _UNREADABLE_SAID.add(msg)
            if log:
                log(msg)
    except Exception:                                   # noqa: BLE001
        pass


#: Held by :func:`ensure_container` and :func:`ensure_ready_container`: the
#: UI thread's writing run and the preview's worker share one container.
_LOCK = threading.RLock()

#: Runs using the container (:func:`hold`).  A lock of its own, so a run that
#: ends never waits for an image build another page has in flight.
_HELD = {"runs": 0}
_HELD_LOCK = threading.Lock()

#: Mount sets a preview could not have because a run held the container.
_PREVIEW_BUSY = {}

#: Mount sets a preview found the engine could not see (see above).
_PREVIEW_REFUSED = set()
#: What :func:`preview_reason` says: the refusal per mount set in
#: :data:`_PREVIEW_REFUSED`, and under None the failure that put the image
#: in :data:`_BUILD_FAILED`.  Cleared with them by a writing run.
_PREVIEW_REASON = {}

#: Images whose background build failed in this session (retried on Build).
_BUILD_FAILED = set()

#: Repo sources :func:`stage_rig` has copied in this app session.
_STAGED = set()

#: :class:`Unreadable` sentences a preview has put in the Log already.
_UNREADABLE_SAID = set()


def exec_argv(line, stdin=False):
    """The argv that runs one shell line in the container.

    No ``sudo`` anywhere: the container's own user is root, which is what
    made this worth doing rather than teaching a GUI to ask for a password
    it could not have used.  ``argv[-1]`` stays the shell line, because the
    tab's Log echoes it with a ``$`` in front.  *stdin*: the line reads what
    the app writes to it (PAD-2726, the test card preview's buttons).
    """
    return [_cli(), "exec"] + (["-i"] if stdin else []) + [CONTAINER, "bash", "-lc", line]


# every tool a multi-boot run starts inside the container (see kill_running)
KILL_PATTERN = (r"[m]kjjpmulti|[m]kmulticard|[e]nsurejjpselect|[m]ount\.sh"
                "|[p]artclone|[x]orriso")
KILL_LINE = ("pkill -TERM -f '%s'; sleep 2; pkill -KILL -f '%s'; true"
             % (KILL_PATTERN, KILL_PATTERN))

#: ...and without the programs a JJP Modes build runs too, for a Cancel while
#: another page's run is in there (PAD-2321)
KILL_LINE_SHARED = KILL_LINE.replace("|[p]artclone|[x]orriso", "")


def kill_running():
    """Stop whatever the container is running.

    ``Popen.kill()`` reaches the ``docker exec`` CLIENT and leaves the
    process inside the container alone - a cancelled build would otherwise
    go on restoring partitions with nothing watching it.

    NOT ``pkill -P 1`` (PAD-218): a ``docker exec`` process's parent is
    outside the container (it reads as 0), and every tool is a grandchild of
    that, so ``-P 1`` matched nothing and Cancel stopped nothing.  The
    cancelled root restore went on, the next run restored into the same
    file beside it, and the first one's rename handed over the second's
    half-written root - which every later build then trusted.  So: match by
    name, whatever the parent, and ``mount.sh`` too (it is what renames a
    finished restore into place).  The ``[x]`` brackets keep the pattern
    from matching this very ``bash -lc`` line, which holds its text.
    """
    try:
        _docker(["exec", CONTAINER, "bash", "-lc",
                 KILL_LINE_SHARED if held() > 1 else KILL_LINE], timeout=20)
    except Exception:                                   # noqa: BLE001
        pass


def signal_running(pattern):
    """SIGTERM every process in the container whose command line matches
    *pattern* (bracketed, as :data:`KILL_PATTERN` is): one page's Cancel,
    leaving any other page's run alone."""
    try:
        _docker(["exec", CONTAINER, "bash", "-lc",
                 "pkill -TERM -f '%s'; true" % pattern], timeout=20)
    except Exception:                                   # noqa: BLE001
        pass


def stop():
    """Remove the container (leaves the image and the cache alone)."""
    try:
        _docker(["rm", "-f", CONTAINER], timeout=30)
    except Exception:                                   # noqa: BLE001
        pass
