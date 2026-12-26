// PadVideo.cs - a video mode played inside a Spooky Unity game (PAD-1675, epic PAD-1654).
//
// A mode file with `video_mode = <slug>` plays the video mode the app built beside it (plugins/spooky/video_modes.py):
//
//   <slug>.vmcfg        what the runtime needs: the seed, the cabinet's three buttons by switch name, the pay, each
//                       picture atlas (raw premultiplied RGBA, its size), each sound and clip by the engine's numbers
//   <slug>.vmpack       the compiled pack (the app's player's, for this title's buttons)
//   ../libpadvm.so      the engine and its drawing backend (core/video_mode/engine/vm_host.c), one native library
//
// A play: the mode starts (any of its start rules); the ball stays where it went in (the coil gate in padunity.so drops
// every coil message of the game's while we play), the flippers go off (the game's own call), the game's ball search
// waits where the glue can make it, the game's music is muted. The engine steps 60 times a second of wall time in the
// runtime's frame (at most 4 a frame), reading the flipper buttons and the third button as held levels; the library
// draws the newest list on a thread of its own and each finished frame goes to a texture over the game's screen, the
// 1360x768 stage fitted at one scale, centred. A clip plays full screen (VideoPlayer, VP8 webm) and its end moves the
// engine on; a clip with no file stands 2 s. Won or lost it pays through the game's own scoring (its score x the pay
// scale, at least its floor) and the mode ends. Every end from outside (the ball's end, a tilt, the game's end) does
// the same clean-up: the gate off, the ball kicked out by the coil the game asked for, the flippers back, the music
// back, the overlay gone. The last line of a play is vmrun's END line.
//
// Proofs: <slug>.replay (`seed N level N offset N`), <slug>.inputs (one byte a step) and <slug>.holds (step numbers)
// in the mode folder replay a recording instead of the buttons, held at each listed step until <slug>.go names it.

using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using UnityEngine;
using UnityEngine.UI;
using UnityEngine.Video;

namespace PadModes {

public class VideoFiles {
    public string Slug, Title = "", Err;
    public byte[] Pack;
    public uint Seed = 1;
    public long PayScale = 1, PayFloor, PayStart;
    public string[] Buttons = { "", "", "" };
    public List<string[]> Pics = new List<string[]>();        // atlas, file, w, h, [nearest]
    public Dictionary<int, string[]> Sounds = new Dictionary<int, string[]>();   // n -> role, file
    public Dictionary<int, string> Clips = new Dictionary<int, string>();

    public static VideoFiles Read(string dir, string slug) {
        var v = new VideoFiles { Slug = slug };
        string cfg = Path.Combine(dir, slug + ".vmcfg"), pack = Path.Combine(dir, slug + ".vmpack");
        if (!File.Exists(cfg)) { v.Err = "no " + slug + ".vmcfg in the mode folder (build it in the app)"; return v; }
        if (!File.Exists(pack)) { v.Err = "no " + slug + ".vmpack in the mode folder (build it in the app)"; return v; }
        v.Pack = File.ReadAllBytes(pack);
        foreach (var raw in File.ReadAllLines(cfg)) {
            var line = raw.Trim();
            if (line.Length == 0 || line[0] == '#') continue;
            var w = line.Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries);
            int n;
            switch (w[0]) {
            case "title": v.Title = line.Substring(5).Trim(); break;
            case "seed": uint s; if (w.Length > 1 && uint.TryParse(w[1], out s)) v.Seed = s; break;
            case "buttons": for (int i = 0; i < 3 && i + 1 < w.Length; i++) v.Buttons[i] = w[i + 1]; break;
            case "pay":
                if (w.Length > 3) { long.TryParse(w[1], out v.PayScale); long.TryParse(w[2], out v.PayFloor); long.TryParse(w[3], out v.PayStart); }
                break;
            case "pic": if (w.Length >= 5) v.Pics.Add(w.Skip(1).ToArray()); break;
            case "sound": if (w.Length >= 4 && int.TryParse(w[1], out n)) v.Sounds[n] = new[] { w[2], w[3] }; break;
            case "clip": if (w.Length >= 3 && int.TryParse(w[1], out n)) v.Clips[n] = w[2]; break;
            }
        }
        if (v.PayScale <= 0) v.PayScale = 1;
        return v;
    }
}

public static class PadVideo {
    // ---- the native side: libpadvm.so (the engine, drawn in software) and padunity.so (the coil gate) ----
    [DllImport("libdl.so.2")] static extern IntPtr dlopen(string file, int mode);
    [DllImport("libdl.so.2")] static extern IntPtr dlsym(IntPtr h, string name);
    [DllImport("libdl.so.2")] static extern IntPtr dlerror();
    const int RTLD_NOW = 2;

    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate int FLoad(byte[] pack, uint len);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate void FStart(uint seed, int level);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate void FInt(int v);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate int FStep(uint input);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate int FList(int[] outp, int cap);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate ulong FHash();
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate uint FU();
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate int FI();
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate long FL();
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate double FD();
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate void FV();
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate int FAtlas(int n, string path, int w, int h, int nearest);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate int FSubmit(int w, int h, uint flags);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate IntPtr FTake(out uint step);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate int FCoils(int[] coils, int[] counts, int cap);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate int FKick(int coil);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate void FTotal(int on, long points, int a256);

    static FLoad pLoad; static FStart pStart; static FInt pOffset, pGate; static FStep pStep; static FList pEvents, pCues;
    static FHash pHash; static FU pStepNo; static FI pScore, pOutcome, pCover; static FAtlas pAtlas; static FSubmit pSubmit;
    static FTake pTake; static FV pFree; static FD pDrawMs; static FL pDropped; static FCoils pCoils; static FKick pKick;
    static FI pHolder;
    static FTotal pTotal;              // PAD-1849: null on an older card's libpadvm (no total)
    static bool bound, gateBound;
    static string bindErr = "";

    static T Fn<T>(IntPtr h, string name) where T : class {
        IntPtr p = dlsym(h, name);
        if (p == IntPtr.Zero) throw new Exception("no " + name);
        return Marshal.GetDelegateForFunctionPointer(p, typeof(T)) as T;
    }

    static bool gateTried;
    static void BindGate(PadRuntime r) {
        if (gateTried) return;
        gateTried = true;
        try {   // padunity.so is in the process already (preloaded, or Mono's MonoPosixHelper on a dllmap title)
            string so = Path.Combine(Path.GetDirectoryName(r.Dir.TrimEnd('/')), "padunity.so");
            IntPtr g = dlopen(so, RTLD_NOW);
            if (g != IntPtr.Zero) {
                pGate = Fn<FInt>(g, "pad_gate"); pDropped = Fn<FL>(g, "pad_gate_dropped");
                pCoils = Fn<FCoils>(g, "pad_gate_coils"); pKick = Fn<FKick>(g, "pad_gate_kick");
                pHolder = Fn<FI>(g, "pad_gate_holder");
                gateBound = true;
                if (dlsym(g, "pad_gate_kept") != IntPtr.Zero) {     // PAD-2367: null on an older card's padunity.so
                    pPass = Fn<FCoil>(g, "pad_gate_pass"); pBlock = Fn<FCoil>(g, "pad_gate_block");
                    pKept = Fn<FKept>(g, "pad_gate_kept");
                }
            }
        } catch (Exception e) { Loader.Log("the coil gate is not there (" + e.Message + "): the ball is not held"); }
    }

    // ---- PAD-2367: the gate for a mode's hold_ball and auto_launch (PadMix.cs) ----
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate void FCoil(int coil, int on);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate int FKept(int[] coils, int cap);
    static FCoil pPass, pBlock;
    static FKept pKept;
    public static bool Gate(PadRuntime r) { BindGate(r); return gateBound; }
    public static bool CanHold { get { return pKept != null; } }
    public static void GateOn(int how) { pGate(how); }
    public static void GatePass(int coil, bool on) { if (pPass != null && coil >= 0) pPass(coil, on ? 1 : 0); }
    public static void GateBlock(int coil, bool on) { if (pBlock != null && coil >= 0) pBlock(coil, on ? 1 : 0); }
    public static void GateKick(int coil) { pKick(coil); }
    public static List<int> GateKept() { var c = new int[64]; return c.Take(pKept(c, c.Length)).ToList(); }

    static bool Bind(PadRuntime r) {
        if (bound) return true;
        string lib = Path.Combine(Path.GetDirectoryName(r.Dir.TrimEnd('/')), "libpadvm.so");
        try {
            IntPtr h = dlopen(lib, RTLD_NOW);
            if (h == IntPtr.Zero) { bindErr = lib + ": " + Marshal.PtrToStringAnsi(dlerror()); return false; }
            pLoad = Fn<FLoad>(h, "pvm_load"); pStart = Fn<FStart>(h, "pvm_start"); pOffset = Fn<FInt>(h, "pvm_set_audio_offset");
            pStep = Fn<FStep>(h, "pvm_step"); pEvents = Fn<FList>(h, "pvm_events"); pCues = Fn<FList>(h, "pvm_cues");
            pHash = Fn<FHash>(h, "pvm_hash"); pStepNo = Fn<FU>(h, "pvm_step_no"); pScore = Fn<FI>(h, "pvm_score");
            pOutcome = Fn<FI>(h, "pvm_outcome"); pCover = Fn<FI>(h, "pvm_cover"); pAtlas = Fn<FAtlas>(h, "pvm_atlas_file");
            pSubmit = Fn<FSubmit>(h, "pvm_submit"); pTake = Fn<FTake>(h, "pvm_take"); pFree = Fn<FV>(h, "pvm_free");
            pDrawMs = Fn<FD>(h, "pvm_draw_ms");
            IntPtr tp = dlsym(h, "pvm_total");
            pTotal = tp == IntPtr.Zero ? null : Marshal.GetDelegateForFunctionPointer(tp, typeof(FTotal)) as FTotal;
            bound = true;
        } catch (Exception e) { bindErr = lib + ": " + e.Message; return false; }
        BindGate(r);
        Loader.Log("video modes: " + lib + " loaded" + (gateBound ? ", the coil gate found" : ""));
        return true;
    }

    // ---- a play ----
    const uint IN_LEFT = 1, IN_RIGHT = 2, IN_ACTION = 4, IN_CLIP_DONE = 8;
    const int EV_CLIP_START = 1, EV_CLIP_STOP = 2, EV_PHASE_START = 3, EV_PHASE_WON = 4, EV_PHASE_LOST = 5, EV_FINISHED = 12;
    const uint STRAIGHT = 2;

    static CMode on;
    static VideoFiles vf;
    static float t0, began, lastSearch, statT;
    static long steps, behind, frames, held0;
    static double drawMs, drawMax;
    static int[] btn = { -1, -1, -1 };
    static uint lastIn;
    static int nchg, clip = -1;
    static long clipStep;
    static bool clipDone, finished, flippersOff, replay, held;
    static int outcome = -1;
    static long paid;
    static byte[] rec;
    static List<long> holds = new List<long>();
    static GameObject root;
    static RawImage img, clipImg;
    static Texture2D tex;
    static VideoPlayer vp;
    static int fw, fh;
    static uint lastSub = uint.MaxValue, heldAt;
    const int TOTAL_MS = 3000, TOTAL_FADE_MS = 250;   // PAD-1849: the last frame and its total stay this long
    static float totAt = -1f;          // the play is over and its total is up since (unscaled s), else -1
    static long totPts, startPaid;   // startPaid: the start award the play paid (its total counts it, as Stern's)
    static int totA = -1;
    static string totWord = "";
    static AudioSource fx, bed;
    static List<AudioSource> muted = new List<AudioSource>();
    static readonly int[] evbuf = new int[4 * 64], cuebuf = new int[4 * 16];

    public static bool Playing(CMode m) { return on != null && on == m; }
    public static bool Any() { return on != null; }
    // while a play runs its three buttons are its own: a framework that lets a mode stop a switch stops these
    public static bool Owns(int sw) { return on != null && sw >= 0 && (sw == btn[0] || sw == btn[1] || sw == btn[2]); }

    public static string Prepare(PadRuntime r, CMode m) {
        var slug = m.Get("video_mode", "");
        m.Video = VideoFiles.Read(r.Dir, slug);
        if (m.Video.Err != null) return m.Name + ": FAIL - video mode " + slug + ": " + m.Video.Err;
        foreach (var s in m.Video.Sounds.Values) Files.Clip(r, s[1], c => { });      // read ahead
        return m.Name + ": video mode " + slug + " (" + m.Video.Title + "): " + m.Video.Pics.Count + " picture sheet(s), " +
            m.Video.Sounds.Count + " sound(s), " + m.Video.Clips.Count + " clip(s); buttons " + string.Join(" ", m.Video.Buttons);
    }

    static string Trigger(PadRuntime r, string ext) { return Path.Combine(r.Dir, vf.Slug + "." + ext); }

    public static void Begin(PadRuntime r, CMode m) {
        if (on != null) { Loader.Log(m.Name + ": not started: another video mode is playing"); return; }
        vf = m.Video;
        if (vf == null || vf.Err != null) { Loader.Log(m.Name + ": not started: " + (vf == null ? "no video mode" : vf.Err)); return; }
        if (!Bind(r)) { Loader.Log(m.Name + ": not started: the engine library did not load (" + bindErr + ")"); return; }
        int err = pLoad(vf.Pack, (uint)vf.Pack.Length);
        if (err != 0) { Loader.Log(m.Name + ": not started: the engine refused its pack (" + err + ")"); return; }
        long seed = vf.Seed, level = 0, offset = 14;
        replay = false; rec = null; holds.Clear(); held = false;
        try {
            if (File.Exists(Trigger(r, "replay"))) {
                var w = File.ReadAllText(Trigger(r, "replay")).Split(new[] { ' ', '\n', '\r', '\t' }, StringSplitOptions.RemoveEmptyEntries);
                for (int i = 0; i + 1 < w.Length; i++) {
                    if (w[i] == "seed") long.TryParse(w[i + 1], out seed);
                    if (w[i] == "level") long.TryParse(w[i + 1], out level);
                    if (w[i] == "offset") long.TryParse(w[i + 1], out offset);
                }
                rec = File.ReadAllBytes(Trigger(r, "inputs"));
                if (File.Exists(Trigger(r, "holds")))
                    foreach (var x in File.ReadAllText(Trigger(r, "holds")).Split(new[] { ' ', '\n', '\r', ',' }, StringSplitOptions.RemoveEmptyEntries)) {
                        long k; if (long.TryParse(x, out k)) holds.Add(k);
                    }
                replay = true;
                Loader.Log("vm " + vf.Slug + ": replay of " + rec.Length + " steps, " + holds.Count + " hold(s)");
            }
        } catch (Exception e) { Loader.Log("vm " + vf.Slug + ": the replay did not read (" + e.Message + "): the buttons play"); replay = false; }
        pOffset((int)offset);
        pStart((uint)seed, (int)level);
        int okPics = 0;
        foreach (var p in vf.Pics) {
            int a, w, h;
            int.TryParse(p[0], out a); int.TryParse(p[2], out w); int.TryParse(p[3], out h);
            if (pAtlas(a, Path.Combine(r.Dir, p[1]), w, h, p.Length > 4 && p[4] == "nearest" ? 1 : 0) == 0) okPics++;
            else Loader.Log("vm " + vf.Slug + ": picture sheet " + p[1] + " did not read");
        }
        for (int i = 0; i < 3; i++) btn[i] = vf.Buttons[i].Length > 0 ? PadRuntime.FindSwitch(vf.Buttons[i]) : -1;
        on = m;
        began = t0 = lastSearch = statT = PadTime.Now;
        steps = behind = frames = 0; drawMs = drawMax = 0; lastSub = uint.MaxValue; totAt = -1f; totA = -1; nchg = 0; lastIn = 0; clip = -1; clipDone = false; finished = false;
        outcome = -1; paid = 0;
        // the ball held, the flippers dead, the ball search waiting, the game's music quiet
        if (gateBound) pGate(1);
        r.VideoTakesFlippers();                  // PAD-2369: a blocks mode's own hold on them, given back first
        flippersOff = Glue.FlippersOff();
        Glue.SearchPause(true);
        muted = Glue.MusicSources().Where(s => s != null && !s.mute).ToList();
        foreach (var s in muted) s.mute = true;
        startPaid = 0;
        if (vf.PayStart > 0) { long got = r.Score(vf.PayStart); m.Total += got; startPaid = got; }
        Overlay();
        Loader.Log("vm " + vf.Slug + ": begins - " + vf.Title + ", seed " + seed + " level " + level + ", " + okPics + " of " +
            vf.Pics.Count + " picture sheet(s); ball " + (gateBound ? "held (the game's coil messages held back)" : "NOT held (no coil gate)") +
            "; flippers " + (flippersOff ? "off" : "LIVE (this title's glue cannot turn them off)") + "; buttons " +
            string.Join(" ", vf.Buttons.Select((b, i) => b + "=" + btn[i]).ToArray()) + "; " +
            (replay ? "buttons from the replay" : "the cabinet's buttons") + "; frame " + fw + "x" + fh + " on a " + Screen.width + "x" + Screen.height + " screen");
    }

    static void Overlay() {
        // the stage at its own size inside a frame of the screen's shape: the GPU scales it up to the screen
        int sw = Math.Max(1, Screen.width), sh = Math.Max(1, Screen.height);
        float s = Math.Min(sw / 1360f, sh / 768f);
        float k = s > 1f ? 1f / s : 1f;
        fw = Math.Max(16, (int)Math.Round(sw * k)); fh = Math.Max(16, (int)Math.Round(sh * k));
        root = new GameObject("PadVideoMode");
        UnityEngine.Object.DontDestroyOnLoad(root);
        var c = root.AddComponent<Canvas>();
        c.renderMode = RenderMode.ScreenSpaceOverlay;
        c.sortingOrder = 31000;                    // over the game and the modes' panel
        var g = new GameObject("stage");
        g.transform.SetParent(root.transform, false);
        img = g.AddComponent<RawImage>();
        var rt = img.rectTransform;
        rt.anchorMin = Vector2.zero; rt.anchorMax = Vector2.one; rt.offsetMin = rt.offsetMax = Vector2.zero;
        tex = new Texture2D(fw, fh, TextureFormat.RGBA32, false);
        tex.filterMode = FilterMode.Bilinear; tex.wrapMode = TextureWrapMode.Clamp;
        img.texture = tex;
        img.uvRect = new Rect(0, 1, 1, -1);         // the library's rows run top down
        img.color = new Color(1, 1, 1, 0);          // nothing until the first frame
        var cg = new GameObject("clip");
        cg.transform.SetParent(root.transform, false);
        clipImg = cg.AddComponent<RawImage>();
        var crt = clipImg.rectTransform;
        crt.anchorMin = Vector2.zero; crt.anchorMax = Vector2.one; crt.offsetMin = crt.offsetMax = Vector2.zero;
        clipImg.color = Color.black;
        cg.SetActive(false);
        fx = root.AddComponent<AudioSource>(); bed = root.AddComponent<AudioSource>();
        fx.playOnAwake = bed.playOnAwake = false; fx.spatialBlend = bed.spatialBlend = 0f;
        var vc = Glue.VoiceChannel();
        if (vc != null) { fx.outputAudioMixerGroup = vc.outputAudioMixerGroup; fx.volume = Math.Max(vc.volume, 0.2f); }
        var ms = muted.FirstOrDefault(x => x != null);
        if (ms != null) { bed.outputAudioMixerGroup = ms.outputAudioMixerGroup; bed.volume = Math.Max(ms.volume, 0.2f); }
    }

    static uint Buttons() {
        uint b = 0;
        if (btn[0] >= 0 && Glue.SwitchHeld(btn[0])) b |= IN_LEFT;
        if (btn[1] >= 0 && Glue.SwitchHeld(btn[1])) b |= IN_RIGHT;
        if (btn[2] >= 0 && Glue.SwitchHeld(btn[2])) b |= IN_ACTION;
        return b;
    }

    static bool Holding(PadRuntime r) {
        if (held) {
            // <slug>.go naming the held step lets it go on (the proof's driver writes it; the game may not be able to
            // delete a file the driver made, so the step it names is the token, not the file being there)
            string go = "";
            try { if (File.Exists(Trigger(r, "go"))) go = File.ReadAllText(Trigger(r, "go")).Trim(); } catch (Exception) { }
            if (go != heldAt.ToString()) return true;
            held = false;
            t0 = PadTime.Now - steps / 60f;          // the held time is not owed
            Loader.Log("vm " + vf.Slug + ": goes on from step " + pStepNo());
            return false;
        }
        uint sn = pStepNo();
        if (holds.Remove(sn)) { held = true; heldAt = sn; Loader.Log("vm " + vf.Slug + ": held at step " + sn); return true; }
        return false;
    }

    public static void Tick(PadRuntime r) {
        if (on == null) return;
        float now = PadTime.Now;
        if (totAt >= 0f) {             // the total on the last frame, then the game has its screen back
            if ((now - totAt) * 1000f >= TOTAL_MS) { var tm = on; Finish(r, totWord, false); r.EndVideo(tm, totWord); return; }
            Draw();
            return;
        }
        if (now - lastSearch >= 2f) { lastSearch = now; Glue.SearchPause(true); if (flippersOff) Glue.FlippersKeepOff(); }
        long due = (long)((now - t0) * 60f);
        int more = 1;
        for (int k = 0; k < 4 && steps < due && more != 0; k++) {
            if (replay && Holding(r)) break;
            uint input;
            if (replay) {
                if (steps >= rec.Length) { Finish(r, "out of replayed buttons", false); return; }
                input = rec[steps];
            } else {
                input = Buttons();
                if (clip >= 0 && (clipDone || (vp == null && pStepNo() - clipStep >= 120))) input |= IN_CLIP_DONE;
                if ((input & 7u) != lastIn && nchg++ < 64)
                    Loader.Log("vm " + vf.Slug + ": step " + pStepNo() + " buttons " + ((input & IN_LEFT) != 0 ? "L" : "-") +
                        ((input & IN_RIGHT) != 0 ? "R" : "-") + ((input & IN_ACTION) != 0 ? "A" : "-"));
                lastIn = input & 7u;
            }
            more = pStep(input);
            steps++;
            Cues(r);
            Events(r);
        }
        if (!held && steps + 4 < due) { behind += due - steps; t0 = now - steps / 60f; }   // a stall: not owed
        if (now - statT >= 60f) {
            Loader.Log("vm " + vf.Slug + ": " + steps + " steps so far, " + behind + " dropped by stalls, " + frames + " frames, " +
                (frames > 0 ? (drawMs / frames).ToString("0.00") : "-") + " ms a frame on average to draw");
            statT = now;
        }
        if (more == 0) {
            int o = pOutcome();
            long pts = (long)pScore() * vf.PayScale;
            if (pts < vf.PayFloor) pts = vf.PayFloor;
            if (pts > 0) { paid = r.Score(pts); on.Total += paid; }
            LastScore = pScore(); LastPaid = paid;       // PAD-2369: for the mode's video_done blocks
            Loader.Log("vm " + vf.Slug + ": pays " + paid + " (" + pScore() + " x " + vf.PayScale + (pts == vf.PayFloor && vf.PayFloor > 0 ? ", its floor" : "") + ")");
            string word = o == 1 ? "won" : "lost";
            if (pTotal == null) { var m = on; Finish(r, word, false); r.EndVideo(m, word); return; }
            if (clip >= 0) { clip = -1; StopClip(); }
            totAt = now; totPts = startPaid + paid; totA = -1; totWord = word;
            Loader.Log("vm " + vf.Slug + ": the play is over (" + word + "): its total, " + totPts + " points, stays on its last frame for " + TOTAL_MS + " ms");
        }
        Draw();
    }

    static void Draw() {
        if (pCover == null) return;
        bool clipOurs = clip >= 0 && vp != null;
        uint sn = pStepNo();
        if (totAt >= 0f) {             // the band fading in: the same list again, a frame a fade
            float ms = (PadTime.Now - totAt) * 1000f;
            int a = ms >= TOTAL_FADE_MS ? 256 : (int)(ms * 256f / TOTAL_FADE_MS);
            if (a != totA) { pTotal(1, totPts, a); if (pSubmit(fw, fh, pCover() != 0 ? 0u : STRAIGHT) != 0) totA = a; }
        } else if (sn != lastSub && pSubmit(fw, fh, pCover() != 0 ? 0u : STRAIGHT) != 0) lastSub = sn;   // a new list only
        uint step;
        IntPtr px = pTake(out step);
        if (px != IntPtr.Zero && !clipOurs) {
            tex.LoadRawTextureData(px, fw * fh * 4);
            tex.Apply(false);
            img.color = Color.white;
            frames++;
            double ms = pDrawMs(); drawMs += ms; if (ms > drawMax) drawMax = ms;
            if (frames == 1) Loader.Log("vm " + vf.Slug + ": first frame at step " + step + ", drawn in " + ms.ToString("0.00") + " ms (" + fw + "x" + fh + ")");
        }
    }

    static void Cues(PadRuntime r) {
        int n = pCues(cuebuf, 16);
        for (int i = 0; i < n; i++) {
            int snd = cuebuf[4 * i], op = cuebuf[4 * i + 1];
            string did = "NOT on this machine";
            string[] s;
            if (op == 0 && vf.Sounds.TryGetValue(snd, out s)) {
                bool call = s[0] == "call" || s[0] == "callout";
                Files.Clip(r, s[1], c => { if (c != null && on != null) fx.PlayOneShot(c); });
                did = "played";
                if (call) did = "played (" + s[0] + ")";
            } else if (op == 1 && vf.Sounds.TryGetValue(snd, out s)) {
                Files.Clip(r, s[1], c => { if (c != null && on != null) { bed.clip = c; bed.loop = true; bed.Play(); } });
                did = "the music";
            } else if (op == 2) { bed.Stop(); did = "quiet"; }
            Loader.Log("vm sound: step " + (pStepNo() - 1) + ": cue " + snd + " op " + op + " -> " + did);
        }
    }

    static void Events(PadRuntime r) {
        int n = pEvents(evbuf, 64);
        for (int i = 0; i < n; i++) {
            int t = evbuf[4 * i], a = evbuf[4 * i + 1], b = evbuf[4 * i + 2], c = evbuf[4 * i + 3];
            uint sn = pStepNo();
            switch (t) {
            case EV_CLIP_START: {
                clip = a; clipStep = sn; clipDone = false;
                string f;
                StopClip();
                if (!replay && vf.Clips.TryGetValue(a, out f)) PlayClip(r, f);
                Loader.Log("vm " + vf.Slug + ": step " + sn + " clip " + a + " " + (vp != null ? "plays full screen" : replay ? "(the replay says when it ends)" : "has no file: its card stands 2 s"));
                break;
            }
            case EV_CLIP_STOP:
                Loader.Log("vm " + vf.Slug + ": step " + sn + " clip " + a + " " + (b != 0 ? "skipped" : "ended"));
                clip = -1; StopClip();
                break;
            case EV_PHASE_START: Loader.Log("vm " + vf.Slug + ": step " + sn + " phase " + a + " starts (try " + (b + 1) + ")"); break;
            case EV_PHASE_WON: Loader.Log("vm " + vf.Slug + ": step " + sn + " phase " + a + " WON, health " + c); break;
            case EV_PHASE_LOST: Loader.Log("vm " + vf.Slug + ": step " + sn + " phase " + a + " LOST, " + b + " tries left"); break;
            case EV_FINISHED:
                finished = true; outcome = a != 0 ? 1 : 0;
                Loader.Log("vm " + vf.Slug + ": step " + sn + " FINISHED " + (a != 0 ? "WON" : "LOST") + ", score " + b + (c != 0 ? ", no hit taken" : ""));
                break;
            }
        }
    }

    static void PlayClip(PadRuntime r, string file) {
        var cg = clipImg.gameObject;
        vp = cg.GetComponent<VideoPlayer>() ?? cg.AddComponent<VideoPlayer>();
        vp.playOnAwake = false; vp.source = VideoSource.Url; vp.url = "file://" + Path.Combine(r.Dir, file);
        vp.isLooping = false; vp.audioOutputMode = VideoAudioOutputMode.None; vp.renderMode = VideoRenderMode.RenderTexture;
        vp.prepareCompleted += p => {
            var rt = new RenderTexture((int)Math.Max(16, p.width), (int)Math.Max(16, p.height), 0);
            p.targetTexture = rt; clipImg.texture = rt; clipImg.color = Color.white; p.Play();
        };
        vp.loopPointReached += p => { clipDone = true; };
        vp.errorReceived += (p, e) => { Loader.Log("vm clip " + file + ": " + e); clipDone = true; };
        clipImg.color = Color.black;
        cg.SetActive(true);
        vp.Prepare();
    }

    static void StopClip() {
        if (vp != null) { try { vp.Stop(); } catch (Exception) { } UnityEngine.Object.Destroy(vp); vp = null; }
        if (clipImg != null) { clipImg.texture = null; clipImg.gameObject.SetActive(false); }
    }

    // every way a play ends comes here; nothing of it stays behind. outside: a tilt, the ball's end, the game's end
    public static long LastScore, LastPaid;      // PAD-2369: the last play's
    public static void Finish(PadRuntime r, string why, bool outside) {
        if (on == null) return;
        var m = on;
        Loader.Log("vm " + vf.Slug + ": END steps=" + pStepNo() + " hash=" + pHash().ToString("x16") + " outcome=" + pOutcome() +
            " score=" + pScore() + " (" + why + ")");
        on = null;
        m.EndedAt = PadTime.Now;
        string kick = "";
        // the coil named after the holder that started the play goes first; the game's own asks are the fallback
        string hold = m.Start.Count > 0 ? Glue.SwitchName(m.Start[0]) : "";
        string stem = PadRuntime.Tok(hold).Replace("_", "");
        string named = stem.Length < 3 ? null : Glue.CoilNames().FirstOrDefault(c => {
            string n = PadRuntime.Tok(c).Replace("_", ""); return n == stem || n.Contains(stem); });
        if (gateBound) {
            pGate(0);
            var coils = new int[4]; var counts = new int[4];
            int n = pCoils(coils, counts, 4);
            if (n > 0) {
                kick = "; the game asked to fire " + string.Join(", ", Enumerable.Range(0, n).Select(i => "coil " + coils[i] + " x" + counts[i]).ToArray()) +
                    " while it held, " + pDropped() + " message(s) held back";
                int hc = named != null ? -1 : pHolder();
                if (hc >= 0) kick += pKick(hc) != 0 ? "; coil " + hc + " fired now (the ball kicked out)" : "; the kick did not go";
            } else kick = "; the game asked to fire nothing while it held";
        }
        if (!kick.Contains("kicked out")) {        // its holder's own coil (by name), else the only coil of its kind
            string coil = named;
            if (coil == null && stem.Length >= 3)    // "rightscoop" -> a coil named scoop, if it is the only one
                foreach (var w in new[] { "scoop", "vuk", "saucer", "kick", "eject", "popper" })
                    if (stem.Contains(w)) {
                        var c = Glue.CoilNames().Where(x => PadRuntime.Tok(x).Contains(w)).ToList();
                        if (c.Count == 1) coil = c[0];
                    }
            string how = coil != null ? Glue.CoilPulse(coil, 0) : null;
            kick += how != null ? "; " + coil + " pulsed (" + how + "): the ball kicked out by its holder's coil" :
                "; no coil of the game's is named after " + hold + ": the game ejects it as it does";
        }
        if (flippersOff && !(outside && why.Contains("tilt"))) Glue.FlippersOn();
        Glue.SearchPause(false);
        foreach (var s in muted) if (s != null) s.mute = false;
        muted = new List<AudioSource>();
        StopClip();
        if (root != null) UnityEngine.Object.Destroy(root);
        root = null; img = null; clipImg = null;
        if (tex != null) UnityEngine.Object.Destroy(tex);
        tex = null;
        if (pFree != null) pFree();
        Loader.Log("vm " + vf.Slug + ": ended - " + why + kick + "; flippers " + (!flippersOff ? "were never off" : outside && why.Contains("tilt") ? "left to the game" : "back") +
            "; " + frames + " frames drawn, " + (frames > 0 ? (drawMs / frames).ToString("0.00") : "-") + " ms a frame on average (" + drawMax.ToString("0.00") +
            " the most) on the drawing thread; " + (PadTime.Now - began).ToString("0.0") + " s");
    }
}
}
