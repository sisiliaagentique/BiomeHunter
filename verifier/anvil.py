"""Read default 1.21.1 Anvil chunks and apply vanilla biome zoom."""
from backend.biomes import OVERWORLD, NETHER, END
import gzip
import hashlib
import io
import math
from pathlib import Path
import struct
import zlib


class NBT:
    def __init__(self, data):
        self.f = io.BytesIO(data)

    def read(self, n):
        if not 0 <= n <= 64*1024**2:
            raise ValueError("Invalid NBT length")
        b = self.f.read(n)
        if len(b) != n:
            raise ValueError("Truncated NBT")
        return b

    def num(self, fmt):
        return struct.unpack(">"+fmt, self.read(struct.calcsize(">"+fmt)))[0]

    def string(self):
        return self.read(self.num("H")).decode("utf-8", "replace")

    def tag(self, k):
        if 1 <= k <= 6:
            return self.num("bhiqfd"[k-1])
        if k == 7:
            return self.read(self.num("i"))
        if k == 8:
            return self.string()
        if k == 9:
            typ, n = self.num("B"), self.num("i")
            return [self.tag(typ) for _ in range(n)]
        if k == 10:
            out = {}
            while (typ := self.num("B")):
                key = self.string()
                out[key] = self.tag(typ)
            return out
        if k in (11, 12):
            n = self.num("i")
            fmt = "i" if k == 11 else "q"
            return list(struct.unpack(f">{n}{fmt}", self.read(n*(4 if k == 11 else 8))))
        raise ValueError(f"Unknown NBT tag {k}")

    def root(self):
        if self.num("B") != 10:
            raise ValueError("Expected root compound")
        self.string()
        return self.tag(10)


MASK = (1 << 64)-1


def scramble(s, k):
    return (s*(s*6364136223846793005+1442695040888963407)+k) & MASK


def fiddle(s):
    return (((s >> 24) & 1023)/1024-.5)*.9


def quart(zoom_seed, x, y, z):
    x, y, z = x-2, y-2, z-2
    best = float("inf")
    selected = None
    for i in range(8):
        ix, iy, iz = i >> 2, (i >> 1) & 1, i & 1
        a, b, c = (x >> 2)+ix, (y >> 2)+iy, (z >> 2)+iz
        s = zoom_seed
        for k in (a, b, c, a, b, c):
            s = scramble(s, k)
        fx = fiddle(s)
        s = scramble(s, zoom_seed)
        fy = fiddle(s)
        fz = fiddle(scramble(s, zoom_seed))
        dx, dy, dz = (x & 3)/4-ix+fx, (y & 3)/4-iy+fy, (z & 3)/4-iz+fz
        dist = dz*dz+dy*dy+dx*dx
        if dist < best:
            best, selected = dist, (a, b, c)
    return selected


def unpack(words, index, bits):
    per = 64//bits
    return (words[index//per] >> (index % per*bits)) & ((1 << bits)-1)


class World:
    def __init__(self, path, dimension=OVERWORLD):
        self.path = Path(path)
        level = NBT(gzip.decompress((self.path/"level.dat").read_bytes())).root()["Data"]
        self.version = level["DataVersion"]
        if self.version != 3955:
            raise ValueError("Expected Minecraft 1.21.1 DataVersion 3955")
        settings = level["WorldGenSettings"]
        self.seed = settings["seed"]
        generator = settings["dimensions"][dimension]["generator"]
        expected = {OVERWORLD: OVERWORLD, NETHER: "minecraft:nether", END: "minecraft:end"}
        if generator["settings"] != expected[dimension] or generator["type"] != "minecraft:noise":
            raise ValueError("Expected vanilla generator for " + dimension)
        self.path /= {OVERWORLD: "", NETHER: "DIM-1", END: "DIM1"}[dimension]
        self.min_y, self.max_y = (-64, 319) if dimension == OVERWORLD else (0, 255)
        self.spawn = [level["SpawnX"], level["SpawnY"], level["SpawnZ"]]
        self.zoom = int.from_bytes(hashlib.sha256(struct.pack("<q", self.seed)).digest()[:8], "little")
        self.chunks = {}

    def chunk(self, cx, cz):
        key = (cx, cz)
        if key not in self.chunks:
            path = self.path/"region"/f"r.{cx//32}.{cz//32}.mca"
            with path.open("rb") as f:
                f.seek(4*((cx & 31)+(cz & 31)*32))
                loc = int.from_bytes(f.read(4), "big")
                if not loc:
                    raise ValueError(f"Missing chunk {key}")
                f.seek((loc >> 8)*4096)
                length = struct.unpack(">I", f.read(4))[0]
                codec = f.read(1)[0]
                if length < 1 or length > (loc & 255)*4096-4 or codec not in (1, 2, 3):
                    raise ValueError("Unsupported or damaged Anvil chunk")
                data = f.read(length-1)
            raw = {1: gzip.decompress, 2: zlib.decompress, 3: lambda b: b}[codec](data)
            n = NBT(raw).root()
            if (n["xPos"], n["zPos"]) != key or n["DataVersion"] != 3955 or n["Status"] != "minecraft:full":
                raise ValueError(f"Incomplete or wrong chunk {key}")
            self.chunks[key] = (n["Heightmaps"]["WORLD_SURFACE"], {
                                s["Y"]: s["biomes"] for s in n["sections"] if "biomes" in s})
        return self.chunks[key]

    def surface(self, x, z):
        words, _ = self.chunk(x//16, z//16)
        return self.min_y - 1 + unpack(words, (z & 15)*16+(x & 15), 9)

    def biome(self, x, y, z):
        a, b, c = quart(self.zoom, x, y, z)
        _, sections = self.chunk(a//4, c//4)
        b = max(self.min_y // 4, min(self.max_y // 4, b))
        section = sections[b//4]
        palette = section["palette"]
        if len(palette) == 1:
            return palette[0]
        index = ((b & 3) << 4) | ((c & 3) << 2) | (a & 3)
        return palette[unpack(section["data"], index, (len(palette)-1).bit_length())]
