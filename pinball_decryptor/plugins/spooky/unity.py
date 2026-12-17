"""Unity asset extraction for Beetlejuice (and future Unity-based Spooky games).

Beetlejuice game assets (video, audio, textures) are embedded inside
Unity asset bundles. This module uses UnityPy to extract them into
loose files organized by type.

Required files in the same directory:
- resources.assets (asset index/metadata)
- resources.resource (audio + video binary data, ~1.3GB)
- resources.assets.resS (texture binary data, ~1.9GB)
- sharedassets0.assets + sharedassets0.assets.resS (more textures/sprites)
"""

import os
import shutil
import traceback

try:
    import UnityPy
    HAS_UNITYPY = True
except ImportError:
    HAS_UNITYPY = False


def _setup_fsb5():
    """Set up fsb5 with pyogg's native DLLs for Vorbis decoding.

    Monkey-patches fsb5.utils.load_lib to find libvorbis/libogg from pyogg's
    package directory, since ctypes.util.find_library doesn't find them on Windows.

    Returns True if fsb5 is ready for Vorbis decoding, False otherwise.
    """
    try:
        import fsb5.utils
    except ImportError:
        return False

    # Find pyogg's DLL directory
    pyogg_dir = None
    try:
        import pyogg
        pyogg_dir = os.path.dirname(pyogg.__file__)
    except ImportError:
        pass

    # Monkey-patch load_lib to check pyogg's directory
    if pyogg_dir:
        import ctypes
        _original_load_lib = fsb5.utils.load_lib

        def _patched_load_lib(*names):
            for name in names:
                dll_path = os.path.join(pyogg_dir, f"lib{name}.dll")
                if os.path.isfile(dll_path):
                    try:
                        return ctypes.CDLL(dll_path)
                    except OSError:
                        pass
            return _original_load_lib(*names)

        fsb5.utils.load_lib = _patched_load_lib

    # Verify Vorbis support actually works
    try:
        from fsb5 import vorbis  # noqa: F401
        return True
    except Exception:
        return False


def _decode_fsb5_audio(raw_data, name, log=None):
    """Decode FSB5 audio data using the fsb5 library.

    Args:
        raw_data: Raw FSB5 binary data.
        name: Clip name for logging.
        log: Optional log function.

    Returns:
        Tuple of (audio_bytes, extension) or (None, None) on failure.
    """
    try:
        import fsb5
        fsb = fsb5.load(raw_data)
    except Exception as e:
        if log:
            log(f"  fsb5 parse error for {name}: {e}", "warning")
        return None, None

    if not fsb.samples:
        return None, None

    sample = fsb.samples[0]
    ext = fsb.get_sample_extension()

    try:
        rebuilt = fsb.rebuild_sample(sample)
        return rebuilt, ext
    except Exception as e:
        if log:
            if not getattr(_decode_fsb5_audio, '_logged_rebuild_err', False):
                _decode_fsb5_audio._logged_rebuild_err = True
                log(f"  fsb5 rebuild error for {name}: {type(e).__name__}: {e}", "warning")
                for line in traceback.format_exc().splitlines()[-4:]:
                    log(f"    {line}", "warning")
        return None, None


def check_unitypy():
    """Check if UnityPy is available."""
    return HAS_UNITYPY


def extract_unity_assets(data_dir, output_dir, progress_cb=None, log_cb=None):
    """Extract video, audio, and texture assets from Unity data files.

    Args:
        data_dir: Directory containing Unity .assets and companion files.
        output_dir: Directory to write extracted assets into subfolders
                    (video/, audio/, textures/).
        progress_cb: Optional callback(files_done, total_files, current_name).
        log_cb: Optional callback(text, level) for logging.

    Returns:
        List of extracted file paths (relative to output_dir).
    """
    if not HAS_UNITYPY:
        raise ImportError(
            "UnityPy is required for Beetlejuice asset extraction. "
            "Install it with: pip install UnityPy")

    def log(text, level="info"):
        if log_cb:
            log_cb(text, level)

    # Set up fsb5 + pyogg for audio decoding
    has_fsb5 = _setup_fsb5()
    if has_fsb5:
        log("Using fsb5 library for audio decoding")
    else:
        log("fsb5 not available - audio will use UnityPy (may need FMOD)", "warning")

    # Find all .assets files
    assets_files = []
    for f in os.listdir(data_dir):
        if f.endswith(".assets") and not f.endswith(".resS"):
            assets_files.append(os.path.join(data_dir, f))

    if not assets_files:
        raise FileNotFoundError(f"No Unity .assets files found in {data_dir}")

    log(f"Found {len(assets_files)} asset files")

    # Create output subdirectories
    video_dir = os.path.join(output_dir, "video")
    audio_dir = os.path.join(output_dir, "audio")
    texture_dir = os.path.join(output_dir, "textures")
    os.makedirs(video_dir, exist_ok=True)
    os.makedirs(audio_dir, exist_ok=True)
    os.makedirs(texture_dir, exist_ok=True)

    # First pass: count extractable objects
    total_objects = 0
    for asset_file in assets_files:
        env = UnityPy.load(asset_file)
        for obj in env.objects:
            if obj.type.name in ("VideoClip", "AudioClip", "Texture2D"):
                total_objects += 1

    log(f"Found {total_objects} extractable assets (video/audio/texture)")

    # Second pass: extract
    extracted = []
    count = 0
    audio_ok = 0
    audio_fail = 0

    textures = {}
    texture_names = set()
    texture_fail = 0
    for asset_file in assets_files:
        env = UnityPy.load(asset_file)
        asset_basename = os.path.basename(asset_file)
        log(f"Processing {asset_basename}...")

        for obj in env.objects:
            if obj.type.name == "VideoClip":
                try:
                    data = obj.read()
                    name = data.m_Name
                    ext_res = data.m_ExternalResources

                    if ext_res and ext_res.m_Size > 0:
                        # Read video data from companion resource file
                        res_path = os.path.join(data_dir, ext_res.m_Source)
                        if not os.path.isfile(res_path):
                            log(f"  Skip {name}: missing {ext_res.m_Source}", "warning")
                            continue

                        with open(res_path, "rb") as f:
                            f.seek(ext_res.m_Offset)
                            vdata = f.read(ext_res.m_Size)

                        # Use original extension or .webm
                        orig_ext = os.path.splitext(
                            data.m_OriginalPath)[1] if data.m_OriginalPath else ".webm"

                        # Preserve subdirectory from original path
                        rel_path = _make_video_path(data.m_OriginalPath, name, orig_ext)
                        out_path = os.path.join(video_dir, rel_path)
                        os.makedirs(os.path.dirname(out_path), exist_ok=True)

                        with open(out_path, "wb") as f:
                            f.write(vdata)

                        rel = os.path.relpath(out_path, output_dir)
                        extracted.append(rel)
                        count += 1
                        if progress_cb:
                            progress_cb(count, total_objects, f"video/{rel_path}")
                except Exception as e:
                    log(f"  Error extracting video {getattr(data, 'm_Name', '?')}: {e}", "warning")

            elif obj.type.name == "AudioClip":
                try:
                    data = obj.read()
                    name = data.m_Name
                    wrote = False

                    # Strategy 1: Use fsb5 to decode raw FSB5 data directly
                    if has_fsb5 and not wrote:
                        res = data.m_Resource
                        if res and res.m_Size > 0 and res.m_Source:
                            res_path = os.path.join(data_dir, res.m_Source)
                            if os.path.isfile(res_path):
                                with open(res_path, "rb") as rf:
                                    rf.seek(res.m_Offset)
                                    raw = rf.read(res.m_Size)
                                audio_bytes, ext = _decode_fsb5_audio(raw, name, log)
                                if audio_bytes:
                                    out_path = os.path.join(audio_dir, f"{name}.{ext}")
                                    with open(out_path, "wb") as wf:
                                        wf.write(audio_bytes)
                                    rel = os.path.relpath(out_path, output_dir)
                                    extracted.append(rel)
                                    wrote = True
                                    audio_ok += 1

                    # Strategy 2: Try UnityPy's data.samples (needs FMOD)
                    if not wrote:
                        try:
                            samples = data.samples
                            if samples:
                                for sample_name, sample_data in samples.items():
                                    _, dot_ext = os.path.splitext(sample_name)
                                    ext = dot_ext.lstrip(".") if dot_ext else "wav"
                                    out_path = os.path.join(audio_dir, f"{name}.{ext}")
                                    with open(out_path, "wb") as f:
                                        f.write(sample_data)
                                    rel = os.path.relpath(out_path, output_dir)
                                    extracted.append(rel)
                                    wrote = True
                                    audio_ok += 1
                                    break
                        except Exception:
                            pass

                    # Strategy 3: Save raw FSB5 data
                    if not wrote:
                        res = data.m_Resource
                        if res and res.m_Size > 0 and res.m_Source:
                            res_path = os.path.join(data_dir, res.m_Source)
                            if os.path.isfile(res_path):
                                with open(res_path, "rb") as rf:
                                    rf.seek(res.m_Offset)
                                    raw = rf.read(res.m_Size)
                                out_path = os.path.join(audio_dir, f"{name}.fsb")
                                with open(out_path, "wb") as wf:
                                    wf.write(raw)
                                rel = os.path.relpath(out_path, output_dir)
                                extracted.append(rel)
                                wrote = True
                                audio_fail += 1

                    if not wrote:
                        audio_fail += 1

                    count += 1
                    if progress_cb:
                        progress_cb(count, total_objects, f"audio/{name}")
                except Exception as e:
                    clip_name = getattr(data, 'm_Name', '?') if 'data' in dir() else '?'
                    log(f"  Error extracting audio {clip_name}: {type(e).__name__}: {e}", "warning")
                    count += 1
                    audio_fail += 1

            elif obj.type.name == "Texture2D":
                try:
                    data = obj.read()
                    name = data.m_Name
                    if data.m_Width > 0 and data.m_Height > 0:
                        img = data.image
                        # PAD-2158: a name another texture already took
                        # gets the object's id too, and the record says
                        # where each picture goes back at Write
                        fname = _texture_file_name(name, obj.path_id,
                                                   texture_names)
                        out_path = os.path.join(texture_dir, fname)
                        img.save(out_path)
                        textures[fname] = {"assets": asset_basename,
                                           "path_id": obj.path_id}

                        rel = os.path.relpath(out_path, output_dir)
                        extracted.append(rel)
                    count += 1
                    if progress_cb:
                        progress_cb(count, total_objects, f"textures/{name}")
                except Exception as e:
                    count += 1
                    # PAD-2158: say so once, so a missing decoder (UnityPy's
                    # export package needs fmod_toolkit) isn't silent
                    texture_fail += 1
                    if texture_fail == 1:
                        log(f"  A picture could not be saved: "
                            f"{type(e).__name__}: {e}", "warning")

    if textures:
        _save_texture_record(output_dir, textures)
    if texture_fail:
        log(f"Pictures: {texture_fail} could not be saved", "warning")

    if audio_ok > 0 or audio_fail > 0:
        log(f"Audio: {audio_ok} decoded, {audio_fail} saved as raw FSB5", "success" if audio_fail == 0 else "warning")
    log(f"Extracted {len(extracted)} assets total", "success")

    # Clean up empty subdirectories (and parent) if nothing was extracted
    for d in (video_dir, audio_dir, texture_dir):
        try:
            os.rmdir(d)  # only removes if empty
        except OSError:
            pass
    try:
        os.rmdir(output_dir)  # only removes if empty
    except OSError:
        pass

    return extracted


# ---------------------------------------------------------------------------
# Pictures back into the game (PAD-2158)
# ---------------------------------------------------------------------------
#
# Extract writes each Texture2D as _extracted_assets/textures/<name>.png and
# records where it came from (TEXTURE_RECORD: file name -> the .assets file
# and the object's path id).  The Images tab edits those PNGs; Write puts
# every one that differs from the extract back into its texture with UnityPy
# (re-encoded in the texture's own format, mipmaps rebuilt) and saves the
# .assets file in the game tree, which Write then packs as usual.  Each
# .assets file is rebuilt from its pristine copy under .orig/ every time, so
# a picture put back to stock leaves the game file stock too.

TEXTURES_DIR = "textures"
TEXTURE_RECORD = ".unity_textures.json"


def _texture_file_name(name, path_id, taken):
    """``<name>.png``, or ``<name>~<path id>.png`` when another texture of
    the same name came first; *taken* collects the names given out."""
    safe = "".join("_" if c in '<>:"/\\|?*' or ord(c) < 32 else c
                   for c in (name or "texture")).strip() or "texture"
    fname = f"{safe}.png"
    if fname.lower() in taken:
        fname = f"{safe}~{path_id}.png"
    taken.add(fname.lower())
    return fname


def _save_texture_record(output_dir, textures):
    import json
    with open(os.path.join(output_dir, TEXTURE_RECORD), "w",
              encoding="utf-8") as f:
        json.dump({"version": 1, "textures": textures}, f, indent=1,
                  sort_keys=True)


def texture_record(extracted_dir, data_dir, log_cb=None):
    """{png file name: {"assets", "path_id"}} for the project's exported
    textures.  A project extracted before the record existed gets it built
    now, the way that extract named its files: one PNG per name, the last
    texture of that name in the walk."""
    import json
    path = os.path.join(extracted_dir, TEXTURE_RECORD)
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)["textures"]
    except (OSError, ValueError, KeyError):
        pass
    if not HAS_UNITYPY or not os.path.isdir(data_dir):
        return {}
    if log_cb:
        log_cb("Finding where each exported picture came from "
               "(once for this project)...", "info")
    textures = {}
    for f in os.listdir(data_dir):
        if not f.endswith(".assets"):
            continue
        env = UnityPy.load(os.path.join(data_dir, f))
        for obj in env.objects:
            if obj.type.name != "Texture2D":
                continue
            try:
                data = obj.read()
            except Exception:
                continue
            if data.m_Width > 0 and data.m_Height > 0:
                textures[f"{data.m_Name}.png"] = {"assets": f,
                                                  "path_id": obj.path_id}
    if textures:
        _save_texture_record(extracted_dir, textures)
    return textures


def apply_texture_edits(project, data_dir, edited, log_cb=None,
                        rebuilt=None):
    """Put the edited exported PNGs back into the game's .assets files.

    *edited*: PNG file names under ``_extracted_assets/textures`` whose
    bytes differ from the extract (all of them, not only the ones changed
    since the last Write).  Every .assets file one of them lives in, and
    every one an earlier Write changed, is rebuilt from its pristine copy.
    Returns the number of textures written; raises on a picture that
    cannot go back.  *rebuilt* (a set) gets the rel path of every file put
    back, for the Text tab's step after this one (unity_text)."""
    from ...core import staged_originals
    from ...core.checksums import read_checksums
    from PIL import Image

    def log(msg, level="info"):
        if log_cb:
            log_cb(msg, level)

    extracted = os.path.join(project, "_extracted_assets")
    record = texture_record(extracted, data_dir, log_cb) if edited else {}
    by_assets = {}
    for fname in edited:
        where = record.get(fname)
        if where is None:
            raise ValueError(f"{fname}: not a texture this game's files "
                             f"hold (re-extract the project)")
        by_assets.setdefault(where["assets"], []).append(
            (fname, int(where["path_id"])))
    data_rel = os.path.relpath(data_dir, project).replace(os.sep, "/")
    snapped = {r.rsplit("/", 1)[-1] for r in
               staged_originals.snapshot_rels(project)
               if r.startswith(data_rel + "/") and r.endswith(".assets")}
    baseline = read_checksums(project)
    written = 0
    for assets in sorted(set(by_assets) | snapped):
        rel = f"{data_rel}/{assets}"
        live = os.path.join(data_dir, assets)
        pristine = staged_originals.snapshot_path(project, rel)
        if pristine is None:
            staged_originals.snapshot(project, rel, baseline.get(rel))
            pristine = staged_originals.snapshot_path(project, rel)
            if pristine is None:
                raise ValueError(f"{assets} has changed since the extract "
                                 f"and no copy of the original is kept")
        shutil.copy2(pristine, live)
        if rebuilt is not None:
            rebuilt.add(rel)
        edits = by_assets.get(assets)
        if not edits:
            log(f"  {assets}: back to the original")
            continue
        env = UnityPy.load(live)
        objects = {o.path_id: o for o in env.objects}
        sf = None
        for fname, path_id in edits:
            obj = objects.get(path_id)
            if obj is None or obj.type.name != "Texture2D":
                raise ValueError(f"{fname}: texture {path_id} is not in "
                                 f"{assets}")
            sf = obj.assets_file
            tex = obj.read()
            with Image.open(os.path.join(extracted, TEXTURES_DIR,
                                         fname)) as im:
                im.load()
                if im.size != (tex.m_Width, tex.m_Height):
                    im = im.resize((tex.m_Width, tex.m_Height),
                                   Image.LANCZOS)
                tex.set_image(im, mipmap_count=max(1, tex.m_MipCount or 1))
            tex.save()
            written += 1
        data = sf.save()
        with open(live, "wb") as f:
            f.write(data)
        log(f"  {assets}: {len(edits)} picture(s) put back", "success")
    return written


def _make_video_path(original_path, name, ext):
    """Create a relative path for video files preserving original subdirs."""
    if original_path:
        # Original path like "Assets/Resources/video/ghosts/feet_0_intro.webm"
        # Extract the subpath after "video/"
        parts = original_path.replace("\\", "/").split("/")
        try:
            vid_idx = parts.index("video")
            subpath = "/".join(parts[vid_idx + 1:])
            return subpath
        except ValueError:
            pass
        # Try after "Resources/"
        try:
            res_idx = parts.index("Resources")
            subpath = "/".join(parts[res_idx + 1:])
            return subpath
        except ValueError:
            pass
    return f"{name}{ext}"
