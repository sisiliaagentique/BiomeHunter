import json
import os
from collections import deque
from pathlib import Path
import re
import shutil
import tempfile
import threading
import time
from zipfile import ZIP_DEFLATED, ZipFile
from .anvil import World
from .server import Server, official_jar, SHA1
from backend.biomes import DEFAULT_BIOME, center, target, teleport


def certify(cells, point, spawn, radius, biome=DEFAULT_BIOME):
    sx, _, sz = spawn

    def inside(p):
        return (p[0]-sx)**2+(p[1]-sz)**2 <= radius**2
    p = tuple(point)
    if p not in cells or cells[p][1] != biome or not inside(p):
        return set(), False, False
    component = {p}
    todo = deque([p])
    closed = True
    clipped = False
    while todo:
        x, z = todo.popleft()
        for q in ((x+1, z), (x-1, z), (x, z+1), (x, z-1)):
            if not inside(q):
                clipped = True
            elif q not in cells:
                closed = False
            elif q not in component and cells[q][1] == biome:
                component.add(q)
                todo.append(q)
    return component, closed, clipped


def export_world(world, target, cancel):
    tmp = target.with_suffix(".tmp")
    try:
        with ZipFile(tmp, "w", compression=ZIP_DEFLATED, compresslevel=1) as z:
            for path in sorted(world.rglob("*")):
                if cancel.is_set():
                    raise InterruptedError("World export cancelled")
                if path.is_file() and path.name != "session.lock":
                    z.write(path, Path("BiomeHunter")/path.relative_to(world))
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)


def verify(seed, point, radius, side, output, cache, accepted, cancel=None, disk_mb=1024, heap_mb=1024,
           *, biome=DEFAULT_BIOME, y=None):
    biome, dimension, fixed_y = target(biome, y)
    if accepted is not True:
        raise PermissionError("Minecraft EULA acceptance required")
    cancel = cancel or threading.Event()
    start = time.perf_counter()
    jar = official_jar(cache)
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output, prefix="session-") as tmp:
        base = Path(tmp)
        x, z = point
        lo = x-side//2
        top = z-side//2
        bounds = (lo-4, top-4, lo+side+3, top+side+3)

        def server():
            return Server(base, jar, seed, accepted, cancel, disk_mb, heap_mb)
        with server() as s:
            s.load(bounds, dimension)
        generated = time.perf_counter()
        world = World(base/"world", dimension)
        if world.seed != seed:
            raise ValueError("World seed mismatch")
        cells = {}
        for dz in range(side):
            if cancel.is_set():
                raise InterruptedError("Verification cancelled")
            for dx in range(side):
                px, pz = lo+dx, top+dz
                height = world.surface(px, pz) if fixed_y is None else fixed_y
                cells[px, pz] = (height, world.biome(px, height, pz))
        decoded = time.perf_counter()
        items = list(cells.items())
        observed = {}
        with server() as s:
            s.load(bounds, dimension)
            # Every tested column must produce an explicit true OR false server response.
            for off in range(0, len(items), 48):
                batch = items[off:off+48]
                for i, ((px, pz), (y, _)) in enumerate(batch, off):
                    for cond, flag in (("if", 1), ("unless", 0)):
                        s.send(f"execute in {dimension} {cond} biome {px} {y} {pz} {biome} run say BH_CHECK_{i}_{flag}")
                s.send("say BH_CHECK_END")

                def receive(line):
                    m = re.search(r"\[Server\] BH_CHECK_(\d+)_([01])$", line)
                    if m:
                        i, flag = map(int, m.groups())
                        if i in observed:
                            raise ValueError("Duplicate vanilla oracle response")
                        observed[i] = flag
                    return line.endswith("[Server] BH_CHECK_END")
                s.until(receive, 40)
            s.send(f"execute in {dimension} run forceload remove all")
        for i, (_, (_, name)) in enumerate(items):
            if observed.get(i) != (name == biome):
                raise ValueError(f"Direct vanilla query missing or differs at column {items[i][0]}")
        cx, cz = center(world.spawn[0], world.spawn[2], dimension)
        component, closed, clipped = certify(cells, point, (cx, None, cz), radius, biome)
        status = "vanilla_exact_verified" if closed else "vanilla_sample_verified" if component else "vanilla_sample_rejected"
        geom = None
        if component:
            xs, zs = zip(*component)
            geom = dict(area=len(component), bbox=[min(xs), min(zs),
                        max(xs), max(zs)], clipped=clipped, closed=closed)
        checked = time.perf_counter()
        export_world(base/"world", output/"world.zip", cancel)
        visit_y = cells[x, z][0] + 2 if fixed_y is None else fixed_y
        evidence = dict(status=status, seed=str(seed), point=point, spawn=world.spawn, radius=radius, server_sha1=SHA1,
                        biome=biome, dimension=dimension, y=fixed_y, center=[cx, cz],
                        data_version=world.version, side=side, queries=len(observed), parity=True, geometry=geom,
                        heightmap="WORLD_SURFACE - 1" if fixed_y is None else f"Y={fixed_y}",
                        tp=teleport(dimension, x, visit_y, z),
                        samples=[[px, y, pz, name] for (px, pz), (y, name) in items], exact_area=len(component) if closed else None,
                        seconds=dict(generate=round(generated-start, 3), decode=round(decoded-generated, 3),
                                     direct=round(checked-decoded, 3), export=round(time.perf_counter()-checked, 3)))
        shutil.copyfile(base/"console.log", output/"console.log")
        temp = output/"evidence.tmp"
        temp.write_text(json.dumps(evidence, ensure_ascii=False), encoding="utf-8")
        temp.replace(output/"evidence.json")
        return evidence
