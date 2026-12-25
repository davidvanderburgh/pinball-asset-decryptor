# The Spike 2 emulator in a container, so it runs on macOS.
#
# WHY A CONTAINER AT ALL, AND WHY THIS IS NOT A PORT. `qemu-user` translates
# LINUX syscalls, and `unshare`, user namespaces and `chroot` into an ELF root
# filesystem are Linux kernel features. None of them exist on Darwin. So macOS
# support is not a matter of effort on the rig - it is "run Linux there", and
# this is that Linux.
#
# THE DISPLAY, which is the part that decides whether any of this is worth
# having. The container runs its OWN X server (Xvfb) and exports it over VNC.
# Everything X does stays inside Linux at full speed and only the finished
# framebuffer leaves, compressed and damage-tracked. The obvious alternative -
# forwarding X to XQuartz on the Mac - pushes every frame across the VM boundary
# as uncompressed X protocol, about 4 MB a frame at 1360x768, and needs xhost
# and DISPLAY plumbing on top.
#
# VNC also means NOTHING TO INSTALL ON THE MAC: macOS Screen Sharing speaks VNC,
# so `open vnc://localhost:5900` is the whole client story.
#
# MEASURED BEFORE THIS WAS WRITTEN, on a headless Xvfb with software rendering
# forced (GALLIUM_DRIVER=llvmpipe), which is exactly what a container with no
# GPU gets: the renderer held 60.4 fps and averaged 58.6 fps over 180 s, and
# scraping that framebuffer at 30 fps kept up in real time at 1.0x. Software
# rasterisation is NOT the bottleneck here and never was - the 1 fps number this
# project remembers is `glraster.c` running inside the emulated ARM guest, which
# the GL bridge replaced and which this never uses.

# ---- criu, FOR SAVE STATES (PAD-835) ----------------------------------------
# criu is what freezes the running game and thaws it again (savestate.sh /
# restorestate.sh), and no Ubuntu publishes it (getcriu.sh says why), so it is
# built here, in a stage of its own: the compilers and -dev packages stay in
# this stage and only the one binary reaches the image below. The SAME pinned
# tag getcriu.sh builds on Windows, because the whole save-state ladder was
# proven against v4.1 and a different criu would make every Mac failure a
# question about which one it had. 24.04's gcc 13 is C17 by default, so
# neither of getcriu.sh's C23 patches applies here.
# THE BASE IS PINNED BY ITS DIGEST (PAD-2460): Macs download this image ready-made,
# and only the layers that changed, so a base that moved would be all of it again.
# For the same reason a new package goes in a RUN of its own at the end, not into
# the big list below.
FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09 AS criu
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential git ca-certificates pkg-config \
        libprotobuf-dev libprotobuf-c-dev protobuf-c-compiler \
        protobuf-compiler python3-protobuf libnl-3-dev libnet1-dev \
        libcap-dev libbsd-dev uuid-dev \
    && git clone --depth 1 --branch v4.1 \
        https://github.com/checkpoint-restore/criu.git /criu \
    && make -C /criu -j"$(nproc)" criu \
    && install -m 0755 /criu/criu/criu /usr/local/bin/criu

FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09

# qemu-user-static        runs the machine's 32-bit ARM game binary
# gcc-arm-linux-gnueabihf builds the LD_PRELOAD hardware shim
# e2fsprogs               rootfs.sh, which needs no root to extract a card
# fuse3                   fusermount3, so a card mounts read-only without root
# gir1.2-webkit2-4.1      the virtual playfield window: a web page since the
#   + python3-gi          app left Tk, shown in a GTK WebKit window (pfweb.py)
# fonts-ibm-plex          the app's type, which the page is set in
# xvfb + x11vnc           the display, per the header
# libegl1 + mesa dri      llvmpipe, the software rasteriser padglhost renders on
# ffmpeg                  the host-side H.264 decode the guest cannot do itself
RUN apt-get update && apt-get install -y --no-install-recommends \
        bash coreutils procps psmisc util-linux \
        qemu-user-static gcc-arm-linux-gnueabihf libc6-dev \
        `# ...AND THE ARM C HEADERS. -nostdlib governs the LINK, not the` \
        `# includes: hwshim.c includes setjmp.h, and the cross compiler only` \
        `# RECOMMENDS libc6-dev-armhf-cross, which --no-install-recommends` \
        `# drops. Without it the shim fails at "bits/wordsize.h: No such file` \
        `# or directory" (PAD-785, the first Mac to build it; the runtime` \
        `# image learned the same lesson, tools/runtime/Dockerfile).` \
        libc6-dev-armhf-cross \
        `# BOTH compilers, and the native one is easy to forget. The shim is` \
        `# cross-compiled for the ARM guest (gcc-arm-linux-gnueabihf), but` \
        `# padglhost is a NATIVE binary - the whole GL bridge exists to get the` \
        `# rendering out of the emulated guest - so buildbridge.sh needs plain` \
        `# gcc as well, and fails with "gcc: command not found" without it.` \
        `# ...AND make, for the same kind of reason one layer up: the BOOT` \
        `# MENU program (codeselect) is built by a Makefile, so a "Boot` \
        `# selector" run in here compiles nothing without it and stops on` \
        `# the shell's own "make: command not found" (PAD-126, where a WSL` \
        `# user met exactly that).` \
        gcc make \
        `# fuse2fs INSTALLED, not downloaded. cardmount.sh can fetch it into a` \
        `# private prefix with apt-get download, which is how it works on a` \
        `# machine with no root - but this image drops apt's package lists, so` \
        `# that path has nothing to resolve against and the run died at` \
        `# "could not get fuse2fs" on a box that could simply have had it.` \
        e2fsprogs fuse2fs fuse3 \
        python3 python3-pil python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1 \
        fonts-ibm-plex \
        `# openbox is NOT decoration. Bare Xvfb leaves X focus at PointerRoot,` \
        `# so keystrokes go to whichever window the mouse happens to hover -` \
        `# three overlapping windows made the keyboard look broken on the first` \
        `# Mac run - and undecorated windows cannot even be dragged apart. A` \
        `# window manager gives click-to-focus and title bars for megabytes.` \
        xvfb x11vnc x11-utils openbox \
        libegl1 libgl1-mesa-dri libx11-6 libgles2 \
        ffmpeg \
        `# SPIKE 3 (PAD-2186): what s3launch.sh --check asks for. cryptography` \
        `# decrypts the card in Python (no dm-crypt in the engine's Linux),` \
        `# numpy and PIL feed the rig's display and playfield helpers, curl and` \
        `# xz fetch the FFmpeg headers s3vid.so is built against, and the` \
        `# aarch64 binutils are the shims' assembler. On Apple silicon the` \
        `# card's aarch64 game runs natively; an Intel Mac runs it through the` \
        `# qemu-user-static above, as WSL does.` \
        python3-cryptography python3-numpy curl xz-utils ca-certificates \
        binutils-aarch64-linux-gnu \
        `# SAVE STATES (PAD-835). busybox-static is the static /bin/busybox` \
        `# the checkpointable (PAD_PIVOT) boot needs; the libraries are what` \
        `# the criu built above links against; sudo is how the playfield,` \
        `# which runs as pad, reaches the three save-state scripts as root` \
        `# (the sudoers rule below names those three and nothing else);` \
        `# zstd packs a slot to ~5% of its ~800 MB (savegame.sh).` \
        busybox-static sudo zstd \
        libprotobuf-c1 libnl-3-200 libnet1 libcap2 libbsd0 libuuid1 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=criu /usr/local/bin/criu /usr/local/bin/criu

# NOT root, because the rig is built around not having root and says so
# everywhere: cardmount.sh fetches fuse2fs into a private prefix rather than
# installing it, and rootfs.sh extracts with debugfs rather than a loop mount.
# Running as root here would let those paths rot untested.
#
# UID 1000 SPECIFICALLY, and it has to be taken rather than requested: Ubuntu
# 24.04 ships a stock `ubuntu` user already sitting on it, so `useradd -u 1000`
# fails with "UID 1000 is not unique". The UID matters because on a Linux host
# the bind-mounted checkout and the named volumes belong to the first real user,
# which is 1000 nearly everywhere - a mismatch shows up as permission errors
# that read like rig bugs rather than like a container detail.
RUN userdel -r ubuntu 2>/dev/null || true; \
    useradd -m -u 1000 -s /bin/bash pad
# THE PLAYFIELD'S SAVE AND LOAD BUTTONS (PAD-835). criu needs root, the
# playfield runs as pad (watch.sh drops every helper to the desktop user), and
# on Windows the window simply asks `wsl -u root`. Here it asks sudo, for these
# three scripts at their mounted path and nothing else; the rig is mounted
# read-only, so pad cannot change what they run.
RUN printf '%s\n' \
    'pad ALL=(root) NOPASSWD: /bin/bash /pad/rig/savegame.sh *, /bin/bash /pad/rig/loadgame.sh *, /bin/bash /pad/rig/slots.sh *' \
    > /etc/sudoers.d/pad-savestates && chmod 0440 /etc/sudoers.d/pad-savestates
WORKDIR /pad

# /pad/rig     the rig itself, mounted from the checkout
# /pad/cards   card images, mounted READ ONLY
# /pad/home    $HOME - the shim build directory, logs, the card cache
# /pad/rootfs  $PAD_ROOT, the guest filesystem rootfs.sh builds from a card
ENV PAD_ROOT=/pad/rootfs \
    HOME=/pad/home \
    DISPLAY=:99 \
    GALLIUM_DRIVER=llvmpipe \
    PAD_FORCE_NATIVE=1 \
    PAD_STATE_SUDO=1
RUN mkdir -p /pad/rig /pad/cards /pad/home /pad/rootfs \
    && chown -R pad:pad /pad
VOLUME ["/pad/home", "/pad/rootfs"]

# The VNC display. 5900 is the port macOS Screen Sharing expects by default.
EXPOSE 5900

USER pad
COPY --chown=pad:pad entrypoint.sh /pad/entrypoint.sh
ENTRYPOINT ["/bin/bash", "/pad/entrypoint.sh"]
CMD ["watch.sh", "30"]
