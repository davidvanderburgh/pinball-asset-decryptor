"""Binaries the app SHIPS, pinned by hash, instead of building on a user's machine.

WHY THIS EXISTS.  Every emulator rig used to compile itself on first Start, out
of whatever compiler, glibc, python and build tools the user's distro shipped
that year.  That is a build we have never run, on a machine we cannot see, and
it broke in the field twice in eight days for reasons that had nothing to do
with the app: a glibc 2.41 header collision in qemu 8.2.2 (Joe, 2026-08-31,
v0.175.2) and a Python 3.14 distro that packages ``ensurepip`` separately, so
qemu's configure could not build the venv it installs its own meson into
(eyeamred2u, 2026-09-08).  Both users saw the rig fail at a step that is not
theirs to fix.

So the rule is now: WE build it, ONCE, in CI, and ship the result.  A payload is
identified by its SHA-256, which is written down here - not fetched, not
"latest", not resolved through an API.  A machine either has the exact bytes we
tested or it has nothing, and "nothing" is a download away rather than a
toolchain away.

WHAT MAKES THIS POSSIBLE.  The two Spike 1 binaries have no runtime dependency
on the distro at all: ``qemu-arm`` is built ``--static`` (a static-pie ELF), and
``s1hwshim`` links libfuse3 statically (CUSE talks to /dev/fuse directly - it
never needs the fusermount3 helper).  So one build runs everywhere, which is the
whole reason this can be a download rather than a per-distro package.

WHERE THEY LAND.  Exactly where each rig already looks for a binary it built
itself - ``~/qemubuild/qemu-arm``, ``~/s1emu/s1hwshim``.  Nothing downstream has
to learn a new path, and a developer who wants the from-source build still gets
it: ``build_qemu.sh`` is unchanged and ``S1_QEMU`` still points wherever it is
told.  The stamp beside each payload records WHICH source it was built from, so
a rig can tell "this is the binary for the sources I have" from "this is older
than the .c file next to it" without guessing from timestamps.

NETWORK SHAPE, and every part of it is a decision:

* The asset URL is built from the release TAG, never from ``api.github.com``.
  The API is rate limited to 60 requests an hour per IP unauthenticated, which
  a shared corporate address exhausts without the user doing anything (this app
  has already met that 403 once), and a direct asset URL cannot 403.
* Downloads land in a ``.part`` file and are renamed only after the hash
  matches, so an antivirus that eats a file mid-write, a proxy that returns an
  HTML error page, and a half-finished download all fail the same loud way
  instead of installing something that is not what we built.
* Nothing is packed or compressed with anything exotic.  UPX and friends are
  what actually trip antivirus heuristics; a plain ELF from a GitHub release
  does not.
* HTTPS goes through :mod:`core.net`, which prefers certifi, and falls back to
  the OS trust store when that rejects - the shape of a corporate TLS-
  intercepting proxy, whose CA is in the Windows store and not in certifi.
* And when the network is simply not allowed: :func:`install_from_file` takes a
  payload downloaded on some other machine and checks the same hash before
  installing it.  That is the air-gapped path, and it is a file picker, not a
  terminal.
"""

import contextlib
import errno
import hashlib
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from . import net
from .config import GITHUB_REPO

#: Where a downloaded payload is kept on the HOST, so a repair, a second WSL
#: distro or a reinstall does not download it again.
_CACHE_NAMESPACE = "pinball_decryptor"

#: Read in 1 MiB blocks: big enough that hashing a 20 MB binary is one tick of
#: the progress bar, small enough to stay off the large-object heap.
_CHUNK = 1024 * 1024

DOWNLOAD_TIMEOUT = 60


@dataclass(frozen=True)
class Payload:
    """One binary we build, pin and ship.

    Attributes:
        key: stable id used by the UI and the tests (``"spike1-qemu"``).
        filename: the release asset's name, and the name it is cached under.
        release_tag: the git tag whose release carries it.  Payload releases
            are cut SEPARATELY from app releases and never re-uploaded, so a
            tag plus a filename is an immutable address.
        sha256: what we built.  The only definition of "correct" here.
        size: expected byte count - checked first, because it costs nothing
            and it is what tells a truncated download from a wrong one.
        version: human wording for the UI ("qemu 8.2.2 + PAD patches").
        what: one line saying what it is for, shown beside the version.
        dest: absolute path INSIDE the Linux side (WSL, or the machine itself
            on a Linux desktop) - the path the rig already looks in.
        mode: unix permission bits for the installed file.
        source_of: repo-relative sources this was built from, if any.
        source_sha256: the hash of that source AT BUILD TIME, written into a
            stamp beside the installed file.

    THE STAMP IS THERE TO KILL A TIMESTAMP RULE.  ``start.sh`` decided whether
    to recompile the device model by asking whether ``s1hwshim.c`` was NEWER
    than the binary - which is true of every machine that has just installed an
    app update, because unpacking rewrites the .c with today's date.  That
    turned "the user updated the app" into "the user now needs gcc and
    libfuse3-dev", which is the exact failure this module exists to end.  The
    stamp says which SOURCE the shipped binary was built from, so the question
    becomes "is this binary for these sources", which a reinstall does not
    change and an actual edit does.
    """
    key: str
    filename: str
    release_tag: str
    sha256: str
    size: int
    version: str
    what: str
    dest: str
    mode: int = 0o755
    source_of: Tuple[str, ...] = field(default_factory=tuple)
    source_sha256: str = ""
    #: A full download URL, for a payload someone ELSE publishes (PAD-1606:
    #: mjrgh's DCSExplorer release).  Empty = this repo's release_tag asset.
    url: str = ""
    #: Too big to start over (PAD-2463): a stopped or broken download keeps
    #: its .part and the next one carries on from there.
    resume: bool = False


#: THE PINNED SET.  A new entry is added by the payload workflow
#: (.github/workflows/payloads.yml), which prints exactly these fields after it
#: builds and uploads.  Never edit a hash by hand to make something pass: the
#: hash IS the verification.
#:
#: The two Spike 1 binaries come first because they are the ones a user's first
#: Start used to compile - twenty minutes of qemu build on a good machine, and
#: an apt install of seven packages before it.
PAYLOADS: Dict[str, Payload] = {}


def register(payload: Payload) -> Payload:
    PAYLOADS[payload.key] = payload
    return payload


# Built and published by .github/workflows/payloads.yml on 2026-09-08 (run
# 34262051787, tag payloads-1), which printed every field below.  A payload
# whose sha256 is empty is treated as NOT YET PUBLISHED - the app then falls
# back to the from-source build rather than trying to download a file that does
# not exist - which is what these two were between the mechanism landing and
# the release being cut.  See tests/test_payloads.py.
register(Payload(
    key="spike1-qemu",
    filename="qemu-arm",
    release_tag="payloads-1",
    sha256="af669cbaf5536e431315685a8c37bdd511b9496536aed553552cd450afc572bf",
    size=4981904,
    version="qemu 8.2.2, patched (static)",
    what="the ARM emulator the Spike 1 game runs under",
    dest="~/qemubuild/qemu-arm",
    source_of=("tools/spike1_emu/patch_qemu.py",),
    source_sha256="968c137774290af7481db53cb75de1e0dfe89a066f9b70e41ed200fb5589c779",
))

register(Payload(
    key="spike1-hwshim",
    filename="s1hwshim",
    release_tag="payloads-1",
    sha256="27dbf3864d4ec2d7afe107c8fa834788be5fc7439b432277eebdee3529c0c4ba",
    size=1276008,
    version="s1hwshim (static libfuse3)",
    what="the CUSE device model the game's board set talks to",
    dest="~/s1emu/s1hwshim",
    source_of=("tools/spike1_emu/s1hwshim.c",),
    source_sha256="3fd77ece34cfde552330b838650a00678e2b0ed9202d12af734b50dd4a8eea28",
))


# ---------------------------------------------------------------------------
# PAD-1606: Windows tools fetched on first use instead of shipped.
#
# Antivirus programs flag mjrgh's DCSExplorer.exe / DCSEncoder.exe by mistake
# (Norton: "Trojan.Gen.MBT", PAD-1391), and with them inside the installer and
# every update, a user who never touches a DCS-era Williams game still had to
# switch his scanner off to update PAD.  So PAD no longer carries them: the
# first DCS sound job downloads the exact upstream v1.1 release file, checked
# against the hash below, into the payload cache.  These live in a list of
# their own because PAYLOADS is what the emulator tabs install INTO WSL;
# nothing here is ever installed anywhere, it runs from the cache.
HOST_PAYLOADS: Dict[str, Payload] = {}


def register_host(payload: Payload) -> Payload:
    HOST_PAYLOADS[payload.key] = payload
    return payload


_DCS_RELEASE = "https://github.com/mjrgh/DCSExplorer/releases/download/v1.1/"

register_host(Payload(
    key="DCSExplorer",
    filename="DCSExplorer.exe",
    release_tag="mjrgh/DCSExplorer v1.1",
    sha256="2a62a42fb180ce73912852f52c7de173c8644650e3858132ad0ab3f00cfc22ee",
    size=500224,
    version="DCSExplorer v1.1 (mjrgh, BSD-3-Clause)",
    what="decodes the sound ROMs of DCS-era Williams/Bally games",
    dest="",
    url=_DCS_RELEASE + "DCSExplorer.exe",
))

register_host(Payload(
    key="DCSEncoder",
    filename="DCSEncoder.exe",
    release_tag="mjrgh/DCSExplorer v1.1",
    sha256="79028d8708550fe7f8c3d33a0529b6bf2b728eb3656f33f2c61cbb3f09651af1",
    size=3399168,
    version="DCSEncoder v1.1 (mjrgh, BSD-3-Clause)",
    what="writes edited sounds back into Cactus Canyon's DCS sound ROMs",
    dest="",
    url=_DCS_RELEASE + "DCSEncoder.exe",
))

# PAD-2284 Voice studio: the voice that speaks a typed line.  Kokoro-82M v1.0 (Apache-2.0) in its half-precision
# ONNX form, nine of its stock voices, and the word lists out of the misaki wheel (Apache-2.0; it is read as a zip,
# never imported).  Fetched when somebody first asks for a voice: most people never need the 170 MB.
_KOKORO = ("https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX/resolve/"
           "1939ad2a8e416c0acfeecc08a694d14ef25f2231/")

register_host(Payload(
    key="KokoroModel",
    filename="kokoro-v1.0-fp16.onnx",
    release_tag="onnx-community/Kokoro-82M-v1.0-ONNX",
    sha256="ba4527a874b42b21e35f468c10d326fdff3c7fc8cac1f85e9eb6c0dfc35c334a",
    size=163234740,
    version="Kokoro-82M v1.0 (hexgrad, Apache-2.0)",
    what="speaks a line typed in the Voice studio",
    dest="",
    url=_KOKORO + "onnx/model_fp16.onnx",
))

register_host(Payload(
    key="VoicePrints",
    filename="3dspeaker_speech_eres2net_sv_en_voxceleb_16k.onnx",
    release_tag="k2-fsa/sherpa-onnx speaker-recongition-models",
    sha256="c4947caf150b8502fdd75bbe4089b971ab1ec42e90ee3ba547faca2cde44d9ee",
    size=26485264,
    version="ERes2Net English, VoxCeleb (3D-Speaker, Apache-2.0)",
    what="tells the voices of a game's callouts apart on the Audio tab",
    dest="",
    # "recongition" is how the release spells it
    url="https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
        "3dspeaker_speech_eres2net_sv_en_voxceleb_16k.onnx",
))

register_host(Payload(
    key="SoundTags",
    filename="ced-mini-audio-tagging-int8.onnx",
    release_tag="k2-fsa/sherpa-onnx-ced-mini-audio-tagging-2024-04-19",
    sha256="ff29f39f9fbe637f72535160e9d006d61d872fdab0fce838672265b9b38cf946",
    size=10451715,
    version="CED-mini (Xiaomi, Apache-2.0)",
    what="finds the music in a movie for Draft from a movie",
    dest="",
    url="https://huggingface.co/k2-fsa/sherpa-onnx-ced-mini-audio-tagging-2024-04-19/resolve/"
        "4da6df50dc47b25f91074b5ef7df4c1cc0dd7d4d/model.int8.onnx",
))

#: the stock voices the Voice studio offers -> the pinned hash of each voice file
KOKORO_VOICES = {
    "af_heart": "d583ccff3cdca2f7fae535cb998ac07e9fcb90f09737b9a41fa2734ec44a8f0b",
    "af_bella": "f69d836209b78eb8c66e75e3cda491e26ea838a3674257e9d4e5703cbaf55c8b",
    "af_nicole": "cd2191ab31b914ed7b318416b0e4440fdf392ddad9106a060819aa600a64f59a",
    "am_fenrir": "c27989f741f7ee34d273a39d8a595cc0837d35f5ced9a29b7cc162614616df43",
    "am_michael": "1d1f21dd8da39c30705cd4c75d039d265e9bc4a2a93ed09bc9e1b1225eb95ba1",
    "am_puck": "fcf73c989033e9233e0b98713eca600c8c74dcc1614b37009d5450ff4a2274a0",
    "bf_emma": "669fe0647f9dd04fcab92f1439a40eeb4c8b4ab1f82e4996fe3d918ce4a63b73",
    "bf_isabella": "3754352c4aaa46d17f27654ab7518d65b62ad6163a0f55a5f4330c2da2c4e94f",
    "bm_george": "c4b235a4c1f2cd3b939fed08b899ce9385638b763f7b73a59616c4fc9bd6c9bc",
}

for _voice, _sha in KOKORO_VOICES.items():
    register_host(Payload(
        key="KokoroVoice-" + _voice,
        filename="kokoro-%s.bin" % _voice,
        release_tag="onnx-community/Kokoro-82M-v1.0-ONNX",
        sha256=_sha,
        size=522240,
        version="Kokoro-82M v1.0 (hexgrad, Apache-2.0)",
        what="a stock voice of the Voice studio",
        dest="",
        url=_KOKORO + "voices/%s.bin" % _voice,
    ))

register_host(Payload(
    key="VoiceWords",
    filename="misaki-0.9.4-py3-none-any.whl",
    release_tag="misaki 0.9.4",
    sha256="90e2eeb169786c014c429e5058d2ea6bcd02d651f2a24450ba6c9ffc0f8da15a",
    size=3617774,
    version="misaki 0.9.4 (hexgrad, Apache-2.0)",
    what="how English words are said, for the Voice studio",
    dest="",
    url="https://files.pythonhosted.org/packages/82/ec/0ee4110ddb54278b8f21c40a140370ae8f687036c4edf578316602697c56/"
        "misaki-0.9.4-py3-none-any.whl",
))

# Only the Windows app, and only when its Python has no onnxruntime of its own (the Mac and Linux builds carry it, and
# so does a PC with Auto-name call-outs installed).  For Python 3.12, which is the one the app ships.
register_host(Payload(
    key="VoiceRuntime",
    filename="onnxruntime-1.23.2-cp312-cp312-win_amd64.whl",
    release_tag="onnxruntime 1.23.2",
    sha256="25de5214923ce941a3523739d34a520aac30f21e631de53bba9174dc9c004435",
    size=13470528,
    version="ONNX Runtime 1.23.2 (Microsoft, MIT)",
    what="runs the Voice studio's voice",
    dest="",
    url="https://files.pythonhosted.org/packages/c0/b4/569d298f9fc4d286c11c45e85d9ffa9e877af12ace98af8cab52396e8f46/"
        "onnxruntime-1.23.2-cp312-cp312-win_amd64.whl",
))

# PAD-2336: "Translate" on the Text and Audio tabs.  One translation model a language (Opus-MT, Helsinki-NLP, as the
# ONNX files Xenova made of it), and one voice that speaks all the languages.
_OPUS = "https://huggingface.co/Xenova/opus-mt-en-%s/resolve/%s/"
_OPUS_FILES = {
    "de": ("1ca130c44c4c5441ef16d48aae521a424ab644f7", (
        ("onnx/decoder_model_quantized.onnx", 56281702,
         "75ef79aa9bde9e3dce9ca584c29507be5f464973f6c600c89ff419bc8de29ebc"),
        ("onnx/encoder_model_quantized.onnx", 49366942,
         "15834b45fabd2dfb8c6c029b3ca3e7289aeefd90ece798ce42bcf548d1bd3b8d"),
        ("tokenizer.json", 5498450,
         "8e0fcf45621ea87fa680c7f9969c37a7f819c1f4c7658a2e6e0879b866a14b17"),
    )),
    "fr": ("28726206f80896b90035bd99cccd5cc1e151f916", (
        ("onnx/decoder_model_quantized.onnx", 57010810,
         "bdacc5f38e4d2b805a2fc9f38cf43844cdea56666e735137dbacf2a54a785257"),
        ("onnx/encoder_model_quantized.onnx", 50090398,
         "0a81bdba62f53223740a8c6c6f58e716eba8ea1f92dfa569caf27ed5e3b6a0f7"),
        ("tokenizer.json", 5637839,
         "8391785c1a2139e7af4678571ccd8dc654ecbb72e4be186940f65d7c604f0246"),
    )),
    "es": ("4b002a4c7edd54a7ced58877258b87f7efd3f892", (
        ("onnx/decoder_model_quantized.onnx", 59842102,
         "2b45074cc819f1d901e40510d7bc0781d99327d16c7eca04518c4ee0c3d6ba10"),
        ("onnx/encoder_model_quantized.onnx", 52899742,
         "03434edd1147e6c49e22066e9dc5888235e99cc35a6711d1c4ea5b06455d5da9"),
        ("tokenizer.json", 6262682,
         "285eb29e7155ee48851a77960797813f86a125f70d2c1a124f613f1fbd2b19c3"),
    )),
    "it": ("075406e3c8c2c30634d4a1bd8f00c21d9e162011", (
        ("onnx/decoder_model_quantized.onnx", 67599646,
         "d5c77fd7f60eebdf81d3f6f6fecd8e6804529cbcbecc2bb742fd60f225e2cf3e"),
        ("onnx/encoder_model_quantized.onnx", 60597150,
         "b51c5110c7ba356ef01ee400d427afe162e657de1d7a2e9a40deedd811b49e6f"),
        ("tokenizer.json", 7904597,
         "fb93411d5198eb85753bbd68e9ac24ccb42071003214851b2f37c81f2ea50416"),
    )),
}
for _lang, (_rev, _files) in _OPUS_FILES.items():
    for _path, _size, _sha in _files:
        _name = _path.rsplit("/", 1)[-1]
        register_host(Payload(
            key="Translate-%s-%s" % (_lang, _name.split("_")[0].split(".")[0]),
            filename="opus-mt-en-%s-%s" % (_lang, _name),
            release_tag="Xenova/opus-mt-en-%s" % _lang,
            sha256=_sha,
            size=_size,
            version="Opus-MT en-%s (Helsinki-NLP, CC-BY 4.0)" % _lang,
            what="translates a game's words",
            dest="",
            url=_OPUS % (_lang, _rev) + _path,
        ))

_WORLD = "https://huggingface.co/Supertone/supertonic-3/resolve/3cadd1ee6394adea1bd021217a0e650ede09a323/"
_WORLD_FILES = (
    ("onnx/duration_predictor.onnx", 3700147,
     "c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db"),
    ("onnx/text_encoder.onnx", 36416150,
     "c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff"),
    ("onnx/tts.json", 8253,
     "42078d3aef1cd43ab43021f3c54f47d2d75ceb4e75f627f118890128b06a0d09"),
    ("onnx/unicode_indexer.json", 277676,
     "9bf7346e43883a81f8645c81224f786d43c5b57f3641f6e7671a7d6c493cb24f"),
    ("onnx/vector_estimator.onnx", 256534781,
     "883ac868ea0275ef0e991524dc64f16b3c0376efd7c320af6b53f5b780d7c61c"),
    ("onnx/vocoder.onnx", 101424195,
     "085de76dd8e8d5836d6ca66826601f615939218f90e519f70ee8a36ed2a4c4ba"),
    ("voice_styles/F1.json", 292046,
     "bbdec6ee00231c2c742ad05483df5334cab3b52fda3ba38e6a07059c4563dbc2"),
    ("voice_styles/F2.json", 292423,
     "7c722c6a72707b1a77f035d67f0d1351ba187738e06f7683e8c72b1df3477fc6"),
    ("voice_styles/F3.json", 290794,
     "12f6ef2573baa2defa1128069cb59f203e3ab67c92af77b42df8a0e3a2f7c6ab"),
    ("voice_styles/F4.json", 291808,
     "c2fa764c1225a76dfc3e2c73e8aa4f70d9ee48793860eb34c295fff01c2e032b"),
    ("voice_styles/F5.json", 291479,
     "45966e73316415626cf41a7d1c6f3b4c70dbc1ba2bee5c1978ef0ce33244fc8d"),
    ("voice_styles/M1.json", 291748,
     "e35604687f5d23694b8e91593a93eec0e4eca6c0b02bb8ed69139ab2ea6b0a5b"),
    ("voice_styles/M2.json", 292055,
     "b76cbf62bac707c710cf0ae5aba5e31eea1a6339a9734bfae33ab98499534a50"),
    ("voice_styles/M3.json", 290198,
     "ea1ac35ccb91b0d7ecad533a2fbd0eec10c91513d8951e3b25fbba99954e159b"),
    ("voice_styles/M4.json", 291522,
     "ca8eefad4fcd989c9379032ff3e50738adc547eeb5e221b82593a6d7b3bac303"),
    ("voice_styles/M5.json", 291469,
     "dd22b92740314321f8ae11c5e87f8dd60d060f15dd3a632b5adf77f471f77af2"),
)
for _path, _size, _sha in _WORLD_FILES:
    _name = _path.rsplit("/", 1)[-1]
    register_host(Payload(
        key="WorldVoice-" + _name.rsplit(".", 1)[0],
        filename="supertonic3-" + _name,
        release_tag="Supertone/supertonic-3",
        sha256=_sha,
        size=_size,
        version="Supertonic 3 (Supertone, OpenRAIL-M)",
        what="speaks a game's callouts in another language",
        dest="",
        url=_WORLD + _path,
    ))


class DownloadCancelled(Exception):
    """A download was stopped, by its *cancel* saying so or its *progress* callback raising this: it comes out as it is,
    and leaves no part file."""


# PAD-2286: "Split vocals and music" (core.stem_split) runs a voice model on
# this PC.  Both halves are upstream files fetched on first use: the model
# (Meta's Demucs v4, the vocals specialist, as ONNX with half-size weights)
# and Microsoft's onnxruntime, of which only the native library is used, from
# whichever archive the platform's official release ships it in.
register_host(Payload(
    key="stem-model",
    filename="htdemucs_ft_vocals_fp16weights.onnx",
    release_tag="StemSplitio/htdemucs-ft-vocals-onnx 2ef0d757",
    sha256="0cbe651f535415c9d26a7bb614f7d322dd5a080fa0298f2e50f478030a994dce",
    size=165612636,
    version="Demucs v4 htdemucs_ft vocals (Meta, MIT)",
    what="tells the vocals and the music of a song apart",
    dest="",
    url="https://huggingface.co/StemSplitio/htdemucs-ft-vocals-onnx/resolve/"
        "2ef0d757d3e226d0da85fb8c71514f464fcabdd0/"
        "htdemucs_ft_vocals_fp16weights.onnx",
))

# The model behind "Search by content" (PAD-2285): SigLIP turns a picture and
# a few words into numbers that can be compared.  It runs in the same
# onnxruntime as the song splitter.
_SIGLIP = ("https://huggingface.co/Xenova/siglip-base-patch16-224/resolve/"
           "4649052661e53c7000355844105f8a1792088239/")
for _key, _file, _path, _sha, _size, _what in (
        ("picture-model", "siglip_vision_quantized.onnx",
         "onnx/vision_model_quantized.onnx",
         "ef14a954f3d57e1806666432bd9785004c1dc27100aa260eee0cb0f10a5de058",
         99499129, "tells what a picture shows"),
        ("picture-words", "siglip_text_quantized.onnx",
         "onnx/text_model_quantized.onnx",
         "ad0329b1f35acc66d8953ff2559ce358da8eb0a7011794cf951523d63a4dbce2",
         111475220, "reads the words a picture is searched by"),
        ("picture-tokenizer", "siglip_tokenizer.json", "tokenizer.json",
         "4a17c975210be5ab4c36b47d8dae4eefb866dbfb1e676e394aad85dc30a3ae08",
         2398744, "cuts the words a picture is searched by into pieces")):
    register_host(Payload(
        key=_key, filename=_file,
        release_tag="Xenova/siglip-base-patch16-224 46490526",
        sha256=_sha, size=_size,
        version="SigLIP base patch16 224 (Google, Apache-2.0)",
        what=_what, dest="", url=_SIGLIP + _path))

# The same for sounds (PAD-2653): CLAP turns a sound and a few words into
# numbers that can be compared.
_CLAP = ("https://huggingface.co/Xenova/clap-htsat-unfused/resolve/"
         "c28f2883575e590e04d3146ff0713c2448d691ba/")
for _key, _file, _path, _sha, _size, _what in (
        ("sound-model", "clap_audio_quantized.onnx",
         "onnx/audio_model_quantized.onnx",
         "3fcff2c8824e7bcb83a983f2a49edab3b60cbcf4872ac70efee517355173bd1f",
         34301667, "tells what a sound is"),
        ("sound-words", "clap_text_quantized.onnx",
         "onnx/text_model_quantized.onnx",
         "1a3df8b197e249816e08415fd040434c44762b2eea7eb7bf8a48a0f0bf3c14e5",
         126603263, "reads the words a sound is searched by"),
        ("sound-tokenizer", "clap_tokenizer.json", "tokenizer.json",
         "dc239041d98de27ffc3975473a1a23e3db4c937b23c138c38bbc66588bd247e5",
         2108774, "cuts the words a sound is searched by into pieces")):
    register_host(Payload(
        key=_key, filename=_file,
        release_tag="Xenova/clap-htsat-unfused c28f2883",
        sha256=_sha, size=_size,
        version="CLAP HTSAT unfused (LAION, Apache-2.0)",
        what=_what, dest="", url=_CLAP + _path))

# Cut out a subject (core.cutout, PAD-2462).  The full-precision model: the
# half-size fp16 one gives the same mask and takes three times as long on a
# processor.
register_host(Payload(
    key="cutout-model", filename="birefnet_lite.onnx",
    release_tag="onnx-community/BiRefNet_lite-ONNX de15b22b",
    sha256="5600024376f572a557870a5eb0afb1e5961636bef4e1e22132025467d0f03333",
    size=224005088, version="BiRefNet lite (MIT)",
    what="tells the subject of a picture from its background", dest="",
    url="https://huggingface.co/onnx-community/BiRefNet_lite-ONNX/resolve/"
        "de15b22ba131738a16dff04aab8bdf8dc32e3ac1/onnx/model.onnx"))

# When each word of a callout is said (core.word_times, PAD-2565).
register_host(Payload(
    key="word-times-model", filename="wav2vec2_base_960h_q8.onnx",
    release_tag="Xenova/wav2vec2-base-960h a19f851b",
    sha256="cd5040c147381580ed73258143dd8e0c28e800a09e74ee42ee2b3e8cb4d760a3",
    size=95286046, version="wav2vec2 base 960h (Meta, Apache-2.0)",
    what="finds when each word of a callout is said", dest="",
    url="https://huggingface.co/Xenova/wav2vec2-base-960h/resolve/"
        "a19f851b3d42865797e410752b4c570c871e4825/onnx/model_quantized.onnx"))

_ORT_RELEASE = "https://github.com/microsoft/onnxruntime/releases/download/v1.23.2/"

for _plat, _name, _url, _size, _sha in (
        ("win-x64", "onnxruntime-1.23.2-cp312-cp312-win_amd64.whl",
         "https://files.pythonhosted.org/packages/c0/b4/"
         "569d298f9fc4d286c11c45e85d9ffa9e877af12ace98af8cab52396e8f46/",
         13470528,
         "25de5214923ce941a3523739d34a520aac30f21e631de53bba9174dc9c004435"),
        ("linux-x64", "onnxruntime-linux-x64-1.23.2.tgz", _ORT_RELEASE,
         8309231,
         "1fa4dcaef22f6f7d5cd81b28c2800414350c10116f5fdd46a2160082551c5f9b"),
        ("linux-arm64", "onnxruntime-linux-aarch64-1.23.2.tgz", _ORT_RELEASE,
         7254068,
         "7c63c73560ed76b1fac6cff8204ffe34fe180e70d6582b5332ec094810241e5c"),
        ("mac-arm64", "onnxruntime-osx-arm64-1.23.2.tgz", _ORT_RELEASE,
         9999931,
         "b4d513ab2b26f088c66891dbbc1408166708773d7cc4163de7bdca0e9bbb7856"),
        ("mac-x64", "onnxruntime-osx-x86_64-1.23.2.tgz", _ORT_RELEASE,
         11676322,
         "d10359e16347b57d9959f7e80a225a5b4a66ed7d7e007274a15cae86836485a6")):
    register_host(Payload(
        key="onnxruntime-" + _plat,
        filename=_name,
        release_tag="microsoft/onnxruntime v1.23.2",
        sha256=_sha,
        size=_size,
        version="onnxruntime 1.23.2 (Microsoft, MIT)",
        what="runs the models that split a song and search pictures",
        dest="",
        url=_url + _name,
    ))

# The same library built with Microsoft's DirectML, which runs a model on any
# maker's graphics card (PAD-2334, core.stem_card).  Fetched only on a PC with
# a card that can help.
register_host(Payload(
    key="onnxruntime-directml",
    filename="onnxruntime_directml-1.23.0-cp312-cp312-win_amd64.whl",
    release_tag="onnxruntime-directml 1.23.0",
    sha256="e621e3c0a251f83da338652508d9d68bfb8a1ad6123fc50fed4da9a05b4950bf",
    size=25116391,
    version="onnxruntime 1.23.0 with DirectML (Microsoft, MIT)",
    what="splits a song on the graphics card",
    dest="",
    url="https://files.pythonhosted.org/packages/97/ce/"
        "516b4317155033a8f810a567a8556c2e2e40cd8a0521fd47f06168a9577f/"
        "onnxruntime_directml-1.23.0-cp312-cp312-win_amd64.whl",
))

# PAD-2463: "Make a picture" (core.picture_maker) paints a described picture on
# this PC.  All upstream files, fetched on first use: one of the programs, the
# part that reads the description, and a painter with its decoder.  Which
# painter depends on whether a graphics card does the work.  They are big, so
# a download carries on where it stopped.
_HF = "https://huggingface.co/"
_SD = "https://github.com/leejet/stable-diffusion.cpp/releases/download/" \
      "master-1307-0a45f1e/sd-master-0a45f1e-bin-"
for _key, _name, _url, _size, _sha, _version, _what in (
        ("program-win-x64", "program-win-x64.zip", _SD + "win-vulkan-x64.zip",
         32977078,
         "c5243240d92027d2b59e835e8e863d83bfad5494b2ba551707189767ef56b8f8",
         "stable-diffusion.cpp master-1307 (leejet, MIT)",
         "runs the parts that paint a described picture"),
        ("program-linux-x64", "program-linux-x64.zip",
         _SD + "Linux-Ubuntu-24.04-x86_64-vulkan.zip", 48913075,
         "1ad5020b26750e9002e33926f6bcf2f9b94e9c5c3c0e83c04da697ddec0c31e8",
         "stable-diffusion.cpp master-1307 (leejet, MIT)",
         "runs the parts that paint a described picture"),
        ("program-mac-arm64", "program-mac-arm64.zip",
         _SD + "Darwin-macOS-26.7.3-arm64.zip", 48843882,
         "01c76ce533a1b1071a6e9c790de6a48f0cbdf254b19f039948e4b94caa6b3b11",
         "stable-diffusion.cpp master-1307 (leejet, MIT)",
         "runs the parts that paint a described picture"),
        ("words", "words.gguf",
         _HF + "unsloth/Qwen3-4B-GGUF/resolve/"
         "22c9fc8a8c7700b76a1789366280a6a5a1ad1120/Qwen3-4B-Q4_K_M.gguf",
         2497281312,
         "f6f851777709861056efcdad3af01da38b31223a3ba26e61a4f8bf3a2195813a",
         "Qwen3-4B Q4_K_M (Qwen, Apache-2.0)",
         "reads the description of a picture to make"),
        ("painter", "painter.gguf",
         _HF + "leejet/Z-Image-Turbo-GGUF/resolve/"
         "c61c0e422dc8b541b7548cf33a4ef8302b0f8085/z_image_turbo-Q4_0.gguf",
         3683370944,
         "2bc57986874c84f7ec6d02d9d7070a53b0029954a0e38a6e1342eb91095572f5",
         "Z-Image-Turbo Q4_0 (Tongyi-MAI, Apache-2.0)",
         "paints a described picture on the graphics card"),
        ("decoder", "decoder.safetensors",
         _HF + "Tongyi-MAI/Z-Image-Turbo/resolve/"
         "f332072aa78be7aecdf3ee76d5c247082da564a6/vae/"
         "diffusion_pytorch_model.safetensors", 167666902,
         "f5b59a26851551b67ae1fe58d32e76486e1e812def4696a4bea97f16604d40a3",
         "Z-Image-Turbo (Tongyi-MAI, Apache-2.0)",
         "turns the graphics card's painting into pixels"),
        ("small-painter", "small-painter.gguf",
         _HF + "leejet/FLUX.2-klein-4B-GGUF/resolve/"
         "3b1f5a9dc3abb32238b053aeb3d823c30afdacbd/flux-2-klein-4b-Q4_0.gguf",
         2460378560,
         "d1023499ef3f2f82ff7c50e6778495195c1b6cc34835741778868428111f9ff4",
         "FLUX.2 klein 4B Q4_0 (Black Forest Labs, Apache-2.0)",
         "paints a described picture on the processor"),
        ("small-decoder", "small-decoder.safetensors",
         _HF + "black-forest-labs/FLUX.2-klein-4B/resolve/"
         "e7b7dc27f91deacad38e78976d1f2b499d76a294/vae/"
         "diffusion_pytorch_model.safetensors", 168120878,
         "ca70d2202afe6415bdbcb8793ba8cd99fd159cfe6192381504d6c4d3036e0f04",
         "FLUX.2 klein 4B (Black Forest Labs, Apache-2.0)",
         "turns the processor's painting into pixels")):
    register_host(Payload(
        key="picture-maker-" + _key,
        filename="picture_maker_" + _name,
        release_tag=_version.split(" (")[0],
        sha256=_sha, size=_size, version=_version, what=_what, dest="",
        resume=True, url=_url))

# PAD-2719: "Make a clip" (core.clip_maker) makes a moving clip from words, on
# the processor, with the program of "Make a picture": what reads the words,
# what paints the frames, and the small decoder.  The full one took ten
# minutes for a second of video.
for _key, _name, _url, _size, _sha, _version, _what in (
        ("words", "words.gguf",
         _HF + "city96/umt5-xxl-encoder-gguf/resolve/"
         "b535255bee98c2b0a59ea7c0ae2dcd0c6657b3b7/"
         "umt5-xxl-encoder-Q4_K_M.gguf", 3655145312,
         "17cf97a5bbbc60a646d6105b832b6f657ce904a8a1ad970e4b59df0c67584a40",
         "UMT5-XXL encoder Q4_K_M (Google, Apache-2.0)",
         "reads the description of a clip"),
        ("painter", "painter.gguf",
         _HF + "Green-Sky/FastWan2.2-TI2V-5B-FullAttn-GGUF/resolve/"
         "3e8fe5537b1200654868aa24ea8d0f4012fb3a1e/"
         "FastWan2.2-TI2V-5B-q6_k.gguf", 4210247200,
         "416a87e30f2328dbefd7666ac90b395ead74f443748ff31c83483ac4ac6121cc",
         "FastWan2.2 TI2V 5B q6_k (Hao AI Lab and Wan-AI, Apache-2.0)",
         "makes the frames of a described clip"),
        ("decoder", "decoder.safetensors",
         "https://github.com/madebyollin/taehv/raw/"
         "fa579a9a726b0a55951998d73e309bfdf0abd342/safetensors/"
         "taew2_2.safetensors", 22848048,
         "b84609b2a133d48434bd9636bfcb44bf05168dc436e2d3cecf26256faa1f5325",
         "TAEHV taew2_2 (Ollin Boer Bohan, MIT)",
         "turns a clip's frames into pixels")):
    register_host(Payload(
        key="clip-maker-" + _key,
        filename="clip_maker_" + _name,
        release_tag=_version.split(" (")[0],
        sha256=_sha, size=_size, version=_version, what=_what, dest="",
        resume=True, url=_url))

# PAD-2710: "Make a sound" (core.sound_maker) makes an effect or a piece of
# music from a description, on the processor.  One of the programs, and a model
# for each of the two kinds, fetched when that kind is first made.
_AC = "https://github.com/0xShug0/audio.cpp/releases/download/v0.9.9/audio-v0.9.9-"
_SA = _HF + "audio-cpp/audio.cpp-gguf/resolve/" \
            "0dc9c9307387635eb7731ae879671026c6994824/Stable-Audio-3-Small-"
_AC_WHAT = "runs the parts that make a described sound"
_SA_VERSION = "Stable Audio 3 Small %s q8 (Stability AI, Stability AI " \
              "Community License)"
for _key, _name, _url, _size, _sha, _version, _what in (
        ("program-win-x64", "program-win-x64.zip",
         _AC + "bin-windows-x64-cpu-portable.zip", 42075187,
         "ff5bd6f59d5ab11b765f0b1253df74da63b4edf153845d68064ddfa2decc410f",
         "audio.cpp 0.9.9 (0xShug0, Apache-2.0)", _AC_WHAT),
        ("program-linux-x64", "program-linux-x64.tar.gz",
         _AC + "bin-ubuntu-x64-cpu-portable.tar.gz", 81688095,
         "a5bd44b4b24f59fd2ad04f9ae9910c53ed6212cfda90ccdf045bad4fc2ad388f",
         "audio.cpp 0.9.9 (0xShug0, Apache-2.0)", _AC_WHAT),
        ("program-linux-arm64", "program-linux-arm64.tar.gz",
         _AC + "b583f2ff-bin-ubuntu-arm64-cpu-portable.tar.gz", 72176189,
         "2cef85296b8cc5152357400adb50a09d502b7c413675816f798ee06f0da084de",
         "audio.cpp 0.9.9 (0xShug0, Apache-2.0)", _AC_WHAT),
        ("program-mac-arm64", "program-mac-arm64.tar.gz",
         _AC + "bin-macos-arm64-metal.tar.gz", 46786811,
         "bf02f66333e74a22cf30423e9780e4a00f6de9c61ca3236073895c3ef4098e25",
         "audio.cpp 0.9.9 (0xShug0, Apache-2.0)", _AC_WHAT),
        ("effect", "effect.gguf",
         _SA + "SFX-GGUF/stable-audio-3-small-sfx-q8_0.gguf", 1683576512,
         "bfe435d2c5841868a7025433929ee250e51e491be369a279f341221539c71841",
         _SA_VERSION % "SFX", "makes a described sound effect"),
        ("music", "music.gguf",
         _SA + "Music-GGUF/stable-audio-3-small-music-q8_0.gguf", 1683576608,
         "a6d9176e11b857409b28cf5a69f4fefd8f3e61907b3b10d867f1f4c0a7eb9418",
         _SA_VERSION % "Music", "makes a described piece of music")):
    register_host(Payload(
        key="sound-maker-" + _key,
        filename="sound_maker_" + _name,
        release_tag=_version.split(" (")[0],
        sha256=_sha, size=_size, version=_version, what=_what, dest="",
        resume=True, url=_url))

# PAD-2607: the model that turns a sentence into a mode's rules (core/mode_writer.py). CTranslate2, which the
# app has for reading speech, runs it on the processor. One folder of four files.
for _name, _size, _sha in (
        ("model.bin", 4027735607,
         "4307805dc2a0f2b7a10e2d514e4627db153924ad2d4a808dc9a3ea593c1d2083"),
        ("tokenizer.json", 11422654,
         "aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4"),
        ("vocabulary.json", 3861154,
         "bc2e9b64c2cacad6982f9fe1a13f947e145889d19119ad0ccd3f72e809cedd10"),
        ("config.json", 147,
         "3361b85af004d8990d67a351aded9c60c3ef30bcd386a809b0c1dd80f93198ef")):
    register_host(Payload(
        key="mode-writer-" + _name.split(".")[0],
        filename="mode_writer_" + _name,
        release_tag="Qwen3-4B-Instruct-2507 int8",
        sha256=_sha, size=_size,
        version="Qwen3-4B-Instruct-2507 int8 (Qwen, Apache-2.0)",
        what="turns a sentence into the rules of a mode", dest="",
        resume=True,
        url=_HF + "jncraton/Qwen3-4B-Instruct-2507-ct2-int8/resolve/"
        "ab26c167dd687295980bbfc9f6b696f455b794c4/" + _name))

_ESRGAN = "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/"

# PAD-2290: the AI sharpening (core/sharpen.py), the makers' own portable build
# with its models inside, one zip per system.
for _key, _name, _size, _sha in (
        ("sharpen-windows", "windows", 45474481,
         "abc02804e17982a3be33675e4d471e91ea374e65b70167abc09e31acb412802d"),
        ("sharpen-macos", "macos", 51817124,
         "e0ad05580abfeb25f8d8fb55aaf7bedf552c375b5b4d9bd3c8d59764d2cc333a"),
        ("sharpen-linux", "ubuntu", 46931474,
         "e5aa6eb131234b87c0c51f82b89390f5e3e642b7b70f2b9bbe95b6a285a40c96")):
    register_host(Payload(
        key=_key,
        filename="realesrgan-ncnn-vulkan-20220424-%s.zip" % _name,
        release_tag="xinntao/Real-ESRGAN v0.2.5.0",
        sha256=_sha,
        size=_size,
        version="Real-ESRGAN v0.2.5.0 (xinntao, BSD-3-Clause and MIT)",
        what="sharpens clips and pictures smaller than the one they replace",
        dest="",
        url=_ESRGAN + "realesrgan-ncnn-vulkan-20220424-%s.zip" % _name,
    ))


def is_published(payload: Payload) -> bool:
    """False while a payload has no pinned hash yet - the app then builds from
    source as it always did.  This is what lets the mechanism ship before the
    first payload release is cut, rather than in the same breath."""
    return bool(payload.sha256) and payload.size > 0


def asset_url(payload: Payload, repo: str = GITHUB_REPO) -> str:
    """The direct release-asset URL.  No API call - see the module docstring."""
    if payload.url:
        return payload.url
    return "https://github.com/%s/releases/download/%s/%s" % (
        repo, payload.release_tag, payload.filename)


def cache_root() -> str:
    """Where downloads are kept on the host."""
    override = os.environ.get("PAD_PAYLOAD_DIR")
    if override:
        return override
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA", os.path.expanduser("~"))
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Caches")
    else:
        base = os.environ.get("XDG_CACHE_HOME",
                              os.path.expanduser("~/.cache"))
    return os.path.join(base, _CACHE_NAMESPACE, "payloads")


def cache_path(payload: Payload) -> str:
    """The cached file for this EXACT payload.

    Named with the hash prefix, so a payload that is re-cut lands beside the
    old one instead of on top of it: a stale file can then never masquerade as
    the new one, and rolling back is deleting a file rather than re-downloading
    the previous build.  :func:`prune_cache` is what stops "beside" meaning
    "forever" (PAD-1595)."""
    stamp = payload.sha256[:12] if payload.sha256 else "unpinned"
    return os.path.join(cache_root(), "%s-%s" % (stamp, payload.filename))


def file_sha256(path: str, progress: Optional[Callable[[int], None]] = None) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(_CHUNK)
            if not block:
                break
            h.update(block)
            if progress:
                progress(len(block))
    return h.hexdigest()


def verify(path: str, payload: Payload) -> Tuple[bool, str]:
    """``(ok, why not)`` for a file on disk.

    Size first: a truncated download, an antivirus that replaced the file with
    a stub, and a proxy's HTML error page are all wrong SIZES, and saying so
    costs no hashing at all.  Then the hash, which is the actual promise."""
    if not os.path.exists(path):
        return False, "not downloaded yet"
    actual_size = os.path.getsize(path)
    if actual_size != payload.size:
        return False, ("wrong size: %d bytes, expected %d (a blocked download "
                       "often lands as an error page)"
                       % (actual_size, payload.size))
    got = file_sha256(path)
    if got != payload.sha256:
        return False, ("checksum does not match what we built (%s..., expected "
                       "%s...)" % (got[:12], payload.sha256[:12]))
    return True, ""


def download(payload: Payload, dest: Optional[str] = None,
             log: Optional[Callable[[str], None]] = None,
             progress: Optional[Callable[[int, int], None]] = None,
             opener: Optional[Callable] = None,
             repo: str = GITHUB_REPO,
             cancel: Optional[Callable[[], bool]] = None) -> str:
    """Fetch one payload into the host cache and return its path.

    *cancel* is asked between blocks; once it says yes the partial file goes
    and :class:`DownloadCancelled` is raised.

    Writes ``<dest>.part`` and renames only after :func:`verify` passes, so a
    failed or tampered download leaves NOTHING that a later run could mistake
    for the real thing.  Raises ``RuntimeError`` with a sentence a user can act
    on - which is the whole point of this function having its own error text
    rather than letting a urllib exception reach the log."""
    dest = dest or cache_path(payload)
    url = asset_url(payload, repo)
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    if log:
        log("Downloading %s (%s)…" % (payload.filename, payload.version))
    part = dest + ".part"
    with in_use(dest):
        return _download(payload, dest, part, url, log, progress, opener,
                         cancel)


#: How often a resumable download picks up again without getting anywhere.
_RESUME_TRIES = 3
_RESUME_WAIT = 2.0


def part_size(payload: Payload) -> int:
    """Bytes of *payload* an earlier, stopped download already holds."""
    if not payload.resume:
        return 0
    try:
        have = os.path.getsize(cache_path(payload) + ".part")
    except OSError:
        return 0
    return have if have <= payload.size else 0


def _resume(payload, part, url, progress, do_open, cancel):
    """Fill *part*, from where it stands, over as many connections as it
    takes.  The caller checks the hash, so a wrong join cannot get through."""
    tries = 0
    while True:
        have = os.path.getsize(part) if os.path.exists(part) else 0
        if have == payload.size:
            return
        if have > payload.size:
            _unlink(part)
            have = 0
        done = have
        headers = {"User-Agent": "pad-payloads"}
        if have:
            headers["Range"] = "bytes=%d-" % have
        try:
            with do_open(urllib.request.Request(url, headers=headers),
                         timeout=DOWNLOAD_TIMEOUT) as resp:
                joins = have and getattr(resp, "status", 200) == 206 \
                    and (resp.headers.get("Content-Range") or "").startswith(
                        "bytes %d-" % have)
                if not joins:
                    done = 0            # the whole file again
                with open(part, "ab" if joins else "wb") as out:
                    while True:
                        if cancel and cancel():
                            raise DownloadCancelled(payload.filename)
                        block = resp.read(_CHUNK)
                        if not block:
                            break
                        out.write(block)
                        done += len(block)
                        if done > payload.size:
                            return      # not our file: verify says so
                        if progress:
                            progress(done, payload.size)
            if done == payload.size:
                return
            raise ConnectionError("the connection was cut")
        except DownloadCancelled:
            raise
        except Exception as exc:                               # noqa: BLE001
            code = getattr(exc, "code", None)
            if code == 416 and have:
                _unlink(part)
            elif code in (401, 403, 404, 410) \
                    or getattr(exc, "errno", None) == errno.ENOSPC:
                raise
            tries = 0 if done > have else tries + 1
            if tries >= _RESUME_TRIES:
                raise
            until = time.monotonic() + _RESUME_WAIT
            while time.monotonic() < until:
                if cancel and cancel():
                    raise DownloadCancelled(payload.filename) from None
                time.sleep(0.05)


def _download(payload, dest, part, url, log, progress, opener,
              cancel=None) -> str:
    do_open = opener or net.urlopen
    drop = (lambda _p: None) if payload.resume else _unlink
    try:
        if payload.resume:
            _resume(payload, part, url, progress, do_open, cancel)
            return _finish(payload, dest, part, log)
        req = urllib.request.Request(url, headers={"User-Agent": "pad-payloads"})
        with do_open(req, timeout=DOWNLOAD_TIMEOUT) as resp, \
                open(part, "wb") as out:
            done = 0
            while True:
                if cancel and cancel():
                    raise DownloadCancelled(payload.filename)
                block = resp.read(_CHUNK)
                if not block:
                    break
                out.write(block)
                done += len(block)
                if progress:
                    progress(done, payload.size)
    except (DownloadCancelled, _NotOurs):
        drop(part)
        raise
    except Exception as exc:                                   # noqa: BLE001
        drop(part)
        host = urllib.parse.urlsplit(url).hostname or "github.com"
        if host != "github.com":        # a file its own makers publish: there is no "Install from file" for these
            raise RuntimeError(
                "could not download %s: %s\n"
                "Check that this computer is online and that a firewall is not blocking %s."
                % (payload.filename, exc, host)) from exc
        raise RuntimeError(
            "could not download %s: %s\n"
            "If this machine is behind a firewall, %s and "
            "objects.githubusercontent.com need to be reachable on 443 — or "
            "download the file on another machine and use \"Install from "
            "file\"." % (payload.filename, exc, host)) from exc
    return _finish(payload, dest, part, log)


class _NotOurs(RuntimeError):
    """What arrived is not the pinned file."""


def _finish(payload, dest, part, log) -> str:
    ok, why = verify(part, payload)
    if not ok:
        _unlink(part)
        raise _NotOurs(
            "%s downloaded but %s. Antivirus or a proxy may have altered it; "
            "try again, or download it on another machine and use \"Install "
            "from file\"." % (payload.filename, why))
    os.replace(part, dest)
    if log:
        log("%s verified (%s)." % (payload.filename, _human(payload.size)))
    return dest


def ensure_cached(payload: Payload, log=None, progress=None, opener=None,
                  repo: str = GITHUB_REPO, cancel=None) -> str:
    """The cached payload, downloading it only if what is cached is not it.

    A cached file that fails verification is re-downloaded rather than trusted
    or reported: that is the self-healing half - a half-written cache from a
    machine that slept mid-download costs one retry, not a support thread."""
    path = cache_path(payload)
    ok, _why = verify(path, payload)
    if ok:
        return path
    if os.path.exists(path):
        if log:
            log("Cached %s is not what we built — fetching it again."
                % payload.filename)
        _unlink(path)
    return download(payload, path, log=log, progress=progress, opener=opener,
                    repo=repo, cancel=cancel)


def install_from_file(payload: Payload, path: str, installer=None, log=None) -> str:
    """Install a payload the user supplied themselves.

    The offline path, and it verifies EXACTLY what the download path verifies -
    a file handed over by a person is not more trusted than one off the wire,
    it is just differently delivered."""
    ok, why = verify(path, payload)
    if not ok:
        raise RuntimeError("%s is not the file we built: %s"
                           % (os.path.basename(path), why))
    # Into the cache first, so a file handed over once is not asked for again
    # after a reinstall - and so install() below has exactly one source of
    # bytes to verify, whichever way they arrived.
    cached = cache_path(payload)
    os.makedirs(os.path.dirname(cached) or ".", exist_ok=True)
    shutil.copyfile(path, cached)
    return install(payload, installer=installer, log=log)


def install(payload: Payload, installer=None, log=None,
            distro: Optional[str] = None) -> str:
    """Put the cached payload where the rig looks for it.

    ``installer`` is the one thing that differs between a Windows host talking
    to WSL and a Linux desktop that IS the machine, so it is injected rather
    than decided here - which is also what lets the tests exercise every line
    above without a WSL on the runner."""
    src = cache_path(payload)
    ok, why = verify(src, payload)
    if not ok:
        raise RuntimeError("refusing to install %s: %s" % (payload.filename, why))
    place = installer or default_installer(distro)
    with in_use(src):
        place(payload, src)
    if log:
        log("Installed %s -> %s" % (payload.filename, payload.dest))
    return payload.dest


def default_installer(distro: Optional[str] = None):
    # macOS IS NOT A PLACE FOR THESE.  Every payload is a Linux binary bound
    # for a Linux path; on a Mac the "local" installer would write ELF into
    # ~/qemubuild and report success for a rig that cannot run there at all.
    if sys.platform == "darwin":
        raise RuntimeError(
            "the emulator binaries are Linux programs; this Mac has nowhere "
            "to put them (the Spike 1 rig runs on Windows through WSL)")
    """Copy into the Linux side: through ``wsl.exe`` as root on Windows, and
    straight onto the filesystem on a Linux desktop.

    The bytes go in on STDIN rather than by path.  A /mnt/c copy would work on
    Windows and read at drvfs speed, but it also means the file has to BE on a
    Windows filesystem, which is the one place a Windows antivirus can hold it
    open or quarantine it between our write and the rig's read."""
    if sys.platform == "win32":
        return lambda p, src: _install_through_wsl(p, src, distro)
    return _install_locally


#: What the stamp beside an installed payload is called, and what a rig reads
#: out of it.  One line, `name=value`, because the readers are shell.
STAMP_SUFFIX = ".pad-payload"


def stamp_text(payload: Payload) -> str:
    return ("key=%s\nsha256=%s\nsource_sha256=%s\nversion=%s\n"
            % (payload.key, payload.sha256, payload.source_sha256,
               payload.version))


def _install_locally(payload: Payload, src: str) -> None:
    dest = os.path.expanduser(payload.dest)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".new"
    shutil.copyfile(src, tmp)
    os.chmod(tmp, payload.mode)
    os.replace(tmp, dest)
    with open(dest + STAMP_SUFFIX, "w", encoding="utf-8") as f:
        f.write(stamp_text(payload))


def _install_through_wsl(payload: Payload, src: str,
                         distro: Optional[str] = None) -> None:
    # install -D makes the directory, sets the mode and writes the file in one
    # step; /dev/stdin is the payload arriving on the pipe.  As root, because
    # the rig's own work dirs are made by a root start.sh - and then chown'd to
    # the desktop user, or the next ordinary-user run cannot read its own rig.
    # `install -D` makes the directory, sets the mode and writes the file in
    # one step, with /dev/stdin as the payload arriving on the pipe.
    #
    # THE PARENT DIRECTORY IS CHOWNED ONLY IF WE MADE IT.  Everything here runs
    # as root (the rig's own start.sh does too), so a directory we create is
    # root's and the rig, which runs as the desktop user for everything it can,
    # then cannot write beside its own binary.  Chowning a directory that was
    # already there is the other error: ~/s1emu holds root-owned extraction
    # output on purpose, and taking that over would be a much bigger act than
    # installing a file.
    script = (
        'set -e; '
        # A DISTRO WITH NO uid 1000 IS NOT ONE WE CAN INSTALL INTO.  Without
        # this, `h` is empty, `~/qemubuild/qemu-arm` resolves to
        # /qemubuild/qemu-arm, and the app installs the emulator at the ROOT of
        # someone's distro as root - which then reads back as installed,
        # because the probe expands the same empty `~` the same wrong way.
        'u="$(getent passwd 1000 | cut -d: -f1)"; '
        'h="$(getent passwd 1000 | cut -d: -f6)"; '
        'if [ -z "$h" ]; then echo "this WSL distro has no ordinary user '
        '(uid 1000), and the emulator installs into that user home" >&2; '
        'exit 3; fi; '
        # AND THE BYTES MUST BE FOR THIS CPU.  Everything we pin is built
        # x86-64; an ARM64 Windows PC runs an aarch64 distro, where these would
        # install cleanly and then fail to exec.
        'm="$(uname -m)"; if [ "$m" != x86_64 ]; then echo "this WSL distro is '
        '$m; the emulator we ship is built for x86_64" >&2; exit 4; fi; '
        'd="%s"; case "$d" in "~"*) d="$h${d#\\~}";; esac; '
        'p="$(dirname "$d")"; made=0; [ -d "$p" ] || made=1; '
        'install -D -m %o /dev/stdin "$d"; '
        'printf %%b "%s" > "$d%s"; '
        'chown "$u": "$d" "$d%s" 2>/dev/null || true; '
        'if [ "$made" = 1 ]; then chown "$u": "$p" 2>/dev/null || true; fi; '
        'echo "$d"' % (payload.dest, payload.mode,
                       stamp_text(payload).replace("\n", "\\n"),
                       STAMP_SUFFIX, STAMP_SUFFIX))
    head = ["wsl.exe"] + (["-d", distro] if distro else []) + ["-u", "root"]
    # A TIMEOUT, because a wedged WSL is a state this rig documents and hits:
    # zombie mounts pin a distro and wsl.exe never returns.  Without one the
    # worker thread waits forever, "Fix setup" stays greyed and Start sits at
    # "Starting…" with no way back but killing the app.  Ten minutes is far
    # longer than piping 20 MB and far shorter than never.
    with open(src, "rb") as f:
        proc = subprocess.run(
            head + ["-e", "bash", "-c", script], timeout=600,
            stdin=f, capture_output=True,
            creationflags=(subprocess.CREATE_NO_WINDOW
                           if sys.platform == "win32" else 0))
    if proc.returncode != 0:
        raise RuntimeError("could not install %s into WSL: %s"
                           % (payload.filename,
                              proc.stderr.decode("utf-8", "replace").strip()
                              or "exit %d" % proc.returncode))


def missing(keys: Optional[List[str]] = None, prober=None,
            distro: Optional[str] = None) -> List[Payload]:
    """Those of ``keys`` that are published but not installed on this machine.

    ``prober`` answers "is this path an executable file on the Linux side?" and
    is injected for the same reason the installer is."""
    ask = prober or default_prober(distro)
    out = []
    for key in (keys if keys is not None else list(PAYLOADS)):
        p = PAYLOADS[key]
        if is_published(p) and not ask(p):
            out.append(p)
    return out


def default_prober(distro: Optional[str] = None):
    if sys.platform == "win32":
        return lambda p: _probe_through_wsl(p, distro)
    return _probe_locally


def _probe_locally(payload: Payload) -> bool:
    return os.access(os.path.expanduser(payload.dest), os.X_OK)


def _probe_through_wsl(payload: Payload,
                       distro: Optional[str] = None) -> bool:
    # NOT "IS SOMETHING THERE" - "IS THIS ONE THERE".  The stamp beside the
    # binary names the payload it came from, so a RE-CUT payload (a new hash
    # under the same filename) actually reaches a machine that already has the
    # old one.  Existence alone would mean the first payload a machine ever
    # installed is the last one it would ever get, while the app went on
    # believing its users were running the bytes it had pinned.
    script = ('h="$(getent passwd 1000 | cut -d: -f6)"; d="%s"; '
              'case "$d" in "~"*) d="$h${d#\\~}";; esac; '
              '[ -x "$d" ] || exit 1; '
              'grep -qx "sha256=%s" "$d%s" 2>/dev/null'
              % (payload.dest, payload.sha256, STAMP_SUFFIX))
    try:
        head = ["wsl.exe"] + (["-d", distro] if distro else [])
        proc = subprocess.run(
            head + ["-e", "bash", "-c", script], capture_output=True,
            timeout=30, creationflags=(subprocess.CREATE_NO_WINDOW
                                       if sys.platform == "win32" else 0))
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0


def ensure(keys: Optional[List[str]] = None, log=None, progress=None,
           installer=None, prober=None, opener=None,
           repo: str = GITHUB_REPO, distro: Optional[str] = None) -> List[str]:
    """Make sure every published payload in ``keys`` is installed.

    Returns the keys it actually had to install, so a caller can say "nothing
    to do" honestly.  Never raises for a payload that has no pinned hash yet -
    that one is simply not ours to supply until the release is cut."""
    installed = []
    for p in missing(keys, prober=prober, distro=distro):
        ensure_cached(p, log=log, progress=progress, opener=opener, repo=repo)
        install(p, installer=installer, log=log, distro=distro)
        installed.append(p.key)
    if installed:
        _prune_quietly(log)
    return installed


# ---------------------------------------------------------------------------
# PAD-1595: what a re-cut leaves behind.
#
# cache_path() puts every build of a payload in a file of its own, named with
# its hash prefix, and nothing used to delete the old ones: David's folder held
# six 385-434 MB runtime tarballs and an old runtime-base, 2.4 GB of which one
# file was current, and every user gained ~400 MB per runtime re-cut for good.
# So after an install and at start-up, every cached file the app no longer pins
# goes.  The CURRENT runtime tarball stays even after `wsl --import` has used
# it: it is what lets a broken distro be re-imported without the 400 MB
# download again.

#: A cache file's name: the 12-hex hash prefix cache_path() writes, a dash, the
#: payload's file name, and ".part" while it is still arriving.  Nothing else in
#: the folder is ours to judge, so nothing else is touched.
_CACHED_NAME = re.compile(r"^([0-9a-f]{12})-(.+?)(\.part)?$")

#: A file written this recently may be another copy of the app (an older
#: version, pinning other hashes) between its download and its import.
#: Windows already refuses to delete a file `wsl --import` has open; this
#: covers the moments either side.
PRUNE_GRACE = 3600

_held: Dict[str, int] = {}
_held_lock = threading.Lock()


@contextlib.contextmanager
def in_use(path: str):
    """Mark a cache file as being downloaded, installed or imported, so a prune
    running meanwhile in this process leaves it (and its .part) alone."""
    key = os.path.normcase(os.path.abspath(path))
    with _held_lock:
        _held[key] = _held.get(key, 0) + 1
    try:
        yield path
    finally:
        with _held_lock:
            _held[key] -= 1
            if not _held[key]:
                del _held[key]


def _is_held(path: str) -> bool:
    key = os.path.normcase(os.path.abspath(path))
    if key.endswith(".part"):
        key = key[:-5]
    with _held_lock:
        return key in _held


def current_payloads() -> List[Payload]:
    """Every payload this app version pins: the registry and the runtime
    image (pinned in core/runtime.py, which imports this module)."""
    keep = list(PAYLOADS.values()) + list(HOST_PAYLOADS.values())
    try:
        from . import runtime
        keep.append(runtime.IMAGE)
    except Exception:                                   # noqa: BLE001
        pass
    return keep


def prune_cache(keep: Optional[List[Payload]] = None,
                root: Optional[str] = None,
                now: Optional[float] = None) -> Tuple[List[Tuple[str, int]],
                                                      List[Tuple[str, str]]]:
    """Delete cached downloads this app version no longer pins.

    Returns ``(deleted, failed)``: ``[(path, bytes)]`` and ``[(path, why)]``.
    Kept: every current payload's file (and a .part of one, which is a
    download under way), anything held by :func:`in_use`, anything written in
    the last :data:`PRUNE_GRACE` seconds, and every file whose name is not one
    cache_path() makes.  A file Windows will not delete (open in an import)
    is reported in ``failed`` and left for the next start."""
    root = root or cache_root()
    keep = current_payloads() if keep is None else keep
    wanted = {os.path.basename(cache_path(p)) for p in keep if p.sha256}
    now = time.time() if now is None else now
    deleted, failed = [], []
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return deleted, failed
    for name in names:
        m = _CACHED_NAME.match(name)
        if not m:
            continue
        final = name[:-5] if m.group(3) else name
        if final in wanted:
            continue
        path = os.path.join(root, name)
        if _is_held(path):
            continue
        try:
            st = os.stat(path)
        except OSError:
            continue
        if not os.path.isfile(path) or now - st.st_mtime < PRUNE_GRACE:
            continue
        try:
            os.remove(path)
        except OSError as e:
            failed.append((path, e.strerror or str(e)))
            continue
        deleted.append((path, st.st_size))
    return deleted, failed


def prune_summary(deleted, failed) -> List[str]:
    """Log lines for a prune; [] when it did nothing."""
    lines = []
    if deleted:
        total = sum(n for _p, n in deleted)
        lines.append("Deleted %d superseded emulator download%s (%s) from %s."
                     % (len(deleted), "" if len(deleted) == 1 else "s",
                        _human(total), os.path.dirname(deleted[0][0])))
    for path, why in failed:
        lines.append("Couldn't delete the superseded download %s: %s"
                     % (os.path.basename(path), why))
    return lines


def _prune_quietly(log=None) -> None:
    """Prune after an install; a prune that fails never fails the install."""
    try:
        lines = prune_summary(*prune_cache())
    except Exception:                                   # noqa: BLE001
        return
    for line in lines:
        if log:
            log(line)


def _unlink(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def _human(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return "%.0f %s" % (n, unit) if unit != "bytes" else "%d bytes" % n
        n /= 1024.0
    return str(n)
