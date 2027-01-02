"""PAD-2817 proof, first half: the reporter's card, written by the app's own code the way a Mac writes it.

    PAD_PINNED_DIRECT=1 [PAD_E2FSPROGS_DIR=<dir>] python scripts/proof_pad2817_card.py <out> <card image> <public key file>

A fresh project of the card (Jurassic Park LE 1.16 in the report) with Practice Mode, Practice Ball Save, Practice Auto
Quit and Game History ticked and On, and remote access with the given key. Written to <out>/pad2817_<out name>.raw:
engine.write_image, then the remote access step, in the order the app's Write does them. PAD_PINNED_DIRECT=1 takes the
Mac's route on any computer. Prints the card's sha256 before and after the remote access step; the whole log is
<out>/write.log. The card is 8 GB: delete it afterwards.

PAD_PROOF_NO_HOLES=1: the drive refuses to say which parts of a file hold data, with the error a Mac OS Extended drive
gives (what stopped the reporter's Write)."""
import errno
import hashlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def no_holes():
    real = os.lseek

    def lseek(fd, pos, how):
        if how in (os.SEEK_DATA, os.SEEK_HOLE):
            raise OSError(errno.ENOTTY, os.strerror(errno.ENOTTY))
        return real(fd, pos, how)
    os.lseek = lseek


def main():
    if os.environ.get("PAD_PROOF_NO_HOLES") == "1":
        no_holes()
    out, source, key = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    from pinball_decryptor.core import card_extras, ssh_card
    from pinball_decryptor.core.extract_source import write_extract_source
    from pinball_decryptor.plugins.stern import engine, service_menu as SM
    project, card = os.path.join(out, "proj"), os.path.join(out, "pad2817_%s.raw" % os.path.basename(out))
    os.makedirs(project, exist_ok=True)
    write_extract_source(project, source)
    keys = [SM.MSEL_KEY, SM.PSAVE_KEY, SM.PIDLE_KEY, SM.HISTORY_KEY]
    SM.save(project, {"home": [], "machine": keys, "pages": [], "on": keys, "values": {k: 2 for k in keys}})
    with open(key, encoding="utf-8") as f:
        card_extras.save(project, True, f.read())
    with open(os.path.join(out, "write.log"), "w", encoding="utf-8") as f:
        def log(msg, *a, **k):
            f.write(str(msg) + "\n")
            f.flush()
        config = ssh_card.validate_request(source, project)
        engine.write_image(source, project, card, log=log, update=False)
        print("written   ", sha(card), flush=True)
        log(ssh_card.apply_to_build(source, card, config, log=log))
    print("with remote", sha(card))


if __name__ == "__main__":
    sys.exit(main())
