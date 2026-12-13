# Packs without the movie in them (PAD-2080)

## Ask

HighVoltage (Pinside, the PAD thread): a mod built from a film or an album means sharing someone else's
footage and music. Instead, share a recipe: what was cut from where and how it was converted, so each owner
runs it on their own copy (their DVD rip) and gets the same files.

## What it does

A third tick on the Mod Pack tab, **Leave out clips from movies and music** (off by default).

* **Export** asks for the folder with the films and songs the clips came from (the modder's *sources*).
  After the pack is written as usual (a plain pack or a whole shared game), every video, sound and picture
  in it, and in any zip inside it, is looked for in those sources: whole, or as a stretch of a longer
  file. Each one found is replaced by a recipe entry in `.own_media.json`. The entry holds which source
  (name, size, length), where in it, the file's format, its sha1 and a fingerprint. Files not found (the
  modder's own art, sounds, a see-through cut-out) stay in the pack.
* **Import** of such a pack names the films and songs it needs and asks for the folder with the owner's
  copies. Each entry is searched for in every file there and cut out. It is then converted to the format
  the pack's file had: video through `transcode_video_to` (slot size, fps, codec, length), sound cut and
  encoded to the ext, rate, channels and sample format with a gain matching the original's loudness, and
  pictures cropped to the picture inside any bars and resized. The pack is then imported as usual. Entries
  not found are dropped from the mod pack's manifest and named in the log and in a warning.
  An owner with the identical file (same sha1) gets it copied as is.

## Why fingerprints, not timecodes

Two rips of a film differ in size, codec, frame rate, black bars and where they start (studio logos, a
different cut). A timecode in the modder's rip is not the same moment in the owner's. So each entry
carries a fingerprint and is searched for. Fingerprints cannot be played or shown:

* video: 10 fps, the picture inside the bars (`content_rect`, from 24 sample frames) at 9x9 grey,
  128 bits per frame (horizontal and vertical difference hash). Frames with no contrast are masked.
  The first second is also kept at the clip's own frame rate, to place the cut on the right frame.
* sound: 50 fps Haitsma-Kalker bits over `original_match`'s 20 bands (19 bits per frame). Silence is
  masked.
* pictures: one 128-bit frame hash, matched against picture files or against any video frame.

Search: pieces of the bits (four 16-bit pieces for video, a 10 and a 9 bit piece for sound) are looked up
in a sorted index of the library's bits. Each hit votes for a start offset, and the top offsets (plus or
minus one) are scored by the share of differing bits. Limits are 20% for video and 30% for sound;
unrelated stretches score about 48%. Library fingerprints are cached by path, size and mtime under
`%LOCALAPPDATA%\pinball_decryptor\own_media` (`PAD_OWN_MEDIA_CACHE` overrides).

## Measured (tests/test_own_media.py)

On a made-up film ripped twice (the modder's rip has bars, h264 and 24 fps and starts 3.2 s in; the owner's
has no bars, is HEVC, 25 fps and 854x364, with vorbis at 44.1 kHz):

* clips are found at +3.2 s within a frame, with 5.4-6.6% of bits differing;
* sounds are found with 0.4-13% differing;
* a still is matched to a video frame with 3-6 of 128 bits differing;
* own art, an own sine sound and an own test clip are not found.

## Measured on a real film

1917 (2019), a 2 h 1080p h264 rip with 5.1 ac3, was the modder's source. The owner's copy was a
different 10-minute cut of it: 720p HEVC at 25 fps with bars and stereo AAC at 44.1 kHz. A pack held a
1360x768 30 fps h264 clip with bars, a 640x266 VP9 clip, a 44.1 kHz stereo wav line and an 800x332 png
still. All four were left out (2.29 MB pack to 2.9 KB), and all four were made again from the owner's copy
in 10.7 s, in the pack's own formats and sizes. Each rebuilt file matched its original with 2-9% of bits
differing (4 of 128 for the still). Reading the whole 2 h film took 79 s the first time and 3 s from the
cache.

## Edited after the cut (PAD-2086)

A clip with a caption, a colour grade, a new speed, or a line with music mixed under it is still found
in the film: the fingerprints are built to ignore exactly those changes. Its recipe would give back the
plain cut and lose the edit. So export rebuilds every found file from the modder's own source, the way
import will, and compares the result with the pack's file (colour frames at 192x108 inside the bars,
9x8 blocks, a pixel moved when it is 40 levels outside its 3x3 neighbourhood; sound bands 6 dB off
after matching the gain). A file that does not come back alike stays in the pack and the export
message says so. On 1917: six plain cuts left out; caption, greyscale, half speed, echo and music
under kept. Mirrored, a small corner logo, a mild grade, a pitch or tempo change are not found at all
and stay in the pack anyway.

## Not done

* Post #568 (running Fall of the Empire on an original Star Wars machine) is a port of a whole game
  program across hardware generations, not media. Answered in the reply, not built.
* No cut-from-a-long-source editor on the Replace tabs. Modders still cut clips themselves; the pack finds
  where they came from.
