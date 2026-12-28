"""Connect an AI agent: adds PAD's MCP server to the agents on this PC (PAD-2625).

``agent_link`` lets an agent into the open app; this writes the other half, the agent's own list of MCP servers, so
nobody has to find and edit a config file.  Each agent keeps that list its own way:

* Claude Desktop, Cursor and VS Code: a JSON file, ``{"mcpServers": {name: {command, args, env}}}``.  Only PAD's entry
  is touched; the file as it was is kept beside it once (``.before-pad``), and a file that is not plain JSON is left
  alone and said;
* Claude Code and Codex: their own command (``mcp add``, ``mcp get``, ``mcp remove``), never their files.

The Microsoft Store's Claude Desktop reads a private copy of the file in its package folder once it has one, while its
own Edit Config opens the ordinary one (anthropics/claude-code issue 26073), so both are written.
"""

import glob
import json
import os
import shlex
import shutil
import subprocess
import sys

NAME = "pinball-asset-decryptor"
KEPT = ".before-pad"


class SetupError(Exception):
    """Said to the user as it is."""


def server_entry():
    """``{command, args[, env]}``: how an agent starts PAD's MCP server, from any folder."""
    from . import agent_link
    cmd = agent_link.mcp_command()
    entry = {"command": cmd[0], "args": cmd[1:]}
    if cmd[1:2] == ["-m"] and not glob.glob(os.path.join(glob.escape(os.path.dirname(cmd[0])), "python*._pth")):
        # a Python that is not the app's own does not know where the app is; not every agent has a "cwd" setting
        entry["env"] = {"PYTHONPATH": _app_root()}
    return entry


def _app_root():
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _home():
    return os.path.expanduser("~")


def _roaming(*parts):
    """A program's per-user settings folder on this OS."""
    if os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.join(_home(), "AppData", "Roaming")
    elif sys.platform == "darwin":
        base = os.path.join(_home(), "Library", "Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(_home(), ".config")
    return os.path.join(base, *parts)


def _claude_packages():
    base = os.environ.get("LOCALAPPDATA") if os.name == "nt" else ""
    return glob.glob(os.path.join(glob.escape(base), "Packages", "Claude_*")) if base else []


def _claude_desktop_files():
    out = [_roaming("Claude", "claude_desktop_config.json")]
    for pkg in _claude_packages():
        own = os.path.join(pkg, "LocalCache", "Roaming", "Claude")
        if os.path.isdir(own):                      # made by the app; making it here would hide the ordinary one
            out.append(os.path.join(own, "claude_desktop_config.json"))
    return out


def _copilot_file():
    return os.path.join(os.environ.get("COPILOT_HOME") or os.path.join(_home(), ".copilot"), "mcp-config.json")


def _which(name):
    return find_program(name)


#: key: label, where it comes from and what to do after adding; ``files`` its JSON lists, or ``cli`` its command
AGENTS = {
    "claude_desktop": {
        "label": "Claude Desktop", "url": "https://claude.ai/download",
        "files": _claude_desktop_files,
        "found": lambda: bool(_claude_packages()) or os.path.isdir(_roaming("Claude"))
        or os.path.isdir("/Applications/Claude.app"),
        "after": "Quit Claude Desktop completely and open it again. Closing its window is not enough: "
                 "right-click its icon by the clock and pick Quit.",
        "after_mac": "Quit Claude Desktop completely and open it again. Closing its window is not enough: "
                     "press Cmd+Q in it."},
    "claude_code": {
        "label": "Claude Code", "url": "https://code.claude.com/docs",
        "cli": "claude", "found": lambda: bool(_which("claude")),
        "after": "Start a new Claude Code session."},
    "cursor": {
        "label": "Cursor", "url": "https://cursor.com",
        "files": lambda: [os.path.join(_home(), ".cursor", "mcp.json")],
        "found": lambda: os.path.isdir(os.path.join(_home(), ".cursor")) or bool(_which("cursor")),
        "after": "Close Cursor and open it again. If it asks, allow the new MCP server."},
    "vscode": {
        "label": "VS Code (Copilot)", "url": "https://code.visualstudio.com",
        "files": lambda: [_copilot_file()], "type": "stdio",
        "found": lambda: bool(_which("code")) or os.path.isdir(_roaming("Code")),
        "after": "Close VS Code and open it again, then ask in the Copilot chat."},
    "codex": {
        "label": "Codex (ChatGPT)", "url": "https://learn.chatgpt.com",
        "cli": "codex", "found": lambda: bool(_which("codex")),
        "after": "Quit the ChatGPT app completely and open it again. In a terminal, start a new Codex session."},
}


def _agent(key):
    if key not in AGENTS:
        raise SetupError("PAD does not know that agent.")
    return AGENTS[key]


# ------------------------------------------------------------------ an agent's JSON file
def _read(path):
    """The file's object ({} when there is none, or it is empty)."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            text = f.read()
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as e:
        raise SetupError("%s could not be read (%s)." % (path, e))
    if not text.strip():
        return {}
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
        raise SetupError("%s holds something PAD can't safely change. Add the lines by hand instead." % path)
    return data


def _write(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        real = os.path.realpath(path)               # a linked settings file stays a link
        if os.path.isfile(real) and not os.path.exists(real + KEPT):
            shutil.copy2(real, real + KEPT)
        tmp = real + ".pad-tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        if os.path.isfile(real):
            shutil.copymode(real, tmp)
        os.replace(tmp, real)
    except OSError as e:
        raise SetupError("%s could not be written (%s)." % (path, e))


# ------------------------------------------------------------------ an agent's own command
def cli_args(key, entry=None):
    """The agent's command that adds PAD, as a list."""
    entry = entry or server_entry()
    out = [_agent(key)["cli"], "mcp", "add"] + (["--scope", "user"] if key == "claude_code" else []) + [NAME]
    for kv in (entry.get("env") or {}).items():
        out += ["--env", "%s=%s" % kv]
    return out + ["--", entry["command"]] + list(entry["args"])


def _run(args):
    """``(exit code, all it printed)``."""
    exe = _which(args[0])
    if not exe:
        raise SetupError("The %s command was not found on this PC." % args[0])
    try:
        r = subprocess.run([exe] + args[1:], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                           encoding="utf-8", errors="replace", timeout=60, stdin=subprocess.DEVNULL, cwd=_home(),
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SetupError("%s did not answer (%s)." % (args[0], e))
    return r.returncode, (r.stdout or "").strip()


def _remove_args(key):
    return [_agent(key)["cli"], "mcp", "remove"] + (["--scope", "user"] if key == "claude_code" else []) + [NAME]


def _said(label, what, text):
    return SetupError("%s did not %s: %s" % (label, what, text[-300:] or "it gave no reason."))


# ------------------------------------------------------------------ what the window asks for
def _same(have, want):
    return isinstance(have, dict) and have.get("command") == want["command"] and \
        list(have.get("args") or []) == list(want["args"]) and (have.get("env") or {}) == (want.get("env") or {})


def added(key):
    """"" (PAD is not in this agent's list), "old" (it is, from another PAD folder) or "yes"."""
    a, want = _agent(key), server_entry()
    if "cli" in a:
        try:
            code, text = _run([a["cli"], "mcp", "get", NAME])
        except SetupError:
            return ""
        if code:
            return ""
        # the program's path and, for a Python that needs telling, the app's folder are both in what it prints
        need = [want["command"]] + list((want.get("env") or {}).values())
        return "yes" if all(n in text for n in need) else "old"
    have = []
    for p in a["files"]():
        try:
            have.append((_read(p).get("mcpServers") or {}).get(NAME))
        except SetupError:
            have.append(None)
    if all(_same(h, want) for h in have):
        return "yes"
    return "old" if any(have) else ""


def add(key):
    """Put PAD in *key*'s list; returns what the user does next."""
    a, entry = _agent(key), server_entry()
    if "cli" in a:
        if added(key):                              # add refuses a name it has
            _run(_remove_args(key))
        code, text = _run(cli_args(key, entry))
        if code:
            raise _said(a["label"], "take it", text)
    else:
        paths = a["files"]()
        datas = [_read(p) for p in paths]           # all readable before any is written
        for path, data in zip(paths, datas):
            data.setdefault("mcpServers", {})[NAME] = dict({"type": a["type"]} if "type" in a else {}, **entry)
            _write(path, data)
    return after(key)


def remove(key):
    """Take PAD out of *key*'s list again."""
    a = _agent(key)
    if "cli" in a:
        code, text = _run(_remove_args(key))
        if code:
            raise _said(a["label"], "remove it", text)
        return
    paths = a["files"]()
    for path, data in zip(paths, [_read(p) for p in paths]):
        if NAME in (data.get("mcpServers") or {}):
            del data["mcpServers"][NAME]
            _write(path, data)


def after(key):
    a = _agent(key)
    return a.get("after_mac", a["after"]) if sys.platform == "darwin" else a["after"]


def _shell_line(args):
    """*args* as a line for a terminal, the program with its whole path when a terminal does not find it by name."""
    if not shutil.which(args[0], path=os.pathsep.join(_path_dirs())):
        args = [find_program(args[0]) or args[0]] + list(args[1:])
    if os.name == "nt":
        line = subprocess.list2cmdline(args)
        return "& " + line if line.startswith('"') else line        # PowerShell only prints a quoted path without it
    return shlex.join(args)


def _powershell(line):
    return line.startswith("& ")


def by_hand(key):
    """``{where, text}``: the same thing for someone who does it themselves (*key* "other": any other agent)."""
    if key in AGENTS and "cli" in AGENTS[key]:
        line = _shell_line(cli_args(key))
        return {"where": "Run this in PowerShell:" if _powershell(line) else "Run this in a terminal:", "text": line}
    entry = server_entry()
    if key in AGENTS:
        if "type" in AGENTS[key]:
            entry = dict({"type": AGENTS[key]["type"]}, **entry)
        where = "Put this in %s:" % " and ".join(AGENTS[key]["files"]())
    else:
        where = "Add this to the agent's MCP servers. Its own help says where they are kept."
    return {"where": where, "text": json.dumps({"mcpServers": {NAME: entry}}, indent=2)}


def agents():
    """Every agent PAD can set up, for the window: the ones on this PC first."""
    out = []
    for key, a in AGENTS.items():
        try:
            found = bool(a["found"]())
        except OSError:
            found = False
        out.append({"key": key, "label": a["label"], "url": a["url"], "found": found, "auto": True,
                    "after": after(key), "hand": by_hand(key)})
    out.sort(key=lambda x: not x["found"])
    out.append({"key": "other", "label": "Another agent", "url": "", "found": True, "auto": False,
                "after": "Restart the agent.", "hand": by_hand("other")})
    return out


# ------------------------------------------------------------------ the agent panel (PAD-2632)
#: the agents the panel can talk to: ``driver`` in core/agent_drivers, ``program`` and the ``args`` that make it listen
#: on its standard input, ``signin`` what its user runs to sign in
PANEL_AGENTS = {
    "claude_code": {"label": "Claude Code", "driver": "claude", "program": "claude", "args": [],
                    "url": "https://code.claude.com/docs", "signin": "claude auth login"},
    "codex": {"label": "Codex (ChatGPT)", "driver": "codex", "program": "codex", "args": [],
              "url": "https://learn.chatgpt.com", "signin": "codex login"},
    "gemini": {"label": "Gemini CLI", "driver": "acp", "program": "gemini", "args": ["--acp"],
               "url": "https://geminicli.com", "signin": "gemini"},
    "copilot": {"label": "GitHub Copilot CLI", "driver": "acp", "program": "copilot", "args": ["--acp", "--stdio"],
                "url": "https://github.com/features/copilot/cli", "signin": "copilot"},
    "opencode": {"label": "OpenCode", "driver": "acp", "program": "opencode", "args": ["acp"],
                 "url": "https://opencode.ai", "signin": "opencode auth login"},
    "goose": {"label": "Goose", "driver": "acp", "program": "goose", "args": ["acp"],
              "url": "https://goose-docs.ai", "signin": "goose configure"},
    "qwen": {"label": "Qwen Code", "driver": "acp", "program": "qwen", "args": ["--acp"],
             "url": "https://qwenlm.github.io/qwen-code-docs", "signin": "qwen"},
    "cursor": {"label": "Cursor CLI", "driver": "acp", "program": "cursor-agent", "args": ["acp"],
               "url": "https://cursor.com/cli", "signin": "cursor-agent login"},
    "other": {"label": "Another agent", "driver": "acp", "program": "", "args": [],
              "url": "https://agentclientprotocol.com", "signin": ""},
}


#: programs the user pointed PAD to: name -> path.  The agent panel keeps them in the settings.
POINTED = {}


def _registry_path():
    """The PATH a program started now would get on Windows; PAD's own is from when it was started."""
    if os.name != "nt":
        return []
    import winreg
    out = []
    for root, key in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                      (winreg.HKEY_CURRENT_USER, "Environment")):
        try:
            with winreg.OpenKey(root, key) as k:
                text = winreg.QueryValueEx(k, "Path")[0]
        except OSError:
            continue
        out += [d.strip() for d in os.path.expandvars(str(text)).split(os.pathsep)]
    return out


def _path_dirs():
    """The folders a terminal looks for programs in."""
    out = []
    for d in (os.environ.get("PATH") or "").split(os.pathsep) + _registry_path():
        if d and d not in out:
            out.append(d)
    return out


def _panel_path():
    """Where agents are looked for: the PATH, and where their installers put them.  An app started from the Dock has a
    short PATH, and one that was open while the agent was installed an old one."""
    have = _path_dirs()
    if os.name == "nt":
        more = [_roaming("npm"), os.path.join(_home(), ".local", "bin")]
    else:
        more = ["/opt/homebrew/bin", "/usr/local/bin", os.path.join(_home(), ".local", "bin"),
                os.path.join(_home(), ".npm-global", "bin"), os.path.join(_home(), ".opencode", "bin")]
    # VS Code's copilot-shim only offers to install the real program
    return os.pathsep.join(d for d in have + [m for m in more if m not in have]
                           if os.path.basename(os.path.normpath(d)).lower() != "copilot-shim")


# -- Codex: the ChatGPT app has it inside and puts it on no PATH (PAD-2660)
def _codex_rank(path):
    """The app keeps a copy per version, and one of an old version can stay behind without the program it needs beside
    it: complete ones first, then the newest."""
    host = os.path.join(os.path.dirname(path), "codex-code-mode-host" + (".exe" if os.name == "nt" else ""))
    try:
        when = os.path.getmtime(path)
    except OSError:
        when = 0
    return os.path.isfile(host), when


def _codex_app_places():
    """The ChatGPT app's own copies of Codex, the best first."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        if not base:
            return []
        base, out = glob.escape(base), []
        # the copy inside Program Files\WindowsApps can't be started from outside the app; it makes these when it starts
        for d in (os.path.join(base, "OpenAI"),
                  os.path.join(base, "Packages", "OpenAI.Codex_*", "LocalCache", "Local", "OpenAI")):
            out += sorted(glob.glob(os.path.join(d, "Codex", "bin", "*", "codex.exe")), key=_codex_rank, reverse=True)
            out += glob.glob(os.path.join(d, "Codex", "bin", "codex.exe"))
        return out
    if sys.platform != "darwin":
        return []
    return [os.path.join(apps, app, "Contents", "Resources", *inside)
            for apps in ("/Applications", os.path.join(_home(), "Applications")) for app in ("ChatGPT.app", "Codex.app")
            for inside in (("codex-cli", "bin", "codex"), ("codex",))]


def _codex_places():
    base = os.environ.get("LOCALAPPDATA") if os.name == "nt" else ""
    # where OpenAI's installer for the terminal puts it
    return ([os.path.join(base, "Programs", "OpenAI", "Codex", "bin", "codex.exe")] if base else []) + _codex_app_places()


def _runs(path):
    return os.path.isfile(path) and os.access(path, os.X_OK)


def find_program(name):
    """The path of the agent's program *name*, or None: the one the user pointed to, on the PATH, or where the agent's
    own app keeps it."""
    if _runs(POINTED.get(name) or ""):
        return POINTED[name]
    found = shutil.which(name, path=_panel_path())
    if not found and name == "codex":
        found = next((p for p in _codex_places() if _runs(p)), None)
    return found


def chatgpt_hint():
    """Why a ChatGPT app that is on this PC gives no agent; "" when it does, or there is none."""
    base = os.environ.get("LOCALAPPDATA") if os.name == "nt" else ""
    if not base or find_program("codex"):
        return ""
    packages = os.path.join(glob.escape(base), "Packages")
    if glob.glob(os.path.join(packages, "OpenAI.Codex_*")):
        return "ChatGPT is on this PC, but its agent is not ready yet. Quit ChatGPT completely, open it again, then press " \
               "Look again."
    if glob.glob(os.path.join(packages, "OpenAI.ChatGPT-Desktop_*")):
        return "The ChatGPT app on this PC is ChatGPT Classic, which has no agent that PAD can use. Install the new " \
               "ChatGPT app, open it once, then press Look again."
    return ""


#: how deep below the folder the user picks an agent is looked for, and in how many files and folders at most
SEARCH_DEPTH = 6
SEARCH_MOST = 30000


def search_folder(folder):
    """The agents in *folder* and the folders in it: ``{key of PANEL_AGENTS: path}``."""
    exts = [".exe", ".cmd", ".bat", ".com"] if os.name == "nt" else [""]
    names = {a["program"] + e: (k, n) for k, a in PANEL_AGENTS.items() if a["program"] for n, e in enumerate(exts)}
    hits, level, seen = {}, [folder], 0
    for depth in range(SEARCH_DEPTH + 1):
        below = []
        for d in level:
            try:
                with os.scandir(d) as it:
                    rows = list(it)
            except OSError:
                continue
            for e in rows:
                seen += 1
                try:
                    if e.is_dir(follow_symlinks=False):
                        # nothing in WindowsApps can be started by another program
                        if e.name.lower() not in ("windowsapps", "copilot-shim") \
                                and not getattr(e, "is_junction", lambda: False)():
                            below.append(e.path)
                        continue
                except OSError:
                    continue
                key, n = names.get(e.name.lower() if os.name == "nt" else e.name, ("", 0))
                if key and _runs(e.path):
                    hits.setdefault(key, []).append((_codex_rank(e.path) if key == "codex" else (-depth, -n), e.path))
            if seen > SEARCH_MOST:
                below = []
                break
        level = below
    return {k: os.path.abspath(max(v)[1]) for k, v in hits.items()}


def panel_env():
    """What an agent of the panel is started with: this PATH too, since many of them need Node beside them."""
    return dict(os.environ, PATH=_panel_path())


def split_command(text):
    """A typed command line as a list, its program found."""
    try:
        if os.name == "nt":                         # a backslash is part of a path there
            parts = [p[1:-1] if len(p) > 1 and p[0] == p[-1] == '"' else p
                     for p in shlex.split(text or "", posix=False)]
        else:
            parts = shlex.split(text or "")
    except ValueError:
        raise SetupError("A quote in that command is never closed.")
    if not parts:
        raise SetupError("Type the command that starts your agent, for example: myagent --acp")
    exe = shutil.which(os.path.expanduser(parts[0]), path=_panel_path())
    if not exe:
        raise SetupError("%s was not found on this PC." % parts[0])
    return [exe] + parts[1:]


def panel_command(key, command=""):
    """``(driver, argv)`` that starts agent *key*."""
    a = PANEL_AGENTS.get(key)
    if a is None:
        raise SetupError("PAD does not know that agent.")
    if key == "other":
        return a["driver"], split_command(command)
    exe = find_program(a["program"])
    if not exe:
        raise SetupError("%s was not found on this PC." % a["label"])
    return a["driver"], [exe] + a["args"]


def panel_signin(key):
    """How the user signs in to agent *key*: the command, and ``app`` when it belongs to the ChatGPT app."""
    a = PANEL_AGENTS.get(key) or {}
    line = _shell_line(a["signin"].split()) if a.get("signin") else ""
    own = [os.path.normcase(p) for p in _codex_app_places()] if key == "codex" else []
    return {"label": a.get("label") or "The agent", "command": line, "powershell": _powershell(line),
            "app": os.path.normcase(find_program("codex") or "") in own}


def panel_agents():
    """The agents for the panel's list, the ones on this PC first."""
    out = []
    for k, a in PANEL_AGENTS.items():
        exe = find_program(a["program"]) if a["program"] else None
        out.append({"key": k, "label": a["label"], "url": a["url"], "command": a["signin"], "found": bool(exe),
                    "path": exe or ""})
    out.sort(key=lambda x: (x["key"] == "other", not x["found"]))
    return out
