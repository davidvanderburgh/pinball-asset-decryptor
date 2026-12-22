"""A second, separate copy of one of the app's own modules (PAD-2259).

American Pinball, Dutch Pinball, Spike 1 and Chicago Gaming run Spooky's mode code with their own places put into it
(plugins/proc_modes.py, plugins/padrules_modes.py), each on a copy of the module, so one maker's never touch another's.

The copy is made from the module's compiled code, asked of whatever loaded it. Never from its ``__file__``: in the Mac and
Linux apps the modules sit inside PyInstaller's archive and that path need not exist.
"""
import types


def copy_of(mod, name):
    """A fresh copy of *mod* called *name*: its code run again in a new module, in the same package."""
    spec = mod.__spec__
    code = spec.loader.get_code(spec.name)
    out = types.ModuleType(name, mod.__doc__)
    out.__package__ = mod.__package__
    out.__file__ = getattr(mod, "__file__", None)
    exec(code, out.__dict__)        # noqa: S102 - the app's own code
    return out
