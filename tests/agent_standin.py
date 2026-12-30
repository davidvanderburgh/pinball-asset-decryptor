"""A stand-in agent for PAD-2671's tests and proof shots: it speaks ACP to the agent panel, and drives PAD through PAD's
own MCP server (the one the panel names), so what it does takes the path a real agent's calls take.

    python agent_standin.py <steps.json>

steps.json maps a message to its steps; any other message is only answered. A step is one of
    {"say": "words"}, {"wait": seconds}, {"tool": "pad_call", "args": {...}, "id": "optional"},
    {"add_block": slug, "file": blocks.json, "block": {...}}   (one more block in the last script, saved with blocks_save)
Each tool's answer is written to <steps.json>.log, one JSON line each, with the time the call went out and came back."""
import json
import os
import subprocess
import sys
import threading
import time

PLAN = sys.argv[1]
servers, mcp, count = [], None, 0


def out(**m):
    sys.stdout.write(json.dumps(dict({"jsonrpc": "2.0"}, **m)) + "\n")
    sys.stdout.flush()


def update(**u):
    out(method="session/update", params={"sessionId": "s", "update": u})


class Mcp:
    def __init__(self, server):
        env = dict(os.environ, **{e["name"]: e["value"] for e in server.get("env") or []})
        self.p = subprocess.Popen([server["command"]] + server["args"], env=env, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True, encoding="utf-8")
        self.n = 0
        self.ask("initialize", protocolVersion="2025-06-18", clientInfo={"name": "stand-in"})

    def ask(self, method, **params):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params}) + "\n")
        self.p.stdin.flush()
        while True:
            m = json.loads(self.p.stdout.readline())
            if m.get("id") == self.n:
                return m.get("result") or m


def tool(name, args, quiet=False):
    global mcp, count
    if mcp is None:
        mcp = Mcp(servers[0])
    count += 1
    tid = "call-%d" % count
    if not quiet:
        update(sessionUpdate="tool_call", toolCallId=tid, title="mcp__pinball-asset-decryptor__" + name, rawInput=args,
               status="pending")
    t0 = time.time()
    got = mcp.ask("tools/call", name=name, arguments=args)
    text = "".join(c.get("text", "") for c in got.get("content") or [])
    with open(PLAN + ".log", "a", encoding="utf-8") as f:
        f.write(json.dumps({"tool": name, "args": args, "at": t0, "back": time.time(), "error": bool(got.get("isError")),
                            "text": text[:4000]}) + "\n")
    if not quiet:
        update(sessionUpdate="tool_call_update", toolCallId=tid, status="failed" if got.get("isError") else "completed")
    return text


def steps(text):
    with open(PLAN, encoding="utf-8") as f:
        plan = json.load(f)
    for s in plan.get(text, [{"say": "You said " + text}]):
        if "say" in s:
            update(sessionUpdate="agent_message_chunk", content={"type": "text", "text": s["say"]})
        elif "wait" in s:
            time.sleep(s["wait"])
        elif "add_block" in s:
            with open(s["file"], encoding="utf-8") as f:
                program = json.load(f)
            program["scripts"][s.get("script", -1)]["do"].append(s["block"])
            tool("pad_call", {"method": "modes.blocks_save", "args": [s["add_block"], program]})
        else:
            tool(s["tool"], s.get("args") or {}, quiet=s.get("quiet", False))


def prompt(rid, text):
    try:
        steps(text)
    except Exception as e:                              # noqa: BLE001
        update(sessionUpdate="agent_message_chunk", content={"type": "text", "text": "The stand-in failed: %r" % e})
    out(id=rid, result={"stopReason": "end_turn"})


for line in sys.stdin:
    m = json.loads(line)
    meth, rid, p = m.get("method"), m.get("id"), m.get("params") or {}
    if meth == "initialize":
        out(id=rid, result={"protocolVersion": 1, "agentCapabilities": {"loadSession": True}})
    elif meth in ("session/new", "session/load"):
        servers = p.get("mcpServers") or []
        out(id=rid, result={"sessionId": "s"})
    elif meth == "session/prompt":
        threading.Thread(target=prompt, args=(rid, p["prompt"][-1].get("text", "")), daemon=True).start()
    elif rid is not None and meth:
        out(id=rid, result={})
if mcp is not None:
    mcp.p.kill()
