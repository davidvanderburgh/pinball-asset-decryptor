; Pinball Asset Decryptor — Inno Setup script.
; Compile with build.ps1 (recommended) or directly:
;   ISCC.exe /DAppVersion=0.1.0 /DPythonDir=build\python /DProjectDir=.. pinball_decryptor.iss

; NOT WITH INNO SETUP 6.7.0 - 6.7.3 (PAD-1635).  Those turn on Windows'
; RedirectionGuard for Setup and hand it down to everything Setup starts,
; the runasoriginaluser relaunch after an in-app update included (6.7.4
; fixed that).  The relaunched app then could not open any folder reached
; through a junction a non-admin made: WinError 448, "untrusted mount
; point", on David's library junction.  Before 6.7.0 there was no guard.
#if (Ver >= EncodeVer(6, 7, 0)) && (Ver < EncodeVer(6, 7, 4))
  #error Inno Setup 6.7.0 - 6.7.3 hand RedirectionGuard down to the relaunched app (PAD-1635): build with 6.7.4 or later
#endif

#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

#ifndef ProjectDir
  #define ProjectDir ".."
#endif

#ifndef PythonDir
  #define PythonDir "build\python"
#endif

[Setup]
AppId={{B8E2D4F6-9A3C-5E7B-CAF1-4A6B8D2E0F3C}
AppName=Pinball Asset Decryptor
AppVersion={#AppVersion}
AppVerName=Pinball Asset Decryptor v{#AppVersion}
AppPublisher=David Vanderburgh
AppPublisherURL=https://github.com/davidvanderburgh/pinball-asset-decryptor
AppSupportURL=https://github.com/davidvanderburgh/pinball-asset-decryptor/issues
DefaultDirName={autopf}\Pinball Asset Decryptor
DefaultGroupName=Pinball Asset Decryptor
OutputBaseFilename=Pinball_Asset_Decryptor_v{#AppVersion}_Windows
SetupIconFile={#ProjectDir}\pinball_decryptor\icon.ico
UninstallDisplayIcon={app}\pinball_decryptor\icon.ico
LicenseFile={#ProjectDir}\LICENSE
Compression=lzma2/ultra64
SolidCompression=yes
; The compile is the longest single stretch of the Windows release job (90 s
; of a 2m50s job with one compressor thread), and that job is the critical
; path of every release, so the LZMA2 stream is compressed as parallel
; blocks: two block threads (each LZMA2 thread already runs two match-finder
; threads, so two is the documented fit for the runner's four cores), 64 MB
; blocks so a ~300 MB payload splits into enough of them to keep both busy,
; and the compressor in its own 64-bit process because two ultra64 blocks
; need ~1.7 GB, more than the 32-bit compiler can address.  It costs a
; little ratio (no matches across blocks): an installer a few percent larger
; for a release a minute sooner.
LZMANumBlockThreads=2
LZMABlockSize=65536
LZMAUseSeparateProcess=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
WizardStyle=modern
WizardSizePercent=110
DisableProgramGroupPage=auto
; PAD-1024: the in-app update's background install (/STAGED=2, see IsStaged)
; goes into a sibling folder that is renamed into place on Restart to update,
; so it must leave nothing behind that names that folder: no uninstall entry
; (the one in place stays, and its uninstaller is copied across by the app).
Uninstallable=not IsStaged
VersionInfoVersion={#AppVersion}.0
; PAD-1534: file times are stored and restored in UTC. The default keeps
; the compiling machine's LOCAL wall clock and installs it as the user's
; local time, and the release runner's local time IS UTC - so on a PC five
; hours west every installed file was five hours in the future, and make
; (the Multi-boot preview's menu build) recompiled everything, every time,
; warning "Clock skew detected".
TimeStampsInUTC=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional icons:"
; PAD-1103: SWITCH WSL2 ON, ticked, and only offered on a PC without it.  The
; app brings its own Linux and imports it with one button, so the one step a
; newcomer cannot get past alone is WSL itself (an administrator and usually a
; restart).  It used to hide inside "runprereqs" below, which is unticked and
; also installs an Ubuntu of one exact release - a Pinside helper set up
; several PCs and had to install WSL2 and Ubuntu-24.04 by hand on every one.
; This installs WSL2 with no distro at all (install_prerequisites.ps1
; -WslOnly) and asks for the restart; see SetUpWsl / NeedRestart in [Code].
Name: "setupwsl"; Description: "Set up WSL2 (the emulators and most extract/write work need it; Windows asks for one restart)"; GroupDescription: "Prerequisites:"; Check: WslNeedsSetup
Name: "runprereqs"; Description: "Also run the full prerequisite installer (an Ubuntu with its Linux tools, gpg, ffmpeg)"; GroupDescription: "Prerequisites:"; Flags: unchecked

[Files]
; --- Bundled Python and pip dependencies ---------------------------------
Source: "{#PythonDir}\*"; DestDir: "{app}\python"; Flags: recursesubdirs ignoreversion

; --- Application package (recursive — picks up core/, gui/, all plugins/) -
; Excludes __pycache__ and the bundled plugin Dockerfiles only at the
; top of pinball_decryptor/ — the plugin Dockerfiles live next to their
; clonezilla helpers and ARE included via recursesubdirs.
Source: "{#ProjectDir}\pinball_decryptor\*"; DestDir: "{app}\pinball_decryptor"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo"

; The guide pages the help search reads (PAD-2632, core/help_search.py).
Source: "{#ProjectDir}\docs\guide\*.md"; DestDir: "{app}\docs\guide"; Flags: ignoreversion

; --- Spike 3 LUKS2 verifier/decryptor -----------------------------------
; stern/spike3.py loads this repo tool by path at run time (_luks_otp(): four
; parents up from the plugin file, then tools\stern-spike-3\tools\luks_otp.py).  The
; whole Spike 3 key/decrypt path (spike3_keys / spike3_spk / spike3_selfextract
; / spike3_sound) imports it, so without it those throw in the installed app.
; It lives outside the pinball_decryptor package, so the package glob above does
; not reach it; ship it at the exact {app}-relative path _luks_otp() rebuilds.
Source: "{#ProjectDir}\tools\stern-spike-3\tools\luks_otp.py"; DestDir: "{app}\tools\stern-spike-3\tools"; \
    Flags: ignoreversion

; --- Spike 2 emulator rig ------------------------------------------------
; The Emulate tab runs the machine's own game binary under qemu-user inside
; WSL, and this is that rig.  It was deliberately NOT shipped for a while, on
; the grounds that it needs WSL, a C toolchain and a card image before it does
; anything - but the result was an Emulate tab that could never work for anyone
; who installed the app rather than cloning it, telling them only that the rig
; "was not found".  3.3 MB of scripts is a poor reason to make a whole feature
; unreachable, so it ships.
;
; Its programs come built, in prebuilt/ (PAD-2706), so .so must never join
; the excludes: a first Emulate then has nothing to compile.
;
; NOTHING HERE IS WRITTEN TO AT RUN TIME, which is what makes {app} a safe home
; for it: build.sh copies the C sources to ~/emusrc inside WSL and compiles
; there (drvfs is too slow to compile on), rootfs.sh refuses to build into a
; /mnt path at all, and the derived per-title tables live under the rootfs.
; Program Files being read-only for the user therefore costs nothing.
Source: "{#ProjectDir}\tools\spike2_emu\*"; DestDir: "{app}\tools\spike2_emu"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo,games\*,shots\*,*.log,*.dis,*.png,*.raw"
; The rig windows' own icons (installer/make_rig_icons.py), which the *.png
; exclusion above would otherwise drop: the playfield's favicon is a .png.
Source: "{#ProjectDir}\tools\spike2_emu\icons\*"; DestDir: "{app}\tools\spike2_emu\icons"; \
    Flags: ignoreversion
; The replay clock and runner every rig shares (PAD-2376). It carries a BUILT
; file, padspeed_x86_64.so, so .so must never join the excludes.
Source: "{#ProjectDir}\tools\replay\*"; DestDir: "{app}\tools\replay"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo,*.log"
; Rewind for the games that are several programs (PAD-2735). It carries a BUILT
; file, rwgroup_x86_64, which has no extension.
Source: "{#ProjectDir}\tools\rewind\*"; DestDir: "{app}\tools\rewind"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo,*.log"
; --- Spike 3 emulator rig (PAD-1090) ---------------------------------------
; Runs a Spike 3 card's game under qemu-user in WSL, for anyone who brings
; their card's own OTP key (never shipped). It carries built files (prebuilt/, PAD-2706), so .so must
; never join the excludes; s3launch.sh puts them in /var/lib/pad-s3 in WSL.
Source: "{#ProjectDir}\tools\spike3_emu\*"; DestDir: "{app}\tools\spike3_emu"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo,*.log,*.png,*.raw"
; The LUKS2/OTP code the app's Spike 3 decryption loads by path
; (plugins/stern/spike3.py _luks_otp): without it an installed copy could not
; open a Spike 3 card at all, in the Extract tab or the Spike 3 rig's store.
Source: "{#ProjectDir}\tools\stern-spike-3\tools\luks_otp.py"; DestDir: "{app}\tools\stern-spike-3\tools"; \
    Flags: ignoreversion
; The Spike 1 rig (tools/spike1_emu) drives the Emulate tab for the DMD era.
; Just sources — the patched qemu and the extracted game are built/cached under
; the user's WSL home at run time (see tools/spike1_emu/start.sh), never here.
Source: "{#ProjectDir}\tools\spike1_emu\*"; DestDir: "{app}\tools\spike1_emu"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo,*.log,*.png,*.raw,*.cap,*.bin,rootfs\*,game\*"
; The JJP rig (tools/jjp_emu) is three features, not one: the Emulate JJP tab,
; the JJP Multi-boot tab (mkjjpmulti.py, ensurejjpselect.sh) and installing an
; ISO straight onto a game SSD (mkjjpmulti.py install).  It had no line here,
; so every installed copy said "The JJP emulator rig is missing from
; tools/jjp_emu" and greyed out Start (PAD-162).  It carries built files too
; (prebuilt/, PAD-2706: jjphwshim.so and jjpcuse), so .so must never join the
; excludes; the selector is built under /var/tmp inside WSL, and the restored
; game lives there too.
Source: "{#ProjectDir}\tools\jjp_emu\*"; DestDir: "{app}\tools\jjp_emu"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo,*.log,*.png,*.raw,*.iso,*.img"
; The Barrels of Fun rig (tools/bof_emu, PAD-257): the Emulate BoF tab.
; Unlike the two above it carries one BUILT file, bofhwshim.so - users never
; compile anything - so .so must never join the excludes.  The decrypted game
; lives under /var/tmp inside WSL, never here.
Source: "{#ProjectDir}\tools\bof_emu\*"; DestDir: "{app}\tools\bof_emu"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo,*.log,*.png,*.fun"
; The Dutch Pinball rig (tools/dp_emu, PAD-263): the Emulate DP tab.  Sources,
; and the two shims built from them (prebuilt, PAD-2706), so *.so must never join the excludes;
; the game copied off the disk image lives under /var/tmp there, never here.
Source: "{#ProjectDir}\tools\dp_emu\*"; DestDir: "{app}\tools\dp_emu"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo,*.log,*.png,*.img,*.zip"
; The American Pinball rig (tools/ap_emu, PAD-264/PAD-292): the Emulate AP
; tab.  Sources only: the Python the games run on is downloaded inside WSL on
; the first Start (setup.sh), and the unpacked game lives under /var/tmp
; there, never here.
Source: "{#ProjectDir}\tools\ap_emu\*"; DestDir: "{app}\tools\ap_emu"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo,*.log,*.png,*.pkg,*.zip"
; The Spooky rig (tools/spooky_emu, PAD-266): the Emulate Spooky tab.  Like
; the BoF rig it carries BUILT files - spkshim.so and (PAD-267, for Looney
; Tunes' Godot) lib/libXinerama.so.1 - so .so must never join the excludes.
; Its switch window is tools/ap_emu's virtual playfield.  The unpacked
; game lives under /var/tmp inside WSL, never here.
Source: "{#ProjectDir}\tools\spooky_emu\*"; DestDir: "{app}\tools\spooky_emu"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo,*.log,*.png,*.beetlejuice"
; The emulated P3-ROC board (tools/proc_emu, PAD-262): the board Rick and
; Morty and Alice Cooper run on (tools/spooky_emu/proc), and AP's apiav games
; (tools/ap_emu/apiav).  Neither tab names it - their scripts reach it as
; ../../proc_emu - so it had no line here and every installed copy failed
; those games' first Start with exit 7 (PAD-405).  Sources only.
Source: "{#ProjectDir}\tools\proc_emu\*"; DestDir: "{app}\tools\proc_emu"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo,*.log,*.png"
; The pinHeck emulator (tools/pinheck_emu, PAD-320): the Emulate Spooky tab's
; DMD games (Jetsons, Domino's, Rob Zombie).  Pure Python on the app's own
; Python - no WSL - with its window's page (page/*.html, .js, .css) and the
; rig windows' web host from tools/spike2_emu.  The unpacked update zip and
; the EEPROMs live under %LOCALAPPDATA%, never here.
Source: "{#ProjectDir}\tools\pinheck_emu\*"; DestDir: "{app}\tools\pinheck_emu"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo,*.log,*.png,*.zip,*.PRG,*.prg"
; The Pinball Brothers rig (tools/pb_emu, PAD-271): the Emulate PB tab.  Like
; the BoF rig it carries one BUILT file, pbshim.so, so .so must never join
; the excludes.  Its switch window is tools/ap_emu's virtual playfield and
; its volume holder tools/spooky_emu's.  The libraries are installed inside
; WSL on the first Start (setup.sh), and the unpacked game lives under
; /var/tmp there, never here.
Source: "{#ProjectDir}\tools\pb_emu\*"; DestDir: "{app}\tools\pb_emu"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo,*.log,*.png,*.upd"
; The Pinball Brothers I/O-board rig (tools/pbio_emu, PAD-272/PAD-315):
; Alien and ABBA on the same Emulate PB tab.  Scripts and one BUILT file,
; pbioshim.so (PAD-322: the game's window), so .so must never join the
; excludes.  The game runs on the machine's own Linux, restored from its
; image under /var/tmp inside WSL, never here.  Its switch window is
; tools/pb_emu's.
Source: "{#ProjectDir}\tools\pbio_emu\*"; DestDir: "{app}\tools\pbio_emu"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo,*.log,*.png,*.upd,*.iso"
; Pinball Brothers custom modes (tools/pb_modes, PAD-2032): the port maker and
; checker, every game's port (ports/*.json) and the example modes the Modes
; tab seeds a game's folder with.  The runtime is tools/padvm's padvm_pbio.so.
Source: "{#ProjectDir}\tools\pb_modes\*"; DestDir: "{app}\tools\pb_modes"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo,*.log,*.png,*.upd"
; PAD-2155: the American Pinball / Dutch Pinball custom modes (the Modes tab): the build
; (mkprocmodes.py), the launcher loader, every game's port (ports/*.json) and the example
; modes the Modes tab seeds a game's folder with.  The runtime is tools/spooky_emu's proc/.
Source: "{#ProjectDir}\tools\proc_modes\*"; DestDir: "{app}\tools\proc_modes"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo,*.log,*.png,*.pkg"
; PAD-2493: which lamps sit at each shot (*.json) and the rules every maker's mode checker shares (ties.py)
Source: "{#ProjectDir}\tools\mode_ties\*"; DestDir: "{app}\tools\mode_ties"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo"
; The Chicago Gaming rigs (PAD-2382): the Emulate tab.  cgc_emu runs the four
; WPC remakes and cgcpf_emu Pulp Fiction; both share cgc_emu's board, windows
; and sound.  Each carries one BUILT file (cgcshim.so, pfshim.so), so .so must
; never join the excludes.  They borrow from ap_emu (the switch window), pb_emu,
; pbio_emu (the sound relay), jjp_emu and spike2_emu, all listed above.
; cgc_emu\modes is the Modes tab's (PAD-2162): the port maker and checker
; (mkcgcmodes.py), every game's port (ports/*.json) and the example modes.  The
; rules host the Write tab and Try it compile is plugins\cgc\padrules_cgc.c
; (padrules_z5.c on Cactus Canyon).
Source: "{#ProjectDir}\tools\cgc_emu\*"; DestDir: "{app}\tools\cgc_emu"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo,*.log,*.png,*.img"
Source: "{#ProjectDir}\tools\cgcpf_emu\*"; DestDir: "{app}\tools\cgcpf_emu"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo,*.log,*.png,*.img"
; Tales of the Arabian Nights' custom modes (PAD-2384): the port, the examples
; and the BUILT library Write puts into the game program (modes\prebuilt\*.so
; and *.bin), so neither may ever join the excludes.
Source: "{#ProjectDir}\tools\pedretti_emu\*"; DestDir: "{app}\tools\pedretti_emu"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo,*.log"
; The Pinball 2000 emulator's rig (PAD-2571).  prebuilt\*.so.0 is BUILT.
Source: "{#ProjectDir}\tools\p2k_emu\*"; DestDir: "{app}\tools\p2k_emu"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo,*.log"
; The container the Emulate tabs start a game in when it can be saved, and the
; scripts that save and load it (tools/xbox_emu, PAD-2523).  criufix.so is BUILT:
; it may not join the excludes.
Source: "{#ProjectDir}\tools\xbox_emu\*"; DestDir: "{app}\tools\xbox_emu"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo,*.log"
; The video-mode player (tools/padvm, PAD-1677): runs the custom video modes
; of Spike 1, AP, BoF, DP, PB and Spooky games.  It carries BUILT files - padvm_fast.so,
; padvm_pbio.so, padvm_py.so - so .so must never join the excludes.
Source: "{#ProjectDir}\tools\padvm\*"; DestDir: "{app}\tools\padvm"; \
    Flags: recursesubdirs ignoreversion; \
    Excludes: "__pycache__\*,*.pyc,*.pyo,*.log,*.png"
; PAD-2107: the one picture tools\padvm ships, the MODE SELECT list's frame (the line above leaves PNGs out)
Source: "{#ProjectDir}\tools\padvm\select_panel.png"; DestDir: "{app}\tools\padvm"; Flags: ignoreversion
; The rig board helper every rig above sources from its parent folder
; (PAD-296): each run posts itself where the triage dashboard can see it.
Source: "{#ProjectDir}\tools\rigboard.sh"; DestDir: "{app}\tools"; Flags: ignoreversion
Source: "{#ProjectDir}\tools\blkwatch_core.py"; DestDir: "{app}\tools"; Flags: ignoreversion
Source: "{#ProjectDir}\tools\modebot_core.py"; DestDir: "{app}\tools"; Flags: ignoreversion
Source: "{#ProjectDir}\tools\battlebot_core.py"; DestDir: "{app}\tools"; Flags: ignoreversion
Source: "{#ProjectDir}\tools\bot_rig.sh"; DestDir: "{app}\tools"; Flags: ignoreversion
; PAD-2289: coin, Start and the launch for "See it in the game" on those rigs
Source: "{#ProjectDir}\tools\see_over_game.sh"; DestDir: "{app}\tools"; Flags: ignoreversion

; --- Entry point + bundled launcher --------------------------------------
Source: "{#ProjectDir}\Pinball Asset Decryptor.pyw"; DestDir: "{app}"; Flags: ignoreversion
Source: "launcher.vbs"; DestDir: "{app}"; Flags: ignoreversion
; The Visual Pinball kit's command (tools/spike2_emu/vpx/padvpx.py on the
; bundled Python): `padvpx setup "<table.vpx>" <card.raw>` and friends, the
; long way round the app's Visual Pinball tab (PAD-802).
; NO TABLE SHIPS: they are their authors' to hand out; the tab patches the
; copy the person downloaded.
Source: "padvpx.cmd"; DestDir: "{app}"; Flags: ignoreversion

; --- Prerequisites helper (re-runnable from Start Menu) ------------------
; AfterInstall: the WSL2 step (PAD-1103) runs the moment this file lands -
; see SetUpWslIfChosen in [Code] for why it cannot wait for the end.
Source: "install_prerequisites.ps1"; DestDir: "{app}"; Flags: ignoreversion; AfterInstall: SetUpWslIfChosen
; install_gdre.sh ships beside it — install_prerequisites.ps1 hands this
; file to WSL to install GDRE Tools (shared with the Linux installer).
Source: "install_gdre.sh"; DestDir: "{app}"; Flags: ignoreversion
; ...and wsl_default_user.sh, which gives a root-login Ubuntu the ordinary
; user its skipped first boot would have made (PAD-661).
Source: "wsl_default_user.sh"; DestDir: "{app}"; Flags: ignoreversion

; --- Documentation -------------------------------------------------------
Source: "{#ProjectDir}\LICENSE"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Pinball Asset Decryptor"; Filename: "wscript.exe"; Parameters: """{app}\launcher.vbs"""; WorkingDir: "{app}"; IconFilename: "{app}\pinball_decryptor\icon.ico"; Comment: "Decrypt and modify pinball machine assets across multiple manufacturers"; Check: not IsStaged
Name: "{group}\Install Prerequisites"; Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\install_prerequisites.ps1"""; WorkingDir: "{app}"; Comment: "Install WSL2, partclone, debugfs, gpg"; Check: not IsStaged
Name: "{group}\{cm:UninstallProgram,Pinball Asset Decryptor}"; Filename: "{uninstallexe}"; Check: not IsStaged

; Inno deletes and re-creates a shortcut it writes, and Explorer places a
; re-created desktop icon in the next free slot, so every update threw the
; icon back to wherever Windows puts new ones.  DesktopShortcutNeeded leaves
; one that already launches this install alone; one that is missing or
; points at another install dir is still (re)written.
Name: "{autodesktop}\Pinball Asset Decryptor"; Filename: "wscript.exe"; Parameters: """{app}\launcher.vbs"""; WorkingDir: "{app}"; IconFilename: "{app}\pinball_decryptor\icon.ico"; Tasks: desktopicon; Check: DesktopShortcutNeeded and not IsStaged; Comment: "Decrypt and modify pinball machine assets"

[Registry]
; The name and icon on the app's desktop notices. The app writes the key itself
; (core/desktop_notice.py); this only takes it away again on uninstall.
Root: HKCU; Subkey: "Software\Classes\AppUserModelId\PinballAssetDecryptor.App"; Flags: dontcreatekey uninsdeletekey

[Run]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\install_prerequisites.ps1"""; WorkingDir: "{app}"; StatusMsg: "Installing prerequisites..."; Flags: runascurrentuser shellexec waituntilterminated; Tasks: runprereqs; Check: not IsStaged

; --- Repair bundled-Python file permissions ------------------------------
; install_prerequisites.ps1 pip-installs faster-whisper (and its
; dependencies) into {app}\python\Lib\site-packages while running
; elevated.  Files written by an elevated process can carry ACLs the
; normal-user app process cannot read, so "import faster_whisper" — or a
; dependency such as typing_extensions — fails at runtime with
; "[Errno 13] Permission denied".
;
; Repair the whole bundled-Python tree here, on EVERY (re)install, so a
; plain install-over-the-top fixes an already-broken machine without the
; user having to re-run the prerequisites installer.  /reset strips
; broken or explicit ACEs so each file re-inherits Program Files' default
; Users read+execute; the explicit /grant of the Users group (well-known
; SID S-1-5-32-545) is a belt-and-suspenders guard — an explicit allow
; ACE also out-ranks any inherited deny on a hardened machine.  Not gated
; behind the runprereqs Task: it must run unconditionally.
Filename: "{sys}\icacls.exe"; Parameters: """{app}\python"" /reset /T /C /Q"; StatusMsg: "Repairing Python file permissions..."; Flags: runhidden waituntilterminated
Filename: "{sys}\icacls.exe"; Parameters: """{app}\python"" /grant *S-1-5-32-545:(OI)(CI)RX /T /C /Q"; StatusMsg: "Repairing Python file permissions..."; Flags: runhidden waituntilterminated

; --- Windows 11's short right-click menu (PAD-1523) ---------------------
; "Compact with PAD" reaches Windows 11's first
; right-click menu only through a package (pinball_decryptor\shell\
; padmenu.msix, which the app adds for its user: webui/shell_menu.py), and
; Windows adds a package only when its signature is trusted on the machine.
; It is signed with the app's own certificate; this puts that certificate's
; public part in the machine's Trusted People, which trusts packages signed
; with the app's key and nothing else.  Elevated, which this installer is.
; Windows 10 has no such menu and is left alone.  The uninstaller takes it
; away again (RemoveTheFileAssociation).
Filename: "{sys}\certutil.exe"; Parameters: "-f -addstore TrustedPeople ""{app}\pinball_decryptor\shell\padmenu.cer"""; StatusMsg: "Adding the right-click menu..."; Flags: runhidden waituntilterminated; MinVersion: 10.0.22000

; --- Compile the app's Python once, here --------------------------------
; The app ships as source (the __pycache__ folders are excluded above), so
; the first start after every install or update compiled each of its ~400
; modules before the window could open: 1.2 - 2 s more on that start
; (PAD-610).  Compiling them here, against the files just installed, makes
; that first start as quick as every later one.  Not fatal: a failure only
; costs that one slower start.
Filename: "{app}\python\python.exe"; Parameters: "-m compileall -q -j 0 ""{app}\pinball_decryptor"""; WorkingDir: "{app}"; StatusMsg: "Preparing the app..."; Flags: runhidden waituntilterminated

; --- The Visual Pinball kit's COM server ---------------------------------
; PAD.Controller (tools\spike2_emu\vpx\padcontroller.py) is what a patched
; Visual Pinball table creates; its registration is under HKLM, which this
; elevated installer can write.  Registered on every install so the
; LocalServer32 path follows the install directory.  Not fatal: a bundled
; Python without pywin32 simply has no kit.  Not in a staged install: its
; folder is renamed on Restart to update, and the app's swap registers the
; controller from the final one (core/update_slots.py).
Filename: "{app}\python\python.exe"; Parameters: """{app}\tools\spike2_emu\vpx\padvpx.py"" register"; WorkingDir: "{app}"; StatusMsg: "Registering the Visual Pinball controller..."; Flags: runhidden waituntilterminated; Check: not IsStaged

; runasoriginaluser on both launches (PAD-1563): this installer runs
; elevated, and the app must not inherit that - it starts unelevated and
; asks for Administrator only for the jobs that need it (issue #46).
Filename: "wscript.exe"; Parameters: """{app}\launcher.vbs"""; WorkingDir: "{app}"; Description: "Launch Pinball Asset Decryptor"; Flags: nowait postinstall skipifsilent runasoriginaluser

; --- In-app update relaunch ----------------------------------------------
; The app's "Install update" flow runs this installer silently
; (/VERYSILENT /RELAUNCH=1) and exits; the postinstall entry above is
; skipifsilent, so without this the silent upgrade would end with
; nothing on screen.  Routed through launcher.vbs like every other
; entry point, and gated on the /RELAUNCH=1 flag so a
; plain silent install (e.g. mass deployment) stays hands-off.
Filename: "wscript.exe"; Parameters: """{app}\launcher.vbs"""; WorkingDir: "{app}"; Flags: nowait runasoriginaluser; Check: RelaunchRequested

[UninstallRun]
; PAD in the tray runs from the folder that goes away (PAD-2776)
Filename: "{app}\python\python.exe"; Parameters: """{app}\Pinball Asset Decryptor.pyw"" --pages-tray quit"; WorkingDir: "{app}"; Flags: runhidden waituntilterminated; RunOnceId: "pages-tray-quit"
Filename: "{app}\python\python.exe"; Parameters: """{app}\tools\spike2_emu\vpx\padvpx.py"" unregister"; WorkingDir: "{app}"; Flags: runhidden waituntilterminated; RunOnceId: "padvpx-unregister"

[InstallDelete]
; The Visual Pinball setup window and its Start-menu entries (v1.279.0 to
; v1.279.4) gave way to the app's Visual Pinball tab (PAD-802); an update
; takes the two shortcuts away rather than leave them starting nothing.
Type: files; Name: "{group}\Visual Pinball setup.lnk"; Check: not IsStaged
Type: files; Name: "{group}\Visual Pinball kit (padvpx).lnk"; Check: not IsStaged
; PAD no longer ships mjrgh's DCSExplorer.exe / DCSEncoder.exe: antivirus
; programs flag them by mistake, which made users switch the scanner off to
; update PAD.  The first DCS sound job downloads them, pinned by hash, into
; the payload cache (PAD-1606); an install over an older one drops its copies.
Type: files; Name: "{app}\pinball_decryptor\plugins\williams\vendor\DCSExplorer.exe"
Type: files; Name: "{app}\pinball_decryptor\plugins\williams\vendor\DCSEncoder.exe"

[UninstallDelete]
; Wipe Python bytecode caches so the install dir is clean before removal.
Type: filesandordirs; Name: "{app}\pinball_decryptor\__pycache__"
Type: filesandordirs; Name: "{app}\pinball_decryptor\core\__pycache__"
Type: filesandordirs; Name: "{app}\pinball_decryptor\tray\__pycache__"
Type: filesandordirs; Name: "{app}\pinball_decryptor\gui\__pycache__"
Type: filesandordirs; Name: "{app}\pinball_decryptor\plugins\__pycache__"
Type: filesandordirs; Name: "{app}\pinball_decryptor\plugins\pb\__pycache__"
Type: filesandordirs; Name: "{app}\pinball_decryptor\plugins\pedretti\__pycache__"
Type: filesandordirs; Name: "{app}\pinball_decryptor\plugins\pinball2000\__pycache__"
Type: filesandordirs; Name: "{app}\pinball_decryptor\plugins\spooky\__pycache__"
Type: filesandordirs; Name: "{app}\pinball_decryptor\plugins\bof\__pycache__"
Type: filesandordirs; Name: "{app}\pinball_decryptor\plugins\jjp\__pycache__"
Type: filesandordirs; Name: "{app}\pinball_decryptor\plugins\dp\__pycache__"
; ...and every other package's, which the install-time compile writes too
Type: filesandordirs; Name: "{app}\pinball_decryptor"

[Code]
{ False when the desktop shortcut already exists and launches this install
  exactly as the [Icons] entry would write it, so an update leaves it (and
  its place on the desktop) untouched.  Any doubt - no shortcut, a different
  target, an unreadable one - writes it as before. }
function DesktopShortcutNeeded(): Boolean;
var
  Shell, Link: Variant;
  LinkPath: String;
begin
  Result := True;
  LinkPath := ExpandConstant('{autodesktop}\Pinball Asset Decryptor.lnk');
  if not FileExists(LinkPath) then
    Exit;
  try
    Shell := CreateOleObject('WScript.Shell');
    Link := Shell.CreateShortcut(LinkPath);
    Result := not ((CompareText(ExtractFileName(Link.TargetPath), 'wscript.exe') = 0)
      and (CompareText(Link.Arguments, '"' + ExpandConstant('{app}\launcher.vbs') + '"') = 0)
      and (CompareText(Link.WorkingDirectory, ExpandConstant('{app}')) = 0)
      and (CompareText(Link.IconLocation, ExpandConstant('{app}\pinball_decryptor\icon.ico') + ',0') = 0));
  except
    Log('Desktop shortcut unreadable, rewriting it: ' + GetExceptionMessage);
  end;
end;

{ True when the app's in-app updater launched this install
  (/RELAUNCH=1 on the command line) — see the [Run] relaunch entry. }
function RelaunchRequested(): Boolean;
begin
  Result := ExpandConstant('{param:RELAUNCH|0}') = '1';
end;

{ True for the in-app update's background install (/STAGED=2, PAD-1024):
  a whole install of the new version into a sibling folder the app swaps in
  on Restart to update.  It writes nothing outside that folder - no
  shortcuts, no uninstall entry, no Visual Pinball controller registration -
  because the folder is about to be renamed; see core/update_slots.py. }
function IsStaged(): Boolean;
begin
  Result := ExpandConstant('{param:STAGED|0}') = '2';
end;

{ ----------------------------------------------------------------- WSL2

  PAD-1103.  Offered when neither WSL service is registered: WslService is
  the Store WSL every current Windows gets from `wsl --install`, LxssManager
  the older Windows feature.  Read from the registry, never by running
  wsl.exe, which on a stuck WSL waits forever and would freeze this setup
  on its Tasks page.  A PC with either is left to the app, whose
  prerequisite strip knows the finer states (no distro, WSL 1, a restart
  still due). }
function WslNeedsSetup(): Boolean;
begin
  Result := (not IsStaged())
    and (not RegKeyExists(HKLM, 'SYSTEM\CurrentControlSet\Services\WslService'))
    and (not RegKeyExists(HKLM, 'SYSTEM\CurrentControlSet\Services\LxssManager'));
end;

var
  WslRestartDue: Boolean;

{ install_prerequisites.ps1 -WslOnly, in a window of its own so the user
  watches Windows install it.  Exit 3010 means WSL2 waits on a restart,
  which NeedRestart turns into the Finished page's "restart now" choice. }
procedure SetUpWsl;
var
  ResultCode: Integer;
begin
  if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
      '-NoProfile -ExecutionPolicy Bypass -File "'
        + ExpandConstant('{app}\install_prerequisites.ps1')
        + '" -WslOnly -Unattended',
      ExpandConstant('{app}'), SW_SHOWNORMAL, ewWaitUntilTerminated,
      ResultCode) then
  begin
    Log('WSL2 setup did not start: ' + SysErrorMessage(ResultCode));
    Exit;
  end;
  Log(Format('WSL2 setup exited with %d', [ResultCode]));
  WslRestartDue := ResultCode = 3010;
end;

{ Run from install_prerequisites.ps1's own [Files] entry, as soon as that
  file is in place.  NOT from CurStepChanged(ssPostInstall), which is where
  it first went: Inno asks NeedRestart the moment the files are copied,
  BEFORE ssPostInstall, so a restart found there was never offered - the
  Finished page said "Click Finish to exit" over a WSL2 that could not run
  until Windows restarted (measured on a test build: "WSL2 setup exited
  with 3010", then "Need to restart Windows? No").  It still comes before
  the [Run] entries' full prerequisite installer, which then finds WSL2
  waiting on the restart instead of installing it a second time.

  Never in a silent install: the in-app updater runs those, and an update
  must not start installing Windows features under somebody who is
  working. }
procedure SetUpWslIfChosen;
begin
  if WizardIsTaskSelected('setupwsl') and (not WizardSilent())
     and (not IsStaged()) then
    SetUpWsl;
end;

function NeedRestart(): Boolean;
begin
  Result := WslRestartDue;
  if Result then
    Log('Asking for a restart: WSL2 waits on one');
end;

function InitializeSetup(): Boolean;
var
  Version: TWindowsVersion;
begin
  { /STAGED=1 comes only from v1.349.0 - v1.350.0, whose swap helper never
    ran (PAD-1029): a background install there closes the app on Restart to
    update and nothing reopens it.  Refusing it here makes those copies log
    that the background install failed and run this setup the ordinary way
    instead, which closes, updates and reopens them. }
  if ExpandConstant('{param:STAGED|0}') = '1' then
  begin
    Result := False;
    Exit;
  end;
  GetWindowsVersionEx(Version);
  if Version.Major < 10 then
  begin
    MsgBox('Pinball Asset Decryptor requires Windows 10 or later.', mbError, MB_OK);
    Result := False;
    Exit;
  end;
  Result := True;
end;

{ ---------------------------------------------------------------- uninstall

  WHAT THIS APP LEAVES OUTSIDE ITS OWN FOLDER, and why uninstalling has to
  ask about it.

  Since the app started bringing its own Linux there are three things under
  %LOCALAPPDATA% that Inno knows nothing about, and together they are the
  largest thing on the disk by far:

    * PAD-Runtime, a registered WSL distro (~1 GB unpacked).  Removing the
      folder is NOT enough and is actively wrong - WSL keeps its own registry
      entry, and a distro whose disk vanished underneath it is a broken entry
      the user then has to unregister by hand.  So it is unregistered through
      wsl.exe, which is the only thing that removes both halves.
    * pad-data.vhdx, the rigs' work disk - extracted games, cached cards,
      save states.  Measured in gigabytes, and it is the user's own work.
    * the payload cache: the runtime image and emulator binaries as
      downloaded, kept so a repair needs no second download.

  ASKED, NOT ASSUMED, and asked as two separate questions, because they are
  two different kinds of thing.  The runtime and the cache are ours and can
  be rebuilt by pressing one button in a reinstalled app; the work disk is
  the user's and cannot.  Defaulting either to "yes" would make an uninstall
  a data loss, and defaulting both to "no" would leave gigabytes behind on a
  machine whose owner thinks the app is gone.  So: one question each, and the
  work disk's question says what is on it.

  Silent uninstalls remove nothing extra.  A script that cannot answer a
  question must not have data deleted on its behalf.

  AND THIS RUNS ELEVATED (PrivilegesRequired=admin), so the localappdata
  constant below is the ELEVATING account's - note that a brace pair cannot
  be written inside a Pascal comment here, because the first closing brace
  ENDS the comment and everything after it is parsed as code, which is how
  this block first failed to compile - while the app itself ran unelevated as
  its owner.  On
  the ordinary machine those are one account and UAC only raised it.  Where
  they are not - a standard user who typed an administrator's password - the
  paths below simply do not exist, both questions are skipped, and nothing is
  removed.  That is the right way round: a wrong guess here costs disk space,
  and the other wrong guess would cost somebody's extracted games. }

procedure RemoveTheRuntimeDistro;
var
  ResultCode: Integer;
begin
  { Hidden: this is the only thing on screen at this point and a console
    flashing past says nothing a user could act on.  A failure leaves the
    distro registered, which the app's own Fix setup can still remove. }
  Exec(ExpandConstant('{sys}\wsl.exe'), '--unregister PAD-Runtime',
       '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  DelTree(ExpandConstant('{localappdata}\pinball_decryptor\runtime'),
          True, True, True);
  DelTree(ExpandConstant('{localappdata}\pinball_decryptor\payloads'),
          True, True, True);
end;

procedure RemoveTheWorkDisk;
var
  ResultCode: Integer;
  Disk: String;
begin
  Disk := ExpandConstant('{localappdata}\pinball_decryptor\data\pad-data.vhdx');
  { Detached first: the file is held open while the WSL VM has it attached,
    and a delete would simply fail. }
  Exec(ExpandConstant('{sys}\wsl.exe'), '--unmount "' + Disk + '"',
       '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  DelTree(ExpandConstant('{localappdata}\pinball_decryptor\data'),
          True, True, True);
end;

{ PAD-1514: the app registers card images (.raw / .img / .iso) for its user  }
{ when it starts (webui/open_image.py register_association, HKCU so an in-app  }
{ update gets it too); the uninstall takes every key of it away again.  The    }
{ names here are open_image.PROGID and VERB.                                   }
procedure RemoveTheFileAssociation;
var
  Exts: array[0..2] of String;
  I: Integer;
  Cur: String;
  ResultCode: Integer;
begin
  Exts[0] := '.raw'; Exts[1] := '.img'; Exts[2] := '.iso';
  for I := 0 to 2 do
  begin
    RegDeleteValue(HKEY_CURRENT_USER, 'Software\Classes\' + Exts[I] +
                   '\OpenWithProgids', 'PinballAssetDecryptor.CardImage');
    RegDeleteKeyIncludingSubkeys(HKEY_CURRENT_USER,
      'Software\Classes\SystemFileAssociations\' + Exts[I] +
      '\shell\PinballAssetDecryptor.Write');
    RegDeleteKeyIncludingSubkeys(HKEY_CURRENT_USER,
      'Software\Classes\SystemFileAssociations\' + Exts[I] +
      '\shell\PinballAssetDecryptor.Compact');
    RegDeleteKeyIncludingSubkeys(HKEY_CURRENT_USER,
      'Software\Classes\SystemFileAssociations\' + Exts[I] +
      '\shell\PinballAssetDecryptor.Move');
    RegDeleteKeyIncludingSubkeys(HKEY_CURRENT_USER,
      'Software\Classes\SystemFileAssociations\' + Exts[I] +
      '\shell\PinballAssetDecryptor.Copy');
    if RegQueryStringValue(HKEY_CURRENT_USER, 'Software\Classes\' + Exts[I],
                           '', Cur) and
       (Cur = 'PinballAssetDecryptor.CardImage') then
      RegDeleteValue(HKEY_CURRENT_USER, 'Software\Classes\' + Exts[I], '');
  end;
  RegDeleteKeyIncludingSubkeys(HKEY_CURRENT_USER,
    'Software\Classes\PinballAssetDecryptor.CardImage');
  { PAD-1522: the card icon handler's class (shell_icon.CLSID), per user and
    per machine, and its staged copy.  A copy Explorer still holds stays
    until Explorer lets go; nothing points at it any more. }
  RegDeleteKeyIncludingSubkeys(HKEY_CURRENT_USER,
    'Software\Classes\CLSID\' + '{6E1B5C0A-52D4-4F0B-9C55-1A1522CA4D01}');
  RegDeleteKeyIncludingSubkeys(HKEY_LOCAL_MACHINE,
    'Software\Classes\CLSID\' + '{6E1B5C0A-52D4-4F0B-9C55-1A1522CA4D01}');
  { PAD-1526: the same class listed as an icon overlay identifier
    (shell_icon.OVERLAY_KEY, OVERLAY_NAME) }
  RegDeleteKeyIncludingSubkeys(HKEY_LOCAL_MACHINE,
    'SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\ShellIconOverlayIdentifiers\' +
    '     PinballCardCompact');
  DelTree(ExpandConstant('{localappdata}\pinball_decryptor\shell'),
          True, True, True);
  DelTree(ExpandConstant('{localappdata}\pinball_decryptor\compact_queue'),
          True, True, True);
  DelTree(ExpandConstant('{localappdata}\pinball_decryptor\move_queue'),
          True, True, True);
  DelTree(ExpandConstant('{localappdata}\pinball_decryptor\copy_queue'),
          True, True, True);
  { PAD-1523: the short-menu package (shell_menu.NAME) for this user, its
    staged handler, and the certificate the install trusted it by (the
    thumbprint is shell/padmenu64.json's; a test holds the two together). }
  Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
       '-NoProfile -NonInteractive -Command "Get-AppxPackage -Name ' +
       'PinballAssetDecryptor.ShellMenu | Remove-AppxPackage"',
       '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec(ExpandConstant('{sys}\certutil.exe'),
       '-delstore TrustedPeople 246D199E7D32A5CB4F446F74CC67829192237F88',
       '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  DelTree(ExpandConstant('{localappdata}\pinball_decryptor\shell_menu'),
          True, True, True);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  HasRuntime, HasDisk: Boolean;
begin
  if CurUninstallStep <> usPostUninstall then
    Exit;
  RemoveTheFileAssociation();
  if UninstallSilent() then
    Exit;

  HasRuntime := DirExists(ExpandConstant('{localappdata}\pinball_decryptor\runtime'))
             or DirExists(ExpandConstant('{localappdata}\pinball_decryptor\payloads'));
  HasDisk := FileExists(ExpandConstant(
               '{localappdata}\pinball_decryptor\data\pad-data.vhdx'));

  if HasRuntime then
    { IT IS NOT ALWAYS "not your data", AND SAYING SO WAS A LIE THE USER      }
    { COULD NOT CHECK.  The rigs keep their extracted games, their card       }
    { caches and their SAVE-STATE SLOTS on the work disk below - but only     }
    { when there IS one.  A machine that never made that disk keeps all of it }
    { INSIDE this distro, which is what this prompt is offering to delete.    }
    { A save state is something a person made and cannot get back, so the     }
    { sentence in front of it has to say that it might be in there.           }
    if MsgBox('Also remove the Linux this app installed (PAD-Runtime) and the ' +
              'files it downloaded?' + #13#10 + #13#10 +
              'This is about a gigabyte, and a reinstalled app can fetch it ' +
              'again.' + #13#10 + #13#10 +
              'If you used the emulator BEFORE the work disk below existed, ' +
              'your extracted games, cached cards and SAVE STATES are inside ' +
              'this Linux, and removing it deletes them. Choose No if you are ' +
              'not sure.',
              mbConfirmation, MB_YESNO) = IDYES then
      RemoveTheRuntimeDistro();

  if HasDisk then
    if MsgBox('Also delete the emulator''s work disk?' + #13#10 + #13#10 +
              'This holds extracted games, cached cards and save states, and ' +
              'it can be many gigabytes. It is YOUR work, and deleting it ' +
              'cannot be undone.' + #13#10 + #13#10 +
              'Choose No to keep it for a future install.',
              mbConfirmation, MB_YESNO) = IDYES then
      RemoveTheWorkDisk();
end;
