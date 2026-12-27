"""The head of a sound in the DCS format (:mod:`.dcs95`), apart from the codec so
that finding the chips needs no numpy: the emulator's rig does it under a plain
Linux python3."""

RATE = 31250
FRAME = 240             # samples a frame adds
HEADER = 18             # frame count and stream header


def frames_of(data, at=0):
    return data[at] << 8 | data[at + 1]
