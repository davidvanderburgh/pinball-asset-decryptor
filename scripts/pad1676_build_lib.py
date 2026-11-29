"""PAD-1676: build the worked example's video mode for Medieval Madness the way the CGC Write does, for the rig.

    python scripts/pad1676_build_lib.py <runs dir> <out dir>

<runs dir> is scripts/pad1676_runs.py's (Night Harbour and its recordings). It makes a scratch CGC project in
<out>/proj (the card's launch.sh and the ROM's name, as an extract of Medieval Madness 3.0 has them, and
modes/night_harbour), runs the Write's video mode build (plugins/cgc/video_modes.refresh), then compiles
pad_mods/pad_video_modes.so with the Write's own command (plugins/cgc/mods.py compile_command: the ARM cross compiler,
the card's glibc 2.13 from the rig's build of the card) in PAD-Runtime and checks it as the Write would (check_elf).
Prints the library's path inside WSL.
"""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)

BUILD = "/var/tmp/pad_cgc/cache/MedievalMadness300Installer-c0dc3282"
SLUG = "night_harbour"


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
    runs, out = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    proj = os.path.join(out, "proj")
    if os.path.isdir(proj):
        shutil.rmtree(proj)
    os.makedirs(os.path.join(proj, "appdata", "rom"))
    r = wsl("cat %s/emumm/launch.sh" % BUILD)
    with open(os.path.join(proj, "launch.sh"), "w", encoding="utf-8", newline="") as f:
        f.write(r.stdout)
    open(os.path.join(proj, "appdata", "rom", "mm_10.rom"), "wb").close()
    shutil.copytree(os.path.join(runs, "proj", "modes", SLUG), os.path.join(proj, "modes", SLUG))
    print("built:", VM.refresh(proj, log=lambda m, *a: print("  " + m)))
    gen = os.path.join(proj, *VM.GEN_DIR.split("/"))
    plan = M.mod_sources(proj)
    print("plan:", {k: [os.path.relpath(s, proj) for s in v] for k, v in plan.items()})
    srcs = plan[VM.LIB]
    compat = os.path.join(out, "pad_libc_compat.c")
    with open(compat, "w", encoding="utf-8", newline="\n") as f:
        f.write(M.COMPAT_SOURCE)
    lib = os.path.join(out, VM.LIB)
    libs = ["%s/sysroot/lib/arm-linux-gnueabihf/%s" % (BUILD, n) for n in M.LINK_LIBS if n != "ld-linux-armhf.so.3"]
    libs.append("%s/sysroot/lib/ld-linux-armhf.so.3" % BUILD)
    cmd = M.compile_command(M.CROSS_CC, wsl_path(lib), [wsl_path(s) for s in srcs] + [wsl_path(compat)],
                            [wsl_path(gen), wsl_path(os.path.join(proj, M.MODS_DIR))], libs)
    r = wsl("ls %s >/dev/null && %s" % (" ".join(libs), cmd))
    print(r.stdout[-3000:], r.stderr[-2000:])
    if not os.path.isfile(lib):
        sys.exit("no library")
    info = M.read_elf_file(lib)
    print("elf:", {k: info.get(k) for k in ("machine", "float", "needed", "verneed") if k in info})
    with open(os.path.join(proj, "launch.sh"), encoding="utf-8") as f:
        print("launch.sh:\n" + f.read())
    print("LIB", wsl_path(lib), os.path.getsize(lib))


if __name__ == "__main__":
    main()
