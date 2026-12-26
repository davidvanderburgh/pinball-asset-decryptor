# rigboard.sh - every emulator's runs on the rig board (PAD-296).  Sourced.
#
# The board is %USERPROFILE%\.pad-rig on the Windows side: the one place the
# triage dashboard, the app's window and every WSL distro can all read (see
# tools/spike2_emu/padpath.sh, "RIG SLOTS: THE BOARD").  The Spike 2 rig has
# always posted slot-N.run there; nothing else did, so a HIDDEN run of any
# other emulator played with no window and no pill anywhere - David could
# hear Beetlejuice and not find it (PAD-296).
#
# A run of emulator <emu> on its rig <n> is one line of JSON in
#
#   <emu>-<n>.run   {"emu","slot","game","title","label","distro","pid",
#                    "started","hidden","audio"[,"state"]}
#
# "state" is there only while the run is STUCK (PAD-1341): "D" when its
# process tree has been blocked in the kernel for a minute, "Z" a zombie.
#
# keyed by emulator AND rig because the rigs are numbered per emulator (AP
# rig 1 and Spike 2 rig 1 are two different machines).  Spike 2 keeps its own
# slot-N.run, written by its watch.sh.
#
# A detached beater touches the record every 10 s while the game's pid lives
# and removes it when the pid goes, so a run killed any way at all - its
# killgame.sh, a crash, `wsl --terminate` - stops beating; the dashboard calls
# a record stale after RUN_FRESH_S (120 s) without a beat.
#
#   rigboard_post <emu> <slot> <pid> <game> <title> <visible> <audio>
#       after the game is up; <visible>/<audio> are the run's 0/1 (its
#       --visible / --audio).  <title> is the name a person reads
#       ("Legends of Valhalla"); empty, the dashboard makes one from <game>.
#   rigboard_clear <emu> <slot>
#       from killgame.sh, so a stop clears the pill at once.
#   VISIBLE=$(rigboard_visible)
#       before the launch: whether the run's windows go on the desktop
#       (PAD-309) - what the caller said, else hidden for a labelled run.
#   AUDIO=$(rigboard_audio <visible> <audio>)
#       before the launch: a HIDDEN run never plays sound unless the person
#       asked for it in words (PAD_AUDIO_ASKED=1) - a sound nobody can find
#       the source of is the worst case (PAD-266).  Prints the 0/1 to use.
#
# Posting never fails a run: no board, no write, no word.

RIGBOARD_HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

#: The board as this side opens it: PAD_BOARD (the app passes it, tests set
#: it); else the Windows profile these tools live under (a checkout or an
#: install under /mnt/<d>/Users/<name>/); else ask Windows for its profile.
rigboard_dir() {
    if [ -n "${PAD_BOARD:-}" ]; then echo "$PAD_BOARD"; return 0; fi
    case "$RIGBOARD_HERE" in
        /mnt/[a-z]/Users/*/*)
            local u=${RIGBOARD_HERE#/mnt/?/Users/}
            echo "${RIGBOARD_HERE%%/Users/*}/Users/${u%%/*}/.pad-rig"
            return 0 ;;
    esac
    local w
    w=$(timeout 5 /mnt/c/Windows/System32/cmd.exe /d /c 'echo %USERPROFILE%' 2>/dev/null \
        | tr -d '\r' | tail -1)
    case "$w" in
        [A-Za-z]:\\*)
            w=$(printf '%s' "$w" | tr '\\' '/')
            echo "/mnt/$(printf %s "${w%%:*}" | tr 'A-Z' 'a-z')${w#?:}/.pad-rig" ;;
    esac
}

#: One field of a record written here (flat one-line JSON).
rigboard_field() {                  # <file> <key>
    [ -f "$1" ] || return 0
    sed -n -e "s/.*\"$2\": *\"\\([^\"]*\\)\".*/\\1/p" \
           -e "t" -e "s/.*\"$2\": *\\([0-9-][0-9]*\\).*/\\1/p" "$1" 2>/dev/null | head -1
}

#: Printable, quote-free: a record is written with printf, not a JSON library.
rigboard_clean() { printf '%s' "$1" | tr -cd "A-Za-z0-9 ._/:#+()&,!'-" | cut -c1-60; }

#: Whose run this is: the ticket.  The app's windows label themselves "PAD",
#: which says nothing on a board where every run is PAD's - so PAD_TICKET
#: (the triage app sets it on everything it launches) wins over that one.
rigboard_label() {
    local l=${PAD_LABEL:-}
    case "$l" in ""|PAD) l=${PAD_TICKET:-$l} ;; esac
    [ "$l" = PAD ] && l=
    rigboard_clean "$l"
}

rigboard_audio() {                  # <visible> <audio> -> the audio to use
    if [ "${1:-1}" = 0 ] && [ "${2:-0}" = 1 ] && [ "${PAD_AUDIO_ASKED:-0}" != 1 ]; then
        echo "note: a hidden run plays no sound - muted (PAD_AUDIO_ASKED=1 if it was asked for)" >&2
        echo 0
    else
        echo "${2:-0}"
    fi
}

#: Whether a run's windows go on the desktop, 0/1 (PAD-309). The caller's
#: word wins - PAD_VISIBLE, else PAD_HIDDEN (the one Spike 2 and the
#: sessions' rules use), and the app always says. Unsaid, a run for a ticket
#: or a session (it has a label) is HIDDEN: David, 2026-10-01, "shouldn't the
#: rigs always be headless (no window) when running?". An unlabelled one -
#: David at a terminal on his own rig - is seen, as before.
rigboard_visible() {
    case "${PAD_VISIBLE:-}" in 1) echo 1; return ;; ?*) echo 0; return ;; esac
    case "${PAD_HIDDEN:-}" in 1) echo 0; return ;; ?*) echo 1; return ;; esac
    [ -n "$(rigboard_label)" ] && echo 0 || echo 1
}

rigboard_post() {                   # <emu> <slot> <pid> <game> <title> <visible> <audio>
    local emu=$1 slot pid game=$4 title=${5:-} d f hidden=false audio=false
    slot=$(printf '%s' "${2:-0}" | tr -cd 0-9); slot=${slot:-0}
    pid=$(printf '%s' "${3:-}" | tr -cd 0-9)
    [ -n "$pid" ] && [ -n "$emu" ] || return 0
    d=$(rigboard_dir); [ -n "$d" ] || return 0
    mkdir -p "$d" 2>/dev/null || return 0
    f=$d/$emu-$slot.run
    [ "${6:-1}" = 0 ] && hidden=true
    [ "${7:-0}" = 1 ] && audio=true
    # RIGBOARD_ROOT (PAD-943): the run's work dir as its own distro sees it,
    # for a Windows reader that attaches to the run's files (the Visual
    # Pinball controller reads a Spike 1 run's s1hw.state over
    # \\wsl.localhost); Spike 2's slot-N.run has carried `root` all along.
    printf '{"emu":"%s","slot":%s,"game":"%s","title":"%s","label":"%s","distro":"%s","pid":%s,"started":%s,"hidden":%s,"audio":%s,"root":"%s"}\n' \
        "$emu" "$slot" "$(rigboard_clean "$game")" "$(rigboard_clean "$title")" \
        "$(rigboard_label)" "${WSL_DISTRO_NAME:-$(uname -n)}" "$pid" "$(date +%s)" \
        "$hidden" "$audio" "$(printf '%s' "${RIGBOARD_ROOT:-}" | tr -cd 'A-Za-z0-9._/-')" \
        > "$f.tmp" 2>/dev/null && mv -f "$f.tmp" "$f" 2>/dev/null || return 0
    # The beater.  It removes the record only while the record is still ITS
    # run's: a new run on the same rig has rewritten it with another pid.
    # Detached whole (setsid -f, stdin closed), or it dies with the wsl.exe
    # that ran the launcher (tools/bof_emu learned that).
    # A run that LIVES but no longer progresses (PAD-1341) still beats: a
    # zombie passes kill -0, a game blocked in the kernel (D state) keeps its
    # /proc. So each beat also looks at the run's process tree, and a run
    # that has been D or Z for RIGBOARD_STUCK_BEATS beats running (a minute)
    # puts "state":"D"/"Z" in the record; the dashboard flags the run STUCK.
    export -f rigboard_tree_state rigboard_set_state rigboard_thaw
    setsid -f bash -c '
        f=$1; p=$2; t=$3; k=$4; n=0; was=
        mine() { grep -q "\"pid\":$p," "$f" 2>/dev/null; }
        # /proc first: kill -0 says "no" for a live pid of another user.
        alive() { [ -d "/proc/$p" ] || kill -0 "$p" 2>/dev/null; }
        while alive && mine; do
            sleep "$t"
            rigboard_thaw "$p"
            s=$(rigboard_tree_state "$p")
            if [ -n "$s" ]; then n=$((n + 1)); else n=0; fi
            [ "$n" -ge "$k" ] || s=
            if [ "$s" != "$was" ] && mine; then rigboard_set_state "$f" "$s" && was=$s; fi
            touch -c "$f" 2>/dev/null
        done
        mine && rm -f "$f"
    ' rigboard-beat "$f" "$pid" "${RIGBOARD_BEAT_S:-10}" "${RIGBOARD_STUCK_BEATS:-6}" \
        < /dev/null > /dev/null 2>&1
    return 0
}

#: D when any process in <pid>'s tree is blocked in the kernel, else Z when
#: the GAME is a zombie, else nothing. A zombie elsewhere in the tree says
#: nothing: a healthy Godot game never reaps the `sh` it ran once (PAD-2540).
#: Some runs post a launcher's pid (JJP's bash, Spike 1's emu_root.sh), so a
#: launcher with nothing but dead children counts as dead too. One ps per beat.
rigboard_tree_state() {             # <pid>
    ps -e -o pid=,ppid=,stat=,comm= 2>/dev/null | awk -v r="$1" '
        function dead(p, n,   i, k) {
            if (st[p] == "Z") return 1
            if (n > 32 || !kids[p] || cm[p] !~ /^(ba|da)?sh$|^(runuser|su|sudo|setsid|unshare|timeout|env)$/) return 0
            k = split(kids[p], a_, " ")
            for (i = 1; i <= k; i++) kid[p, i] = a_[i]
            for (i = 1; i <= k; i++) if (!dead(kid[p, i], n + 1)) return 0
            return 1
        }
        { par[$1] = $2; st[$1] = substr($3, 1, 1); cm[$1] = $4; kids[$2] = kids[$2] " " $1 }
        END {
            for (p in par) {
                q = p; n = 0
                while (q != r && (q + 0) > 1 && n < 64) { q = par[q]; n++ }
                if (q == r && st[p] == "D") d = 1
            }
            if (d) print "D"; else if ((r in par) && dead(r, 0)) print "Z"
        }'
}

# THE FROZEN WRAPPER (PAD-2540). Most games start through `runuser`, which
# does su's job control: when its game is paused (SIGSTOP) it stops ITSELF,
# and resuming the game does not resume it. From then on it cannot reap: the
# game ends as a zombie under it and both stay until WSL restarts. Resumed,
# it reaps the game and exits by itself.

#: A game that ended under a frozen wrapper: let the wrapper reap it. The
#: beater runs this every beat, so a run that dies with no Stop goes too.
rigboard_thaw() {                   # <game pid>
    local s w
    s=$(ps -o stat=,ppid= -p "$1" 2>/dev/null) || return 0
    case "$s" in Z*) ;; *) return 0 ;; esac
    w=${s##* }
    case "$(ps -o stat=,comm= -p "$w" 2>/dev/null)" in
        T*runuser) kill -CONT "$w" 2>/dev/null ;;
    esac
    return 0
}

#: The runuser wrappers of the rig in folder <rig dir>, by their command line.
#: "rig1" is not "rig10": the folder's name has to end there.
rigboard_wrappers() {               # <rig dir>
    local p a
    [ -n "${1:-}" ] || return 0
    for p in $(pgrep -x runuser); do
        a=$(tr '\0' ' ' 2>/dev/null < "/proc/$p/cmdline") || continue
        case "$a " in *"$1"[/\ :]*) echo "$p" ;; esac
    done
}

#: From killgame.sh, once the rig's programs are stopped and before it proves
#: it: whatever wrapper is left goes on, reaps and exits; one that will not
#: is killed (init then reaps the game). 1 when one is still there.
rigboard_unwrap() {                 # <rig dir>
    local w i
    w=$(rigboard_wrappers "$1"); [ -n "$w" ] || return 0
    kill -CONT $w 2>/dev/null
    for i in $(seq 1 20); do w=$(rigboard_wrappers "$1"); [ -n "$w" ] || return 0; sleep 0.1; done
    kill -KILL $w 2>/dev/null
    for i in $(seq 1 20); do w=$(rigboard_wrappers "$1"); [ -n "$w" ] || return 0; sleep 0.1; done
    echo "killgame.sh: launcher still running:" $w >&2
    return 1
}

#: The record's "state", set (D/Z) or cleared (empty), in place.
rigboard_set_state() {              # <file> <state>
    local f=$1 s=$2
    { if [ -n "$s" ]; then
          sed -e 's/,"state":"[A-Z]*"//' -e 's/}[[:space:]]*$/,"state":"'"$s"'"}/' "$f"
      else
          sed -e 's/,"state":"[A-Z]*"//' "$f"
      fi; } > "$f.st" 2>/dev/null && mv -f "$f.st" "$f" 2>/dev/null
}

rigboard_clear() {                  # <emu> <slot>
    local d
    d=$(rigboard_dir); [ -n "$d" ] || return 0
    rm -f "$d/$1-${2:-0}.run" 2>/dev/null
    return 0
}
