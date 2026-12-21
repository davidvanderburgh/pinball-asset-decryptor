#!/usr/bin/env bash
# Build macOS DMG for Pinball Asset Decryptor.
# Requirements: Python 3.10+, PyInstaller, create-dmg (brew install create-dmg).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
VERSION=$(python3 -c "import sys; sys.path.insert(0,'$ROOT_DIR'); from pinball_decryptor import __version__; print(__version__)")

echo "=== Building Pinball Asset Decryptor v${VERSION} for macOS ==="

# --- Generate .icns from the PNG ----------------------------------------
ICONSET="$SCRIPT_DIR/build/icon.iconset"
mkdir -p "$ICONSET"
sips -z 16 16     "$ROOT_DIR/pinball_decryptor/icon.png" --out "$ICONSET/icon_16x16.png"      2>/dev/null
sips -z 32 32     "$ROOT_DIR/pinball_decryptor/icon.png" --out "$ICONSET/icon_16x16@2x.png"   2>/dev/null
sips -z 32 32     "$ROOT_DIR/pinball_decryptor/icon.png" --out "$ICONSET/icon_32x32.png"      2>/dev/null
sips -z 64 64     "$ROOT_DIR/pinball_decryptor/icon.png" --out "$ICONSET/icon_32x32@2x.png"   2>/dev/null
sips -z 128 128   "$ROOT_DIR/pinball_decryptor/icon.png" --out "$ICONSET/icon_128x128.png"    2>/dev/null
sips -z 256 256   "$ROOT_DIR/pinball_decryptor/icon.png" --out "$ICONSET/icon_128x128@2x.png" 2>/dev/null
sips -z 256 256   "$ROOT_DIR/pinball_decryptor/icon.png" --out "$ICONSET/icon_256x256.png"    2>/dev/null
iconutil -c icns "$ICONSET" -o "$SCRIPT_DIR/build/icon.icns"

# --- PyInstaller build --------------------------------------------------
echo "Running PyInstaller..."
cd "$ROOT_DIR"
# Install the FULL runtime dep set (requirements/requirements.txt: unicorn / capstone /
# numpy / zstandard / pycryptodome / Pillow) PLUS the build-only extras
# (pyinstaller, the UnityPy/fsb5/pyogg Godot-asset libs) and faster-whisper.
# This MUST stay in sync with requirements/requirements.txt -- if a runtime dep isn't
# installed here, PyInstaller's --collect-all / import analysis below collects
# nothing and the frozen .app silently ships without it.  Stern audio was
# dead-on-arrival on macOS for exactly this reason: the build installed
# UnityPy/fsb5/pyogg but never unicorn/capstone/numpy, so all 4 Stern prereqs
# showed missing in a bundle that pip can't fix.  No `|| true` -- a failed dep
# install must abort the build, not silently ship a broken bundle.
pip3 install -r "$ROOT_DIR/requirements/requirements.txt" -r "$ROOT_DIR/requirements/requirements-build.txt" -r "$ROOT_DIR/requirements/requirements-ui.txt"

WHISPER_METAL_ARGS=()
if [ "$(python3 -c 'import platform; print(platform.machine())')" = "arm64" ]; then
    # The native extension loads its Metal libraries from pywhispercpp/.dylibs.
    WHISPER_METAL_ARGS=(--hidden-import _pywhispercpp --collect-binaries pywhispercpp)
fi

# The e2fsprogs tools every CGC extract/write and every Stern card write on a
# Mac runs (debugfs, e2fsck, ...): a Mac has none of them, so the app ships
# its own instead of sending the user to Homebrew (PAD-573).  Built from the
# release tarball for the oldest macOS the app runs on; see the script.
E2FS_DIR="$SCRIPT_DIR/build/e2fsprogs"
rm -rf "$E2FS_DIR"
bash "$SCRIPT_DIR/build_mac_e2fsprogs.sh" "$E2FS_DIR"

# The bundled and system FFmpeg builds can both lack the Chromaprint muxer.
FPCALC_DIR="$SCRIPT_DIR/build/chromaprint"
bash "$SCRIPT_DIR/fetch_mac_fpcalc.sh" "$FPCALC_DIR"

# --add-data lines bundle the per-plugin Dockerfiles so the macOS
# DockerExecutor in spooky / jjp can find them at runtime.
#
# Plugins are loaded dynamically at startup via
# ``importlib.import_module(<string>)`` in core/registry.py —
# PyInstaller's static analyser cannot trace string-based imports
# so we MUST list each plugin package explicitly with --hidden-
# import.  Without that the bundle ships with an EMPTY plugins/
# tree (only the --add-data Dockerfiles) and every plugin fails
# with "No module named 'pinball_decryptor.plugins.<name>'" at
# startup — picker shows "no manufacturer plugins registered" and
# the app is unusable.  v0.7.1 and v0.7.2 both shipped that way.
# (--collect-submodules silently no-ops here, hence the explicit
# per-plugin list — PyInstaller's tracer DOES follow each
# __init__.py → manufacturer.py → pipeline.py chain once we tell
# it to start from the package root.)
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

pyinstaller \
    --name "Pinball Asset Decryptor" \
    --windowed \
    --icon "$SCRIPT_DIR/build/icon.icns" \
    --paths "$ROOT_DIR" \
    --add-data "$ROOT_DIR/pinball_decryptor/icon.png:pinball_decryptor" \
    --add-data "$ROOT_DIR/pinball_decryptor/resources/ssh:pinball_decryptor/resources/ssh" \
    --add-data "$ROOT_DIR/pinball_decryptor/resources/pieces:pinball_decryptor/resources/pieces" \
    --add-data "$ROOT_DIR/pinball_decryptor/resources/wifi:pinball_decryptor/resources/wifi" \
    --add-data "$ROOT_DIR/pinball_decryptor/resources/bluetooth_rtl:pinball_decryptor/resources/bluetooth_rtl" \
    --add-data "$ROOT_DIR/pinball_decryptor/resources/remote:pinball_decryptor/resources/remote" \
    --add-data "$ROOT_DIR/pinball_decryptor/resources/net:pinball_decryptor/resources/net" \
    `# executor.bundled_e2fsprogs_dir() finds these in <bundle>/e2fsprogs.` \
    --add-binary "$E2FS_DIR/debugfs:e2fsprogs" \
    --add-binary "$E2FS_DIR/e2fsck:e2fsprogs" \
    --add-binary "$E2FS_DIR/dumpe2fs:e2fsprogs" \
    --add-binary "$E2FS_DIR/mke2fs:e2fsprogs" \
    --add-data "$E2FS_DIR/NOTICE:e2fsprogs" \
    --add-binary "$FPCALC_DIR/fpcalc:chromaprint" \
    --add-data "$FPCALC_DIR/LICENSE.md:chromaprint" \
    --add-data "$FPCALC_DIR/COPYING.LGPLv2.1:chromaprint" \
    --add-data "$FPCALC_DIR/SOURCE:chromaprint" \
    --add-data "$E2FS_DIR/SOURCE:e2fsprogs" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/spooky/Dockerfile:pinball_decryptor/plugins/spooky" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/jjp/Dockerfile:pinball_decryptor/plugins/jjp" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/jjp/partclone_to_raw.py:pinball_decryptor/plugins/jjp" \
    `# The Spike 2 emulator rig, including its Dockerfile. macOS cannot run it` \
    `# directly - qemu-user translates LINUX syscalls and the chroot needs Linux` \
    `# namespaces - so tools/spike2_emu/docker runs it in a container and exports` \
    `# the display over VNC, which macOS Screen Sharing opens with no install.` \
    --add-data "$ROOT_DIR/tools/spike2_emu:tools/spike2_emu" \
    `# The Spike 3 rig (PAD-1090) and what its card store loads by path (see` \
    `# build_linux.sh); luks_otp.py is also what the app's own Spike 3` \
    `# decryption loads, which no macOS build carried.` \
    --add-data "$ROOT_DIR/tools/spike3_emu:tools/spike3_emu" \
    --add-data "$ROOT_DIR/tools/stern-spike-3/tools/luks_otp.py:tools/stern-spike-3/tools" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/stern/spike3.py:pinball_decryptor/plugins/stern" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/stern/spike3_keys.py:pinball_decryptor/plugins/stern" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/stern/ext4.py:pinball_decryptor/plugins/stern" \
    `# The JJP rig. The Multi-boot tab and "install an ISO onto a game SSD"` \
    `# both run tools/jjp_emu/mkjjpmulti.py with python3 from beside the` \
    `# package. PAD-162 added this line to the Windows installer and to the` \
    `# Linux AppImage but not here, so on macOS every multi-boot step died on` \
    `# "can't open file '.../Contents/Resources/tools/jjp_emu/mkjjpmulti.py'"` \
    `# and the size check reported exit 2 with a blank status sentence - no` \
    `# macOS build has ever been able to plan or build a multi-boot ISO` \
    `# (PAD-192).` \
    --add-data "$ROOT_DIR/tools/jjp_emu:tools/jjp_emu" \
    `# The Barrels of Fun rig, for the BOF Multi-boot tab (PAD-342), staged` \
    `# into the tab's container with the two leaf modules mkbofmulti.py` \
    `# imports from a bare python3 (multiboot_docker._PACKAGE_FILES).` \
    --add-data "$ROOT_DIR/tools/bof_emu:tools/bof_emu" \
    `# The Dutch Pinball rig, for the Big Lebowski Multi-boot tab (PAD-853),` \
    `# staged into the tab's container like the others (multiboot_docker._RIGS).` \
    --add-data "$ROOT_DIR/tools/dp_emu:tools/dp_emu" \
    `# The Spooky rig (PAD-953): the Emulate Spooky tab runs it in a container` \
    `# (tools/spooky_emu/docker/spkbox.sh), which mounts it with the rigs it` \
    `# borrows from - proc_emu (the P-ROC board), ap_emu (the games' Python and` \
    `# the playfield window), rigboard.sh - and the Spooky plugin's games.py,` \
    `# read from disk by the rig's python3 for the update files' keys.` \
    --add-data "$ROOT_DIR/tools/spooky_emu:tools/spooky_emu" \
    --add-data "$ROOT_DIR/tools/proc_emu:tools/proc_emu" \
    --add-data "$ROOT_DIR/tools/ap_emu:tools/ap_emu" \
    --add-data "$ROOT_DIR/tools/rigboard.sh:tools" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/spooky/games.py:pinball_decryptor/plugins/spooky"     `# Spooky Multi-boot leaf modules (mkspkmulti.py, PAD-980): the updates are`     `# read and packed with the plugin's own detection and GPG layers.`     --add-data "$ROOT_DIR/pinball_decryptor/plugins/spooky/formats.py:pinball_decryptor/plugins/spooky"     --add-data "$ROOT_DIR/pinball_decryptor/plugins/spooky/gpg.py:pinball_decryptor/plugins/spooky"     `# gpg.py finds gpg with this stdlib-only leaf (PAD-2033).`     --add-data "$ROOT_DIR/pinball_decryptor/core/host_gpg.py:pinball_decryptor/core" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/bof/pck_directory.py:pinball_decryptor/plugins/bof" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/bof/aes_py.py:pinball_decryptor/plugins/bof" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/bof/source_converter.py:pinball_decryptor/plugins/bof" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/bof/qoa_codec.py:pinball_decryptor/plugins/bof" \
    `# Stern Spike 2 Multi-boot leaf modules (mkmulticard.py + selectmedia.py):` \
    `# imported by the rig's bare python3 inside the container, so they must` \
    `# exist on disk beside tools/spike2_emu rather than only inside the` \
    `# frozen PYZ archive (multiboot_docker._PACKAGE_FILES).` \
    --add-data "$ROOT_DIR/pinball_decryptor/core/atomic_file.py:pinball_decryptor/core" \
    --add-data "$ROOT_DIR/pinball_decryptor/core/audio.py:pinball_decryptor/core" \
    --add-data "$ROOT_DIR/pinball_decryptor/core/checksums.py:pinball_decryptor/core" \
    --add-data "$ROOT_DIR/pinball_decryptor/core/colour_profile.py:pinball_decryptor/core" \
    --add-data "$ROOT_DIR/pinball_decryptor/core/ext4_used.py:pinball_decryptor/core" \
    --add-data "$ROOT_DIR/pinball_decryptor/core/longpath.py:pinball_decryptor/core"     --add-data "$ROOT_DIR/pinball_decryptor/core/pad_temp.py:pinball_decryptor/core" \
    --add-data "$ROOT_DIR/pinball_decryptor/core/rawdevice.py:pinball_decryptor/core" \
    --add-data "$ROOT_DIR/pinball_decryptor/core/source_alias.py:pinball_decryptor/core" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/stern/adjustments.py:pinball_decryptor/plugins/stern" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/stern/editions.py:pinball_decryptor/plugins/stern" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/stern/engine.py:pinball_decryptor/plugins/stern" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/stern/explorer.py:pinball_decryptor/plugins/stern" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/stern/ext4.py:pinball_decryptor/plugins/stern" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/stern/factory_volume.py:pinball_decryptor/plugins/stern" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/stern/formats.py:pinball_decryptor/plugins/stern" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/stern/games.py:pinball_decryptor/plugins/stern" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/stern/menu_settings.py:pinball_decryptor/plugins/stern" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/stern/progreloc.py:pinball_decryptor/plugins/stern" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/stern/shader_profile.py:pinball_decryptor/plugins/stern" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/stern/sidx.py:pinball_decryptor/plugins/stern" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/stern/valpatch.py:pinball_decryptor/plugins/stern" \
    `# the official Stern stock fingerprints (PAD-426): data, not code` \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/stern/data/stock_prints.json.xz:pinball_decryptor/plugins/stern/data" \
    --add-data "$ROOT_DIR/pinball_decryptor/core/video_mode/video_mode.schema.json:pinball_decryptor/core/video_mode" \
    `# the video mode player (PAD-1659): the engine built for the browser, loaded by the page` \
    --add-data "$ROOT_DIR/pinball_decryptor/core/video_mode/engine/vm_engine.wasm:pinball_decryptor/core/video_mode/engine" \
    --add-data "$ROOT_DIR/pinball_decryptor/core/video_mode/engine/vm_engine.js:pinball_decryptor/core/video_mode/engine" \
    `# the starter video modes (PAD-1670): whole games to start from, copied into a project by New mode` \
    --add-data "$ROOT_DIR/pinball_decryptor/core/video_mode/starter_games:pinball_decryptor/core/video_mode/starter_games" \
    `# the engine's C, which the machine builds compile (PAD-1660 Spike 2; PAD-1676 CGC, with the dots renderer)` \
    --add-data "$ROOT_DIR/pinball_decryptor/core/video_mode/engine/*.c:pinball_decryptor/core/video_mode/engine" \
    --add-data "$ROOT_DIR/pinball_decryptor/core/video_mode/engine/*.h:pinball_decryptor/core/video_mode/engine" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/cgc/vm_cgc_runtime.h:pinball_decryptor/plugins/cgc" \
    `# Spike 3 LUKS2 verifier/decryptor: stern/spike3.py loads it by path at run` \
    `# time (_luks_otp(), four parents up from the plugin then` \
    `# tools/stern-spike-3/tools/luks_otp.py), so the whole Spike 3 key/decrypt path` \
    `# throws without it. It lives outside the package; ship it at the exact` \
    `# _MEIPASS-relative path _luks_otp() rebuilds.` \
    --add-data "$ROOT_DIR/tools/stern-spike-3/tools/luks_otp.py:tools/stern-spike-3/tools" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/jjp/crypto.py:pinball_decryptor/plugins/jjp" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/jjp/crypto_v3.py:pinball_decryptor/plugins/jjp" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/jjp/filelist.py:pinball_decryptor/plugins/jjp" \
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
    --hidden-import "pinball_decryptor.plugins.ap" \
    --hidden-import "pinball_decryptor.plugins.spooky" \
    --hidden-import "pinball_decryptor.plugins.bof" \
    --hidden-import "pinball_decryptor.plugins.jjp" \
    --hidden-import "pinball_decryptor.plugins.jjp.remote_access" \
    --hidden-import "pinball_decryptor.plugins.stern.ret_use" \
    --hidden-import "pinball_decryptor.plugins.stern.dj_mixer" \
    --hidden-import "pinball_decryptor.plugins.cgc" \
    --hidden-import "pinball_decryptor.plugins.williams" \
    --hidden-import "pinball_decryptor.plugins.pinmame_classic" \
    --hidden-import "pinball_decryptor.plugins.dp" \
    --hidden-import "pinball_decryptor.plugins.stern" \
    --hidden-import "pinball_decryptor.plugins.stern.engine" \
    --hidden-import "pinball_decryptor.plugins.stern.dj_mixer" \
    --hidden-import "pinball_decryptor.plugins.stern.game_history" \
    --hidden-import "pinball_decryptor.plugins.stern.start_menu" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_select" \
    --hidden-import "pinball_decryptor.plugins.stern.flipper_techniques" \
    --hidden-import "pinball_decryptor.plugins.stern.start_screen" \
    --hidden-import "pinball_decryptor.plugins.stern.practice_menu" \
    --hidden-import "pinball_decryptor.plugins.stern.gfx_set" \
    --hidden-import "pinball_decryptor.plugins.stern.online_coop" \
    --hidden-import "pinball_decryptor.plugins.stern.battle_build" \
    --hidden-import "pinball_decryptor.plugins.stern.split_battle" \
    --hidden-import "pinball_decryptor.plugins.stern.emulator_log" \
    --hidden-import "pinball_decryptor.plugins.stern.cards" \
    --hidden-import "pinball_decryptor.plugins.stern.spike1" \
    --hidden-import "pinball_decryptor.plugins.stern.sam_text" \
    --hidden-import "pinball_decryptor.plugins.stern.godot_text" \
    --hidden-import "pinball_decryptor.plugins.stern.sam_audio" \
    --hidden-import "pinball_decryptor.plugins.pinmame_classic.sam_sound" \
    --hidden-import "pinball_decryptor.plugins.pinmame_classic.capcom" \
    --hidden-import "pinball_decryptor.plugins.pinmame_classic.capcom_sound" \
    --hidden-import "pinball_decryptor.plugins.stern.sam_images" \
    --hidden-import "pinball_decryptor.plugins.pinmame_classic.sam_art" \
    --hidden-import "pinball_decryptor.plugins.stern.sam_anim_assets" \
    --hidden-import "pinball_decryptor.plugins.pinmame_classic.sam_anim" \
    --hidden-import "pinball_decryptor.plugins.stern.spike1_adjustments" \
    --hidden-import "pinball_decryptor.plugins.stern.spike1_emulate" \
    --hidden-import "pinball_decryptor.plugins.stern.spike1_images" \
    --hidden-import "pinball_decryptor.plugins.stern.spike1_text" \
    --hidden-import "pinball_decryptor.plugins.stern.spike1_video_modes" \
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
    --hidden-import "pinball_decryptor.plugins.stern.spike3_sound" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_spk" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2_spk" \
    --hidden-import "pinball_decryptor.plugins.stern.squashfs" \
    --hidden-import "pinball_decryptor.plugins.stern.spike3_sound" \
    --hidden-import "pinball_decryptor.plugins.stern.spks" \
    --hidden-import "pinball_decryptor.plugins.stern.valpatch" \
    --hidden-import "pinball_decryptor.plugins.stern.ext4" \
    --hidden-import "pinball_decryptor.plugins.stern.explorer" \
    --hidden-import "pinball_decryptor.plugins.stern.adjustments" \
    --hidden-import "pinball_decryptor.plugins.stern.factory_volume" \
    --hidden-import "pinball_decryptor.plugins.stern.high_scores" \
    --hidden-import "pinball_decryptor.plugins.stern.game_history" \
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
    `# My machines (PAD-783): imported function-locally by webui/shellx_machines.py` \
    --hidden-import "pinball_decryptor.plugins.stern.machine_info" \
    --hidden-import "pinball_decryptor.core.machines" \
    --hidden-import "pinball_decryptor.core.code_watch" \
    --hidden-import "pinball_decryptor.plugins.stern.multiimage" \
    --hidden-import "pinball_decryptor.plugins.stern.card_size" \
    --hidden-import "pinball_decryptor.plugins.stern.bank_reuse" \
    --hidden-import "pinball_decryptor.plugins.stern.bank_build" \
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
    --hidden-import "pinball_decryptor.plugins.stern.video_mode_build" \
    --hidden-import "pinball_decryptor.plugins.stern.video_mode_match" \
    --hidden-import "pinball_decryptor.plugins.stern.machine_settings" \
    --hidden-import "pinball_decryptor.plugins.cgc.video_modes" \
    --hidden-import "pinball_decryptor.core.video_mode.dots" \
    --hidden-import "pinball_decryptor.plugins.stern.blocks_sim" \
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
    --hidden-import "pinball_decryptor.plugins.stern.mode_select" \
    --hidden-import "pinball_decryptor.plugins.stern.flipper_techniques" \
    --hidden-import "pinball_decryptor.plugins.stern.start_screen" \
    --hidden-import "pinball_decryptor.plugins.stern.practice_menu" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_records" \
    --hidden-import "pinball_decryptor.plugins.stern.saved_progress" \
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
    --hidden-import "pinball_decryptor.plugins.stern.sound_modes" \
    --hidden-import "pinball_decryptor.plugins.stern.jukebox" \
    --hidden-import "pinball_decryptor.plugins.stern.attract_items" \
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
    --hidden-import "pinball_decryptor.plugins.stern.mains_check" \
    --hidden-import "pinball_decryptor.plugins.stern.cabinet_model" \
    --hidden-import "pinball_decryptor.plugins.stern.port_derive" \
    --hidden-import "pinball_decryptor.plugins.stern.portgen" \
    --hidden-import "pinball_decryptor.plugins.stern.portshots" \
    --hidden-import "pinball_decryptor.plugins.stern.portchallenge" \
    --hidden-import "pinball_decryptor.plugins.stern.mode_framework" \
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
    --hidden-import "pinball_decryptor.plugins.stern.topper" \
    --hidden-import "pinball_decryptor.plugins.stern.coop_play" \
    --add-data "$ROOT_DIR/pinball_decryptor/plugins/stern/coop_presets:pinball_decryptor/plugins/stern/coop_presets" \
    --hidden-import "pinball_decryptor.plugins.stern.portcoop" \
    --hidden-import "pinball_decryptor.plugins.stern.idle_pause" \
    --hidden-import "pinball_decryptor.plugins.stern.wifi_qr" \
    --hidden-import "pinball_decryptor.plugins.stern.portwifi" \
    --hidden-import "pinball_decryptor.plugins.stern.handicap" \
    --hidden-import "pinball_decryptor.plugins.stern.accessibility" \
    --hidden-import "pinball_decryptor.plugins.stern.audio_profiles" \
    --hidden-import "pinball_decryptor.plugins.stern.theme_readback" \
    --hidden-import "pinball_decryptor.plugins.stern.theme_file" \
    --hidden-import "pinball_decryptor.plugins.stern.prolonged_comp" \
    --hidden-import "pinball_decryptor.plugins.stern.score_feed" \
    --hidden-import "pinball_decryptor.plugins.stern.cab_shows" \
    --hidden-import "pinball_decryptor.plugins.stern.cab_rec" \
    --hidden-import "pinball_decryptor.plugins.stern.cab_stock" \
    --hidden-import "pinball_decryptor.plugins.stern.cab_auto" \
    --hidden-import "pinball_decryptor.plugins.stern.dds" \
    --hidden-import "pinball_decryptor.plugins.stern.spine" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2.elf" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2.rbtree" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2.emulator" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2.locate" \
    --hidden-import "pinball_decryptor.plugins.stern.spike2.masterdir" \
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
    --hidden-import "pinball_decryptor.plugins.stern.dj_mixer" \
    --collect-all "unicorn" \
    --collect-all "capstone" \
    --collect-all "numpy" \
    `# zstandard is imported lazily (core.partclone, BoF fonts); it ships as` \
    `# DATA so PyInstaller never analyses its import - collect it explicitly.` \
    --collect-all "zstandard" \
    --collect-all "faster_whisper" \
    ${WHISPER_METAL_ARGS[@]+"${WHISPER_METAL_ARGS[@]}"} \
    --collect-all "ctranslate2" \
    --collect-all "onnxruntime" \
    --collect-all "av" \
    --collect-all "tokenizers" \
    --collect-all "huggingface_hub" \
    --collect-all "imageio_ffmpeg" \
    --collect-all "certifi" \
    --collect-submodules "pinball_decryptor.plugins" \
    --collect-submodules "pinball_decryptor.core" \
    `# The web UI: its page files, every module, and pywebview's own js.` \
    --add-data "$ROOT_DIR/pinball_decryptor/webui/static:pinball_decryptor/webui/static" \
    --collect-submodules "pinball_decryptor.webui" \
    $WEBUI_HIDDEN \
    --collect-data "webview" \
    --hidden-import "webview" \
    --hidden-import "bottle" \
    --hidden-import "proxy_tools" \
    `# macOS draws the page with WKWebView through pyobjc.` \
    --hidden-import "webview.platforms.cocoa" \
    --hidden-import "objc" \
    --hidden-import "Foundation" \
    --hidden-import "AppKit" \
    --hidden-import "WebKit" \
    --hidden-import "Quartz" \
    --hidden-import "Security" \
    --hidden-import "UniformTypeIdentifiers" \
    --noconfirm \
    --clean \
    --distpath "$SCRIPT_DIR/build/dist" \
    --workpath "$SCRIPT_DIR/build/work" \
    --specpath "$SCRIPT_DIR/build" \
    "$SCRIPT_DIR/pyinstaller_entry.py"

APP_PATH="$SCRIPT_DIR/build/dist/Pinball Asset Decryptor.app"

# The bundled e2fsprogs must be where the app looks and must run there with
# nothing from Homebrew on the PATH (PAD-573).
for t in debugfs e2fsck dumpe2fs mke2fs; do
    b="$APP_PATH/Contents/Frameworks/e2fsprogs/$t"
    if [ ! -x "$b" ]; then
        echo "ERROR: $b is missing or not executable" >&2
        exit 1
    fi
done
env -i PATH=/usr/bin:/bin "$APP_PATH/Contents/Frameworks/e2fsprogs/debugfs" -V
env -i PATH=/usr/bin:/bin "$APP_PATH/Contents/Frameworks/chromaprint/fpcalc" -version

# --- Ad-hoc code signing so macOS doesn't flag the app as "damaged" ------
echo "Ad-hoc code signing..."
codesign --force --deep --sign - "$APP_PATH"

# --- Package as DMG -----------------------------------------------------
# PyInstaller builds for the host architecture only, so the DMG name
# carries the arch: Apple Silicon Macs cannot be targeted from Intel and
# vice versa (Rosetta only translates x86_64 -> arm64, so an arm64-only
# .app is a hard "not supported on this type of Mac" on Intel iMacs).
if [ "$(uname -m)" = "arm64" ]; then
    ARCH_LABEL="AppleSilicon"
else
    ARCH_LABEL="Intel"
fi

echo "Creating DMG (${ARCH_LABEL})..."
mkdir -p "$SCRIPT_DIR/Output"
DMG_NAME="Pinball_Asset_Decryptor_v${VERSION}_macOS_${ARCH_LABEL}.dmg"
DMG_PATH="$SCRIPT_DIR/Output/$DMG_NAME"

if command -v create-dmg &>/dev/null; then
    create-dmg \
        --volname "Pinball Asset Decryptor" \
        --volicon "$SCRIPT_DIR/build/icon.icns" \
        --window-pos 200 120 \
        --window-size 600 400 \
        --icon-size 100 \
        --icon "Pinball Asset Decryptor.app" 150 190 \
        --app-drop-link 450 190 \
        "$DMG_PATH" \
        "$APP_PATH"
else
    echo "create-dmg not found, falling back to hdiutil..."
    hdiutil create -srcfolder "$APP_PATH" \
        -volname "Pinball Asset Decryptor" \
        -format UDZO \
        "$DMG_PATH"
fi

echo ""
echo "=== Build complete ==="
echo "Output: $DMG_PATH"
