"""PAD-1711: generate pictures with Z-Image-Turbo (Apache 2.0, no account needed) on this PC.

    <a Python with torch (CUDA) and diffusers> scripts/pad1711_imagegen.py scripts/pad1711_art_prompts.json <out dir>

The prompts file is [{"name", "prompt", "w", "h", "seeds": [..]}]: the Godzilla showcase's chosen pictures, each with
the seed that was picked. Writes <out>/<name>_<seed>.png (a job already made is skipped); renamed to <name>.png they
are the folder scripts/gz_vm_art2.py reads (PAD1711_ART). The model is downloaded on first use (about 31 GB) into
HF_HOME. Nothing here runs inside PAD.
"""
import json
import os
import sys

import torch
from diffusers import DiffusionPipeline



def main():
    jobs = json.load(open(sys.argv[1], encoding="utf-8"))
    out = sys.argv[2]
    os.makedirs(out, exist_ok=True)
    pipe = DiffusionPipeline.from_pretrained("Tongyi-MAI/Z-Image-Turbo", torch_dtype=torch.bfloat16)
    pipe.to("cuda")
    for j in jobs:
        for seed in j.get("seeds", [1]):
            path = os.path.join(out, "%s_%d.png" % (j["name"], seed))
            if os.path.isfile(path):
                continue
            img = pipe(j["prompt"], width=j.get("w", 1024), height=j.get("h", 1024), num_inference_steps=j.get("steps", 9),
                       guidance_scale=0.0,
                       generator=torch.Generator("cpu").manual_seed(seed)).images[0]
            img.save(path)
            print("made", path, flush=True)


if __name__ == "__main__":
    main()
