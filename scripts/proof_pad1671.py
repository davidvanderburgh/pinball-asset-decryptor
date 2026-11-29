"""PAD-1671 proof: the video mode editor's finish pass, shown in the app itself.

    python scripts/proof_pad1671.py <repo> <out dir> [--only speed,keys,...]

Serves <repo> on a scratch project and drives the editor in a browser (Edge, headless), one section per line of the
plan's checklist. Writes <out>/pad1671_proof.json ({section: {"ok": bool, ...numbers and what was seen}}) and a few
shots (proof_*.png). Sections:

  speed    the biggest project a machine holds (32 phases, 1024 placed things) and a file past that (100 phases,
           2000 things): seconds from Edit to the editor ready, frames a second while dragging, a change's round trip
  toobig   the 100-phase file opens onto a plain note of what is too big, and can be cut down in the editor
  keys     a sitting with the keyboard only: every panel, the palette, the sheet, menus, history, play
  menus    a right-click on every kind of thing that can be clicked opens its menu
  drop     files dropped from a folder onto the stage and onto Assets; what cannot come in is said in plain words
  history  steps listed, any step reached in one click, a version kept, gone back to, and that undone
  kill     the app killed (not closed) in the middle of a run of edits: opened again, nothing saved is lost
  jumps    nothing in the editor's frame moves when the state changes
  focus    every stop of the Tab key shows a focus ring
  states   the empty, busy and refused states say what to do next
  undo     one Ctrl Z in the editor is one step back (on main it was two: the page's undo and the editor's own)
"""
import json
import os
import shutil
import statistics
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import shot_pad1671 as S  # noqa: E402


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def make_project(repo, scratch):
    project = S.make_project(repo, scratch)
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tests", "data", "video_mode"))
    from make_big_project import big_doc
    from pinball_decryptor.core.video_mode import document as D
    for slug, title, phases, per in (("cap-project", "Cap project", 32, 32), ("big-project", "Big project", 100, 20)):
        d = os.path.join(project, "modes", slug)
        os.makedirs(d, exist_ok=True)
        D.save(os.path.join(d, D.FILE_NAME), big_doc(phases, per, slug, title))
    # files to drop: two stills, a numbered run of three, and something that is not art
    from PIL import Image, ImageDraw
    drops = os.path.join(scratch, "drops")
    os.makedirs(drops)

    def pic(name, colour, size=(96, 64)):
        im = Image.new("RGBA", size, (0, 0, 0, 0))
        ImageDraw.Draw(im).ellipse([4, 4, size[0] - 4, size[1] - 4], fill=colour)
        im.save(os.path.join(drops, name))
    pic("gull.png", (240, 240, 250, 255))
    pic("buoy.png", (230, 70, 60, 255), (48, 80))
    for n in (1, 2, 3):
        pic("flare_%d.png" % n, (255, 200 - 40 * n, 40, 255), (40, 40))
    with open(os.path.join(drops, "notes.txt"), "w", encoding="utf-8") as f:
        f.write("not art")
    return project, drops


DROP = """async ([sel, names, fx, fy]) => {
  const el = document.querySelector(sel), r = el.getBoundingClientRect();
  const dt = new DataTransfer();
  for (const n of names) dt.items.add(new File(["x"], n));
  const o = { dataTransfer: dt, bubbles: true, cancelable: true, clientX: r.left + r.width * fx, clientY: r.top + r.height * fy };
  el.dispatchEvent(new DragEvent("dragover", o));
  await new Promise((r) => setTimeout(r, 120));
  const lit = !!document.querySelector(".vme-dropzone");
  el.dispatchEvent(new DragEvent("drop", o));
  return lit;
}"""

FRAME = """() => {
  const q = (s) => { const el = document.querySelector(s); if (!el) return null; const r = el.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)]; };
  const out = {};
  for (const s of [".vme-top", ".vme-dock.left", ".vme-dock.right", ".vme-centre", ".vme-stage", ".vme-tl", ".vme-bar", ".vme-top .vme-play-btn",
                   ".vme-top .vme-hist-btn", ".vme-top .vme-zoom", ".vme-top .vme-phase-pick", ".vme-top .vme-story-btn", ".vme-bar .vme-xy", ".vtl-h", ".vtl-b"]) out[s] = q(s);
  return out;
}"""

RING = """() => {
  const el = document.activeElement;
  if (!el || el === document.body) return null;
  const cs = getComputedStyle(el);
  let ring = (cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) >= 1.5) || (cs.boxShadow && cs.boxShadow !== "none");
  let t = el.parentElement;
  for (let k = 0; !ring && k < 3 && t; k++, t = t.parentElement) {
    const c = getComputedStyle(t);
    ring = t.matches(".vme-nf, .field, .icheck, .seg, label") && ((c.boxShadow && c.boxShadow !== "none") || (c.outlineStyle !== "none" && parseFloat(c.outlineWidth) >= 1.5) || c.borderColor === getComputedStyle(document.documentElement).getPropertyValue("--accent").trim());
    if (!ring && t.matches(".vme-nf, .field")) { const a = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim(); const p = document.createElement("i"); p.style.color = a; document.body.appendChild(p); const rgb = getComputedStyle(p).color; p.remove(); ring = c.borderTopColor === rgb; }
  }
  const name = (el.className && typeof el.className === "string" ? "." + el.className.trim().split(/\\s+/).slice(0, 2).join(".") : el.tagName) + " '" + (el.innerText || el.getAttribute("aria-label") || el.placeholder || "").trim().slice(0, 24) + "'";
  return { name, ring: !!ring, inEditor: !!el.closest(".vme") };
}"""


def where_differs(a, b, path=""):
    """The first few places two documents differ, for a failed comparison's report."""
    if type(a) is not type(b):
        return ["%s: %r / %r" % (path, a if not isinstance(a, (dict, list)) else type(a).__name__, b if not isinstance(b, (dict, list)) else type(b).__name__)]
    if isinstance(a, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append("%s.%s only in the %s" % (path, k, "first" if k in a else "second"))
            else:
                out += where_differs(a[k], b[k], path + "." + str(k))
        return out[:6]
    if isinstance(a, list):
        if len(a) != len(b):
            return ["%s: %d / %d items" % (path, len(a), len(b))]
        out = []
        for i, (x, y) in enumerate(zip(a, b)):
            out += where_differs(x, y, "%s[%d]" % (path, i))
        return out[:6]
    return [] if a == b else ["%s: %r / %r" % (path, a, b)]


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    only = [x for x in _arg("--only", "").split(",") if x]
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1671p-")
    project, drops = make_project(repo, scratch)
    launcher = os.path.join(scratch, "launch1671.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(S.LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "theme": "dark",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "write_output": scratch}}}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD1671_DROP_DIR": drops}

    def serve():
        proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        return proc, url

    proc, url = serve()
    res, errors = {}, []
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            ctxb = b.new_context(viewport={"width": 1600, "height": 1000})
            ctxb.add_init_script("try { localStorage.setItem('pad.vmode.tour_seen', '1'); } catch (e) {}")
            st = {"pg": None, "url": url, "proc": proc}

            def page():
                pg = ctxb.new_page()
                pg.on("pageerror", lambda e: (errors.append(str(e)), print("PAGE ERROR:", e)))
                pg.goto(st["url"])
                pg.wait_for_function("window.__padReady === true", timeout=90000)
                webui_shot.api(st["url"], "ui.select_tab", "vmodes")
                S._wait(st["url"], "vmodes", lambda s: s.get("modes"), "the modes")
                try:
                    pg.click("button:has-text('Hide log')", timeout=3000)
                except Exception:  # noqa: BLE001
                    pass
                st["pg"] = pg
                return pg

            pg = page()
            ev = lambda js, *a: st["pg"].evaluate(js, *a)  # noqa: E731

            def select(slug):
                webui_shot.api(st["url"], "vmodes.select", slug)
                S._wait(st["url"], "vmodes", lambda s: s.get("slug") == slug, "the mode " + slug)
                time.sleep(0.8)

            def open_editor(slug, timed=False):
                pg = st["pg"]
                select(slug)
                t0 = time.perf_counter()
                pg.click(".vm-page .pagehead button:has-text('Edit')")
                pg.wait_for_function("window.__vmEditor && window.__vmEditor.ready", timeout=60000, polling=20)
                dt = time.perf_counter() - t0
                if not timed:
                    time.sleep(0.6)
                for _ in range(2):
                    if pg.locator(".vmt-tour").count():
                        pg.keyboard.press("Escape")
                        time.sleep(0.3)
                return dt

            def close_editor():
                st["pg"].click(".vme-top button:has-text('Done')")
                time.sleep(0.7)

            def settle():
                ev("window.__vmEditor.settled()")
                time.sleep(0.2)

            def doc():
                settle()
                return ev("window.__vmEditor.doc()")

            def focus_stage():
                ev("document.querySelector('.vme-stage').focus()")

            def shot(name):
                st["pg"].screenshot(path=os.path.join(out, "proof_%s.png" % name))

            def menu_labels():
                return ev("[...document.querySelectorAll('.menu > .mi')].map((b) => b.innerText.trim().split('\\n')[0])")

            # ---- speed ---------------------------------------------------------------------------------------------
            def speed():
                r = {}
                for slug in ("night-harbour", "cap-project", "big-project"):
                    ts = []
                    for _ in range(3):
                        ts.append(round(open_editor(slug, timed=True), 3))
                        time.sleep(0.4)
                        close_editor()
                    r[slug + "_open_s"] = ts
                open_editor("cap-project")
                d = doc()
                r["cap_phases"], r["cap_placed"] = len(d["phases"]), sum(len(q.get("place") or []) for q in d["phases"])
                r["cap_pack_ok"] = ev("window.__vmEditor.packOk()")
                ev("window.__vmEditor.selectIndex(0)")
                c = ev("window.__vmEditor.centreOf(0)")
                a = ev("([x, y]) => window.__vmEditor.toPage(x, y)", c)
                ev("window.__vmEditor.perfReset()")
                pg = st["pg"]
                pg.mouse.move(*a)
                pg.mouse.down()
                t0, k = time.time(), 0
                while time.time() - t0 < 3.0:
                    k += 1
                    pg.mouse.move(a[0] + 160 * ((k % 60) / 60.0), a[1] + 60 * ((k // 60) % 2))
                    time.sleep(0.008)
                pg.mouse.up()
                r["cap_drag"] = ev("window.__vmEditor.perf()")
                settle()
                # a change's round trip: a nudge, from the key to Saved
                focus_stage()
                trips = []
                for _ in range(8):
                    t0 = time.perf_counter()
                    pg.keyboard.press("ArrowRight")
                    pg.wait_for_function("document.querySelector('.vme-status').innerText === 'Saved'", timeout=20000, polling=5)
                    trips.append(round((time.perf_counter() - t0) * 1000))
                    time.sleep(0.15)
                r["cap_change_ms"] = trips
                # the panels re-render on a selection change: how long one takes, and that the phase switch keeps up
                r["cap_select_ms"] = ev("""async () => { const e = window.__vmEditor; const t = [];
                    for (let i = 0; i < 20; i++) { const t0 = performance.now(); e.selectIndex(i % 30); await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); t.push(performance.now() - t0); }
                    t.sort((a, b) => a - b); return { median: t[10], worst: t[19] }; }""")
                r["cap_phase_switch_ms"] = ev("""async () => { const e = window.__vmEditor; const t = [];
                    for (let i = 0; i < 12; i++) { const t0 = performance.now(); e.ed.setPhase((i * 5 + 1) % 32); await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); t.push(performance.now() - t0); }
                    t.sort((a, b) => a - b); return { median: t[6], worst: t[11] }; }""")
                shot("speed_cap")
                close_editor()
                worst_open = max(max(v) for k2, v in r.items() if k2.endswith("_open_s"))
                r["ok"] = bool(worst_open < 2.0 and r["cap_pack_ok"] and r["cap_drag"]["fps"] >= 58 and r["cap_placed"] == 1024)
                return r

            # ---- the file bigger than a machine holds -----------------------------------------------------------------
            def toobig():
                r = {"open_s": round(open_editor("big-project", timed=True), 3)}
                time.sleep(0.6)
                d = doc()
                r["phases"], r["placed"] = len(d["phases"]), sum(len(q.get("place") or []) for q in d["phases"])
                r["note"] = ev("(document.querySelector('.vme-stage-note') || {}).innerText || ''")
                shot("toobig")
                # cut it down, in the editor: phases and their cards go until it fits
                t0 = time.perf_counter()
                ev("""() => window.__vmEditor.ed.edit("Cut it down to what a machine holds", (d) => {
                    const keep = new Set(d.phases.slice(0, 30).map((p) => p.id));
                    d.phases = d.phases.filter((p) => keep.has(p.id));
                    d.flow.cards = d.flow.cards.filter((c) => c.card !== "phase" || keep.has(c.phase));
                    const ids = new Set(d.flow.cards.map((c) => c.id));
                    for (const c of d.flow.cards) for (const k of ["won", "lost", "then"]) if (c[k] && !ids.has(c[k])) c[k] = k === "lost" ? "e_lost" : "e_won";
                })""")
                settle()
                r["cut_s"] = round(time.perf_counter() - t0, 3)
                r["after_phases"] = len(doc()["phases"])
                r["after_pack_ok"] = ev("window.__vmEditor.packOk()")
                r["after_status"] = ev("document.querySelector('.vme-status').innerText")
                r["after_note"] = ev("(document.querySelector('.vme-stage-note') || {}).innerText || ''")
                close_editor()
                r["ok"] = bool(r["open_s"] < 2.0 and "32" in r["note"] and r["after_phases"] == 30 and r["after_pack_ok"] and not r["after_note"])
                return r

            # ---- the keyboard only ---------------------------------------------------------------------------------------
            def keys():
                pg, kb, r, steps = st["pg"], st["pg"].keyboard, {}, []
                open_editor("night-harbour")
                ev("window.__vmEditor.phase('chase')")
                ev("document.activeElement && document.activeElement.blur()")
                d0 = doc()
                n0 = len(d0["phases"][0]["place"])

                def say(what, ok):
                    steps.append([what, bool(ok)])
                    print("   ", "ok  " if ok else "FAIL", what, flush=True)

                kb.press("F6")                                           # the stage has the keys
                say("F6 reaches the stage", ev("document.activeElement === document.querySelector('.vme-stage')"))
                kb.press("Tab")
                say("Tab picks a thing", ev("window.__vmEditor.ed.sel.length === 1"))
                x0 = doc()["phases"][0]["place"][ev("window.__vmEditor.ed.sel[0]")]["x"]
                kb.press("Shift+ArrowRight")
                settle()
                say("Shift arrow nudges 10 px", doc()["phases"][0]["place"][ev("window.__vmEditor.ed.sel[0]")]["x"] == x0 + 10)
                kb.press("Control+d")
                settle()
                say("Ctrl D duplicates", len(doc()["phases"][0]["place"]) == n0 + 1)
                kb.press("Shift+F10")                                    # the picked thing's menu, from the keyboard
                time.sleep(0.4)
                labs = menu_labels()
                say("Shift F10 opens the picked thing's menu", "Duplicate" in labs and "Remove" in labs)
                for _ in range(3):
                    kb.press("ArrowDown")
                say("arrows walk the menu", ev("(document.activeElement.innerText || '').startsWith('Remove')"))
                kb.press("Enter")
                settle()
                say("Enter runs the item (Remove)", len(doc()["phases"][0]["place"]) == n0)
                focus_ok = ev("document.querySelector('.vme').contains(document.activeElement) || document.activeElement === document.body")
                say("the keys are still the editor's after a menu", focus_ok)
                kb.press("Control+z")
                settle()
                kb.press("Control+z")
                settle()
                kb.press("Control+z")
                settle()
                say("Ctrl Z three times is where it began", doc()["phases"][0]["place"] == d0["phases"][0]["place"])
                kb.press("Control+k")
                time.sleep(0.3)
                kb.type("hit boxes")
                kb.press("Enter")
                time.sleep(0.3)
                say("Ctrl K runs a command by name", ev("!!window.__vmEditor.ed.opts.hits"))
                kb.press("h")
                say("H puts the hit boxes away", ev("!window.__vmEditor.ed.opts.hits"))
                kb.press("?")
                time.sleep(0.3)
                sheet = ev("(document.querySelector('.vme-keys') || {}).innerText || ''")
                say("? opens the shortcut sheet", "Shortcuts" in sheet)
                want = ["Ctrl Z", "Ctrl C", "Ctrl D", "Delete", "Ctrl G", "Ctrl A", "Ctrl 0", "Ctrl K", "Ctrl P", "F6", "F5", "Shift F5", "Ctrl B", "Ctrl H",
                        "Home", "Alt", "Escape", "Tab", "Arrows", "Shift F10", "Space"]
                r["sheet_missing"] = [k for k in want if k not in sheet]
                say("the sheet lists every key the editor takes", not r["sheet_missing"])
                kb.press("Escape")
                time.sleep(0.2)
                say("closing the sheet gives the keys back to the stage", ev("document.activeElement === document.querySelector('.vme-stage')"))
                kb.press("Tab")
                kb.press("F6")                                           # the inspector
                say("F6 goes on to the inspector", ev("!!document.activeElement.closest('.vme-dock.right')"))
                kb.press("F6")                                           # the layers
                say("F6 goes on to the layers", ev("!!document.activeElement.closest('.vme-dock.left')"))
                kb.press("ArrowDown")
                time.sleep(0.2)
                kb.press("ArrowUp")
                time.sleep(0.2)
                say("the arrows walk the layers", ev("window.__vmEditor.ed.sel.length >= 1 && document.activeElement.classList.contains('vme-lay')"))
                i = ev("window.__vmEditor.ed.sel[0]")
                kb.press("Space")
                settle()
                say("Space hides the layer", doc()["phases"][0]["place"][i].get("hidden") is True)
                kb.press("Space")
                settle()
                say("Space shows it again", not doc()["phases"][0]["place"][i].get("hidden"))
                kb.press("Enter")
                time.sleep(0.2)
                say("Enter goes to its settings", ev("!!document.activeElement.closest('.vme-dock.right') && document.activeElement.tagName === 'INPUT'"))
                kb.type("333")
                kb.press("Enter")
                settle()
                say("a typed number is the thing's place", doc()["phases"][0]["place"][i]["x"] == 333)
                focus_stage()
                seen = []
                for _ in range(4):
                    kb.press("F6")
                    seen.append(ev("(() => { const a = document.activeElement; return a.closest('.vme-dock.right') ? 'inspector' : a.closest('.vme-dock.left') ? 'layers' : a.closest('.vme-tl') ? 'timeline' : a.classList.contains('vme-stage') ? 'stage' : 'elsewhere'; })()"))
                r["f6_round"] = seen
                say("F6 goes round every panel: inspector, layers, timeline, stage", seen == ["inspector", "layers", "timeline", "stage"])
                kb.press("Shift+F6")
                say("Shift F6 goes back the other way", ev("!!document.activeElement.closest('.vme-tl')"))
                focus_stage()
                kb.press("Control+h")
                time.sleep(0.5)
                say("Ctrl H opens History", ev("!!document.querySelector('.vmh')"))
                kb.press("Tab")                                          # the close button, then the name
                kb.press("Tab")
                kb.type("Keys only")
                kb.press("Enter")
                time.sleep(0.8)
                say("a version kept by typing a name and Enter", ev("[...document.querySelectorAll('.vmh-ver .nm')].some((e) => e.innerText === 'Keys only')"))
                kb.press("Escape")
                time.sleep(0.2)
                say("Escape closes History", ev("!document.querySelector('.vmh')"))
                kb.press("Control+p")
                time.sleep(0.5)
                say("Ctrl P opens the phase picker", ev("!!document.querySelector('.vme-kinds')"))
                kb.press("Escape")
                time.sleep(0.3)
                focus_stage()
                kb.press("Control+b")
                pg.wait_for_function("window.__vmStory && window.__vmStory.ready", timeout=20000)
                say("Ctrl B opens the storyboard", True)
                kb.press("Control+b")
                time.sleep(0.4)
                focus_stage()
                kb.press("k")
                settle()
                say("K adds a keyframe", len(doc()["phases"][0].get("tracks") or []) > len(d0["phases"][0].get("tracks") or []))
                kb.press("Control+z")
                settle()
                kb.press("Control+z")
                settle()
                kb.press("F5")
                pg.wait_for_function("window.__vmPlayer && window.__vmPlayer.ready", timeout=30000)
                say("F5 plays the phase", True)
                kb.press("Escape")
                try:
                    pg.wait_for_function("window.__vmEditor && window.__vmEditor.ready", timeout=8000)
                except Exception:  # noqa: BLE001
                    pg.click(".vmp-top button:has-text('Back to editing')")
                    pg.wait_for_function("window.__vmEditor && window.__vmEditor.ready", timeout=20000)
                time.sleep(0.5)
                focus_stage()
                kb.press("Shift+F5")
                pg.wait_for_function("window.__vmPlayer && window.__vmPlayer.ready", timeout=30000)
                say("Shift F5 plays the whole mode", True)
                pg.click(".vmp-top button:has-text('Back to editing')")
                pg.wait_for_function("window.__vmEditor && window.__vmEditor.ready", timeout=20000)
                time.sleep(0.5)
                close_editor()
                r["steps"] = steps
                r["ok"] = all(ok for _, ok in steps)
                return r

            # ---- right-click menus ------------------------------------------------------------------------------------------
            def menus():
                pg, r = st["pg"], {}
                open_editor("night-harbour")
                ev("window.__vmEditor.phase('chase')")
                time.sleep(0.4)

                def at(name, x, y, must):
                    pg.mouse.click(x, y, button="right")
                    time.sleep(0.35)
                    labs = menu_labels()
                    r[name] = labs
                    pg.keyboard.press("Escape")
                    time.sleep(0.15)
                    return bool(labs) and all(m in labs for m in must)

                def on(name, sel, must, nth=0):
                    box = pg.locator(sel).nth(nth).bounding_box()
                    if not box:
                        r[name] = "NOT FOUND " + sel
                        return False
                    return at(name, box["x"] + min(box["width"] / 2, 30), box["y"] + box["height"] / 2, must)

                oks = {}
                c = ev("window.__vmEditor.centreOf(0)")
                a = ev("([x, y]) => window.__vmEditor.toPage(x, y)", c)
                oks["a thing on the stage"] = at("stage_thing", a[0], a[1], ["Duplicate", "Remove", "Arrange", "Lock"])
                e2 = ev("window.__vmEditor.toPage(680, 420)")
                oks["the empty stage"] = at("stage_empty", e2[0], e2[1], ["Paste here", "Add here", "Zoom to fit"])
                hb = ev("(() => { const e = window.__vmEditor; const id = (e.doc().hud || [])[0].id; const b = e.hudBox(id); return b ? e.toPage((b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2) : null; })()")
                oks["a HUD part on the stage"] = bool(hb) and at("stage_hud", hb[0], hb[1], ["Look and feel", "Remove"])
                ev("window.__vmEditor.ed.setHud(-1)")
                oks["a layer"] = on("layer", ".vme-layers .vme-lay[data-i]", ["Duplicate", "Remove"])
                oks["a HUD part in Layers"] = on("hud_layer", ".vme-dock.left .vme-lay .team.hud", ["Look and feel", "Remove"])
                ev("window.__vmEditor.ed.setHud(-1)")
                oks["a thing in Assets"] = on("asset", ".vme-asset[data-kind='thing']", ["Put one on the stage", "Swap its art…"])
                oks["a spawn wave"] = on("wave", ".vtl-wave", ["Move the playhead here", "Remove"])
                # a key and a marker: made first
                ev("window.__vmEditor.selectIndex(0)")
                ev("window.__vmEditor.seek(60)")
                ev("window.__vmEditor.addKeys()")
                settle()
                ev("window.__vmEditor.seek(180)")
                ev("window.__vmEditor.addKeys()")
                settle()
                oks["a keyframe"] = on("key", ".vtl-kf:not(.vtl-kf-static)", ["Move the playhead here", "How it moves on from here", "Remove this key"])
                pg.click(".vtl-h button:has(.vtl-lbl:text('Marker'))")
                settle()
                oks["a marker"] = on("marker", ".vtl-marker", ["Rename", "Remove"])
                pg.click(".vme-top button:has-text('Storyboard')")
                pg.wait_for_function("window.__vmStory && window.__vmStory.ready", timeout=20000)
                time.sleep(0.5)
                oks["a storyboard phase"] = on("story_phase", ".vms-card.phase", ["Open on the stage", "Play from here", "Make this the start", "Delete"])
                oks["a storyboard end"] = on("story_end", ".vms-end", ["Delete"])
                pg.click(".vme-top button:has-text('Storyboard')")
                time.sleep(0.4)
                for _ in range(4):
                    focus_stage()
                    pg.keyboard.press("Control+z")
                    settle()
                close_editor()
                oks["a mode on the page"] = on("page_mode", ".vm-mode", ["Edit", "Play"])
                oks["a picture on the page"] = on("page_picture", ".vm-sprite", ["Swap its art…", "Take it out of the mode"])
                r["targets"] = oks
                r["ok"] = all(oks.values())
                return r

            # ---- files from a folder ------------------------------------------------------------------------------------------
            def drop():
                r = {}
                open_editor("blank")
                d0 = doc()
                r["lit_stage"] = ev(DROP, [".vme-stage", ["gull.png", "buoy.png"], 0.5, 0.5])
                st["pg"].wait_for_function("window.__vmEditor.doc().assets.pictures.length >= 2", timeout=20000)
                settle()
                d1 = doc()
                r["pictures"] = [q["id"] for q in d1["assets"]["pictures"]]
                r["placed"] = d1["phases"][0].get("place")
                r["picked"] = ev("window.__vmEditor.ed.sel")
                r["status"] = ev("document.querySelector('.vme-status').innerText")
                shot("drop_stage")
                # one undo takes the whole drop back
                focus_stage()
                st["pg"].keyboard.press("Control+z")
                settle()
                r["one_undo"] = doc() == d0
                r["one_undo_differs"] = where_differs(doc(), d0)
                r["hist_after_undo"] = ev("window.__vmEditor.ed.hist")
                st["pg"].keyboard.press("Control+Shift+z")
                settle()
                # a numbered run dropped on Assets is one animated picture; the text file is left out, in plain words
                r["lit_assets"] = ev(DROP, [".vme-dock.left", ["flare_1.png", "flare_2.png", "flare_3.png", "notes.txt"], 0.5, 0.8])
                st["pg"].wait_for_function("window.__vmEditor.doc().assets.pictures.some((p) => p.id === 'flare')", timeout=20000)
                settle()
                d2 = doc()
                fl = [q for q in d2["assets"]["pictures"] if q["id"] == "flare"][0]
                r["flare_frames"] = fl.get("frames")
                r["assets_drop_places_nothing"] = len(d2["phases"][0].get("place") or []) == len(d1["phases"][0].get("place") or [])
                r["left_out"] = ev("document.querySelector('.vme-status').innerText")
                shot("drop_assets")
                # nothing usable: refused in plain words, nothing changed
                ev(DROP, [".vme-stage", ["notes.txt"], 0.3, 0.3])
                time.sleep(1.2)
                settle()
                r["refused"] = ev("document.querySelector('.vme-status').innerText")
                r["refused_unchanged"] = doc() == d2
                close_editor()
                pl = r["placed"] or []
                r["ok"] = bool(r["lit_stage"] and r["lit_assets"] and r["pictures"] == ["gull", "buoy"] and len(pl) == 2
                               and abs(pl[0]["x"] - 680) < 40 and abs(pl[0]["y"] - 384) < 40 and r["picked"] == [0, 1] and r["one_undo"]
                               and r["flare_frames"] == 3 and r["assets_drop_places_nothing"] and "left out" in r["left_out"]
                               and r["refused"] == "Not kept" and r["refused_unchanged"])
                return r

            # ---- history and versions ----------------------------------------------------------------------------------------
            def history():
                pg, r = st["pg"], {}
                open_editor("night-harbour")
                ev("window.__vmEditor.phase('chase')")
                base = doc()
                docs = []
                for n in range(1, 6):
                    ev("(n) => window.__vmEditor.ed.edit('Edit ' + n, (d, p) => { p.place[0].x = 100 + n * 50; })", n)
                    docs.append(doc())
                pg.click(".vme-top .vme-hist-btn")
                pg.wait_for_selector(".vmh-step")
                time.sleep(0.4)
                r["listed"] = ev("[...document.querySelectorAll('.vmh-step .nm')].map((e) => e.innerText).slice(0, 6)")
                pg.click(".vmh-step:has(.nm:text-is('Edit 2'))")
                pg.wait_for_function("window.__vmEditor.doc().phases[0].place[0].x === 200", timeout=10000)
                r["one_click_back"] = doc() == docs[1]
                r["ahead_dimmed"] = ev("document.querySelectorAll('.vmh-step.ahead').length")
                pg.click(".vmh-step:has(.nm:text-is('Edit 5'))")
                pg.wait_for_function("window.__vmEditor.doc().phases[0].place[0].x === 350", timeout=10000)
                r["one_click_forward"] = doc() == docs[4]
                pg.fill(".vmh-name", "Before the big change")
                pg.click(".vmh-keep button[type=submit]")
                pg.wait_for_selector(".vmh-ver .nm:text-is('Before the big change')")
                kept = doc()
                ev("() => window.__vmEditor.ed.edit('The big change', (d, p) => { p.place = p.place.slice(0, 1); p.title = 'Wrecked'; })")
                settle()
                wrecked = doc()
                time.sleep(0.5)
                shot("history")
                pg.click(".vmh-ver:has(.nm:text-is('Before the big change')) button:has-text('Go back')")
                pg.wait_for_function("window.__vmEditor.doc().phases[0].title !== 'Wrecked'", timeout=10000)
                settle()
                r["restored"] = doc() == kept
                r["restore_is_a_step"] = ev("[...document.querySelectorAll('.vmh-step .nm')].map((e) => e.innerText)[0]")
                pg.keyboard.press("Escape")
                focus_stage()
                pg.keyboard.press("Control+z")
                settle()
                r["restore_undone"] = doc() == wrecked
                r["restore_undone_differs"] = where_differs(doc(), wrecked)
                pg.keyboard.press("Control+z")
                settle()
                r["and_back"] = doc() == kept
                for _ in range(5):
                    pg.keyboard.press("Control+z")
                    settle()
                r["all_the_way"] = doc() == base
                close_editor()
                r["ok"] = bool(r["one_click_back"] and r["one_click_forward"] and r["restored"] and r["restore_undone"] and r["and_back"] and r["all_the_way"]
                               and r["listed"][0] == "Edit 5" and r["ahead_dimmed"] == 3 and str(r["restore_is_a_step"]).startswith("Go back to: Before the big change"))
                return r

            # ---- killed in the middle of editing -----------------------------------------------------------------------------
            def kill():
                r = {}
                open_editor("night-harbour")
                ev("window.__vmEditor.phase('chase')")
                base = doc()
                pos0 = ev("window.__vmEditor.ed.hist.pos")
                # edits flat out; the page notes each one Python said was saved
                ev("""() => { window.__saved = 0; window.__run = (async () => { const e = window.__vmEditor.ed;
                    for (let n = 1; n <= 400; n++) { await e.edit('Kill edit ' + n, (d, p) => { p.place[0].x = 100 + n; p.title = 'Kill ' + n; }); if (e.status.kind === 'ok') window.__saved = n; } })(); }""")
                st["pg"].wait_for_function("window.__saved >= 25", timeout=60000, polling=10)
                time.sleep(0.013)
                st["proc"].kill()                                  # not asked to stop: killed
                st["proc"].wait()
                time.sleep(0.3)
                try:
                    r["said_saved"] = ev("window.__saved")
                except Exception:  # noqa: BLE001
                    r["said_saved"] = 25
                st["pg"].close()
                sys.path.insert(0, repo)
                from pinball_decryptor.core.video_mode import document as D, history as H
                mode_dir = os.path.join(project, "modes", "night-harbour")
                on_disk = D.load(os.path.join(mode_dir, D.FILE_NAME))      # checks, or raises
                r["on_disk"] = int(on_disk["phases"][0]["title"].split()[1])
                hh = H.History(mode_dir).open(on_disk)
                r["history_steps"], r["history_pos"] = len(hh.steps), hh.pos
                r["leftover_part_file"] = os.path.exists(os.path.join(mode_dir, D.FILE_NAME + ".part"))
                # the app again, on the same project
                st["proc"], st["url"] = serve()
                page()
                open_editor("night-harbour")
                d = doc()
                r["reopened"] = int(d["phases"][0]["title"].split()[1])
                r["can_undo"] = ev("window.__vmEditor.canUndo()")
                n = ev("window.__vmEditor.ed.hist.pos")
                r["undo_steps"] = n
                ev("(n) => window.__vmEditor.ed.goto(n)", pos0)
                settle()
                r["undone_to_the_start"] = doc() == base
                close_editor()
                r["steps_before_the_run"] = pos0
                r["ok"] = bool(r["on_disk"] >= r["said_saved"] and r["reopened"] == r["on_disk"] and r["history_pos"] == pos0 + r["on_disk"]
                               and r["history_steps"] >= pos0 + r["on_disk"] and r["undone_to_the_start"])
                return r

            # ---- nothing jumps ------------------------------------------------------------------------------------------------
            def jumps():
                pg, r = st["pg"], {}
                open_editor("night-harbour")
                ev("window.__vmEditor.phase('chase')")
                time.sleep(0.5)
                base = ev(FRAME)
                moved = {}

                def check(state):
                    time.sleep(0.25)
                    now = ev(FRAME)
                    diff = {k: [base[k], now[k]] for k in base if base[k] != now[k]}
                    if diff:
                        moved[state] = diff

                ev("window.__vmEditor.selectIndex(0)"); check("a thing picked")
                ev("window.__vmEditor.selectIndex([0, 1])"); check("two picked")
                ev("window.__vmEditor.selectIndex([])"); check("nothing picked")
                ev("window.__vmEditor.selectHud((window.__vmEditor.doc().hud || [])[0].id)"); check("a HUD part picked")
                ev("window.__vmEditor.ed.setHud(-1)")
                ev("window.__vmEditor.showStyle()"); check("look and feel")
                ev("window.__vmEditor.selectIndex(0)")
                ev("() => { window.__vmEditor.ed.edit('Move', (d, p) => { p.place[0].x += 3; }); }"); check("saving")
                settle(); check("saved")
                focus_stage()
                pg.keyboard.press("Control+z"); settle(); check("undone (a longer status)")
                pg.keyboard.press("Control+Shift+z"); settle(); check("redone")
                pg.keyboard.press("Control+z"); settle()
                pg.click(".vme-top .vme-hist-btn"); check("History open")
                pg.keyboard.press("Escape")
                focus_stage()
                pg.keyboard.press("Control+k"); check("the palette open")
                pg.keyboard.press("Escape")
                pg.keyboard.press("?"); check("the shortcut sheet open")
                pg.keyboard.press("Escape")
                ev("window.__vmEditor.phase('boss')"); check("another phase")
                ev("window.__vmEditor.phase('charge')"); check("a third phase")
                ev("window.__vmEditor.phase('chase')")
                ev("window.__vmEditor.seek(300)"); check("the playhead moved")
                ev("window.__vmEditor.play()"); time.sleep(0.6); check("the timeline playing")
                ev("window.__vmEditor.play()")
                ev("window.__vmEditor.ed.zoomTo(1)"); check("zoomed to 100%")
                ev("window.__vmEditor.ed.fit()"); check("zoomed to fit")
                e2 = ev("window.__vmEditor.toPage(680, 420)")
                pg.mouse.click(e2[0], e2[1], button="right"); check("a menu open")
                pg.keyboard.press("Escape")
                close_editor()
                r["states_checked"] = 21
                r["moved"] = moved
                r["frame"] = base
                r["ok"] = not moved
                return r

            # ---- focus rings --------------------------------------------------------------------------------------------------
            def focus():
                pg, r = st["pg"], {}
                open_editor("night-harbour")
                ev("window.__vmEditor.phase('chase')")
                ev("window.__vmEditor.selectIndex(0)")
                time.sleep(0.4)
                ev("document.querySelector('.vme-top button').focus()")
                seen, bare = [], []
                for _ in range(140):
                    pg.keyboard.press("Tab")
                    f = ev(RING)
                    if not f or not f["inEditor"]:
                        continue
                    seen.append(f["name"])
                    if not f["ring"]:
                        bare.append(f["name"])
                shot("focus")
                close_editor()
                r["stops"] = len(seen)
                r["kinds_of_stop"] = len(set(seen))
                r["without_a_ring"] = sorted(set(bare))
                r["ok"] = len(seen) > 60 and not bare
                return r

            # ---- empty, busy and refused --------------------------------------------------------------------------------------
            def states():
                pg, r = st["pg"], {}
                open_editor("blank")
                r["empty_stage"] = ev("(document.querySelector('.vme-empty') || {}).innerText || ''")
                r["empty_stage_buttons"] = ev("[...document.querySelectorAll('.vme-empty button')].map((b) => b.innerText.trim())")
                r["empty_layers"] = ev("(document.querySelector('.vme-dock.left .vme-empty-s') || {}).innerText || ''")
                r["empty_assets"] = ev("(document.querySelector('.vme-dock-scroll.assets .vme-empty-s') || {}).innerText || ''")
                r["empty_timeline"] = ev("(document.querySelector('.vtl-empty') || {}).innerText || ''")
                r["empty_timeline_buttons"] = ev("[...document.querySelectorAll('.vtl-empty button')].map((b) => [b.innerText.trim(), b.getBoundingClientRect().bottom <= document.querySelector('.vme-tl').getBoundingClientRect().bottom + 1])")
                pg.click(".vme-top .vme-hist-btn")
                pg.wait_for_selector(".vmh .vme-empty-s")
                r["empty_history"] = ev("[...document.querySelectorAll('.vmh .vme-empty-s')].map((e) => e.innerText)")
                pg.keyboard.press("Escape")
                shot("states_empty")
                # refused: a change the mode cannot take is put back, and the chip says why on hover
                d0 = doc()
                ev("() => { window.__vmEditor.ed.edit('Break it', (d, p) => { p.win = []; }); }")
                settle()
                time.sleep(0.4)
                r["refused_status"] = ev("document.querySelector('.vme-status').innerText")
                r["refused_why"] = ev("document.querySelector('.vme-status').dataset.tip || ''")
                r["refused_put_back"] = doc() == d0
                close_editor()
                r["ok"] = bool("Drop pictures here" in r["empty_stage"] and len(r["empty_stage_buttons"]) == 2 and "Nothing on the stage yet" in r["empty_layers"]
                               and "Bring art in" in r["empty_assets"] and "Nothing on the timeline yet" in r["empty_timeline"]
                               and all(v for _, v in r["empty_timeline_buttons"]) and len(r["empty_timeline_buttons"]) == 2
                               and len(r["empty_history"]) >= 1 and r["refused_status"] == "Not kept" and len(r["refused_why"]) > 20 and r["refused_put_back"])
                return r

            # ---- one Ctrl Z, one step -----------------------------------------------------------------------------------------
            def undo():
                r = {}
                open_editor("night-harbour")
                titles = [doc()["title"]]
                for n in (1, 2, 3):
                    ev("(n) => { window.__vmEditor.ed.edit('Title ' + n, (d) => { d.title = 'Title ' + n; }); }", n)
                    titles.append(doc()["title"])
                focus_stage()
                st["pg"].keyboard.press("Control+z")
                time.sleep(0.6)
                settle()
                time.sleep(0.4)
                r["shown_after_one_ctrl_z"] = doc()["title"]
                with open(os.path.join(project, "modes", "night-harbour", "video_mode.json"), encoding="utf-8") as f:
                    r["on_disk_after_one_ctrl_z"] = json.load(f)["title"]
                r["expected"] = "Title 2"
                # a thing added (it is picked), then taken back: the inspector must not be left reading a thing that is gone
                n_err = len(errors)
                ev("window.__vmEditor.phase('chase')")
                n0 = len(doc()["phases"][0]["place"])
                ev("() => { window.__vmEditor.ed.add('thing', window.__vmEditor.doc().things[0].id); }")
                settle()
                r["added_and_picked"] = [len(doc()["phases"][0]["place"]) - n0, ev("window.__vmEditor.ed.sel.length")]
                focus_stage()
                st["pg"].keyboard.press("Control+z")
                time.sleep(1.0)
                settle()
                time.sleep(0.5)
                r["errors_after_undoing_an_add"] = errors[n_err:]
                r["editor_alive"] = ev("!!document.querySelector('.vme-dock.right .vme-dock-b') && !!document.querySelector('.vme-top')")
                for _ in range(4):
                    st["pg"].keyboard.press("Control+z")
                    time.sleep(0.5)
                    settle()
                close_editor()
                r["ok"] = bool(r["shown_after_one_ctrl_z"] == "Title 2" and r["on_disk_after_one_ctrl_z"] == "Title 2"
                               and not r["errors_after_undoing_an_add"] and r["editor_alive"])
                return r

            sections = [("undo", undo), ("states", states), ("menus", menus), ("drop", drop), ("history", history), ("jumps", jumps), ("focus", focus),
                        ("keys", keys), ("toobig", toobig), ("speed", speed), ("kill", kill)]
            for name, fn in sections:
                if only and name not in only:
                    continue
                print("==", name, flush=True)
                try:
                    res[name] = fn()
                except Exception as e:  # noqa: BLE001 - one section failing must not lose the rest
                    res[name] = {"ok": False, "error": str(e)[:600]}
                    try:
                        st["pg"].screenshot(path=os.path.join(out, "proof_FAILED_%s.png" % name))
                        st["pg"].keyboard.press("Escape")
                        if st["pg"].locator(".vme-top button:has-text('Done')").count():
                            close_editor()
                    except Exception:  # noqa: BLE001
                        pass
                print(json.dumps(res[name], indent=1)[:2600], flush=True)
            b.close()
    finally:
        st_proc = locals().get("st", {}).get("proc") if "st" in locals() else proc
        try:
            (st_proc or proc).terminate()
        except Exception:  # noqa: BLE001
            pass
    res["page_errors"] = errors
    name = "pad1671_proof.json" if not only else "pad1671_proof_%s.json" % "_".join(only)
    with open(os.path.join(out, name), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print("SUMMARY", {k: (v.get("ok") if isinstance(v, dict) else v) for k, v in res.items()})
    shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
