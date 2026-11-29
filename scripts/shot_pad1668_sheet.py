"""PAD-1668 proof shot: the printable rules sheet of a project with a blocks mode that plays a video mode.

    python scripts/shot_pad1668_sheet.py <repo> <out_dir> <prefix>

Builds the proof project (scripts/pad1668_project.py: SCOOP RAID and VIDEO SCOOP, Godzilla LE 1.16) with <repo>'s
code, writes its sheet as HTML (rules_sheet.build + to_html) and shoots it in Edge: <out_dir>/<prefix>_rules_sheet.png.
Main words VIDEO SCOOP's run as nothing to shoot and lists SCOOP RAID as a mode in C; the branch says VIDEO SCOOP
plays the video mode, then a multiball of up to 3 balls, and gives SCOOP RAID its phases and what it pays.
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    repo, out_dir, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    sys.path.insert(0, repo)
    sys.path.insert(0, HERE)
    import pad1668_project as P
    from pinball_decryptor.plugins.stern import block_modes as BM, rules_sheet as RS
    from pinball_decryptor.plugins.stern import video_mode_build as VMB
    scratch = tempfile.mkdtemp(prefix="pad1668s-")
    project = os.path.join(scratch, "Godzilla LE 1.16 Extract")
    os.makedirs(os.path.join(project, "modes"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_name": "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"}, f)
    P.make(project)
    try:
        BM.save(project, P.BLOCKS, BM.load(project, P.BLOCKS))
    except Exception as e:                        # noqa: BLE001 - main cannot save a program with video steps
        print("blocks not saved:", e)
        prog = BM.load(project, P.BLOCKS) if hasattr(BM, "VIDEO_RESULTS") else None
        if prog is None:                         # main: its C written from what main can say of it
            with open(os.path.join(project, "modes", P.BLOCKS, P.BLOCKS + ".c"), "w") as f:
                f.write('#define MODE_NAME "VIDEO SCOOP"\n')
    try:
        VMB.refresh(project)
    except Exception as e:                        # noqa: BLE001
        print("video mode not built:", e)
    sheet = RS.build(project, label="Godzilla Premium/LE 1.16")
    html = RS.to_html(sheet)
    page = os.path.join(scratch, "sheet.html")
    with open(page, "w", encoding="utf-8") as f:
        f.write(html)
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge")
        pg = b.new_page(viewport={"width": 1100, "height": 900})
        pg.goto("file:///" + page.replace("\\", "/"))
        pg.wait_for_timeout(800)
        out = os.path.join(out_dir, "%s_rules_sheet.png" % prefix)
        pg.screenshot(path=out, full_page=True)
        print("shot", out)
        b.close()


if __name__ == "__main__":
    main()
