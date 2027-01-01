#!/bin/bash
# PAD-2717 emulator proof: two emulated machines, each on a network of its own, that share nothing but a relay.
#
#   proof_pad2717_net.sh up | down          networks pad1 and pad2: the machine is 10.77.N.2, this computer 10.77.N.1
#   proof_pad2717_net.sh relay | norelay    the relay a person runs (duel_relay.py), on this computer
#   proof_pad2717_net.sh names              a name server for both networks (run once the games are up: it is written into their resolv.conf)
#   proof_pad2717_net.sh slow <N> <ms> [%]  every packet to machine N waits that long, and so many are lost
#   proof_pad2717_net.sh cut|heal <N>       machine N's line goes dead, and is back
#   proof_pad2717_net.sh job <key> <card>   rigbatch's job: proof_pad2600_job.sh inside the key's network
#                                           (garage is 1, cellar 2)
#
# As root in the rigs' distro. $IPDIR: a folder iproute2 was unpacked in, when the distro has no `ip`.
W=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
IPDIR=${IPDIR:-/tmp/PAD-2717/ip/x}
T=/tmp/PAD-2717
ipr() { if command -v ip > /dev/null; then ip "$@"; else LD_LIBRARY_PATH=$IPDIR/usr/lib/x86_64-linux-gnu "$IPDIR/bin/ip" "$@"; fi; }
tcr() { if command -v tc > /dev/null; then tc "$@"; else LD_LIBRARY_PATH=$IPDIR/usr/lib/x86_64-linux-gnu "$IPDIR/sbin/tc" "$@"; fi; }
stop_names() { [ -s $T/names.pid ] && kill "$(cat $T/names.pid)" 2>/dev/null; rm -f $T/names.pid; }
stop_relay() { [ -s $T/relay.pid ] && kill "$(cat $T/relay.pid)" 2>/dev/null; rm -f $T/relay.pid; }
case $1 in
up)
    for n in 1 2; do
        ipr netns add pad$n || exit 1
        ipr link add vh$n type veth peer name eth0 netns pad$n || exit 1
        ipr addr add 10.77.$n.1/24 dev vh$n; ipr link set vh$n up
        echo 0 > /proc/sys/net/ipv4/conf/vh$n/forwarding         # no way from one machine to the other through here
        ipr -n pad$n addr add 10.77.$n.2/24 dev eth0; ipr -n pad$n link set eth0 up; ipr -n pad$n link set lo up
        ipr -n pad$n route add default via 10.77.$n.1
    done ;;
down)
    stop_relay; stop_names
    for n in 1 2; do
        # what still runs in the network is this proof's own: a rig's hidden screen outlives its run
        for p in $(ipr netns pids pad$n 2>/dev/null); do kill "$p" 2>/dev/null; done
        ipr netns del pad$n; ipr link del vh$n 2>/dev/null
    done ;;
relay)
    stop_relay
    cd "$W" || exit 1
    setsid python3 pinball_decryptor/duel_relay.py --bind 0.0.0.0 --port 28527 > $T/relay.log 2>&1 < /dev/null &
    echo $! > $T/relay.pid; sleep 1; cat $T/relay.log ;;
names)                                                           # every name is this computer, on either network
    setsid python3 - > $T/names.log 2>&1 <<'P' &
import select, socket
socks = []
for n in (1, 2):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("10.77.%d.1" % n, 53)); socks.append((s, n))
while True:
    for s in select.select([s for s, _ in socks], [], [])[0]:
        q, who = s.recvfrom(512); n = dict(socks)[s]
        print(who, q[12:], flush=True)
        s.sendto(q[:2] + b"\x81\x80\0\1\0\1\0\0\0\0" + q[12:] + b"\xc0\x0c\0\1\0\1\0\0\0\x3c\0\4" + bytes((10, 77, n, 1)), who)
P
    echo $! > $T/names.pid; sleep 1
    # what udhcpc writes on a machine, into each running game's own /run
    for p in $(pgrep -x game); do
        for n in 1 2; do
            [ /proc/$p/ns/net -ef /run/netns/pad$n ] && echo "nameserver 10.77.$n.1" > /proc/$p/root/run/resolv.conf
        done
    done ;;
norelay) stop_relay ;;
slow) tcr qdisc replace dev vh$2 root netem delay "${3}ms" ${4:+loss "$4%"} ;;
cut) ipr link set vh$2 down ;;
heal) ipr link set vh$2 up ;;
job)
    case $2 in garage*) n=1 ;; *) n=2 ;; esac
    exec nsenter --net=/run/netns/pad$n bash "$W/scripts/proof_pad2600_job.sh" "$2" "$3" ;;
*) sed -n 2,14p "$0"; exit 1 ;;
esac
