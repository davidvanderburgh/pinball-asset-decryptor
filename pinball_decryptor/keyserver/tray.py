"""The key server's notification-area icon and its window (PAD-1936).

One row per security key plugged into this PC: its picture, the game it is
for, and who is using it.  Closing the window leaves the key server running
in the notification area; Quit in the icon's menu stops it.  usbipd-win
keeps lending shared keys either way: without this, machines that find
their key by game name stop finding it, and nobody sees who has which.

The window is the app's own kind (a page in pywebview); the Windows build
ships no Tk.
"""

import base64
import os
import sys
import threading

from . import core

TITLE = "PAD Key Server"
HERE = os.path.dirname(os.path.abspath(__file__))
KEY_PICTURE = os.path.join(HERE, "key.png")
KEY_ICON = os.path.join(HERE, "key.ico")

INTRO = ("JJP machines and other PCs on this network can borrow these keys. "
         "One key serves one user at a time.")
GAME_TIP = ("The game this key is for. Windows cannot tell the keys apart, so "
            "the name is kept for the USB port. Name it again after moving "
            "the key to another port. Find the key's game names it for "
            "you.")
FIND_TIP = ("Tries this key on each JJP game image PAD knows and picks the "
            "game it opens. Each try starts that game for a few seconds, with "
            "no window and no sound. Press it again to stop.")
FIND_LABEL = "Find the key's game"
FIND_STOP_LABEL = "Stop searching"
FIND_STOPPING_LABEL = "Stopping…"
TAKE_BACK_TIP = ("Takes the key away from whoever is using it. Their game "
                 "stops as if the key were pulled out.")
SHARE_TIP = ("Lets the network borrow the keys plugged in now. Windows asks "
             "for permission once for each USB port.")
STARTUP_TIP = ("Starts the key server when you sign in to Windows, in the "
               "notification area. PAD does not need to be open.")
OTHERS_INTRO = ("Keys shared by PAD's key server on other PCs, with their "
                "game and whether they are free. PCs on this network show up "
                "by themselves.")
ADD_TIP = ("Adds a PC by its name or address, for one this network does not "
           "reach by itself, like a PC on Tailscale.")
FORGET_TIP = "Stops showing this PC here."
NO_OTHERS = "No key server found on another PC."
NO_KEYS = "No security key is plugged into this PC."
NO_USBIPD = ("usbipd-win is not installed. PAD installs it the first time a "
             "JJP game is emulated or extracted.")


def status_text(directory, key):
    """What the row says about *key*."""
    if not key.shared:
        return "Not shared with the network yet"
    who = directory.user(key)
    return "In use by: " + who if who else "Free"


def waiting_text(directory):
    return [
        "A %s machine (%s) is asking for its key. Pick %s for the right key."
        % (core.display(a["game"]), a["name"] or a["ip"],
           core.display(a["game"]))
        for a in directory.waiting()]


def machines_text(directory, now=None):
    """The machines and PCs that asked for a key in the last day."""
    import time
    now = time.time() if now is None else now
    with directory.lock:
        seen = sorted(directory.hellos.items())
    return ["%s (%s) at %s" % (core.display(h["game"]), h["name"] or "no name", ip)
            for ip, h in seen if h.get("game") and now - h["t"] < 24 * 3600]


def find_label(search, key):
    if search is None or not search.searching(key.instance):
        return FIND_LABEL
    return FIND_STOPPING_LABEL if search.stopping else FIND_STOP_LABEL


def can_find(directory, search, key):
    """Can the Find button be pressed for *key*?  Not while another machine
    has it, nor while another key is searched."""
    if key.client and not core.is_this_pc(key.client, directory._local):
        return False
    return search is None or not search.running() \
        or search.instance == key.instance


def view(directory, firewall=True, message="", startup=False, others=None,
         search=None):
    """Everything the page shows, as plain data."""
    keys = list(directory.keys)
    choices = directory.game_choices()
    return {
        "intro": INTRO,
        "keys": [{"id": k.instance, "busid": k.busid, "game": k.game,
                  "port": "USB port %s" % k.busid,
                  "status": status_text(directory, k),
                  "free": k.shared and not k.client,
                  "used": bool(k.client),
                  "find": find_label(search, k),
                  "can_find": can_find(directory, search, k),
                  "finding": bool(search and search.searching(k.instance))}
                 for k in keys],
        "games": sorted(([g, n] for g, n in choices.items()),
                        key=lambda p: p[1].lower()),
        "empty": "" if keys else (NO_KEYS if directory.usbipd else NO_USBIPD),
        "share": bool([k for k in keys if not k.shared]
                      or (keys and not firewall)),
        "waiting": waiting_text(directory),
        "machines": machines_text(directory),
        "message": message,
        "startup": startup,
        "others": others.rows() if others is not None else [],
        "others_intro": OTHERS_INTRO, "no_others": NO_OTHERS,
        "tips": {"game": GAME_TIP, "back": TAKE_BACK_TIP, "share": SHARE_TIP,
                 "startup": STARTUP_TIP, "add": ADD_TIP,
                 "forget": FORGET_TIP, "find": FIND_TIP},
    }


class Api:
    """What the page can ask for.  pywebview offers every PUBLIC attribute
    to the page, so everything else here starts with an underscore."""

    def __init__(self, directory, others=None):
        self._dir = directory
        self._others = others if others is not None else core.Others()
        self._message = ""
        self._busy = threading.Lock()
        self._firewall = None
        from .find import KeySearch
        self._search = KeySearch(directory)

    def state(self):
        if self._firewall is None:
            self._firewall = core.firewall_open()
        self._others.check_soon()
        if self._search.running() or self._search.message:
            self._message, self._search.message = \
                self._search.message or self._message, ""
        return view(self._dir, self._firewall, self._message,
                    core.starts_with_windows(), self._others, self._search)

    def add_other(self, text):
        try:
            host = self._others.add(str(text or ""))
        except ValueError as e:
            self._message = str(e)
        else:
            self._message = "Asking %s for its keys…" % host
            self._others.check_soon(every=0)
        return self.state()

    def forget_other(self, host):
        self._others.forget(str(host))
        return self.state()

    def name_key(self, instance, game):
        self._dir.set_game(str(instance), str(game or ""))
        return self.state()

    def find_game(self, instance):
        """Find the key's game (PAD-2219): start the search for this key,
        or stop it when it is running."""
        self._message = self._search.press(str(instance))
        return self.state()

    def _background(self, work, said):
        if not self._busy.acquire(blocking=False):
            return

        def run():
            try:
                ok, out = work()
                self._message = said(ok, " ".join(str(out).split())[:200])
                self._dir.refresh()
            finally:
                self._busy.release()
        threading.Thread(target=run, daemon=True, name="pad-keyserver").start()

    def take_back(self, busid):
        busid = str(busid)
        self._message = "Taking the key in USB port %s back…" % busid
        self._background(
            lambda: core.take_back(busid),
            lambda ok, out: "The key in USB port %s is free again." % busid
            if ok else "Could not take it back. %s" % out)
        return self.state()

    def share(self):
        need = [k.busid for k in self._dir.keys if not k.shared]
        self._message = "Asking Windows for permission…"

        def said(ok, out):
            self._firewall = None
            return "The keys are shared with the network." if ok else \
                "Windows did not share the keys. %s" % out
        self._background(lambda: core.share(need), said)
        return self.state()

    def start_with_windows(self, on):
        try:
            core.set_start_with_windows(bool(on))
        except OSError as e:
            self._message = "Could not change it. %s" % e
        return self.state()


PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><style>
body{margin:0;padding:18px 20px;background:#15171A;color:#E6E8EB;
 font:14px "Segoe UI",system-ui,sans-serif;user-select:none}
h1{font-size:18px;margin:0 0 4px}
p{margin:0 0 12px;color:#A8AEB6}
.key{display:flex;align-items:center;gap:14px;padding:10px 12px;
 margin-bottom:8px;background:#1E2126;border:1px solid #2B3037;border-radius:8px}
.key img{width:64px;height:64px;flex:none}
.what{flex:1;min-width:0}
.port{color:#8A919A;font-size:12px;margin-left:10px}
.what .port{display:block;margin:4px 0 0 2px}
[data-find]{min-width:168px}
.status{margin-top:6px}
.dot{display:inline-block;width:9px;height:9px;border-radius:50%;
 margin-right:7px;background:#8A919A}
.free .dot{background:#3FB950}.used .dot{background:#E3B341}
select,button{font:inherit;color:#E6E8EB;background:#2B3037;
 border:1px solid #3A414A;border-radius:6px;padding:5px 10px}
button:hover:enabled{background:#353B44}
button:disabled{opacity:.4}
.wait{color:#E3B341;margin:6px 0}
.foot{display:flex;align-items:center;gap:14px;margin-top:12px}
.foot label{margin-left:auto;color:#A8AEB6}
#msg{color:#A8AEB6;margin-top:10px;min-height:20px}
h2{font-size:15px;margin:22px 0 4px}
.pc{margin:10px 0 4px;display:flex;align-items:center;gap:10px}
.pc b{flex:1}.note{color:#8A919A;margin:2px 0 8px}
.okey{display:flex;align-items:center;gap:10px;padding:7px 12px;margin-bottom:6px;
 background:#1E2126;border:1px solid #2B3037;border-radius:8px}
.okey .game{flex:1}.unnamed{color:#8A919A}
.add{display:flex;gap:8px;margin-top:10px}
input[type=text]{font:inherit;color:#E6E8EB;background:#1E2126;
 border:1px solid #3A414A;border-radius:6px;padding:5px 8px;width:220px}
</style></head><body>
<h1>Security keys in this PC</h1><p id="intro"></p>
<div id="keys"></div><div id="waiting"></div>
<div class="foot"><button id="share" hidden>Share keys with the network</button>
<label id="startl"><input type="checkbox" id="startup"> Start with Windows</label></div>
<div id="msg"></div>
<h2>Keys on other PCs</h2><p id="ointro"></p>
<div id="others"></div>
<div class="add"><input type="text" id="addr" placeholder="PC name or address">
<button id="add">Add</button></div>
<script>
const PICTURE = "__PICTURE__";
const $ = id => document.getElementById(id);
let open = false;
function esc(s){const d=document.createElement("span");d.textContent=s;return d.innerHTML}
function draw(s){
  $("intro").textContent = s.intro;
  if(!open){
    $("keys").innerHTML = s.keys.map(k =>
      `<div class="key ${k.used?"used":k.free?"free":""}">
        <img src="${PICTURE}" alt="">
        <div class="what"><select data-id="${esc(k.id)}" title="${esc(s.tips.game)}">
          <option value="">Which game is this key for?</option>
          ${s.games.map(g=>`<option value="${esc(g[0])}" ${g[0]===k.game?"selected":""}>${esc(g[1])}</option>`).join("")}
        </select><span class="port">${esc(k.port)}</span>
        <div class="status"><span class="dot"></span>${esc(k.status)}</div></div>
        <button data-find="${esc(k.id)}" title="${esc(s.tips.find)}" ${k.can_find?"":"disabled"}>${esc(k.find)}</button>
        <button data-back="${esc(k.busid)}" title="${esc(s.tips.back)}" ${k.used?"":"disabled"}>Take back</button>
      </div>`).join("") || `<p>${esc(s.empty)}</p>`;
  }
  $("waiting").innerHTML = s.waiting.map(w=>`<div class="wait">${esc(w)}</div>`).join("");
  $("share").hidden = !s.share; $("share").title = s.tips.share;
  $("startup").checked = s.startup; $("startl").title = s.tips.startup;
  $("msg").textContent = s.message;
  $("ointro").textContent = s.others_intro;
  $("add").title = s.tips.add; $("addr").title = s.tips.add;
  $("others").innerHTML = s.others.map(o =>
    `<div class="pc"><b>${esc(o.title)}</b>${o.saved?`<button data-forget="${esc(o.host)}" title="${esc(s.tips.forget)}">Forget</button>`:""}</div>
     ${o.note?`<div class="note">${esc(o.note)}</div>`:""}
     ${o.keys.map(k=>`<div class="okey ${k.used?"used":k.free?"free":""}">
       <span class="game ${k.named?"":"unnamed"}">${esc(k.game)}</span>
       <span class="port">${esc(k.port)}</span>
       <span class="status"><span class="dot"></span>${esc(k.status)}</span></div>`).join("")}`
  ).join("") || `<div class="note">${esc(s.no_others)}</div>`;
}
const api = () => window.pywebview.api;
document.addEventListener("focusin", e => { if(e.target.tagName==="SELECT") open = true });
document.addEventListener("focusout", e => { if(e.target.tagName==="SELECT") open = false });
document.addEventListener("change", e => {
  if(e.target.dataset.id !== undefined){ open = false; e.target.blur();
    api().name_key(e.target.dataset.id, e.target.value).then(draw) }
  if(e.target.id==="startup") api().start_with_windows(e.target.checked).then(draw);
});
document.addEventListener("click", e => {
  if(e.target.dataset.find) api().find_game(e.target.dataset.find).then(draw);
  if(e.target.dataset.back) api().take_back(e.target.dataset.back).then(draw);
  if(e.target.id==="share") api().share().then(draw);
  if(e.target.dataset.forget) api().forget_other(e.target.dataset.forget).then(draw);
  if(e.target.id==="add"){ const v=$("addr").value; $("addr").value="";
    api().add_other(v).then(draw) }
});
window.addEventListener("pywebviewready", () => {
  const tick = () => api().state().then(draw);
  tick(); setInterval(tick, 1500);
});
</script></body></html>"""


def page():
    try:
        with open(KEY_PICTURE, "rb") as f:
            pic = "data:image/png;base64," + base64.b64encode(f.read()).decode()
    except OSError:
        pic = ""
    return PAGE.replace("__PICTURE__", pic)


def _tray(on_open, on_quit):
    """The notification-area icon, or None without pystray."""
    try:
        import pystray
        from PIL import Image
        image = Image.open(KEY_PICTURE)
        icon = pystray.Icon(
            "pad-key-server", image, TITLE,
            pystray.Menu(
                pystray.MenuItem("Open", lambda *_: on_open(), default=True),
                pystray.MenuItem("Quit", lambda *_: on_quit())))
        icon.run_detached()
        return icon
    except Exception:                                      # noqa: BLE001
        return None


def _keep_icon_shown(stop):
    try:
        core.keep_icon_shown(TITLE, stop=stop)
    except Exception:                                      # noqa: BLE001
        pass


def _as_pad_key_server(hidden):
    """Started on plain pythonw.exe (a sign-in start or shortcut from before
    PAD-1949) while ``PAD Key Server.exe`` is there: bring the sign-in start
    up to date and start again as PAD Key Server, the name Windows shows for
    the tray icon.  True when the new one is on its way."""
    if sys.platform != "win32" or getattr(sys, "frozen", False):
        return False
    from . import winexe
    exe = winexe.beside()
    if not exe or os.path.normcase(os.path.abspath(sys.executable)) ==             os.path.normcase(exe):
        return False
    try:
        core.refresh_start_with_windows()
    except Exception:                                      # noqa: BLE001
        pass
    import subprocess
    try:
        subprocess.Popen(core.start_command(hidden=hidden), close_fds=True)
    except OSError:
        return False                    # run as we are
    return True


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    hidden = "--hidden" in argv
    if "--no-window" not in argv and _as_pad_key_server(hidden):
        return 0
    directory = core.Directory()
    if not directory.open():
        # one key server a PC: the one running shows its window instead
        if not hidden:
            core.ask_show()
        return 0
    stop = threading.Event()
    directory.refresh()
    threading.Thread(target=directory.serve, args=(stop,), daemon=True,
                     name="pad-keyserver-directory").start()
    if "--no-window" in argv:           # the directory alone (tests, proofs)
        directory.on_view = Api(directory).state
        directory.on_quit = stop.set
        try:
            while not stop.wait(1.0):
                pass
        except KeyboardInterrupt:
            pass
        directory.close()
        return 0
    api = Api(directory)
    try:
        core.refresh_start_with_windows()
    except Exception:                                      # noqa: BLE001
        pass
    import webview
    # PAD-1949: a taskbar group of the key server's own (it shared PAD's,
    # so its window sat on PAD's button and could not be pinned by itself)
    try:
        from ..webui import winbrand
        group = winbrand.app_id(base=winbrand.KEY_SERVER)
        winbrand.name_process(group)
    except Exception:                                      # noqa: BLE001
        winbrand = None
    directory.on_view = api.state
    win = webview.create_window(
        TITLE, html=page(), js_api=api, width=700, height=620,
        min_size=(560, 320), background_color="#15171A", hidden=hidden)
    state = {"quit": False, "shown": not hidden}
    # PAD-1961: an updated app asks, to start the new key server the same way
    directory.on_shown = lambda: state["shown"]

    def pin_props():
        # what pinning this window pins: PAD Key Server with the key icon,
        # started with its window
        if winbrand is not None:
            winbrand.brand_pin(win, group, core.start_command(hidden=False),
                               TITLE, KEY_ICON)

    def show():
        state["shown"] = True
        win.show()
        pin_props()
        try:
            win.restore()
        except Exception:                                  # noqa: BLE001
            pass

    def quit_():
        state["quit"] = True
        win.destroy()

    icon = _tray(show, quit_)
    if icon is not None:
        threading.Thread(target=_keep_icon_shown, args=(stop,), daemon=True,
                         name="pad-keyserver-icon").start()
    if icon is None and hidden:
        show()                          # nothing else would bring it back
    directory.on_show = show
    directory.on_quit = quit_

    def closing():
        if icon is None or state["quit"]:
            if winbrand is not None:
                winbrand.unbrand_main(win)    # as Windows asks of a closing
            return True                       # window
        win.hide()                      # the icon brings it back
        state["shown"] = False
        return False
    win.events.closing += closing
    win.events.shown += pin_props
    try:
        webview.start(private_mode=True,
                      icon=KEY_ICON if os.path.isfile(KEY_ICON) else None)
    finally:
        stop.set()
        api._search.close()             # a key lent to a search goes back
        if icon is not None:
            try:
                icon.stop()
            except Exception:                              # noqa: BLE001
                pass
        directory.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
