"""PAD-2529: a made-up P-ROC game told a story, through the real padmodes_proc.py: its join, its events, its ticks.
    python proc_feed_harness.py <folder with scorefeed.cfg> <story>
Runs on Python 2.7 too."""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "spooky_emu", "modes", "proc"))
import padmodes_proc as pm          # noqa: E402


class Mode(object):
    Game = 2

    def __init__(self, game, priority, mode_type=3):
        self.game, self.priority = game, priority

    def add_switch_handler(self, *a):
        pass

    def mode_tick(self):
        return None


class Bag(object):
    pass


class Sound(object):
    """The games' SoundController: a voice goes through play()."""
    def play(self, key, *a, **k):
        return key

    def play_voice(self, key):
        return self.play(key)


class Game(object):
    def __init__(self):
        self.switches, self.modes, self.players = [], [], []
        self.ball, self.balls_per_game, self.current_player_index = 0, 3, 0
        self.game_tilted, self.trough, self.sound = False, Bag(), Sound()
        self.trough.num_balls_in_play = 0

    def current_player(self):
        return self.players[self.current_player_index] if self.players else None


def main(folder, story):
    pm.log = lambda s: (sys.stdout.write("%s\n" % s), sys.stdout.flush())
    pm.log("python %d" % sys.version_info[0])
    g = Game()
    pm.join_room(g.sound, folder)
    rt = pm._runtime_class(Mode)(g, [], {})

    def run(secs):
        end = time.time() + secs
        while True:
            rt.mode_tick()
            if time.time() >= end:
                return
            time.sleep(0.02)
    for line in open(story):
        w = line.split()
        if not w:
            continue
        if w[0] == "start":
            p = Bag()
            p.score = 0
            g.players = [p]
            rt.evt_game_starting()
            g.ball = 1
            rt.evt_ball_starting()
        elif w[0] == "balls":
            g.trough.num_balls_in_play = int(w[1])
        elif w[0] == "play":
            g.sound.play(w[1])
        elif w[0] == "voice":
            g.sound.play_voice(w[1])
        elif w[0] == "tilt":
            rt.evt_tilt()
        elif w[0] == "ballend":
            g.trough.num_balls_in_play = 0
            rt.evt_tilt_ball_ending()
        elif w[0] == "over":
            g.players = []
            rt.evt_game_ending()
        elif w[0] == "sleep":
            run(int(w[1]) / 1000.0)


main(sys.argv[1], sys.argv[2])
