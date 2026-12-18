# PAD-2205: Bluetooth headphones plugin v0.6.2

mattlqx's spike-pinball-bluetooth v0.6.2 (2026-12-18) is now the tested release
(`core/bluetooth_card.py`). PAD offers it on the Plugins tab as "tested with this app".

## What changed upstream

v0.6.0, v0.6.1 and v0.6.2 came out in two days. v0.6.2 adds Godzilla 1.17.0
(Pro / Premium / LE) and King Kong 1.01.0 Pro, plus Spike 3 titles.
Against v0.5.0 the archives change only `menu.so`, `spikebt`, `menu-elf.txt` and
the inner `SHA256SUMS`, in both armv7 and arm64. Where the files land on the card
is the same, so PAD's card writing needs no change.

| archive | sha256 |
|---|---|
| spike-pinball-bluetooth-armv7.tar.gz | 255b858c66beb0892ac818033975a6356112d36e998039e1a31962e60ee8f37a |
| spike-pinball-bluetooth-arm64.tar.gz | c2501a0293b5cf52191b47baa4839011074f0eb5d723a0113ea6235aac5ea468 |

Only v0.6.2 is pinned. v0.6.0 and v0.6.1 were overtaken within a day.

## In-game proof on the rig (Spike 2 emulator, hidden and muted)

`bt62job.sh` under `tools/spike2_emu/rigbatch.sh`, runs in `runs.list`. The card is
the library build with the plugin put on as PAD puts it. The job reads the verdict
his menu writes to the game log, and walks the operator menu.

| run | build | result |
|---|---|---|
| godzilla_le-v062 | Godzilla LE 1.17.0 | ARMED: "godzilla_le-1.17: menu hooks armed". Full walk: Bluetooth row, search, Aurora paired ("Headphones connected: 1"), settings rows, disconnect, then a normal game start |
| godzilla_le-v050 | Godzilla LE 1.17.0, plugin v0.5.0 | control: "no compatible interfaces discovered; stock game unchanged" (v0.5.0 does not know 1.17, and leaves the game alone) |
| godzilla_pro-v062 | Godzilla Pro 1.17.0 | ARMED: "godzilla_pro-1.17: menu hooks armed". Bluetooth row and the headphone scan |
| king_kong_pro-v062 | King Kong Pro 1.01.0 | ARMED: "king_kong_pro-1.01: menu hooks armed". Bluetooth row and the headphone scan |

Shots and the plugin's own log lines are in `rig/<run>/`.

## Card writing proof (stand-in machine)

`run.sh` (root, WSL) boots a stand-in Spike 2 machine, puts v0.6.2 on its card the
way the Send button does, checks it, takes it off again, and checks the card is back
to stock.

On 2026-12-18 it could not finish. Its first 4 checks passed, and the app put all 33
v0.6.2 files on the machine. Then the machine's `sync` hung: the stand-in shares the
WSL kernel, and WSL's `sync` was wedged for every process that day (a dozen `sync`
calls stuck for two hours, with almost nothing to write). That needs a WSL restart, not
a code change. The card-writing code and where the files go are the same as for v0.5.0,
which this proof passed in full under PAD-1691. Rerun it after a WSL restart.

## Seeing new releases

`scripts/plugin_watch.py` compares each card plugin's newest release with the one
PAD has tested. `.github/workflows/plugin-watch.yml` runs it every day: a newer
release opens a GitHub issue labelled `plugin-release` (or comments on the open
one), which PAD Triage turns into a ticket. Each release is told once. The issue
links the release but never copies its notes.

Run it by hand: `python scripts/plugin_watch.py` (exit 1 when a release is untested).

## Rerun

    wsl -d Ubuntu -u root -e bash -c 'export PAD_HIDDEN=1; R=<worktree>; bash $R/tools/spike2_emu/rigbatch.sh -n 4 --who PAD-2205 --out /mnt/c/tmp/PAD-2205/rig $R/docs/validation/2026-12-18-pad-2205-bluetooth-v0.6.2/runs.list -- bash $R/docs/validation/2026-12-18-pad-2205-bluetooth-v0.6.2/bt62job.sh'
    wsl -d Ubuntu -u root -e bash -c 'cd <this folder> && bash run.sh'

The plugin stores (`/mnt/c/tmp/PAD-2205/store` for v0.6.2, `store50` for v0.5.0) are
made by installing the plugin from the Plugins tab with `PAD_PLUGIN_DIR` pointing there.
