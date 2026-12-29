"""PAD-2639 rig proof: a mode folder with light shows for added songs, from generated tones only.

    proof_pad2639_stage.py <title> <out dir>        (the app's Python)

Each song of the title gets three added files: two that play in turn with the game's own, and one for Music Mode 2. The
shows: the song's own red, the second file's blue, the Music Mode 2 file's green; the third file has no show of its own,
so it plays the song's red one. The app writes both files (Sounds: the Write's sync; Lights: the page's save)."""
import json, math, os, shutil, struct, sys, wave
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (("tools", "jjp_emu"), ("tools", "pb_modes"), ("tools", "bof_emu", "modes"), ("tools", "spooky_emu", "modes"), ()):
    sys.path.insert(0, os.path.join(REPO, *p))
BJ = "Audio/Music/%s.wav"
T = {
    "beetlejuice": ("mkspkmodes", "beetlejuice-2026.09.15.11", [BJ % n for n in (
        "music_bj_attractmode_v1_01_loop_filtered_distorted_fadeout", "music_ball_1_intro_loop",
        "music_ball_1_base_mode_loop")]),
    "alice": ("mkspkmodes", "alice_cooper-1.1.0.5", ["alice/room/foyerupdate.wav", "alice/Theme_From_Nightmare_Castle_M2.wav"]),
    "dune": ("mkbofmodes", "dune-2026.11.10", ["assets/sounds/music/%s.wav" % n for n in (
        "Palms_of_Arrakis_5.22.25a", "Palms_at_Night_6_3_25_LOOP")]),
    "predator": ("mkpbmodes", "predator-1.0.1", ["audio/OOM/Raven_OOM_SL_General_MU_New_Loop.ogg"]),
    "gnr": ("", "GunsNRoses-v03.03", [
        "music/SongSelect/BG_GnR_SongSelection_2ndHalf_ParadiseCity_Section_DrumBass_LOOP.ogg"]),
}


def tone(path, hz, secs):
    with wave.open(path, "wb") as w:
        w.setparams((2, 2, 44100, 0, "NONE", ""))
        w.writeframes(b"".join(struct.pack("<hh", *(2 * (int(9000 * math.sin(2 * math.pi * hz * i / 44100)),)))
                               for i in range(int(44100 * secs))))


def main(title, out, *songs):
    from pinball_decryptor.core import staged_changes
    from pinball_decryptor.plugins import maker_lights as ML, mode_sounds as MS
    maker, label, known = T[title]
    songs = list(songs) or known
    mk = __import__(maker) if maker else None
    if mk:
        port = mk.load_port(label)
    else:                                              # JJP's runtime reads the mode folder itself
        with open(os.path.join(REPO, "tools", "jjp_emu", "modes", "ports", label + ".json"), encoding="utf-8") as f:
            port = json.load(f)
    shutil.rmtree(out, ignore_errors=True)
    folder, project = os.path.join(out, "modes"), os.path.join(out, "project")
    os.makedirs(folder)
    files = {}
    for name, hz in (("Second Song", 220), ("Third Song", 330), ("Loud Song", 440)):
        files[name] = os.path.join(out, name + ".wav")
        tone(files[name], hz, 20)
    for rel in songs:
        p = os.path.join(project, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tone(p, 110, 2)
    staged_changes.save(project, {"sound_modes": {
        "count": 2, "names": ["Stock", "Loud"], "random": [],
        "slots": {r: {"2": files["Loud Song"]} for r in songs},
        "turns": {r: [files["Second Song"], files["Third Song"]] for r in songs}}})
    shows = []
    for i, r in enumerate(songs):
        for name, colour, more in (("own", "#ff0000", {}), ("second", "#0000ff", dict(ver="t2", file="Second Song.wav")),
                                   ("mode2", "#00ff00", dict(ver="2", file="Loud Song.wav"))):
            step = dict(fx="solid", ms=0, a=colour, b="#000000", rate=0, blend=0)
            shows.append(dict(name="%s_%d" % (name, i + 1), loop=True, song=ML.song_key(r), slot=ML.song_slot(ML.song_key(r)),
                              blades=[dict(step)], speakers=[dict(step)], **more))
    ML.save(folder, ML.layout(port["lamps"]), shows)
    print(MS.sync(project, folder, log=lambda m, *k: print("  ", m)), "files on the machine")
    if maker == "mkpbmodes":
        os.makedirs(os.path.join(out, "vm"))
        print(mk.build_cfg(folder, port, os.path.join(out, "vm")))
    elif mk:
        mk.stage(folder, os.path.join(out, "pad"), port)
    for n in ("lights.show", "sounds.cfg"):
        with open(os.path.join(folder, n), encoding="utf-8") as f:
            print("== " + n + "\n" + "".join(ln for ln in f if not ln.startswith("light ")))


if __name__ == "__main__":
    main(*sys.argv[1:])
