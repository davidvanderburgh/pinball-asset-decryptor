# The container the AP, BoF, CGC, DP, PB, Pedretti, Pinball 2000 and Spike 1 emulators run in on a Mac (PAD-2501, PAD-2592)

`rigbox.sh <rig> <script> [args]` runs one script of `tools/<rig>_emu` in a
Linux container. Rigs: `ap`, `bof`, `cgc`, `cgcpf`, `dp`, `p2k`,
`pb`, `pbio`, `pedretti`, `spike1`. The tabs call it on darwin (`webui/macbox.py`); on Windows they still use WSL.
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
* **CPU type.** AP, BoF, DP and PB games and the Pinball 2000 emulator are
  Intel programs, so their box is `linux/amd64`. CGC's, Pedretti's and Spike 1's
  games are ARM, run by qemu, so their box is the Mac's own CPU type and nothing
  is translated twice. That one is tagged `-own`.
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
| Pedretti | 5908 | 45985 |
| Pinball 2000 | 5909 | 45986 |
| Spike 1 | 5910 (nothing on it) | 45987 |

All on loopback; the VNC password is `pinball`. The sound is raw 16-bit stereo,
played on the Mac with ffplay.

## Spike 1

* **Its emulator is in the image** (`/opt/spike1`: the patched qemu and the
  device program), built by the first stage of the Dockerfile from
  `tools/spike1_emu`. Those files count in the image's tag (`BOX_SRC`, and
  `EXTRA` in `scripts/toolbox_image.py`).
* **The engine's ARM handler is never changed.** It is one table for every
  container, and the Spike 2 and CGC boxes use it. The game starts through the
  patched qemu by name, and `patch_qemu_exec.py` makes whatever it starts do the
  same (`S1_QEMU_SELF`).
* **The boards are CUSE devices.** `cuse.sh` makes them reachable in the box;
  a kernel without the module loaded gets a `modprobe`. None at all is exit 22.
* **The app reads the display through `s1io.py`**, one process kept running over
  `docker exec`. A new `docker exec` per frame would be too slow.
* No save states: the box has no way to freeze this game.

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
