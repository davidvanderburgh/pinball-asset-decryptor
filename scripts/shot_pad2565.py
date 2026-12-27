"""PAD-2565 shots: a callout's caption in Captions > Check the words, word by word as it is said.

    python scripts/shot_pad2565.py <repo to run> <out dir> <project with callouts> --prefix before|after|get|off

Serves <repo> on scratch settings with a small copy of <project> (its first callouts and a few long ones). With --prefix
after it plays callouts, logs when each word came up against the sound's own clock and the kept times, prints ok / FAIL a
line per check, and films one for the GIF. --prefix off sets Word by word to Off first: the words come up together. PAD_PAYLOAD_DIR picks where the word timer is kept.
"""
import csv
import hashlib
import json
import os
import shutil
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad2265 import LAUNCHER  # noqa: E402

# keeps every sound the page makes, and writes down when each word turns visible against that sound's clock
WATCH = """
window.__sounds = []; window.__seen = [];
const _A = window.Audio;
window.Audio = function (...a) { const s = new _A(...a); window.__sounds.push(s); window.__seen = []; return s; };
try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}
document.addEventListener('DOMContentLoaded', () => new MutationObserver(() => {
  const s = window.__sounds[window.__sounds.length - 1];
  document.querySelectorAll('.cap-screen .cap-pic-word.said').forEach((w) => {
    const n = +w.dataset.n;
    if (s && !window.__seen.some((x) => x.n === n))
      window.__seen.push({ n, word: w.textContent.trim(), at: Math.round(s.currentTime * 1000), due: +w.dataset.at });
  });
}).observe(document.documentElement, { subtree: true, childList: true, attributes: true, attributeFilter: ['class'] }));
"""


def small_copy(src, dest):
    """The project with its first 30 callouts and the 12 with the most words."""
    os.makedirs(dest)
    for n in ("sound_keys.tsv", "sound_requests.tsv"):
        shutil.copy(os.path.join(src, n), dest)
    with open(os.path.join(src, "callouts.csv"), encoding="utf-8-sig", newline="") as f:
        head, *rows = list(csv.reader(f))
    col = {h.lower(): i for i, h in enumerate(head)}
    text, name, folder = col["text"], col["file"], col.get("folder")
    path = lambda r: os.path.join(src, "" if folder is None or r[folder] == "." else r[folder], r[name])  # noqa: E731
    rows = [r for r in rows if r[text].strip() and os.path.isfile(path(r))]
    keep = rows[:30] + sorted(rows[30:], key=lambda r: -len(r[text]))[:12]
    with open(os.path.join(dest, "callouts.csv"), "w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows([head] + keep)
    sums = []
    for r in keep:
        to = os.path.join(dest, os.path.relpath(path(r), src))
        os.makedirs(os.path.dirname(to), exist_ok=True)
        shutil.copy(path(r), to)
        with open(to, "rb") as f:
            sums.append("%s\t%s\n" % (os.path.relpath(to, dest).replace(os.sep, "/"), hashlib.md5(f.read()).hexdigest()))
    with open(os.path.join(dest, ".checksums.md5"), "w", encoding="utf-8") as f:
        f.writelines(sums)


def main():
    repo, out, src = (os.path.abspath(a) for a in sys.argv[1:4])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2565-")
    project = os.path.join(scratch, "King Kong Extract")
    small_copy(src, project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": "C:/none/king_kong_le-1_01_0.Release.16G.sdcard.raw", "input_name": "king_kong_le-1_01_0.Release.16G.sdcard.raw",
                   "card_version": "1.01.0"}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "write_original": "", "extract_input": "", "era": "spike2"}}}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PAD_TITLE_CACHE": os.path.join(scratch, "titles")}
    if os.environ.get("PAD_PAYLOAD_DIR"):
        env["PAD_PAYLOAD_DIR"] = os.environ["PAD_PAYLOAD_DIR"]
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    bad = []

    def ok(what, good, got=""):
        print("ok  " if good else "FAIL", what, got, flush=True)
        if not good:
            bad.append(what)

    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            ctx = p.chromium.launch(channel="msedge").new_context(
                viewport={"width": 1400, "height": 900}, record_video_dir=os.path.join(scratch, "film"),
                record_video_size={"width": 1400, "height": 900})
            page = ctx.new_page()
            born = time.time()
            page.set_default_timeout(20000)
            page.on("pageerror", lambda e: ok("no page error", False, str(e)))
            page.add_init_script(WATCH)
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            api("ui.set_era", "spike2")
            api("ui.select_tab", "playopts")
            page.wait_for_selector(".goto-captions", state="attached", timeout=15000)
            ok("captions switched on", api("modes.set_captions", True) is True)
            time.sleep(1)
            for _ in range(4):
                got = page.get_by_role("button", name="Got it")
                if got.count():
                    got.first.click()
                    time.sleep(0.3)
            if prefix == "off":
                page.locator('.cap-look [data-look="words"][data-value="0"]').first.click()
                time.sleep(1)
            page.get_by_role("button", name="Check the words").first.click()
            page.wait_for_selector(".cap-row")
            rows = page.locator(".cap-row")
            texts = [rows.nth(i).locator("input").input_value() for i in range(rows.count())]
            secs = [float(rows.nth(i).locator(".cap-sec").inner_text().split()[0]) for i in range(len(texts))]
            likely = [i for i, t in enumerate(texts) if 7 <= len(t.split()) <= 16 and secs[i] < 7]
            longest = max(range(len(texts)), key=lambda i: len(texts[i]))
            if prefix == "before":
                i = likely[0]
                rows.nth(i).scroll_into_view_if_needed()
                rows.nth(i).locator("button").first.click()
                time.sleep(min(1.5, secs[i] / 2))
                page.screenshot(path=os.path.join(out, "before_captions-words.png"))
                print("playing: %s" % texts[i], flush=True)
            elif prefix == "off":
                i = likely[0]
                rows.nth(i).scroll_into_view_if_needed()
                rows.nth(i).locator("button").first.click()
                page.wait_for_function("() => document.querySelector('.cap-screen .cap-pic-word.said')")
                up, ms = page.evaluate("[document.querySelectorAll('.cap-screen .cap-pic-word.said').length,"
                                       " window.__sounds.at(-1).currentTime * 1000]")
                ok("Off: %d words up together at %d ms" % (up, ms), up == len(texts[i].split()) and ms < 1000, texts[i])
                page.screenshot(path=os.path.join(out, "after_captions-off.png"))
            elif prefix == "get":                       # no word timer yet: the offer, the download, the same callout again
                i = likely[0]
                rows.nth(i).locator("button").first.click()
                offer = page.locator(".cap-screen button")
                offer.wait_for()
                page.wait_for_function("() => document.querySelector('.cap-screen .cap-pic-word.said')")
                time.sleep(0.2)
                ok("the caption shows whole", page.locator(".cap-screen .cap-pic-word.said").count() == len(texts[i].split()))
                page.screenshot(path=os.path.join(out, "after_captions-no-timer.png"))
                offer.click()
                time.sleep(1.5)
                print("    " + offer.inner_text(), flush=True)
                offer.wait_for(state="detached", timeout=80000)
                ok("no error after the download", not page.locator(".cap-screen .warn-ink").count())
                page.wait_for_function("() => window.__sounds.at(-1).ended || window.__sounds.at(-1).paused")
                old = page.evaluate("window.__sounds.length")
                rows.nth(i).locator("button").first.click()
                page.wait_for_function("(n) => window.__sounds.length > n && window.__sounds.at(-1).ended", arg=old,
                                       timeout=30000)
                off = [s["at"] - s["due"] for s in page.evaluate("window.__seen")]
                ok("then word by word", len(off) == len(texts[i].split()) and max(off) <= 100
                   and len({s["at"] for s in page.evaluate("window.__seen")}) > 5, str(off))
            else:
                film = []
                for i in likely[:6] + [longest]:
                    rows.nth(i).scroll_into_view_if_needed()
                    time.sleep(0.4)
                    start = time.time() - born
                    rows.nth(i).locator("button").first.click()
                    page.wait_for_function("() => window.__sounds.length && !window.__sounds.at(-1).paused")
                    time.sleep(secs[i] * 0.55)
                    if i in (likely[0], longest):
                        page.screenshot(path=os.path.join(out, "after_captions-%s.png" % (
                            "words" if i == likely[0] else "long")))
                    page.wait_for_function("() => window.__sounds.at(-1).ended || window.__sounds.at(-1).paused",
                                           timeout=60000)
                    seen = page.evaluate("window.__seen")
                    film.append((start, time.time() - born, texts[i]))
                    off = [s["at"] - s["due"] for s in seen]
                    want = len(texts[i].split())
                    ok("%d of %d words, the latest %d ms late" % (len(seen), want, max(off or [9999])),
                       len(seen) == want and all(-5 <= o <= 100 for o in off), texts[i][:60])
                    if i != longest:
                        print("    " + "  ".join("%s %d/%d" % (s["word"], s["at"], s["due"]) for s in seen), flush=True)
                print("film " + json.dumps(film), flush=True)
            video = page.video.path()
            ctx.close()
            if prefix == "after":
                shutil.copy(video, os.path.join(tempfile.gettempdir(), "PAD-2565-film.webm"))
    except Exception as e:                              # noqa: BLE001 - said, and the server still stops
        ok("the run", False, str(e)[:900])
    proc.kill()
    proc.wait()
    shutil.rmtree(scratch, ignore_errors=True)
    os._exit(1 if bad else 0)


if __name__ == "__main__":
    main()
