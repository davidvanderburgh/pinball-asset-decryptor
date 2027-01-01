"""The Test card tab (PAD-1279, DragonRR's second round: "remove this feature from the
Multi-boot section and make it independent ... as simple as possible").

One list - the pictures, videos, scenes and sounds ticked TEST in the Images, Video,
Scenes and Audio tabs, and files added here from the PC - and one button that makes a
small TEST CARD from any Stern Spike 2 card image: it boots straight into a menu (DEFAULT
PAD TEST CARD, IMAGES, VIDEOS, SCENES, SOUNDS, Color correction), with no game.  The
default PAD test card patterns are always on it.  The list is testcard_core's; the build
is multiboot_core's testcard_commands, run here step by step.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import types

from .base import TabService
from ..rpc import rpc, RpcError
from .. import compat
from .. import testcard_core as tc
from .. import testcard_preview as tcp
from ...core import pad_temp

# Simon (2026-11-26): "Layered tests have their own area rather than being grouped into videos" - their own list,
# after the scenes, as on the machine's TEST CARD menu (LAYERED SCENE TESTS)
SHOWN_KINDS = ("image", "video", "scene", "layered", "sound")
KIND_ORDER = {k: n for n, k in enumerate(SHOWN_KINDS)}
CARD_TYPES = [("Card images", "*.raw *.img"), ("All files", "*.*")]


class TestCardTab(TabService):
    ns = "testcard"
    key = "Test Card"
    label = "Test card"
    group = "Build"
    icon = "palette"

    def __init__(self, window):
        super().__init__(window)
        self._busy = False
        self._cancel = False
        self._proc = None
        self._lines = []
        self._pct = None
        self._step = ""
        self._msg = ("", "")
        self._pv_wanted = False         # shown until it is closed: leaving the tab only puts it away
        self._pv_timer = None

    # ------------------------------------------------------------ the page
    def on_show(self):
        self._pub()
        if self._pv_wanted:
            self._preview_start()

    def on_hide(self):
        self._preview_stop()

    def on_close(self):
        self._preview_stop()
        pv = self.__dict__.pop("_pv", None)
        if pv is not None:
            pv.close()

    def _tc_list_changed(self):
        self._pub()
        self._preview_soon()

    def _pub(self):
        lst = tc.shared()
        rows = []
        for i, it in enumerate(lst.items):
            rows.append({"i": i, "kind": "layered" if it.layers else it.kind, "label": it.label,
                         "from": it.game or os.path.basename(it.project.rstrip("/\\")) if it.project else "",
                         "where": (it.rel if it.project else it.path) + (
                             # the layered test: the scenes drawn over the clip
                             "  -  layered: %d scene%s over it (%s)" % (len(it.layers), "" if len(it.layers) == 1 else "s",
                                                                       ", ".join(it.layers)) if it.layers else ""),
                         "problem": tc.item_problem(it)})
        rows.sort(key=lambda r: KIND_ORDER[r["kind"]])        # stable: each list in its own order
        source_ok = bool(lst.source) and os.path.isfile(lst.source)
        from ...core import menu_network
        _wifi = menu_network.shown()
        self.set(rows=rows, counts=lst.counts(), source=lst.source,
                 source_ok=source_ok, out=lst.out,
                 # PAD-1586: the card it is made from is a Spike 3 one: its own words and route
                 s3=bool(source_ok and tc.is_spike3_source(lst.source)),  # parity: dispatch, each era has its own test card source
                 busy=self._busy, log=self._lines[-400:], pct=self._pct, step=self._step,
                 msg=list(self._msg), max=tc.MAX_ITEMS, full=len(lst.items) >= tc.MAX_ITEMS,
                 network=dict(lst.network, wifi_name=_wifi["name"]), wifi_open=_wifi["open"],
                 room_mib=tc.room_mib(lst.network), address=self._address())

    # ------------------------------------------------------------ network updates
    # Simon (2026-11-22): "we need the same feature on the test card... even more important" - a test card
    # updated over the network, like a game card (Network tab: remote access, Wi-Fi start-up, Send to machine)
    def _address(self):
        """The machine's address, as the Network tab has it (else the last one used), or ''."""
        try:
            addr = self.window.service("network").get("address")
            if addr:
                return str(addr)
        except Exception:                                       # noqa: BLE001
            pass
        try:
            from ...core import pad_ssh_key
            return pad_ssh_key.last_address() or ""
        except Exception:                                       # noqa: BLE001
            return ""

    @rpc(loop=False)
    def menu_wifi(self):
        """The saved Wi-Fi as a page may show it (name, open, multiboot - never the key), and the machine's address
        for a scan from it: for the Multi-boot tab's Menu settings, which share it."""
        from ...core import menu_network
        return dict(menu_network.shown(), address=self._address())

    @rpc
    def set_menu_multiboot(self, on):
        """Multi-boot cards get the menu network (Menu settings)."""
        from ...core import menu_network
        menu_network.save(multiboot=bool(on))
        return True

    @rpc(loop=False)
    def scan_wifi(self, where):
        """The Wi-Fi networks in reach (core/wifi_scan.py), from this computer (*where* "pc") or from the machine
        ("machine", over remote access): ``{"ok", "why", "networks", "current"}``. Off the UI loop: a scan takes
        seconds. Simon: "make sure they can still manually enter tho" - it only offers names."""
        from ...core import wifi_scan
        if where == "machine":
            return wifi_scan.scan_machine(self._address())
        return wifi_scan.scan_pc()

    @rpc
    def set_menu_wifi(self, name, password):
        """The Wi-Fi the test card joins with no game running (core/menu_network.py): *name* and *password* -> the
        name and its WPA key are kept, never the password; an empty *name* forgets it. Returns '' or why not."""
        from ...core import menu_network
        why = menu_network.set_wifi(name, password)     # one Wi-Fi for the Test card and Multi-boot tabs
        self._pub()
        return why

    @rpc
    def set_network(self, key, value):
        """One of the tab's network settings: room / room_gb / ssh / wifi / band5."""
        lst = tc.shared()
        if key not in tc.NETWORK_DEFAULTS:
            raise RpcError("no such setting: %s" % key)
        net = dict(lst.network)
        net[key] = value
        if key == "wifi" and not value:
            net["band5"] = False
        lst.network = tc.clean_network(net)
        lst.save()
        self._pub()
        return True

    # ------------------------------------------------------------ the preview (PAD-2726)
    # David: a preview of the menu beside the lists, worked with the machine's keys, each picture and clip shown as
    # the card will show it.  It is the card's own menu program, run on this PC (webui/testcard_preview.py).
    def _preview(self):
        pv = getattr(self, "_pv", None)
        if pv is None:
            from .. import multiboot_core as mbc
            from .. import preview_audio
            # on a Mac the container sees the app's cache folder, not the system's temp folder
            pv = self._pv = tcp.Preview(
                self._pub_preview, lambda: pad_temp.mkdtemp(
                    prefix="pad_testcard_view_", **({"dir": mbc._mac.cache_root()} if mbc._mac.enabled() else {})),
                self._preview_argv, audio=preview_audio.PreviewAudio, path=mbc.wsl)
            pv.volume(*self._preview_volume())
        return pv

    @staticmethod
    def _preview_volume():
        """The menu's own volume on a test card (50), at the previews' shared level (the Multi-boot tab's)."""
        from .. import multiboot_core as mbc
        gain, muted = mbc.load_preview_ctl()
        return int(round(50 * gain)), muted

    @staticmethod
    def _preview_argv(look, sounds, specs):
        """The command line of tools/spike2_emu/testcard_preview.sh, and how it is started."""
        from .. import multiboot_core as mbc
        if mbc._mac.enabled():
            # brought up and let go at once: the preview never keeps a build from restarting it
            mbc._mac.acquire((sounds,), (), mbc.rig_repo_dir())()
        line = mbc.shell_line(["bash", mbc.TOOL_DIR + "/testcard_preview.sh", look, mbc.wsl(sounds)] + specs,
                              mbc.wsl(mbc.repo_dir()), exe=None)
        argv = mbc._mac.exec_argv(line, stdin=True) if mbc._mac.enabled() else mbc.runtime.rehead(mbc.wsl_shell(line))
        return argv, mbc._rig.CREATE_FLAGS

    def _pub_preview(self):
        pv = getattr(self, "_pv", None)
        if pv is not None:
            from .. import multiboot_core as mbc
            self.set(pv=dict(pv.state, notes=list(pv.state["notes"]), muted=mbc.load_preview_ctl()[1]))

    def _preview_start(self):
        lst = tc.shared()
        look = "s3" if tc.is_spike3_source(lst.source) else "s2"  # parity: dispatch, each era has its own screen
        self._preview().start(lst.ordered(), look)

    def _preview_stop(self):
        timer, self._pv_timer = getattr(self, "_pv_timer", None), None
        if timer is not None:
            timer.cancel()
        pv = getattr(self, "_pv", None)
        if pv is not None:
            pv.stop()

    def _preview_soon(self):
        """The list or the card image changed: the preview starts again with it once the changes stop."""
        pv = getattr(self, "_pv", None)
        if pv is None or not pv.state["on"]:
            return
        if self._pv_timer is not None:
            self._pv_timer.cancel()

        def again():
            if pv.state["on"]:
                self._preview_start()
        self._pv_timer = threading.Timer(tcp.RESTART_AFTER, again)
        self._pv_timer.daemon = True
        self._pv_timer.start()

    def preview_frame(self, last, timeout):
        """The page server's /testcard picture."""
        pv = getattr(self, "_pv", None)
        return pv.frame(last, timeout) if pv is not None else None

    @rpc
    def preview_open(self):
        self._pv_wanted = True
        self._redraw_open_scenes(tc.shared())           # the open project's scenes as they are now, as a build does
        self._preview_start()
        return True

    @rpc
    def preview_close(self):
        self._pv_wanted = False
        self._preview_stop()
        return True

    @rpc(loop=False)
    def preview_key(self, name, down):
        pv = getattr(self, "_pv", None)
        return bool(pv is not None and pv.key(str(name), bool(down)))

    @rpc
    def preview_mute(self, on):
        from .. import multiboot_core as mbc
        mbc.write_preview_ctl(mbc.load_preview_ctl()[0], bool(on))
        self._preview().volume(*self._preview_volume())
        self._pub_preview()
        return True

    def _say(self, line, level=None):
        # *level*: the card helpers' log(text, level) (ssh_card.say_who_gets_in, menu_network, wifi_card) - Simon
        # (2026-11-26): "remote access could not be added: TestCardTab._say() takes 2 positional arguments but 3
        # were given"; the build's own log is plain lines
        self._lines.append(line)
        # Simon (2026-11-26): "It takes a really long time to make the test card with no feedback that anything is
        # going on" - while the items are made, each line is the step under the progress bar too (the log itself
        # is shut away under "What it did")
        if self._busy and isinstance(line, str) and line.startswith("test card: "):
            self._step = line[len("test card: "):]
        self._pub_soon()

    def _pub_soon(self, now=None):
        """Publish, at most four times a second while a build talks (the store is
        thread-safe; the log is resent whole)."""
        import time
        now = time.monotonic() if now is None else now
        if now - getattr(self, "_last_pub", 0.0) >= 0.25:
            self._last_pub = now
            self._pub()

    # ------------------------------------------------------------ the list
    def _changed(self):
        tc.changed(self.window)
        self._pub()
        return True

    @rpc
    def add_files(self):
        """Add files…: pictures, videos and sounds from the PC, as they are."""
        exts = " ".join("*" + e for e in sorted(set(tc.IMAGE_EXTS + tc.VIDEO_EXTS + tc.SOUND_EXTS)))
        paths = compat.filedialog.askopenfilenames(
            title="Pick pictures, videos and sounds for the test card",
            filetypes=[("Pictures, videos and sounds", exts), ("All files", "*.*")])
        if not paths:
            return False
        added, refused = tc.shared().add_files(list(paths))
        if refused:
            self._msg = ("warn", "Not added: " + "; ".join(
                "%s (%s)" % (os.path.basename(p), why) for p, why in refused[:4])
                + (" and %d more" % (len(refused) - 4) if len(refused) > 4 else ""))
        else:
            self._msg = ("", "")
        return self._changed() if added else (self._pub() or False)

    @rpc
    def remove(self, i):
        return tc.shared().remove(int(i)) and self._changed()

    @rpc
    def move(self, i, d):
        return tc.shared().move(int(i), int(d)) and self._changed()

    @rpc
    def rename(self, i, label):
        return tc.shared().rename(int(i), str(label or "")) and self._changed()

    @rpc
    def clear(self):
        tc.shared().clear()
        return self._changed()

    @rpc
    def pick_source(self):
        """Any Stern Spike 2 card image (the test card takes its boot and system from it),
        or a Spike 3 card image (a Spike 3 test card is that card, laid out for the menu)."""
        lst = tc.shared()
        path = compat.filedialog.askopenfilename(
            title="Pick a Stern Spike 2 or Spike 3 card image",
            initialdir=os.path.dirname(lst.source) if lst.source else None,
            filetypes=CARD_TYPES)
        if not path:
            return False
        lst.source = path
        lst.save()
        self._pub()
        self._preview_soon()
        return True

    # ------------------------------------------------------------ the build
    @rpc
    def send(self):
        """Send to machine…: build the test card, then send it to the machine over the network (the Network
        tab's machine): only the files that differ go, and the machine restarts into its test card menu."""
        if self._busy:
            return False
        lst = tc.shared()
        address = self._address()
        if not lst.network.get("ssh"):
            raise RpcError("Tick Remote access first: the test card you send must let this computer in again")
        if not address:
            raise RpcError("Find the machine on the Network tab first: the test card goes to the machine there")
        if self.window.cb.get("on_send_image") is None:
            raise RpcError("Send to machine is not available here")
        # Simon (2026-11-26): "create a card which is only a test card no multiboot (over the network)" - what the
        # machine runs is read first: a test card is updated, a PAD multi-boot card may be replaced (asked), a
        # one-game card too (Simon, 2026-11-27), each asked about first (its games are deleted)
        from ...core import remote_send as rs
        try:
            machine = rs.connect(address)
            try:
                kind = rs.machine_card_kind(machine)
            finally:
                machine.close()
        except rs.SendError as e:
            raise RpcError(str(e)) from None
        ready = tc.built_card(lst)
        out = lst.out if lst.out and os.path.isdir(os.path.dirname(os.path.abspath(lst.out))) and \
            os.path.normcase(os.path.abspath(lst.out)) != os.path.normcase(os.path.abspath(lst.source)) else ""
        if ready:
            first = ("The test card built as %s goes as it is: nothing in the list has changed since it was built."
                     % ready)
        elif out:
            first = "The test card is built first, as %s (replacing that file)." % out
        else:
            first = "The test card is built first (you are asked where to save it)."
        if kind == "menu":
            ask = ("Replace the multi-boot card on the machine at %s with this test card?\n\nThe machine runs a "
                   "PAD multi-boot card. Its menu and every game on it are deleted: afterwards the machine has only "
                   "the test card. Its remote access and settings are kept. Only the files that differ are copied, "
                   "then the machine restarts into the test card menu; leave it switched on until then.\n\nTo "
                   "have the games again, build the multi-boot card and send it from the Network tab.\n\n%s"
                   % (address, first))
        elif kind == "game":
            # Simon (2026-11-27): "whatever they write it must be possible to change it to anything else"
            ask = ("Replace the game on the machine at %s with this test card?\n\nThe machine runs a one-game "
                   "card. Its game is deleted: afterwards the machine has only the test card. Its remote access and "
                   "settings are kept. Only the files that differ are copied, then the machine restarts into the "
                   "test card menu; leave it switched on until then.\n\nTo have the game again, send its card image "
                   "from the Network tab.\n\n%s" % (address, first))
        else:
            ask = ("Send the test card to the machine at %s?\n\n%s\n\nThe machine runs a PAD test card. Only the "
                   "files that differ are copied, then the machine restarts into the test card menu; leave it "
                   "switched on until then." % (address, first))
        if not compat.messagebox.askyesno("Send test card to machine", ask, icon="warning"):
            return False
        self._replace_menu_card = kind in ("menu", "game")
        if ready:
            self._send_to = address
            self._finish(True, "", ready)
            return True
        return self.build(send_to=address, out=out)

    @rpc
    def grow(self):
        """Grow on the machine…: the test card the machine runs grows to fill its SD card (core/testcard_grow.py).
        Simon (2026-11-22): it "can be grown remotely but will require reboots".  The machine is read first, so
        the question says how big it gets; nothing changes until the user says yes."""
        if self._busy:
            return False
        address = self._address()
        if not address:
            raise RpcError("Find the machine on the Network tab first: the card it runs is the one grown")
        fn = self.window.cb.get("on_grow_test_card")
        if fn is None:
            raise RpcError("Grow on the machine is not available here")
        from ...core import remote_send as rs, testcard_grow as tg
        try:
            machine = rs.connect(address)
        except rs.SendError as e:
            raise RpcError(str(e)) from None
        try:
            p, need, free = tg.survey(machine)
        except rs.SendError as e:
            raise RpcError(str(e)) from None
        finally:
            machine.close()
        if need > free:
            raise RpcError("The machine's system partition has %s free, and /data and /dump need %s to be kept "
                           "safe while the card grows." % (rs._human(free), rs._human(need)))
        if not compat.messagebox.askyesno(
                "Grow the card on the machine",
                "Grow the card on the machine at %s to fill its %s SD card?\n\nIts games partition goes from %s to "
                "%s. The machine restarts once, and while it starts up it enlarges that partition and moves /data "
                "and /dump (a few minutes); leave it switched on until PAD says the grow is done.\n\nIts games, test "
                "files, remote access and settings are kept."
                % (address, rs._human(p.card * tg.SECTOR), rs._human(p.old[3][1] * tg.SECTOR),
                   rs._human(p.p3[1] * tg.SECTOR)), icon="warning"):
            return False
        fn(address)
        return True

    @rpc
    def build(self, send_to="", out=""):
        """Build test card… (and, from Send to machine…, send it to *send_to* once built; *out*: where, without
        asking - Send to machine… builds over the last card it built)"""
        if self._busy:
            return False
        lst = tc.shared()
        if not lst.source or not os.path.isfile(lst.source):
            raise RpcError("Pick a Stern Spike 2 or Spike 3 card image first: the test card is made from it")
        start = lst.out or os.path.join(os.path.dirname(lst.source), "pad_test_card.raw")
        out = str(out or "") or compat.filedialog.asksaveasfilename(
            title="Save the test card as", initialdir=os.path.dirname(start) or None,
            initialfile=os.path.basename(start), defaultextension=".raw", filetypes=CARD_TYPES)
        if not out:
            return False
        if os.path.normcase(os.path.abspath(out)) == os.path.normcase(os.path.abspath(lst.source)):
            raise RpcError("That is the card image it is made from: save the test card under another name")
        lst.out = out
        lst.save()
        self._redraw_open_scenes(lst)
        items = lst.ordered()
        from .. import multiboot_docker as mac
        if mac.enabled():               # the build may restart the container the preview runs in
            self._pv_wanted = False
            self._preview_stop()
        self._busy, self._cancel = True, False
        self._lines, self._pct, self._step = [], 0, "Getting the files ready"
        self._msg = ("", "")
        self._pub()
        self._send_to = str(send_to or "")
        self._build_sig = tc.build_signature(lst, items)
        threading.Thread(target=self._run, args=(lst.source, out, items, dict(lst.network)), daemon=True,
                         name="testcard").start()
        return True

    @rpc
    def cancel(self):
        self._cancel = True
        proc = self._proc
        if proc is not None:
            try:
                proc.kill()
            except Exception:                                   # noqa: BLE001
                pass
        from .. import multiboot_docker as mac
        if mac.enabled() and self._busy:
            threading.Thread(target=self._stop_container, args=(mac,), daemon=True).start()
        return True

    def _stop_container(self, mac):
        """The Mac half of Cancel: killing the ``docker exec`` client leaves the tool running in the
        container, and before the first step the container itself is being set up."""
        if not getattr(self, "_in_container", False):
            mac.cancel_build()
        elif mac.held() <= 1:
            mac.kill_running()
        else:                       # another page's run is in there too: only this card's tools
            mac.signal_running("[p]ad_testcard_")

    def _redraw_open_scenes(self, lst):
        """A ticked scene of the open project is drawn again now, so the card has its edits
        as they are today (a scene of another project goes as it was when ticked)."""
        try:
            text = self.window.service("text")
            svc = getattr(text, "scenes", None)
        except Exception:                                       # noqa: BLE001
            svc = None
        if svc is None or not getattr(svc, "assets_dir", ""):
            return
        here = tc.norm_dir(svc.assets_dir)
        for it in lst.items:
            if it.kind == "scene" and tc.norm_dir(it.project) == here:
                try:
                    if not getattr(svc, "_scenes", None):
                        svc.reload()
                    it.path = svc.render_resting_frame(it.rel, it.path or tc.scene_png_path(it.project, it.rel))
                except Exception as exc:                        # noqa: BLE001
                    self._lines.append("test card: scene %r could not be drawn again (%s): its picture "
                                       "from when it was ticked goes" % (it.label, exc))
        lst.save()

    def _run(self, source, out, items, net=None):
        from .. import multiboot_core as mbc
        # on a Mac the container sees the app's cache folder, not the system's temp folder
        work = pad_temp.mkdtemp(prefix="pad_testcard_",
                                **({"dir": mbc._mac.cache_root()} if mbc._mac.enabled() else {}))
        ok, why = False, ""
        try:
            s3 = tc.is_spike3_source(source)  # parity: dispatch, each era has its own test card builder
            if s3:  # parity: dispatch, each era has its own test card builder
                # PAD-2147: a Spike 3 test card has remote access and the menu's Wi-Fi, but no extra room and
                # no Wi-Fi start-up
                net = tc.clean_network(net)
                if net["room"] or net["wifi"]:
                    self._say("test card: " + tc.S3_NO_NETWORK)
                net = dict(tc.NETWORK_DEFAULTS, ssh=net["ssh"])
            staged = tc.stage(items, os.path.join(work, "files"), None, log=self._say,
                              cancel=lambda: self._cancel, clips=not s3)  # parity: Spike 3 test card has no clips
            if self._cancel:
                why = "canceled"
                return
            self._say("test card: %d of %d item%s, and the default PAD test card"
                      % (len(staged), len(items), "" if len(items) == 1 else "s"))
            sel = os.environ.get("PAD_MULTIBOOT_SELECTOR") or (
                # parity: dispatch, each era has its own selector
                mbc.backend_for("s3").selector_default if s3 else mbc.DEFAULT_SELECTOR_DIR)
            form = types.SimpleNamespace(images=[types.SimpleNamespace(path=source)], volume=50,
                                         selector_dir=sel, tests=[],
                                         # parity: dispatch, each era has its own platform name
                                         platform="s3" if s3 else "stern", colour_profiles={})
            media = os.path.join(work, "media")
            cmds = mbc.testcard_commands(form, out, media, test_specs=tc.test_specs(staged, mbc.wsl),
                                         p3_mib=tc.room_mib(net))
            if mbc._mac.enabled():
                self._step = "Getting the Linux toolbox ready (the first time takes a few minutes)"
                self._pub_soon()
            try:
                with mbc._mac.session((source, out), (source,), mbc.rig_repo_dir(), log=self._say,
                                      cancelled=lambda: self._cancel):
                    self._in_container = True
                    ok, why = self._steps(mbc, cmds)
            except mbc._mac.Cancelled:
                why = "canceled"
            finally:
                self._in_container = False
            if ok and not self._cancel:
                ok, why = self._extras(source, out, tc.clean_network(net))
        except Exception as exc:                                # noqa: BLE001
            why = str(exc)
        finally:
            shutil.rmtree(work, ignore_errors=True)
            self._finish(ok, why, out)

    def _extras(self, source, out, net):
        """Remote access and Wi-Fi start-up onto the built card, as a game card gets them (pipeline.py): a
        marker beside the image says it is unfinished until both are on."""
        from ...core import card_extras, ssh_card, wifi_card
        marker = str(ssh_card.pending_marker(out))
        if not net["ssh"] and not net["wifi"]:
            # an earlier build's marker (its remote access failed) would refuse this card, written afresh
            # without either, as unfinished
            if os.path.exists(marker):
                os.remove(marker)
            return True, ""
        step = "Remote access"
        try:
            with open(marker, "w", encoding="utf-8") as f:
                f.write("Incomplete SSH preparation; do not flash this image.\n")
            if net["ssh"]:
                self._step = "Adding remote access"
                self._pub_soon()
                note = ssh_card.apply_to_build(
                    source, out, {"enabled": True,
                                  "public_keys": card_extras.validate_keys(card_extras.with_pad_key(""))},
                    log=self._say, cancel=lambda: self._cancel)
                if note:
                    self._say("test card: " + note)
                # Simon (2026-11-26): reachable with no game running - the wired port, and the Wi-Fi given here
                step = "The menu network"
                self._step = "Adding the menu network"
                self._pub_soon()
                from ...core import menu_network
                note = menu_network.apply_to_build(source, out, menu_network.saved(),
                                                   log=self._say, cancel=lambda: self._cancel)
                self._say("test card: " + note)
            if net["wifi"]:
                step = "Wi-Fi start-up"
                self._step = "Adding Wi-Fi start-up"
                self._pub_soon()
                note = wifi_card.apply_to_build(source, out, {"enabled": True, "band5": bool(net["band5"])},
                                                log=self._say, cancel=lambda: self._cancel)
                if note:
                    self._say("test card: " + note)
        except Exception as exc:                                # noqa: BLE001
            return False, "%s could not be added: %s" % (step.lower(), exc)
        os.remove(marker)
        return True, ""

    STEP_WORDS = {"selector": "Getting the menu program ready", "prepare": "Converting the files",
                  "testcard": "Writing the card"}

    def _steps(self, mbc, cmds):
        texts = {}
        n = len(cmds)
        for k, (label, argv) in enumerate(cmds):
            if self._cancel:
                return False, "canceled"
            self._step = self.STEP_WORDS.get(label, label)
            self._pct = int(100 * k / n)
            self._pub_soon()
            if callable(argv):
                argv = argv(texts)
            root_line = argv if isinstance(argv, mbc._root.RootLine) else None
            argv = mbc.runtime.rehead(argv)
            if mbc._mac.enabled():
                argv = mbc._mac.remap_argv(argv)
            self._say("$ " + argv[-1])
            if root_line is not None:
                proc = mbc._root.start(root_line, preview=False)
            else:
                proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        creationflags=mbc._rig.CREATE_FLAGS)
            self._proc = proc
            lines = []
            for raw in proc.stdout:
                line = raw.decode("utf-8", "replace").rstrip()
                tick = mbc.parse_progress(line)
                if tick is not None:
                    continue
                lines.append(line)
                self._say(line)
            rc = proc.wait()
            self._proc = None
            texts[label] = "\n".join(lines)
            if self._cancel:
                return False, "canceled"
            if rc != 0:
                last = next((l for l in reversed(lines) if l.strip()), "")
                return False, "%s stopped (exit %d)%s" % (self._step.lower(), rc,
                                                          (": " + last) if last else "")
        return True, ""

    def _finish(self, ok, why, out):
        self._busy, self._proc, self._pct, self._step = False, None, (100 if ok else None), ""
        self._last_pub = 0.0
        send_to, self._send_to = getattr(self, "_send_to", ""), ""
        sig, self._build_sig = getattr(self, "_build_sig", ""), ""
        if ok and sig and os.path.isfile(out):
            try:
                tc.note_built(tc.shared(), out, sig)
            except OSError:
                pass
        if ok and send_to:
            # the app's own Send (the Network tab's): its progress, log and finish are the app's
            self._msg = ("ok", "Test card built: %s. Sending it to the machine at %s: the status bar and the "
                               "log follow it, and the machine restarts into the test card menu when it is done."
                         % (out, send_to))
            self._pub_soon()
            fn = self.window.cb.get("on_send_image")
            replace, self._replace_menu_card = getattr(self, "_replace_menu_card", False), False
            if fn is not None:
                if replace:
                    fn(out, send_to, replace_menu_card=True)
                else:
                    fn(out, send_to)
            return
        if ok:
            size = os.path.getsize(out) / float(1 << 30) if os.path.exists(out) else 0
            self._msg = ("ok", "Test card built: %s (%.2f GB). Write it to a card like any card image; "
                               "it boots %s into the TEST CARD menu." % (
                                   out, size, "your Stern Spike 3 machine"
                                   # parity: dispatch, each era has its own wording
                                   if tc.is_spike3_source(tc.shared().source) else "any Stern Spike 2 machine"))
        elif why == "canceled":
            self._msg = ("warn", "Test card canceled. %s is unfinished." % os.path.basename(out))
        else:
            self._msg = ("bad", "The test card was not built: %s" % why)
        self._pub_soon()


TAB = TestCardTab
