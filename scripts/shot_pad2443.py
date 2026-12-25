"""PAD-2443 proof shots: My machines with newer Stern code out for a Godzilla row (with a project), a Deadpool row
(none) and a networked Fallout that is on no row.

    python scripts/shot_pad2443.py <repo to run> <out dir> <prefix> [motion]

Stern's two pages and the files they name are a stub on 127.0.0.1 (``PAD_CODE_WATCH_URL`` and, where the app knows
it, ``PAD_STERN_CARDS_URL``); the download is a made-up card, served slowly so its progress can be seen.  *motion* also
records a Get as ``<prefix>download-motion.gif``.
"""
import hashlib
import http.server
import io
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

GZ, DP, FO = "192.168.1.71", "192.168.1.41", "192.168.1.224"
FILES = {}
RATE = [6 * 1024 * 1024]


def _zip(name, size):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        z.writestr(name, os.urandom(1 << 20) * (size >> 20))
    return buf.getvalue()


def _build():
    for name in ("godzilla_le-1_17_0_spike2", "deadpool_le-1_16_0"):
        FILES[name + ".Release.8G.sdcard.raw.zip"] = _zip(name + ".Release.8G.sdcard.raw", 48 << 20)
        FILES[name + ".spk.zip"] = _zip(name + ".spk.002.000", 8 << 20)
    s3 = "fallout_le-0_83_0_spike3"
    FILES[s3 + ".Release.64G.sdcard-secure.raw.zip"] = _zip(s3 + ".Release.64G.sdcard-secure.raw", 48 << 20)
    FILES[s3 + ".spk.zip"] = _zip(s3 + ".spk.007.000", 8 << 20)


class Stern(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _page(self):
        base = "http://127.0.0.1:%d/file/" % self.server.server_address[1]
        if "sd-cards" in self.path:
            return "".join('<a class="display-download-modal" data-url="%s%s" href="#">x</a>\n' % (base, n)
                           for n in FILES if ".raw" in n).encode()
        return json.dumps([{"download_link": base + n} for n in FILES if ".spk" in n]).replace("/", "\\/").encode()

    def _go(self, body):
        name = self.path.rsplit("/", 1)[-1]
        data = FILES.get(name) if "/file/" in self.path else self._page()
        if data is None:
            self.send_error(404)
            return
        start = 0
        rng = self.headers.get("Range")
        if rng:
            start = int(rng.split("=")[1].split("-")[0])
            self.send_response(206)
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, len(data) - 1, len(data)))
        else:
            self.send_response(200)
        self.send_header("Content-Length", str(len(data) - start))
        self.send_header("Accept-Ranges", "bytes")
        if name in FILES:
            self.send_header("x-bz-info-large_file_sha1", hashlib.sha1(data).hexdigest())
        self.end_headers()
        if body:
            step = 256 * 1024
            for i in range(start, len(data), step):
                self.wfile.write(data[i:i + step])
                if name in FILES:
                    time.sleep(step / RATE[0])

    def do_GET(self):                                       # noqa: N802
        try:
            self._go(True)
        except OSError:
            pass

    def do_HEAD(self):                                      # noqa: N802
        self._go(False)

    def log_message(self, *a):
        pass


def clear_toasts(page):
    for _ in range(8):
        x = page.locator(".toast button")
        if not x.count():
            break
        x.last.click()
        page.wait_for_timeout(400)


def shoot_motion(page, out_dir, prefix, start=None):
    """From the open Get menu to the finished download, at real speed; stills of both ends.  *start*: the button of
    a row whose Update to menu starts it instead (PAD-2446)."""
    from PIL import Image
    frames, t0 = [], time.monotonic()

    def snap():
        frames.append((time.monotonic() - t0, page.screenshot(type="jpeg", quality=88)))

    def until(done, limit):
        end = time.monotonic() + limit
        while time.monotonic() < end and not done():
            snap()
            page.wait_for_timeout(60)

    until(lambda: False, 1.2)
    if start is None:
        page.get_by_text("Card image, to send or write to a card").click()
    else:
        start.click()
        until(lambda: False, 1.2)
        page.get_by_text(re.compile("^Download .* from ")).click()
    ok = page.get_by_role("button", name="Choose this folder")
    until(ok.is_visible, 10)
    until(lambda: False, 1.2)
    ok.click()
    bar = page.locator(".mach-getting")
    until(lambda: False, 6)
    page.screenshot(path=os.path.join(out_dir, prefix + "downloading.png"))
    # Update to carries straight on once the file is here, so its strip may be gone by the next look.
    until(lambda: not bar.count() or page.locator(".mach-getting.done, .mach-getting.failed").count() > 0, 60)
    until(lambda: False, 2.5)
    clear_toasts(page)
    page.screenshot(path=os.path.join(out_dir, prefix + "downloaded.png"))
    ims, waits = [], []
    for i, (t, raw) in enumerate(frames):
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        ims.append(im.resize((900, im.height * 900 // im.width), Image.LANCZOS).quantize(96, dither=0))
        waits.append(max(20, int(((frames[i + 1][0] if i + 1 < len(frames) else t + 2) - t) * 1000)))
    gif = os.path.join(out_dir, prefix + "download-motion.gif")
    ims[0].save(gif, save_all=True, append_images=ims[1:], duration=waits, loop=0, optimize=False)
    print("gif", len(ims), "frames", round(sum(waits) / 1000, 1), "s", os.path.getsize(gif) // 1024, "KB")


def main():
    repo, out_dir, prefix = sys.argv[1:4]
    motion = "motion" in sys.argv[4:]
    repo = os.path.abspath(repo)
    os.makedirs(out_dir, exist_ok=True)
    _build()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stern)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d/" % srv.server_address[1]
    scratch = tempfile.mkdtemp(prefix="pad2443-")
    proc = None
    try:
        import site
        cards = os.path.join(scratch, "Pinball cards")
        proj = os.path.join(scratch, "Godzilla Heisei")
        os.makedirs(cards)
        os.makedirs(proj)
        rows = []
        for i, (name, stem, label, addr, proj_dir) in enumerate((
                ("Basement Godzilla", "godzilla_le-1_16_0", "Godzilla LE 1.16", GZ, proj),
                ("Deadpool", "deadpool_le-1_15_0", "Deadpool LE 1.15", DP, ""))):
            card = os.path.join(cards, stem + ".Release.8G.sdcard.raw")
            with open(card, "wb") as f:
                f.write(b"\0" * 4096)
            rows.append({"id": "pad2443row%d" % i, "name": name, "manufacturer": "stern", "added": "", "card": card,
                         "size": 7861174272, "print": "p%d" % i, "sidx": stem + ".sidx", "label": label,
                         "official": True, "address": addr, "project": proj_dir})
        settings = os.path.join(scratch, "settings.json")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "machines": rows,
                       "machine_code_watch": True, "stern_download_dir": cards}, f)
        remote = os.path.join(scratch, "cfg", "pinball_decryptor", "remote_access")
        os.makedirs(remote)
        with open(os.path.join(remote, "machines.json"), "w", encoding="utf-8") as f:
            json.dump({"current": GZ, "machines": [
                {"address": a, "game": g, "host_key": ["ssh-rsa", "AAAA%d" % i], "build": b, "announces": True}
                for i, (a, g, b) in enumerate(((GZ, "godzilla_le", "godzilla_le-1_16_0.sidx"),
                                               (DP, "deadpool_le", "deadpool_le-1_15_0.sidx"),
                                               (FO, "fallout_le", "fallout_le-0_82_0_spike3.sidx")))]}, f)
        proc, url = webui_shot.start_server(
            settings, scratch,
            extra_env={"PYTHONPATH": os.pathsep.join([repo, site.getusersitepackages()]),
                       "PAD_SHOT_ONLINE": ",".join((GZ, DP, FO)), "PAD_CODE_WATCH_URL": base + "game-code/",
                       "PAD_STERN_CARDS_URL": base + "sd-cards/"},
            app_cmd=[sys.executable, "-P", "-m", "pinball_decryptor.webui.host"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 1250})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_timeout(1500)
            page.locator(".sx-mach-open").first.click()
            page.wait_for_selector("[aria-label='My machines']", timeout=20000)
            webui_shot.api(url, "shellx.machines_set_watch", True)
            page.wait_for_timeout(4000)
            ms = webui_shot.state(url)["shellx"]["machines"]
            print([(r["name"], r["build"], r["newer"], r["project_name"]) for r in ms["rows"]], ms["network"])
            page.mouse.move(5, 1240)
            page.wait_for_timeout(1500)
            clear_toasts(page)
            page.screenshot(path=os.path.join(out_dir, prefix + "my_machines.png"))
            get = page.locator("[data-addr='%s'] .mach-get" % DP)
            if get.count():
                get.first.click()
                page.wait_for_timeout(1500)
                page.screenshot(path=os.path.join(out_dir, prefix + "get_menu.png"))
                if motion:
                    shoot_motion(page, out_dir, prefix)
            browser.close()
    finally:
        if proc is not None:
            proc.terminate()
        srv.shutdown()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
