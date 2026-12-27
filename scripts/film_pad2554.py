"""PAD-2554: films the virtual playfield beside a running rig slot while the bot plays, with no window on the desktop.

    python scripts/film_pad2554.py <slot> <game> <out.gif> [--seconds 14] [--distro PAD-Runtime]

Runs this tree's playfield.py on the slot as the app would and loads its page in a headless Edge. Writes the frames
to <out>-frames with their times (stamps.json); the GIF is put together from those. Presses nothing.
"""
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RIG = os.path.join(os.path.dirname(HERE), "tools", "spike2_emu")


def main():
    slot, game, out = sys.argv[1:4]

    def opt(name, default):
        return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
    seconds, distro = float(opt("--seconds", "14")), opt("--distro", "PAD-Runtime")
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    root = "/mnt/wsl/paddata/spike2/padslots/%s/root" % slot
    win = lambda p: "\\\\wsl.localhost\\" + distro + p.replace("/", "\\")   # noqa: E731
    asked = subprocess.run(["wsl", "-d", distro, "-u", "root", "--", "sh", "-c",
                            "for p in $(pgrep -f 'spike2_emu/watch.sh'); do tr '\\0' '\\n' < /proc/$p/environ; done"
                            " | grep -E '^(TABLES|PAD_TABLES)=' | sort -u | head -1"],
                           capture_output=True, text=True).stdout.strip()
    tables = opt("--tables", asked.partition("=")[2] or "")
    work = tempfile.mkdtemp(prefix="PAD-2554-film-")
    note = os.path.join(work, "url")
    run = os.path.join(work, "run.py")
    with open(run, "w", encoding="utf-8") as f:
        f.write("import sys, webbrowser, runpy\nsys.path.insert(0, %r)\n"
                "webbrowser.open = lambda u, *a, **k: (open(%r, 'a').write(u + '\\n'), True)[1]\n"
                "sys.argv = ['playfield.py', %r, '--pad-slot=%s']\n"
                "runpy.run_path(%r, run_name='__main__')\n"
                % (RIG, note, game, slot, os.path.join(RIG, "playfield.py")))
    env = dict(os.environ, PAD_PF_WINDOW="browser", PAD_ROOT=win(root), PAD_ROOT_WSL=root, PAD_SLOT=slot,
               PAD_LABEL="PAD-2554", PAD_WSL_DISTRO=distro, USERPROFILE=work, HOME=work)
    if tables:
        env["PAD_TABLES"] = win(tables)
    with open(os.path.join(work, "pf.log"), "w", encoding="utf-8") as log:
        proc = subprocess.Popen([sys.executable, run], env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        end = time.time() + 40
        while not os.path.exists(note) and time.time() < end and proc.poll() is None:
            time.sleep(0.2)
        if not os.path.exists(note):
            sys.exit("no page: " + open(os.path.join(work, "pf.log"), encoding="utf-8").read()[-1500:])
        with open(note, encoding="utf-8") as f:
            url = f.readline().strip()
        from playwright.sync_api import sync_playwright
        frames = out[:-4] + "-frames"
        os.makedirs(frames, exist_ok=True)
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge")
            page = b.new_page(viewport={"width": 900, "height": 900})
            page.goto(url)
            time.sleep(6)
            stamps, t0 = [], time.time()
            while time.time() - t0 < seconds:
                stamps.append(time.time() - t0)
                page.screenshot(path=os.path.join(frames, "%04d.jpg" % len(stamps)), type="jpeg", quality=85)
            b.close()
        with open(os.path.join(frames, "stamps.json"), "w", encoding="utf-8") as f:
            json.dump(stamps, f)
        print("%d frames in %.1f s, %s" % (len(stamps), stamps[-1], frames))
    finally:
        proc.kill()
        proc.wait(10)


if __name__ == "__main__":
    main()
