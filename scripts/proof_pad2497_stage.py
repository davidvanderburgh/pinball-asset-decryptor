"""PAD-2497 rig proof, the Windows half: a project with three themes, taken to the machine's files by the app's own code.

    python scripts/proof_pad2497_stage.py <projects dir> <out dir> <name> [...]

Theme 2 "Winter" = pictures washed blue with a WINTER band, clips of its own (flat blue, a moving box), music mode 2;
theme 3 "Black and white" = a color look alone.  Everything drawn here is generated or made from the game's own
picture; nothing is kept.  proof_pad2497.sh then boots <out>/<name> and changes the theme on the machine."""
import json
import os
import re
import shutil
import subprocess
import sys
import wave

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
sys.stdout.reconfigure(encoding="utf-8")
#: name -> maker, title, which pictures, which clips, one song (patterns over the project's paths); None = none
GAMES = {
    "bof_labyrinth": ("bof", "labyrinth", r"images/(attract|BACK|press_start|background|bg_\d|ball_start|high_score)",
                      r"videos/attract[^/]*\.ogv$|videos/attract/", r"audio/main_gameplay_dpp_remaster_01"),
    "bof_winchester": ("bof", "winchester", r"images/(BG_|.*_BG|Highest|ArrowL|GrandCh)", r"videos/attract/",
                       r"audio/BOF_G3_Music_Gen"),
    "spooky_looney": ("spooky", "legends_of_tera", r"textures/", None, r"\.(wav|ogg|mp3)$"),
    "ap_houdini": ("ap", "houdini", r"assets/dmd/([^/]*\.png|apilogo_attract/|houdini_attract/|insert_coin/|press_start/|backgrounds/|curtain|empty_stage/|posters/)", None, r"assets/sounds/.*(main|theme|music)"),
    "ap_tank": ("ap", "galactic_tank_force-25", r"assets/screen/(attract|highscore|iceCreamSocial|misc|success_titles)/", r"assets/screen/(attract|highscore|iceCreamSocial)/",
                r"assets/sounds/.*(main|theme|music)"),
    "spooky_rm": ("spooky", "rick_and_morty", r"assets/dmd/.*(bg|background|logo|attract|score)", r"attract_videos/", r"assets/sound.*(main|theme|music)"),
    "spooky_h78": ("spooky", "halloween_78", r"assets/dmd/animations/", r"^assets/dmd/animations/(attract|highscore|main)", r"assets/sound/music/"),
    "spooky_ed": ("spooky", "evil_dead", r"^assets/video/.*\.png", r"^assets/video/(attract|baseDisplays)/", r"Resources/music/"),
    "spooky_scooby": ("spooky", "scooby_doo", None, r"/video/(attract|main|ui|character|creeper/attract|high|title|base)", r"_extracted_assets/audio/.*(main|theme|music)"),
    "pb_abba": ("pb", "abba-1.41", r"media/pics/(?!service)", r"media/Animations/", r"\.ogg$"),
    "pb_alien": ("pb", "alien-4.1", r"media/(pics|Animations|UIAssets/(Dashboard|OOM_Timer))/(?!service)", r"Animations/(OutofMode|[aA])", r"(?i)(main|theme|music).*\.ogg$"),
    "dp_tbl": ("dp", "big_lebowski-1.15", r"/sequences/", r"/sequences/", r"\.(wav|ogg)$"),
    "jjp_gnr": ("jjp", "E:/D-drive backup 2026-12-23/Pinball/images/JJP/GunsNRoses-v03.03.iso", r"^graphics/(Attract Mode|Skill Shot|Back Panel Display|Bonus|Patches|High Score)|PlayerMenu/", r"^graphics/(Attract Mode|Back Panel Display/Attract Mode|Skill Shot)/", r"^sound/.*(?i:main|theme|music|attract)"),
    "jjp_wonka": ("jjp", "E:/D-drive backup 2026-12-23/Pinball/images/JJP/Wonka-v03.03.iso", r"^graphics/|PlayerMenu/", r"^graphics/(Attract Mode|UI|Solo Shows)/", r"^sound/.*(?i:main|theme|music|attract)"),
    "spooky_beetlejuice": ("spooky", "beetlejuice", r"/textures/", r"/video/attract/", r"_extracted_assets/audio/.*(main|theme|music)"),
}
IMG, VID, SND = (".png", ".webp", ".jpg", ".jpeg", ".tga"), (".ogv", ".mp4", ".mov", ".webm", ".cdmd"), (".wav", ".ogg", ".mp3")


def walk(project):
    for root, dirs, files in os.walk(project):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for fn in files:
            yield os.path.relpath(os.path.join(root, fn), project).replace(os.sep, "/")


def winter(src, dst):
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    im = Image.open(src).convert("RGBA")
    a = im.getchannel("A")
    out = ImageOps.colorize(im.convert("L"), (0, 20, 90), (190, 235, 255)).convert("RGBA")
    if min(im.size) >= 60:
        d, h = ImageDraw.Draw(out), max(12, im.height // 8)
        d.rectangle((0, 0, im.width, h + 6), fill=(0, 90, 255, 255))
        d.text((im.width // 2, 3), "WINTER", font=ImageFont.truetype("arialbd.ttf", h), fill="white", anchor="mt")
    out.putalpha(a)
    out.save(dst)


def one(projects, out, name):
    from pinball_decryptor.plugins import mode_extras as MX
    from pinball_decryptor.plugins import mode_themes as MT
    from pinball_decryptor.core import registry
    registry.load_plugins()
    key, start, pic_re, clip_re, song_re = GAMES[name]
    project, d = os.path.join(projects, name), os.path.join(out, name)
    shutil.rmtree(d, ignore_errors=True)
    art = os.path.join(d, "art")
    os.makedirs(art)
    os.environ["PAD_%s_MODES_DIR" % key.upper()] = os.path.join(d, "titles")
    CM = MT.modes_module(key)
    ports = [x[:-5] for x in sorted(os.listdir(CM.ports_dir())) if x.startswith(start)]
    label = CM.label_for_card(start) if key == "jjp" else start if start in ports else ports[-1]
    rels = sorted(walk(project))

    def pick(rx, exts, most):
        got = [r for r in rels if rx and r.lower().endswith(exts) and re.search(rx, r)]
        ed = [r for r in got if "_EDITABLE" in r or "_extracted" in r]      # what the tabs list
        return (ed or got)[:most]
    pics, clips, songs = pick(pic_re, IMG, 700), pick(clip_re, VID, 60), pick(song_re, SND, 1)
    if key == "dp":             # a still is a .cdmd of one frame
        from pinball_decryptor.plugins.dp import cdmd
        still = {r: cdmd.cdmd_video_info(os.path.join(project, r)) for r in rels if r.endswith(".cdmd") and "/sequences/" in r}
        pics, clips = [r for r, v in still.items() if not v], [r for r, v in still.items() if v and v[2] > 2]
    images = {}
    for i, r in enumerate(pics):
        dst = os.path.join(art, "p%03d.png" % i)
        try:
            src = os.path.join(project, r)
            if key == "dp":
                cdmd.cdmd_to_png(src, dst, dmd=False)
                src = dst
            winter(src, dst)
            images[r] = dst
        except Exception as e:      # noqa: BLE001 - a picture Pillow cannot read is left out
            print("left out", r, e)
    clip = os.path.join(art, "winter.mp4")
    subprocess.check_call([
        "ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=0x0050c0:s=1280x720:r=30:d=8", "-f", "lavfi",
        "-i", "color=white:s=120x120:r=30:d=8", "-filter_complex",
        "[0][1]overlay=x=mod(t*300\\,1160):y=300,drawtext=fontfile='C\\:/Windows/Fonts/arialbd.ttf':text=WINTER:fontcolor=white:fontsize=140:x=(w-tw)/2:y=80",
        "-t", "8", "-pix_fmt", "yuv420p", clip])
    song = os.path.join(art, "winter.wav")
    with wave.open(song, "wb") as w:
        w.setnchannels(2), w.setsampwidth(2), w.setframerate(44100)
        w.writeframes(b"\x00\x08\x00\x08" * 44100 * 4)
    side = os.path.join(project, ".staged_changes.json")
    with open(side, "w", encoding="utf-8") as f:
        json.dump({
            "scene_variants": {"names": ["Standard", "Winter", "Black and white"], "on": True, "images": {"2": images},
                               "clips": {"2": {r: clip for r in clips}} if clips else {}, "video_on": [] if os.environ.get("NOLOOK") else [3],
                               "music": {"2": 2}},
            "video_color_profiles": {"@3:theme video": {"name": "Black and white", "gamma": [1, 1, 1], "gain": [1, 1, 1], "lift": [0, 0, 0], "saturation": 0.0}},
            "sound_modes": {"names": ["Stock Songs", "Winter Songs"], "slots": {r: {"2": song} for r in songs}}}, f)
    print(name, label, len(images), "pictures", len(clips), "clips", songs, MT.refusals(key, label))
    lines = []
    if key == "spooky":
        CM.sync_themes(label, project, lambda t, *_a: lines.append(t), None)
    elif key == "pb":
        from pinball_decryptor.plugins.pb import pipeline as PP
        pipe = type("Pipe", (), {"_log": lambda _s, t, *_a: lines.append(t)})()
        PP.pb_sounds(pipe, project, {"pb_abba": "pbap141.upd", "pb_alien": "pbap411.upd"}[name]), PP.pb_themes(pipe, project, {"pb_abba": "pbap141.upd", "pb_alien": "pbap411.upd"}[name])
    elif key == "jjp":
        from pinball_decryptor.plugins.jjp import pipeline as JP
        pipe = type("Pipe", (), {"log": lambda _s, t, *_a: lines.append(t)})()
        JP._jjp_sounds(pipe, project, start), JP._jjp_themes(pipe, project, start)
        for rel, src in CM.mk().folder_files(CM.title_dir(label)):
            if rel == "title.cfg" or not rel.endswith((".mode", ".so")):
                os.makedirs(os.path.dirname(os.path.join(d, "try", rel)), exist_ok=True)
                shutil.copyfile(src, os.path.join(d, "try", rel))
    else:
        MX.sync(key, label, project, lambda t, *_a: lines.append(t))
    print("\n".join("  " + str(x) for x in lines[-12:]))
    got = os.path.join(d, "try") if key == "jjp" else CM.stage_try(label, os.path.join(d, "try"))
    got = got if os.path.isdir(got) else os.path.dirname(got)
    with open(os.path.join(d, "env.sh"), "w", encoding="utf-8", newline="\n") as f:
        f.write("LABEL=%s\nPAD_REL=%s\nTITLE=%s\n" % (label, os.path.relpath(got, d).replace("\\", "/"), start))
    for root, _dirs, files in os.walk(got):
        print("  ", os.path.relpath(root, got), len(files), "files",
              sum(os.path.getsize(os.path.join(root, x)) for x in files) >> 20, "MB")


if __name__ == "__main__":
    for n in sys.argv[3:]:
        one(os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), n)
