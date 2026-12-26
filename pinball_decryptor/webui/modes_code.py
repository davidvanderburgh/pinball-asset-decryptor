"""PAD-2495: a mode's own code on the Modes page of every maker whose modes PAD's shared runtimes run.

:func:`code` makes the page mixin a maker's Modes page adds: ``<ns>_code_text`` / ``<ns>_code_save`` for the editor,
``<ns>_code_api`` (opens the file that lists every call), ``<ns>_code_brief`` (what to paste to a coding agent), and
``_<ns>_code_parts`` for the page's state. The logic is plugins/mode_code.py; code that has to be built is built in the
app's Linux on a worker, as Jersey Jack's C++ is (webui/modes_jjp.py)."""
import os
import subprocess
import sys
import threading

from ..plugins import mode_code as MCO
from .rpc import rpc


def code(ns, api):
    """The mixin for the page whose calls start ``ns``; *api*() is the maker's custom_modes."""
    def attr(self, name):
        return getattr(self, "_%s_%s" % (ns, name))

    def jobs(self):
        return self.__dict__.setdefault("_%s_code_job" % ns, {"running": False, "ok": True, "msg": "", "lines": []})

    def _state(self):
        label = attr(self, "label")
        return dict(jobs(self), stale=MCO.stale(api(), label) if label else [])

    def _parts(self):
        return {"code_lang": MCO.state(api(), attr(self, "label")), "code": _state(self)}

    def code_text(self):
        """The open mode's code (CEditor's read)."""
        try:
            return MCO.read_code(api(), attr(self, "need")(), attr(self, "file"))
        except (OSError, ValueError) as e:
            return {"text": "", "error": str(e)}

    def code_save(self, text):
        """The open mode's code, saved; checked at once, and built where the game loads a built file."""
        try:
            path = MCO.path_of(api(), attr(self, "need")(), attr(self, "file"))
            if not path:
                return {"ok": False, "error": "This mode has no code."}
            MCO.write(path, text or "")
        except (OSError, ValueError) as e:
            return {"ok": False, "error": str(e)}
        attr(self, "publish")(check=attr(self, "check_state")(), code=_state(self))
        _build(self)
        return {"ok": True}

    def code_api(self):
        lg = MCO.lang(api(), attr(self, "need")())
        if lg:
            self.open_path(lg.api)

    def code_brief(self):
        """The text the page copies for a coding agent."""
        label, fn = attr(self, "need")(), attr(self, "file")
        if not MCO.path_of(api(), label, fn):
            return ""
        return MCO.brief(api(), label, os.path.join(api().title_dir(label), fn), api().display_name(label))

    # ------------------------------------------------------------------ the build, for the languages that need one
    def _build(self):
        label, job = attr(self, "label"), jobs(self)
        if not label or not MCO.stale(api(), label):
            return
        if job["running"]:
            job["again"] = True
            return
        from . import multiboot_core as MB
        folder = api().title_dir(label)
        argv = MB.root_command(MCO.build_args(api(), label, MB.wsl))
        job.update(running=True, msg="", lines=[], again=False)
        attr(self, "publish")(code=_state(self))
        threading.Thread(target=_work, args=(self, label, folder, argv), daemon=True).start()

    def _work(self, label, folder, argv):
        lines = []
        try:
            kw = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if sys.platform == "win32" else {}
            with self._jjp_toolbox([folder], ()):               # a Mac's container is started for it
                r = subprocess.run(self._jjp_resolved(argv), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, encoding="utf-8", errors="replace", timeout=900, **kw)
            lines = [ln.rstrip() for ln in (r.stdout or "").splitlines() if ln.strip()]
            ok = r.returncode == 0
            msg = "Built." if ok else "The code did not build: see the lines below."
        except Exception as e:                              # noqa: BLE001
            ok, msg = False, "The build could not start: %s" % e
        self.ctx.loop.post(_done, self, label, ok, msg, lines)

    def _done(self, label, ok, msg, lines):
        job = jobs(self)
        again = job.pop("again", False)
        job.update(running=False, ok=ok, msg=msg, lines=lines[-40:])
        if not ok:
            self.log("Modes: " + msg, "error")
        if label != attr(self, "label"):
            return
        attr(self, "publish")(code=_state(self), check=attr(self, "check_state")())
        if again:
            _build(self)

    return type("CodeMixin_" + ns, (), {
        "_%s_code_parts" % ns: _parts, "_%s_code_build" % ns: _build,
        ns + "_code_text": rpc(code_text), ns + "_code_save": rpc(code_save),
        ns + "_code_api": rpc(code_api), ns + "_code_brief": rpc(code_brief)})
