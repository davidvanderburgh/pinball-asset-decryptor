"""Talks to an AI agent program the user has installed (PAD-2632: the agent panel).

The agent runs as a child process with its own sign-in and its own settings; PAD keeps no keys.  Three protocols, one
interface:

* :class:`ClaudeDriver`: Claude Code's stream-json (``claude -p --input-format stream-json``);
* :class:`CodexDriver`: ``codex app-server``, JSON-RPC;
* :class:`AcpDriver`: the Agent Client Protocol (agentclientprotocol.com), JSON-RPC, which most other agents speak.

A driver reports through ``emit(kind, **data)``, called on its own threads:

==========  ==================================================================================
ready       ``session``: the chat can start, and can be carried on later with this id
item        ``item``: a row of the chat, new or changed (same ``id``).  ``k`` is ``text`` (``text``),
            ``tool`` (``tool``, ``arg``, ``pad``, ``state`` run/ok/err) or ``ask`` (``title``, ``detail``,
            ``options`` ``[{id, name, yes}]``)
delta       ``id``, ``text``: more of a text row
turn        the agent finished answering; ``error`` says what went wrong, or is empty
signin      the agent wants the user to sign in first; ``text`` is what it said
dead        the program ended by itself; ``text`` is the last it printed
folders     ``ok``: whether the agent took the folders it may work in without asking (Codex only)
==========  ==================================================================================

Everything an agent sends is untrusted: unknown messages are skipped, and only calls to PAD's own MCP server are let
through without asking (:func:`own_tool`).
"""

import hashlib
import json
import logging
import os
import queue
import re
import signal
import subprocess
import threading

log = logging.getLogger(__name__)

#: PAD's MCP server, as every agent is told it
SERVER = "pinball-asset-decryptor"
#: the longest text kept of what an agent prints beside its messages, and of a permission question
TAIL_CHARS = 2000
DETAIL_CHARS = 4000

_OWN = re.compile(r"(?:mcp__%(s)s__|mcp[._]%(s)s[._]|%(s)s(?:__|[/.:]| - ))(pad_[a-z_]+)\Z"
                  r"|(pad_[a-z_]+) \(%(s)s MCP Server\)\Z" % {"s": re.escape(SERVER)})


#: pasted pictures reach the drivers as base64 of this kind
PICTURE = "image/jpeg"


def own_tool(name):
    """The PAD tool *name* stands for ("pad_call"), or "" when it is anything else.  Matches the whole name, in the
    ways agents spell a server's tool: a command line that only mentions PAD is not one."""
    m = _OWN.match(str(name or ""))
    return (m.group(1) or m.group(2)) if m else ""


def inside(path, folders):
    """Is *path* (a file, there already or not) in one of *folders*?  Links and ".." are followed first.  What lies in a
    folder whose name starts with a dot is not: .git, .vscode and their like hold things other programs run."""
    path = str(path or "")
    if not os.path.isabs(path) or "\0" in path:
        return False
    try:
        real = os.path.normcase(os.path.realpath(path))
        for folder in folders:
            top = os.path.normcase(os.path.realpath(folder))
            if real == top:
                return True
            if real.startswith(top.rstrip(os.sep) + os.sep):
                if not any(p.startswith(".") for p in real[len(top):].split(os.sep)):
                    return True
    except (OSError, ValueError):
        pass
    return False


def tool_arg(tool, args):
    """What a PAD tool was called for, in one word: ``video.choose``."""
    if not isinstance(args, dict):
        return ""
    key = {"pad_call": "method", "pad_state": "namespace", "pad_search": "query", "pad_help": "query", "pad_find_calls": "query"}.get(tool)
    return str(args.get(key) or "")[:120] if key else ""


def call_digest(method, args=None, kwargs=None):
    """A short name for one call into PAD, the same for the chat's line and for the call when it arrives (PAD-2671)."""
    text = json.dumps([str(method or ""), list(args or []), dict(kwargs or {})], sort_keys=True, default=str)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def tool_digest(tool, args):
    """:func:`call_digest` of the call that PAD's *tool* makes of *args* (mcp.py ``Server.tool``); "" for the tools that
    touch no tab."""
    a = args if isinstance(args, dict) else {}
    try:
        if tool == "pad_call" and a.get("method"):
            return call_digest(a["method"], a.get("args"), a.get("kwargs"))
        if tool == "pad_state":
            return call_digest("agent.state", [a.get("namespace") or "", a.get("keys") or None])
        if tool == "pad_search":
            return call_digest("agent.search", [a.get("namespace") or "", a.get("query") or "", a.get("key") or "",
                                                int(a.get("limit") or 50)])
    except (TypeError, ValueError):
        pass
    return ""


def child_env(env=None):
    """The environment an agent starts with: the user's own, less what marks us as running inside another agent."""
    out = dict(os.environ if env is None else env)
    for k in list(out):
        if k == "CLAUDECODE" or k.startswith("CLAUDE_CODE_") and k not in _KEEP_ENV:
            del out[k]
    return out


#: settings of the user's own that share the CLAUDE_CODE_ prefix with a running session's marks
_KEEP_ENV = {"CLAUDE_CODE_EXECUTABLE", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY",
             "CLAUDE_CODE_OAUTH_TOKEN",
             "CLAUDE_CODE_GIT_BASH_PATH", "CLAUDE_CODE_SKIP_BEDROCK_AUTH", "CLAUDE_CODE_SKIP_VERTEX_AUTH",
             "CLAUDE_CODE_CLIENT_CERT", "CLAUDE_CODE_CLIENT_KEY", "CLAUDE_CODE_CLIENT_KEY_PASSPHRASE",
             "CLAUDE_CODE_MAX_OUTPUT_TOKENS", "CLAUDE_CODE_API_KEY_HELPER_TTL_MS"}


# ---------------------------------------------------------------------- the child process
class _Job:
    """A Windows job object that ends everything in it when it is closed, or when PAD itself is ended."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self._k32 = k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]

        class Basic(ctypes.Structure):
            _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", wintypes.DWORD),
                        ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("e", wintypes.DWORD),
                        ("f", ctypes.c_size_t), ("g", wintypes.DWORD), ("h", wintypes.DWORD)]

        class Extended(ctypes.Structure):
            _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("m", ctypes.c_size_t * 4)]

        self._h = k32.CreateJobObjectW(None, None)
        if not self._h:
            raise OSError(ctypes.get_last_error(), "CreateJobObject")
        info = Extended()
        info.basic.LimitFlags = 0x2000                  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not k32.SetInformationJobObject(self._h, 9, ctypes.byref(info), ctypes.sizeof(info)):
            self.close()
            raise OSError(ctypes.get_last_error(), "SetInformationJobObject")

    def add(self, handle):
        return bool(self._k32.AssignProcessToJobObject(self._h, int(handle)))

    def close(self):
        h, self._h = self._h, None
        if h:
            self._k32.CloseHandle(h)


class Child:
    """A program that takes and gives one JSON message a line.  ``on_message(dict)`` and ``on_exit(tail)`` run on its
    reader thread; :meth:`send` never blocks."""

    def __init__(self, argv, env, cwd, on_message, on_exit):
        self._on_message, self._on_exit = on_message, on_exit
        self._tail, self._closing, self._job = "", False, None
        self._out = queue.Queue()
        flags = {}
        if os.name == "nt":
            # started frozen, so nothing it starts can slip out before it is in the job
            flags["creationflags"] = subprocess.CREATE_NO_WINDOW | 0x4
        else:
            flags["start_new_session"] = True
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     env=env, cwd=cwd, **flags)
        if os.name == "nt":
            self._contain()
        self._reader = threading.Thread(target=self._read, name="agent-read", daemon=True)
        self._errs = threading.Thread(target=self._read_errors, name="agent-err", daemon=True)
        threading.Thread(target=self._write, name="agent-write", daemon=True).start()
        self._errs.start()
        self._reader.start()

    def _contain(self):
        import ctypes
        handle = int(self.proc._handle)
        try:
            self._job = _Job()
            if not self._job.add(handle):
                self._job.close()
                self._job = None
        except OSError:
            log.warning("agent: no job object; its programs are ended one by one instead")
        ctypes.WinDLL("ntdll").NtResumeProcess(ctypes.c_void_p(handle))

    def _read(self):
        for raw in self.proc.stdout:
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                msg = None
            if not isinstance(msg, dict):
                self._note(line)                        # a banner or a warning, not a message
                continue
            if self._closing:
                continue
            try:
                self._on_message(msg)
            except Exception:                           # noqa: BLE001 - one odd message must not end the chat
                log.exception("agent message")
        self._errs.join(1)
        if not self._closing:
            self._on_exit(self.tail())

    def _read_errors(self):
        for raw in self.proc.stderr:
            self._note(raw.decode("utf-8", "replace").rstrip())

    def _note(self, line):
        self._tail = (self._tail + line + "\n")[-TAIL_CHARS:]

    def tail(self):
        return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", self._tail).strip()

    def _write(self):
        while True:
            data = self._out.get()
            if data is None:
                return
            try:
                self.proc.stdin.write(data)
                self.proc.stdin.flush()
            except (OSError, ValueError):
                return                                  # it is gone: the reader says so

    def send(self, msg):
        self._out.put((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))

    def close(self):
        """End the program and everything it started, now."""
        self._closing = True
        self._out.put(None)
        if self._job is not None:
            self._job.close()
            self._job = None
        elif os.name == "nt":
            if self.proc.poll() is None:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.proc.pid)], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except (OSError, PermissionError):
                pass
        threading.Thread(target=self._reap, name="agent-reap", daemon=True).start()

    def _reap(self):
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            log.warning("agent: process %s did not end", self.proc.pid)
            return
        for t in (self._reader, self._errs):
            t.join(5)
        for f in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                f.close()
            except (OSError, ValueError):
                pass


# ---------------------------------------------------------------------- the drivers
class Driver:
    """One chat with one agent.

    *argv* starts the program; *cwd* is a folder of PAD's own, *files* another for what the
    program is told in files; *mcp* is ``{command, args, env}`` for PAD's MCP server;
    *prompt* is what the agent is told about where it runs; *resume* carries on the chat of that id;
    *folders* are those it may work in without asking (PAD-2752).
    """

    #: a change of ``folders`` counts at once; False: only for a program started after it
    LIVE_FOLDERS = True

    def __init__(self, emit, argv, cwd, mcp, prompt="", resume="", env=None, files=None, folders=()):
        self.folders = tuple(folders)
        self.emit, self.argv, self.cwd, self.files = emit, list(argv), cwd, files or cwd
        self.mcp, self.prompt, self.session = mcp, prompt, resume
        self.env = child_env(env)
        self.child = None
        self._asks = {}                                 # ask id -> what the driver needs to answer it
        self._n = 0

    def start(self):
        self.child = Child(self.args(), self.env, self.cwd, self.on_message, lambda tail: self.emit("dead", text=tail))
        self.begin()

    def args(self):
        return self.argv

    def begin(self):
        raise NotImplementedError

    def on_message(self, msg):
        raise NotImplementedError

    def send(self, text, pics=()):
        raise NotImplementedError

    def stop(self):
        raise NotImplementedError

    def answer(self, ask, option):
        """The user picked *option* on the permission card *ask*; False when it is no longer open."""
        raise NotImplementedError

    def close(self):
        if self.child is not None:
            self.child.close()

    # -- shared ------------------------------------------------------------------
    def new_id(self, prefix="t"):
        self._n += 1
        return "%s%d" % (prefix, self._n)

    def text(self, iid, text):
        self.emit("item", item={"id": iid, "k": "text", "text": text})

    def tool(self, iid, name, args=None, state="run", own=None):
        """*own*: the PAD tool, when the protocol says whose tool it is and *name* alone does not."""
        if name == "ToolSearch":
            return                                      # Claude looking up its own tools: nothing the user asked for
        own = own_tool(name) if own is None else own
        arg = tool_arg(own, args) if own else _brief(args)
        item = {"id": iid, "k": "tool", "tool": own or str(name or "")[:200], "arg": arg, "pad": bool(own), "state": state}
        digest = tool_digest(own, args) if own else ""
        if digest:
            item["call"] = digest
        self.emit("item", item=item)

    def tool_state(self, iid, ok):
        self.emit("item", item={"id": iid, "k": "tool", "state": "ok" if ok else "err"})

    def ask(self, title, detail, options, keep):
        """Show a permission card; *keep* is what :meth:`answer` needs to reply."""
        iid = self.new_id("q")
        self._asks[iid] = keep
        self.emit("item", item={"id": iid, "k": "ask", "title": str(title or "")[:300],
                                "detail": str(detail or "")[:DETAIL_CHARS], "options": options, "state": "open"})
        return iid

    def allowed(self, title, detail):
        """A line for a question answered yes because it is about a file in one of the folders."""
        self.emit("item", item={"id": self.new_id("q"), "k": "ask", "title": str(title or "")[:300],
                                "detail": str(detail or "")[:DETAIL_CHARS], "options": [], "state": "yes", "auto": True})

    def in_folders(self, ask):
        """Is the open question *ask* one that ``folders`` answers?  The option to answer it with, or ""."""
        return ""

    def drop_asks(self):
        """The questions still open, answered by nobody: the turn is over."""
        for iid in list(self._asks):
            self._asks.pop(iid, None)
            self.emit("item", item={"id": iid, "k": "ask", "state": "gone"})


ALLOW = [{"id": "allow", "name": "Allow", "yes": True}, {"id": "deny", "name": "Don't allow", "yes": False}]


def _brief(args):
    """The one part of a tool's input that says what it does."""
    if not isinstance(args, dict):
        return ""
    for k in ("command", "file_path", "path", "url", "query", "pattern", "description"):
        if isinstance(args.get(k), str) and args[k]:
            return args[k][:200]
    return ""


def _detail(args):
    """A permission question's input, as the user reads it."""
    if not isinstance(args, dict):
        return str(args or "")
    if isinstance(args.get("command"), str):
        return args["command"]
    return "\n".join("%s: %s" % (k, v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))
                     for k, v in args.items())


class ClaudeDriver(Driver):
    """Claude Code.  One process is one chat; ``result`` ends a turn."""

    #: its tools that touch one file or folder only, and the input that names it.  Never a command: what one writes
    #: can't be told from its text.
    FILE_TOOLS = {"Read": "file_path", "Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path",
                  "NotebookEdit": "notebook_path", "Grep": "path"}

    def args(self):
        cfg = os.path.join(self.files, "claude-mcp.json")
        with open(cfg, "w", encoding="utf-8") as f:
            json.dump({"mcpServers": {SERVER: dict(self.mcp, type="stdio")}}, f)
        say = os.path.join(self.files, "claude-prompt.txt")
        with open(say, "w", encoding="utf-8") as f:
            f.write(self.prompt)
        out = self.argv + ["-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                           "--include-partial-messages", "--permission-prompt-tool", "stdio",
                           "--permission-mode", "default", "--setting-sources", "user",
                           "--mcp-config", cfg, "--strict-mcp-config", "--allowedTools", "mcp__" + SERVER,
                           "--disallowedTools", "AskUserQuestion", "--append-system-prompt-file", say]
        return out + (["--resume", self.session] if self.session else [])

    def begin(self):
        self._live, self._blocks, self._stopping = [], {}, False
        self.child.send({"type": "control_request", "request_id": "init", "request": {"subtype": "initialize"}})

    def send(self, text, pics=()):
        self._stopping = False
        content = [{"type": "image", "source": {"type": "base64", "media_type": PICTURE, "data": p}} for p in pics]
        if text:
            content.append({"type": "text", "text": text})
        self.child.send({"type": "user", "message": {"role": "user", "content": content}})

    def stop(self):
        self._stopping = True
        for iid, (rid, _args, _tool) in list(self._asks.items()):
            self._reply(rid, {"behavior": "deny", "message": "The user stopped this.", "interrupt": True})
        self.drop_asks()
        self.child.send({"type": "control_request", "request_id": self.new_id("stop"),
                         "request": {"subtype": "interrupt"}})

    def answer(self, ask, option):
        keep = self._asks.pop(ask, None)
        if keep is None:
            return False
        rid, args, _tool = keep
        self._reply(rid, {"behavior": "allow", "updatedInput": args} if option == "allow"
                    else {"behavior": "deny", "message": "The user did not allow this."})
        return True

    def _reply(self, rid, response):
        self.child.send({"type": "control_response",
                         "response": {"subtype": "success", "request_id": rid, "response": response}})

    def on_message(self, m):
        kind = m.get("type")
        if kind == "control_response":
            r = m.get("response") or {}
            if r.get("request_id") == "init":
                if r.get("subtype") == "error":
                    self.emit("dead", text=str(r.get("error") or ""))
                else:
                    self.emit("ready", session=self.session)
        elif kind == "control_request":
            self._asked(m.get("request_id"), m.get("request") or {})
        elif kind == "control_cancel_request":
            for iid, (rid, _a, _t) in list(self._asks.items()):
                if rid == m.get("request_id"):
                    del self._asks[iid]
                    self.emit("item", item={"id": iid, "k": "ask", "state": "gone"})
        elif m.get("parent_tool_use_id"):
            return                                      # a helper agent's own work: its tool row stands for it
        elif kind == "system" and m.get("subtype") == "init":
            if m.get("session_id"):
                self.session = m["session_id"]
                self.emit("ready", session=self.session)
        elif kind == "stream_event":
            self._stream(m.get("event") or {})
        elif kind == "assistant":
            self._whole(m)
        elif kind == "user":
            content = (m.get("message") or {}).get("content")
            for b in content if isinstance(content, list) else ():
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    self.tool_state(b.get("tool_use_id"), not b.get("is_error"))
        elif kind == "result":
            self._result(m)

    def _stream(self, e):
        block, i = e.get("content_block") or {}, e.get("index")
        if e.get("type") == "content_block_start" and block.get("type") == "text":
            iid = self._blocks[i] = self.new_id()
            self._live.append(iid)
            self.text(iid, block.get("text") or "")
        elif e.get("type") == "content_block_delta" and (e.get("delta") or {}).get("type") == "text_delta":
            if i in self._blocks:
                self.emit("delta", id=self._blocks[i], text=e["delta"].get("text") or "")
        elif e.get("type") == "message_start":
            self._blocks = {}

    def _whole(self, m):
        """A finished block: the text that was streamed comes once more, whole."""
        if m.get("error") == "authentication_failed":
            return                                      # said by the turn's result
        for b in (m.get("message") or {}).get("content") or ():
            if not isinstance(b, dict):
                continue
            if b.get("type") == "text" and b.get("text"):
                self.text(self._live.pop(0) if self._live else self.new_id(), b["text"])
            elif b.get("type") == "tool_use":
                self.tool(b.get("id"), b.get("name"), b.get("input"))

    def _asked(self, rid, r):
        if r.get("subtype") != "can_use_tool":
            self.child.send({"type": "control_response", "response": {
                "subtype": "error", "request_id": rid, "error": "PAD does not answer this."}})
            return
        args = r.get("input") if isinstance(r.get("input"), dict) else {}
        if own_tool(r.get("tool_name")):
            self._reply(rid, {"behavior": "allow", "updatedInput": args})
            return
        title = r.get("description") or r.get("display_name") or r.get("tool_name")
        if self._in_folders(r.get("tool_name"), args):
            self._reply(rid, {"behavior": "allow", "updatedInput": args})
            self.allowed(title, _detail(args))
            return
        self.ask(title, _detail(args), ALLOW, (rid, args, r.get("tool_name")))

    def _in_folders(self, tool, args):
        return tool in self.FILE_TOOLS and inside(args.get(self.FILE_TOOLS[tool]), self.folders)

    def in_folders(self, ask):
        _rid, args, tool = self._asks.get(ask) or (None, {}, "")
        return "allow" if self._in_folders(tool, args) else ""

    def _result(self, m):
        self._live = []
        self.drop_asks()
        text = str(m.get("result") or "; ".join(str(e) for e in m.get("errors") or ()) or "")
        if m.get("is_error") and not self._stopping:
            if _wants_sign_in(text):
                self.emit("signin", text=text)
                return
            self.emit("turn", error=text or "The agent stopped with an error.")
        else:
            self.emit("turn", error="")


def _wants_sign_in(text):
    return bool(re.search(r"not logged in|/login|invalid api key|authentication_error|oauth token (has )?expired"
                          r"|please (log|sign) in|401 unauthorized", str(text or ""), re.I))


class RpcDriver(Driver):
    """JSON-RPC both ways."""

    HEADER = {"jsonrpc": "2.0"}

    def begin(self):
        self._waiting, self._rid = {}, 0
        self.busy = False
        self.hello()

    def request(self, method, params, done=None):
        self._rid += 1
        self._waiting[self._rid] = done
        self.child.send(dict(self.HEADER, id=self._rid, method=method, params=params))

    def notify(self, method, params=None):
        self.child.send(dict(self.HEADER, method=method, **({} if params is None else {"params": params})))

    def respond(self, rid, result):
        self.child.send(dict(self.HEADER, id=rid, result=result))

    def refuse(self, rid):
        self.child.send(dict(self.HEADER, id=rid, error={"code": -32601, "message": "PAD does not do this."}))

    def on_message(self, m):
        params = m.get("params") if isinstance(m.get("params"), dict) else {}
        if "method" in m:
            if "id" in m:
                self.on_request(m["id"], m["method"], params)
            else:
                self.on_notify(m["method"], params)
            return
        done = self._waiting.pop(m.get("id"), None)
        if done is not None:
            err = m.get("error")
            done(m.get("result") if isinstance(m.get("result"), dict) else {},
                 err if isinstance(err, dict) else {"message": str(err)} if err else None)

    def turn_over(self, error=""):
        if self.busy:
            self.busy = False
            self.drop_asks()
            self.emit("turn", error=error)


def _said(err):
    """An error's own words."""
    data = err.get("data")
    more = data.get("details") or data.get("message") if isinstance(data, dict) else data
    text = str(err.get("message") or "The agent gave no reason.")
    return text + (": %s" % more if isinstance(more, str) and more and more not in text else "")


class AcpDriver(RpcDriver):
    """Any agent that speaks the Agent Client Protocol, version 1."""

    def hello(self):
        self._quiet, self._textid, self._told = False, None, bool(self.session)
        self._tools = {}
        self.request("initialize", {
            "protocolVersion": 1, "clientInfo": {"name": SERVER, "title": "Pinball Asset Decryptor", "version": "1"},
            "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False}},
            self._greeted)

    def _greeted(self, r, err):
        if err:
            self.emit("dead", text=_said(err))
            return
        caps = r.get("agentCapabilities") if isinstance(r.get("agentCapabilities"), dict) else {}
        self._sees = bool((caps.get("promptCapabilities") or {}).get("image"))
        where = self._where = {"cwd": self.cwd, "mcpServers": [{
            "name": SERVER, "command": self.mcp["command"], "args": list(self.mcp["args"]),
            "env": [{"name": k, "value": v} for k, v in (self.mcp.get("env") or {}).items()]}]}
        if self.session and caps.get("loadSession"):
            self._quiet = True                          # it tells the old chat again; PAD kept its own copy
            self.request("session/load", dict(where, sessionId=self.session), self._loaded)
        else:
            self.session, self._told = "", False
            self.request("session/new", where, self._made)

    def _loaded(self, _r, err):
        self._quiet = False
        if err and err.get("code") != -32000:           # the agent no longer has that chat
            self.session, self._told = "", False
            self.request("session/new", self._where, self._made)
        elif err:
            self._failed(err)
        else:
            self.emit("ready", session=self.session)

    def _made(self, r, err):
        if err:
            self._failed(err)
            return
        self.session = str(r.get("sessionId") or "")
        self.emit("ready", session=self.session)

    def _failed(self, err):
        if err.get("code") == -32000 or _wants_sign_in(_said(err)):
            self.emit("signin", text=_said(err))
        else:
            self.emit("dead", text=_said(err))

    def send(self, text, pics=()):
        blocks = [{"type": "image", "mimeType": PICTURE, "data": p} for p in pics if self._sees]
        if pics and not self._sees:
            self.emit("item", item={"id": self.new_id("n"), "k": "note",
                                    "text": "This agent can't take pictures. It got your words only."})
            text = (text + "\n\n(The user pasted a picture here, but this program can't pass pictures to you.)").strip()
        if text:
            blocks.append({"type": "text", "text": text})
        if not self._told and self.prompt:              # the protocol has no place for this but the first message
            blocks.insert(0, {"type": "text", "text": self.prompt})
        self._told, self.busy, self._textid = True, True, None
        self.request("session/prompt", {"sessionId": self.session, "prompt": blocks}, self._done)

    def _done(self, r, err):
        if err and (err.get("code") == -32000 or _wants_sign_in(_said(err))):
            self.busy = False
            self.drop_asks()
            self.emit("signin", text=_said(err))
            return
        why = {"refusal": "The agent declined to go on.",
               "max_tokens": "The answer reached the agent's length limit.",
               "max_turn_requests": "The agent reached its limit of steps for one message."}
        self.turn_over(_said(err) if err else why.get(r.get("stopReason"), ""))

    def stop(self):
        for rid, *_rest in list(self._asks.values()):
            self.respond(rid, {"outcome": {"outcome": "cancelled"}})
        self.drop_asks()
        self.notify("session/cancel", {"sessionId": self.session})

    def answer(self, ask, option):
        keep = self._asks.pop(ask, None)
        if keep is None:
            return False
        rid, options = keep[:2]
        self.respond(rid, {"outcome": {"outcome": "selected", "optionId": option} if option in options
                           else {"outcome": "cancelled"}})
        return True

    def on_notify(self, method, p):
        u = p.get("update") if isinstance(p.get("update"), dict) else {}
        kind = u.get("sessionUpdate")
        if method != "session/update" or self._quiet:
            return
        if kind == "agent_message_chunk":
            text = (u.get("content") or {}).get("text")
            if not isinstance(text, str) or not text:
                return
            if self._textid is None:
                self._textid = self.new_id()
                self.text(self._textid, text)
            else:
                self.emit("delta", id=self._textid, text=text)
        elif kind in ("tool_call", "tool_call_update"):
            self._textid = None                         # what it says next is a new paragraph, below the tool
            self._tool_call(u)

    #: the kinds of step that touch only the files they name; "execute" and the rest are always asked about
    FILE_KINDS = ("read", "edit", "delete")

    @staticmethod
    def _files(u):
        """The files a tool call says it touches; None when it names one PAD can't read."""
        out = [x.get("path") if isinstance(x, dict) else None for x in u.get("locations") or ()]
        out += [c.get("path") for c in u.get("content") or () if isinstance(c, dict) and c.get("type") == "diff"]
        return out if all(isinstance(p, str) for p in out) else None

    def _in_folders(self, kind, files):
        return kind in self.FILE_KINDS and bool(files) and all(inside(p, self.folders) for p in files)

    def in_folders(self, ask):
        _rid, _ids, once, kind, files = self._asks.get(ask) or (None, (), "", "", ())
        return once if self._in_folders(kind, files) else ""

    def _tool_call(self, u):
        iid = str(u.get("toolCallId") or "")
        known = self._tools.setdefault(iid, {"title": "", "args": None, "own": ""})
        known["kind"] = u.get("kind") or known.get("kind")
        if u.get("locations") or u.get("content"):
            known["files"] = self._files(u)
        if isinstance(u.get("title"), str) and u["title"]:
            known["title"] = u["title"]
        known["args"] = u.get("rawInput") or known["args"]
        known["own"] = known["own"] or own_tool(known["title"]) or self._meta_tool(u)
        state = {"completed": "ok", "failed": "err"}.get(u.get("status"), "run")
        self.tool(iid, known["own"] or known["title"], known["args"], state, own=known["own"])

    @staticmethod
    def _meta_tool(u):
        """The tool's real name where an agent puts it beside a title made for reading."""
        for v in (u.get("_meta") or {}).values() if isinstance(u.get("_meta"), dict) else ():
            if isinstance(v, dict) and own_tool(v.get("toolName")):
                return own_tool(v["toolName"])
        return ""

    def on_request(self, rid, method, p):
        if method != "session/request_permission":
            self.refuse(rid)
            return
        call = p.get("toolCall") if isinstance(p.get("toolCall"), dict) else {}
        known = self._tools.get(str(call.get("toolCallId") or "")) or {}
        title = str(call.get("title") or known.get("title") or "")
        options = [{"id": str(o.get("optionId")), "name": str(o.get("name") or o.get("optionId"))[:80],
                    "yes": str(o.get("kind") or "").startswith("allow"), "kind": o.get("kind")}
                   for o in p.get("options") or () if isinstance(o, dict)]
        if own_tool(title) or self._meta_tool(call) or known.get("own"):
            once = [o for o in options if o["kind"] == "allow_once"] or [o for o in options if o["yes"]]
            if once:
                self.respond(rid, {"outcome": {"outcome": "selected", "optionId": once[0]["id"]}})
                return
        args = call.get("rawInput") or known.get("args")
        for o in options:
            o["once"] = o.pop("kind") == "allow_once"
        detail = _detail(args) if args else ""
        kind = call.get("kind") or known.get("kind")
        files = self._files(call) if call.get("locations") or call.get("content") else known.get("files")
        once = next((o["id"] for o in options if o["once"]), "")     # never the agent's own "always"
        if once and self._in_folders(kind, files):
            self.respond(rid, {"outcome": {"outcome": "selected", "optionId": once}})
            self.allowed(title, detail)
            return
        self.ask(title, detail, options, (rid, {o["id"] for o in options}, once, kind, files))


class CodexDriver(RpcDriver):
    """OpenAI's Codex, through ``codex app-server``."""

    HEADER = {}
    #: it holds its commands to them itself, by the sandbox it starts a chat with
    LIVE_FOLDERS = False

    def args(self):
        return self.argv + ["app-server"]

    def hello(self):
        self._turn, self._stop_asked = "", False
        self.request("initialize", {"clientInfo": {"name": "pinball_asset_decryptor",
                                                   "title": "Pinball Asset Decryptor", "version": "1"}}, self._greeted)

    def _greeted(self, _r, err):
        if err:
            self.emit("dead", text=_said(err))
            return
        self.notify("initialized")
        self.request("account/read", {"refreshToken": False}, self._account)

    def _account(self, r, err):
        if not err and r.get("requiresOpenaiAuth") and not r.get("account"):
            self.emit("signin", text="")
            return
        server = {"command": self.mcp["command"], "args": list(self.mcp["args"]), "env": self.mcp.get("env") or {},
                  "startup_timeout_sec": 30, "tool_timeout_sec": 600}
        want = {"cwd": self.cwd, "approvalPolicy": "on-request", "sandbox": "read-only",
                "developerInstructions": self.prompt, "config": {"mcp_servers": {SERVER: server}}}
        if not self.folders:
            self._open(want)
            return
        want["sandbox"] = "workspace-write"
        want["config"]["sandbox_workspace_write"] = {
            "writable_roots": list(self.folders), "network_access": False, "exclude_tmpdir_env_var": True,
            "exclude_slash_tmp": True}
        if os.name != "nt":
            self._open(want)
            return

        def read(r, err):
            # without one of its Windows sandboxes Codex has no way to hold a command to a folder, and asks about each
            own = (r.get("config") or {}).get("windows")
            if err or not (isinstance(own, dict) and own.get("sandbox")):
                want["config"]["windows"] = {"sandbox": "unelevated"}
            self._open(want)
        self.request("config/read", {"includeLayers": False}, read)

    def _open(self, want):
        if self.session:
            self.request("thread/resume", dict(want, threadId=self.session, excludeTurns=True),
                         lambda r, err: self.request("thread/start", want, self._made) if err else self._made(r, err))
        else:
            self.request("thread/start", want, self._made)

    def _made(self, r, err):
        if err:
            self.emit("dead", text=_said(err))
            return
        self.session = str((r.get("thread") or {}).get("id") or self.session)
        if self.folders:
            box = r.get("sandbox")
            self.emit("folders", ok=isinstance(box, dict) and box.get("type") == "workspaceWrite")
        self.emit("ready", session=self.session)

    def send(self, text, pics=()):
        self.busy, self._turn, self._stop_asked = True, "", False
        given = [{"type": "image", "url": "data:%s;base64,%s" % (PICTURE, p)} for p in pics]
        if text:
            given.append({"type": "text", "text": text})
        self.request("turn/start", {"threadId": self.session, "input": given}, self._turn_started)

    def _turn_started(self, r, err):
        if err:
            self.turn_over(_said(err))
        elif self.busy:
            self._turn = str((r.get("turn") or {}).get("id") or self._turn)
            if self._stop_asked:
                self._interrupt()

    def stop(self):
        for rid, how in list(self._asks.values()):
            self.respond(rid, how["no"])
        self.drop_asks()
        self._stop_asked = True
        if self._turn:                                  # before its turn has an id, the stop waits for it
            self._interrupt()

    def _interrupt(self):
        self._stop_asked = False
        self.request("turn/interrupt", {"threadId": self.session, "turnId": self._turn})

    def answer(self, ask, option):
        keep = self._asks.pop(ask, None)
        if keep is None:
            return False
        rid, how = keep
        self.respond(rid, how["yes" if option == "allow" else "no"])
        return True

    def on_notify(self, method, p):
        if p.get("threadId") not in (None, self.session):
            return                                      # a helper agent's own thread
        if method == "turn/started":
            self._turn = str((p.get("turn") or {}).get("id") or "")
        elif method == "item/agentMessage/delta":
            self.emit("delta", id=str(p.get("itemId")), text=str(p.get("delta") or ""))
        elif method in ("item/started", "item/completed"):
            self._row(p.get("item") or {}, method == "item/completed")
        elif method == "turn/completed":
            turn = p.get("turn") or {}
            err = turn.get("error") or {}
            if err.get("codexErrorInfo") == "unauthorized":
                self.busy = False
                self.drop_asks()
                self.emit("signin", text=str(err.get("message") or ""))
                return
            self.turn_over(str(err.get("message") or "The agent stopped with an error.")
                           if turn.get("status") == "failed" else "")

    def _row(self, it, done):
        kind, iid = it.get("type"), str(it.get("id"))
        state = "run" if not done else "err" if it.get("status") in ("failed", "declined") else "ok"
        if kind == "agentMessage":
            self.text(iid, str(it.get("text") or ""))
        elif kind == "mcpToolCall":
            own = it.get("server") == SERVER and str(it.get("tool") or "")
            self.tool(iid, own or "%s: %s" % (it.get("server"), it.get("tool")), it.get("arguments"), state, own=own or "")
        elif kind == "commandExecution":
            # without the shell it is wrapped in; a permission card shows it whole
            cmd = re.sub(r"""^("[^"]*"|\S+) -(Command|lc|c) (['"])(.*)\3$""", r"\4", str(it.get("command") or ""), flags=re.S)
            self.tool(iid, "Command", {"command": cmd}, state)
        elif kind == "fileChange":
            paths = [str(c.get("path")) for c in it.get("changes") or () if isinstance(c, dict)]
            self.tool(iid, "Change files", {"path": ", ".join(paths)}, state)
        elif kind == "webSearch":
            self.tool(iid, "Web search", {"query": str(it.get("query") or "")}, state)

    def on_request(self, rid, method, p):
        if method in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval"):
            what = "Run a command" if "command" in method else "Change files"
            detail = "\n".join(str(x) for x in (p.get("command"), p.get("grantRoot"), p.get("reason")) if x)
            self.ask(what, detail, ALLOW, (rid, {"yes": {"decision": "accept"}, "no": {"decision": "decline"}}))
        elif method == "mcpServer/elicitation/request":
            yes, no = {"action": "accept", "content": {}}, {"action": "decline", "content": None}
            meta = p.get("_meta") if isinstance(p.get("_meta"), dict) else {}
            approval = meta.get("codex_approval_kind") == "mcp_tool_call"
            if approval and p.get("serverName") == SERVER:
                self.respond(rid, yes)
            elif approval:
                self.ask(p.get("message"), "", ALLOW, (rid, {"yes": yes, "no": no}))
            else:
                self.respond(rid, no)                   # a form PAD can't show
        elif method == "item/permissions/requestApproval":
            self.ask("Give the agent more access", "\n".join(
                x for x in (str(p.get("reason") or ""), json.dumps(p.get("permissions"), ensure_ascii=False)) if x), ALLOW,
                (rid, {"yes": {"permissions": p.get("permissions") or {}, "scope": "turn"}, "no": {"permissions": {}}}))
        else:
            self.refuse(rid)


DRIVERS = {"claude": ClaudeDriver, "codex": CodexDriver, "acp": AcpDriver}
