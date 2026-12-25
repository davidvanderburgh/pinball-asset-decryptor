# The container the AP, BoF, CGC, DP and PB emulators run in on a Mac (PAD-2501)

`rigbox.sh <rig> <script> [args]` runs one script of `tools/<rig>_emu` in a
Linux container. Rigs: `ap`, `bof`, `cgc`, `cgcpf`, `dp`, `pb`, `pbio`. The
tabs call it on darwin (`webui/macbox.py`); on Windows they still use WSL.
Nothing in a rig's own scripts knows about it.

## How it is built

* **One image, `pad-rigs-emu`, that looks like WSLg**: an X server at `:0` and
  a PulseAudio socket at `/mnt/wslg/PulseServer`. `entrypoint.sh` starts them
  and idles; every script is a `docker exec` as root, `watch.sh` included,
  because it returns with the game still running.
* **One container per maker**, `pad-rig-<maker>`, with a volume
  `pad-rig-<maker>-var` at `/var/tmp` (unpacked games, the games' Python,
  settings). Stop, Cancel and a failed start remove the container, never the
  volume.
* **CPU type.** AP, BoF, DP and PB games are Intel programs, so their box is
  `linux/amd64`. CGC's are 32-bit ARM, run by `qemu-arm`, so its box is the
  Mac's own CPU type and nothing is translated twice. That one is tagged
  `-own`.
* **Mounted read only:** the app at `/pad/app` and each game file's folder at
  `/pad/files/<n>`. An app outside the home folder is first copied to
  `~/Library/Application Support/pinball_decryptor/rig_box`, because colima
  shares only home. A folder the engine does not share shows up empty; that is
  exit 21, with a plain message.
* **Try it folders** (`PADMODES_DIR`, `PADVM_DIR`, `BOF_PAD_OVERLAY`,
  `PAD_MODS`) are copied in, since they can sit in macOS's temp folder.
* `BOF_KEYS` is passed by name, so the passphrases are on no command line.

| Maker | Screen Sharing | Sound |
|---|---|---|
| AP | 5903 | 45980 |
| BoF | 5904 | 45981 |
| CGC | 5905 | 45982 |
| DP | 5906 | 45983 |
| PB | 5907 | 45984 |

All on loopback; the VNC password is `pinball`. The sound is raw 16-bit stereo,
played on the Mac with ffplay.

## Trying it without a Mac

It runs on any Linux with Docker:

```bash
PAD_AUDIO=0 PAD_VISIBLE=1 bash tools/rigbox/rigbox.sh ap watch.sh ~/games/lov.pkg
bash tools/rigbox/rigbox.sh ap status.sh
bash tools/rigbox/rigbox.sh ap --shell
bash tools/rigbox/rigbox.sh ap stop.sh
```

`PAD_RIGBOX_PLATFORM`, `_IMAGE`, `_NAME`, `_VNC_PORT`, `_AUDIO_PORT` and
`_STAGE` override what it picks. Do not edit `rigbox.sh` while a start is
running from it: bash reads a script as it goes.

## Proven, and not

On Linux with Docker, muted (2026-12-25): a game
started with its playfield window open on Legends of Valhalla, Winchester,
Monster Bash, Pulp Fiction, Alice, The Big Lebowski, Predator and Queen.

Only a Mac can show how fast Rosetta or colima runs the Intel games, Screen
Sharing on each port, and the sound through ffplay.
