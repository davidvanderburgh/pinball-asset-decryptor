"""proof_pb2366.py modes <dir>            - PAD-2366's proof modes for Predator 1.0.1 (proof_pb2366.sh plays them)
proof_pb2366.py leds <slot> <seconds> <out.jsonl> - the board's lamps, 20 times a second ([seconds, {led: rrggbb}])"""
import json
import os
import struct
import sys
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
LAMPS = " ".join("predator_insert_%d" % k for k in range(1, 7))
MODES = {
    "1_a.mode": """name = RULES A
start = village_target_1
start_also = upper_standup_1 2
start_also = raven_1
shots = left_inlane
points = 1000
shot_points = right_inlane 5000
points_ladder = rising
end_shots = lower_right_standup
start_max = 2
cooldown = 8
seconds = 30
sound_shot = Ball_Save_TIMER_SFX
sound_shot_every = 2
sound_at = 25 Ball_Save_TIMER_SFX
sound_at = 20 beep.wav
lamps = %s
lamp_pattern = chase
lamp_blink = 4
""" % LAMPS,
    "2_b.mode": """name = RULES B
start = village_target_2
start_needs = Rules A game
seconds = 12
lamps = %s
lamp_color = ff8000
lamp_pattern = pulse
lamp_blink = 1
""" % LAMPS,
    "3_solid.mode": "name = SOLID\nstart = raven_2\nseconds = 4\nlamps = %s\nlamp_pattern = solid\n" % LAMPS,
    "4_mb.mode": "name = TWO BALLS\nstart = raven_3\nseconds = 5\nmultiball = 2 1\n",
    "5_last.mode": "name = LAST\nstart_on = last_ball\nseconds = 3\n",
    "6_saved.mode": "name = SAVED\nstart_on = ball_saved\nseconds = 3\n",
    "7_extra.mode": "name = EXTRA\nstart_on = extra_ball\nseconds = 3\n",
    "8_mbend.mode": "name = MB END\nstart_on = multiball_end\nseconds = 3\n",
}


def modes(d):
    os.makedirs(d, exist_ok=True)
    for f in os.listdir(d):
        if f.endswith(".mode"):
            os.remove(os.path.join(d, f))
    files = dict(MODES, **{"title.cfg": "game = predator\n"})
    for n, t in files.items():
        with open(os.path.join(d, n), "w", newline="\n") as f:
            f.write(t)
    with wave.open(os.path.join(d, "beep.wav"), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(44100)
        w.writeframes(b"".join(struct.pack("<hh", *(((k // 50) % 2) * 8000 - 4000,) * 2) for k in range(13230)))


def leds(slot, seconds, out):
    sys.path.insert(0, os.path.join(HERE, "..", "pb_emu"))
    import pbctl
    s, t0 = pbctl.connect(slot), time.monotonic()
    with open(out, "w") as f:
        k = 0
        while time.monotonic() - t0 < float(seconds):
            f.write(json.dumps([round(time.monotonic() - t0, 3), json.loads(pbctl.ask(s, "leds"))]) + "\n")
            k += 1
            time.sleep(max(0, t0 + k * 0.05 - time.monotonic()))


if __name__ == "__main__":
    {"modes": modes, "leds": leds}[sys.argv[1]](*sys.argv[2:])
