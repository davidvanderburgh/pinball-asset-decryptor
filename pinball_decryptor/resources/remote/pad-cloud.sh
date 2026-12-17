#!/bin/sh
# PAD-1794: this machine sends its own crash reports to PAD's server, for when no PC is there to collect them.
# Only when the owner turned it on in PAD (My machines, Machine care), which put this file, its settings
# (pad-cloud.cfg beside it: the machine's key, the server's address) and /etc/rc5.d/S96padcloud on the card
# (/etc/init.d/S96padcloud on Spike 3).
#
# It runs beside the game, never inside it: S96padcloud starts it at boot at the lowest priority. Every minute it
# looks at PAD's crash records (/dump/pad_crashes, kept by the flight recorder) and posts what is new over HTTPS,
# with the card's own openssl checking the server's certificate. Once a day it also posts one health line.
# Nothing else: no game recordings, no Wi-Fi names, no addresses, no initials (scrub below). At most one post every
# 5 minutes; with no network, or the server saying no, it waits longer each time and tries again quietly.
# What it has sent is listed in /dump/pad_cloud; its last try is in /dump/pad_cloud/last for PAD's status.
#
#   pad-cloud start     the loop, in the background (S96padcloud links here)
#   pad-cloud stop      ends a running loop
#   pad-cloud once      one pass now (PAD's "Send now", and the tests)
#   pad-cloud body      prints what a pass would send, without sending (the tests)
R=${PAD_CLOUD_ROOT:-}
CFG=$R/usr/local/bin/pad-cloud.cfg
D=$R/dump/pad_cloud
CR=$R/dump/pad_crashes
HN=$R/run/pad-health.now
MK=$R/usr/local/padmode/makers
T=$R/run/pad-cloud
PID=$T.pid
EVERY=${PAD_CLOUD_EVERY:-60}
FIRST=${PAD_CLOUD_FIRST:-90}
MAXREC=5

cfg() { sed -n "s/^$1 //p" "$CFG" 2>/dev/null | head -n 1; }
now() { date +%s; }

# no personal data: addresses, MAC addresses, Wi-Fi lines, Insider account ids, initials
scrub() {
  sed -r -e '/[Ss][Ss][Ii][Dd]|[Pp][Ss][Kk]|[Pp]assphrase|[Pp]assword|wpa_/d' \
    -e 's/[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}/[address]/g' \
    -e 's/[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}/[mac]/g' \
    -e 's/[0-9A-Fa-f]{32}/[id]/g' \
    -e 's/([Ii]nitials[^:=]*[:=]? *)[A-Za-z0-9 ]{1,3}/\1[initials]/g' \
    -e 's/^@/ @/'
}

sent() { [ -f "$D/sent" ] && grep -qxF "$1" "$D/sent"; }

# the maker of the first mode named on a crash record's "mode:" line, when the owner shares with makers
maker_of() {
  [ "$(cfg share)" = 1 ] && [ -f "$MK" ] || return 0
  for w in $(sed -n 's/^mode: //p' "$1" | head -n 1 | tr -c 'A-Za-z0-9_\n' ' '); do
    m=$(sed -n "s/^$w \([0-9a-f]\{32\}\)$/\1/p" "$MK" | head -n 1)
    [ -n "$m" ] && { echo "$m"; return 0; }
  done
}

# writes the body to $1 and the ids it holds to $1.ids; prints how many records
build() {
  out=$1
  : > "$out.ids"
  {
    echo "pad-cloud 1"
    # /games/game links to the game's folder, or to the program in it (godzilla_le/game)
    g=$(readlink "$R/games/game" 2>/dev/null)
    g=${g%/}
    g=${g%/game}
    echo "game ${g##*/}"
  } > "$out"
  n=0
  for f in $(ls "$CR"/crash-*.txt 2>/dev/null); do
    [ $n -ge $MAXREC ] && break
    t=$(sed -n 's/^time: \([0-9]*\).*/\1/p' "$f" | head -n 1)
    [ -n "$t" ] || continue
    # one being written now waits for the next pass
    [ $(( $(now) - $(stat -c %Y "$f" 2>/dev/null || echo 0) )) -ge 10 ] || continue
    id="crash $t ${f##*/}"
    sent "$id" && continue
    echo "@crash $t ${f##*/}" >> "$out"
    m=$(maker_of "$f")
    [ -n "$m" ] && echo "maker $m" >> "$out"
    # the card's busybox head has no -c
    dd if="$f" bs=12000 count=1 2>/dev/null | scrub >> "$out"
    echo "$id" >> "$out.ids"
    n=$((n + 1))
  done
  if [ -f "$CR/hangs.log" ] && [ $n -lt $MAXREC ]; then
    # one block a hang: "== hang N, <date> (time T): ..." and the lines up to the next
    awk '/^== hang [0-9]+, .*\(time [0-9]+\)/ { t = $0; sub(/.*\(time /, "", t); sub(/\).*/, "", t);
                                               n = $3; sub(/,/, "", n); print "@hang " t " hang-" n; next }
         { print }' "$CR/hangs.log" > "$T.hangs"
    while IFS= read -r line; do
      case "$line" in
        "@hang "*) keep=0; set -- $line
                   if [ $n -lt $MAXREC ] && ! sent "hang $2 $3"; then
                     keep=1; n=$((n + 1)); echo "$line" >> "$out"; echo "hang $2 $3" >> "$out.ids"
                   fi ;;
        *) [ "$keep" = 1 ] && printf '%s\n' "$line" | scrub >> "$out" ;;
      esac
    done < "$T.hangs"
    rm -f "$T.hangs"
  fi
  last=$(cat "$D/health" 2>/dev/null)
  t=$(now)
  if [ $((t - ${last:-0})) -ge 86400 ] && [ -f "$HN" ]; then
    echo "@health $t daily" >> "$out"
    grep -E '^(s|m) ' "$HN" | head -n 20 | scrub >> "$out"
    [ -f "$CR/counts" ] && sed 's/^/counts /' "$CR/counts" | scrub >> "$out"
    echo "health $t" >> "$out.ids"
    n=$((n + 1))
  fi
  echo $n
}

# posts file $1 over HTTPS to the address in the settings; prints the server's status code, or nothing
post() {
  url=$(cfg url)
  rest=${url#https://}
  [ "$rest" != "$url" ] || return 0
  hostport=${rest%%/*}
  path=/${rest#*/}
  [ "$hostport" = "$rest" ] && path=/
  host=${hostport%%:*}
  port=${hostport#*:}
  [ "$port" = "$hostport" ] && port=443
  ca=$(cfg ca)
  [ -n "$ca" ] || ca=$R/etc/ssl/certs/ca-certificates.crt
  len=$(wc -c < "$1")
  hdr=$host
  [ "$port" = 443 ] || hdr=$host:$port
  {
    printf 'POST %s HTTP/1.1\r\nHost: %s\r\nAuthorization: Bearer %s\r\nX-PAD-Key: %s\r\n' "$path" "$hdr" \
      "$(cfg key)" "$(cfg app)"
    printf 'Content-Type: text/plain\r\nContent-Length: %s\r\nUser-Agent: pad-cloud/1\r\nConnection: close\r\n\r\n' "$len"
    cat "$1"
  } > "$T.req"
  chmod 600 "$T.req"
  # the certificate must be for this server, not only signed by someone the card trusts
  check=-verify_hostname
  case "$host" in *[!0-9.]*) ;; *) check=-verify_ip ;; esac
  ${PAD_CLOUD_OPENSSL:-openssl} s_client -quiet -connect "$host:$port" -servername "$host" \
    $check "$host" -CAfile "$ca" -verify_return_error < "$T.req" > "$T.resp" 2> "$T.err" &
  p=$!
  ( sleep 30; kill $p 2>/dev/null ) &
  w=$!
  wait $p
  kill $w 2>/dev/null
  rm -f "$T.req"
  sed -n '1s/^HTTP\/1\.[01] \([0-9][0-9][0-9]\).*/\1/p' "$T.resp"
}

# one pass: what is new, sent when it is time
pass() {
  [ -f "$CFG" ] || return 0
  mkdir -p "$D"
  t=$(now)
  nxt=$(cat "$D/next" 2>/dev/null)
  [ "$t" -ge "${nxt:-0}" ] || return 0
  n=$(build "$T.body")
  [ "$n" -gt 0 ] || { rm -f "$T.body" "$T.body.ids"; return 0; }
  code=$(post "$T.body")
  fails=$(cat "$D/fails" 2>/dev/null)
  case "$code" in
    2??)
      cat "$T.body.ids" >> "$D/sent"
      tail -n 400 "$D/sent" > "$D/sent.new" && mv "$D/sent.new" "$D/sent"
      h=$(sed -n 's/^health //p' "$T.body.ids")
      [ -n "$h" ] && echo "$h" > "$D/health"
      echo 0 > "$D/fails"
      echo $((t + 300)) > "$D/next"
      echo "$t sent $n $code" > "$D/last" ;;
    *)
      fails=$(( ${fails:-0} + 1 ))
      echo $fails > "$D/fails"
      wait=$((60 << (fails < 8 ? fails : 8)))
      [ "$code" = 429 ] && wait=3600
      [ $wait -gt 21600 ] && wait=21600
      echo $((t + wait)) > "$D/next"
      why=$code
      if [ -z "$code" ]; then
        why=no-network
        grep -q -i "verify" "$T.err" 2>/dev/null && why=certificate
      fi
      echo "$t failed $n $why" > "$D/last" ;;
  esac
  rm -f "$T.body" "$T.body.ids" "$T.resp" "$T.err"
}

case "$1" in
  start)
    # at boot (S96padcloud in /etc/rc5.d, or /etc/init.d on Spike 3, links here) and when PAD turns it on: the loop goes to the background
    [ -f "$PID" ] && kill -0 "$(cat "$PID")" 2>/dev/null && exit 0
    "$0" loop < /dev/null > /dev/null 2>&1 &
    ;;
  loop)
    [ -f "$PID" ] && kill -0 "$(cat "$PID")" 2>/dev/null && exit 0
    mkdir -p "${T%/*}"
    echo $$ > "$PID"
    # the lowest priority: the game always comes first (openssl inherits it)
    renice -n 19 -p $$ > /dev/null 2>&1
    sleep "$FIRST"
    while [ -f "$CFG" ]; do
      pass
      sleep "$EVERY"
    done
    rm -f "$PID" ;;
  stop)
    [ -f "$PID" ] && kill "$(cat "$PID")" 2>/dev/null
    rm -f "$PID" "$T".* ;;
  once)
    rm -f "$D/next"
    pass
    cat "$D/last" 2>/dev/null ;;
  body)
    mkdir -p "$D"
    build "$T.body" > /dev/null
    cat "$T.body"
    rm -f "$T.body" "$T.body.ids" ;;
esac
exit 0
