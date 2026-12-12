"""Row-streaming connected components. Coordinates in sample-index space until output."""
import re
from collections import defaultdict
from heapq import heappush, heappushpop

RUN = re.compile(b"\x02+")


def components(tiles, size, step, spawn, radius, limit=8):
    bands = defaultdict(list)
    hits = defaultdict(list)
    for (tx, tz), buf in tiles.items():
        bands[tz].append(tx)
        # Tiles without a target sample yield no runs; skip them when scanning rows.
        if 2 in buf:
            hits[tz].append(tx)
    previous = []
    active = {}
    top = []
    serial = 0
    sx, sz = spawn

    def inside(i, j):
        return (i*step-sx)**2+(j*step-sz)**2 <= radius**2

    def unknown(i, j):
        return (i//size, j//size) not in tiles and inside(i, j)

    def finish(c):
        nonlocal serial
        n, x0, z0, x1, z1, span, px, pz, clipped, partial = c
        record = dict(area=n*step*step, cells=n, bbox=[x0*step, z0*step, x1*step, z1*step],
                      point=[px*step, pz*step], clipped=clipped, partial=partial, stride=step)
        serial += 1
        item = (n, -serial, record)
        if len(top) < limit:
            heappush(top, item)
        else:
            heappushpop(top, item)
    last = None
    for band in sorted(bands):
        xs = sorted(hits[band])
        for row in range(size):
            j = band*size+row
            if last is not None and j != last+1:
                for c in active.values():
                    finish(c)
                previous, active = [], {}
            last = j
            runs = []
            for tx in xs:
                buf = tiles[tx, band]
                # Positions are relative to the whole tile: shift them back to the row.
                base = tx*size - row*size
                for match in RUN.finditer(buf, row*size, (row+1)*size):
                    a, b = base+match.start(), base+match.end()-1
                    if runs and a == runs[-1][1]+1:
                        runs[-1] = (runs[-1][0], b)
                    else:
                        runs.append((a, b))
            parent = {}

            def root(k):
                while k in parent:
                    k = parent[k]
                return k
            current = []
            left = 0
            for a, b in runs:
                while left < len(previous) and previous[left][1] < a:
                    left += 1
                k = left
                touched = set()
                while k < len(previous) and previous[k][0] <= b:
                    touched.add(root(previous[k][2]))
                    k += 1
                # The disk is convex: if the far corner of the box around these six
                # neighbours is inside, all of them are, and the full test is skipped.
                fx = a-1 if abs((a-1)*step-sx) > abs((b+1)*step-sx) else b+1
                fz = j-1 if abs((j-1)*step-sz) > abs((j+1)*step-sz) else j+1
                clip = not inside(fx, fz) and any(
                    not inside(i, d) for i, d in ((a-1, j), (b+1, j), (a, j-1), (b, j-1), (a, j+1), (b, j+1)))
                partial = unknown(a-1, j) or unknown(b+1, j)
                if row in (0, size-1) and not partial:
                    dz = j-1 if row == 0 else j+1
                    for tx in range(a//size, b//size+1):
                        lo, hi = max(a, tx*size), min(b, (tx+1)*size-1)
                        near = max(lo, min(hi, round(sx/step)))
                        if unknown(near, dz):
                            partial = True
                            break
                serial += 1
                key = serial
                c = [b-a+1, a, j, b, j, b-a+1, (a+b)//2, j, clip, partial]
                for old in touched:
                    d = active.pop(old)
                    parent[old] = key
                    c[:5] = [c[0]+d[0], min(c[1], d[1]), min(c[2], d[2]), max(c[3], d[3]), max(c[4], d[4])]
                    if d[5] >= c[5]:
                        c[5:8] = d[5:8]
                    c[8] |= d[8]
                    c[9] |= d[9]
                active[key] = c
                current.append((a, b, key))
            previous = [(a, b, root(k)) for a, b, k in current]
            live = {k for _, _, k in previous}
            for old in list(active.keys()-live):
                finish(active.pop(old))
    for c in active.values():
        finish(c)
    return [v for _, _, v in sorted(top, reverse=True)]
