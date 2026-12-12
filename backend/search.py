from contextlib import closing
import json
import math
from pathlib import Path
import threading
import time
import zlib
from .config import config, seed_at, mix
from .geometry import components
from .native import Sampler
from .store import connect, initialize, one


def coarse_tiles(spawn, radius, width):
    sx, sz = spawn
    for tz in range((sz-radius)//width, (sz+radius)//width+1):
        for tx in range((sx-radius)//width, (sx+radius)//width+1):
            dx = max(tx*width-sx, 0, sx-((tx+1)*width-1))
            dz = max(tz*width-sz, 0, sz-((tz+1)*width-1))
            if dx*dx+dz*dz <= radius*radius:
                yield tx, tz


def plan(c, stage, spawn, seed, previous):
    width = c["strides"][stage]*c["tile"]
    if stage == 0:
        yield from coarse_tiles(spawn, c["radius"], width)
        return
    budget = c["fine_tiles"]
    chosen = set()
    # Round-robin among independent contenders. Grow rings with a previous-stride halo.

    def rings(rec):
        halo = c["strides"][stage-1]
        l, t, r, b = rec["bbox"]
        cx, cz = (v//width for v in rec["point"])
        x0, z0, x1, z1 = (l-halo)//width, (t-halo)//width, (r+halo)//width, (b+halo)//width
        for d in range(1+max(cx-x0, x1-cx, cz-z0, z1-cz)):
            for z in range(max(z0, cz-d), min(z1, cz+d)+1):
                for x in range(max(x0, cx-d), min(x1, cx+d)+1):
                    if max(abs(x-cx), abs(z-cz)) == d:
                        yield x, z
    queues = [iter(rings(r)) for r in previous[:c["candidates"]]]
    while queues and len(chosen) < budget-max(1, budget//8):
        for q in list(queues):
            p = next(q, None)
            if p is None:
                queues.remove(q)
            else:
                chosen.add(p)
            if len(chosen) >= budget-max(1, budget//8):
                break
    # Reserve some fine samples for areas that returned no coarse hits.
    sx, sz = spawn
    rand = mix(seed+stage)
    for _ in range(budget*8):
        if len(chosen) >= budget:
            break
        rand = mix(rand)
        x = sx-c["radius"]+rand % (2*c["radius"]+1)
        rand = mix(rand)
        z = sz-c["radius"]+rand % (2*c["radius"]+1)
        if (x-sx)**2+(z-sz)**2 <= c["radius"]**2:
            chosen.add((x//width, z//width))
    yield from sorted(chosen, key=lambda p: (p[1], p[0]))


class Search:
    def __init__(self, path):
        self.path = Path(path)
        initialize(self.path)
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.shutdown = threading.Event()
        self.worker = None
        self.gpu_info = "CPU"
        self.live = {}

    def launch(self):
        self.worker = threading.Thread(target=self.loop, daemon=True)
        self.worker.start()

    def control(self, action, settings=None):
        with self.lock, closing(connect(self.path)) as db, db:
            run = one(db, "SELECT * FROM runs ORDER BY id DESC LIMIT 1")
            if action == "start":
                if run and run["state"] in ("running", "paused"):
                    raise ValueError("Stop the current search first")
                c = config(settings or {})
                db.execute("INSERT INTO runs(config,state,cursor) VALUES (?,'running',?)",
                           (json.dumps(c), c["index"]))
            elif run:
                states = {"pause": ("running", "paused"), "resume": ("paused", "running"),
                          "stop": (("paused", "running"), "stopped")}
                if action not in states:
                    raise ValueError("Unknown action")
                allowed, target = states[action]
                if run["state"] not in ([allowed] if isinstance(allowed, str) else allowed):
                    raise ValueError("Invalid run state")
                db.execute("UPDATE runs SET state=? WHERE id=?", (target, run["id"]))
            else:
                raise ValueError("No current run")
            db.commit()
            self.wake.set()

    def loop(self):
        while not self.shutdown.is_set():
            with closing(connect(self.path)) as db, db:
                run = one(db, "SELECT * FROM runs WHERE state='running' ORDER BY id DESC LIMIT 1")
            if not run:
                self.wake.wait(.5)
                self.wake.clear()
                continue
            try:
                self.seed(run)
            except Exception as exc:
                with closing(connect(self.path)) as db, db:
                    db.execute("UPDATE runs SET state='paused',error=? WHERE id=?", (str(exc), run["id"]))
            finally:
                self.live = {}

    def running(self, db, rid):
        return not self.shutdown.is_set() and db.execute("SELECT state FROM runs WHERE id=?", (rid,)).fetchone()[0] == "running"

    def seed(self, run):
        c = json.loads(run["config"])
        idx = int(run["cursor"])
        rid = run["id"]
        with closing(connect(self.path)) as db, db:
            try:
                seed = seed_at(c, idx)
            except StopIteration:
                db.execute("UPDATE runs SET state='finished' WHERE id=?", (rid,))
                return
            with Sampler(seed, c["biome"], c["y"]) as sampler:
                sx, sz = sampler.spawn
                with db:
                    db.execute("INSERT OR IGNORE INTO scans(run,idx,seed,sx,sz) VALUES (?,?,?,?,?)",
                               (rid, str(idx), str(seed), sx, sz))
                scan = one(db, "SELECT * FROM scans WHERE run=? AND idx=?", rid, str(idx))
                sid = scan["id"]
                from .packing import Codec
                with Codec(c["gpu"], c["tile"]**2, c["vram_mb"]) as codec:
                    self.gpu_info = codec.description
                    for stage in range(scan["stage"], len(c["strides"])):
                        if not self.running(db, rid):
                            return
                        started = time.perf_counter()
                        prev = db.execute("SELECT points FROM stages WHERE scan=? AND stage=?",
                                          (sid, stage-1)).fetchone()
                        prior = json.loads(prev[0]) if prev else []
                        targets = list(plan(c, stage, (sx, sz), seed, prior))
                        tile, step = c["tile"], c["strides"][stage]
                        done = {(r[0], r[1]) for r in db.execute(
                            "SELECT tx,tz FROM tiles WHERE scan=? AND stage=?", (sid, stage))}
                        for tx, tz in targets:
                            if not self.running(db, rid):
                                return
                            if (tx, tz) in done:
                                continue
                            start = time.perf_counter()
                            cpu = time.process_time()
                            mask = sampler.tile(tx*tile*step, tz*tile*step, tile, tile,
                                                step, c["radius"], stage > 0, c["threads"])
                            queries = len(mask)-mask.count(0)
                            blob = zlib.compress(codec.pack(mask), 1)
                            with db:
                                db.execute("INSERT INTO tiles VALUES (?,?,?,?,?,?)",
                                           (sid, stage, tx, tz, blob, queries))
                                db.execute("UPDATE runs SET queries=queries+?,wall=wall+?,cpu=cpu+? WHERE id=?",
                                           (queries, time.perf_counter()-start, time.process_time()-cpu, rid))
                            done.add((tx, tz))
                            self.live = dict(seed=str(seed), stage=stage, stride=step,
                                             tiles=len(done), total=len(targets))
                        if not self.running(db, rid):
                            return
                        tiles = {(r[0], r[1]): codec.unpack(zlib.decompress(r[2]), tile*tile)
                                 for r in db.execute("SELECT tx,tz,data FROM tiles WHERE scan=? AND stage=?", (sid, stage))}
                        best = components(tiles, tile, step, (sx, sz), c["radius"], c["candidates"])
                        del tiles
                        with db:
                            db.execute("INSERT INTO stages VALUES (?,?,?)", (sid, stage, json.dumps(best)))
                            db.execute("UPDATE scans SET stage=? WHERE id=?", (stage+1, sid))
                    # Prefer the finest stage with any hits. Never add separate regions together.
                    rows = db.execute("SELECT stage,points FROM stages WHERE scan=? ORDER BY stage DESC", (sid,))
                    stage, points = next(((s, json.loads(p)) for s, p in rows if p != "[]"), (0, []))
                    with db:
                        for geom in points:
                            db.execute("INSERT INTO records(scan,geometry,area,stage) VALUES (?,?,?,?)",
                                       (sid, json.dumps(geom), geom["area"], stage))
                        db.execute("UPDATE scans SET status='completed' WHERE id=?", (sid,))
                        finished = c["limit"] and run["completed"]+1 >= c["limit"]
                        db.execute("""UPDATE runs SET cursor=?,completed=completed+1,error=NULL,
                                   state=CASE WHEN ? AND state='running' THEN 'finished' ELSE state END WHERE id=?""",
                                   (str(idx+1), bool(finished), rid))
                        # Keep evidence and high-scoring scans. Completed counters survive pruning.
                        db.execute("""DELETE FROM scans WHERE id IN (SELECT s.id FROM scans s
                          LEFT JOIN records r ON r.scan=s.id WHERE s.run=? AND s.status='completed'
                          GROUP BY s.id HAVING count(r.evidence)=0 AND count(CASE WHEN r.id IN
                          (SELECT record FROM verification_pins) THEN 1 END)=0
                          ORDER BY max(r.area) DESC,s.id DESC LIMIT -1 OFFSET ?)""",
                                   (rid, c["retain"]))

    def close(self):
        self.shutdown.set()
        self.wake.set()
        if self.worker:
            self.worker.join()
