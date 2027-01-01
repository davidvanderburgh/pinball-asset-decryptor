# The machine's speaker (PAD-2714, PAD-2802)

What a card gets when Speaker is ticked on the Network tab, beside the mode runtime in `/usr/local/padmode`:

- `armv7/shairport-sync`: the AirPlay receiver, for iPhones, iPads and Macs.
- `armv7/dlna-speaker`: the DLNA receiver (a UPnP MediaRenderer), for Android phones. Its source is `dlna-speaker.c` here,
  with FFmpeg's libraries to fetch and decode the music.
- `armv7/bt-speaker` (only with "Also play over Bluetooth"): the Bluetooth receiver (an A2DP sink, SBC). Its source is
  `bt-speaker.c` here: it registers with the card's own BlueZ 4.101 over D-Bus, accepts any phone's pairing while no game is
  on, and decodes with FFmpeg's SBC decoder. `btusb.ko` and the Realtek firmware come from `../bluetooth_rtl`.
- `speaker.sh`: runs the receivers while no game is on. The runtime (`tools/spike2_emu/modes/sdk/pad_mode_runtime.c`,
  "the machine as a speaker") starts it, reads the pipe and mixes the music into the game's own sound cards.
- `speaker.cfg`: the name the phone lists, written for each card by `plugins/stern/machine_speaker.py`.

Each receiver is one static program for Spike 2's CPU. It writes the music (44100 Hz, 16 bit, stereo) to a pipe and has no
sound card output, because the game holds both cards. The pipe has one writer at a time: whoever plays holds its `flock`, and
the other tells its phone the speaker is busy (RTSP 453, UPnP error 705).

For Bluetooth `speaker.sh` starts the card's own `bluetoothd` while no game is on and stops it in a game. Nothing in `/etc`
is changed: its settings are copies in `/run/pad-bluetooth`, mounted over the originals. Paired phones are kept in
`/dump/padbt/keys`. On a card with the Bluetooth headphones plugin, the plugin's own `bluetoothd` is used and left running
(`speaker.sh early`, called by `../bluetooth_rtl/S30padbt`, puts the settings in place before the plugin starts it).

The music screen is drawn by the runtime (`tools/spike2_emu/modes/sdk/music_screen.h`) from the sound being played.

`build-binaries.sh` builds them from pinned sources, Shairport Sync with `pad.patch` on top. After a rebuild, put their
SHA-256 in `HASHES` in `core/speaker.py`; a build refuses any other file.

`shairport-sync` is Shairport Sync 4.3.7 (MIT and BSD style licences), with mbed TLS 2.28.10 (Apache 2.0 or GPL 2), popt 1.19
(MIT) and musl (MIT). `dlna-speaker` and `bt-speaker` are part of this app, with FFmpeg 7.1.6 (LGPL 2.1 or later; built with nothing that is
under the GPL) and musl. The licence texts are beside this file. To put another FFmpeg in them, as the LGPL
allows, change the lines of `build-binaries.sh` that fetch and configure it and run the script.
