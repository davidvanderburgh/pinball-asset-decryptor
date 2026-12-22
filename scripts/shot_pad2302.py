"""PAD-2302 proof shots: a sound while it plays, on the Audio tab and on a video mode's Sound card.

    python scripts/shot_pad2302.py <repo to run> <out dir> --prefix before|after [--light] [--w 1400] [--tag ""]
                                   [--only audio,vmode] [--check]

Serves <repo> on scratch settings (Stern, Spike 2) with a scratch project: made-up stereo songs with replacements (one
trimmed, one turned up), and the Night Harbour starter video mode. Plays in a muted browser and shoots, mid-sound:

* <prefix>_audio_tab<tag>.png    the Replacement playing
* <prefix>_vmode_sound<tag>.png  a music bed playing on the Sound card

--check (after only) also plays, seeks, pauses, stops and runs a clip to its end, and prints what the playhead, the bars
and the page's timers did.
"""
import json
import os
import site
import sys
import tempfile
import time
import wave

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

SONGS = ("audio/idx0003.wav", "audio/idx0004.wav")
CALLOUT = "audio/idx0001 - Jackpot.wav"
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.plugins.stern import sound_modes as SMo
SMo.offer = lambda project, rels, probe=True: ("", {rel: "" for rel in rels})
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''
# counts animation frames asked for, so an idle page can be shown to ask for none
RAF = """(() => { const r = window.requestAnimationFrame.bind(window); window.__rafs = 0;
  window.requestAnimationFrame = (f) => { window.__rafs++; return r(f); };
  try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.colorbar.open', '0');
        localStorage.setItem('pad.vmode.tour_seen', '1'); } catch (e) {} })()"""


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def song(path, seconds, db, key=110.0, rate=22050, stereo=True, seed=1):
    """A little tune with a beat: loud and quiet parts, the melody swinging left and right."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * rate)) / rate
    beat = 0.5
    kick = np.sin(2 * np.pi * 55 * t) * np.exp(-9 * (t % beat))
    hat = rng.normal(0, 0.3, len(t)) * np.exp(-30 * ((t + beat / 2) % beat))
    step = (t // (beat / 2)).astype(int)
    notes = key * 2 ** (np.array([0, 7, 12, 15, 10, 7, 3, 5])[step % 8] / 12)
    lead = np.sin(2 * np.pi * np.cumsum(notes) / rate * 2) * np.exp(-4 * (t % (beat / 2)))
    swell = 0.25 + 0.75 * np.sin(np.pi * ((t % 8) / 8)) ** 2
    pan = 0.5 + 0.45 * np.sin(2 * np.pi * t / 4)
    chans = [(kick * 0.8 + hat + lead * p) * swell for p in ((1 - pan, pan) if stereo else (0.5,))]
    data = np.stack(chans, 1)
    data *= 10 ** (db / 20) / np.abs(data).max()
    with wave.open(path, "wb") as w:
        w.setnchannels(data.shape[1])
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((data * 32767).astype("<i2").tobytes())


def build(repo, scratch):
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    from pinball_decryptor.core.video_mode import starters
    project = os.path.join(scratch, "proj")
    for k, rel in enumerate(SONGS):
        song(os.path.join(project, rel), 24, -8, 98 + 20 * k, seed=k)
    song(os.path.join(project, CALLOUT), 1.5, -4, 220, stereo=False)
    checksums.generate_checksums(project)
    starters.copy_into("night-harbour", os.path.join(project, "modes", "night-harbour"), "night-harbour", "Night Harbour")
    mine = os.path.join(scratch, "mine")
    own = {SONGS[0]: os.path.join(mine, "Main theme (remix).wav"), SONGS[1]: os.path.join(mine, "Multiball.wav"),
           CALLOUT: os.path.join(mine, "My jackpot.wav")}
    song(own[SONGS[0]], 24, -3, 130, seed=5)
    song(own[SONGS[1]], 30, -12, 87, seed=6)
    song(own[CALLOUT], 2.0, -2, 260, stereo=False, seed=7)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"audio": own, "audio_levels": {SONGS[1]: 6}}, f)
    return project


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix, tag = _arg("--prefix", "after"), _arg("--tag", "")
    only = _arg("--only", "audio,vmode").split(",")
    light, check, w = "--light" in sys.argv, "--check" in sys.argv, int(_arg("--w", "1400"))
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2302-")
    project = build(repo, scratch)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "theme": "light" if light else "dark",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1"})

    def api(m, *a):
        return webui_shot.api(url, m, *a)
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", args=["--mute-audio", "--autoplay-policy=no-user-gesture-required"])
            pg = b.new_page(viewport={"width": w, "height": 900})
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.add_init_script(RAF)

            def shot(name):
                pg.screenshot(path=os.path.join(out, "%s_%s%s.png" % (prefix, name, tag)))
            pg.goto(url)
            pg.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            tour = pg.get_by_role("button", name="Got it")
            if tour.count():
                tour.first.click()
            if "audio" in only:
                audio(pg, api, shot, check)
            if "vmode" in only:
                vmode(pg, api, shot, check)
            print("page errors:", errors, flush=True)
            b.close()
    finally:
        proc.terminate()
    print("server log", os.path.join(scratch, "server.log"), flush=True)


READ = """(i) => { const p = document.querySelectorAll('.aud-pane')[i], h = p.querySelector('.aud-head'),
  s = p.querySelector('.aud-strip'); const m = p.querySelector('.snd-bars');
  return { head: h ? +((h.getBoundingClientRect().left - s.getBoundingClientRect().left) / s.clientWidth).toFixed(4) : null,
           clock: p.querySelector('.aud-clock').textContent, bars: m ? [...m.children].map((b) => b.style.getPropertyValue('--v')).join(' ') : null }; }"""


def rafs(pg, seconds=1.0):
    a = pg.evaluate("window.__rafs")
    time.sleep(seconds)
    return pg.evaluate("window.__rafs") - a


def audio(pg, api, shot, check):
    api("ui.select_tab", "audio")
    pg.wait_for_selector("text=/idx0003/", timeout=60000)
    time.sleep(2)
    api("audio.select", [SONGS[0]])
    time.sleep(3)
    rep = pg.locator(".aud-pane").nth(1)
    rep.get_by_role("button", name="Play", exact=True).click()
    time.sleep(6.3)
    shot("audio_tab")
    if not check:
        rep.get_by_role("button", name="Pause", exact=True).click()
        return
    print("playing:", [(time.sleep(0.3), pg.evaluate(READ, 1))[1] for _ in range(4)], flush=True)
    rep.get_by_role("button", name="Pause", exact=True).click()
    time.sleep(2.5)
    print("paused:", pg.evaluate(READ, 1), "frames asked for in 1 s:", rafs(pg), flush=True)
    box = rep.locator(".aud-strip").bounding_box()
    pg.mouse.click(box["x"] + box["width"] * 0.75, box["y"] + box["height"] - 8)
    time.sleep(0.4)
    print("clicked at 0.75:", pg.evaluate(READ, 1), flush=True)
    rep.get_by_role("button", name="Play", exact=True).click()
    time.sleep(0.6)
    pg.mouse.click(box["x"] + box["width"] * 0.25, box["y"] + box["height"] - 8)
    time.sleep(0.3)
    print("sought to 0.25 while playing:", pg.evaluate(READ, 1), flush=True)
    rep.get_by_role("button", name="Stop", exact=True).click()
    time.sleep(4)
    print("stopped:", pg.evaluate(READ, 1), "frames in 1 s:", rafs(pg), flush=True)
    api("audio.select", [SONGS[1]])
    time.sleep(3)
    rep.get_by_role("button", name="Play", exact=True).click()
    time.sleep(3.3)
    shot("audio_trim_boost")
    print("longer, +6 dB:", pg.evaluate(READ, 1), flush=True)
    rep.get_by_role("button", name="Stop", exact=True).click()
    pg.get_by_text("Cut to the original's length", exact=True).first.click()
    time.sleep(3)
    box = rep.locator(".aud-strip").bounding_box()
    pg.mouse.click(box["x"] + box["width"] * 0.77, box["y"] + box["height"] - 8)
    rep.get_by_role("button", name="Play", exact=True).click()
    time.sleep(0.5)
    shot("audio_trimmed")
    print("trimmed, near the cut:", pg.evaluate(READ, 1), flush=True)
    time.sleep(1.5)
    print("trimmed, past the cut:", pg.evaluate(READ, 1), flush=True)
    api("audio.select", [CALLOUT])
    time.sleep(3)
    rep.get_by_role("button", name="Play", exact=True).click()
    time.sleep(0.6)
    shot("audio_mono")
    print("mono:", pg.evaluate(READ, 1), flush=True)
    time.sleep(6)
    print("ended:", pg.evaluate(READ, 1), "frames in 1 s:", rafs(pg), flush=True)


def vmode(pg, api, shot, check):
    api("ui.select_tab", "vmodes")
    time.sleep(2)
    api("vmodes.select", "night-harbour")
    pg.wait_for_selector(".vm-snd .vm-wave", timeout=60000)
    time.sleep(3)
    pg.locator(".vm-sound").first.scroll_into_view_if_needed()
    pg.evaluate("document.querySelector('.vm-sound').scrollIntoView({block: 'start'})")
    row = pg.locator(".vm-snd.music").first
    play = row.locator(".vm-snd-head button.btn").nth(-2)
    if check:
        print("card before playing: frames in 1 s:", rafs(pg), flush=True)
    play.click()
    time.sleep(5.2)
    shot("vmode_sound")
    if check:
        now = "[...document.querySelector('.vm-snd.music .snd-bars').children].map((b) => b.style.getPropertyValue('--v')).join(' ')"
        print("card playing:", [(time.sleep(0.3), pg.evaluate(now))[1] for _ in range(4)], flush=True)
    play.click()
    if check:
        time.sleep(4)
        print("card stopped:", repr(pg.evaluate(now)), "frames in 1 s:", rafs(pg), flush=True)


if __name__ == "__main__":
    main()
