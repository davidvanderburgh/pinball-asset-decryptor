# GPU encoding for the clips a build makes (PAD-2279)

The converted clips that go on a card were always encoded by libx264. With
**Use graphics card** ticked on the Video tab, an NVIDIA card makes the H.264
ones. Off by default; the setting is this PC's, not the project's.

## Why it is off by default

The emulator decodes clips with the PC's own ffmpeg, not with the machine's
video chip, so it cannot prove that the chip takes the card's clips. Turn it on
by default once clips made this way have played on a real machine.

## What it covers (`core/build_encoder.py`)

Every conversion goes through `core.video.transcode_video_to`, so it is the
same for every maker with a Video tab. The processor still makes:

- VP8, VP9, Theora, ProRes, raw frames and clips with transparency (NVIDIA has
  no usable encoder for them);
- slots with a key frame every 8 frames or fewer, and clips squeezed into a
  byte budget (the card measurably lost quality on both);
- slots whose profile, level or rate is unknown;
- any clip the card fails on, or makes above the slot's profile or level.

AMD measured slower than libx264. Quick Sync and Apple cannot be measured here,
so neither is used.

**Level.** Stern's TMNT clips are 1360x768 Constrained Baseline marked level
3.0, too big for that level. NVENC refuses `-level 3.0` at that size. So the
card gets `-dpb_size` (the frames the level allows) and the level is written
into the header with `h264_metadata`, as an integer (30, not 3.0). The header
then matches Stern's: profile, level, one reference, one held frame, CAVLC.

**Caches.** Each clip the card makes is signed inside its video stream, as
libx264 signs its own. Whatever records a conversion reads the mark back, also
for clips converted before the build asks (`core/convert_ahead.py`). Ticking the
option remakes nothing; unticking it makes the next Write convert those clips
again.

`PAD_BUILD_ENCODER` = `nvenc` / `x264` overrides the setting.

## Measurements

RTX 5090, 16 threads, ffmpeg 8.1.2. A real TMNT LE 1.59 retheme, all 298
clips, through `video_slots.stage_replacements` (six at a time), each slot held
to the shape and rate of Stern's own clip. The card made 286; 12 have a key
frame every 4 and stayed on the processor. VMAF against the source, every third
frame. The PC was in use, so times wander.

| | processor | graphics card |
|---|---|---|
| Normal, time | 134 s, 132 s | 75 s, 89 s |
| Normal, size | 671 MB | 675 MB |
| Normal, mean VMAF | 92.1 | 93.6 |
| Normal, worst clip | 73.0 | 71.4 |
| Best quality, time (once each) | 161 s | 69 s |
| Best quality, size | 1392 MB | 1486 MB |
| Best quality, mean VMAF | 96.5 | 97.3 |

The Best quality times were taken while another job was copying a card image,
so read them as "about half".

Normal: the card did better on 276 clips and more than one point worse on
three (-4.7, -3.7, -1.0). Best quality: none more than 0.2 worse. No clip had a
different shape from its slot, and none went above its level.
