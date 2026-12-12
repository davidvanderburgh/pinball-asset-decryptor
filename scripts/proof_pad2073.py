r"""PAD-2073 proof: export a real project, rebuild it on a stock-only copy of its extract with Import, compare.

    python scripts/proof_pad2073.py <project> <work dir>

The project is never written: <work dir>/src is a hard-linked mirror of it (the app replaces a file it writes, so a
link is never written through). <work dir>/fresh is a new project holding only the extract (each file the project
changed in place put back to its stock bytes from .orig, or a stand-in). The real Export and Import commands run
through the web UI harness, then every file and every setting of the two projects is compared.
"""
import hashlib
import json
import os
import shutil
import sys
import time

TREE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TREE)
from pinball_decryptor.core import project_bundle as PB, replacement_export as rx, staged_changes  # noqa: E402
from pinball_decryptor.core.checksums import read_baseline_any  # noqa: E402

SKIP = set(PB.SKIP_DIRS)


def link_tree(src, dst, keep=lambda rel: True):
    n = 0
    for root, dirs, names in os.walk(src):
        rr = os.path.relpath(root, src).replace("\\", "/")
        dirs[:] = [d for d in dirs if d not in SKIP]
        for nm in names:
            rel = nm if rr == "." else rr + "/" + nm
            if not keep(rel):
                continue
            to = os.path.join(dst, *rel.split("/"))
            os.makedirs(os.path.dirname(to), exist_ok=True)
            try:
                os.link(os.path.join(root, nm), to)
            except OSError:
                shutil.copy2(os.path.join(root, nm), to)
            n += 1
    return n


def sha(path, _c={}):
    k = (path, os.path.getsize(path), os.path.getmtime(path))
    if k not in _c:
        h = hashlib.sha1()
        with open(path, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""):
                h.update(b)
        _c[k] = h.hexdigest()
    return _c[k]


def norm(node, project):
    """A sidecar value with each file named by its bytes (a path into the project by its rel)."""
    if isinstance(node, dict):
        return {k: norm(v, project) for k, v in node.items()}
    if isinstance(node, list):
        return [norm(v, project) for v in node]
    if isinstance(node, str) and len(node) > 3 and rx._ABS_RE.match(node) and os.path.isfile(node):
        return "file:" + sha(node)
    return node


def files_of(project):
    out = {}
    for rel, path in PB._project_files(project):
        if rel in (staged_changes.SIDE_CAR, ".pad-lineage.json") or rel.split("/")[0] in rx._PROJECT_INTERNAL:
            continue
        out[rel] = path
    return out


def main():
    real, work = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    src = os.path.join(work, "src")
    t = time.time()
    print("mirror", link_tree(real, src), "files in %.0fs" % (time.time() - t))
    baseline = read_baseline_any(src)
    changed = set(rx.changed_files(src))
    print("baseline", len(baseline), "changed in place", len(changed))
    from tests.webui_harness import web_app

    def until(w, pred, timeout=3600):
        end = time.time() + timeout
        while time.time() < end:
            w.drain()
            if pred():
                return True
            time.sleep(0.2)
        return False

    import pathlib
    with web_app(pathlib.Path(os.path.join(work, "app")), mfr="stern") as w:
        dest = os.path.join(work, "backup")
        st = w.call("shellx.export_open", src)
        print("head:", st["head"])
        w.call("shellx.export_set_repoint", False)
        w.call("shellx.export_set_dest", dest)
        w.answers.append("ok")
        t = time.time()
        assert w.call("shellx.export_run")
        assert until(w, lambda: w.state("shellx")["job"] is None and os.path.isfile(os.path.join(dest, rx.RECORD_NAME)))
        print("export %.0fs:" % (time.time() - t), [a.get("message", "")[:400] for a in w.asked][-1:])
        w.call("shellx.export_close")
        rec = json.load(open(os.path.join(dest, rx.RECORD_NAME), encoding="utf-8"))
        print("record keys:", sorted(rec), "records:", sorted(rec["records"]))
        # again into the same folder: nothing should be copied
        before = {os.path.join(r, n): os.path.getmtime(os.path.join(r, n)) for r, _d, ns in os.walk(dest) for n in ns}
        st = w.call("shellx.export_open", src)
        w.call("shellx.export_set_repoint", False)
        w.call("shellx.export_set_dest", dest)
        print("again status:", st and w.state("shellx")["export"]["status"])
        w.answers.append("ok")
        assert w.call("shellx.export_run")
        time.sleep(1)
        assert until(w, lambda: w.state("shellx")["job"] is None)
        w.call("shellx.export_close")
        after = {os.path.join(r, n): os.path.getmtime(os.path.join(r, n)) for r, _d, ns in os.walk(dest) for n in ns}
        touched = sorted(os.path.relpath(p, dest) for p in after if before.get(p) != after[p])
        print("re-export rewrote:", touched)

        # the fresh extract: a new project with only the extract's files, stock bytes
        r = w.call("shellx.project_new_create", work, "fresh", "stern", "")
        assert r["ok"], r
        fresh = os.path.join(work, "fresh")
        for nm in (".checksums.md5", ".extract_source.json", ".pinproj"):    # what an Extract records
            if os.path.isfile(os.path.join(src, nm)):
                shutil.copy2(os.path.join(src, nm), os.path.join(fresh, nm))
        low = {k.lower() for k in baseline}
        n = link_tree(src, fresh, keep=lambda rel: rel.lower() in low and rel not in changed)
        for rel in changed:
            to = os.path.join(fresh, *rel.split("/"))
            os.makedirs(os.path.dirname(to), exist_ok=True)
            orig = os.path.join(real, ".orig", *rel.split("/"))
            if os.path.isfile(orig):
                shutil.copy2(orig, to)
            else:
                with open(to, "wb") as f:
                    f.write(b"STOCK " + rel.encode())
        print("fresh extract", n + len(changed), "files")
        w.answers.extend(["yes", "ok"])
        assert w.call("shellx.import_replacements", os.path.join(dest, rx.RECORD_NAME))
        until(w, lambda: w.state("shellx")["job"] is None, 60)
        print("import:", [a.get("message", "")[:900] for a in w.asked][-1:])

    # compare
    a, b = staged_changes.load(src), staged_changes.load(fresh)
    left_out = [k for k in a if not rx.carried_key(k) and k not in rx._defaults_keys()]
    diff = [k for k in a if k not in left_out and norm(a.get(k), src) != norm(b.get(k), fresh)]
    extra = [k for k in b if k not in a]
    print("settings: %d sections, same: %d, left out on purpose: %s, different: %s, only in rebuilt: %s"
          % (len(a), len(a) - len(left_out) - len(diff), left_out, diff, extra))
    fa, fb = files_of(src), files_of(fresh)
    missing = [r for r in fa if r not in fb]
    differ = [r for r in fa if r in fb and (os.path.getsize(fa[r]) != os.path.getsize(fb[r]) or sha(fa[r]) != sha(fb[r]))]
    # the export takes hidden personal data out of pictures and clips (Simon, 2026-12-04): the same once cleaned
    from pinball_decryptor.core import hidden_data
    clean_only = []
    tmp = os.path.join(work, "clean")
    for i, r in enumerate(differ):
        os.makedirs(tmp, exist_ok=True)
        c = os.path.join(tmp, "%d%s" % (i, os.path.splitext(r)[1]))
        shutil.copyfile(fa[r], c)
        hidden_data.clean_in_place(c)
        if sha(c) == sha(fb[r]):
            clean_only.append(r)
        os.remove(c)
    differ = [r for r in differ if r not in clean_only]
    print("files the same but for hidden data the export took out:", len(clean_only))
    added = [r for r in fb if r not in fa]
    print("files: %d in source, %d same, missing %d %s, different %d %s, only in rebuilt %d %s"
          % (len(fa), len(fa) - len(missing) - len(differ), len(missing), missing[:8], len(differ), differ[:8],
             len(added), added[:8]))


if __name__ == "__main__":
    main()
