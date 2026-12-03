# Spike 2 on a PC — rig directory

`README.md` in this directory covers how to build and run the rig, the full
file layout and the per-title status. The long-form history (node bus
protocol, address map, the do-not-retry list) is
`plans/spike2_pc_emulation_handoff.md`, which is gitignored and lives only in
the main checkout. New work goes through a PAD-n ticket.

## The first pieces, and the captures they produced

    hwshim.c                  LD_PRELOAD shim: fake spidev/i2c/vpu, virtual i2c EEPROM
                              with persistence, node bus instrument and responder,
                              tty/serial ioctl round-trip, SCHED_RR stripping,
                              SIGSEGV reporter with stack-scanned backtrace,
                              open/fopen/fopen64 call-site tracing
    alsastub.c                fake ALSA card, 36 entry points, optional PCM capture
    glstub.c                  headless replacement for libEGL.so.1 / libGLESv2.so.2
    nodebus.py                holds the pty master; can log and answer bus traffic
    fdstat.py                 parses a QEMU_STRACE=1 log: fd -> path -> bytes read.
                              Use this before theorising about what does or does not load.

    nodebus_capture.txt       raw node bus frames from a live run
    nodebus_replylen_map.txt  request -> expected reply length, as the game reported it
    coil_map_70.txt           co70.sh's result: each `70 XX` index named as a switch

Guest rootfs lives at `$PAD_ROOT` in WSL; shim build sources are kept at
`~/emusrc`; run logs are `~/gz*.log`.
