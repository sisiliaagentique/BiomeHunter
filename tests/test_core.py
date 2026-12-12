import json
from pathlib import Path
import random
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch
import zlib
from backend.config import config, seed_at, MASK, MIN, MAX
from backend.geometry import components
from backend.lease import Lease
from backend.native import Sampler
from backend.packing import Codec, pack_cpu
from backend.search import Search
from backend.store import connect, initialize, one, records
from verifier.verify import certify
from verifier.anvil import unpack


class Geometry(unittest.TestCase):
    def compute(self, points, size=3, spawn=(0, 0), radius=100):
        tiles = {}
        for z in range(-9, 10):
            for x in range(-9, 10):
                a = tiles.setdefault((x//size, z//size), bytearray(size*size))
                a[(z % size)*size+x % size] = 2 if (x, z) in points else 1
        return components(tiles, size, 1, spawn, radius, 500)

    def test_holes_seams_diagonals(self):
        points = {(x, z) for x in range(-4, 5) for z in range(-4, 5)}-{(0, 0)}
        r = self.compute(points | {(5, 5)})
        self.assertEqual([x["area"] for x in r], [80, 1])
        self.assertEqual(r[0]["bbox"], [-4, -4, 4, 4])

    def test_spawn_clipping(self):
        p = {(x, z) for x in range(-6, 6) for z in range(-6, 6) if (x+2)**2+(z-1)**2 <= 9}
        r = self.compute(p, spawn=(-2, 1), radius=3)[0]
        self.assertEqual(r["area"], 29)
        self.assertTrue(r["clipped"])

    def test_random_against_bfs(self):
        for seed in range(12):
            rng = random.Random(seed)
            s = {(x, z) for x in range(-7, 8) for z in range(-7, 8) if rng.random() < .42}
            got = self.compute(s)
            areas = []
            while s:
                todo = [s.pop()]
                n = 0
                while todo:
                    x, z = todo.pop()
                    n += 1
                    for p in ((x+1, z), (x-1, z), (x, z+1), (x, z-1)):
                        if p in s:
                            s.remove(p)
                            todo.append(p)
                areas.append(n)
            self.assertEqual([r["area"] for r in got], sorted(areas, reverse=True))

    def test_unexplored_edge(self):
        r = components({(-1, 0): b"\2"*64}, 8, 4, (0, 0), 100)[0]
        self.assertTrue(r["partial"])
        self.assertFalse(r["clipped"])

    def test_certify_clipped_circle_and_open_hole(self):
        cells = {(x, z): (64, "minecraft:desert") for x in range(-8, 9) for z in range(-8, 9)}
        c, closed, clip = certify(cells, [0, 0], [0, 70, 0], 5)
        self.assertEqual((len(c), closed, clip), (81, True, True))
        del cells[2, 2]
        self.assertFalse(certify(cells, [0, 0], [0, 70, 0], 5)[1])

    def test_paletted_storage(self):
        words = [sum((i % 17) << (i*5) for i in range(12)), 13]
        self.assertEqual(unpack(words, 12, 5), 13)


class Protocol(unittest.TestCase):
    def test_enum(self):
        c = config({"seed": "0"})
        self.assertEqual(seed_at(c, 0), -2152535657050944081)
        self.assertEqual(len({seed_at(c, i) for i in range(2000)}), 2000)
        for n in (MIN, MAX, 2**53+1):
            c = config({"seed": str(n), "mode": "manual"})
            self.assertEqual(json.loads(json.dumps(c))["seed"], str(seed_at(c, 0)))
        self.assertRaises(ValueError, config, {"seed": 2**54})
        self.assertEqual(seed_at(config({"mode": "range", "seed": "-1"}), 1), 0)
        self.assertRaises(StopIteration, seed_at, config({}), MASK+1)

    def test_budget(self):
        self.assertRaises(ValueError, config, {"strides": [1], "ram_mb": 32})

    def test_pack(self):
        for n in (3, 17, 64, 1024):
            b = bytes((i % 3 for i in range(n)))
            self.assertEqual(Codec.unpack(pack_cpu(b), n), b)

    def test_fixture(self):
        root = Path(__file__).parent/"fixtures"
        fixtures = json.loads((root/"vanilla.json").read_text())
        self.assertEqual(fixtures[0]["spawn"], [-32, 81, 0])
        self.assertGreater(len({p[1] for p in fixtures[0]["samples"]}), 1)
        self.assertEqual({p[3] for p in fixtures[1]["samples"]}, {"minecraft:river", "minecraft:desert"})

    def test_cuda_parity_if_available(self):
        from backend.packing import Cuda
        try:
            dev = Cuda(2048, 16)
        except (OSError, RuntimeError, AttributeError) as e:
            self.skipTest(str(e))
        try:
            for n in (1, 31, 1024, 1211):
                mask = bytes((i % 3 for i in range(n)))
                self.assertEqual(dev.pack(mask), pack_cpu(mask))
            f = json.loads((Path(__file__).parent/"fixtures/vanilla.json").read_text())[1]
            mask = bytes(2 if p[3] == "minecraft:desert" else 1 for p in f["samples"])
            self.assertEqual(Codec.unpack(dev.pack(mask), len(mask)), mask)
        finally:
            dev.close()


class Persistence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)/"test.sqlite"

    def tearDown(self):
        import gc
        gc.collect()
        self.tmp.cleanup()

    def test_migrations_and_lease(self):
        initialize(self.path)
        with connect(self.path) as db:
            db.execute("PRAGMA user_version=1")
            db.execute("DROP INDEX exact_ranks")
            db.execute("DROP TABLE verification_pins")
            db.execute("DROP TRIGGER run_timestamp")
            db.execute("ALTER TABLE runs DROP COLUMN updated")
        db.close()
        initialize(self.path)
        db = connect(self.path)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 3)
        db.close()
        lease = Lease(self.path)
        try:
            self.assertRaises(RuntimeError, Lease, self.path)
        finally:
            lease.close()

    def test_restart_after_committed_tile(self):
        s = Search(self.path)
        c = {"mode": "manual", "seed": "42", "radius": 6000, "strides": [
            128, 32], "tile": 32, "fine_tiles": 8, "threads": 2}
        s.control("start", c)
        db = connect(self.path)
        try:
            original = Sampler.tiles
            ctr = []

            def suspend(obj, origins, *args):
                ctr.append(len(origins))
                result = original(obj, origins, *args)
                if len(ctr) == 2:
                    s.control("pause")
                return result
            with patch.object(Sampler, "tiles", suspend):
                s.seed(one(db, "select * from runs"))
            self.assertEqual(db.execute("select count(*) from tiles").fetchone()[0], sum(ctr))
            s.control("resume")
            s = Search(self.path)  # simulate an interrupted process detected on reopening
            self.assertEqual(one(db, "select * from runs")["state"], "paused")
            s.control("resume")
            s.seed(one(db, "select * from runs"))
            run = one(db, "select * from runs")
            self.assertEqual((run["state"], run["completed"], run["cursor"]), ("finished", 1, "1"))
            self.assertEqual(run["queries"], db.execute("select sum(queries) from tiles").fetchone()[0])
            self.assertTrue(records(db))
            self.assertEqual(db.execute("select count(*) from scans").fetchone()[0], 1)
        finally:
            db.close()
