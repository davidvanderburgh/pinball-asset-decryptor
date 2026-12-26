# The American Pinball, Barrels of Fun, Chicago Gaming, Dutch Pinball and
# Pinball Brothers emulators in a container, so they run on macOS (PAD-2501).
#
# WHY A CONTAINER, AND WHY ROOT IN IT: the rigs are Linux through and through
# (mount, network and UTS namespaces, chroots, loop-mounted cards) and their
# watch.sh runs as root, which WSL gives the app on Windows without a password
# prompt. A container gives it on a Mac, as tools/spooky_emu/docker does for
# Spooky (PAD-953).
#
# ONE IMAGE FOR THE FIVE MAKERS, and it LOOKS LIKE WSLg: the screen is :0 and
# the sound server's socket is /mnt/wslg/PulseServer, the two things the rigs
# expect of Windows. So no rig script knows about the box.
#
# TWO PLATFORMS OF IT. AP, BoF, DP and PB games are Intel programs: rigbox.sh
# runs those in linux/amd64 on every Mac (Docker Desktop: Rosetta; colima: its
# own handler). Chicago Gaming's are 32-bit ARM run by qemu-arm, so they get
# the Mac's own CPU type: an Intel qemu-arm under Rosetta would be an emulator
# in an emulator. Every package here must therefore exist on arm64 too.
#
# THE BASE IS PINNED BY ITS DIGEST (PAD-2460), the same one as Spooky's: Macs
# download this image ready-made and only the layers that changed. For the same
# reason a new package goes in a RUN of its own at the end.
FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09

RUN apt-get update && apt-get install -y --no-install-recommends \
        bash coreutils procps psmisc util-linux ca-certificates curl \
        python3 gnupg tar gzip xz-utils \
        xvfb xauth x11vnc x11-utils openbox \
        libgl1 libglx-mesa0 libgl1-mesa-dri libegl1 libgles2 \
        libx11-6 libxcursor1 libxrandr2 libxi6 libxinerama1 libxss1 \
        libasound2t64 libpulse0 pulseaudio pulseaudio-utils \
        python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1 fonts-ibm-plex \
    && rm -rf /var/lib/apt/lists/*

# What these rigs use beyond Spooky's list: the cards (loop, ext4, squashfs,
# partclone), the ARM games' qemu, the compilers the rigs build mode libraries
# and small helpers with, and what the unpackers read.
RUN apt-get update && apt-get install -y --no-install-recommends \
        qemu-user-static gcc libc6-dev gcc-arm-linux-gnueabihf \
        libc6-dev-armhf-cross binutils patchelf dpkg-dev \
        mount fdisk kmod e2fsprogs squashfs-tools partclone iproute2 \
        pigz zstd bzip2 unzip cpio file rsync xxd \
        python3-numpy python3-zstandard python3-yaml python3-pil \
        ffmpeg libsdl2-2.0-0 fonts-dejavu-core locales \
        libasound2-plugins xdotool \
    && rm -rf /var/lib/apt/lists/*

# The account the games run as: the first ordinary one (uid 1000), as in
# PAD-Runtime.
RUN userdel -r ubuntu 2>/dev/null || true; \
    useradd -m -u 1000 -s /bin/bash pad

# /pad/app      the app's folder, read only: the rigs and what they borrow
# /pad/files/N  the folders holding the game files, read only
# /pad/in       copies of the Modes tab's Try it folders (rigbox.sh)
# /var/tmp      a named volume: the unpacked games, settings and high scores
ENV DISPLAY=:0 GALLIUM_DRIVER=llvmpipe
RUN mkdir -p /pad/app /pad/files /pad/in /mnt/wslg
VOLUME ["/var/tmp"]

EXPOSE 5900

COPY entrypoint.sh /pad/entrypoint.sh
ENTRYPOINT ["/bin/bash", "/pad/entrypoint.sh"]
