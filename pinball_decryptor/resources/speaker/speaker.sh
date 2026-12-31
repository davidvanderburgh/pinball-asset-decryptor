#!/bin/sh
# PAD-2714: runs the machine's speaker (shairport-sync, an AirPlay receiver) while the game says it may.
#
# PAD's mode runtime starts this once, as the game starts (pad_mode_runtime.c "the machine as a speaker"), from the
# folder it lies in: /usr/local/padmode on a machine. speaker.cfg beside it names
#   fifo <path>    where the receiver puts the music and the runtime takes it from
#   state <path>   what the runtime writes twice a second: "1 <seconds>" the speaker may be offered, "0 <seconds>" a game is on
#   name <text>    what the phone lists it as
# On 0 the receiver is stopped, so the machine leaves the phone's list and nothing of it runs during a game. It is also
# stopped when the state file has not changed for 10 s: the game is stuck, or gone. A stuck one (a slow card at power-on)
# that goes on gets its speaker back; after a minute this ends, and the next start of the game brings both back.
# The receiver gives up root itself, before it opens the network.
# The card's own sleep (BusyBox 1.23) takes whole seconds only: a fraction is an error, and no wait at all.
here=${0%/*}
cfg=$here/speaker.cfg
receiver=$here/shairport-sync
PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
export PATH
umask 022

fifo= state= name=
while read -r key value; do
    case $key in
        fifo) fifo=$value ;;
        state) state=$value ;;
        name) name=$value ;;
    esac
done < "$cfg"
[ -n "$fifo" ] && [ -n "$state" ] && [ -n "$name" ] && [ -x "$receiver" ] || exit 1

mine=$state.pid
pid=
address=
stop() {
    [ -n "$pid" ] || return
    kill "$pid" 2>/dev/null                 # it says goodbye to the phones first
    n=0
    while kill -0 "$pid" 2>/dev/null && [ $n -lt 2 ]; do sleep 1; n=$((n + 1)); done
    kill -9 "$pid" 2>/dev/null
    wait "$pid" 2>/dev/null
    pid=
}
trap 'stop; exit 0' TERM INT HUP

# one at a time: the one before this ends when it sees another's number here
echo $$ > "$mine"
[ -p "$fifo" ] || { rm -f "$fifo"; mkfifo "$fifo"; }
chmod 666 "$fifo"                           # the receiver writes it as nobody

last= offer= still=0 wait=0
while :; do
    sleep 1
    read -r other < "$mine" 2>/dev/null
    [ "$other" = $$ ] || break
    now=
    read -r now < "$state" 2>/dev/null
    if [ -n "$now" ] && [ "$now" != "$last" ]; then
        last=$now
        offer=$now
        still=0
    else
        still=$((still + 1))
        [ $still -lt 60 ] || break
        [ $still -lt 10 ] || offer=         # 10 s without a word from the game
    fi
    case $offer in
        1*) ;;
        *) stop; continue ;;
    esac
    [ $wait -gt 0 ] && { wait=$((wait - 1)); continue; }
    wait=1                                  # the network is looked at every 2 s
    was=$address
    address=$(ip -4 addr show 2>/dev/null | sed -n 's/^ *inet \([0-9.]*\).*/\1/p' | grep -v '^127\.')
    if [ -n "$pid" ]; then
        # gone by itself, or it told the phones an address the machine no longer has
        if [ "$address" != "$was" ] || ! kill -0 "$pid" 2>/dev/null; then stop; fi
    fi
    if [ -z "$pid" ] && [ -n "$address" ]; then
        "$receiver" -a "$name" -o pipe -- "$fifo" < /dev/null > /dev/null 2>&1 &
        pid=$!
    fi
done
stop
