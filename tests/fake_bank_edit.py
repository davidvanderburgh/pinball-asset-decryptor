"""A stand-in for video_bank.BankEdit, for builds tested without a real video bank."""


def bank_edit(there=(), path="2.asset/9.asset", added=None):
    """A BankEdit whose bank has the clips *there* and gives each new clip *path* (a function of its
    name, or a string).  Its bytes grow by each new clip's name, or by ``!<size>`` for a clip it had."""
    class Edit:
        width, height = 1360, 768

        def __init__(self, data, bank=None):
            self.data, self.names = data, set(there)

        def __contains__(self, name):
            return name in self.names

        def set_size(self, name, size):
            self.data += b"!%d" % size
            return "2.asset/31.asset"

        def add(self, name, size, path_=None, spaces=False):
            self.names.add(name)
            self.data += name.encode()
            if added is not None:
                added.append(name)
            return {"path": path(name) if callable(path) else path}

        def done(self):
            return self.data
    return Edit
