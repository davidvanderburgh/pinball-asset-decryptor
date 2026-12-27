"""Give every library two Python packages both ship a file name of its own, before PyInstaller packs the Mac app (PAD-2589).

Mac wheels carry their libraries in <package>/.dylibs.  PyInstaller rewrites every reference to one into
@rpath/<file name>, looked up in one folder of the app, so of two libraries with one name the app has only the first it
met.  Pillow and PyAV each ship a libharfbuzz.0.dylib; PyAV's is the older one, Pillow's font module could not load with
it, and nothing that draws text worked on a Mac.

    python3 mac_unclash_libs.py [site-packages]

The first package (by name) keeps the file name.  In the others the library becomes <package>_<name>, and every
binary of that package that loads it is pointed at the new name.  Running it again finds nothing to do.
"""
import os
import subprocess
import sys
import sysconfig
from collections import defaultdict
from pathlib import Path


def clashes(site):
    """{lower-case file name: [library, ...]} of every name more than one package ships."""
    found = defaultdict(list)
    for lib in sorted(Path(site).glob("*/.dylibs/*.dylib"), key=str):
        found[lib.name.lower()].append(lib)             # a Mac disk takes A.dylib and a.dylib for one file
    return {name: libs for name, libs in found.items() if len(libs) > 1}


def references(binary):
    """The library paths *binary* loads, as they are written in it."""
    out = subprocess.run(["otool", "-L", str(binary)], check=True, capture_output=True, text=True).stdout
    refs = [line.strip().split(" (compatibility")[0] for line in out.splitlines() if " (compatibility" in line]
    return list(dict.fromkeys(refs))


def is_reference_to(ref, binary, lib):
    """Does *ref*, written in *binary*, load *lib*?"""
    if ref.startswith("@loader_path/"):
        path = os.path.normpath(os.path.join(os.path.dirname(binary), ref[len("@loader_path/"):]))
        return path == os.path.normpath(lib)
    return ref.startswith("@rpath/") and os.path.basename(ref) == lib.name


def rename(lib, site):
    """Rename *lib* to a name of its package's own; returns the new path."""
    package = lib.parent.parent
    new = lib.with_name("%s_%s" % (package.name, lib.name))
    if new.exists():
        raise SystemExit("ERROR: %s is already there" % new)
    users = 0
    binaries = [p for p in sorted(package.rglob("*")) if p.suffix in (".so", ".dylib")]
    # a module beside its package's folder loads from it too (_pywhispercpp and pywhispercpp/.dylibs)
    for binary in binaries + sorted(Path(site).glob("*.so")):
        args = []
        if binary == lib:
            args += ["-id", "@loader_path/" + new.name]
        for ref in references(binary):
            if binary != lib and is_reference_to(ref, binary, lib):
                args += ["-change", ref, ref[:-len(lib.name)] + new.name]
                users += 1
        if args:
            subprocess.run(["install_name_tool"] + args + [str(binary)], check=True)
            # an edited binary's old signature is void, and Apple Silicon ends a process that loads one
            subprocess.run(["codesign", "--force", "--sign", "-", str(binary)], check=True)
    lib.rename(new)
    print("%s: %s -> %s, %d reference(s) changed" % (package.name, lib.name, new.name, users))
    return new


def main(argv):
    sites = argv or sorted({sysconfig.get_path("purelib"), sysconfig.get_path("platlib")})
    for site in sites:
        for libs in clashes(site).values():
            for lib in libs[1:]:
                rename(lib, site)
        left = clashes(site)
        if left:
            raise SystemExit("ERROR: still shipped by two packages: %s" % ", ".join(sorted(left)))
    print("No library file name is shared by two packages.")


if __name__ == "__main__":
    main(sys.argv[1:])
