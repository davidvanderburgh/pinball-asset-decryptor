"""The playfield's lights of a hidden Jersey Jack run, for a video of a replay (PAD-2469).

tools/spike2_emu/clipcap.py loads this (--lamps .../jjpcliplamps) and asks for the picture and where the lights sit once,
then for every light's colour each tick. Placed and coloured as the playfield window does (jjppf.py), which is not
opened: it would press switches of its own."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import jjppf        # noqa: E402
import jjpslot      # noqa: E402
import jjpsw        # noqa: E402


class Lamps:
    led_rgb = jjpsw.MatrixUI.led_rgb
    lamp_names = staticmethod(jjppf.App.lamp_names)

    def __init__(self, devices, shm, art):
        self.shm, self.calib = shm, {}
        self.art = art if art and os.path.isfile(art) else None
        self.size = jjppf.png_size(self.art) if self.art else None
        self.field = bool(self.size)
        self._led_pages, self._led_buf = {}, b""
        jjppf.App._build_lamps(self, devices)

    def layout(self):
        if not self.on_pf:
            return None
        spots = [self.lamps[i] for i in self.on_pf]
        return {"base": list(self.size), "art": self.art, "lamps": [[s["px"], s["py"]] for s in spots],
                "names": [s.get("symbol") or s.get("name") or "" for s in spots],
                "radius": self.lamp_r, "glow": self.lamp_r * 2.2}

    def tick(self, _speed=1.0):
        if not self.shm.led_write_total():
            return None
        jjpsw.MatrixUI._accumulate_leds(self)
        if not self._led_buf:
            return None
        out = []
        for i in self.on_pf:
            v = jjppf.light_value(self.led_rgb(i, self._led_buf))
            out.append(v[:4] + [self.lamp_r] if v else (0, 0, 0, 0, 0))
        return out


def open_lamps():
    with open(jjpslot.devices_json(), encoding="utf-8") as f:
        devices = json.load(f)
    return Lamps(devices, jjpsw.SwitchShm(), os.environ.get("JJP_PF_PNG"))
