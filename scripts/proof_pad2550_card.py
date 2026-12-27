"""PAD-2550 emulator proof, first half: a card whose themes have dates, written by the app's own code.

    python scripts/proof_pad2550_card.py <out> <Godzilla LE 1.17 card image>

Theme 1 the card as it is; 2 "Christmas" 1 to 31 December; 3 "Birthday" 31 December; 4 "House look", no dates. Each has
its own colour on the attract pages, and its own Battle Select screen (a scene read at boot). Written by
engine.write_image to <out>/card.raw; scripts/proof_pad2550_job.sh boots it. Saved in <out>: write.log. The card is
8 GB: delete it afterwards."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

THEMES = [("Christmas", {"from": "12-01", "to": "12-31"}, [0.3, 1, 0.3, 1]),
          ("Birthday", {"from": "12-31", "to": "12-31"}, [1, 0.3, 0.3, 1]),
          ("House look", None, [0.4, 0.6, 1, 1])]
PAGES = "demand_loaded/394c4a03"            # every page of attract
BOOT = "auto_loaded/cac32730"               # Battle Select: read before the game has its settings


def scenes_of(source):
    """``{which: (card path, Scene)}`` of the two scenes."""
    from pinball_decryptor.plugins.stern import engine, scene_tree
    out = {}
    with open(source, "rb") as f:
        reader = engine._locate(f, engine._linux_partitions(source))[0]
        for path, _ino, inode in reader.iter_regular_files():
            for which in (PAGES, BOOT):
                if which in path and path.endswith("/scene.radium"):
                    out[which] = (path, scene_tree.parse(reader.read_file_bytes(inode)))
    return out


def main():
    out, source = os.path.abspath(sys.argv[1]), sys.argv[2]
    from pinball_decryptor.core.extract_source import write_extract_source
    from pinball_decryptor.plugins.stern import engine, scene_variants as SV, service_menu as SM
    project = os.path.join(out, "proj")
    os.makedirs(project, exist_ok=True)
    write_extract_source(project, source)
    SM.save(project, {"home": [], "machine": ["themes"], "pages": [], "on": ["themes"]})
    found = scenes_of(source)
    path, pages = found[PAGES]
    boot_path, boot = found[BOOT]
    layers = [n.id for n, p, _d in pages.walk() if p is None]
    tops = [n.id for n, p, _d in boot.walk() if p is None]
    SV.set_themes_on(project, True)
    for name, dates, rgba in THEMES:
        n = SV.add_set(project, name)
        if dates:
            SV.set_dates(project, n, dates)
        SV.put_scene_edits(project, n, {
            path: {"edits": [{"op": "tint", "node": i, "mul": rgba} for i in layers]},
            boot_path: {"edits": [{"op": "tint", "node": i, "mul": rgba} for i in tops]}})
    with open(os.path.join(out, "write.log"), "w", encoding="utf-8") as f:
        def log(msg, *a, **k):
            f.write(str(msg) + "\n")
        engine.write_image(source, project, os.path.join(out, "card.raw"), log=log, update=False)
    print("written")


if __name__ == "__main__":
    sys.exit(main())
