# The machine's speaker (PAD-2714)

What a card gets when Speaker is ticked on the Network tab, beside the mode runtime in `/usr/local/padmode`:

- `armv7/shairport-sync`: the AirPlay receiver, one static program for Spike 2's CPU. It writes the music (44100 Hz,
  16 bit, stereo) to a pipe. It has no sound card output, because the game holds both cards.
- `speaker.sh`: runs the receiver while no game is on. The runtime (`tools/spike2_emu/modes/sdk/pad_mode_runtime.c`,
  "the machine as a speaker") starts it, reads the pipe and mixes the music into the game's own sound cards.
- `speaker.cfg`: the name the phone lists, written for each card by `plugins/stern/machine_speaker.py`.

`build-binaries.sh` builds the receiver from pinned sources with `pad.patch` on top. After a rebuild, put its SHA-256 in
`HASHES` in `core/speaker.py`; a build refuses any other file.

The receiver is Shairport Sync 4.3.7 (MIT and BSD style licences), with mbed TLS 2.28.10 (Apache 2.0 or GPL 2), popt 1.19
(MIT) and musl (MIT). Their licence texts are beside this file.
