# JJP rig: the virtual playfield is the Spike 2 page (PAD-1956)

## Why

David, playing Godfather on the JJP rig, asked for the playfield window to look
and work like the Spike 2 one. The JJP window was a separate Tk program
(`jjpsw.py`), with its own drawing and a shorter feature list. The Stern, AP and
Spooky rigs already share one web page (`tools/spike2_emu/pfpage`).

## What changed

- `tools/jjp_emu/jjppf.py` (new) is the controller behind that page for the JJP
  switch block (`/jjp_switches`). It reuses jjpsw's switch index, key map, LED
  reading and jjpball's feeder, and gives the page:
  - the playfield photo with switches, coils and lamps on it (shown as the
    photo, no "drawing/x-ray" choice: JJP has only the photo);
  - a cabinet column for topper, back panel, cabinet buttons, and the rails and
    cabinet sides as bars, so those lights no longer sit on the playfield;
  - the BALLS panel (trough count, reset), four menu buttons, the coin door,
    a row for each keyed or unplaced switch, pause (SIGSTOP of the game's
    process group), volume and mute, hover tips, and live coil flashes.
  - The game keys forwarder (`jjpkeys.py`) still runs, so keys typed in the game
    window keep working.
- `pfweb.py` gains a URL mode (`--url`): the window process can be the Windows
  pywebview that PAD ships, pointed at the server in WSL. It closes itself when
  that server stops answering.
- `jjpsw_launch.sh` starts `jjppf.py` with PAD's Windows Python when it is found;
  `JJP_PF_WINDOW=tk` (or no Windows Python) keeps the old Tk window. It and
  `stop.sh` find and stop both programs.
- `pf.js`: a view flagged `photo` draws as the photo with no look/insert boxes;
  the `'` key (second right-flipper key) is forwarded.

The window keeps the title "JJP switch matrix", so the Emulate tab's window
finding and the saved window position still apply.

## The offset

Separate commit (89dfb868d): lamps use the photo's own scale when no fitted
scale can fit it, which moved Godfather's lamps up onto their inserts.

## Proof

`tests/test_jjp_web_playfield.py`; a Godfather capture of the real window
(pywebview on Windows, server in WSL) in `work/artifacts/PAD-1956`.
