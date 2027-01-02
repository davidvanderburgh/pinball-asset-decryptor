#!/usr/bin/env bash
# Build AppImage for Pinball Asset Decryptor.
# Requirements: Python 3.10+, wget (for appimagetool), file.
# Tested on Ubuntu 22.04 / 24.04.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
VERSION=$(python3 -c "import sys; sys.path.insert(0,'$ROOT_DIR'); from pinball_decryptor import __version__; print(__version__)")
ARCH="$(uname -m)"

echo "=== Building Pinball Asset Decryptor v${VERSION} for Linux (${ARCH}) ==="

BUILD_DIR="$SCRIPT_DIR/build_linux"
APPDIR="$BUILD_DIR/AppDir"
rm -rf "$BUILD_DIR"
mkdir -p "$BUILD_DIR" "$APPDIR"

# --- PyInstaller build --------------------------------------------------
echo "Installing build deps..."
# Install the FULL runtime dep set (requirements/requirements.txt: unicorn / capstone /
# numpy / zstandard / pycryptodome / Pillow) PLUS the build-only extras
# (pyinstaller, the UnityPy/fsb5/pyogg Godot-asset libs) and faster-whisper.
# Must stay in sync with requirements/requirements.txt -- a runtime dep missing here means
# PyInstaller's --collect-all / import analysis collects nothing and the
# AppImage silently ships without it (this is how Stern's unicorn/capstone/
# numpy went missing on the frozen builds).  Absolute path: this runs before
# the `cd "$ROOT_DIR"` below.
pip3 install --user -r "$ROOT_DIR/requirements/requirements.txt" -r "$ROOT_DIR/requirements/requirements-build.txt" -r "$ROOT_DIR/requirements/requirements-ui.txt"

echo "Running PyInstaller..."
cd "$ROOT_DIR"
# See installer/build_macos.sh for the rationale.  The plugins are
# loaded dynamically via importlib.import_module(<string>) in
# core/registry.py, so each one needs an explicit --hidden-import.
# --collect-submodules silently no-ops in PyInstaller 6.x for
# packages added via --paths; the explicit per-plugin list is the
# bulletproof mechanism.
#
# Pillow gets --collect-all, not a couple of --hidden-imports: the plugins
# are loaded by name and the native .so files are not reachable by static
# analysis (v0.86-v0.88 shipped half a Pillow).  tkinter is EXCLUDED: the
# app is a web page in a native window since the web UI cut-over, and
# PIL.ImageTk would otherwise drag Tcl/Tk into the bundle for nothing.
# The web UI's modules: its tabs are imported by name (webui/tabs/__init__.py
# TABS), which PyInstaller's tracer cannot see, so every module is named here.
WEBUI_HIDDEN=""
for f in "$ROOT_DIR"/pinball_decryptor/webui/*.py "$ROOT_DIR"/pinball_decryptor/webui/tabs/*.py; do
    rel="${f#"$ROOT_DIR"/}"
    mod="${rel%.py}"
    mod="${mod//\//.}"
    mod="${mod%.__init__}"
    WEBUI_HIDDEN="$WEBUI_HIDDEN --hidden-import $mod"
done

# The app's own files, as plain files beside the archive, exactly as the
# Windows installer ships them ({app}\pinball_decryptor).  PyInstaller packs
# only the compiled modules, and plenty reads the files themselves: the page's
# js, data, C sources, the modules the rigs' bare python3 imports, and
# webui/modes_proc.py, which makes four makers' Modes tabs from another tab's
# source.  These used to be listed one by one, and each file somebody forgot
# was a tab that worked everywhere but in the packaged app (PAD-2259: no
# Modes tab at all on a Mac).  The app still imports from the archive first.
STAGE_DIR="$BUILD_DIR/stage"
rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR"
tar -C "$ROOT_DIR" --exclude '__pycache__' --exclude '*.pyc' -cf - pinball_decryptor \
    | tar -C "$STAGE_DIR" -xf -

pyinstaller \
    --name "pinball-decryptor" \
    --windowed \
    --paths "$ROOT_DIR" \
    --add-data "$STAGE_DIR/pinball_decryptor:pinball_decryptor" \
    `# The Spike 2 emulator rig. The Emulate tab resolves it relative to the` \
    `# package, so it lands where emulate_tab.DEFAULT_RIG_DIR looks. Native` \
    `# Linux is a first-class host for it: the chroot, qemu-user, the node bus` \
    `# and the GL host have nothing Windows-specific in them, and what does -` \
    `# the playfield as a Windows process, the audio bridge - are WSL` \
    `# workarounds the Linux path skips.` \
    --add-data "$ROOT_DIR/tools/spike2_emu:tools/spike2_emu" \
    `# The Spike 3 rig (PAD-1090) and what its card store loads by path: the` \
    `# LUKS2/OTP code (the app's own Spike 3 decryption loads it too).` \
    --add-data "$ROOT_DIR/tools/spike3_emu:tools/spike3_emu" \
    `# The replay clock and runner every rig shares (PAD-2376); Spike 3 builds from it.` \
    --add-data "$ROOT_DIR/tools/replay:tools/replay" \
    --add-data "$ROOT_DIR/tools/rewind:tools/rewind" \
    `# The guide pages the help search reads (PAD-2632, core/help_search.py).` \
    --add-data "$ROOT_DIR/docs/guide:docs/guide" \
    --add-data "$ROOT_DIR/tools/stern-spike-3/tools/luks_otp.py:tools/stern-spike-3/tools" \
    `# The tool folders the Modes tabs load by path: every maker's mode builder,` \
    `# its ports and its example modes, and the emulator folders those read` \
    `# (switch maps, title tables). Same list as pinball_decryptor.iss, which` \
    `# tests/test_installer.py holds both scripts to (PAD-2259).` \
    --add-data "$ROOT_DIR/tools/proc_modes:tools/proc_modes" \
    --add-data "$ROOT_DIR/tools/mode_ties:tools/mode_ties" \
    --add-data "$ROOT_DIR/tools/pb_modes:tools/pb_modes" \
    --add-data "$ROOT_DIR/tools/cgc_emu:tools/cgc_emu" \
    --add-data "$ROOT_DIR/tools/cgcpf_emu:tools/cgcpf_emu" \
    --add-data "$ROOT_DIR/tools/pedretti_emu:tools/pedretti_emu" \
    --add-data "$ROOT_DIR/tools/p2k_emu:tools/p2k_emu" \
    --add-data "$ROOT_DIR/tools/xbox_emu:tools/xbox_emu" \
    --add-data "$ROOT_DIR/tools/padvm:tools/padvm" \
    --add-data "$ROOT_DIR/tools/pinheck_emu:tools/pinheck_emu" \
    --add-data "$ROOT_DIR/tools/spike1_emu:tools/spike1_emu" \
    --add-data "$ROOT_DIR/tools/pb_emu:tools/pb_emu" \
    --add-data "$ROOT_DIR/tools/pbio_emu:tools/pbio_emu" \
    --add-data "$ROOT_DIR/tools/ap_emu:tools/ap_emu" \
    --add-data "$ROOT_DIR/tools/proc_emu:tools/proc_emu" \
    --add-data "$ROOT_DIR/tools/rigboard.sh:tools" \
    --add-data "$ROOT_DIR/tools/blkwatch_core.py:tools" \
    --add-data "$ROOT_DIR/tools/modebot_core.py:tools" \
    --add-data "$ROOT_DIR/tools/battlebot_core.py:tools" \
    --add-data "$ROOT_DIR/tools/see_over_game.sh:tools" \
    `# The JJP rig, for the same reason: the JJP Multi-boot tab and installing` \
    `# an ISO onto a game SSD both run tools/jjp_emu/mkjjpmulti.py with python3` \
    `# from beside the package, exactly as they run Spike 2's mkmulticard.py.` \
    `# Neither installer carried it, so both said it was missing (PAD-162).` \
    --add-data "$ROOT_DIR/tools/jjp_emu:tools/jjp_emu" \
    `# The Barrels of Fun rig: the BOF Multi-boot tab runs` \
    `# tools/bof_emu/mkbofmulti.py the same way (PAD-342), and that reads the` \
    `# programs' Godot pack directories with plugins.bof.pck_directory.` \
    --add-data "$ROOT_DIR/tools/bof_emu:tools/bof_emu" \
    `# The Dutch Pinball rig: the Big Lebowski Multi-boot tab runs` \
    `# tools/dp_emu/mkdpmulti.py and ensuredpselect.sh the same way (PAD-853).` \
    --add-data "$ROOT_DIR/tools/dp_emu:tools/dp_emu" \
    `# The Spooky rig: the Spooky Multi-boot tab runs tools/spooky_emu/` \
    `# mkspkmulti.py and ensurespkselect.sh the same way (PAD-980).` \
    --add-data "$ROOT_DIR/tools/spooky_emu:tools/spooky_emu" \
    `# THE PREREQUISITE INSTALLER ITSELF, which this AppImage has never` \
    `# carried. The gear menu's "Install Prerequisites" looks for it beside` \
    `# the package (app.py::_find_prereqs_script_linux) and an AppImage user` \
    `# therefore got "Could not locate install_prerequisites_linux.sh" - so on` \
    `# Linux the ONE automated way to install the emulator's packages was` \
    `# reachable only from a git checkout. ":installer" is the directory that` \
    `# search already looks in, and it puts $SCRIPT_DIR/../tools/spike2_emu` \
    `# right on top of the rig above, which is where that script now goes for` \
    `# the apt repair. install_gdre.sh travels with it because the BOF step` \
    `# runs it by path.` \
    --add-data "$SCRIPT_DIR/install_prerequisites_linux.sh:installer" \
    --add-data "$SCRIPT_DIR/install_gdre.sh:installer" \
    --hidden-import "Crypto" \
    --hidden-import "Crypto.Cipher" \
    --hidden-import "Crypto.Cipher.AES" \
    --hidden-import "Crypto.Util.Padding" \
    --hidden-import "paramiko" \
    --hidden-import "pinball_decryptor.core.remote_send" \
    --hidden-import "pinball_decryptor.core.remote_send_jjp" \
    --hidden-import "pinball_decryptor.core.ssh_jjp" \
    --hidden-import "pinball_decryptor.core.startup_watch" \
    --hidden-import "pinball_decryptor.core.pad_ssh_key" \
    --hidden-import "pinball_decryptor.core.remote_setup" \
    --hidden-import "pinball_decryptor.core.machine_scan" \
    --hidden-import "pinball_decryptor.core.machine_survey" \
    --hidden-import "pinball_decryptor.core.net_look" \
    --hidden-import "pinball_decryptor.webui.shellx_netlook" \
    --hidden-import "pinball_decryptor.webui.machine_card_view" \
    --collect-all "UnityPy" \
    --collect-all "fsb5" \
    --collect-all "pyogg" \
    --collect-all "PIL" \
    --exclude-module "tkinter" \
    --exclude-module "_tkinter" \
    --hidden-import "pinball_decryptor.plugins.pb" \
    --hidden-import "pinball_decryptor.plugins.pedretti" \
    --hidden-import "pinball_decryptor.plugins.pinball2000" \
    --hidden-import "pinball_decryptor.plugins.ap" \
    --hidden-import "pinball_decryptor.plugins.spooky" \
    --hidden-import "pinball_decryptor.plugins.bof" \
    --hidden-import "pinball_decryptor.plugins.jjp" \
    --hidden-import "pinball_decryptor.plugins.jjp.remote_access" \
    --hidden-import "pinball_decryptor.plugins.stern.kept_staging" \
    --hidden-import "pinball_decryptor.plugins.stern.ret_use" \
    --hidden-import "pinball_decryptor.plugins.stern.dj_mixer" \
    --hidden-import "pinball_decryptor.plugins.bof.play_names" \
    --hidden-import "pinball_decryptor.plugins.cgc.play_names" \
    --hidden-import "pinball_decryptor.plugins.pedretti.play_names" \
    --hidden-import "pinball_decryptor.plugins.spooky.play_names" \
    --hidden-import "pinball_decryptor.plugins.stern.play_names1" \
    --hidden-import "pinball_decryptor.plugins.stern.play_names_sam" \
    --hidden-import "pinball_decryptor.plugins.pinmame_classic.sam_play_log" \
    --hidden-import "pinball_decryptor.plugins.cgc" \
    --hidden-import "pinball_decryptor.plugins.williams" \
    --hidden-import "pinball_decryptor.plugins.pinmame_classic" \
    --hidden-import "pinball_decryptor.plugins.dp" \
    --hidden-import "pinball_decryptor.plugins.stern" \
    --hidden-import "pinball_decryptor.plugins.stern.engine" \
    --hidden-import "pinball_decryptor.plugins.stern.dj_mixer" \
    --hidden-import "pinball_decryptor.plugins.stern.game_history" \
    --hidden-import "pinball_decryptor.plugins.stern.quiet_hours" \
    --hidden-import "pinball_decryptor.plugins.stern.play_times" \
    --hidden-import "pinball_decryptor.plugins.stern.race_best" \
    --hidden-import "pinball_decryptor.plugins.stern.duel" \
    --hidden-import "pinball_decryptor.plugins.stern.timed_game" \
    --hidden-import "pinball_decryptor.plugins.stern.dot_anims" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2_starts" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_starts" \
    --hidden-import "pinball_decryptor.plugins.stern.stock_clips" \
    --hidden-import "pinball_decryptor.plugins.stern.stern_downloads" \
    --hidden-import "pinball_decryptor.plugins.stern.full_frame" \
    --hidden-import "pinball_decryptor.plugins.stern.clip_full_frame" \
    --hidden-import "pinball_decryptor.plugins.stern.clip_zoom_list" \
    --hidden-import "pinball_decryptor.plugins.stern.start_menu" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_select" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_boards" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_boxes" \
    --hidden-import "pinball_decryptor.plugins.stern.flipper_techniques" \
    --hidden-import "pinball_decryptor.plugins.stern.start_screen" \
    --hidden-import "pinball_decryptor.plugins.stern.practice_menu" \
    --hidden-import "pinball_decryptor.plugins.stern.gfx_set" \
    --hidden-import "pinball_decryptor.plugins.stern.online_coop" \
    --hidden-import "pinball_decryptor.plugins.stern.battle_build" \
    --hidden-import "pinball_decryptor.plugins.stern.battle_end" \
    --hidden-import "pinball_decryptor.plugins.stern.split_battle" \
    --hidden-import "pinball_decryptor.plugins.stern.emulator_log" \
    --hidden-import "pinball_decryptor.plugins.stern.cards" \
    --hidden-import "pinball_decryptor.plugins.stern.cab_file" \
    --hidden-import "pinball_decryptor.plugins.stern.spike1" \
    --hidden-import "pinball_decryptor.plugins.stern.sam_text" \
    --hidden-import "pinball_decryptor.plugins.stern.godot_text" \
    --hidden-import "pinball_decryptor.plugins.stern.sam_audio" \
    --hidden-import "pinball_decryptor.plugins.stern.sam_feed_patch" \
    --hidden-import "pinball_decryptor.plugins.stern.sam_score_feed" \
    --hidden-import "pinball_decryptor.plugins.pinmame_classic.sam_sound" \
    --hidden-import "pinball_decryptor.plugins.pinmame_classic.sam_play" \
    --hidden-import "pinball_decryptor.plugins.pinmame_classic.sam_switches" \
    --hidden-import "pinball_decryptor.plugins.pinmame_classic.capcom" \
    --hidden-import "pinball_decryptor.plugins.pinmame_classic.capcom_sound" \
    --hidden-import "pinball_decryptor.plugins.stern.sam_images" \
    --hidden-import "pinball_decryptor.plugins.pinmame_classic.sam_art" \
    --hidden-import "pinball_decryptor.plugins.stern.sam_anim_assets" \
    --hidden-import "pinball_decryptor.plugins.pinmame_classic.sam_anim" \
    --hidden-import "pinball_decryptor.plugins.stern.sam_adjustments" \
    --hidden-import "pinball_decryptor.plugins.stern.spike1_adjustments" \
    --hidden-import "pinball_decryptor.plugins.ap.settings" \
    --hidden-import "pinball_decryptor.plugins.dp.settings" \
    --hidden-import "pinball_decryptor.plugins.spooky.settings" \
    --hidden-import "pinball_decryptor.plugins.pb.settings" \
    --hidden-import "pinball_decryptor.plugins.bof.settings" \
    --hidden-import "pinball_decryptor.plugins.jjp.settings" \
    --hidden-import "pinball_decryptor.plugins.cgc.settings" \
    --hidden-import "pinball_decryptor.plugins.pedretti.settings" \
    --hidden-import "pinball_decryptor.plugins.stern.spike1_emulate" \
    --hidden-import "pinball_decryptor.plugins.stern.spike1_images" \
    --hidden-import "pinball_decryptor.plugins.stern.spike1_initials_lights" \
    --hidden-import "pinball_decryptor.plugins.stern.spike1_initials_sounds" \
    --hidden-import "pinball_decryptor.plugins.stern.spike1_text" \
    --hidden-import "pinball_decryptor.plugins.stern.spike1_video_modes" \
    --hidden-import "pinball_decryptor.plugins.stern.spike1_boot" \
    --hidden-import "pinball_decryptor.plugins.stern.spike1_early" \
    --hidden-import "pinball_decryptor.plugins.stern.spike1_room" \
    --hidden-import "pinball_decryptor.plugins.stern.spike1_carry" \
    --hidden-import "pinball_decryptor.plugins.stern.spike1_undo" \
    --hidden-import "pinball_decryptor.plugins.stern.spike1_captions" \
    --hidden-import "pinball_decryptor.plugins.stern.spike1_score_feed" \
    --hidden-import "pinball_decryptor.plugins.stern.whitestar_feed_patch" \
    --hidden-import "pinball_decryptor.plugins.stern.whitestar_score_feed" \
    --hidden-import "pinball_decryptor.plugins.stern.spike1_early" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_card_size" \
    --hidden-import "pinball_decryptor.plugins.stern.sidx" \
    --hidden-import "pinball_decryptor.plugins.stern.run_leave_out" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_godot_project" \
    --hidden-import "pinball_decryptor.plugins.stern.etc2" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_extract" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_card" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_write" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_settings" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_modes" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_c_modes" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_room" \
    --hidden-import "pinball_decryptor.plugins.stern.pokemon_dex" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_music" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_sounds" \
    --hidden-import "pinball_decryptor.plugins.stern.dj_mixer" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_menu" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_c_modes" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_games" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_keys" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_requests" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_godot" \
    --hidden-import "pinball_decryptor.plugins.stern.godot_pck" \
    --hidden-import "pinball_decryptor.plugins.stern.godot_textures" \
    --hidden-import "pinball_decryptor.plugins.stern.dj_mixer" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_sound" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_spk" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2_spk" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2_starts" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_starts" \
    --hidden-import "pinball_decryptor.plugins.stern.dot_anims" \
    --hidden-import "pinball_decryptor.plugins.stern.squashfs" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_sound" \
    --hidden-import "pinball_decryptor.plugins.stern.spks" \
    --hidden-import "pinball_decryptor.plugins.stern.valpatch" \
    --hidden-import "pinball_decryptor.plugins.stern.ext4" \
    --hidden-import "pinball_decryptor.core.ext4_reader" \
    --hidden-import "pinball_decryptor.core.partition_image" \
    --hidden-import "pinball_decryptor.core.clonezilla_image" \
    --hidden-import "pinball_decryptor.core.iso9660" \
    --hidden-import "pinball_decryptor.core.partclone" \
    --hidden-import "pinball_decryptor.plugins.bof.explorer" \
    --hidden-import "pinball_decryptor.plugins.stern.explorer" \
    --hidden-import "pinball_decryptor.plugins.stern.adjustments" \
    --hidden-import "pinball_decryptor.plugins.stern.factory_volume" \
    --hidden-import "pinball_decryptor.plugins.stern.high_scores" \
    --hidden-import "pinball_decryptor.plugins.stern.game_history" \
    --hidden-import "pinball_decryptor.plugins.stern.quiet_hours" \
    --hidden-import "pinball_decryptor.plugins.stern.play_times" \
    --hidden-import "pinball_decryptor.plugins.stern.race_best" \
    --hidden-import "pinball_decryptor.plugins.stern.duel" \
    --hidden-import "pinball_decryptor.plugins.stern.timed_game" \
    --hidden-import "pinball_decryptor.plugins.stern.stock_clips" \
    --hidden-import "pinball_decryptor.plugins.stern.start_menu" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_select" \
    --hidden-import "pinball_decryptor.plugins.stern.flipper_techniques" \
    --hidden-import "pinball_decryptor.plugins.stern.start_screen" \
    --hidden-import "pinball_decryptor.plugins.stern.practice_menu" \
    --hidden-import "pinball_decryptor.plugins.stern.menu_visibility" \
    --hidden-import "pinball_decryptor.plugins.stern.coin_door" \
    --hidden-import "pinball_decryptor.plugins.stern.info" \
    --hidden-import "pinball_decryptor.plugins.stern.compare" \
    --hidden-import "pinball_decryptor.plugins.stern.stock_prints" \
    --hidden-import "pinball_decryptor.plugins.stern.shipped_reads" \
    `# My machines (PAD-783): imported function-locally by webui/shellx_machines.py` \
    --hidden-import "pinball_decryptor.plugins.stern.machine_info" \
    --hidden-import "pinball_decryptor.plugins.stern.machine_scores" \
    --hidden-import "pinball_decryptor.plugins.stern.dot_anims" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2_starts" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_starts" \
    --hidden-import "pinball_decryptor.plugins.jjp.machine_scores" \
    --hidden-import "pinball_decryptor.plugins.pb.machine_scores" \
    --hidden-import "pinball_decryptor.plugins.bof.machine_scores" \
    --hidden-import "pinball_decryptor.plugins.spooky.machine_scores" \
    --hidden-import "pinball_decryptor.plugins.ap.machine_scores" \
    --hidden-import "pinball_decryptor.plugins.dp.machine_scores" \
    --hidden-import "pinball_decryptor.plugins.stern.score_store" \
    --hidden-import "pinball_decryptor.core.machines" \
    --hidden-import "pinball_decryptor.core.code_watch" \
    --hidden-import "pinball_decryptor.plugins.stern.multiimage" \
    --hidden-import "pinball_decryptor.plugins.stern.card_size" \
    --hidden-import "pinball_decryptor.plugins.stern.bank_build" \
    --hidden-import "pinball_decryptor.plugins.stern.bank_reuse" \
    --hidden-import "pinball_decryptor.plugins.stern.bank_songs" \
    --hidden-import "pinball_decryptor.plugins.stern.cabinet_buttons" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_meters" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_drawn" \
    --hidden-import "pinball_decryptor.plugins.stern.dj_mixer" \
    --hidden-import "pinball_decryptor.plugins.stern.image_compact" \
    --hidden-import "pinball_decryptor.core.image_info" \
    --hidden-import "pinball_decryptor.core.hashcache" \
    --hidden-import "pinball_decryptor.core.rawdevice" \
    --hidden-import "pinball_decryptor.plugins.stern.radium" \
    --hidden-import "pinball_decryptor.plugins.stern.progtext" \
    --hidden-import "pinball_decryptor.plugins.stern.progtext64" \
    --hidden-import "pinball_decryptor.plugins.stern.progreloc" \
    --hidden-import "pinball_decryptor.plugins.stern.shader_profile" \
    --hidden-import "pinball_decryptor.plugins.stern.radium_grow" \
    --hidden-import "pinball_decryptor.plugins.stern.ret_use" \
    --hidden-import "pinball_decryptor.plugins.stern.dj_mixer" \
    --hidden-import "pinball_decryptor.plugins.stern.picture_sizes" \
    --hidden-import "pinball_decryptor.plugins.stern.video_sizes" \
    --hidden-import "pinball_decryptor.plugins.stern.layered_test" \
    --hidden-import "pinball_decryptor.plugins.stern.fontrender" \
    --hidden-import "pinball_decryptor.plugins.stern.scene_layout" \
    --hidden-import "pinball_decryptor.plugins.stern.scene_render" \
    --hidden-import "pinball_decryptor.plugins.stern.scene_write" \
    --hidden-import "pinball_decryptor.plugins.stern.scene_tree" \
    --hidden-import "pinball_decryptor.plugins.stern.scene_eval" \
    --hidden-import "pinball_decryptor.plugins.stern.scene_edit" \
    --hidden-import "pinball_decryptor.plugins.stern.scene_share" \
    --hidden-import "pinball_decryptor.plugins.stern.screen_time" \
    --hidden-import "pinball_decryptor.plugins.stern.game_text_layout" \
    --hidden-import "pinball_decryptor.plugins.stern.score_colours" \
    --hidden-import "pinball_decryptor.plugins.stern.text_colour" \
    --hidden-import "pinball_decryptor.plugins.stern.font_copy" \
    --hidden-import "pinball_decryptor.plugins.stern.sidx_append" \
    --hidden-import "pinball_decryptor.plugins.stern.sidx_deliver" \
    --hidden-import "pinball_decryptor.plugins.stern.film_cut" \
    --hidden-import "pinball_decryptor.plugins.stern.flipbooks" \
    `# code_modes belongs to the modes family and every import of it is` \
    `# function-local (engine.py, mode_assets, mode_tryit, the Modes tab),` \
    `# so PyInstaller's tracer never sees it and the frozen bundle shipped` \
    `# without it: the Modes tab, and a Write carrying a code mode, would` \
    `# both die on "No module named ...stern.code_modes". Windows is` \
    `# unaffected - its installer ships the source tree beside an embedded` \
    `# Python, so nothing there is traced at all (PAD-192).` \
    --hidden-import "pinball_decryptor.plugins.stern.code_modes" \
    --hidden-import "pinball_decryptor.plugins.stern.block_modes" \
    --hidden-import "pinball_decryptor.plugins.stern.cab_file" \
    --hidden-import "pinball_decryptor.plugins.stern.video_mode_build" \
    --hidden-import "pinball_decryptor.plugins.stern.video_mode_match" \
    --hidden-import "pinball_decryptor.plugins.stern.machine_settings" \
    --hidden-import "pinball_decryptor.plugins.cgc.video_modes" \
    --hidden-import "pinball_decryptor.core.video_mode.dots" \
    --hidden-import "pinball_decryptor.plugins.stern.blocks_sim" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_from_words" \
    --hidden-import "pinball_decryptor.plugins.stern.rules_sheet" \
    --hidden-import "pinball_decryptor.core.pdf_sheet" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_assets" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_hud" \
    --hidden-import "pinball_decryptor.plugins.stern.cabinet_buttons" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_meters" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_drawn" \
    --hidden-import "pinball_decryptor.plugins.stern.dj_mixer" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_menus" \
    --hidden-import "pinball_decryptor.plugins.stern.more_kaiju" \
    --hidden-import "pinball_decryptor.plugins.stern.battle_select" \
    --hidden-import "pinball_decryptor.plugins.stern.scene_variants" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_project" \
    --hidden-import "pinball_decryptor.plugins.stern.see_in_game" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_select" \
    --hidden-import "pinball_decryptor.plugins.stern.flipper_techniques" \
    --hidden-import "pinball_decryptor.plugins.stern.start_screen" \
    --hidden-import "pinball_decryptor.plugins.stern.practice_menu" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_records" \
    --hidden-import "pinball_decryptor.plugins.stern.saved_progress" \
    --hidden-import "pinball_decryptor.plugins.stern.saved_question" \
    --hidden-import "pinball_decryptor.plugins.stern.video_modes_setting" \
    --hidden-import "pinball_decryptor.plugins.stern.machine_settings" \
    --hidden-import "pinball_decryptor.plugins.stern.auto_update" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_rules" \
    --hidden-import "pinball_decryptor.plugins.stern.boot_flip" \
    --hidden-import "pinball_decryptor.plugins.stern.project_on_card" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_runtime" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_sounds" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_tryit" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_write" \
    --hidden-import "pinball_decryptor.plugins.stern.video_bank" \
    --hidden-import "pinball_decryptor.plugins.stern.clip_files" \
    --hidden-import "pinball_decryptor.plugins.stern.clip_modes" \
    --hidden-import "pinball_decryptor.plugins.stern.clip_shows" \
    --hidden-import "pinball_decryptor.plugins.stern.clip_sounds" \
    --hidden-import "pinball_decryptor.plugins.stern.clip_sounds64" \
    --hidden-import "pinball_decryptor.plugins.stern.clip_seen" \
    --hidden-import "pinball_decryptor.plugins.stern.clip_static" \
    --hidden-import "pinball_decryptor.plugins.stern.clip_variants" \
    --hidden-import "pinball_decryptor.plugins.stern.kept_staging" \
    --hidden-import "pinball_decryptor.plugins.stern.sound_modes" \
    --hidden-import "pinball_decryptor.plugins.stern.jukebox" \
    --hidden-import "pinball_decryptor.plugins.stern.attract_items" \
    --hidden-import "pinball_decryptor.plugins.stern.attract_preview" \
    --hidden-import "pinball_decryptor.plugins.stern.stock_clips" \
    --hidden-import "pinball_decryptor.plugins.stern.portattract" \
    --hidden-import "pinball_decryptor.plugins.stern.media_share" \
    --hidden-import "pinball_decryptor.plugins.stern.menu_settings" \
    --hidden-import "pinball_decryptor.plugins.stern.picture_settings" \
    --hidden-import "pinball_decryptor.plugins.stern.service_menu" \
    --hidden-import "pinball_decryptor.plugins.stern.editions" \
    --hidden-import "pinball_decryptor.plugins.stern.text_modes" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_from_card" \
    --hidden-import "pinball_decryptor.plugins.stern.playfield_art" \
    --hidden-import "pinball_decryptor.plugins.stern.insert_colours" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_script" \
    --hidden-import "pinball_decryptor.plugins.stern.stock_modes" \
    --hidden-import "pinball_decryptor.plugins.stern.stock_mode_tables" \
    --hidden-import "pinball_decryptor.plugins.stern.lampmap" \
    --hidden-import "pinball_decryptor.plugins.stern.lampbase" \
    --hidden-import "pinball_decryptor.plugins.stern.dropbanks" \
    --hidden-import "pinball_decryptor.plugins.stern.mains_check" \
    --hidden-import "pinball_decryptor.plugins.stern.cabinet_model" \
    --hidden-import "pinball_decryptor.plugins.stern.port_derive" \
    --hidden-import "pinball_decryptor.plugins.stern.lampbase" \
    --hidden-import "pinball_decryptor.plugins.stern.dropbanks" \
    --hidden-import "pinball_decryptor.plugins.stern.portgen" \
    --hidden-import "pinball_decryptor.plugins.stern.portshots" \
    --hidden-import "pinball_decryptor.plugins.stern.portchallenge" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_framework" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_blocks" \
    --hidden-import "pinball_decryptor.plugins.stern.stock_reader" \
    --hidden-import "pinball_decryptor.plugins.stern.stock_scan" \
    --hidden-import "pinball_decryptor.plugins.stern.stock_scan_c" \
    --hidden-import "pinball_decryptor.plugins.stern.stock_scan_cpp" \
    --hidden-import "pinball_decryptor.plugins.stern.stock_scan64" \
    --hidden-import "pinball_decryptor.plugins.stern.game_mode_blocks" \
    --hidden-import "pinball_decryptor.plugins.stern.game_mode_start" \
    --hidden-import "pinball_decryptor.plugins.stern.clip_moments" \
    --hidden-import "pinball_decryptor.plugins.stern.portswitch" \
    --hidden-import "pinball_decryptor.plugins.stern.title_reader" \
    --hidden-import "pinball_decryptor.plugins.stern.stock_remap" \
    --hidden-import "pinball_decryptor.plugins.stern.stock_rules64" \
    --hidden-import "pinball_decryptor.plugins.stern.dj_mixer" \
    --hidden-import "pinball_decryptor.plugins.stern.stock_rewrite" \
    --hidden-import "pinball_decryptor.plugins.stern.source_find" \
    --hidden-import "pinball_decryptor.plugins.stern.text_colors" \
    --hidden-import "pinball_decryptor.plugins.stern.text_layout" \
    --hidden-import "pinball_decryptor.plugins.stern.text_fit" \
    --hidden-import "pinball_decryptor.plugins.stern.stock_lines" \
    --hidden-import "pinball_decryptor.plugins.stern.line_groups" \
    --hidden-import "pinball_decryptor.plugins.stern.live_blocks" \
    --hidden-import "pinball_decryptor.plugins.stern.live_send" \
    --hidden-import "pinball_decryptor.plugins.stern.live_sounds" \
    --hidden-import "pinball_decryptor.plugins.stern.topper" \
    --hidden-import "pinball_decryptor.plugins.stern.coop_play" \
    --hidden-import "pinball_decryptor.plugins.stern.portcoop" \
    --hidden-import "pinball_decryptor.plugins.stern.idle_pause" \
    --hidden-import "pinball_decryptor.plugins.stern.ic_notice" \
    --hidden-import "pinball_decryptor.plugins.stern.wifi_qr" \
    --hidden-import "pinball_decryptor.plugins.stern.portwifi" \
    --hidden-import "pinball_decryptor.plugins.stern.portpops" \
    --hidden-import "pinball_decryptor.plugins.stern.portsaver" \
    --hidden-import "pinball_decryptor.plugins.stern.handicap" \
    --hidden-import "pinball_decryptor.plugins.stern.accessibility" \
    --hidden-import "pinball_decryptor.plugins.stern.captions" \
    --hidden-import "pinball_decryptor.plugins.stern.audio_profiles" \
    --hidden-import "pinball_decryptor.plugins.stern.theme_readback" \
    --hidden-import "pinball_decryptor.plugins.stern.theme_file" \
    --hidden-import "pinball_decryptor.plugins.stern.warm_start" \
    --hidden-import "pinball_decryptor.plugins.stern.warm_start1" \
    --hidden-import "pinball_decryptor.plugins.stern.warm_start3" \
    --hidden-import "pinball_decryptor.plugins.stern.boot_steps" \
    --hidden-import "pinball_decryptor.plugins.stern.stock_clips" \
    --hidden-import "pinball_decryptor.plugins.stern.prolonged_comp" \
    --hidden-import "pinball_decryptor.plugins.stern.score_feed" \
    --hidden-import "pinball_decryptor.plugins.stern.machine_speaker" \
    --hidden-import "pinball_decryptor.plugins.stern.dot_anims" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2_starts" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_starts" \
    --hidden-import "pinball_decryptor.core.speaker" \
    --hidden-import "pinball_decryptor.plugins.stern.room_lights" \
    --hidden-import "pinball_decryptor.plugins.ap.room_lights" \
    --hidden-import "pinball_decryptor.plugins.bof.room_lights" \
    --hidden-import "pinball_decryptor.plugins.cgc.room_lights" \
    --hidden-import "pinball_decryptor.plugins.dp.room_lights" \
    --hidden-import "pinball_decryptor.plugins.jjp.room_lights" \
    --hidden-import "pinball_decryptor.plugins.jjp.machine_speaker" \
    --hidden-import "pinball_decryptor.plugins.pb.room_lights" \
    --hidden-import "pinball_decryptor.plugins.spooky.room_lights" \
    --hidden-import "pinball_decryptor.plugins.stern.cab_shows" \
    --hidden-import "pinball_decryptor.plugins.stern.cab_rec" \
    --hidden-import "pinball_decryptor.plugins.stern.cab_stock" \
    --hidden-import "pinball_decryptor.plugins.stern.cab_patterns" \
    --hidden-import "pinball_decryptor.plugins.stern.unused_sounds" \
    --hidden-import "pinball_decryptor.plugins.stern.cab_auto" \
    --hidden-import "pinball_decryptor.plugins.stern.cab_words" \
    --hidden-import "pinball_decryptor.plugins.stern.machine_audits" \
    --hidden-import "pinball_decryptor.plugins.ap.machine_audits" \
    --hidden-import "pinball_decryptor.plugins.bof.machine_audits" \
    --hidden-import "pinball_decryptor.plugins.dp.machine_audits" \
    --hidden-import "pinball_decryptor.plugins.jjp.machine_audits" \
    --hidden-import "pinball_decryptor.plugins.pb.machine_audits" \
    --hidden-import "pinball_decryptor.plugins.spooky.machine_audits" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2.lanes" \
    --hidden-import "pinball_decryptor.plugins.stern.dds" \
    --hidden-import "pinball_decryptor.plugins.stern.spine" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2.elf" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2.rbtree" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2.emulator" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2.locate" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2.masterdir" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2.batch" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2.codec" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2.parallel" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2.category" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2.sfx_names" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2.sound_requests" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2.soundbank" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2.netbridge" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2.window" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_godot_project" \
    --hidden-import "pinball_decryptor.plugins.stern.etc2" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_extract" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_card" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_write" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_settings" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_modes" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_c_modes" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_room" \
    --hidden-import "pinball_decryptor.plugins.stern.pokemon_dex" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_music" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_sounds" \
    --hidden-import "pinball_decryptor.plugins.stern.dj_mixer" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_menu" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_games" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_keys" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_requests" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_godot" \
    --hidden-import "pinball_decryptor.plugins.stern.godot_pck" \
    --hidden-import "pinball_decryptor.plugins.stern.godot_textures" \
    --hidden-import "pinball_decryptor.plugins.stern.dj_mixer" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_selfextract" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_sound" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_spk" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2_spk" \
    --hidden-import "pinball_decryptor.plugins.stern.squashfs" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_sound" \
    --hidden-import "pinball_decryptor.plugins.stern.spks" \
    --hidden-import "pinball_decryptor.plugins.stern.game_check" \
    --hidden-import "pinball_decryptor.plugins.stern.dj_mixer" \
    --hidden-import "pinball_decryptor.plugins.stern.final_wizard" \
    --hidden-import "pinball_decryptor.plugins.stern.memory_budget" \
    --hidden-import "pinball_decryptor.plugins.stern.dj_mixer" \
    --hidden-import "pinball_decryptor.plugins.stern.music_gain" \
    --hidden-import "pinball_decryptor.plugins.stern.ret_use" \
    --hidden-import "pinball_decryptor.plugins.stern.retheme_modes" \
    --hidden-import "pinball_decryptor.plugins.stern.dj_mixer" \
    --hidden-import "pinball_decryptor.plugins.stern.block_watch" \
    --hidden-import "pinball_decryptor.plugins.stern.kept_sounds" \
    --hidden-import "pinball_decryptor.plugins.stern.stock_clips" \
    --hidden-import "pinball_decryptor.plugins.stern.house_rules" \
    --hidden-import "pinball_decryptor.plugins.stern.saved_settings" \
    --hidden-import "pinball_decryptor.plugins.stern.settings_store" \
    --hidden-import "pinball_decryptor.plugins.stern.dot_anims" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2_starts" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_starts" \
    --collect-all "unicorn" \
    --collect-all "capstone" \
    --collect-all "numpy" \
    `# zstandard is imported lazily (core.partclone restores zstd partclone` \
    `# images; the BoF plugin reads Zstd font containers), so PyInstaller` \
    `# never sees the import - collect it explicitly.` \
    --collect-all "zstandard" \
    --collect-all "faster_whisper" \
    --collect-all "ctranslate2" \
    --collect-all "onnxruntime" \
    --collect-all "av" \
    --collect-all "tokenizers" \
    --collect-all "huggingface_hub" \
    --collect-all "imageio_ffmpeg" \
    --collect-all "certifi" \
    --collect-submodules "pinball_decryptor.plugins" \
    --collect-submodules "pinball_decryptor.core" \
    `# The web UI: every module, and pywebview's own js.` \
    --collect-submodules "pinball_decryptor.webui" \
    $WEBUI_HIDDEN \
    --collect-data "webview" \
    --hidden-import "webview" \
    --hidden-import "bottle" \
    --hidden-import "proxy_tools" \
    `# Linux draws the page with Qt WebEngine (PySide6), bundled whole.` \
    --hidden-import "webview.platforms.qt" \
    --hidden-import "qtpy" \
    --collect-submodules "qtpy" \
    --hidden-import "PySide6.QtCore" \
    --hidden-import "PySide6.QtGui" \
    --hidden-import "PySide6.QtWidgets" \
    --hidden-import "PySide6.QtNetwork" \
    --hidden-import "PySide6.QtWebChannel" \
    --hidden-import "PySide6.QtWebEngineCore" \
    --hidden-import "PySide6.QtWebEngineWidgets" \
    --noconfirm \
    --clean \
    --distpath "$BUILD_DIR/dist" \
    --workpath "$BUILD_DIR/work" \
    --specpath "$BUILD_DIR" \
    "$SCRIPT_DIR/pyinstaller_entry.py"

# --- Does the app just built load every tab? ----------------------------
# Nothing but the packaged app itself shows a file it was built without: the
# Modes tab was dead on every Mac and Linux copy and no test saw it (PAD-2259).
echo "Checking every tab loads in the packaged app..."
"$BUILD_DIR/dist/pinball-decryptor/pinball-decryptor" --check-bundle

# --- Assemble AppDir ----------------------------------------------------
# Layout follows the AppImage spec: a top-level AppRun, .desktop, icon,
# plus the binary under usr/bin/.
echo "Assembling AppDir..."
mkdir -p "$APPDIR/usr/bin"
cp -r "$BUILD_DIR/dist/pinball-decryptor/." "$APPDIR/usr/bin/"

# Top-level icon (required by appimagetool) + standard hicolor location
mkdir -p "$APPDIR/usr/share/icons/hicolor/256x256/apps"
cp "$ROOT_DIR/pinball_decryptor/icon.png" "$APPDIR/pinball-decryptor.png"
cp "$ROOT_DIR/pinball_decryptor/icon.png" "$APPDIR/usr/share/icons/hicolor/256x256/apps/pinball-decryptor.png"

cat > "$APPDIR/pinball-decryptor.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Pinball Asset Decryptor
Comment=Extract, view, and modify pinball machine assets
Exec=pinball-decryptor
Icon=pinball-decryptor
Categories=Utility;
Terminal=false
EOF

cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/bash
HERE="$(dirname "$(readlink -f "${0}")")"
export PATH="${HERE}/usr/bin:${PATH}"
exec "${HERE}/usr/bin/pinball-decryptor" "$@"
EOF
chmod +x "$APPDIR/AppRun"

# --- Oldest glibc it runs on ------------------------------------------
bash "$SCRIPT_DIR/check_glibc.sh" "$APPDIR/usr/bin"

# --- Fetch appimagetool if needed --------------------------------------
APPIMAGETOOL="$BUILD_DIR/appimagetool"
if [ ! -x "$APPIMAGETOOL" ]; then
    echo "Fetching appimagetool..."
    case "$ARCH" in
        x86_64)  TOOL_ARCH="x86_64" ;;
        aarch64) TOOL_ARCH="aarch64" ;;
        *)       echo "Unsupported arch: $ARCH"; exit 1 ;;
    esac
    wget -q -O "$APPIMAGETOOL" \
        "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-${TOOL_ARCH}.AppImage"
    chmod +x "$APPIMAGETOOL"
fi

# --- Package AppImage ---------------------------------------------------
mkdir -p "$SCRIPT_DIR/Output"
OUTPUT_NAME="Pinball_Asset_Decryptor_v${VERSION}_Linux_${ARCH}.AppImage"
OUTPUT_PATH="$SCRIPT_DIR/Output/$OUTPUT_NAME"

# ARCH must be set for appimagetool to pick the runtime.
echo "Building AppImage..."
ARCH="$ARCH" bash "$SCRIPT_DIR/pack_appimage.sh" "$APPIMAGETOOL" \
    "$APPDIR" "$OUTPUT_PATH"

echo ""
echo "=== Build complete ==="
echo "Output: $OUTPUT_PATH"
