"""PAD-2192: a Write with longer replacements kept whole and files in turn stopped with
"'_BankRoom' object has no attribute 'get'".

In the Write's patch computation ``_room`` is the music files' room to turn up (``{host: steps}``,
:func:`engine._mode_room_steps`) that :func:`engine._sm_gains` levels them by. The sound bank's
budget (``space_chk.bank_room``, a ``_BankRoom``) and a ``SoundRoomError`` caught ``as _room`` were
given the same name, so with no MODE n LOUDNESS row ticked (the headroom never rebuilt) the files
in turn were levelled against the bank's budget, or against a name the ``except`` had unbound.
"""
import ast
import inspect
import textwrap

from pinball_decryptor.plugins.stern import engine


def _inner():
    return ast.parse(textwrap.dedent(inspect.getsource(engine._compute_patches_inner)))


def test_room_is_only_ever_the_mode_files_headroom():
    sources = []
    for node in ast.walk(_inner()):
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "_room" for t in node.targets):
            v = node.value
            sources.append(v.func.id if isinstance(v, ast.Call) and isinstance(v.func, ast.Name)
                           else type(v).__name__)
        if isinstance(node, ast.ExceptHandler):
            assert node.name != "_room", "an except clause unbinds _room at its end"
    assert sources and set(sources) <= {"Dict", "_mode_room_steps"}, sources


def test_the_bank_budget_has_a_name_of_its_own():
    names = {t.id for node in ast.walk(_inner()) if isinstance(node, ast.Assign)
             for t in node.targets if isinstance(t, ast.Name)
             and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Attribute)
             and node.value.func.attr == "bank_room"}
    assert names == {"_bank_room"}


def test_files_in_turn_level_with_no_headroom_map():
    used = [{"host": 300, "slot": 13, "mode": 101, "db": None}]
    assert engine._sm_gains({13: -2.0}, used, {}, {}) == engine._sm_gains({13: -2.0}, used, {}, None)
