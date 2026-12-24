"""stand-in for PyCrypto's AES-CBC decrypt, on libcrypto: what the machine's own pkgprocess imports"""
import ctypes
import glob
_L = ctypes.CDLL(sorted(glob.glob("/usr/lib/x86_64-linux-gnu/libcrypto.so*"))[-1])
_L.EVP_CIPHER_CTX_new.restype = _L.EVP_aes_256_cbc.restype = ctypes.c_void_p
MODE_CBC = 2


class new(object):
    def __init__(self, key, mode, iv):
        self.c = ctypes.c_void_p(_L.EVP_CIPHER_CTX_new())
        assert mode == MODE_CBC and len(key) == 32
        assert _L.EVP_DecryptInit_ex(self.c, ctypes.c_void_p(_L.EVP_aes_256_cbc()), None, key, iv) == 1
        _L.EVP_CIPHER_CTX_set_padding(self.c, 0)

    def decrypt(self, data):
        out, n = ctypes.create_string_buffer(len(data) + 32), ctypes.c_int()
        assert _L.EVP_DecryptUpdate(self.c, out, ctypes.byref(n), data, len(data)) == 1
        return out.raw[:n.value]
