#!/bin/bash
set -u
V=$1; W=$2; REL=$3; R=$W/root_$V
mkdir -p "$R" "$W/up_$V" "$W/wk_$V"
mount --make-rprivate /
mount -t overlay o -o lowerdir=$W/lower,upperdir=$W/up_$V,workdir=$W/wk_$V "$R"
for d in run tmp var/volatile dump data; do [ -d "$R/$d" ] && [ ! -L "$R/$d" ] && mount -t tmpfs t "$R/$d"; done
mkdir -p "$R/var/volatile/tmp" "$R/var/volatile/run"
# the card's own links (its /tmp leads to /var/volatile/tmp), followed inside the stand-in
inroot() { local p=$1; while [ -L "$R$p" ]; do local t; t=$(readlink "$R$p"); case "$t" in /*) p=$t;; *) p=$(dirname "$p")/$t;; esac; done; echo "$R$p"; }
T=$(inroot /tmp); D=$(inroot /dump); mkdir -p "$T" "$D"
echo "  card links: /tmp -> ${T#$R}, /dump -> ${D#$R}"
mount -t proc p "$R/proc"; mount --bind /dev/null "$R/proc/sys/kernel/core_pattern"
mount -t tmpfs t "$R/dev"; for n in "null c 1 3" "zero c 1 5" "urandom c 1 9" "tty c 5 0" "console c 5 1"; do set -- $n; mknod -m 666 "$R/dev/$1" $2 $3 $4; done
# the plugin as a card build puts it: the release's files, enabled, and the start-up script with the block
mkdir -p "$R/usr/local/spikebt"; cp "$REL"/* "$R/usr/local/spikebt/"; touch "$R/usr/local/spikebt/enabled"
cp "$W/gm_$V" "$R/etc/init.d/game_monitor"; chmod 755 "$R/etc/init.d/game_monitor"
# stand-ins for the two parts that need a real Wandboard: the radio (its kernel module) and the helper (its socket)
printf '#!/bin/sh\nexit 0\n' > "$R/usr/local/spikebt/radio-start.sh"
cat > "$R/usr/local/spikebt/spikebt" <<'S'
#!/bin/sh
echo "helper started" >> /tmp/helper-starts
while true; do sleep 1; done
S
chmod 755 "$R/usr/local/spikebt/"*
mkdir -p "$D/spikebt"
# the game: a stand-in named game, as the real one is; it writes down how it was started
mkdir -p "$R/games"; mount -t tmpfs t "$R/games"
cat > "$R/games/game" <<'S'
#!/bin/sh
echo "GAME started, LD_PRELOAD=$LD_PRELOAD" >> /tmp/game.log
while true; do sleep 1; done
S
chmod 755 "$R/games/game"
printf '#!/bin/sh\nwhile true; do sleep 1; done\n' > "$R/usr/local/bin/boot_display.pad"; chmod 755 "$R/usr/local/bin/boot_display.pad"
for p in /usr/local/bin/boot_display /usr/local/spike/boot_display; do [ -f "$R$p" ] && mount --bind "$R/usr/local/bin/boot_display.pad" "$R$p"; done
for p in /usr/local/bin/dprint /usr/local/spike/dprint; do [ -f "$R$p" ] && mount --bind /bin/true "$R$p" 2>/dev/null; done
# the helper's socket: made from outside each time the launcher starts its helper (it removes the old one first)
( n=0; while [ $n -lt 400 ]; do :
    if [ -e "$T/helper-starts" ] && [ ! -S "$D/spikebt/live/menu.sock" ] && [ -d "$D/spikebt/live" ]; then
      python3 -c "import socket,sys; socket.socket(socket.AF_UNIX).bind(sys.argv[1])" "$D/spikebt/live/menu.sock" 2>/dev/null
    fi; sleep 0.3; n=$((n+1)); done ) &
chroot "$R" /bin/sh -c '/bin/sh -x /etc/init.d/game_monitor /games/game </dev/null >/tmp/gm.log 2>&1 &'
cp "$W/restart.sh" "$T/restart.sh"
waitfor() { local i=0; while [ $i -lt 60 ]; do [ "$(grep -c "GAME started" "$T/game.log" 2>/dev/null || echo 0)" -ge "$1" ] && return 0; sleep 1; i=$((i+1)); done; return 1; }
state() { if [ -e "$D/spikebt/disabled" ]; then echo "SWITCHED OFF (mark there)"; else echo "on (no mark)"; fi; }
last() { tail -1 "$T/game.log" | sed 's/^GAME started, //'; }
waitfor 1 && echo "  first start: $(last)   Bluetooth: $(state)"
echo "  restart, the app's own way: $(chroot "$R" /bin/sh /tmp/restart.sh | tail -1)"
waitfor 2 && echo "  after the restart: Bluetooth: $(state)   next start: $(last)"
sleep 2
echo "  restart again: $(chroot "$R" /bin/sh /tmp/restart.sh | tail -1)"
waitfor 3 && echo "  after the second restart: Bluetooth: $(state)   next start: $(last)"
rm -f "$D/spikebt/disabled"
for d in $R/proc/[0-9]*; do read -r s < $d/stat 2>/dev/null; case "$s" in *" (game) "*) g=${d#$R/proc/};; esac; done
pid_game() { g=; for d in $R/proc/[0-9]*; do read -r s < $d/stat 2>/dev/null; case "$s" in *" (game) "*) g=${d#$R/proc/};; esac; done; }
kill -SEGV $g; waitfor 4 && echo "  mark taken away by hand, then a crash (SIGSEGV) so the game starts again: next start: $(last)   Bluetooth: $(state)"
sleep 2; pid_game; kill -SEGV $g; echo "  a crash again (SIGSEGV)"
waitfor 5 && echo "  after the crash: Bluetooth: $(state)   next start: $(last)"
echo "  launcher's own log: $(grep -h 'disabled after' "$D/spikebt/live/helper.log" 2>/dev/null | sed 's/; stock.*//' | tr '\n' '|')"

