import ctypes as C
import platform
from scripts.build import LIB, ROOT
from .biomes import DEFAULT_BIOME, center, target


class Sampler:
    def __init__(self, seed, biome=DEFAULT_BIOME, y=None):
        self.biome, self.dimension, self.y = target(biome, y)
        self.lib = C.CDLL(str(ROOT / "build" / LIB[platform.system()]))
        integer = C.c_int
        self.lib.hunter_biome.argtypes = [C.c_char_p]
        self.target_id = self.lib.hunter_biome(self.biome.split(":")[1].encode("ascii"))
        if self.target_id < 0:
            raise ValueError("Unknown Cubiomes biome: " + self.biome)
        self.lib.hunter_open.argtypes = [C.c_int64, integer, C.POINTER(integer), C.POINTER(integer)]
        self.lib.hunter_open.restype = C.c_void_p
        self.lib.hunter_close.argtypes = [C.c_void_p]
        self.lib.hunter_close.restype = None
        self.lib.hunter_tile.argtypes = [C.c_void_p, *([integer] * 12), C.POINTER(C.c_uint8)]
        x, z = integer(), integer()
        self.handle = self.lib.hunter_open(seed, self.target_id, C.byref(x), C.byref(z))
        if not self.handle:
            raise MemoryError("Cubiomes initialization failed")
        self.spawn = center(x.value, z.value, self.dimension)

    def tile(self, x, z, w, h, stride, radius, surface, threads):
        out = (C.c_uint8 * (w*h))()
        if self.lib.hunter_tile(self.handle, x, z, w, h, stride, *self.spawn,
                                radius, surface and self.y is None, threads, self.target_id,
                                64 if self.y is None else self.y, out):
            raise RuntimeError("Cubiomes sampling failed")
        return bytes(out)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.lib.hunter_close(self.handle)
