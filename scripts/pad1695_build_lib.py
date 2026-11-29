"""PAD-1695: build the worked example's video mode for a Chicago Gaming remake the way the CGC Write does, for the rig.

    python scripts/pad1695_build_lib.py <runs dir> <out dir> <mm|afm|mb|cc>

<runs dir> is scripts/pad1676_runs.py's (Night Harbour and its recordings). It makes a scratch CGC project in
<out>/proj as an extract of that card has it (the card's start script - launch.sh, Cactus Canyon's service.sh - and its
game ROM's name under its data folder, and modes/night_harbour), runs the Write's video mode build
(plugins/cgc/video_modes.refresh), then compiles pad_mods/pad_video_modes.so with the Write's own command
(plugins/cgc/mods.py compile_command: the ARM cross compiler, the card's glibc 2.13 from the rig's build of the card) in
PAD-Runtime and checks it as the Write would (check_elf). Prints the library's path inside WSL.
"""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)

SLUG = "night_harbour"
CACHE = "/var/tmp/pad_cgc/cache/"
#: title: (the rig's build of its card, the game folder, its data folder, its game ROM, its start script)
CARDS = {
    "mm": ("MedievalMadness300Installer-c0dc3282", "emumm", "appdata", "mm_10.rom", "launch.sh"),
    "afm": ("AttackFromMars100Installer-68c56b50", "emumm", "afmdata", "mars1_1.rom", "launch.sh"),
    "mb": ("MonsterBash103Installer-3cfed248", "emumm", "mbdata", "mb_106b.bin", "launch.sh"),
    "cc": ("CactusCanyon_cc113_9-2-25_card-09281fc0", "pin", "ccdata", "cc_g11.1_3", "service.sh"),
}


def wsl_path(p):
    p = os.path.abspath(p).replace("\\", "/")
    return "/mnt/" + p[0].lower() + p[2:]


def wsl(cmd):
    env = dict(os.environ, MSYS_NO_PATHCONV="1")
    return subprocess.run(["wsl", "-d", "PAD-Runtime", "-u", "root", "-e", "bash", "-c", cmd], capture_output=True,
                          text=True, env=env)


def main():
    from pinball_decryptor.plugins.cgc import mods as M
    from pinball_decryptor.plugins.cgc import video_modes as VM
    runs, out, key = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    build, folder, data_dir, rom, script = CARDS[key]
    build = CACHE + build
    proj = os.path.join(out, "proj")
    if os.path.isdir(proj):
        shutil.rmtree(proj)
    os.makedirs(os.path.join(proj, data_dir, "rom"))
    r = wsl("cat %s/%s/%s" % (build, folder, script))
    if not r.stdout.strip():
        sys.exit("no %s on the rig's build of the card" % script)
    with open(os.path.join(proj, script), "w", encoding="utf-8", newline="") as f:
        f.write(r.stdout)
    open(os.path.join(proj, data_dir, "rom", rom), "wb").close()
    shutil.copytree(os.path.join(runs, "proj", "modes", SLUG), os.path.join(proj, "modes", SLUG))
    print("built:", VM.refresh(proj, log=lambda m, *a: print("  " + m)))
    gen = os.path.join(proj, *VM.GEN_DIR.split("/"))
    plan = M.mod_sources(proj)
    srcs = plan[VM.LIB]
    compat = os.path.join(out, "pad_libc_compat.c")
    with open(compat, "w", encoding="utf-8", newline="\n") as f:
        f.write(M.COMPAT_SOURCE)
    lib = os.path.join(out, VM.LIB)
    if os.path.exists(lib):
        os.remove(lib)
    libs = ["%s/sysroot/lib/arm-linux-gnueabihf/%s" % (build, n) for n in M.LINK_LIBS if n != "ld-linux-armhf.so.3"]
    libs.append("%s/sysroot/lib/ld-linux-armhf.so.3" % build)
    cmd = M.compile_command(M.CROSS_CC, wsl_path(lib), [wsl_path(s) for s in srcs] + [wsl_path(compat)],
                            [wsl_path(gen), wsl_path(os.path.join(proj, M.MODS_DIR))], libs)
    r = wsl("ls %s >/dev/null && %s" % (" ".join(libs), cmd))
    print(r.stdout[-3000:], r.stderr[-3000:])
    if not os.path.isfile(lib):
        sys.exit("no library")
    info = M.read_elf_file(lib)
    print("elf:", {k: info.get(k) for k in ("machine", "float", "needed", "verneed") if k in info})
    with open(os.path.join(proj, script), encoding="utf-8") as f:
        print(script + ":\n" + f.read())
    print("LIB", wsl_path(lib), os.path.getsize(lib))


if __name__ == "__main__":
    main()
