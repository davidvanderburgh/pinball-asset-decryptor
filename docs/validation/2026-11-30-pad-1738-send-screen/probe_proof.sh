#!/bin/bash
# PAD-1738: the link probe (remote_send.LINK_PROBE) run by the Spike 2 card's own busybox sh under qemu-arm, in a
# private network/mount namespace: nothing on disk changes, nothing reaches off the PC.
# Run as root: unshare -n -m bash probe_proof.sh
set -u
R=/home/david/spike2root
P=/mnt/c/tmp/PAD-1738
mount --make-rprivate /
ip link set lo up
case_run() {   # <label> <dev> <wifi 0|1> <ssh_connection or empty>
    local label=$1 dev=$2 wifi=$3 conn=$4
    ip link del "$dev" 2>/dev/null
    ip link add "$dev" type dummy && ip link set "$dev" up && ip addr add 192.168.1.50/24 dev "$dev"
    ip route replace default via 192.168.1.1 dev "$dev"
    mount -t tmpfs t "$R/sys"; mkdir -p "$R/sys/class/net/lo" "$R/sys/class/net/$dev"
    if [ "$wifi" = 1 ]; then mkdir "$R/sys/class/net/$dev/wireless"; else echo 100 > "$R/sys/class/net/$dev/speed"; fi
    mount -t tmpfs t "$R/run"; mkdir -p "$R/run/wpa_supplicant"; cp "$P/probe.sh" "$R/run/probe.sh"
    [ "$wifi" = 1 ] && python3 -c "import socket,sys; socket.socket(socket.AF_UNIX).bind(sys.argv[1])" "$R/run/wpa_supplicant/$dev"
    mount -t tmpfs t "$R/dev"; mknod -m 666 "$R/dev/null" c 1 3
    mount -t proc p "$R/proc"
    # wpa_supplicant's answers, word for word as its wpa_cli prints them (machine_care reads the same two)
    cat > "$R/run/wpa_cli" <<'EOF'
#!/bin/sh
echo "wpa_cli $*" >> /run/asked
case "$*" in
  *signal_poll*) printf 'RSSI=-58\nLINKSPEED=433\nNOISE=9999\nFREQUENCY=5180\n' ;;
  *status*) printf 'bssid=aa:bb:cc:dd:ee:ff\nfreq=5180\nssid=home\nwpa_state=COMPLETED\n' ;;
esac
EOF
    chmod 755 "$R/run/wpa_cli"; mount --bind "$R/run/wpa_cli" "$R/usr/sbin/wpa_cli"
    echo "== $label"
    chroot "$R" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin SSH_CONNECTION="$conn" /bin/busybox.nosuid sh "/run/probe.sh" 2>&1 \
        < /dev/null || true
    [ -f "$R/run/asked" ] && sed 's/^/  asked: /' "$R/run/asked"
    umount "$R/usr/sbin/wpa_cli" "$R/proc" "$R/dev" "$R/sys"
    umount "$R/run"
    ip link del "$dev"
}
for c in "wifi, found by this login's address|wlan0|1|192.168.1.10 51000 192.168.1.50 22" \
         "wired, found by this login's address|eth0|0|192.168.1.10 51000 192.168.1.50 22" \
         "wifi, no SSH_CONNECTION: the default route's|wlan0|1|"; do
    IFS='|' read -r label dev wifi conn <<< "$c"
    case_run "$label" "$dev" "$wifi" "$conn" 2>&1
done
