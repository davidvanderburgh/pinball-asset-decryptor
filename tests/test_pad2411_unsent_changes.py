"""PAD-2411: a change the page sends a moment later (a block edit, a typed field) goes out before anything else the page
asks for, so opening another mode straight after ticking Shared no longer loses the tick."""
import json
import os
import pathlib
import shutil
import subprocess

import pytest

JS = pathlib.Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pinball_decryptor", "webui", "static", "js")

_RUN = r"""
const sent = [];
globalThis.fetch = async (path, o) => {
  const b = JSON.parse(o.body);
  sent.push(b.m + " " + b.a.join(","));
  await new Promise((r) => setTimeout(r, 5));
  sent.push("done " + b.m);
  return { json: async () => ({ ok: true, r: 1 }) };
};
const R = await import("./rpc.js");
const take = () => sent.splice(0);
const out = {};
// a waiting save, then the click that opens another mode: the save is over before the mode opens
const save = () => { R.dropUnsent(save); return R.call("save", "a"); };
R.holdUnsent(save);
await R.call("open", "b");
out.save = take();
await R.call("open", "c");
out.once = take();
// reading a script makes a program to save: both before the open
const read = () => R.call("read").then(() => R.holdUnsent(save));
R.holdUnsent(read);
await R.call("open", "d");
out.script = take();
// typed fields: the last value of each, once, before the open; none left on a timer
R.setField("modes", "f:name", "x", { delay: 30 });
R.setField("modes", "f:name", "xy", { delay: 30 });
R.setField("modes", "f:secs", "9", { delay: 30 });
await R.call("open", "e");
await new Promise((r) => setTimeout(r, 80));
out.fields = take().filter((x) => !x.startsWith("done"));
// left alone it goes out on its timer; committed at once it goes out once
R.setField("modes", "f:name", "z", { delay: 10 });
await new Promise((r) => setTimeout(r, 60));
R.setField("modes", "f:name", "q", { delay: 10 });
await R.setField("modes", "f:name", "qq", { flush: true });
await new Promise((r) => setTimeout(r, 60));
out.timer = take().filter((x) => !x.startsWith("done"));
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_a_waiting_change_goes_out_before_the_next_call(tmp_path):
    shutil.copy(JS / "core" / "rpc.js", tmp_path / "rpc.js")
    (tmp_path / "store.js").write_text(
        "export const leaving = false;\n"
        'export const post = async (path, body) => (await fetch(path, { method: "POST", body: JSON.stringify(body) })).json();\n',
        encoding="utf-8")
    (tmp_path / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    (tmp_path / "run.js").write_text(_RUN, encoding="utf-8")
    run = subprocess.run([shutil.which("node"), str(tmp_path / "run.js")], capture_output=True, text=True, timeout=60,
                         cwd=str(tmp_path))
    assert run.returncode == 0, run.stderr
    got = json.loads(run.stdout.strip().splitlines()[-1])
    assert got["save"] == ["save a", "done save", "open b", "done open"]
    assert got["once"] == ["open c", "done open"]
    assert got["script"] == ["read ", "done read", "save a", "done save", "open d", "done open"]
    assert got["fields"] == ["ui.set modes,f:name,xy", "ui.set modes,f:secs,9", "open e"]
    assert got["timer"] == ["ui.set modes,f:name,z", "ui.set modes,f:name,qq"]


def test_the_delayed_editors_hold_their_change():
    for name in ("modes_blocks.js", "modes_script.js", "modes_layout.js"):
        assert "holdUnsent(" in (JS / "tabs" / name).read_text(encoding="utf-8"), name
