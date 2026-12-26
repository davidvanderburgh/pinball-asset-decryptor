"""PAD-2525: "Keep the unpacked game between builds" is marked as not applying to these makers because their builds
never unpack the original.  A build that starts to makes that reason false: keep its unpacked game (as JJP and BoF
do) and tick the row in scripts/parity.py instead of changing this test."""
import inspect
import re

import pytest

from pinball_decryptor.plugins.ap import pipeline as ap
from pinball_decryptor.plugins.dp import pipeline as dp
from pinball_decryptor.plugins.pb import pipeline as pb
from pinball_decryptor.plugins.pedretti import pipeline as pedretti
from pinball_decryptor.plugins.pedretti import totan
from pinball_decryptor.plugins.spooky import pipeline as spooky

UNPACKS = re.compile(r"\.extractall\(|\bdecrypt_\w+\(|\b_?extract_\w+\(|\brun_clonezilla\(")
_WRITERS = [c for m in (ap, dp, pb, pedretti, totan, spooky) for n, c in vars(m).items()
            if inspect.isclass(c) and n.endswith("WritePipeline") and c.__module__ == m.__name__]


def test_every_maker_has_a_writer_here():
    assert {c.__module__.split(".")[2] for c in _WRITERS} == {"ap", "dp", "pb", "pedretti", "spooky"}


@pytest.mark.parametrize("writer", _WRITERS, ids=lambda c: "%s.%s" % (c.__module__.split(".")[2], c.__name__))
def test_a_build_never_unpacks_the_original(writer):
    assert UNPACKS.findall(inspect.getsource(writer)) == []


@pytest.mark.parametrize("extractor", [ap.ExtractPipeline, spooky.ExtractPipeline])
def test_the_check_sees_an_unpack(extractor):
    assert UNPACKS.search(inspect.getsource(extractor))
