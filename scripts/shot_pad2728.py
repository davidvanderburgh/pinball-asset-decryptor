"""PAD-2728 proof shots: Use part of a song, with a looping cut that lands on the beat.

    python scripts/shot_pad2728.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings with a scratch project: a 6 second stock sound whose replacement is a 32 second song at
120 beats a minute.  Both: the window.  After: <out>/after_song-cut-motion.gif, at real speed: the part loops while its
end is dragged, the part is moved and a time is typed.
"""
import io
import json
import os
import site
import sys
import tempfile
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad1916 import SONGS, tone  # noqa: E402
from shot_pad2286 import LAUNCHER, W, H  # noqa: E402
from shot_pad2313 import song  # noqa: E402


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2728-")
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    project = os.path.join(scratch, "proj")
    for k, rel in enumerate(SONGS):
        tone(os.path.join(project, rel), 6, -10, 196 + 30 * k)
    checksums.generate_checksums(project)
    mine = os.path.join(scratch, "mine", "My song.wav")
    song(mine, 32)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"audio": {SONGS[0]: mine, SONGS[1]: os.path.join(project, SONGS[2])}}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1"})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge", args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"]
                                     ).new_page(viewport={"width": W, "height": H})
            page.set_default_timeout(8000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url + ("&" if "?" in url else "?") + "motion=1")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            api("ui.select_tab", "audio")
            page.wait_for_selector("text=idx0003.wav", timeout=30000)
            time.sleep(2)
            page.locator(".aud-tbl").get_by_text("idx0003.wav").first.click()
            time.sleep(1.5)
            page.locator(".aud-tbl").get_by_text("idx0003.wav").first.click(button="right")
            page.get_by_text("Use part of a song…").last.click()
            page.wait_for_selector(".vs-band", timeout=30000)
            time.sleep(2)
            modal = page.locator(".vs-modal")
            start = page.get_by_label("Starts at", exact=True)
            start.fill("0:10")
            start.press("Enter")
            modal.get_by_role("button", name="Play").click()
            time.sleep(2)
            page.screenshot(path=os.path.join(out, "%s_song-cut.png" % prefix))
            if prefix == "after":
                film(page, modal, start, out)
                keys(page)
                start.fill("0:20.35")
                start.press("Enter")
                length = page.get_by_label("Length", exact=True)
                length.fill("0:03")
                length.press("Enter")
                modal.get_by_role("button", name="Use in this slot").click()
                page.wait_for_selector("text=My song (part).wav")
                time.sleep(1.5)
                with open(os.path.join(project, ".staged_changes.json"), encoding="utf-8") as f:
                    cut = json.load(f)["audio"][SONGS[0]]
                with wave.open(cut) as w:
                    print(cut, w.getnframes() / w.getframerate(), "s")
                print("saved as", list(json.load(open(os.path.join(project, "Cut songs", ".cuts.json"), encoding="utf-8"))["cuts"].values()))
                row = page.locator(".aud-tbl").get_by_text("idx0004.wav").first
                row.click(button="right")
                page.get_by_text("Use part of a song…").last.click()
                page.wait_for_selector("text=No steady beat")
                time.sleep(1)
                page.screenshot(path=os.path.join(out, "after_song-cut-no-beat.png"))
                page.keyboard.press("Escape")
                sound(page, project, mine, cut, out)
            print("page errors:", errors)
    finally:
        proc.terminate()


def sound(page, project, mine, cut, out):
    """Two and a half rounds of the part, drawn by the page's own player into a file, against the file that was saved."""
    import numpy as np
    with open(os.path.join(project, "Cut songs", ".cuts.json"), encoding="utf-8") as f:
        part = list(json.load(f)["cuts"].values())[0]
    with wave.open(cut) as w:
        rate, one = w.getframerate(), np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, 2)
    n = int(len(one) * 2.5)
    got = page.evaluate("""async ([path, part, n, rate]) => {
      const { SongLoop } = await import(new URL("static/js/core/songloop.js", location.origin + "/").href);
      const { mediaUrl } = await import(new URL("static/js/core/ui.js", location.origin + "/").href);
      const lead = Math.ceil(0.03 * rate), ctx = new OfflineAudioContext(2, n + lead, rate);
      const l = new SongLoop(mediaUrl(path), { context: () => ctx, ahead: n / rate + 1 });
      Object.defineProperty(ctx, "resume", { value: null });
      await l.play(part);
      while (l.line.t0 + l.line.done / rate < n / rate + 0.5) await new Promise((r) => setTimeout(r, 50));
      const b = await ctx.startRendering(), out = [];
      for (let i = lead; i < lead + n; i++) out.push(Math.round(b.getChannelData(0)[i] * 32768), Math.round(b.getChannelData(1)[i] * 32768));
      l.onFail = () => {}; clearTimeout(l.timer);
      return out;
    }""", [mine, {"start": part["start"], "end": part["end"]}, n, rate])
    got = np.array(got, "<i2").reshape(-1, 2)
    want = np.concatenate([one] * 3)[:n]
    print("sound: %d samples of %.3f s rounds, biggest difference from the saved file played over and over: %d, %d differ"
          % (n, len(one) / rate, np.abs(got.astype(int) - want).max(), (got != want).any(axis=1).sum()))
    for name, data in (("before_loop.wav", one), ("after_loop.wav", got)):
        with wave.open(os.path.join(out, name), "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(data.tobytes())


def keys(page):
    """The ways around the beat: Alt, the arrow keys, the tick box."""
    at = lambda: page.get_by_label("Starts at", exact=True).input_value()           # noqa: E731
    h = page.locator(".vs-handle.start")

    def pull(alt):
        b = h.bounding_box()
        x, y = b["x"] + b["width"] / 2, b["y"] + 10
        if alt:
            page.keyboard.down("Alt")
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x - 31, y, steps=4)
        page.mouse.up()
        if alt:
            page.keyboard.up("Alt")
        return at()
    print("drag:", pull(False), "with Alt:", pull(True))
    h.focus()
    for key in ("ArrowRight", "ArrowRight", "ArrowLeft", "Shift+ArrowLeft"):
        page.keyboard.press(key)
        print(key, at())
    page.get_by_text("Snap to the beat", exact=True).click()
    h.focus()
    page.keyboard.press("ArrowRight")
    print("snap off, ArrowRight", at(), "drag", pull(False))


def film(page, modal, start, out):
    time.sleep(1)
    box = modal.bounding_box()
    clip = {"x": box["x"] - 12, "y": box["y"] - 12, "width": box["width"] + 24, "height": box["height"] + 24}
    frames, t0 = [], time.time()
    wave_ = page.locator(".vs-wave").bounding_box()
    px = wave_["width"] / 32

    def grab(seconds=0):
        end = time.time() + seconds
        while True:
            frames.append((time.time() - t0, page.screenshot(clip=clip)))
            if time.time() >= end:
                return

    def drag(sel, by, steps=26):
        b = page.locator(sel).bounding_box()
        x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] * .7
        page.mouse.move(x, y)
        page.mouse.down()
        for i in range(1, steps + 1):
            page.mouse.move(x + by * i / steps, y)
            grab()
        page.mouse.up()
        print(sel, page.get_by_label("Starts at", exact=True).input_value(), page.get_by_label("Length", exact=True).input_value())
    page.evaluate("""() => { window.__joins = 0; new MutationObserver((l) => { for (const m of l)
      if (m.target.matches(".vs-handle.start.join") && !/join/.test(m.oldValue || "")) window.__joins++; })
      .observe(document.querySelector(".cut-wave"), { subtree: true, attributes: true, attributeFilter: ["class"], attributeOldValue: true }); }""")
    grab(6.5)                                   # once round, over the join
    drag(".vs-handle.end", -2.9 * px)           # shorter, while it plays
    grab(4)
    drag(".vs-band", 9.2 * px)                  # along the song
    grab(3.5)
    start.fill("0:20.35")
    start.press("Enter")
    grab(3.5)
    print("typed:", start.input_value())
    print("joins lit up:", page.evaluate("window.__joins"))
    from PIL import Image
    ims = [Image.open(io.BytesIO(b)).convert("RGB").quantize(128, dither=0) for _t, b in frames]
    times = [f[0] for f in frames] + [frames[-1][0] + .1]
    path = os.path.join(out, "after_song-cut-motion.gif")
    ims[0].save(path, save_all=True, append_images=ims[1:],
                duration=[10 * (round(b * 100) - round(a * 100)) for a, b in zip(times, times[1:])], loop=0)
    print("gif: %d frames, %.1f s, %.1f MB" % (len(ims), times[-1], os.path.getsize(path) / 1e6))


if __name__ == "__main__":
    main()
