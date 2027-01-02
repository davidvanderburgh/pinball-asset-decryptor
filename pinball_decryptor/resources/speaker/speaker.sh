#!/bin/sh
# PAD-2714: runs the machine's speaker while the game says it may: shairport-sync, an AirPlay receiver, and dlna-speaker
# (PAD-2802), a DLNA one for Android phones, and, where speaker.cfg asks for it, bt-speaker, a Bluetooth one.
#
# PAD's mode runtime starts this once, as the game starts (pad_mode_runtime.c "the machine as a speaker"), from the
# folder it lies in: /usr/local/padmode on a machine. speaker.cfg beside it names
#   fifo <path>    where the receivers put the music and the runtime takes it from
#   state <path>   what the runtime writes twice a second: "1 <seconds>" the speaker may be offered, "0 <seconds>" a game is on
#   name <text>    what the phone lists it as
#   bluetooth      a USB Bluetooth adapter in the machine is a speaker too, with or without a network
#   bluetooth game the same where the adapter and bluetoothd are the game's own (PAD-2799: Spike 3, Jersey Jack)
# On 0 the receivers are stopped, so the machine leaves the phone's list and nothing of it runs during a game. They are also
# stopped when the state file has not changed for 10 s: the game is stuck, or gone. A stuck one (a slow card at power-on)
# that goes on gets its speaker back; after a minute this ends, and the next start of the game brings both back.
# Each receiver gives up root itself, before it opens the network. Both are offered at once and share the fifo: the first to
# play holds its lock, and the other tells its phone the speaker is busy. One that dies is started again by itself.
# Bluetooth is the card's own bluetoothd. Nothing in /etc is written: changed copies lie in /run and are mounted over the
# stock files. The headphones plugin (spike-pinball-bluetooth) starts that program itself, before the game, and keeps it: then
# the changes have to be there first ("speaker.sh early", from S30padbt), and only bt-speaker is started and stopped here.
# Where they are the game's, for a player's headphones, this starts, stops and changes neither: bt-speaker asks them for what it
# needs. PulseAudio, where there is one, plays a phone by itself, in a game too: it is told not to, and bt-speaker records it.
# The card's own sleep (BusyBox 1.23) takes whole seconds only: a fraction is an error, and no wait at all.
here=${0%/*}
cfg=$here/speaker.cfg
airplay=$here/shairport-sync
dlna=$here/dlna-speaker
bt=$here/bt-speaker
PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
export PATH
umask 022

fifo= state= name= bluetooth=
while read -r key value; do
    case $key in
        fifo) fifo=$value ;;
        state) state=$value ;;
        name) name=$value ;;
        bluetooth) bluetooth=${value:-1} ;;
    esac
done < "$cfg"
[ -n "$fifo" ] && [ -n "$state" ] && [ -n "$name" ] && [ -x "$airplay" ] && [ -x "$dlna" ] || exit 1

btrun=/run/pad-bluetooth                     # the changed copies
btkeys=/dump/padbt/keys                     # the phones it is paired with: /var/lib is gone at power-off
plugin() { [ -f /usr/local/spikebt/enabled ] && [ ! -e /dump/spikebt/disabled ]; }
over() {                                    # over <file>: what comes in is mounted over it, once
    [ -f "$1" ] && [ ! -f "$btrun/${1##*/}" ] || { cat > /dev/null; return; }
    cat > "$btrun/${1##*/}"
    [ -s "$btrun/${1##*/}" ] && mount -o bind "$btrun/${1##*/}" "$1"
}
bt_settings() {
    [ -d "$btrun" ] && return
    mkdir -p "$btrun"
    c=/etc/bluetooth
    # a phone may play to it, and finds bt-speaker's sink only, not bluetoothd's own
    sed -e 's/^\[General\].*/[General]\nEnable=Source/' -e '$s/$/\n\n[A2DP]\nSBCSinks=0/' $c/audio.conf 2>/dev/null | over $c/audio.conf
    sed -e '/^ *Class *=/d' -e 's/^\[General\].*/[General]\nClass = 0x240414/' $c/main.conf 2>/dev/null | over $c/main.conf
    c=/etc/dbus-1/system.d/bluetooth.conf   # bluetoothd may call bt-speaker back
    sed 's#</busconfig>#<policy user="root"><allow send_interface="org.bluez.MediaEndpoint"/></policy></busconfig>#' \
        $c 2>/dev/null | over $c
    bus=$(pidof dbus-daemon) && kill -HUP $bus
    plugin && return                        # it keeps its own keys
    mkdir -p $btkeys /var/lib/bluetooth && chmod 700 $btkeys && mount -o bind $btkeys /var/lib/bluetooth
}
bt_driver() {                               # the driver, once an adapter is in
    [ -d /sys/module/btusb ] && return
    [ "$(uname -r)" = 3.14.28_1.0.0_ga-wandboard+g08f5291 ] && [ -f "$here/btusb.ko" ] || return
    for i in /sys/bus/usb/devices/*/bInterfaceClass; do
        read -r class < "$i" && [ "$class" = e0 ] || continue
        if [ ! -d /lib/firmware/rtl_bt ]; then  # a Realtek adapter asks for its firmware here
            mkdir -p $btrun/fw/rtl_bt
            for f in "$here"/rtl*_fw.bin "$here"/rtl*_config.bin; do ln -sf "$f" $btrun/fw/rtl_bt/; done
            printf %s $btrun/fw > /sys/module/firmware_class/parameters/path
        fi
        insmod "$here/btusb.ko"
        return
    done
}
if [ "$1" = early ]; then
    [ -n "$bluetooth" ] && [ -x "$bt" ] && bt_settings
    exit 0
fi

mine=$state.pid
apid= dpid= bpid= hpid=
address=
runs() { [ -n "$1" ] && kill -0 "$1" 2>/dev/null; }
end() {                                     # end <pid>...: they say goodbye to the phones first
    [ -n "$*" ] || return
    kill "$@" 2>/dev/null
    n=0
    for p in "$@"; do
        while kill -0 $p 2>/dev/null && [ $n -lt 2 ]; do sleep 1; n=$((n + 1)); done
    done
    kill -9 "$@" 2>/dev/null
    wait "$@" 2>/dev/null
}
stop_net() { end $apid $dpid; apid= dpid=; }
stop() {
    end $apid $dpid $bpid
    apid= dpid= bpid=
    [ -n "$hpid" ] || return
    end $hpid                               # no phone can reach the adapter during a game
    hpid=
    hciconfig hci0 down 2>/dev/null
}
bt_pulse() {                                # PulseAudio leaves a phone's music to bt-speaker
    command -v pactl > /dev/null || return
    had=$(pactl list short modules 2>/dev/null | grep module-bluetooth-policy)
    case $had in *a2dp_source=false*) return ;; esac
    [ -z "$had" ] || pactl unload-module module-bluetooth-policy
    pactl load-module module-bluetooth-policy a2dp_source=false
}
bluetooth() {
    if [ "$bluetooth" = game ]; then
        runs "$bpid" && return
        [ -n "$(ls /sys/class/bluetooth 2>/dev/null)" ] && pidof bluetoothd > /dev/null || return
        bt_pulse > /dev/null 2>&1 < /dev/null
        trust=                              # Spike 3: see -t in bt-speaker.c
        grep -q Trusted=true /etc/init.d/S40bluetoothd 2>/dev/null && trust=-t
        "$bt" $trust -a "$name" -- "$fifo" < /dev/null > /dev/null 2>&1 &
        bpid=$!
        return
    fi
    bt_settings
    bt_driver
    [ -d /sys/class/bluetooth/hci0 ] || return
    if ! pidof bluetoothd > /dev/null; then
        plugin && return
        bluetoothd -n -p audio,hciops,mgmtops < /dev/null > /dev/null 2>&1 &
        hpid=$!
        return                              # the next look finds it ready
    fi
    runs "$bpid" && return
    "$bt" -a "$name" -- "$fifo" < /dev/null > /dev/null 2>&1 &
    bpid=$!
}
trap 'stop; exit 0' TERM INT HUP

# one at a time: the one before this ends when it sees another's number here
echo $$ > "$mine"
[ -p "$fifo" ] || { rm -f "$fifo"; mkfifo "$fifo"; }
chmod 666 "$fifo"                           # the receivers write it as nobody
[ -f "$fifo.volume" ] || : > "$fifo.volume" # an Android phone's volume, kept for after the game
[ -f "$fifo.phone" ] || : > "$fifo.phone"   # the Bluetooth phone to call back after the game
chmod 666 "$fifo.volume" "$fifo.phone"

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
    wait=1                                  # the network and the adapter are looked at every 2 s
    [ -z "$bluetooth" ] || [ ! -x "$bt" ] || bluetooth
    was=$address
    address=$(ip -4 addr show 2>/dev/null | sed -n 's/^ *inet \([0-9.]*\).*/\1/p' | grep -v '^127\.')
    [ "$address" = "$was" ] || stop_net     # they told the phones an address the machine no longer has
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
