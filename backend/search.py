from contextlib import closing
import json
import math
from pathlib import Path
import threading
import time
import zlib
from .config import DEFAULT, config, seed_at, mix
from .geometry import components
from .native import Sampler, gpu_status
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
        self.progress = {}   # worker thread id -> progress of the seed it scans
        self.claimed = {}    # run id -> sequence indices being scanned now

    @property
    def live(self):
        """Progress summary for the dashboard: the oldest active seed, plus totals."""
        current = list(self.progress.values())
        if not current:
            return {}
        first = dict(current[0])
        first.update(seeds=len(current), tiles_all=sum(p["tiles"] for p in current),
                     total_all=sum(p["total"] for p in current))
        return first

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
            self.work(run)

    def work(self, run):
        """Scan with `parallel` seeds at once until the run pauses, stops or runs out of seeds."""
        rid = run["id"]
        # Runs started before this setting existed get the current default.
        workers = json.loads(run["config"]).get("parallel", DEFAULT["parallel"])

        def worker():
            try:
                while self.seed(run):
                    pass
            except Exception as exc:
                with closing(connect(self.path)) as db, db:
                    db.execute("UPDATE runs SET state='paused',error=? WHERE id=?", (str(exc), rid))
        threads = [threading.Thread(target=worker, daemon=True) for _ in range(workers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        with closing(connect(self.path)) as db, db:
            # Every seed was claimed and none is left half done: the sequence is exhausted.
            if self.running(db, rid) and not self.claim(db, rid, json.loads(run["config"]), peek=True):
                db.execute("UPDATE runs SET state='finished' WHERE id=? AND state='running'", (rid,))

    def running(self, db, rid):
        return not self.shutdown.is_set() and db.execute("SELECT state FROM runs WHERE id=?", (rid,)).fetchone()[0] == "running"

    def claim(self, db, rid, c, peek=False):
        """Reserve the next sequence index: an interrupted scan first, then the cursor.
        The scan row is written with the cursor so that a crash never skips a seed."""
        with self.lock:
            busy = self.claimed.setdefault(rid, set())
            for (idx,) in db.execute("""SELECT idx FROM scans WHERE run=? AND status='partial'
                                        ORDER BY length(idx),idx""", (rid,)).fetchall():
                if idx not in busy:
                    if not peek:
                        busy.add(idx)
                        # Older versions moved the cursor only once a seed completed.
                        if int(idx) >= int(one(db, "SELECT cursor FROM runs WHERE id=?", rid)["cursor"]):
                            with db:
                                db.execute("UPDATE runs SET cursor=? WHERE id=?", (str(int(idx)+1), rid))
                    return int(idx)
            idx = int(one(db, "SELECT cursor FROM runs WHERE id=?", rid)["cursor"])
            while True:
                if c["limit"] and idx-int(c["index"]) >= c["limit"]:
                    return None
                try:
                    seed = seed_at(c, idx)
                except StopIteration:
                    return None
                if db.execute("SELECT 1 FROM scans WHERE run=? AND idx=?", (rid, str(idx))).fetchone() is None:
                    break
                idx += 1
            if peek:
                return idx
            with db:
                db.execute("INSERT INTO scans(run,idx,seed) VALUES (?,?,?)", (rid, str(idx), str(seed)))
                db.execute("UPDATE runs SET cursor=? WHERE id=?", (str(idx+1), rid))
            busy.add(str(idx))
            return idx

    def seed(self, run):
        """Scan one seed of the run. Returns False when there was nothing left to scan."""
        c = json.loads(run["config"])
        rid = run["id"]
        with closing(connect(self.path)) as db, db:
            if not self.running(db, rid):
                return False
            idx = self.claim(db, rid, c)
            if idx is None:
                return False
            try:
                self.scan(db, run, c, idx)
            finally:
                with self.lock:
                    self.claimed[rid].discard(str(idx))
                self.progress.pop(threading.get_ident(), None)
            return True

    def scan(self, db, run, c, idx):
        rid = run["id"]
        seed = seed_at(c, idx)
        with Sampler(seed, c["biome"], c["y"]) as sampler:
            sx, sz = sampler.spawn
            with db:
                db.execute("UPDATE scans SET sx=?,sz=? WHERE run=? AND idx=?", (sx, sz, rid, str(idx)))
            scan = one(db, "SELECT * FROM scans WHERE run=? AND idx=?", rid, str(idx))
            sid = scan["id"]
            from .packing import Codec
            # The masks are packed on the CPU: 2 µs per tile, below any GPU transfer.
            with Codec(False, c["tile"]**2, c["vram_mb"]) as codec:
                gpu = c["gpu"] and sampler.dimension == "minecraft:overworld" and gpu_status()[0]
                self.gpu_info = "GPU · " + gpu_status()[1] if gpu else (
                    "CPU · " + gpu_status()[1] if c["gpu"] and sampler.dimension == "minecraft:overworld" else "CPU · OpenMP")
                # Tiles per engine call and per commit: the GPU needs large batches.
                batch = 256 if gpu else 8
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
                    masks = {}  # tiles sampled now; earlier ones (before a resume) are read back below
                    todo = [t for t in targets if t not in done]
                    for k in range(0, len(todo), batch):
                        if not self.running(db, rid):
                            return
                        part = todo[k:k+batch]
                        start = time.perf_counter()
                        cpu = time.process_time()
                        sampled = sampler.tiles([(tx*tile*step, tz*tile*step) for tx, tz in part], tile, tile,
                                                step, c["radius"], stage > 0, c["threads"], gpu)
                        rows, total = [], 0
                        for (tx, tz), mask in zip(part, sampled):
                            queries = len(mask)-mask.count(0)
                            total += queries
                            rows.append((sid, stage, tx, tz, zlib.compress(codec.pack(mask), 1), queries))
                            masks[tx, tz] = mask
                        with db:
                            db.executemany("INSERT INTO tiles VALUES (?,?,?,?,?,?)", rows)
                            db.execute("UPDATE runs SET queries=queries+?,wall=wall+?,cpu=cpu+? WHERE id=?",
                                       (total, time.perf_counter()-start, time.process_time()-cpu, rid))
                        done.update(part)
                        self.progress[threading.get_ident()] = dict(seed=str(seed), stage=stage, stride=step,
                                                                    tiles=len(done), total=len(targets))
                    if not self.running(db, rid):
                        return
                    tiles = masks
                    if len(masks) < len(done):
                        tiles.update({(r[0], r[1]): codec.unpack(zlib.decompress(r[2]), tile*tile)
                                      for r in db.execute("SELECT tx,tz,data FROM tiles WHERE scan=? AND stage=?",
                                                          (sid, stage)).fetchall() if (r[0], r[1]) not in masks})
                    best = components(tiles, tile, step, (sx, sz), c["radius"], c["candidates"])
                    del tiles
                    with db:
                        db.execute("INSERT INTO stages VALUES (?,?,?)", (sid, stage, json.dumps(best)))
                        db.execute("UPDATE scans SET stage=? WHERE id=?", (stage+1, sid))
                # Prefer the finest stage with any hits. Never add separate regions together.
                # fetchall: an open read cursor would make the write below fail once other seeds commit.
                rows = db.execute("SELECT stage,points FROM stages WHERE scan=? ORDER BY stage DESC", (sid,)).fetchall()
                stage, points = next(((s, json.loads(p)) for s, p in rows if p != "[]"), (0, []))
                with db:
                    for geom in points:
                        db.execute("INSERT INTO records(scan,geometry,area,stage) VALUES (?,?,?,?)",
                                   (sid, json.dumps(geom), geom["area"], stage))
                    db.execute("UPDATE scans SET status='completed' WHERE id=?", (sid,))
                    # The cursor already moved when the seed was claimed. With a limit, only that many
                    # seeds are ever claimed, so the count reaches it once the last one completes.
                    db.execute("""UPDATE runs SET completed=completed+1,error=NULL,
                               state=CASE WHEN ?>0 AND completed+1>=? AND state='running' THEN 'finished' ELSE state END
                               WHERE id=?""", (c["limit"], c["limit"], rid))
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
