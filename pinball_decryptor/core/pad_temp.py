"""Every name the app gives what it leaves in the temp folder (PAD-1596).

The space keeper (core/space_keeper.py) and Settings > Manage disk space
(core/host_temp.py) find the app's leftovers in ``%TEMP%`` by name.  Their
list once held ten prefixes while the app made some sixty more, so a crash
or a cancel left those for good and nothing showed them (255 ``pad-modes-*``,
350 ``pad-scenes-*`` and a GB-scale ``spike1_`` image on David's PC).  This
is the one list: host_temp reads it, and tests/test_pad_temp.py fails when a
``mkdtemp(prefix=...)``, ``mkstemp``, ``TemporaryDirectory`` or a folder
joined onto ``tempfile.gettempdir()`` anywhere in the app or its tools uses a
name that is not here.

WHO IS STILL USING IT.  :func:`mkdtemp` is ``tempfile.mkdtemp`` that also
notes, beside the temp folder (``pad_temp_owners``), the process that made
the folder.  The keeper never takes a folder whose maker is still running
(an open tab's scratch, a build that has been going for hours), and takes
one whose maker has died after an hour (:func:`owner_state`) instead of the
day it gives a folder it knows nothing about: nine 1.26 GB King Kong build
folders sat a day after their builds died.

RULES.  A name is *scratch* unless it says otherwise: once its folder has
not changed for a day (an hour when its maker is gone) it is a leftover.
``kept`` folders are caches the app keeps on purpose; they are listed in the
window but never removed whole by the keeper, and ``child_days`` lets the
keeper drop the cache's entries nobody has used for that long.
"""

import json
import os
import re
import sys
import tempfile
from collections import namedtuple

Name = namedtuple("Name", "prefix maker detail exact kept child_days")


def _n(prefix, maker, detail, exact=False, kept=False, child_days=None):
    return Name(prefix, maker, detail, exact, kept, child_days)


STERN = "Stern Pinball"
SHARED = "Shared tooling"
APP = "PAD"
TOOLS = "Emulator tools"

#: The folder beside the app's temp folders that says who made each one.
OWNERS = "pad_temp_owners"

NAMES = (
    # -- Stern ------------------------------------------------------------
    _n("spike2_", STERN, "audio extract / build staging"),
    _n("spike2_card_cache", STERN, "card copies kept for faster rebuilds",
       exact=True, kept=True, child_days=30),
    _n("spike2_clip_cache", STERN, "video clips kept for faster rebuilds",
       exact=True, kept=True, child_days=30),
    _n("spike2_bc3_cache", STERN, "encoded pictures kept for faster rebuilds",
       exact=True, kept=True, child_days=30),
    _n("spike2_code_cache", STERN, "compiled objects kept for faster rebuilds",
       exact=True, kept=True, child_days=30),
    _n("pinball_spike2_params", STERN, "build settings kept for faster rebuilds",
       exact=True, kept=True, child_days=30),
    # PAD-2326 (core/sound_store.py): one file per decoded set; a use touches it
    _n("pad_kept_sounds", SHARED, "decoded sounds kept for faster extracts",
       exact=True, kept=True, child_days=30),
    # PAD-1598: a cache, not scratch - Stern's card lists, menus read off a card, and a Spooky
    # update's unpacked layer and member list (one per update, keyed by its content).  As
    # scratch the keeper took it whole a day after the last build, and the next plan of a
    # Stern multi-boot read every card again
    _n("pinball_spike2_multiboot", SHARED,
       "Multi-boot card lists and unpacked updates kept for faster rebuilds",
       exact=True, kept=True, child_days=30),
    _n("spike1_", STERN, "Spike 1 flat image staging"),
    _n("spike3_loop_", STERN, "a mode's music made into a loop for a Spike 3 card"),
    _n("pad_gdre_", STERN, "GDRE Tools download staging for a Spike 3 Godot project"),
    _n("pad_vmrun", SHARED, "video mode engine runner, built once per engine version",
       exact=True, kept=True, child_days=30),
    _n("pad_vm_", SHARED, "video mode text harness scratch"),
    _n("pad_clip_", APP, "a video clip being cut for the running game"),
    _n("pad_mode_layout_", STERN, "a mode's own picture shown in the screen layout editor"),
    _n("pad-balance-", SHARED, "the modes a Balance trial is tried with"),
    _n("pad_modefile_", SHARED, "a mode being loaded from a file or fitted to another game"),
    _n("pad_theora_", SHARED, "the one-second clip that tells whether ffmpeg makes Theora whole"),
    _n("pad_vmodes_", APP, "Video modes tab art staging"),
    _n("vmmatch-", STERN, "video mode match check: the runtime built beside the engine"),
    _n("pad_play_", SHARED, "a project's changes for the emulator (PAD-2770)"),
    _n("pad_appkg_", SHARED, "American Pinball update rebuilt with a video mode"),
    _n("pad_engine_", STERN, "Emulate tab game staging"),
    _n("pad-network-", STERN, "network settings staging"),
    _n("pad_network_", STERN, "network settings hand-over"),
    _n("pad_srcfind_", STERN, "Find originals video staging"),
    _n("pad_spk_", STERN, "Spike 3 speaker staging"),
    _n("pad_coopfilm_", STERN, "co-op card video frames"),
    _n("pad_spk2_", STERN, "Spike 2 package unpacking"),
    _n("pad_s3_snd_", STERN, "Spike 3 sound staging"),
    _n("image_sound_selftest_", STERN, "Spike 3 sound self-test"),
    _n("pad-modes-", STERN, "Modes tab scratch"),
    _n("pad-card-modes-", STERN, "modes read from a card"),
    _n("pad_testcard_", STERN, "Test card staging"),
    # Simon (2026-12-12): the Networked machines tab's boot menu pictures, read off each machine
    _n("pad_netmachines", STERN, "boot menu pictures read off machines on the network", exact=True),
    # Simon (2026-11-26): the Multi-boot tab's TEST CARD entry - the Test card tab's list staged for the build
    _n("pad_multiboot_testcard", STERN, "Multi-boot TEST CARD entry staging", exact=True),
    # Simon (2026-12-22): one project's pictures and scenes on their way into another
    _n("pad_merge_", STERN, "merging two projects"),
    _n("pad_diffpack_", STERN, "a pack of differences being saved or opened"),
    _n("pad_groups_", SHARED, "mode groups being carried to another project"),
    _n("pad_reel_", SHARED, "share reel staging"),
    _n("pad-names-", SHARED, "a recorded game's name tables"),
    _n("pad_fh2_", SHARED, "Funhouse 2.0 videos taken from an update beside the game"),
    _n("pad_cabstock_", STERN, "cabinet lights staging"),
    _n("pad_cabrec_", STERN, "cabinet lights recording"),
    _n("pad_sidx_", STERN, "sound index hand-over"),
    _n("pad_replace_", STERN, "Partition Explorer replace over a hole"),
    _n("pad_game_", STERN, "title read staging"),
    _n("pad_s3prog_", STERN, "Spike 3 settings: patched game program for its .sidx record"),
    _n("pad_s3keys_", STERN, "Spike 3 multi-boot: the game program its cabinet buttons are read from"),
    _n("pad_card_size_", STERN, "card size check"),
    _n("pad_scbin_", STERN, "scene code copy"),
    _n("pad-film-cut-", STERN, "Film cut staging"),
    _n("pad_soundlog_stage_", STERN, "Emulate sound log staging"),
    _n("pad-rules-sheet", STERN, "rules sheet PDFs", exact=True),
    _n("pad_card_preview", STERN, "card menu previews",
       exact=True, kept=True, child_days=7),
    _n("pad-webui-multiboot", STERN, "Multi-boot pictures", exact=True,
       kept=True),
    _n("pad_speak_", STERN, "spoken scores staging"),
    _n("pad_attract_quiet.wav", STERN, "quiet attract sound", exact=True),
    # -- other makers -----------------------------------------------------
    _n("williams_", "Williams DMD render", "DMD / video render"),
    _n("cc_", "Chicago Gaming Company", "Cactus Canyon scratch"),
    _n("cc_dcs_", "Chicago Gaming Company", "Cactus Canyon DCS scratch"),
    _n("cc_anim_", "Chicago Gaming Company", "Cactus Canyon video render"),
    _n("pad_cgc_libs_", "Chicago Gaming Company", "game library staging"),
    _n("pad_cgc_edit_", "Chicago Gaming Company", "card edit staging"),
    _n("pad_cgc_defaults_", "Chicago Gaming Company", "default settings staging"),
    _n("pad_cgc_ra_", "Chicago Gaming Company", "network and score feed staging"),
    _n("pad_cc_usb_", "Chicago Gaming Company", "USB stick staging"),
    _n("pad_pf_bnk_", "Chicago Gaming Company", "Pulp Fiction sound bank staging"),
    _n("pad_aaiw_", "Dutch Pinball", "Alice in Wonderland staging"),
    _n("pad_tbl_", "Dutch Pinball", "The Big Lebowski settings database copy"),
    _n("pad_totan_", "Pedretti Gaming",
       "Tales of the Arabian Nights Remake update staging"),
    _n("pad_s1_vmode_", STERN, "Spike 1 video mode grown into the game program (Write)"),
    _n("pad_s1grow_", STERN, "Spike 1 sounds grown longer in the game program (Write)"),
    _n("pad_s1_early_", STERN, "2012 home model card put back together (Write)"),
    _n("pad_s1_modes_", STERN, "Spike 1 custom modes grown into the game program (Write)"),
    _n("pad_s1_boot_", STERN, "Spike 1 boot menu grown into the game program"),
    _n("pad_s1_host_", STERN, "Spike 1 boot menu program being made (Multi-boot)"),
    _n("pad_clip_", APP, "recorded game video"),
    _n("pad_card_", STERN, "a multi-boot card's files being put together"),
    _n("pad_reqmap_", STERN, "DJ Mixer request map read from the card"),
    _n("pad_godot_text_", STERN, "Godot game files patched with Text-tab edits"),
    _n("pad_pbtext_", "Pinball Brothers", "game programs patched with Text-tab edits"),
    _n("pad_pb_modes_", "Pinball Brothers", "custom modes update staging"),
    _n("pad_ap_modes_", "American Pinball", "custom modes going into an update (Write)"),
    _n("pad_alice_modes_", "Dutch Pinball", "Alice's custom modes packed for an update (Write)"),
    _n("pad_dp_modes_", "Dutch Pinball", "custom modes checked beside an update (Write)"),
    _n("pad_jjp_title_", "Jersey Jack Pinball", "custom modes going into a card (Write)"),
    _n("spooky_", "Spooky Pinball", "build scratch"),
    _n("pad_spooky_card_", "Spooky Pinball", "SD card image, made for Flash"),
    _n("pad_spooky_godot_", "Spooky Pinball", "Godot game programs rebuilt for the card"),
    _n("pad_spkmulti", "Spooky Pinball", "Multi-boot update index",
       exact=True, kept=True),
    _n("jjp_", "Jersey Jack Pinball", "staging"),
    _n("pad-ra-", "Jersey Jack Pinball", "remote access staging"),
    _n("pad_jjp_usb_", "Jersey Jack Pinball", "USB stick hand-over"),
    _n("pad_jjp_pic_", "Jersey Jack Pinball", "replacement image recompress"),
    _n("pad_jjp_keyclient_", "Jersey Jack Pinball", "key borrowing set-up sent to a machine"),
    _n("pad_jjp_machinestick_", "Jersey Jack Pinball", "one USB stick for modes, remote access and key borrowing"),
    _n("pad_jjp_modesnet_", "Jersey Jack Pinball", "custom modes built for the one USB stick"),
    _n("pad_sam_", "Williams / Stern SAM", "ROM capture staging"),
    _n("pad_ap_playfield.log", "American Pinball", "playfield log",
       exact=True),
    _n("pad_ap_stop_", "American Pinball", "playfield window's Stop emulator request"),
    # -- the app's own ----------------------------------------------------
    _n("pad_godot_scenes", APP, "Scenes tab pictures of Godot scenes",
       exact=True, kept=True, child_days=1),
    _n("pad_ap_screens", APP, "Scenes tab pictures of American Pinball screens",
       exact=True, kept=True, child_days=1),
    _n("pad-ffmpeg-", SHARED, "ffmpeg helper"),
    _n("pad_iso_", SHARED, "ISO mount"),
    _n("pad_flash_", SHARED, "card write hand-over"),
    _n("pad_read_", SHARED, "card read hand-over"),
    _n("pad_logs_", SHARED, "machine logs hand-over"),
    _n("pad_remote_", SHARED, "remote set-up hand-over"),
    _n("pad-remote-", SHARED, "remote set-up staging"),
    _n("pad-share-", SHARED, "shared build staging"),
    _n("pad-ssh-", SHARED, "card over the network staging"),
    _n("pad_grow_", SHARED, "card grow staging"),
    _n("pad_debugfs_", SHARED, "the commands that put files on a card"),
    _n("pad_luks_", SHARED, "encrypted card staging"),
    _n("pad_pinned_", SHARED, "card grow check"),
    _n("pad_remove_", SHARED, "card files taken off"),
    _n("pad_project_", SHARED, "the project a card or update carries, while it is made or read"),
    _n("pad_bundle_", SHARED, "the project for the card, a file at a time"),
    _n("pad_project_", STERN, "the project put on the card"),
    _n("pad_livesound_", STERN, "a sound being made ready to play on a running game"),
    _n("pad_restore_", STERN, "the project read off a card"),
    _n("pad-game-", APP, "game file export"),
    _n("pad-game-code-", APP, "game file code staging"),
    _n("pad_fh2_", "Pedretti Gaming", "video clips out of the updates beside a Funhouse 2.0 one"),
    _n("pad-names-", APP, "a recorded game's name tables, while its timeline is read"),
    _n("pad_vidbudget_", APP, "video fitting staging"),
    _n("pad_vidpieces_", APP, "a long video clip being converted in pieces"),
    _n("pad_vidq_", APP, "video quality check / source search clips"),
    _n("pad-encprobe-", APP, "video encoder check"),
    # PAD-2080: a mod pack shared without movie and music clips, or rebuilt from your own copies
    _n("pad-ownmedia-", APP, "mod pack clips left out or rebuilt from your own movies and music"),
    _n("pad-decprobe-", APP, "video decoder check"),
    _n("pad-audio-", APP, "Audio tab scratch"),
    _n("pad-songcut-", APP, "Audio tab: the song open in Use part of a song"),
    _n("pad-mixdesk-", APP, "Audio tab: the sounds open in the Mix desk"),
    _n("pad-fonts-", APP, "Text fonts scratch"),
    _n("pad-attract-look-", APP, "Attract slide look previews"),
    _n("pad-attract-play-", APP, "Attract play-through pictures"),
    _n("pad-scenes-", APP, "Scenes tab scratch"),
    _n("pad-card-", APP, "card file association"),
    _n("pad_pex_", APP, "Partition Explorer preview"),
    _n("pad_diskpart_", APP, "WSL disk script"),
    _n("pad_bof_", "Barrels of Fun", "game program staging"),
    _n("pad-update-", APP, "update download staging"),
    _n("pad-voice-", APP, "Voice studio takes"),
    _n("pad-translate-", APP, "Translate: callouts spoken before they are applied"),
    _n("pad-voices-", APP, "Lines spoken for a group of callouts"),
    _n("pad-swap-", APP, "update swap staging"),
    _n("pad-splash-", APP, "update splash"),
    _n("pad-report-machine-", APP, "machine logs for a problem report"),
    _n("pad_prereq_", APP, "installer staging"),
    _n("pad_prereqs_started_", APP, "installer started marker"),
    _n("pad-wsl-start-failed", APP, "Linux did not start: Install Missing checks WSL",
       exact=True),
    _n("pad_colour_luts", APP, "color profile tables", exact=True, kept=True),
    _n("pad-video-preview", APP, "video previews", exact=True, kept=True),
    _n("pad-sharpen-", APP, "Sharpen with AI, the check that it runs here"),
    _n("pad-still-clip-", APP, "Bring a picture to life, the clip while it is being made"),
    _n("pad-cutting-room-", APP, "Cutting room, the parts while they are being joined"),
    _n("pad-year-", APP, "a year in review video, its sound while the video is written"),
    _n("pad-cutout-", APP, "Cut out the subject, the picture while its window is open"),
    _n("pad-lines-", APP, "Lines for the callouts, a film's lines while they are cut and read"),
    _n("pad-hear-", APP, "Lines for the callouts, the sound the graphics card listens to"),
    _n("pad-change-", APP, "a mode changed while its game runs, the new build on its way in"),
    _n("pad-apron-", APP, "apron cards, the previews while the window is open"),
    _n("pad-apron-cards", APP, "apron cards opened for printing", exact=True),
    _n("pad-translite-", APP, "the translite, its preview while the window is open"),
    _n("pad-audits-", APP, "a machine's audits database while it is read"),
    _n("pad-made-", APP, "Make a picture, the pictures while its window is open"),
    _n("pad-clips-made-", APP, "Make a clip, the clips while its window is open"),
    _n("pad-sounds-made-", APP, "Make a sound, the sounds while its window is open"),
    _n("pad-webui-screen", APP, "machine screen pictures", exact=True),
    _n("pad_vpx_register.log", APP, "Visual Pinball set-up log", exact=True),
    _n("pad_update_swap_failed.txt", APP, "why the last update did not finish",
       exact=True, kept=True),
    _n("pad_mode_crashes.txt", APP, "crashes in your modes, as last shown", exact=True),
    _n("pad-draft-", APP, "Draft from a movie, a song being cut"),
    _n("pad-record-", APP, "a clip being recorded"),
    _n("pad_playfield_rig", APP, "Emulate playfield log"),
    _n("pad-vpx-fetched", TOOLS, "Visual Pinball fetched files", exact=True),
    # -- the emulator tools (most run in the Linux side's /tmp) -------------
    _n("mode_p2.", TOOLS, "modes install, a copy of the card's system partition"),
    _n("mkmulticard.", TOOLS, "Spike 2 multi-boot build"),
    _n("mkjjpmulti_", TOOLS, "JJP multi-boot build"),
    _n("mkjjpmodes_", TOOLS, "JJP modes build"),
    _n("audio_key_carry_", TOOLS, "audio key carry check"),
    _n("padmodes_rt_", TOOLS, "JJP modes runtime"),
    _n("clip_sounds_", TOOLS, "clip sounds"),
    _n("ledgridtest_", TOOLS, "LED grid test"),
    _n("ledratetest_", TOOLS, "LED rate test"),
    _n("menuprobe_", TOOLS, "service menu probe"),
    _n("padpf-", TOOLS, "playfield view"),
    _n("spkinspect.", TOOLS, "Spooky multi-boot check"),
    _n("spkgpg.", TOOLS, "Spooky signing"),
    _n("pad2368_", TOOLS, "pinHeck stock mode check"),
    _n("i420check", TOOLS, "video check", exact=True),
    _n("vidcheck_shm", TOOLS, "video check", exact=True),
    _n(OWNERS, APP, "who made each temp folder", exact=True, kept=True),
)

_EXACT = {n.prefix: n for n in NAMES if n.exact}
_PREFIXED = sorted((n for n in NAMES if not n.exact),
                   key=lambda n: len(n.prefix), reverse=True)


def lookup(name):
    """The :data:`NAMES` entry *name* (a temp folder's base name) belongs
    to - an exact name first, then the longest prefix - or ``None``."""
    hit = _EXACT.get(name)
    if hit is not None:
        return hit
    for n in _PREFIXED:
        if name.startswith(n.prefix):
            return n
    return None


def temp_dir():
    return tempfile.gettempdir()


# ---------------------------------------------------------------------------
# Who made it
# ---------------------------------------------------------------------------

def owners_dir():
    return os.path.join(temp_dir(), OWNERS)


def _started(pid):
    """When process *pid* started (an opaque number, the same every time it
    is asked), or ``None`` when that cannot be told."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.windll.kernel32
            h = k32.OpenProcess(0x1000, False, int(pid))
            if not h:
                return None
            try:
                ft = [wintypes.FILETIME() for _ in range(4)]
                if not k32.GetProcessTimes(h, *[ctypes.byref(f) for f in ft]):
                    return None
                return (ft[0].dwHighDateTime << 32) | ft[0].dwLowDateTime
            finally:
                k32.CloseHandle(h)
        with open("/proc/%d/stat" % int(pid), "rb") as f:
            stat = f.read()
        return int(stat.rsplit(b")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError, AttributeError):
        return None


def pid_alive(pid, started=None):
    """Process *pid* is running - and, when *started* is given and can be
    read, is the same process that was (a pid can be reused).  Never sends
    a signal: on Windows ``os.kill(pid, 0)`` ends the process."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        h = k32.OpenProcess(0x1000, False, pid)
        if not h:
            # 5 = access denied: a process is there, it is just not ours
            return ctypes.get_last_error() == 5 and started is None
        try:
            code = ctypes.c_ulong()
            if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                return False
            if code.value != 259:                       # STILL_ACTIVE
                return False
        finally:
            k32.CloseHandle(h)
    else:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            pass
        except OSError:
            return False
    if started is not None:
        now = _started(pid)
        if now is not None and now != started:
            return False
    return True


def mark_owner(path, pid=None):
    """Note that process *pid* (this one) made *path*, a folder in the temp
    folder.  Best effort: a failure only means the keeper waits the day."""
    pid = os.getpid() if pid is None else int(pid)
    try:
        os.makedirs(owners_dir(), exist_ok=True)
        rec = os.path.join(owners_dir(), os.path.basename(path.rstrip("\\/")))
        with open(rec, "w", encoding="utf-8") as f:
            json.dump({"pid": pid, "started": _started(pid)}, f)
    except OSError:
        pass


def forget_owner(name):
    try:
        os.remove(os.path.join(owners_dir(), os.path.basename(name)))
    except OSError:
        pass


def owner_state(name):
    """``"alive"`` while the process that made temp folder *name* runs,
    ``"dead"`` once it has ended, ``None`` when nobody said (made before
    PAD-1596, by a tool, or by ``tempfile`` directly)."""
    try:
        with open(os.path.join(owners_dir(), os.path.basename(name)),
                  encoding="utf-8") as f:
            rec = json.load(f)
        pid = rec["pid"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return "alive" if pid_alive(pid, rec.get("started")) else "dead"


def prune_owners():
    """Drop the notes of folders that are gone.  Returns how many."""
    d, td, gone = owners_dir(), temp_dir(), 0
    try:
        names = os.listdir(d)
    except OSError:
        return 0
    for n in names:
        if not os.path.lexists(os.path.join(td, n)):
            try:
                os.remove(os.path.join(d, n))
                gone += 1
            except OSError:
                pass
    return gone


def _in_temp(dir):
    if dir is None:
        return True
    try:
        return (os.path.normcase(os.path.realpath(dir))
                == os.path.normcase(os.path.realpath(temp_dir())))
    except (OSError, TypeError, ValueError):
        return False


def mkdtemp(suffix=None, prefix=None, dir=None):
    """``tempfile.mkdtemp`` for the app: *prefix* must be one of
    :data:`NAMES` (the test says so), and a folder made in the temp folder
    is noted as this process's (:func:`mark_owner`)."""
    path = tempfile.mkdtemp(suffix=suffix, prefix=prefix, dir=dir)
    if _in_temp(dir):
        mark_owner(path)
    return path


#: A cache entry being written beside its final name (``<key>.tmp<pid>``).
_TMP_PID = re.compile(r"\.tmp\.?(\d+)$")     # <key>.tmp<pid>, or the multi-boot tools' <key>.tmp.<pid>


def tmp_writer(name):
    """The pid in a ``<name>.tmp<pid>`` (or ``.tmp.<pid>``) half-written cache entry, or None."""
    m = _TMP_PID.search(name)
    return int(m.group(1)) if m else None
