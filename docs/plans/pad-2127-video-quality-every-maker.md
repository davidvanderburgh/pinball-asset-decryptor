# PAD-2127: video quality report and source search on every maker

## Goal

"Check card…" (quality report) and "Best quality…" (source search) worked on
Stern Spike 2 / Spike 3 only. Offer both on JJP, Spooky, Pinball Brothers,
Barrels of Fun, Dutch Pinball and American Pinball, with real results on a
real image of each.

## Design

- `core/image_videos.py` is the generic path. The maker's `extract_videos`
  lays the clips out in a scratch folder the way its Extract does. Slots come
  from `scan_video_slots` with the maker's slot dirs and extensions. MP4 clips
  are measured by `video_quality.quality_of_file`. Other containers go through
  ffprobe, with a trailing Matroska Void (PAD's own padding) left out of the
  bitrate.
- The registry's default `video_quality`, `find_video_sources` and
  `extract_videos` use that path. Stern keeps its own.
- Videos-only extracts, so a check doesn't unpack a whole image:
  - AP: `AesPkgReader` gives random access into the AES pkg, so the zip is
    read in place.
  - Spooky: the zip/tar extractors take an `only` filter. AES pkgs are read
    in place.
  - PB: `.iso` goes through the super image. `.upd` is a streamed tar.
  - JJP: the in-WSL decrypt script filters entries by video extension and
    skips checksums (`videos_only`).
  - BoF: the PCK is unpacked, but the audio / texture / font conversion and
    the checksums are skipped (`videos_only`). The clips are plain .ogv
    entries.
  - DP: the full Extract is the fallback.
- Source search compares the built and stock extracts (size, then SHA-1), then
  runs `source_match.find_sources` on the clips that differ.
- Web UI words come from `video_best.image_words(mfr)`. Stern says "card".
  The other makers say "image" and get their own file filter.

## Decisions

- Every codec is judged against the same 0.03 bits-per-pixel bar.
- JJP pins each clip's byte size, so its Best quality tick is hidden. Only the
  source search is offered there ("Find source files…"). Apply assigns the
  files and doesn't turn on best quality.
- Spooky DOM (.VID DMD frames) and Looney (clips inside the Godot PCK) report
  0 clips. The Video tab doesn't list those as slots either.

## Proof

- Quality check on a real image of each maker (clips, below the bar, time):
  - AP Hot Wheels pkg: 460, 16, 1.5 min.
  - Spooky Rick and Morty pkg: 288, 0, 1.5 min.
  - PB pbap141 (ABBA): 314, 1, 16 min.
  - DP Alice in Wonderland 1.05: 395, 24, 48 min (a full Extract, then the
    check itself. The Extract alone took under 2 min when PAD-2662 timed it,
    so the rest was the check or a slow drive).
  - JJP Godfather 2.03 ISO: 950, 37, 31 min (most of it copying the ISO's
    filesystem out).
  - BoF Dune .fun: 297, 10, 4.5 min.
- Since PAD-2453 the check reads only the clips, with the same rows. On the
  same PC and images, before and after:
  - PB Alien ISO: 453 clips, 308 s, now 5 s. PB pbap141: 5.5 s, now 5 s.
  - DP Alice: 44 s, now 20 s. DP Lebowski ZIP: 196 clips, 32 s, now 5 s.
  - JJP Godfather: 120 s, now 81 s the first time; 70 s, now 29 s with the
    unpacked game kept from an earlier run.
- PAD-2662 timed the Alice 1.05 Extract itself, stage by stage, on the same PC.
  The image was on the NVMe drive, two runs each way in turn:
  - Before: 54 s and 49 s to get the files out (partition copy, `.zst` copy,
    rebuilt disk, 7-Zip copy), then 32 s and 34 s for the 165 ProRes clips one
    at a time. 86 s and 83 s together.
  - After: 33 s and 35 s (17 to 19 s unpacking, the rest copying 6.9 GB), then
    14 s for the clips. 48 s and 49 s together.
  - The same 763 files, byte for byte, before and after the conversion.
  - From a hard drive the drive's own speed sets the time of the first part.
- AP source search on a real AES pkg with two replaced clips: both found,
  sure, score 1.00.
- Shots in `work/artifacts/PAD-2127`.
- Tests: `tests/test_pad2127_image_videos.py`.
