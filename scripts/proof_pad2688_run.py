"""Run proof_pad2688.sh for the named games at the same time (Windows side); BOF_KEYS goes over in the environment only.

    proof_pad2688_run.py <folder with the staged titles> <out folder> <title...>"""
import os, subprocess, sys
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
wsl = lambda p: "/mnt/" + p[0].lower() + os.path.abspath(p)[2:].replace("\\", "/")  # noqa: E731
stage, out, ps = sys.argv[1], sys.argv[2], []
for k in sys.argv[3:]:
    env, distro, sh = dict(os.environ, MSYS_NO_PATHCONV="1"), "PAD-Runtime", "proof_pad2688.sh"
    args = [k, wsl(os.path.join(stage, k)), wsl(os.path.join(out, k))]
    if k == "gnr":
        distro, sh, args = "Ubuntu", "proof_pad2688_jjp.sh", args[1:]
    if k == "dune":
        from pinball_decryptor.webui.emulate_bof_core import title_keys
        env.update(BOF_KEYS=title_keys(), WSLENV="BOF_KEYS")
    ps.append((k, subprocess.Popen(["wsl", "-d", distro, "-u", "root", "env", "HOME=/home/david", "bash", wsl(os.path.join(REPO, "scripts", sh))]
                                   + args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)))
for k, p in ps:
    rc = p.wait()
    try:
        with open(os.path.join(out, k, "check.txt")) as f:
            last = f.read().strip().split("\n")[-1]
    except OSError:
        last = "no check"
    print(k, "rc", rc, last, flush=True)
print("ALL DONE", flush=True)
