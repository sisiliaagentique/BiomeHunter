import ctypes as C
import platform
import threading
from scripts.build import LIB, ROOT
from .biomes import DEFAULT_BIOME, center, target

_gpu = {}
_gpu_lock = threading.Lock()


def gpu_status(lib=None):
    """Compile the OpenCL kernel once per process. Returns (usable, device name or reason)."""
    with _gpu_lock:
        if not _gpu:
            lib = lib or C.CDLL(str(ROOT / "build" / LIB[platform.system()]))
            lib.hunter_gpu_init.argtypes = [C.c_char_p, C.c_char_p, C.c_int]
            info = C.create_string_buffer(1024)
            ok = lib.hunter_gpu_init((ROOT / "engine/gpu.cl").read_bytes() + b"\0", info, len(info))
            _gpu.update(ok=bool(ok), info=info.value.decode("utf-8", "replace"))
            if ok and not _same_on_gpu():
                _gpu.update(ok=False, info=_gpu["info"] + ": results differ from the CPU")
        return _gpu["ok"], _gpu["info"]


def _same_on_gpu():
    """Compare the GPU with the CPU on a few tiles before trusting it: any driver
    that rounds differently is caught here and the search stays on the CPU."""
    for biome, y, stride, surface in (("minecraft:desert", None, 256, False), ("minecraft:cherry_grove", None, 8, True),
                                      ("minecraft:deep_dark", -40, 64, False), ("minecraft:plains", None, 32, True)):
        with Sampler(42, biome, y) as s:
            corners = [(s.spawn[0] + dx*32*stride, s.spawn[1] + dz*32*stride) for dx in (-1, 0) for dz in (-1, 0)]
            masks = [s._tiles(corners, 32, 32, stride, 100000, surface, 2, gpu) for gpu in (True, False)]
            if masks[0] != masks[1] or not s.on_gpu:
                return False
    return True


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
        self.lib.hunter_tiles.argtypes = [C.c_void_p, integer, C.POINTER(integer), *([integer] * 11),
                                          C.POINTER(C.c_uint8)]
        self.lib.hunter_on_gpu.argtypes = [C.c_void_p]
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

    def tiles(self, origins, w, h, stride, radius, surface, threads, gpu=False):
        """Masks of several tiles in one call, on the GPU when asked and available."""
        return self._tiles(origins, w, h, stride, radius, surface, threads, gpu and gpu_status(self.lib)[0])

    def _tiles(self, origins, w, h, stride, radius, surface, threads, gpu):
        n = len(origins)
        corners = (C.c_int * (2*n))(*[v for xz in origins for v in xz])
        out = (C.c_uint8 * (n*w*h))()
        if self.lib.hunter_tiles(self.handle, n, corners, w, h, stride, *self.spawn, radius,
                                 surface and self.y is None, threads, self.target_id,
                                 64 if self.y is None else self.y, int(gpu), out):
            raise RuntimeError("Cubiomes sampling failed")
        raw = bytes(out)
        return [raw[k*w*h:(k+1)*w*h] for k in range(n)]

    @property
    def on_gpu(self):
        return bool(self.lib.hunter_on_gpu(self.handle))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.lib.hunter_close(self.handle)
