"""Build the checked-in video mode runtimes for the makers with no mode runtime of their own (PAD-1677).

    python tools/padvm/build.py [fast|pbio ...]      (all of them when none is named)

Each links the engine and its software drawing backend (core/video_mode/engine: vm_engine.c, vm_host.c) with its
own file and the shared padvm_play.h, with zig (pip install ziglang) for x86-64 Linux against the oldest glibc its
machine has, so it loads there (and on any newer one): the symbols are hidden but the hooks. Beside each .so a .sha
names the sources it was built from (tests/test_pad1677_other_makers.py fails when one changed without a rebuild).
"""
import hashlib
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ENG = os.path.join(HERE, "..", "..", "pinball_decryptor", "core", "video_mode", "engine")
#: name -> (source, glibc it must load on, why)
RUNTIMES = {
    "fast": ("padvm_fast.c", "2.33", "Barrels of Fun: the game itself needs 2.33"),
    "pbio": ("padvm_pbio.c", "2.30", "Pinball Brothers' Buildroot root is glibc 2.30"),
    # the door into a frozen Python game (The Big Lebowski): no engine of its own (padvm_proc.py loads libpadvm)
    "py": ("padvm_py.c", "2.17", "Dutch Pinball's machine OS is old; the door needs nothing newer"),
}
#: the runtimes that link the engine in
ENGINE = ("fast", "pbio")


def sources(name):
    if name not in ENGINE:
        return [os.path.join(HERE, RUNTIMES[name][0]), os.path.join(HERE, "padvm_health.h")]
    extra = [os.path.join(HERE, "pbio_fast.h"), os.path.join(HERE, "pbmodes.h"), os.path.join(HERE, "pbblocks.h"),
             os.path.join(HERE, "pbrules.h"),   # PAD-2366
             os.path.join(HERE, "pbcode.h"), os.path.join(HERE, "..", "pb_modes", "sdk", "pad_mode.h"),   # PAD-2495
             os.path.join(HERE, "pb_feed.h"), os.path.join(HERE, "pb_names.h"), os.path.join(HERE, "pb_lights.h"), os.path.join(HERE, "pbsounds.h"),
             os.path.join(HERE, "pbmix.h"), os.path.join(HERE, "pbgate.h"),   # PAD-2367
             os.path.join(HERE, "pbquiet.h"),   # PAD-2488
             os.path.join(HERE, "pbcaptions.h"),   # PAD-2489
             os.path.join(HERE, "..", "jjp_emu", "cap_words.h"),   # PAD-2578
             os.path.join(HERE, "pb_stock.h"),      # PAD-2368
             os.path.join(HERE, "pb_hold.h"),       # PAD-2487
             os.path.join(HERE, "pbselect.h"),      # PAD-2493
             os.path.join(HERE, "pbcards.h"), os.path.join(HERE, "..", "jjp_emu", "padcards.h"),   # PAD-2496
             os.path.join(HERE, "pbtrace.h"),       # PAD-2376
             os.path.join(HERE, "pb_repaint.h"), os.path.join(HERE, "pbtypes.h"), os.path.join(HERE, "pbtypes_draw.h"),
             os.path.join(HERE, "..", "jjp_emu", "lightshow.h"), os.path.join(HERE, "..", "jjp_emu", "jjp_feed.c"),
             os.path.join(HERE, "..", "jjp_emu", "mode_board.h"),   # PAD-2293
             os.path.join(HERE, "..", "jjp_emu", "jjp_week.h"),     # PAD-2629
             os.path.join(HERE, "..", "jjp_emu", "jjp_room_lights.h"),   # PAD-2529
             os.path.join(HERE, "..", "spike2_emu", "modes", "sdk", "room_lights.h"),
             os.path.join(HERE, "..", "jjp_emu", "pad_names.h"),    # PAD-2467
             os.path.join(HERE, "..", "jjp_emu", "pad_chat.h"), os.path.join(HERE, "pb_chat.h"),   # PAD-2580
             os.path.join(HERE, "pb_buttons.h"), os.path.join(HERE, "..", "jjp_emu", "pad_buttons.h"),   # PAD-2373
             os.path.join(HERE, "..", "jjp_emu", "pad_photos.h"), os.path.join(HERE, "pb_photos.h"),   # PAD-2466
             os.path.join(HERE, "..", "jjp_emu", "padclips.h"), os.path.join(HERE, "..", "jjp_emu", "padthemes.h"), os.path.join(HERE, "..", "jjp_emu", "padcalendar.h"),   # PAD-2497
             os.path.join(HERE, "..", "jjp_emu", "blk_rt.h"),       # PAD-2392
             os.path.join(HERE, "..", "jjp_emu", "blkshow.h"),      # PAD-2369
             os.path.join(HERE, "..", "jjp_emu", "padlayout.h"),    # PAD-2372
             os.path.join(HERE, "..", "jjp_emu", "padsaved.h")] if name == "pbio" else []   # PAD-2133
    if name in ("fast", "pbio"):
        extra.append(os.path.join(HERE, "padvm_health.h"))
    if name == "fast":
        extra += [os.path.join(HERE, "padvm_select.h"), os.path.join(HERE, "padvm_select_font.h")]  # PAD-2107
    return [os.path.join(HERE, RUNTIMES[name][0]), os.path.join(HERE, "padvm_play.h")] + extra + [
            os.path.join(ENG, "vm_engine.h"), os.path.join(ENG, "vm_engine.c"), os.path.join(ENG, "vm_host.c"),
            os.path.join(ENG, "vm_total.h")]


def source_hash(name):
    h = hashlib.sha256()
    for p in sources(name):
        with open(p, "rb") as f:
            h.update(f.read().replace(b"\r", b""))
    return h.hexdigest()


def build(name):
    src, glibc, _why = RUNTIMES[name]
    out = os.path.join(HERE, "padvm_%s.so" % name)
    cmd = [sys.executable, "-m", "ziglang", "cc", "--target=x86_64-linux-gnu." + glibc, "-shared", "-fPIC", "-O2",
           "-std=gnu11", "-fvisibility=hidden", "-fno-stack-protector", "-D_FORTIFY_SOURCE=0", "-s", "-I", ENG,
           "-o", out, os.path.join(HERE, src)]
    if name in ENGINE:
        cmd += [os.path.join(ENG, "vm_engine.c"), os.path.join(ENG, "vm_host.c")]
    cmd += ["-ldl", "-lpthread", "-lm"]
    subprocess.run(cmd, check=True)
    with open(out + ".sha", "w", newline="\n") as f:
        f.write(source_hash(name) + "\n")
    print("built %s (%d bytes, glibc %s)" % (out, os.path.getsize(out), glibc))


def main():
    for name in sys.argv[1:] or list(RUNTIMES):
        build(name)


if __name__ == "__main__":
    main()
