"""PAD-1662: the files that play each game kind on the Spike 2 emulator (tools/spike2_emu/modes/sdk/vm_test_mode.c).

    python scripts/pad1662_godzilla.py <out dir> [kind ...]

For each kind (default: all nine), from its frozen golden document (tests/data/video_mode/kinds/<kind>.json):
  <out>/<kind>/vm_test.pack     the compiled pack (compiled against the drawn art, as the app compiles it)
  <out>/<kind>/vm_test.padgfx   a picture set naming each of the engine's atlases "a<n>": the starter's placeholder
                                art, and the placeholder font's glyph sheet drawn the way the app's player draws it
  <out>/<kind>/expected.json    the native engine's END for the bot and for nothing pressed (seed 1), what the
                                machine's run must give step for step
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from pinball_decryptor.core.video_mode import kinds as K, compiler as C, document as D, harness as Hs  # noqa: E402
from pinball_decryptor.core.video_mode import art_placeholder as A  # noqa: E402
from pinball_decryptor.plugins.stern import gfx_set  # noqa: E402

KDATA = os.path.join(ROOT, "tests", "data", "video_mode", "kinds")
MINE = ["chase", "thrust", "aim", "boss", "defend", "catch", "runner", "lander", "route"]


def _face(size):
    for p in (r"C:\Windows\Fonts\consolab.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"):
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def glyph_sheet(size):
    """The placeholder font's atlas: 16 cells a row, each char centred, as vmodes_play.js glyphSheet draws it."""
    cw = max(1, int(round(size * 0.6)))
    img = Image.new("RGBA", (16 * cw, 6 * size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    f = _face(int(round(size * 0.92)))
    for i in range(1, 95):
        d.text(((i % 16) * cw + cw / 2, (i // 16) * size + size * 0.55), chr(32 + i), font=f, fill=(255, 255, 255, 255), anchor="mm")
    return img


def build(kind, out, runner=None):
    """runner: the native engine as a command list (default: built here); None from native_runner = no compiler."""
    doc = D.load(os.path.join(KDATA, kind + ".json"))
    _, art = K.new_doc(kind, kind, kind)
    od = os.path.join(out, kind)
    os.makedirs(od, exist_ok=True)
    md = tempfile.mkdtemp(prefix="pad1662_%s_" % kind)
    A.write_all(md, doc, art)
    comp = C.compile_doc(doc, md)
    assert comp.ok, comp.problems
    with open(os.path.join(od, "vm_test.pack"), "wb") as f:
        f.write(comp.pack)
    pics = []
    for i, pc in enumerate(doc["assets"]["pictures"]):
        pics.append(("a%d" % i, Image.open(os.path.join(md, pc["file"])).convert("RGBA")))
    for f in comp.names.get("fonts") or []:
        pics.append(("a%d" % f["atlas"], glyph_sheet(f["size"])))
    gfx_set.write(os.path.join(od, "vm_test.padgfx"), pics)
    exe = runner or Hs.native_runner(os.path.join(tempfile.gettempdir(), "pad1662_vmrun"))
    if not exe:   # PAD-1940: was a bare TypeError (None + list) on a Python with no compiler
        raise RuntimeError("no C compiler (cc, gcc, clang or zig) to build the native engine for expected.json")
    exp = {}
    zero = os.path.join(md, "zero.inputs")
    with open(zero, "wb") as f:
        f.write(bytes(20000))
    for how, args in (("bot", ["--bot"]), ("idle", ["--inputs", zero])):
        o = subprocess.run(exe + [os.path.join(od, "vm_test.pack")] + args + ["--seed", "1", "--quiet", "--max", "20000"],
                           capture_output=True, text=True, check=True).stdout
        line = [x for x in o.splitlines() if x.startswith("END")][-1]
        exp[how] = dict(kv.split("=") for kv in line.split()[1:])
    with open(os.path.join(od, "expected.json"), "w", encoding="utf-8") as f:
        json.dump(exp, f, indent=2)
    print(kind, len(comp.pack), "bytes,", len(pics), "pictures;", exp)


if __name__ == "__main__":
    out = os.path.abspath(sys.argv[1])
    for k in sys.argv[2:] or MINE:
        build(k, out)
