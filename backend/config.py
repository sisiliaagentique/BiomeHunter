import os
import re
from math import ceil
from .biomes import DEFAULT_BIOME, target

MASK = (1 << 64)-1
MIN, MAX = -(1 << 63), (1 << 63)-1
THREADS = max(1, min(6, (os.cpu_count() or 2)//2))
DEFAULT = dict(biome=DEFAULT_BIOME, y=None, mode="random", seed="42", index="0", limit=0, radius=100000, strides=[256, 32, 8, 4],
               tile=32, threads=THREADS,
               # Two seeds at once keep every logical core busy between tiles (+15 % measured on 6 cores).
               parallel=max(1, min(2, (os.cpu_count() or 1)//THREADS)), candidates=4, fine_tiles=96,
               ram_mb=512, vram_mb=256, gpu=False, verify_side=17, disk_mb=1024, retain=100)


def integer_string(value, lo, hi):
    if not isinstance(value, str) or not re.fullmatch(r"-?(0|[1-9]\d{0,19})", value):
        raise ValueError("Seeds and sequence indices must be decimal strings")
    n = int(value)
    if not lo <= n <= hi:
        raise ValueError("Integer out of range")
    return n


def config(raw):
    if type(raw) != dict or set(raw)-set(DEFAULT):
        raise ValueError("Unknown configuration field")
    c = DEFAULT | raw
    c["biome"], _, c["y"] = target(c["biome"], c["y"])
    first = integer_string(c["seed"], MIN, MAX)
    idx = integer_string(c["index"], 0, MASK)
    if c["mode"] not in ("random", "range", "manual") or type(c["gpu"]) != bool:
        raise ValueError("Invalid mode")
    ranges = dict(limit=(0, 10**9), radius=(1, 100000), tile=(8, 128), threads=(1, min(64, os.cpu_count() or 1)),
                  parallel=(1, min(64, os.cpu_count() or 1)),
                  candidates=(1, 16), fine_tiles=(4, 512), ram_mb=(32, 8192), vram_mb=(16, 8192),
                  verify_side=(3, 129), disk_mb=(256, 16384), retain=(1, 10000))
    for key, (a, b) in ranges.items():
        if type(c[key]) != int or not a <= c[key] <= b:
            raise ValueError(f"{key} must be an integer in [{a}, {b}]")
    steps = c["strides"]
    if not isinstance(steps, list) or not 1 <= len(steps) <= 6 or any(type(s) != int or not 1 <= s <= 1024 for s in steps) or steps != sorted(set(steps), reverse=True):
        raise ValueError("Strides must be decreasing integers in [1, 1024]")
    if c["mode"] == "manual":
        c["limit"] = 1
    if c["mode"] == "range" and first+idx+max(0, c["limit"]-1) > MAX:
        raise ValueError("Signed range exhausted")
    if idx+max(0, c["limit"]-1) > MASK:
        raise ValueError("Sequence exhausted")
    edge = ceil(2*c["radius"]/steps[0])+2*c["tile"]
    samples = max(edge**2, c["fine_tiles"]*c["tile"]**2)
    # Each seed scanned in parallel holds its own grid.
    if (8*samples+c["threads"]*1024**2)*c["parallel"] > c["ram_mb"]*1024**2:
        raise ValueError("Sampling grid exceeds RAM budget. Increase stride or budget.")
    return c


def mix(x):
    z = (x+0x9E3779B97F4A7C15) & MASK
    z = ((z ^ (z >> 30))*0xBF58476D1CE4E5B9) & MASK
    z = ((z ^ (z >> 27))*0x94D049BB133111EB) & MASK
    return z ^ (z >> 31)


def seed_at(c, i):
    if i > MASK:
        raise StopIteration
    if c["mode"] == "manual":
        return int(c["seed"])
    if c["mode"] == "range":
        n = int(c["seed"])+i
        if n > MAX:
            raise StopIteration
        return n
    n = mix((int(c["seed"])+i) & MASK)
    return n if n <= MAX else n-(1 << 64)
