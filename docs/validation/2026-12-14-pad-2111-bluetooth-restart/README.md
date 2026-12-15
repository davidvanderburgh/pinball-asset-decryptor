# PAD-2111: Bluetooth switched off by every game restart (Spike 2)

The author's launcher (`run-live.sh`, identical in v0.4.4 and v0.6.1) marks the plugin switched off
(`/dump/spikebt/disabled`) after any game exit but 0. This app restarts the game with kill -9 (exit 137), so every
Send or Restart game switched Bluetooth off. The game_monitor block now takes the mark away after 137 and 143 (a kill
or TERM from outside); a crash (139) still leaves it off.

`run.sh` (as root in WSL Ubuntu) runs Godzilla Pro 1.16.0's own system partition read-only under an overlay with its
own busybox under qemu-arm, the real v0.4.4 launcher, stand-ins for the game, the helper and radio-start.sh, and the
app's real `RESTART_SCRIPT`. `prep.py` writes the old and the new game_monitor from the app's code. `ONLY=old|new`
runs one. Result: `proof.txt`.
