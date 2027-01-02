# JJP (Jersey Jack Pinball) PC emulator rig

Runs a Jersey Jack game on this PC, the way `tools/spike2_emu` runs a Stern
Spike 2 game. Development title: **Willy Wonka v03.03**.

Status as of **2026-08-19**: the game **boots, runs and draws**. It reaches
**attract mode** — verified by capturing its own window and reading the frame
(Wonkavator Multiball, 3D model over an animated sky, 98% of the frame lit).
See *What is proven* and *What is open* below; do not trust anything here that
is not in one of those two lists.

## Why this is a different (and smaller) job than Spike 2

A JJP game is a **native x86-64 Linux ELF** on Ubuntu 21.10, linking Allegro
5.2.8, libavcodec 58 and OpenCV. Three of the Spike 2 rig's largest subsystems
simply do not exist here:

| Spike 2 needs | JJP |
|---|---|
| `qemu-user` + armhf cross-toolchain | **Not needed** — native x86-64 |
| GL bridge (`glbridge.c`, `eglshim.c`, `padglhost.c`) | **Not needed** — Allegro draws through GLX, WSLg serves it |
| Video bridge (`gstvid.c`, `padvidhost.py`, the demand ring) | **Not needed** — the game links libavcodec and decodes its own WebM |

What replaces them is one thing Spike 2 has no analogue for: **the dongle**.

## The dongle is not a check — it is the decryption key

The retail game binary is wrapped by **Sentinel LDK Envelope**. 7,086 of its
8,566 sized functions are **ciphertext at rest**; each is fronted by a 5-byte
`call 0x21b0a60` into a shared decrypt-and-tail-jump trampoline. String
literals are encrypted too. The purple USB key (Sentinel HL, `0529:0001`)
supplies the AES key that decrypts the code.

Consequences, all verified rather than assumed:

* There is **no branch to patch** and **no boolean to flip**.
* An `LD_PRELOAD` stub **cannot** work: `hasp_login` and friends are
  statically-linked *internal* symbols reached by direct rel32 calls with zero
  relocations, so the loader never resolves them through a preloadable object.
* A fake `/dev` node yields `HASP_HASP_NOT_FOUND`.
* `ptrace` trips a second gate: `Debugger detected (E2011)` then a deliberate
  self-`SIGSEGV`. Do not attach a debugger to a live game.
* The key is **per title**. A key for another JJP game will `H0007` on Wonka.

Without the key the game prints exactly one line and exits 1:

```
Sentinel LDK Protection System: Sentinel key not found (H0007)
```

which is the image's own `rungame.sh` "dongle missing" case. A GUI must render
that as a first-class state, not as a crash — it is what the real machine shows.

### The non-obvious half: WSL has no udev

Starting `aksusbd` and `hasplmd` is **not enough**. On a real machine
`/etc/udev/rules.d/80-hasp.rules` does two things when the key appears:

```
SYMLINK+="aks/hasp/%k"                                   ->  /dev/aks/hasp/<kernel>
RUN+="/usr/sbin/aksusbd_x86_64 -c $root/aks/hasp/$kernel"
```

WSL runs no udev, so both must be done by hand or `hasplmd` never learns the
key exists and the game still `H0007`s. `dongle.sh` does exactly this, and it
is the single difference between a failed and a successful boot.

## Usage

Everything runs as root inside WSL. From Windows:

```powershell
usbipd attach --wsl --hardware-id 0529:0001
```

`usbipd` needs a WSL session **already running** or it fails with "There is no
WSL 2 distribution running". Then:

(A key that lives in **another PC** is attached over the network instead; see
"The key on another PC" below. The panel does it at Start.)

```
wsl -u root -- bash tools/jjp_emu/jail.sh       # overlay + bind mounts
wsl -u root -- bash tools/jjp_emu/dongle.sh     # register key, start daemons
wsl -u root -- bash tools/jjp_emu/audio.sh      # ALSA -> PulseAudio -> Windows
wsl -u root -- bash tools/jjp_emu/display.sh    # resizable window at 1360x768
wsl -u root -- env JJP_DISPLAY=:1 bash tools/jjp_emu/run_game.sh --detach
wsl -u root -- env JJP_DISPLAY=:1 bash tools/jjp_emu/grab.sh out.png

# switches, LEDs and coils
wsl -u root -- bash tools/jjp_emu/build.sh          # shim + CUSE daemon
wsl -u root -- bash tools/jjp_emu/jjpcuse.sh start  # REAL /dev/jjp* devices
wsl -u root -- env JJP_DISPLAY=:1 bash tools/jjp_emu/run_game.sh --detach
# The playfield photo is decrypted out of the MOUNTED title, never checked in -
# a hard-coded Wonka image drew a Wonka playfield for every game.
wsl -u root -- python3 tools/jjp_emu/pfimage.py --root /var/tmp/jjp_*/root                                       --out /var/tmp/pf.png
wsl -u root -- python3 tools/jjp_emu/swdump.py --out /var/tmp/devices.json                                       --pf /var/tmp/pf.png
wsl -e python3 tools/jjp_emu/jjpsw.py --devices /var/tmp/devices.json                                       --pf /var/tmp/pf.png
# ...but normally you never type any of that: watch.sh opens the matrix itself,
# and jjpsw_launch.sh does the dump + photo for you.
#
# jjpsw.py shows the playfield photo carrying EVERY placed device - switches
# (blue circles, click to pulse, right-click to latch), lamps (brightness drawn
# as opacity) and coils (amber diamonds that flash when the game fires them) -
# beside a LABELLED table of the switches the title actually uses, grouped
# Cabinet / Playfield / Mechanism.  Hovering any marker raises a tooltip AT THE
# POINTER.  The whole 64-byte IN frame is driven, so the direct/cabinet switches
# below the matrix (start, flippers, coins) work too; 1=Start, 5=Coin,
# arrows/A/'=flippers, Space=Plunge, D=Drain (Shift=latch, keys need this window
# focused).  Each key is shown in its own switch's row and on the ball buttons.
# The photo scales with the window (keeps aspect; needs python3-pil.imagetk) and
# the window's size and position are remembered between runs
# (~/.jjp_matrix.json).
wsl -e     bash tools/jjp_emu/status.sh         # key=value, for the GUI
wsl -u root -- bash tools/jjp_emu/killgame.sh   # stop, and PROVE it stopped
wsl -u root -- bash tools/jjp_emu/unjail.sh     # tear the jail down
```

`padpath.sh` owns every path. Nothing else may hard-code one.

What the game sends each board (coils, flippers, motors, steppers, LilyPads),
how to read a coil's pulse or hold out of the block, and how to record a
session and replay it: [DEVICES.md](DEVICES.md).

## The key on another PC (USB/IP, PAD-529)

The key can stay plugged into one always-on PC (the *key server*) that shares
it over the LAN: usbipd-win there (`usbipd bind --busid <N>`; it persists
across reboots but not a move to another USB port) or Linux `usbipd` with the
key bound (`usbip bind -b <N>`). Either listens on TCP 3240, and USB/IP hands
the device to **whoever reaches that port**, so open it to trusted LAN
clients or a VPN only.

On the PC that runs the game, Emulate > Security key > *On another PC* takes
the server and the key's **bus ID** (all JJP keys are `0529:0001`, so with
several on a hub the bus ID is the only thing that picks one). Start runs
`usbip attach -r <server> -b <bus id>` inside WSL with the static client
usbipd-win ships in `C:\Program Files\usbipd-win\WSL\usbip` (usbipd-win
itself is a server only and cannot pull a remote device); the key lands on
WSL's vhci-hcd and everything after it - `dongle.sh`, the daemons, the game -
is unchanged. Stop hands it back. The Extract tab's dongle decrypt uses the
same setting. The logic is
[`remote_key.py`](../../pinball_decryptor/plugins/jjp/remote_key.py): every
user (extract, emulator) holds a lease under `/mnt/wsl/pad-remotekey`, and
the port is detached only when the last lease goes, so an extract retry or
cleanup never pulls the key out from under a running game; a key that was
already attached when we came is never detached by us.

`usbip_standin.py` here is a stand-in key server for proving that path with
no key: it speaks USB/IP and exports fake `0529:0001` devices (no licence on
them) that enumerate in WSL's sysfs exactly like the real one.

```
wsl -d Ubuntu -- python3 tools/jjp_emu/usbip_standin.py --port 3241 --bus 1-4 --bus 1-5
# then Security key: server 127.0.0.1:3241, bus ID 1-4
```

Untested with a real key over a real LAN: the licence daemon's session over
USB/IP latency is the one part only a real key can prove. Prefer a wired link.

## The key in the JJP machine itself (key sharing stick, PAD-1416)

A JJP machine can be the key server: its Ubuntu kernel ships `usbip-host.ko`
(GnR: 5.13.0-40-generic) and it has Python 3, so `padkeyshare.py` here - a
small stdlib USB/IP server - offers the key in the machine on TCP 3240, to
private / link-local / loopback addresses only. It is put on with a **key
sharing stick** (Emulate > Security key > *Key sharing stick for a JJP
machine…*, [`keyshare.py`](../../pinball_decryptor/plugins/jjp/keyshare.py)),
run through the game's own hot fix like a mode stick: it copies the server to
`/jjpe/gen1/padkeyshare/`, writes `scripts/padkeyshare.sh` and adds one hook
line after `runonce.sh` in `rungame.sh`, which starts the server once per boot
as its own systemd unit (`systemd-run --unit=padkeyshare`), so the game
restarting never stops it. The stick checks for python3 and usbip-host first
and changes nothing without them. The other button writes the stick that
takes it out.

The Key Server tab's machine setup stick does the same with remote access
(PAD-2787, [`keysetup.py`](../../pinball_decryptor/plugins/jjp/keysetup.py)):
*Where does the key stay? In the machine*. A machine either lends its key or
borrows one from a PC, never both, so setting one up takes the other off once
the new one is in.

ONE AT A TIME. The key is a Sentinel HL Pro: its licence manager refuses other
computers (the ACC lists every feature as `"acc":"Loc"`), so the machine and a
PC can never share it at once. A PC's attach takes it from the machine; the
game then exits for a missing key and `rungame.sh` shows "SECURITY KEY MISSING
... Game will rescan" and retries, exactly as if it had been pulled out. When
the PC lets go (`usbip_status` back to 1) the server gives it back - unbind,
`rebind`, then delete the bus id entry, in that order: deleting first leaves a
"removed" entry and the next lend's bind fails with ENODEV - and the game
starts again. In the panel the Bus ID stays empty: `remote_key` then takes the
one `0529:0001` the server lists.

Proven 2026-11-18 on the real GnR v3.03 system booted in QEMU/KVM (its own
kernel, with the stick applied by its `runme.sh`, the real key passed in by
`usb-host,hostbus=,hostaddr=`), attached from WSL by `remote_key`'s own
commands with a blank bus ID: offered, attached, released and attached again;
a second import while lent got "Device busy"; WSL's Sentinel licence manager,
run where the key's original device node was hidden, saw the key only while
it was lent. Never prove it by re-exporting a WSL-attached key in the same
WSL kernel: that deadlocks the kernel.

## The image is never written to

`jail.sh` builds an **overlayfs**: the restored ext4 is the read-only lower, a
tmpfs is the upper. The game writes a great deal on first boot — it renames the
host, renders all 123 operator-manual pages to PNG, renders the T&C and
beta-agreement pages — and all of it lands in RAM and evaporates. The image can
be re-run from a known state forever, and a bad run cannot corrupt it.

The upper is also free instrumentation: `find $JJP_OVL/up -newer <stamp>` is an
exact list of everything a run touched.

## The open project over the original game (PAD-2785)

Start on the Emulate tab plays the app's open project with no Write.  The changed
files are made the way a Write makes them, then kept as one more read-only folder
between the restored game and the jail's scratch layer:

    <kept game>/edits<slot>/tree         the changed files, where the game has them
    <kept game>/edits<slot>/index.json   what each was made from

1. `project.sh <ISO> <out.json>` restores the game if it has to, and says what the
   layer holds.  The app then makes only the files that are missing or changed.
2. `PAD_PROJECT=<folder> watch.sh <ISO>` checks that folder's list against the
   layer, lays over what differs (`layer.py`), and hands `jail.sh` the layer as
   `JJP_LAYER`.  Exit 16: it could not.

The kept game and the ISO are never written.  Settings and scores stay from one
start to the next.  A start with no `PAD_PROJECT` has no layer.

## Traps already paid for

* **`pgrep -f /jjpe/gen1/Wonka/game` matches nothing.** The game runs as
  `./game`, so argv[0] is *relative*. That pattern reports a confident 0 over a
  fully live game — it leaked twelve processes and ~4.8 GB before it was
  caught. Match the process **name** with `pgrep -x`, never a full path.
* **`pgrep -c` prints `0` *and* exits 1.** The obvious
  `$(pgrep -c ... || echo 0)` therefore emits *two* lines and corrupts
  key=value parsing. Capture first, then default.
* **Run `alive.sh` from inside WSL.** Git Bash's `pgrep` sees only Windows
  processes, so every pattern misses. Both scripts refuse (exit 2) rather than
  reassure.
* **Git Bash mangles `/mnt/...` paths** passed to `wsl.exe`. Invoke the rig from
  PowerShell, and put real logic in script *files* — `wsl.exe` re-parses its
  command line and eats `$var` and `$(subst)`.
* **CRLF breaks the shebang.** `.gitattributes` pins `*.sh` to LF.
* **Exit 68 is normal on a first run.** The golden disk ships a Guns N' Roses
  hostname; the game renames itself `WONKA-<n>` and asks for a reboot. Run it
  again — the overlay kept the new name.
* **PulseAudio refuses root** with "Access denied": the WSLg socket belongs to
  the desktop user. `jail.sh` copies their cookie into the jail.

## What is proven (2026-08-19)

* The Wonka image restores, loop-mounts read-only, and the jail builds.
* With the key attached and registered, the game **gets past the envelope** —
  `H0007` is gone.
* The game runs **stably**: 3 processes, ~1.17 GB RSS, uptime unbounded
  (killed by us, never crashed).
* It does real work: sets its hostname, renders 123 manual pages, writes
  `net.log` and `audio.log`.
* X **is** reachable from inside the jail: `xdpyinfo` reports WSLg's
  `XWAYLAND0` at 3840x2160.
* `jail.sh` → `dongle.sh` → `run_game.sh --detach` → `status.sh` →
  `killgame.sh` is a verified clean cycle.
* **Audio works**: `audio.sh` routes ALSA at PulseAudio and the game appears
  as a live sink-input (`float32le 2ch 44100Hz`) on WSLg's RDP sink.
  NB a sine test is a known false-negative for the WSLg->Windows hop; judge
  music by ear, not by a tone.
* **A resizable window at native resolution**: `display.sh` runs a nested
  Xephyr at 1360x768, the game fullscreens into it, and CPU falls from ~420%
  to ~170%.
* **Switches, LEDs and coils are live.** With CUSE devices present the game
  opens them immediately and drives them at ~1 kHz: 382,506 frames in and
  382,512 out in one 40 s run, 6.15 M LED writes. Injecting the six trough
  switches flips the game's own `Switch` objects (offset 62 goes 0 -> 1, 64
  takes a timestamp), so the whole loop - UI, shared memory, character device,
  game - is verified end to end.
* The game **opens its window and renders**: `MAIN (100%) - Willy Wonka & the
  Chocolate Factory`, 32 threads including six busy `llvmpipe` software-raster
  threads, ~420% CPU, and a captured frame showing live attract mode.
  `grab.sh` reproduces the capture.

## The game window remembers its monitor

The game runs inside a nested Xephyr server and **Xephyr's own window is an
ordinary window on the Windows desktop** — but nothing persisted where it was,
so every launch put the game wherever the compositor chose. On a multi-monitor
desktop that is usually the wrong screen.

**Xephyr cannot position itself.** Its `-screen WxH+X+Y` and `-origin X,Y` place
a screen inside the *virtual X screen* (Xinerama), not the host window.

### It has to be moved through X, and that took two wrong turns to learn

The first version used Win32 `SetWindowPos` on the WSLg window. It cannot work,
and the measurements say why:

| | before | after a Win32 move | back |
|---|---|---|---|
| what **Windows** reports | 508,4 | 628,94 | 508,4 |
| what **X** reports | +800+65 | +800+65 | +800+65 |

Windows moved the window; **Weston never heard about it**. The two then disagree
about where the surface is, which is what left a window that could no longer be
dragged by its title bar. An earlier attempt that also restored the **size**
was worse: it killed the nested X server outright —

```
X connection to :1 broken (explicit kill or server shutdown)
XIO: fatal IO error 2 on X server ":1"
```

— and took the game with it. Before dying it went black, because the host window
ended up 957x768 while its X screen was still 1360x768 and WSLg painted the
mismatch black, while the X content underneath was perfectly healthy (98.8%
non-black in a `grab.sh` capture).

An **X** move propagates both ways — `xdotool windowmove` took X from +800+65 to
+306+147 and Windows followed, 508,4 → 179,59 — so the compositor stays in step
and the window keeps behaving like a window. `winpos.sh` is therefore entirely
in X coordinates and never consults the Windows side.

**This needs `xdotool`** (`apt-get install -y xdotool`), the rig's one addition
beyond `xserver-xephyr`. Without it both halves no-op with a message rather than
failing a launch.

`windowmove` takes a *frame* coordinate while `getwindowgeometry` reports the
window's, so asking for the remembered number lands close but not on it. Rather
than hard-code a decoration size every WM would disagree about, restore moves,
measures, and corrects by the error — it converges in one step and needs to know
nothing. Verified end to end: parked at 104,126, stopped, relaunched, came back
at 104,126.

`winpos.sh save` runs **before** anything kills Xephyr (there is no window left
to ask afterwards — `stop.sh` step 0, and `display.sh --stop` before its
`pkill`); `restore` runs once the display is up. Both are `|| true`: a window
position is a convenience and must never hold up a launch or a teardown. A
window that is not on screen is refused rather than remembered, so it cannot
overwrite a good position with an invisible one. State lives in
`/var/tmp/jjp_window.json`, and only a position — never a size.

## Two coordinate spaces, and the calibration between them

**Switches are in playfield-image PIXELS. Lamps are in INCHES.** Mixing them
silently piles every lamp into the top-left corner, and nothing in the game
states the relationship. `swdump.py` solves it from devices that share an
*exact* name suffix (`switch_jet_left` / `lp_jet_left`), which is the only
evidence that two devices sit at the same physical spot:

    x: px = 17.057 * in + 16.58
    y: px = 17.057 * in - 20.94

Matching on keyword *overlap* was tried first and is a trap - it paired
`switch_spinner` with `lp_factory_tour_1` and produced a 51 px mean error. The
fit is RANSAC'd and reports its own inliers, outliers and residuals on every
dump, so a bad calibration announces itself instead of quietly skewing the
markers.

### The two scales must be EQUAL, and getting that wrong cost us

An earlier version of this file recorded `y = 18.880 * in - 40.37` and
concluded that "the photograph is not a uniform scaling of the playfield body".
That was **wrong**, and believing it hid a real bug for months: every LED
drifted progressively downward, by 27 px at mid-playfield and **55 px** at the
SHOOT AGAIN insert between the flipper tips.

A photograph has **square pixels**, so one scale has to serve both axes. The
per-axis fit produced 17.06 across and 18.88 down because a lamp and a switch
that share a name are not always the same spot: `lp_inlane_left_1` is the arrow
*insert* and `switch_inlane_left_1` is the *rollover*, which sits ~2.3 in
**down-lane** of it. That offset runs along the lane, so it lands almost
entirely in Y and cancels in X - and because the usable pairs bunch into two
clusters (jets high, lanes low) it does not average out, it *tilts* the fit.
The jets, by contrast, really are co-located: lamp and switch agree to ~1 px.

Which scale is honest is decided by the game's own numbers, not by preference.
`hook_playfield_width/height` say the playfield is 20.25 x 46.0 inches, so a
scale implies a playfield of a given pixel size, and one that does not **fit**
the photograph is impossible:

| scale | implied playfield | fits a 385x768 photo? |
|-------|-------------------|-----------------------|
| 17.06 | 345 x 785 px      | yes                   |
| 18.88 | 382 x **868** px  | no - taller than the picture of it |

`_square_pixels()` therefore forces one scale onto both axes, keeps the one
whose playfield fits, and pins the corrected axis at the topmost anchor (the
jets - the pairs that genuinely are co-located). It records `square_pixels`
plus the `raw_scale`/`raw_offset` it replaced in the dump, so a bad correction
announces itself. `swdump.py --pf` takes the photo **for its size only**;
without it the correction still runs, just without that check.

Verified against six inserts measured by eye off Wonka's photo (SUPER SPINNER,
SUPERX 2X/3X/4X/5X, SHOOT AGAIN): **mean error 38.5 px before, 3.4 px after**.

Do not reach for an affine or homography fit here. Both were measured: an
affine fit's largest corrections land on the already-accurate *top* and it
barely moves the bottom, and eight clustered pairs cannot support a homography.

## The graphics card (PAD-1955)

The game draws on the PC's graphics card when it can. Before, Mesa in the image
fell back to `llvmpipe`, because the nested X server's own GLX is software.

Every JJP image ships Mesa's `d3d12` driver. Under WSL it reaches the card
through `/dev/dxg` and the libraries Windows puts in `/usr/lib/wsl`. It draws on
the card and hands each finished frame to the X server as a picture, so the
nested window (Xephyr) and a hidden run (Xvfb) both work. `jjpgpu.sh` binds
`/usr/lib/wsl` into the jail read-only and gives the game two settings:
`GALLIUM_DRIVER=d3d12` and `/usr/lib/wsl/lib` added to `LD_LIBRARY_PATH`.

It is never turned on on trust. `run_game.sh` asks `jjpgpu.sh`, which first makes
a GL context inside the jail with those settings, on the run's own display
(`jjpglprobe.py`). Only a context that names a D3D12 renderer and presents a
frame turns it on. Anything else leaves the game on software drawing. The launch
log says which: `drawing: graphics card, D3D12 (...)` or `drawing: software
(why)`. `PAD_JJP_GPU=0` turns it off.

Measured 2026-12-07 on an RTX 5090, hidden runs, the same scripted game each
way (frames a second from the game's own `al_flip_display` calls; the games
draw 24 a second at best):

| | software | graphics card |
|---|---|---|
| Godfather 02.03, attract | 23.9 fps, 488% CPU | 24.0 fps, 192% CPU |
| Godfather, a custom mode with video layers | 11.2 fps, 522% | 20.8 fps, 221% |
| Godfather, the same mode, later | 16.3 fps, 575% | 24.0 fps, 216% |
| Guns N' Roses 03.03, attract | 24.0 fps, 387% | 23.2 fps, 172% |
| Guns N' Roses, the same mode | 8.2 fps, 418% | 9.6 fps, 207% |

Guns N' Roses stays slow inside that mode on the card too, so drawing is not
what holds it back there. The shown Godfather window drew 23.5 fps at 115% CPU.

## What is open

1. ~~Still software rendering.~~ Done, PAD-1955: see "The graphics card" below.
2. **Second display not wired up.** Wonka is a two-display title; `display.sh
   --dual` offers the 800x480 "Wonkavision" apron as a second Xinerama screen
   but the game has not been verified to open a window on it.
4. **LED page format is not decoded.** Live LED traffic now exists and
   animates (2.3 M writes in 40 s, 31-51 bytes changing every half second),
   but the byte layout inside JJP's 64-byte LED pages is still unknown - a
   recurring `3f 0c` marker suggests a page header. The switch matrix layout
   was *derived and verified*; the LED mapping is still PROVISIONAL and the
   UI labels it as such. The matrix UI renders each lamp as its provisional
   RGB colour (three bytes at `index*3` in the concatenated LED frames) rather
   than a bare on/off. Brightness is drawn as **opacity** - the lamp composited
   over the photograph at an alpha taken from its level - because Tk has no
   alpha channel and painting the raw value made every level below about half
   look like the same flat near-black blob.

   **Measured 2026-08-20, against 15,393 samples of live traffic.** Three
   things came out of it, and the first two were bugs:

   * **full scale is 0x80, not 0x3f.** The payload runs 0x00..0x80 and 2.5% of
     bytes sit above 0x3f, so the old `*4` scaling pinned everything from 0x40
     up to 255 - the whole bright half of the range collapsed onto one colour
     and a lamp climbing through it appeared to snap to full. `led_level()`
     now scales by the measured `LED_FULL`;
   * **the pages have to be READ faster than they are drawn.** The game
     rewrites the LED frame ~2,139 times a second cycling 11 pages, and the
     shim keeps only the LATEST frame, so one look yields one page. Reading
     once per 100 ms repaint saw ~6 pages a second - each lamp refreshed about
     every 1.8 s, which aliases every fade into a jump. A separate
     `LED_POLL_MS` loop at 100 Hz gathers pages while the repaint stays at
     10 Hz; measured, that is 110 byte-changes reaching the screen per draw
     instead of 12. (The complete fix is for the *shim* to keep a buffer per
     page rather than one frame - a C change that cannot be made while a game
     is running.)
   * **the triplet really is R,G,B.** During attract the GI lamps read bright
     and warm (`gi_left_1` -> `70 00 10`), 154 of 164 placed lamps are
     non-zero, and each triplet's channels SUM to a quantised total (0x80,
     0x40, 0x3f, 0x15) - a colour split across three channels at one intensity.

   What is still NOT verified is the page ORDER (pages are concatenated by id,
   which is an assumption), so which lamp owns which triplet is only
   self-consistent, not proven. Nailing that needs the correlation pass: light
   one lamp from the game's own test menu and watch which byte moves.
5. **Direct / cabinet switches now have a route** (was item 5's open problem).
   The live `Switch` objects show the IN frame is 37 bytes wide, not 16: bytes
   0..3 are the direct switches (`dswitch_start`, flippers, coins, menu, tilt),
   4..19 the verified matrix, 20..36 stepper/topper. The shim used to fill only
   4..19, so the game read start/flippers/coins as permanently open - which is
   why keyboard start did nothing. Both the shim and the CUSE daemon now drive
   the WHOLE frame (`in_frame` in jjpshm.h) and serve it for the IO *and* CAB
   boards, since which one carries a given cabinet switch is not known and
   serving both is free. NEEDS A LIVE CONFIRM: pressing `1` should start a game.
6. **Coils barely move in attract**, as expected: the I/O out frame holds a
   steady `0x42` at byte 9 and nothing pulses. Verifying the coil half of the
   frame needs an actual game in progress.

## CORRECTED 2026-08-19: the boards WERE being opened

An earlier version of this file said "the game does not open the boards during
attract", measured over four minutes with the LD_PRELOAD shim tracing. That
conclusion was **wrong**, and the way it was wrong is worth keeping:

*The instrument was never connected.* The shim was mapped into the game and
`LD_PRELOAD` was set in its environ, but the Sentinel envelope resolves libc
for itself - it imports `dl_iterate_phdr`, `dladdr`, `dlsym` and `dlvsym` -
instead of going through the PLT/GOT the loader had pointed at the shim. The
control experiment is what exposed it: across a 40 s run the shim logged **zero
`open()` and zero `fopen()`** while the game opened thousands of asset files.
A hook that sees nothing at all is not evidence of absence; it is a broken
hook.

With real CUSE devices present the game opens them **immediately** -
`io_fd = 24`, `led_fd = 25`, 8 open fds, and 69,500 frames read and written in
40 s (it polls at ~1 kHz). The boards were never gated behind anything. They
simply did not exist.

## Building a multi-boot install ISO (item 116)

`mkjjpmulti.py` turns two JJP install ISOs of the SAME game code into one
install stick with a boot menu. Image 0 goes into root A with the menu staged
(`/jjpe/gen1/padselect/` with `jjpselect`, `/jjpe/gen1/scripts/padselect.sh`,
one guarded line in `rungame.sh` after `runonce.sh`); image 1 goes into root B
byte for byte; a copy of JJP's own installer on the stick, `/jjp/pad_install.sh`,
restores root B from the second image's pieces (`sda5.ext4-ptcl-img.gz.a?`)
instead of from a second copy of the first, and both boot configs name that
copy. Perm A is shared, so settings and scores are one set unless an image keeps its
own (`--own-scores`, `--hiscores`; MULTIBOOT.md). The design and its
invariants are the old jjp multiboot plan notes; the mechanics are in the tool's
own docstring; the hook is `tools/spike2_emu/codeselect/padselect.sh` (item
115) and the selector `make PLATFORM=jjp` there (item 114).

Everything but `inspect` runs as root inside WSL: the ISOs are loop-mounted,
the roots are restored into the emulator's own cache
(`/var/tmp/jjp_<slug>/sda3.raw`, the directory `mount.sh` uses, so a title
the emulator has run needs no second restore and one the builder restored
mounts instantly in the emulator) and a scratch copy of image 0's root is
loop-mounted read-write for the staging.

```
wsl -u root -- python3 tools/jjp_emu/mkjjpmulti.py plan    --primary GNR.iso --extra CHAKA.iso
wsl -u root -- python3 tools/jjp_emu/mkjjpmulti.py media   --primary GNR.iso --extra CHAKA.iso --out /var/tmp/m --art 0=auto --art 1=auto
wsl -u root -- python3 tools/jjp_emu/mkjjpmulti.py build   --primary GNR.iso --extra CHAKA.iso --out /var/tmp/GNR.multi.iso \
                   --selector-dir SEL --media-dir /var/tmp/m --titles "GUNS N' ROSES 3.03;CHAKA'S LOTLJ"
wsl -u root -- python3 tools/jjp_emu/mkjjpmulti.py verify  --iso /var/tmp/GNR.multi.iso --primary GNR.iso --extra CHAKA.iso
wsl -e         python3 tools/jjp_emu/mkjjpmulti.py inspect --iso /var/tmp/GNR.multi.iso [--json] [--media-out DIR]
wsl -u root -- python3 tools/jjp_emu/mkjjpmulti.py inject  --iso /var/tmp/GNR.multi.iso --selector-dir SEL --titles "A;B"
wsl -u root -- python3 tools/jjp_emu/mkjjpmulti.py update  --iso /var/tmp/GNR.multi.iso --primary GNR.iso --extra CHAKA2.iso --selector-dir SEL [--dry-run]
wsl -u root -- python3 tools/jjp_emu/mkjjpmulti.py install --iso /var/tmp/GNR.multi.iso --disk /dev/sdX [--yes]
wsl -u root -- python3 tools/jjp_emu/mkjjpmulti.py install --iso /var/tmp/GNR.multi.iso --disk /dev/sdX --menu-only
wsl -u root -- python3 tools/jjp_emu/mkjjpmulti.py install --iso /var/tmp/GNR.multi.iso --disk /dev/sdX --image 1 --from CHAKA2.iso
wsl -u root -- python3 tools/jjp_emu/mkjjpmulti.py selftest /var/tmp/jjpmulti_selftest
```

`install` writes the ISO onto a whole disk - the game's SSD in a dock, attached to
WSL with `wsl --mount \.\PhysicalDriveN --bare` - by the steps the ISO's own
installer runs on the machine, then reads it back (MULTIBOOT.md, item 123); with
`--menu-only` or `--image N --from ISO` it changes only that on a disk that already
holds the install, settings and scores kept (item 124).
`SEL` is a flat directory holding `jjpselect`, `padselect.sh` and `font.ttf`,
or the tree `make install PLATFORM=jjp DESTDIR=SEL` leaves. `--art N=auto` is
the image's own plaintext `miscfiles/graphics/JJP_logo_message.png` (1360x768);
any still or `VIDEO@T` works too, and an animation is a video file (the
attract clip sits encrypted in `edata`, so that seam belongs to the app, which
has the Extract output). The CLI protocol is `mkmulticard.py`'s (`[card]
progress`, `image-size` rows, `[card] error:`, `verify: PASS|FAIL`,
`inspect --json`), so the Multi-boot tab can drive it (item 118).

The same-version gate compares `version_info.txt`'s Name and Version on both
ISOs, `setenv.sh`'s GAMENAME and the sha256 of `/jjpe/gen1/<Game>/game` and
its `fl.dat`. A retheme this app wrote passes: it keeps the game binary and
forges its asset CRCs to the shipped list. `verify` checks the cfg lines, the
installer against a patch of the ISO's own squashfs copy, every piece (present,
`gunzip -t`, under 4 GiB for the FAT32 stick), `sda5` against the second ISO's
`sda3` by sha, the untouched pieces against the first, and then restores root A
to scratch and compares every staged file with the shas `build.json` recorded.

Measured on the Guns N' Roses pair (stock 3.03 + the Chaka retheme, 2026-09-13):
5.80 GB + 6.52 GB of root pieces plus 0.64 GB of installer make a 12.97 GB ISO,
so a 16 GB FAT32 stick; the build took 4 min 38 s with the stock root already
in the cache (copy, stage, re-partclone, write) and the full verify 5 min 54 s
for its 33 checks. Since PAD-2454 a build takes 137 s with nothing cached, and `update`
changes one game of a finished ISO in under two minutes (MULTIBOOT.md). Two traps paid: Clonezilla evals `ocs_live_run`, so the
cfg line is `bash /lib/live/mount/medium/jjp/pad_install.sh` and no exec bit is
needed on a FAT copy; and a global `sync()` under WSL2 waits on the virtiofs
Windows drives and never came back, so the tool only ever `syncfs`es the one
mount it wrote (`sync -f`). Booting the result in the emulator is item 117.

## Hidden runs and custom modes (PAD-1335)

`PAD_HIDDEN=1` runs the game on a private Xvfb instead of a desktop Xephyr
window. It opens no switch matrix but still refreshes the device dump. Press
switches with `jjppoke.py <name>` (`--list <text>` finds names). Audio is muted
unless `PAD_AUDIO=1`.

`JJP_MODS_SO=/var/tmp/jjpmodes.so` (built by `buildmods.sh`) with
`JJP_MODS_DIR=<mode folder>` loads custom modes into the game without patching
it; a mode install ISO written by `mkjjpmodes.py` loads them through its own
`rungame.sh` hook. Writing modes: `MODES.md` (PAD-1337). `jjpmodelist.py`
lists the game's own live modes. See `docs/plans/jjp_custom_modes.md`.

The rig's scripts only count and kill `game` processes rooted in the JJP jail
(`jjp_rig_pids`): a Spike 2 rig slot's process has the same name.

## Which game is this key for? (PAD-2216)

A JJP key says nothing about its title over USB (every one is `0529:0001`),
so the only test is the machine's own: start the game and see if it gets past
`H0007`. `JJP_PROBE=1 watch.sh <iso>` does just that. It runs hidden and
muted, skips the multi-boot menu (both games on such an image are the same
title, so either answers), takes a fresh jail so a licence daemon left from
the last run cannot fake a refusal, holds the game up `JJP_PROBE_HOLD`
seconds (4), stops it and exits. It prints one line for a caller to read:

    PROBE: accepted <title>    the key opens it        (exit 0)
    PROBE: refused <title>     KEY NOT ACCEPTED, H0007 (exit 7)
    PROBE: nokey               no key visible in WSL   (exit 7, or 5 at the dongle step)
    PROBE: failed <title> <why>  could not tell        (exit 8)

The Emulate tab's **Find the key's game** runs it on each JJP image the app
knows and picks the one that says `accepted`.

Each key does have an ID of its own, but only the licence daemon can read
it, so it is known only after the daemons are up. `dongle.sh` prints it once
hasplmd answers (`jjp_say_key_ids` in `padpath.sh`, from the daemon's admin
page `http://127.0.0.1:1947/_int_/tab_dev.html`, skipping its "placeholder"
entry):

    KEYID: 1807950113

The tab remembers which game each ID opened (setting `jjp_key_ids`), from a
search or from any start that got past the key check. A search tries that
game next, after the first image tells it the ID; a `KEY NOT ACCEPTED` names
it. On rig 0 with several keys in WSL the daemon lists them all, and nothing
is noted because which one opened the game cannot be told. A search on a
network key also tells that key server the game (`name_key` request); the
server takes it only from the PC that has the key borrowed.

## One rig, one holder: the rig lock (PAD-1814)

There is one JJP rig: one jail (`/var/tmp/jjp_run`), one key, one display
pair. Two tickets running in it at once broke each other's games: the second
`run_game.sh` swapped the mode library under the first game, and both
drivers pressed switches in the same game.

`jjplock.sh` is the lock, with the same lease rules as the Spike 2 rig's
`riglock.sh`. The rig is held while a JJP game runs, and for 5 minutes
(`PAD_LOCK_IDLE`) after the holder last used it. After that it lapses and
anyone can take it. The record is `%USERPROFILE%\.pad-rig\jjp-0.lock`,
beside the run record `jjp-0.run`.

```
bash tools/jjp_emu/jjplock.sh list        # who has it, what they are doing
bash tools/jjp_emu/jjplock.sh take PAD-n "wonka proof"
bash tools/jjp_emu/jjplock.sh note "waiting for game over"
bash tools/jjp_emu/jjplock.sh release PAD-n
```

You rarely need to call it yourself. Run every rig command with
`PAD_LABEL=PAD-n` (a ticket worktree's branch also counts). `watch.sh`,
`run_game.sh`, `killgame.sh`, `stop.sh`, `jail.sh`, `unjail.sh`, `mount.sh`,
`jjpsw_launch.sh`, `jjpdrive.py` and `jjppoke.py` then take or renew the
lock first. If another ticket holds the rig, they stop with exit code 75
before they touch anything. They also stop when another ticket's game is up
with no lock held. Runs that name nobody (David's own from main, an
installed app) take no lock, as before.

## Two titles at once: rig slots (PAD-2071)

Rig 0 is the rig above, unchanged: with no `PAD_SLOT` every command acts on
it as it always has. Rigs 1 and 2 are slots. Each has its own jail
(`/var/tmp/jjp_slotN/run`), X server, boards, switch block, logs, lock and run
record (`jjp-N.lock`, `jjp-N.run`), so two titles run side by side, hidden and
muted, without touching each other.

```
S=$(bash tools/jjp_emu/jjplock.sh take --any PAD-n "godfather proof")   # prints slot=N
export PAD_SLOT=${S#slot=} PAD_LABEL=PAD-n PAD_HIDDEN=1
bash tools/jjp_emu/watch.sh /mnt/d/Pinball/images/JJP/Godfather-v02.03.iso
python3 tools/jjp_emu/jjpdrive.py steps.txt      # presses go to this slot's game
PAD_SLOT=N bash tools/jjp_emu/killgame.sh        # stops this slot only
```

`take --slot N` asks for one slot by number. `JJP_SLOTS` (default 3) sets how
many rigs there are, rig 0 included.

**One security key per title.** A Sentinel key opens one title, and a running
game keeps it busy. Two rigs can run Godfather and Wonka side by side, each
with its own key attached, but never two Godfathers. When a title is already
running on another rig, `watch.sh` stops before it boots (exit 75) with a
message naming the rig and the ticket that has it. `take --title T` checks the
same thing up front.

What makes a slot work:

- **Display.** The game shows H0027 on any display but :0 or :1, so every
  slot's game still sees `DISPLAY=:1`. The slot's Xvfb runs on :111 (rig 1) or
  :121 (rig 2), and `pad_xslot.so`, preloaded only in the slot's jail, sends
  the game's connection to display 1 there.
- **Boards.** A slot's CUSE boards are `/dev/pad1jjpio100` and so on. Its game
  runs with a private `/dev` (`jjpslotdev.sh`) where they have the usual names
  and no other rig's boards exist.
- **Licence daemons.** Each slot has its own aksusbd and hasplmd, which see
  one key only: with two keys on one daemon, the game opens only the first.
  They run in the slot's own network namespace, and so does the game. A slot
  takes the first key no other slot holds, and moves on to the next when the
  game refuses it. Rig 0 and the slots don't run at once, since rig 0's
  daemons see every key.
- **Images.** Slots share the restored images in `/var/tmp/jjp_<title>`.
  `mount.sh` never unmounts or restores an image another rig's jail stands on.

Every rig user has to be on these scripts: an older checkout's `dongle.sh`
restarts the licence daemons on each run and would cut a slot's game off from
its key. Plan and proof notes: `docs/plans/jjp_rig_slots.md`.

## See also

the old jjp pc emulation plan notes — the full architecture and phased plan,
including the GUI integration seams and the switch-matrix strategy.
