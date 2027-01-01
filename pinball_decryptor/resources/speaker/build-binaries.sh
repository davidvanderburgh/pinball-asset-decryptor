#!/bin/sh
# build-binaries.sh - rebuild the receivers of the Network tab's Speaker page:
# armv7/shairport-sync (AirPlay, PAD-2714), armv7/dlna-speaker (DLNA, for
# Android, PAD-2802) and armv7/bt-speaker (Bluetooth, PAD-2802). Run it on Linux (WSL will do) with curl, make and
# patch; no root, no Docker. It downloads, checks and builds:
#
#   shairport-sync 4.3.7   classic AirPlay only, sound out to a pipe, its own
#                          small mDNS responder (tinysvcmdns), mbed TLS
#   mbed TLS 2.28.10       only its libmbedcrypto is linked
#   popt 1.19              the command line
#   FFmpeg 7.1.6           fetches and decodes what dlna-speaker.c (here) plays:
#                          sound only, http only, nothing under the GPL. A
#                          second, smaller build of it decodes SBC, the
#                          format of Bluetooth music, for bt-speaker.c
#   musl.cc cross gcc      static musl armhf, so the binary needs nothing from
#                          the card
#
# pad.patch, on top of the release: root is given up before anything listens,
# the Apple Lossless decoder never writes past its frame whatever a sender
# puts in a packet, impossible formats are refused, and a sender that says
# "plain PCM" and also gives a format line is played as PCM. Its address name on
# the network carries the hardware address, so two machines never share one. It
# shares the pipe with dlna-speaker: who plays first holds the pipe's lock, and
# the other tells its phone the speaker is busy.
#
# FFmpeg is LGPL 2.1 or later and linked into dlna-speaker. To put another
# FFmpeg in it, change the two lines that fetch and configure it and run this.
#
# There is no autotools step: config.h is written below. shairport-sync wants
# libconfig (LGPL) for a settings file the machine never has, so a stand-in
# header answers "no such setting" and none of libconfig is in the binary.
#
#   sh build-binaries.sh [work dir]       (default ~/pad-speaker-build)
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
WORK=${1:-$HOME/pad-speaker-build}
mkdir -p "$WORK"; cd "$WORK"

get() {  # url file sha256
  [ -f "$2" ] || curl -fsSL "$1" -o "$2"
  echo "$3  $2" | sha256sum -c - >/dev/null || { echo "error: $2 is not the pinned file" >&2; exit 1; }
}
get https://musl.cc/arm-linux-musleabihf-cross.tgz tc.tgz \
    11e155a090789c854afb5d91e57c81f441ccdb92f7f277789c3a6d5884a68e58
get https://codeload.github.com/mikebrady/shairport-sync/tar.gz/refs/tags/4.3.7 sps.tgz \
    a1242d100b61fe1fffbbf706e919ed51d6a341c9fb8293fb42046e32ae2b3338
get https://codeload.github.com/Mbed-TLS/mbedtls/tar.gz/refs/tags/v2.28.10 mbed.tgz \
    0f2e0525903a89ae1d39ce439d858be66933bda54c5b6102b72a29ed8fe7c088
get http://ftp.rpm.org/popt/releases/popt-1.x/popt-1.19.tar.gz popt.tgz \
    c25a4838fc8e4c1c8aacb8bd620edb3084a3d63bf8987fdad3ca2758c63240f9
get https://ffmpeg.org/releases/ffmpeg-7.1.6.tar.xz ff.tgz \
    d1406dea139dba8b99409d78222272fe25fe30cc5dad7e11c70874f45e4ed17f
for d in tc sps mbed popt ff; do
  [ "$d" = tc ] && [ -d tc ] && continue
  rm -rf "$d"; mkdir "$d"; tar xf "$d.tgz" -C "$d" --strip-components=1
done
TC="$WORK/tc/bin/arm-linux-musleabihf-"
export SOURCE_DATE_EPOCH=0
CF="-O2 -mcpu=cortex-a9 -mfpu=neon -mfloat-abi=hard -ffunction-sections -fdata-sections -ffile-prefix-map=$WORK=."

make -C mbed/library -j"$(nproc)" CC="${TC}gcc" AR="${TC}ar" CFLAGS="$CF" libmbedcrypto.a >mbed.log 2>&1

( cd popt && ./configure --host=arm-linux-musleabihf CC="${TC}gcc" CFLAGS="$CF" \
    --enable-static --disable-shared --disable-nls >../popt.log 2>&1 && make -j"$(nproc)" -C src >>../popt.log 2>&1 )

cd sps
patch -p1 -s < "$HERE/pad.patch"
mkdir -p stub
cat > stub/libconfig.h <<'H'
/* no settings file on the machine: every lookup says "not set" */
#pragma once
#include <stdio.h>
typedef struct { int none; } config_t;
#define CONFIG_TRUE 1
#define CONFIG_FALSE 0
#define CONFIG_ERR_FILE_IO 1
static inline void config_init(config_t *c) { c->none = 0; }
static inline void config_destroy(config_t *c) { (void)c; }
static inline int config_read_file(config_t *c, const char *f) { (void)c; (void)f; return 0; }
static inline void config_write(const config_t *c, FILE *f) { (void)c; (void)f; }
static inline void config_set_auto_convert(config_t *c, int v) { (void)c; (void)v; }
static inline int config_error_type(const config_t *c) { (void)c; return CONFIG_ERR_FILE_IO; }
static inline const char *config_error_file(const config_t *c) { (void)c; return ""; }
static inline const char *config_error_text(const config_t *c) { (void)c; return ""; }
static inline int config_error_line(const config_t *c) { (void)c; return 0; }
static inline int config_lookup_int(const config_t *c, const char *k, int *v) { (void)c; (void)k; (void)v; return 0; }
static inline int config_lookup_float(const config_t *c, const char *k, double *v) { (void)c; (void)k; (void)v; return 0; }
static inline int config_lookup_string(const config_t *c, const char *k, const char **v) { (void)c; (void)k; (void)v; return 0; }
H
cat > config.h <<'H'
#define PACKAGE "shairport-sync"
#define PACKAGE_NAME "shairport-sync"
#define PACKAGE_VERSION "4.3.7"
#define VERSION "4.3.7"
#define CONFIG_MBEDTLS 1
#define CONFIG_TINYSVCMDNS 1
#define CONFIG_PIPE 1
#define CONFIG_STDOUT 1
#define COMPILE_FOR_LINUX 1
#define COMPILE_FOR_LINUX_AND_FREEBSD 1
#define COMPILE_FOR_LINUX_AND_FREEBSD_AND_CYGWIN_AND_OPENBSD 1
#define HAVE_ATEXIT 1
#define HAVE_MKFIFO 1
#define HAVE_STDINT_H 1
#define HAVE_STDLIB_H 1
#define HAVE_STRING_H 1
#define HAVE_UNISTD_H 1
H
# musl gives a thread 128 KB of stack unless the program asks for more; the player needs more
SRC="shairport.c rtsp.c mdns.c mdns_tinysvcmdns.c tinysvcmdns.c common.c rtp.c player.c alac.c audio.c
     audio_pipe.c audio_stdout.c loudness.c activity_monitor.c"
"${TC}gcc" $CF -std=gnu11 -fno-common -static -pthread -DHAVE_CONFIG_H -include config.h -D_GNU_SOURCE \
  -DSYSCONFDIR='"/etc"' -Istub -I. -I../mbed/include -I../popt/src $SRC \
  ../mbed/library/libmbedcrypto.a ../popt/src/.libs/libpopt.a -lm -lrt -Wl,--gc-sections -Wl,-z,stack-size=1048576 -s -o ../shairport-sync
cd ..

# a raw stream's sample rate is in its type ("audio/L16;rate=44100;channels=2"), which http.c cuts at the ";"
sed -i 's/s->mime_type = av_get_token((const char \*\*)&p, ";");/s->mime_type = av_strdup(p);/' ff/libavformat/http.c
grep -q 's->mime_type = av_strdup(p);' ff/libavformat/http.c
# no --enable-gpl, no --enable-nonfree: what is built is LGPL 2.1 or later
rm -rf ffbt; cp -R ff ffbt
( cd ff && ./configure --enable-cross-compile --cross-prefix="$TC" --target-os=linux --arch=arm --cpu=cortex-a9 \
    --enable-neon --extra-cflags="$CF" --disable-everything --disable-autodetect --disable-programs --disable-doc \
    --disable-avdevice --disable-avfilter --disable-swscale --disable-postproc --disable-debug --enable-network \
    --enable-protocol=http,tcp --enable-demuxer=mp3,aac,mov,flac,ogg,wav,aiff,pcm_s16be \
    --enable-decoder=mp3float,aac,alac,flac,vorbis,opus,pcm_s16le,pcm_s16be,pcm_s24le,pcm_s24be,pcm_s32le,pcm_f32le,pcm_u8 \
    --enable-parser=mpegaudio,aac,flac,vorbis,opus >../ff.log 2>&1 && make -j"$(nproc)" >>../ff.log 2>&1 )
"${TC}gcc" $CF -std=gnu11 -Wall -Wextra -static -pthread -Iff "$HERE/dlna-speaker.c" ff/libavformat/libavformat.a \
  ff/libavcodec/libavcodec.a ff/libswresample/libswresample.a ff/libavutil/libavutil.a -lm -Wl,--gc-sections -s -o dlna-speaker

# bt-speaker has its own, so what it needs never changes dlna-speaker
( cd ffbt && ./configure --enable-cross-compile --cross-prefix="$TC" --target-os=linux --arch=arm --cpu=cortex-a9 \
    --enable-neon --extra-cflags="$CF" --disable-everything --disable-autodetect --disable-programs --disable-doc \
    --disable-avdevice --disable-avfilter --disable-avformat --disable-swscale --disable-postproc --disable-debug \
    --disable-network --enable-decoder=sbc >../ffbt.log 2>&1 && make -j"$(nproc)" >>../ffbt.log 2>&1 )
"${TC}gcc" $CF -std=gnu11 -Wall -Wextra -static -pthread -Iffbt "$HERE/bt-speaker.c" ffbt/libavcodec/libavcodec.a \
  ffbt/libswresample/libswresample.a ffbt/libavutil/libavutil.a -lm -Wl,--gc-sections -s -o bt-speaker

mkdir -p "$HERE/armv7"
cp bt-speaker "$HERE/armv7/bt-speaker"
cp dlna-speaker "$HERE/armv7/dlna-speaker"
cp ff/COPYING.LGPLv2.1 "$HERE/LICENSE.ffmpeg"
cp shairport-sync "$HERE/armv7/shairport-sync"
cp sps/LICENSES "$HERE/LICENSE.shairport-sync"
cp popt/COPYING "$HERE/LICENSE.popt"
cp mbed/LICENSE "$HERE/LICENSE.mbedtls"
ls -l "$HERE/armv7"; sha256sum "$HERE"/armv7/*
