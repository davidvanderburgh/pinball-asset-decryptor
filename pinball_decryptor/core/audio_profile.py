"""Profile vs stock (Audio tab, More menu): every sound of a project measured, and each replaced one
compared with the sound it replaced.

Moved out of the Stern engine for PAD-2486 so every maker with Replace Audio has it. A report is one
CSV row per sound: how long it is, its levels, how fast it starts and stops, how bright it is, and
plain-language flags where a replacement stands apart from its stock sound - the things that made a
replacement click or stick out on a real machine. The stock sound is the project's own snapshot of
it (core.staged_originals), or, for a sound replaced without one, the middle of the project's
untouched sounds."""

import csv
import math
import os
import statistics
import subprocess
import wave
from concurrent.futures import ThreadPoolExecutor

CSV_NAME = "audio_profile.csv"
FIELDS = ["dur_s", "peak_dbfs", "rms_dbfs", "dc_counts", "lead5_ms", "lead50_ms", "tail5_ms",
          "centroid_hz", "pct_gt4k", "pct_gt8k"]
#: samples per spectrum: a longer sound's is the sum of its blocks'
_BLOCK = 2 ** 21
_RATE = 44100


def offered(mfr):
    """Whether *mfr*'s Audio tab has the report: every maker whose sounds can be replaced."""
    return bool(getattr(mfr.capabilities, "replace_audio", False))


def load(path):
    """``(mono samples at 16-bit scale, their rate)`` of the sound file *path*: a plain 16-bit WAV
    read as it is, anything else (Ogg, 24-bit, ADPCM) through ffmpeg."""
    import numpy as np
    try:
        with wave.open(path, "rb") as w:
            if w.getsampwidth() == 2:
                ch, rate = w.getnchannels(), w.getframerate()
                a = np.frombuffer(w.readframes(w.getnframes()), "<i2")
                a = a[:len(a) // ch * ch].reshape(-1, ch)
                return (a[:, 0] if ch == 1 else a[:, :2].mean(1)), rate
    except (wave.Error, EOFError):
        pass
    from .audio import _CREATE_FLAGS, find_ffmpeg
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("ffmpeg is needed to read it")
    r = subprocess.run([ffmpeg, "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(_RATE),
                        "-f", "s16le", "-"], capture_output=True, timeout=600,
                       creationflags=_CREATE_FLAGS)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg could not read it")
    return np.frombuffer(r.stdout[:len(r.stdout) // 2 * 2], "<i2"), _RATE


def profile(samples, rate=_RATE):
    """The measurements (:data:`FIELDS`) of mono *samples* at 16-bit scale, or None when empty."""
    import numpy as np
    x = np.asarray(samples, np.float64)
    n = len(x)
    if n == 0:
        return None
    peak = float(np.abs(x).max())
    rms = float(np.sqrt((x ** 2).mean()))
    per_ms = rate / 1000.0

    def dbfs(v):
        return -120.0 if v <= 0 else 20.0 * math.log10(v / 32768.0)

    def edges(frac):
        """How long after the start, and before the end, it is above *frac* of its peak (ms)."""
        i = np.flatnonzero(np.abs(x) >= frac * peak)
        return (i[0] / per_ms, (n - 1 - i[-1]) / per_ms) if len(i) else (-1.0, -1.0)

    size = min(n, _BLOCK)
    power = 0.0
    for at in range(0, n - size + 1, size):
        power = power + np.abs(np.fft.rfft(x[at:at + size] * np.hanning(size))) ** 2
    freq = np.fft.rfftfreq(size, 1.0 / rate)
    total = max(float(power.sum()), 1e-9)
    lead5, tail5 = edges(0.05)
    return {
        "dur_s": round(n / float(rate), 4),
        "peak_dbfs": round(dbfs(peak), 1),
        "rms_dbfs": round(dbfs(rms), 1),
        "dc_counts": int(round(float(x.mean()))),
        "lead5_ms": round(lead5, 1),
        "lead50_ms": round(edges(0.50)[0], 1),
        "tail5_ms": round(tail5, 1),
        "centroid_hz": int((power * freq).sum() / total),
        "pct_gt4k": round(float(power[freq > 4000].sum()) / total * 100.0, 1),
        "pct_gt8k": round(float(power[freq > 8000].sum()) / total * 100.0, 1),
    }


def flags(rep, ref):
    """What sets the replacement profile *rep* apart from its stock profile *ref*, in words."""
    out = []
    if ref["lead5_ms"] >= 0 and rep["lead5_ms"] >= 0:
        if rep["lead5_ms"] < 10.0 and ref["lead5_ms"] - rep["lead5_ms"] > 10.0:
            out.append("starts much hotter than stock (lead-in %.0fms vs %.0fms)"
                       % (rep["lead5_ms"], ref["lead5_ms"]))
    if rep["centroid_hz"] > max(2 * ref["centroid_hz"], 1500):
        out.append("much brighter than stock (centroid %dHz vs %dHz)"
                   % (rep["centroid_hz"], ref["centroid_hz"]))
    if rep["pct_gt8k"] > ref["pct_gt8k"] + 5.0:
        out.append("treble-heavy vs stock (%.1f%% vs %.1f%% above 8kHz)"
                   % (rep["pct_gt8k"], ref["pct_gt8k"]))
    if rep["peak_dbfs"] > ref["peak_dbfs"] + 6.0:
        out.append("much hotter peak than stock (%.1f vs %.1f dBFS)"
                   % (rep["peak_dbfs"], ref["peak_dbfs"]))
    if abs(rep["dc_counts"]) > 100:
        out.append("carries a DC offset (%+d counts)" % rep["dc_counts"])
    return out


def slot_items(assets_dir, slots):
    """:func:`report`'s items for the Audio tab's *slots*. A sound counts as replaced when its bytes
    are not the ones the extract recorded; one the extract never recorded, when it has a snapshot."""
    from . import hashcache, staged_originals
    from .checksums import read_checksums
    baseline = read_checksums(assets_dir)
    cache = hashcache.load(assets_dir)
    out = []
    for s in slots:
        rel = s.rel_path.replace("\\", "/")
        snap = staged_originals.snapshot_path(assets_dir, rel)
        base = baseline.get(rel)
        changed = (hashcache.md5_for(s.abs_path, rel, cache) != base) if base else bool(snap)
        out.append({"key": "", "name": rel, "file": rel, "path": s.abs_path, "changed": changed,
                    "snap": snap if changed else None})
    hashcache.save(assets_dir, cache)
    return out


def report(assets_dir, items, log, progress=None, read=load):
    """Measure *items* (``{"key", "name", "file", "path", "changed", "snap"}``: the CSV's idx, the
    log's name, the CSV's file, the file, whether it is replaced and its stock snapshot) and write
    ``audio_profile.csv`` into *assets_dir*. *read* is ``path -> (samples, rate)``. Returns
    ``(csv_path, sounds, replaced, flagged)``."""
    def _one(it):
        try:
            prof = profile(*read(it["path"]))
        except Exception as e:                          # noqa: BLE001 - one bad file, one line
            return None, None, str(e) or type(e).__name__
        ref = None
        if it["snap"]:
            try:
                ref = profile(*read(it["snap"]))
            except Exception:                           # noqa: BLE001 - the median stands in
                ref = None
        return prof, ref, ""

    rows, stock = [], []
    with ThreadPoolExecutor(max_workers=4) as ex:
        for i, (it, (prof, ref, err)) in enumerate(zip(items, ex.map(_one, items))):
            if progress:
                progress(i, len(items), os.path.basename(it["path"]))
            if err:
                log("%s: could not profile (%s)" % (it["name"], err), "warning")
            if prof is None:
                continue
            if not it["changed"]:
                stock.append(prof)
            rows.append((it, prof, ref))
    middle = {k: statistics.median(p[k] for p in stock) for k in FIELDS} if stock else None

    csv_path = os.path.join(assets_dir, CSV_NAME)
    flagged = 0
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["idx", "file", "status"] + FIELDS + ["stock_" + k for k in FIELDS] + ["flags"])
        for it, prof, ref in rows:
            against = (ref or middle) if it["changed"] else None
            found = flags(prof, against) if against else []
            if found:
                flagged += 1
                log("%s: %s" % (it["name"], "; ".join(found)), "warning")
            w.writerow([it["key"], it["file"], "replaced" if it["changed"] else "stock"]
                       + [prof[k] for k in FIELDS] + [(ref or {}).get(k, "") for k in FIELDS]
                       + ["; ".join(found)])
    replaced = sum(1 for it, _p, _r in rows if it["changed"])
    log("Audio profile written: %s (%d sounds, %d replaced, %d flagged)."
        % (csv_path, len(rows), replaced, flagged), "success" if not flagged else "warning")
    return csv_path, len(rows), replaced, flagged


def run(mfr, assets_dir, log, progress=None):
    """The report for *mfr*'s project *assets_dir*, over the sounds its Audio tab lists."""
    # parity: dispatch, a Spike 2 or Spike 3 project's sounds are its idx files, one row per number
    if mfr is None or (mfr.key == "stern" and getattr(mfr, "current_era", "spike2") in ("spike2", "spike3")):
        from ..plugins.stern.engine import audio_profile_report
        return audio_profile_report(assets_dir, log, progress=progress)
    from .audio_slots import scan_audio_slots

    def _hook(name):
        try:
            return getattr(mfr, name)(assets_dir)
        except Exception:                               # noqa: BLE001 - not every maker has it
            return None
    slots = scan_audio_slots(assets_dir, roots=_hook("audio_slot_dirs"),
                             keep_dirs=_hook("slot_keep_dirs") or (),
                             exts=_hook("audio_slot_exts"), probe=False)
    return report(assets_dir, slot_items(assets_dir, slots), log, progress)
