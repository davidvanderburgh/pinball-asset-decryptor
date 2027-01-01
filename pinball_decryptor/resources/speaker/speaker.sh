#!/bin/sh
# PAD-2714: runs the machine's speaker while the game says it may: shairport-sync, an AirPlay receiver, and dlna-speaker
# (PAD-2802), a DLNA one for Android phones.
#
# PAD's mode runtime starts this once, as the game starts (pad_mode_runtime.c "the machine as a speaker"), from the
# folder it lies in: /usr/local/padmode on a machine. speaker.cfg beside it names
#   fifo <path>    where the receivers put the music and the runtime takes it from
#   state <path>   what the runtime writes twice a second: "1 <seconds>" the speaker may be offered, "0 <seconds>" a game is on
#   name <text>    what the phone lists it as
# On 0 the receivers are stopped, so the machine leaves the phone's list and nothing of it runs during a game. They are also
# stopped when the state file has not changed for 10 s: the game is stuck, or gone. A stuck one (a slow card at power-on)
# that goes on gets its speaker back; after a minute this ends, and the next start of the game brings both back.
# Each receiver gives up root itself, before it opens the network. Both are offered at once and share the fifo: the first to
# play holds its lock, and the other tells its phone the speaker is busy. One that dies is started again by itself.
# The card's own sleep (BusyBox 1.23) takes whole seconds only: a fraction is an error, and no wait at all.
here=${0%/*}
cfg=$here/speaker.cfg
airplay=$here/shairport-sync
dlna=$here/dlna-speaker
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
[ -n "$fifo" ] && [ -n "$state" ] && [ -n "$name" ] && [ -x "$airplay" ] && [ -x "$dlna" ] || exit 1

mine=$state.pid
apid= dpid=
address=
runs() { [ -n "$1" ] && kill -0 "$1" 2>/dev/null; }
stop() {
    [ -n "$apid$dpid" ] || return
    kill $apid $dpid 2>/dev/null            # they say goodbye to the phones first
    n=0
    while { runs "$apid" || runs "$dpid"; } && [ $n -lt 2 ]; do sleep 1; n=$((n + 1)); done
    kill -9 $apid $dpid 2>/dev/null
    wait $apid $dpid 2>/dev/null
    apid= dpid=
}
trap 'stop; exit 0' TERM INT HUP

# one at a time: the one before this ends when it sees another's number here
echo $$ > "$mine"
[ -p "$fifo" ] || { rm -f "$fifo"; mkfifo "$fifo"; }
chmod 666 "$fifo"                           # the receivers write it as nobody
[ -f "$fifo.volume" ] || : > "$fifo.volume" # an Android phone's volume, kept for after the game
chmod 666 "$fifo.volume"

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
    [ "$address" = "$was" ] || stop         # they told the phones an address the machine no longer has
    [ -n "$address" ] || continue
    if ! runs "$apid"; then
        "$airplay" -a "$name" -o pipe -- "$fifo" < /dev/null > /dev/null 2>&1 &
        apid=$!
    fi
    if ! runs "$dpid"; then
        "$dlna" -a "$name" -- "$fifo" < /dev/null > /dev/null 2>&1 &
        dpid=$!
    fi
done
stop
