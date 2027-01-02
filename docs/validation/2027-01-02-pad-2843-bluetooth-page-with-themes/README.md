# PAD-2843: the Bluetooth page with themes or picture settings on the card

Godzilla Pro 1.17.0 in the emulator, headphones plugin v0.6.3 (simulated headphones), service menu, Select on Bluetooth.
"Old" is the runtime of v2.313.1, "new" this ticket's. `btjob.sh` with `runs.list`, through `rigbatch.sh`.

| On the card | Old | New |
| --- | --- | --- |
| themes | row highlighted, nothing opens | page opens, search lists headphones |
| picture settings, at normal | nothing opens | page opens |
| picture settings, brightness changed | nothing opens | page opens |
| speaker only | page opens | page opens |
| themes + picture settings + speaker | not run | page opens |

The speaker-only case with the old runtime strayed into other menus in its first two runs (one press counted several
times); two repeats side by side with the new runtime opened the page. That was put down to the rig and not traced.

Cause: themes and picture settings re-point the game's eglSwapBuffers and called libEGL's by name, so the plugin's own
eglSwapBuffers, where it draws the page, was never called. The log now says where a frame goes on to:
`image sets: each frame goes on to /usr/local/spikebt/menu.so`.

Not run on a rig: the boot menu's hold ring (padmenu.so), which the old lookup left out the same way. The lookup itself
is tested with a preload on each side in `tests/test_pad2843_bluetooth_page_with_themes.py`.
