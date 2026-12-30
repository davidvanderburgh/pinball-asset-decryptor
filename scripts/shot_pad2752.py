"""PAD-2752 proof shots: "Allow everything" on the agent panel's permission card.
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
CMDS = ["Get-ChildItem -Recurse 'D:\\Mods\\Radio' -Filter *.wav", "ffmpeg -i 'D:\\Mods\\Radio\\intro.wav' -ar 44100 intro_44k.wav",
        "Copy-Item intro_44k.wav 'D:\\Mods\\Radio\\ready'"]
at = 0
def item(method, status=None):
    out(method=method, params={"threadId": "s", "item": {"type": "commandExecution", "id": "c%d" % at, "command": CMDS[at], "status": status}})
def ask():
    item("item/started")
    out(id="p%d" % at, method="item/commandExecution/requestApproval", params={"command": CMDS[at]})
for line in sys.stdin:
    m = json.loads(line)
    meth, rid = m.get("method"), m.get("id")
    if meth == "initialize": out(id=rid, result={})
    elif meth == "account/read": out(id=rid, result={"account": {"type": "chatgpt"}, "requiresOpenaiAuth": True})
    elif meth in ("thread/start", "thread/resume"): out(id=rid, result={"thread": {"id": "s"}})
    elif meth == "turn/start":
        at = 0
        out(id=rid, result={"turn": {"id": "T"}}); ask()
    elif meth is None and str(rid).startswith("p"):
        item("item/completed", "completed" if m["result"]["decision"] == "accept" else "declined")
        at += 1
        if at < len(CMDS): ask()
        else:
            out(method="item/completed", params={"threadId": "s", "item": {"type": "agentMessage", "id": "t", "text": "The intro is converted and is in the **ready** folder."}})
            out(method="turn/completed", params={"threadId": "s", "turn": {"id": "T", "status": "completed"}})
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
            call(url, "agentpanel.choose", "codex")
            call(url, "agentpanel.send", "Convert the radio intro to 44.1 kHz and put it in the ready folder")
            page.get_by_text("The agent asks for permission").wait_for()
            shot("permission-card")
            if when == "before":
                for _ in range(3):
                    page.get_by_role("button", name="Allow", exact=True).click()
                    time.sleep(.8)
                shot("permission-allowed")
            else:
                page.get_by_role("button", name="Allow everything").click()
                shot("permission-confirm")
                page.get_by_role("button", name="Stop asking").click()
                page.get_by_text("The intro is converted").wait_for()
                shot("permission-allowed")
                page.get_by_role("button", name="Ask me again").click()
                call(url, "agentpanel.send", "Once more")
                page.get_by_text("The agent asks for permission").wait_for()
                print("asks again after Ask me again")
            print("page errors:", page.errors)
            browser.close()
    finally:
        base.stop(proc)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
