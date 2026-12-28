"""PAD-2660 proof shots: the agent panel's list on a PC with the ChatGPT app, and on one with no agent.
    python scripts/shot_pad2660.py <repo> <out_dir> before|after <screen> [<codex.exe>]
<screen>: agent-picker, agent-picker-none, connect-agent, or (after only) agent-folder or chatgpt-sign-in; each is a run of its own, so they can go side by side.
Serves <repo> with a scratch home, so none of this PC's own agents or settings are seen.  <codex.exe> (OpenAI's own
build) is put where the ChatGPT app keeps it; without one an empty file stands in, and nothing is started.
"""
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2632 as base  # noqa: E402

WORK = r"C:\tmp\PAD-2660"


def pc(scratch, codex=None, app=True):
    """The environment of a PC with (*app*) the ChatGPT app; returns its LOCALAPPDATA."""
    home = os.path.join(scratch, "Users", "me")
    local = os.path.join(home, "AppData", "Local")
    os.makedirs(os.path.join(home, "AppData", "Roaming"))
    os.makedirs(local)
    os.makedirs(os.path.join(home, ".codex"))
    os.makedirs(os.path.join(scratch, "Agents"))
    if app:
        put_app(local, codex)
    os.environ.update(USERPROFILE=home, APPDATA=os.path.join(home, "AppData", "Roaming"), LOCALAPPDATA=local,
                      CODEX_HOME=os.path.join(home, ".codex"),
                      PATH=r"C:\Windows\system32;C:\Windows", PAD2660_FOLDER=os.path.join(scratch, "Agents"))
    return local


def put_app(local, codex=None):
    d = os.path.join(local, "OpenAI", "Codex", "bin", "4f1c2a90d7be")
    exe = put_codex(d, codex)
    os.makedirs(os.path.join(local, "Packages", "OpenAI.Codex_2p2nqsd0c76g0"))
    return exe


def put_codex(folder, codex=None):
    """*codex* as codex.exe in *folder* with the programs that come beside it (hard links, it is 400 MB)."""
    os.makedirs(folder)
    exe = os.path.join(folder, "codex.exe")
    if not codex:
        open(exe, "wb").close()
        return exe
    os.link(codex, exe)
    for n in os.listdir(os.path.dirname(codex)):
        if n.endswith(".exe") and n != os.path.basename(codex):
            os.link(os.path.join(os.path.dirname(codex), n), os.path.join(folder, n))
    return exe


def run(p, repo, out, when, name, codex=None, app=True, after=None):
    keep = dict(os.environ)
    scratch = tempfile.mkdtemp(dir=WORK, prefix=name + "-")
    project = os.path.join(scratch, "Godzilla")
    os.makedirs(project)
    try:
        pc(scratch, codex, app)
        proc, url = base.serve(repo, scratch, project)
        os.environ.clear()
        os.environ.update(keep)
        try:
            browser, page = base.open_page(p, url)
            page.set_default_timeout(15000)
            base.webui_shot.api(url, "agentpanel.show", True)
            page.get_by_role("button", name="Look again").wait_for()
            time.sleep(1)
            if after:
                after(page, scratch)
            path = os.path.join(out, "%s_%s.png" % (when, name))
            page.screenshot(path=path)
            print(path, page.errors)
            browser.close()
        finally:
            proc.terminate()
            proc.wait()
    finally:
        os.environ.clear()
        os.environ.update(keep)
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


def look_again(page, _scratch):
    page.get_by_role("button", name="Look again").click()
    time.sleep(1.5)


def connect(page, _scratch):
    base.open_menu(page)
    page.get_by_text("Connect an agent", exact=False).first.click()
    page.get_by_text("Add PAD to your agent").wait_for()
    page.get_by_role("checkbox", name="Let AI agents control PAD").check()
    time.sleep(2)


def folder(page, scratch):
    put_codex(os.path.join(scratch, "Agents", "ChatGPT", "bin"))
    page.get_by_role("button", name="Choose its folder").click()
    page.get_by_text("Found:").wait_for()
    time.sleep(.5)


def sign_in(page, _scratch):
    """The real program is started and asked something; with no account in this home it wants a sign-in."""
    page.get_by_role("button", name="Start chatting").click()
    time.sleep(1)
    base.say(page, "What is open in PAD right now?")
    s = base.settle(page, until=lambda s: s["status"] in ("error", "signin"), limit=45)
    print("the real Codex:", s["status"], s["error"], s["signin"])
    time.sleep(.5)


# the PATH this PC has in its registry stays out of the pictures
NO_REGISTRY = """
from pinball_decryptor.webui import agent_setup
from pinball_decryptor.webui import compat
import os
agent_setup._registry_path = lambda: []
compat.filedialog.askdirectory = lambda **k: os.environ["PAD2660_FOLDER"]
sys.exit("""


def main():
    from playwright.sync_api import sync_playwright
    repo, out, when = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    name, codex = sys.argv[4], sys.argv[5] if len(sys.argv) > 5 else None
    os.makedirs(WORK, exist_ok=True)
    base.LAUNCHER = base.LAUNCHER.replace("\nsys.exit(", NO_REGISTRY)
    more = {"agent-picker": {"codex": codex}, "agent-picker-none": {"app": False, "after": look_again},
            "connect-agent": {"codex": codex, "after": connect},
            "agent-folder": {"app": False, "after": folder}, "chatgpt-sign-in": {"codex": codex, "after": sign_in}}[name]
    with sync_playwright() as p:
        run(p, repo, out, when, name, **more)


if __name__ == "__main__":
    main()
