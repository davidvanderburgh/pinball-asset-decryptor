// PAD-2529: a made-up Unity game told a story, through the real PadRoom.cs (its RoomLights, which needs no Unity).
//   mono h.exe <folder with scorefeed.cfg> <story>
using System;
using System.IO;
using System.Threading;

static class Harness {
    static int Main(string[] a) {
        var on = RoomLights.Make(a[0], s => { lock (typeof(Harness)) Console.WriteLine(s); });
        if (on == null) return 0;
        int balls = 0;
        foreach (var ln in File.ReadAllLines(a[1])) {
            var w = ln.Split(' ');
            switch (w[0]) {
                case "start": on.Game(); break;
                case "balls": balls = int.Parse(w[1]); break;
                case "play": case "voice": on.Sound(w[1]); break;
                case "tilt": on.Tilt(); break;
                case "over": on.Over(); break;
                case "sleep":
                    for (int ms = int.Parse(w[1]); ms > 0; ms -= 16) { on.Balls(balls); Thread.Sleep(16); }
                    break;
            }
        }
        return 0;
    }
}
