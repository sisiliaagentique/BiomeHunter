import ctypes as C
from pathlib import Path
import platform
from scripts.build import LIB, ROOT


class Sampler:
    def __init__(self, seed):
        self.lib = C.CDLL(str(ROOT / "build" / LIB[platform.system()]))
        integer = C.c_int
        self.lib.hunter_open.argtypes = [C.c_int64, C.POINTER(integer), C.POINTER(integer)]
        self.lib.hunter_open.restype = C.c_void_p
        self.lib.hunter_close.argtypes = [C.c_void_p]
        self.lib.hunter_close.restype = None
        self.lib.hunter_tile.argtypes = [C.c_void_p, *([integer] * 10), C.POINTER(C.c_uint8)]
        x, z = integer(), integer()
        self.handle = self.lib.hunter_open(seed, C.byref(x), C.byref(z))
        if not self.handle:
            raise MemoryError("Cubiomes initialization failed")
        self.spawn = (x.value, z.value)

    def tile(self, x, z, w, h, stride, radius, surface, threads):
        out = (C.c_uint8 * (w*h))()
        if self.lib.hunter_tile(self.handle, x, z, w, h, stride, *self.spawn,
                                radius, surface, threads, out):
            raise RuntimeError("Cubiomes sampling failed")
        return bytes(out)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.lib.hunter_close(self.handle)
