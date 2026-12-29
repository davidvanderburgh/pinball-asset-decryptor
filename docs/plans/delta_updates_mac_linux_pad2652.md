# Delta updates on macOS and Linux (PAD-2652)

Windows updates fetch only the files that changed (`delta_updates_pad1519.md`).
Here is the same for the other two, which needed another way: a Mac app is a
disk image holding one signed bundle, a Linux app is one AppImage, and in both
all of the app's Python code sits in a single 35 MB executable, so "the files
that changed" always includes that one.

## How

Files are cut into pieces at places their own bytes choose
(`installer/make_delta_bundle.py`, `cut`), so a line added early in a file
leaves the pieces after it alone. **The cutter's table and sizes must never
change:** another way of cutting matches no earlier piece, and everyone's next
update is a whole download.

Each release attaches a file list, `<download>.delta.json.gz` (0.6 MB on
Linux, 1.1 MB on a Mac). The running copy reads the new version's list and its
own version's, which says where its own pieces are
(`core/update_delta_bundle.py`).

- **Linux:** the new AppImage is written beside the running one from the
  running one's pieces. The rest are HTTP ranges of the new AppImage itself,
  so there is no pack. The AppImage is packed so a small change stays small
  (`installer/pack_appimage.sh`): no fragments, and the executable, the
  translations and `base_library.zip` uncompressed. That makes it 1.7% bigger.
- **Mac:** the new `.app` is built beside the running one. Pieces no earlier
  release has are in `<download>.delta.pack`, as on Windows. The signature is
  ad hoc and lives inside the files, so the same bytes, links and modes are
  the same signed app. `codesign --verify --deep` is run on it anyway.

What is trusted is the SHA-256 GitHub publishes for the list, then the one of
the whole AppImage, or of every file in the app. Anything missing, wrong or
more than 60% changed means the whole download, as before, with one log line
saying why.

## Measured

Real releases, repacked and served from this PC as GitHub would (a redirect,
120 ms a request, 100 Mbit/s). Fetched includes the lists.

| | whole download | fetched | time | result |
|---|---|---|---|---|
| Linux v2.108.0 to v2.109.0 (9 files changed) | 582 MB | 2.5 MB | 1.9 s | same SHA-256, `--check-bundle` passes |
| Linux v2.111.0 to v2.112.0 (89 files) | 582 MB | 6.3 MB | 2.6 s | same SHA-256, `--check-bundle` passes |
| Mac v2.189.1 to v2.190.0 (23 files) | 284 MB | 3.1 MB | 7.6 s | same 6,637 files, links and modes |

The Mac row was run on a Windows PC under WSL. No Mac was at hand, so the
time on one, and `codesign` and the launch, are not measured here. The
release's `check-delta-macos` job rebuilds the update on a real Mac, runs
`codesign` and the app's own self-check, and takes the list off the release
if that fails.

## Linux releases had stopped

The glibc check in `build_linux.sh` failed every Linux build after v2.112.0.
It read Pedretti's ARM `libm` (emulator data, never loaded by the app) as one
of ours. `installer/check_glibc.sh` now looks only at files for the app's own
processor.

## Know this

- The first update after this ships is still a whole download: the new code
  has to be in the running copy, and its version needs a list.
- The first Mac release uploads a pack of everything, about 290 MB per chip,
  once. The one after was 0.8 MB.
- With "Download and install updates in the background" off, Install update
  downloads the whole app, as on Windows.
