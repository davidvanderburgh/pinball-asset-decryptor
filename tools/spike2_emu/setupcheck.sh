#!/bin/bash
# setupcheck.sh - "can this machine emulate AT ALL?", answered as key=value
# facts, before a run rather than half way through one.
#
# WHY THIS EXISTS. Every tool the rig needs was discovered ONE AT A TIME, by
# failing on it: rootfs.sh dies without debugfs, the guest-exec probe dies
# without a registered qemu-arm, build.sh dies without the ARM cross compiler.
# Each of those prints a good sentence naming its own missing package, and a
# user who is missing three of them meets those sentences on three separate
# runs, minutes apart. A tester reached the second one on 2026-08-07 - no ARM
# handler, on a machine that had never had qemu-user-static - and what he saw
# was a wall of log text arriving after Start appeared to work.
#
# THIS ASKS ALL OF IT AT ONCE, COSTS ONE ROUND TRIP, AND CHANGES NOTHING. It is
# read-only on purpose: what to DO about the answer is setupfix.sh, and the two
# are separate so that looking is never something a user has to consent to.
#
# NO SECOND SOURCE OF TRUTH. The ARM handler is found by ensurebuild.sh's own
# _pad_binfmt_arm, and the command that would register it by its own
# _pad_binfmt_advice - the same functions the real run uses, so this can never
# disagree with the thing it is predicting. That rule is this rig's oldest one
# (alive.sh and killgame.sh disagreeing about what a running rig is has already
# cost a session).
#
# OUTPUT: key=value lines, one per fact, parsed by the Emulate tab.
#
#   qemu|armgcc|debugfs|fuse   1 = the tool is on PATH, 0 = it is not
#   ffmpeg                     1 = it is on PATH. It decodes BOTH the picture
#                              and the sound - see PAD_SETUP_TOOLS
#   nativecc                   1 = this machine can compile and link a NATIVE
#                              program, which is a different question from
#                              whether gcc is on PATH - see _pad_cc_works
#   busybox                    1 = this machine can boot the checkpointable
#                              (save-state) shape, which an ordinary run does
#                              not need: a native STATIC busybox AND a
#                              pivot_root to run - see pad_can_pivot. Its
#                              absence costs SAVE STATES, not the emulator, so
#                              the tab reports it apart from the six above
#   make                       1 = this machine can run a Makefile, which is
#                              what the MULTI-BOOT card's boot menu program is
#                              built by (buildselect.sh). Like busybox it
#                              costs a feature and not the emulator, and
#                              unlike busybox it costs it on every desktop -
#                              a card is built the same way on Linux
#   criu                       1 = there is a criu to freeze the guest with.
#                              NOT A PACKAGE ON ANY UBUNTU - it is built from
#                              source by getcriu.sh, which is why its `-`
#                              package field keeps it out of `need` below
#   need                       the packages that would supply the missing
#                              ones, in apt's spelling
#   indexed                    1 = apt has index metadata to answer questions
#                              about the archive from. 0 = it has none, and
#                              `nocand` and `universe` are therefore not asked
#   nocand                     those of `need` that apt CANNOT install on this
#                              machine - see below
#   universe                   1 = nothing to say. 0 = this is Ubuntu, a
#                              needed package is unavailable, and the
#                              `universe` component that carries it is
#                              switched off in apt's sources
#   components                 the archive components apt actually has indexes
#                              for, so a message about the sources can be
#                              built from what IS configured
#   distro                     `ID VERSION_ID CODENAME` from /etc/os-release,
#                              so nothing downstream has to guess which Linux
#                              this is before telling the user about it
#   binfmt                     1 = a 32-bit ARM handler is registered and
#                              enabled, disabled = registered but switched
#                              off, 0 = the kernel has none
#   entry                      the binfmt_misc file, when there is one
#   advice                     the command that would register it ON THIS
#                              MACHINE (Ubuntu 24.04 and Debian differ, which
#                              is why this is asked rather than assumed)
#   wslconf                    1 = this distro boots systemd, so the
#                              registration survives a restart. Only
#                              meaningful on WSL, where it is the difference
#                              between fixing this once and fixing it weekly.
#   iswsl                      1 = WSL, 0 = a Linux machine or a container
#   hassystemd                 0 = this WSL distro has no systemd installed
#                              at all (the app's own PAD-Runtime, by design),
#                              so turning it on in wsl.conf cannot help and
#                              nothing may offer to (PAD-1132)

. "$(dirname "$0")/padpath.sh"
. "$(dirname "$0")/ensurebuild.sh"

#: SOME FACTS ARE NOT A PATH LOOKUP. `@name` runs the shell function `name`
#: instead - which for the native compiler is the only honest test there is,
#: because gcc can be installed and unusable (see _pad_cc_works). The function
#: comes from ensurebuild.sh, so the run and the prediction share it.
_have() {
    case $1 in
        @*) "${1#@}" >/dev/null 2>&1 && echo 1 || echo 0 ;;
        *)  command -v "$1" >/dev/null 2>&1 && echo 1 || echo 0 ;;
    esac
}

#: WHAT THE EMULATOR NEEDS BEYOND THE RIG: fact key, the tool (or `@function`)
#: that IS the fact, the package that is only how apt spells it, and whether
#: that package may be fetched from ANOTHER Ubuntu release when this one has no
#: version of it. THE RIG'S ONE COPY - setupfix.sh installs what this reports
#: as missing rather than keeping a second list, because two lists in two
#: scripts is exactly how the thing that is explained and the thing that is
#: installed stop being the same four.
#:
#: THE PACKAGE FIELD IS COMMA-SEPARATED because one fact can need more than one
#: package and this list is whitespace-split. Exactly one entry needs that
#: today: `gcc libc6-dev`, which is one capability apt happens to spell in two
#: words - gcc only RECOMMENDS the headers, so installing half of it is how a
#: machine ends up with a compiler it cannot compile with.
#:
#: THE LAST FIELD IS A PERMISSION, NOT A PROMISE, and only one package has it.
#: qemu-user-static is a statically linked binary that Depends on NOTHING (a
#: 133 MB static-pie interpreter and a binfmt.d config file), so a .deb built
#: for one Ubuntu installs cleanly on another and drags nothing in with it.
#: The other three are ordinary dynamically linked packages whose dependency
#: chains belong to their own release; cross-installing those would be how you
#: turn "the emulator will not start" into "apt is broken". setupfix.sh checks
#: the actual downloaded file's Depends before it installs anything, so this
#: flag can only ever narrow what is attempted, never widen what is allowed.
#: THE DECODER WAS MISSING FROM THIS LIST TOO, and it is the one whose absence
#: looks least like a missing package: every tool above it builds or mounts
#: something, so lacking one stops the run with a build error, while lacking
#: this one lets the run SUCCEED all the way to an open, black window. The
#: game's own gstreamer-0.10 has no software H.264 element (padvidhost.py's
#: header prices that out), so the picture is decoded out here by ffmpeg and so
#: is the sound (playaudio.sh uses its `pulse` muxer because this distro ships
#: no pulseaudio client tools at all). The Mac container has installed it since
#: the day it was written - docker/Dockerfile, "the host-side H.264 decode the
#: guest cannot do itself" - and the WSL side was simply never asked.
#: AND THE ONE THAT IS NOT ABOUT STARTING AT ALL. Every line above is a
#: condition of running the game; this one is a condition of SAVING it. The
#: app asks for a checkpointable boot on every start (item 13), that boot
#: needs a native static busybox, and the package carrying it was on no list
#: anywhere - so v0.126.0 refused to start any title on a machine without it
#: (reported 2026-08-11). watch.sh now drops the request and runs anyway, so
#: what this fact costs is the save-state controls; it is reported here all
#: the same, because the alternative is a user finding out from a log line
#: mid-run - which is the thing this whole script exists to prevent. The tab
#: keeps it out of "this PC cannot run the emulator" for the same reason.
#: AND IT ASKS ABOUT THE WHOLE BOOT, NOT ONE PACKAGE OF IT. This line used to
#: be pad_static_busybox, and the user above installed exactly what it named,
#: came back the next day, and lost the emulator to the OTHER program that
#: shape needs - `pivot_root: command not found`, one release later. A gate
#: that clears a machine the run then refuses is this file's whole subject, so
#: the question is now pad_can_pivot: both halves, one answer. busybox-static
#: stays the package, because it carries a pivot_root applet as well as the
#: static binary and so repairs either half (see pad_pivot_root_cmd).
#: AND THE ONE THAT IS NOT ABOUT THE EMULATOR AT ALL. `make` builds the boot
#: menu program a MULTI-BOOT card carries (buildselect.sh runs
#: codeselect/Makefile, because the sysroot recipe belongs in one file). It is
#: not a compiler, so it was named on no list here, in either installer, or in
#: the tab - and a WSL that has never built anything has not got one. A user
#: pressed Build on 2026-09-10 and got the shell's words from inside a script
#: he had never run: `buildselect.sh: line 78: make: command not found`, then
#: "build FAILED", with nothing anywhere naming a package. Reported with the
#: extras rather than with the six above because a machine without it emulates
#: perfectly; what it cannot do is build a card.
#: AND THE ONE APT CANNOT SUPPLY AT ALL, which is why the package field is `-`.
#: criu is the program that does the freezing, and NO Ubuntu publishes it -
#: `apt-cache policy criu` prints an empty version table on 24.04. Putting a
#: name there would hand `apt-get install` a package that cannot resolve and
#: turn one missing extra into "could not install", i.e. a machine told its
#: emulator setup failed when the emulator is fine. getcriu.sh builds it from
#: source instead, and setupfix.sh calls that when this fact is 0.
#: AND IT IS THE ONE FACT HERE THAT A FILE TEST CANNOT ANSWER. Every other
#: tool on this list came from apt and is upgraded with the distro; criu was
#: BUILT here, against this release's libprotobuf-c and libnl, so an in-place
#: upgrade to the next LTS leaves the file executable and the libraries it
#: needs gone. `@pad_criu` said 1 about that machine right up to the first
#: save state; `@pad_criu_runs` asks criu itself.
#: AND THE FIRST LINE ASKS FOR A STATIC INTERPRETER, NOT FOR A FILE NAME
#: (PAD-139). `qemu-arm-static` is a name Debian's qemu stopped shipping in 9.2,
#: so on Ubuntu 26.04 a machine with the interpreter installed and registered
#: was reported as missing it - see pad_qemu_arm. The package field is still
#: apt's OLD spelling on purpose: it is the one the tab and both installers
#: name, and the loop below asks pad_apt_name what this release calls it.
PAD_SETUP_TOOLS="qemu:@pad_qemu_arm:qemu-user-static:1
armgcc:arm-linux-gnueabihf-gcc:gcc-arm-linux-gnueabihf:0
nativecc:@_pad_cc_works:gcc,libc6-dev:0
debugfs:debugfs:e2fsprogs:0
fuse:fusermount3:fuse3:0
ffmpeg:ffmpeg:ffmpeg:0
busybox:@pad_pivot_programs:busybox-static:0
make:make:make:0
criu:@pad_criu_runs:-:0"

need= _xrel_ok=
for _t in $PAD_SETUP_TOOLS; do
    _key=${_t%%:*}; _rest=${_t#*:}; _tool=${_rest%%:*}
    _rest=${_rest#*:}; _pkg=${_rest%%:*}; _xrel=${_rest#*:}
    _pkg=${_pkg//,/ }
    # ASKED ONCE. It used to be probed twice - once for the line and once for
    # the `need` list - which is free for `command -v` and is a compile for the
    # entry below it.
    _ok=$(_have "$_tool")
    echo "$_key=$_ok"
    # `-` is "no package can supply this", and it must not reach `need`:
    # setupfix.sh installs that list verbatim, and a name apt has never heard
    # of fails the whole install for the packages beside it.
    [ "$_pkg" = "-" ] && continue
    [ "$_xrel" = 1 ] && _xrel_ok="$_xrel_ok $_pkg"
    [ "$_ok" = 1 ] && continue
    # SPELLED AS THIS RELEASE'S apt SPELLS IT (PAD-139), because `need` is what
    # setupfix.sh hands to apt-get verbatim: on 26.04 the old name is a virtual
    # package apt will not choose for you. Only for what is missing, so a
    # healthy machine asks apt nothing. `pkg_<key>` tells the tab, so the name
    # it shows, the consent it asks for and the command it prints are the name
    # apt will actually take; absent means the table's own spelling stands.
    _said=
    for _p in $_pkg; do _said="$_said $(pad_apt_name "$_p")"; done
    _said=${_said# }
    [ "$_said" = "$_pkg" ] || echo "pkg_$_key=$_said"
    need="$need $_said"
done
echo "need=${need# }"

#: CAN apt actually install them? "Missing" and "installable" are two
#: different facts, and only asking the first is what put a tester in front of
#:
#:     E: Package 'qemu-user-static' has no installation candidate
#:
#: after the tab had told him a button would install it. That message is not a
#: download that failed: it is apt saying it knows the NAME and has no VERSION
#: - which on Ubuntu means the `universe` component that carries
#: qemu-user-static is switched off. `main` packages beside it in the same
#: command resolve fine, which is why exactly one of his four was named.
#:
#: Asked only about what is already missing, so a healthy machine pays nothing.
#:
#: FIRST, THOUGH: IS THERE AN INDEX TO ASK? Both questions below are answered
#: out of apt's DOWNLOADED metadata in /var/lib/apt/lists, not out of the
#: sources config, and a distro that has never run `apt-get update` has none of
#: it - which is the state every freshly installed WSL Ubuntu is in, because
#: the image ships with the lists emptied. With no index:
#:
#:   * `apt-cache policy <a package that is not installed>` prints NOTHING, so
#:     the Candidate test below finds no candidate and marks it uninstallable;
#:   * `apt-get indextargets` prints nothing at all, so the universe test finds
#:     no universe component and blames one that is in fact switched on.
#:
#: Together those told a brand-new WSL Ubuntu that its package sources offered
#: none of the four packages the emulator needs and that universe was off. Both
#: false, and both about the most common machine state there is. An empty index
#: is not evidence: it is the absence of it, so neither question is asked and
#: setupfix.sh's `apt-get update` is what turns the answers real.
components=$(apt-get indextargets --format '$(COMPONENT)' 2>/dev/null |
             sort -u | tr '\n' ' ')
components=${components% }
[ -n "$components" ] && indexed=1 || indexed=0
echo "indexed=$indexed"
echo "components=$components"

nocand=
if [ -n "$need" ] && [ "$indexed" = 1 ] &&
   command -v apt-cache >/dev/null 2>&1; then
    for _pkg in $need; do
        apt-cache policy -- "$_pkg" 2>/dev/null |
            sed -n 's/^[[:space:]]*Candidate:[[:space:]]*//p' |
            grep -qv '^(none)$' || nocand="$nocand $_pkg"
    done
fi
echo "nocand=${nocand# }"

#: ...and if that is why, say so, because it is repairable. Ubuntu only: on
#: Debian qemu-user-static is in `main` and an unavailable package means
#: something else entirely, which a wrong-but-confident answer would hide.
#: `components` is apt's own view of what it has indexes for, so a country
#: mirror, ports.ubuntu.com and a deb822 ubuntu.sources all answer correctly
#: where grepping a file for a hostname would not.
if [ -n "$nocand" ] &&
   grep -qs '^ID=ubuntu' /etc/os-release &&
   ! printf '%s\n' $components | grep -qx universe; then
    echo "universe=0"
else
    echo "universe=1"
fi

#: ...and of the ones apt has no version of, which the rig is willing to go
#: and FETCH from an Ubuntu release that does publish it. Reported here rather
#: than decided in setupfix.sh so that the tab can promise, before the user
#: presses anything, exactly what the button is about to do.
xrel=
for _pkg in $nocand; do
    case " $_xrel_ok " in *" $_pkg "*) xrel="$xrel $_pkg" ;; esac
done
echo "xrel=${xrel# }"

#: WHICH Linux this is, so that nothing downstream has to guess. A package apt
#: has no version of is a fact about a RELEASE, and the message about it named
#: two causes it had never checked ("out of support", "sources trimmed") in
#: front of a tester on a current Ubuntu whose archive had installed twenty-one
#: packages seconds earlier. Reported rather than inferred for the same reason
#: the tools are probed rather than assumed.
_osrel() { sed -n "s/^$1=//p" /etc/os-release 2>/dev/null | tr -d '"' | head -1; }
distro="$(_osrel ID) $(_osrel VERSION_ID) $(_osrel VERSION_CODENAME)"
echo "distro=$(printf '%s' "$distro" | sed 's/[[:space:]]\{1,\}/ /g;s/^ //;s/ $//')"

#: ...AND WHAT IT INSTALLS PACKAGES WITH. Every package name above is apt's,
#: and on a Linux desktop the tab prints them for the user to run: on Arch and
#: its spins (a user ran the app on Omarchy, 2026-09-06) that spelling is
#: pacman's "target not found", so the tab translates when this says pacman.
#: apt first when both are present, the order the prerequisite installer
#: decides in; an older tab that never heard of this line ignores it.
if command -v apt-get >/dev/null 2>&1; then
    echo "pm=apt"
elif command -v pacman >/dev/null 2>&1; then
    echo "pm=pacman"
else
    echo "pm=none"
fi

# PAD-Runtime puts its own handler back first (PAD-2227, ensurebuild.sh's
# pad_runtime_own_arm), so a check after a WSL restart reports the fixed
# state, not the gap. Its log line goes to stderr, which the app does not
# read, so what it did is also said as keys: armreg=1 when it registered the
# handler, armboot=1 when it set wsl.conf to register it at every WSL start.
pad_runtime_own_arm 2>/dev/null
echo "armreg=${PAD_ARM_REGISTERED:-0}"
echo "armboot=${PAD_ARM_BOOT:-0}"
entry=$(_pad_binfmt_arm)
if [ -z "$entry" ]; then
    echo "binfmt=0"
elif [ "$entry" != exec ] &&
     [ "$(head -1 "$entry" 2>/dev/null)" = disabled ]; then
    echo "binfmt=disabled"
    echo "entry=$entry"
else
    echo "binfmt=1"
    echo "entry=$entry"
fi

echo "advice=$(_pad_binfmt_advice)"

if pad_is_wsl; then
    echo "iswsl=1"
    # The registration lives in the RUNNING kernel and is put back at boot by
    # systemd-binfmt. A distro started without systemd loses it on every
    # `wsl --shutdown`, so this is not cosmetic: without it the same repair is
    # needed again next week, and the user has no way to know why.
    # PAD-Runtime has no systemd: its wsl.conf [boot] command puts the
    # handler back instead (PAD-2227, runtimearm.sh), and that is the fact.
    if [ "$(ps -p 1 -o comm= 2>/dev/null)" = systemd ]; then
        echo "wslconf=1"
    elif _pad_in_runtime &&
         grep -qs '^[[:space:]]*command[[:space:]]*=.*pad-binfmt-arm' \
             "${PAD_WSL_CONF:-/etc/wsl.conf}"; then
        echo "wslconf=1"
    else
        echo "wslconf=0"
    fi
    if [ -x /lib/systemd/systemd ] || [ -x /usr/lib/systemd/systemd ]; then
        echo "hassystemd=1"
    else
        echo "hassystemd=0"
    fi
else
    echo "iswsl=0"
    echo "wslconf=1"
fi

# ---------------------------------------------------------------------------
# ...AND WHETHER IT CAN SHOW YOU A GAME, WHICH IS A DIFFERENT QUESTION.
#
# Everything above answers "can a 32-bit ARM binary execute here": packages,
# and the kernel handler. A machine can pass all of it and still be unusable,
# and on 2026-08-12 one was (PAD-63): the tab said nothing was wrong, because
# nothing here had ever asked about the four things below. They cost, in order,
# the PICTURE, the PLAYFIELD LAUNCH, the WINDOW and the SOUND - and every one
# of them was discovered the way this whole script exists to prevent, by
# reading a log after a run that looked healthy.
#
# READ-ONLY, like the rest of this file, and NOT FIXABLE BY setupfix.sh: three
# of the four are WSL settings that belong to the user, not to us. They are
# reported so the tab can say them, not so a button can press them.
#
# ABSENT KEYS ACCUSE NOBODY. Every reader in the app treats a missing line as
# "nothing known", so an older app against a newer rig - or the reverse - is
# never told a working PC is broken.

# WHO THIS DISTRO LOGS IN AS. Root is the one that costs the picture: as root
# the renderer cannot attach to the WSLg X server's shared memory, so the game
# window opens and stays BLACK while sound, switches and the playfield all work
# (watch.sh's own header carries the measurement). watch.sh normally hands the
# helpers back to the desktop user; on a root-login distro there is no such
# user and it cannot.
echo "user=$(id -un 2>/dev/null)"

# CAN IT START A WINDOWS PROGRAM. Interop is what launches the playfield window
# and what finds the Windows sound player; without it the run still works, but
# it takes the poorer route for both and says so only in passing. Read from the
# kernel registration rather than by running something: it is the mechanism
# itself, it costs nothing, and it is equally true for `[interop] enabled=false`
# in /etc/wsl.conf and for a systemd that flushed the entry at boot.
_interop=0
for _e in /proc/sys/fs/binfmt_misc/WSLInterop-late \
          /proc/sys/fs/binfmt_misc/WSLInterop; do
    [ -e "$_e" ] || continue
    [ "$(head -1 "$_e" 2>/dev/null)" = enabled ] && { _interop=1; break; }
done
pad_is_wsl || _interop=1        # not WSL: there is no boundary to cross
echo "interop=$_interop"

# IS THERE A DISPLAY TO PUT THE WINDOW ON. watch.sh already refuses a run over
# this (see pad_display_state for what each word means), which is right and is
# also the last possible moment: the user has pressed Start and waited. Asking
# here means the tab can say it while nobody is waiting for anything.
echo "display=$(pad_display_state)"

# WILL THE SOUND BE THE GOOD ONE. The WSLg audio hop is measurably damaged
# (+16 dB of error; playaudio.sh's header has the measurement), so a Windows
# Python with sounddevice is what a WSL run should be using. Nothing installs
# it today and nothing checks for it, so the answer arrives as one line of
# stderr during a run - which is how it has stayed missing on every fresh
# machine. Skipped entirely off WSL, where the native path is simply correct.
if pad_is_wsl; then
    _winpy=$(pad_win_python)
    if [ -n "$_winpy" ]; then
        echo "winaudio=1"
    else
        echo "winaudio=0"
        # NOT THE SAME QUESTION AS "is there a Python here". PAD-94: a user was
        # told to run `py -m pip install sounddevice`, ran it, pip installed it,
        # and this went on answering 0 - his interpreter lived in a directory
        # the search had never looked in. The search covers it now, and the
        # interpreter itself is reported as well, so the tab can tell "no
        # Python on this PC" from "a Python that is missing one package" and
        # say which. Absent = none found, in the spelling a Windows terminal
        # uses because that is where the user is going to type it.
        _winpy=$(pad_win_python_any)
    fi
    if [ -n "$_winpy" ]; then
        _winpyw=$(pad_win "$_winpy" 2>/dev/null)
        [ -n "$_winpyw" ] && echo "winpy=$_winpyw"
    fi
    # AND WHETHER THAT ONE IS PAD'S OWN - PAD-95, and it decides what the tab
    # tells the user to DO. Every packaged Windows install ships an embeddable
    # Python with pip at `{app}\python\python.exe`, and the app hands it to
    # this rig as PAD_WINPYTHON, so the common machine is not "no Python
    # anywhere" (install one, then type a pip command) but "OUR Python is
    # missing one package" - which is a menu entry in the app itself and
    # nothing typed at all. The reporter's PC had no `py` to type it with.
    #
    # ECHOED SEPARATELY rather than folded into `winpy`, because the two
    # answer different questions and an older app reading a newer rig must be
    # able to ignore this one and still be right.
    if [ -n "${PAD_WINPYTHON:-}" ] && pad_win_python_usable "$PAD_WINPYTHON"
    then
        _padpyw=$(pad_win "$PAD_WINPYTHON" 2>/dev/null)
        [ -n "$_padpyw" ] && echo "padpy=$_padpyw"
    fi

    # ★ PAD-99: AND WHICH INTERPRETER OPENS THE PLAYFIELD WINDOW, which is a
    # SECOND Windows Python question and was never asked. The window is drawn
    # with tkinter and Pillow; the run used to open it with whatever
    # `pythonw.exe` PATH held, and a python.org install has the first and not
    # the second. dragonrr's did, so his runs had a game window, sound and
    # switches and NO PLAYFIELD - with nothing said here, in the log, or
    # anywhere else, because nothing had ever looked.
    #
    # Same two-fact shape as the sound above and for the same reason: `winpf`
    # is whether one was found, `pfpy` NAMES it, and a machine with neither is
    # a different fault from a machine with an interpreter that is missing one
    # package. The tab decides what to say; this only reports.
    _pfpy=$(pad_win_pf_python)
    if [ -n "$_pfpy" ]; then
        echo "winpf=1"
    else
        echo "winpf=0"
        _pfpy=$(pad_win_pf_python_any)
    fi
    if [ -n "$_pfpy" ]; then
        _pfpyw=$(pad_win "$_pfpy" 2>/dev/null)
        [ -n "$_pfpyw" ] && echo "pfpy=$_pfpyw"
    fi
else
    echo "winaudio=1"
fi

# AND EXIT 0 DELIBERATELY, because this is the last block in the file and its
# last test is allowed to be false: a PC with no Windows Python at all would
# otherwise leave `[ -n "$_winpy" ]`'s failure as the script's exit status, and
# setup_state() reads a non-zero exit as "no answer from WSL" - which would
# throw away every fact above over a fact that was correctly reported as
# absent.
exit 0
