# The machine's speaker (PAD-2714, PAD-2802)

What a card gets when Speaker is ticked on the Network tab, beside the mode runtime in `/usr/local/padmode`:

- `armv7/shairport-sync`: the AirPlay receiver, for iPhones, iPads and Macs.
- `armv7/dlna-speaker`: the DLNA receiver (a UPnP MediaRenderer), for Android phones. Its source is `dlna-speaker.c` here,
  with FFmpeg's libraries to fetch and decode the music.
- `speaker.sh`: runs both receivers while no game is on. The runtime (`tools/spike2_emu/modes/sdk/pad_mode_runtime.c`,
  "the machine as a speaker") starts it, reads the pipe and mixes the music into the game's own sound cards.
- `speaker.cfg`: the name the phone lists, written for each card by `plugins/stern/machine_speaker.py`.

Each receiver is one static program for Spike 2's CPU. It writes the music (44100 Hz, 16 bit, stereo) to a pipe and has no
sound card output, because the game holds both cards. The pipe has one writer at a time: whoever plays holds its `flock`, and
the other tells its phone the speaker is busy (RTSP 453, UPnP error 705).

`build-binaries.sh` builds both from pinned sources, Shairport Sync with `pad.patch` on top. After a rebuild, put their
SHA-256 in `HASHES` in `core/speaker.py`; a build refuses any other file.

`shairport-sync` is Shairport Sync 4.3.7 (MIT and BSD style licences), with mbed TLS 2.28.10 (Apache 2.0 or GPL 2), popt 1.19
(MIT) and musl (MIT). `dlna-speaker` is part of this app, with FFmpeg 7.1.6 (LGPL 2.1 or later; built with nothing that is
under the GPL) and musl. The licence texts are beside this file. To put another FFmpeg in `dlna-speaker`, as the LGPL
allows, change the lines of `build-binaries.sh` that fetch and configure it and run the script.
