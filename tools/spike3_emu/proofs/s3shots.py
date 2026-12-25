"""s3shots.py - PAD-2379's proof files for PROOF=startall (s3proof.sh) on one Spike 3 title:

    python3 s3shots.py <card folder> <port> <switch id> <out folder>

``<out>/modes.txt`` is the MODE_LIST of every mode the port can start; ``<out>/files/sounds.cfg`` puts a sound on
that switch in each of the first modes it can tell are running. No new recording is needed: ``SHOT_IDS=52,53`` takes those modes instead; the request that carries
them is the build's first measured one, and the file played is the second one's own record. The mode.log says which
record the game took ("looked up its record, took file k's").
"""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "..", "..")))
sys.path.insert(0, HERE)


def main(argv):
    from pinball_decryptor.plugins.stern import accessibility as AC
    from pinball_decryptor.plugins.stern import game_mode_start as GMS
    from pinball_decryptor.plugins.stern import mode_project as MP
    from pinball_decryptor.plugins.stern import sound_modes as SMo
    from pinball_decryptor.plugins.stern.spike3_sound import ImageSound
    import s3carriers as C
    card, port, switch, out = argv[1], os.path.abspath(argv[2]), int(argv[3]), argv[4]
    prof = next(p for p in MP.profiles().values() if os.path.abspath(MP.port_path(p)) == port)
    prog, image = C._paths(card)
    recs = {r.index: r for r in ImageSound(image).records}
    by = {c[0]: recs[c[2]] for c in C.candidates(prog, image)}
    carrier, played = [r for r in AC.carrier_calls(prof) if r in by][:2]

    def key(r):
        return struct.pack("<II", by[r].flags_lo, by[r].param)
    only = {int(x) for x in os.environ.get("SHOT_IDS", "").split(",") if x}     # just these modes, past the first 32
    rows = [r for r in SMo.game_modes(prof) if not only or r[0] in only][:SMo.SHOT_MAX]
    text = SMo.cfg_text(0, 0, [], False, shots={"request": carrier, "key": key(carrier), "files": [
        (n, switch, key(played), 2000) for n, _name in rows]})
    os.makedirs(os.path.join(out, "files"), exist_ok=True)
    with open(os.path.join(out, "files", "sounds.cfg"), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    with open(os.path.join(out, "modes.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("|".join(m["value"] for m in GMS.modes_for_port(port)))
    print("%s: %d modes, %d with a sound on switch %d" % (prof.key, len(GMS.modes_for_port(port)), len(rows), switch))


if __name__ == "__main__":
    main(sys.argv)
