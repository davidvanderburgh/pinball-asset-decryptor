"""PAD-2752 proof shots: the folders agents work in without asking, beside "Always allow everything".
    python scripts/shot_pad2752.py <repo> <out_dir> before|after
Serves <repo> on a scratch project with a stand-in Codex that asks leave for three commands; it runs none of them.
"""
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2632 as base  # noqa: E402

WORK = r"C:\tmp\PAD-2752"
CODEX = r'''
import json, sys
def out(**m): sys.stdout.write(json.dumps(m) + "\n"); sys.stdout.flush()
CMDS = ["Get-ChildItem -Recurse 'C:\\tmp\\PAD-2752\\Mods\\Radio' -Filter *.wav", "ffmpeg -i 'C:\\tmp\\PAD-2752\\Mods\\Radio\\intro.wav' -ar 44100 intro_44k.wav",
        "Copy-Item intro_44k.wav 'C:\\tmp\\PAD-2752\\Mods\\Radio\\ready'"]
at, free = 0, False
def item(method, status=None):
    out(method=method, params={"threadId": "s", "item": {"type": "commandExecution", "id": "c%d" % at, "command": CMDS[at], "status": status}})
def ask():
    item("item/started")
    out(id="p%d" % at, method="item/commandExecution/requestApproval", params={"command": CMDS[at]})
def step():
    if not free: return ask()
    global at
    item("item/started"); item("item/completed", "completed"); at += 1
    step() if at < len(CMDS) else end()
def end():
    out(method="item/completed", params={"threadId": "s", "item": {"type": "agentMessage", "id": "t", "text": "The intro is converted and is in the **ready** folder."}})
    out(method="turn/completed", params={"threadId": "s", "turn": {"id": "T", "status": "completed"}})
for line in sys.stdin:
    m = json.loads(line)
    meth, rid = m.get("method"), m.get("id")
    if meth == "initialize": out(id=rid, result={})
    elif meth == "account/read": out(id=rid, result={"account": {"type": "chatgpt"}, "requiresOpenaiAuth": True})
    elif meth == "config/read": out(id=rid, result={"config": {}})
    elif meth in ("thread/start", "thread/resume"):
        free = m["params"]["sandbox"] == "workspace-write"
        out(id=rid, result={"thread": {"id": "s"}, "sandbox": {"type": "workspaceWrite" if free else "readOnly"}})
    elif meth == "turn/interrupt":
        out(id=rid, result={}); out(method="turn/completed", params={"threadId": "s", "turn": {"id": "T", "status": "interrupted"}})
    elif meth == "turn/start":
        at = 0
        out(id=rid, result={"turn": {"id": "T"}}); step()
    elif meth is None and str(rid).startswith("p"):
        item("item/completed", "completed" if m["result"]["decision"] == "accept" else "declined")
        at += 1
        if at < len(CMDS): ask()
        else: end()
'''
base.LAUNCHER = base.LAUNCHER.replace(
    "sys.argv = ", "from pinball_decryptor.webui import agent_setup\n"
    "agent_setup.panel_command = lambda key, command='': ('codex', [sys.executable, %r])\nsys.argv = "
    % os.path.join(WORK, "codex.py"), 1).replace("%%", "%")


def main():
    from playwright.sync_api import sync_playwright
    repo, out, when = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    os.makedirs(WORK, exist_ok=True)
    with open(os.path.join(WORK, "codex.py"), "w", encoding="utf-8") as f:
        f.write(CODEX)
    os.makedirs(os.path.join(WORK, "Mods", "Radio", "ready"), exist_ok=True)
    scratch = tempfile.mkdtemp(dir=WORK)
    project = os.path.join(scratch, "Godzilla")
    os.makedirs(project)
    proc, url = base.serve(repo, scratch, project)
    try:
        with sync_playwright() as p:
            browser, page = base.open_page(p, url)
            page.set_default_timeout(6000)
            call = base.webui_shot.api

            def shot(name):
                time.sleep(.6)
                page.locator("aside.ap").screenshot(path=os.path.join(out, "%s_%s.png" % (when, name)))
            call(url, "agentpanel.show", True)
            page.get_by_text("Your account stays yours").wait_for()
            page.get_by_role("checkbox", name="Always allow everything").scroll_into_view_if_needed()
            shot("agent-page")
            call(url, "agentpanel.choose", "codex")
            call(url, "agentpanel.send", "Convert the radio intro to 44.1 kHz and put it in the ready folder")
            page.get_by_text("The agent asks for permission").wait_for()
            shot("permission-card")
            if when == "after":
                page.get_by_role("button", name="Always allow in a folder").click()
                box = page.get_by_role("textbox", name="Folder to add")
                page.wait_for_function("document.querySelector('.ap-folders input').value")
                print("suggested:", box.input_value())
                time.sleep(.5)
                page.screenshot(path=os.path.join(out, "after_folder-dialog.png"))
                page.get_by_role("button", name="Allow folder").click()
                page.locator(".ap-folders").wait_for(state="detached")
                page.get_by_text("The intro is converted").wait_for()
                shot("folder-allowed")
                page.get_by_role("button", name="Folders…").click()
                box.fill("C:\\")
                page.get_by_role("button", name="Allow folder").click()
                page.get_by_text("That is a whole drive").first.wait_for()
                page.get_by_role("button", name="Remove", exact=True).click()
                page.get_by_text("No folders yet.").wait_for()
                page.keyboard.press("Escape")
                call(url, "agentpanel.send", "Once more")
                page.get_by_text("The agent asks for permission").wait_for()
                print("asks again after Remove")
            print("page errors:", page.errors)
            browser.close()
    finally:
        base.stop(proc)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
