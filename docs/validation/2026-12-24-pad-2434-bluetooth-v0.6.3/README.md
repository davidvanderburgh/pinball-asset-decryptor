# PAD-2434: Bluetooth headphones plugin v0.6.3

mattlqx's spike-pinball-bluetooth v0.6.3 (2026-12-24) is now the tested release
(`core/bluetooth_card.py`). PAD offers it on the Plugins tab as "tested with this app".

## What changed upstream

One commit: support for five Stern builds of December 22.

- Spike 2: Foo Fighters 1.06.0 (Pro, Premium / LE) and King Kong 1.03.0 (Pro, Premium / LE).
- Spike 3: The Walking Dead Remastered 0.96.0 LE.

Against v0.6.2 the archives change only `menu.so`, `menu-elf.txt` and the inner
`SHA256SUMS`, in both armv7 and arm64. No file is added or removed and the `spikebt`
helper is the same, so where the files land on the card does not change.

| archive | sha256 |
|---|---|
| spike-pinball-bluetooth-armv7.tar.gz | 0cd63c474eb6fabfc52851574ff62863112d77daf47451ad63b0241fd7012f86 |
| spike-pinball-bluetooth-arm64.tar.gz | b1a9e10554f26dd5d520b57a2733004217a02873ea8b971d686230052ca6bff7 |

## In-game proof, Spike 2 (emulator, hidden and muted)

`btjob.sh` under `tools/spike2_emu/rigbatch.sh`, runs in `runs.list`. The helper runs on
its author's simulated headphones: no real Bluetooth radio was used.

| run | build | result |
|---|---|---|
| foo_fighters_le-v063 | Foo Fighters LE 1.06.0 | ARMED. Full walk: Bluetooth row, search, Aurora paired, settings, disconnect, back to attract |
| foo_fighters_pro-v063 | Foo Fighters Pro 1.06.0 | ARMED. Search, Aurora paired |
| king_kong_le-v063 | King Kong LE 1.03.0 | ARMED. Search, Aurora paired |
| king_kong_pro-v063 | King Kong Pro 1.03.0 | ARMED. Search, Aurora paired |
| godzilla_le-v063 | Godzilla LE 1.17.0 | ARMED (a build v0.6.2 already knew). Search, Aurora paired |
| foo_fighters_le-v062 | Foo Fighters LE 1.06.0, plugin v0.6.2 | control: "no compatible interfaces discovered; stock game unchanged" |

`rig/results.tsv` keeps the runs that did not count too: two "cannot be opened" (the card
copy had been cleared off the disk), the control before its decline was
marked as expected, and a first King Kong LE run that armed but whose walk opened
Quick Adjustments instead of the Bluetooth page. Each was run again.

## In-game proof, Spike 3

`s3bt.sh` boots The Walking Dead Remastered LE 0.96.0 with the arm64 archive;
`s3drive.sh` presses the service buttons and takes the pictures.

- v0.6.3: ARMED, "walking_dead_remastered_le-0.96: menu hooks armed". Bluetooth row, search, headphones listed.
- v0.6.2: "no compatible interfaces discovered; stock game unchanged".

One earlier v0.6.3 run said "menu IPC unavailable; stock game unchanged". The script
started the helper after the game, so the game could look for it too early. On a machine
the plugin's launcher starts the helper first. The script now holds the game until the
helper is up, and the next run armed.

## Card writing proof (stand-in machine): 28 of 28

`run.sh` (root, WSL) boots a stand-in Spike 2 machine, puts v0.6.3 on its card the way the
app does, checks it, takes it off and checks the card is as it was. Verdicts: `rig/standin.txt`.

The first run failed one check and found a bug in the app. Putting the plugin on or taking it off
rewrote `game_monitor` without the lines that load the crash recorder, so the recorder stayed
on the card but never ran. This happened on the card-image path and on the machine path.
Both now keep those lines when the card carries the recorder. Tests:
`test_off_keeps_the_flight_recorder_the_card_carries` and
`test_off_the_machine_keeps_the_flight_recorder` (both fail without the fix).

## Rerun

    wsl -d Ubuntu -u root -e bash -c 'export PAD_HIDDEN=1; R=<worktree>; V=$R/docs/validation/2026-12-24-pad-2434-bluetooth-v0.6.3; bash $R/tools/spike2_emu/rigbatch.sh -n 4 --who PAD-2434 --out /mnt/c/tmp/PAD-2434/rig $V/runs.list -- bash $V/btjob.sh'
    wsl -d Ubuntu -u root -e bash -c 'cd <this folder> && bash run.sh'
    wsl -d Ubuntu -u root -e bash -c 'DRIVE=<this folder>/s3drive.sh bash <this folder>/s3bt.sh <spike 3 card.raw> <out folder> <slot>'

The plugin stores (`/mnt/c/tmp/PAD-2434/store` for v0.6.3, `store62` for v0.6.2) are made by
installing the plugin from the Plugins tab with `PAD_PLUGIN_DIR` pointing there.
