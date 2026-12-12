import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from backend.biomes import BIOMES, DEFAULT_BIOME, END, NETHER, OVERWORLD, center, target
from backend.config import config
from backend.native import Sampler
from backend.search import Search
from backend.store import connect, initialize, one, records
from verifier.verify import certify


class BiomeSelection(unittest.TestCase):
    def test_catalog_matches_native_ids(self):
        ids = set()
        for key, info in BIOMES.items():
            with self.subTest(biome=key), Sampler(42, key) as sampler:
                self.assertEqual(sampler.dimension, info["dimension"])
                self.assertEqual(sampler.y, info["y"])
                ids.add(sampler.target_id)
                self.assertIn(sampler.tile(0, 0, 1, 1, 1, 100000, True, 1), (b"\1", b"\2"))
        self.assertEqual(len(ids), 63)

    def test_defaults_and_validation(self):
        self.assertEqual(config({})["biome"], DEFAULT_BIOME)
        self.assertEqual(target("forest"), ("minecraft:forest", OVERWORLD, None))
        self.assertEqual(target("deep_dark")[2], -40)
        self.assertEqual(target("lush_caves", 0)[2], 0)
        self.assertEqual(target("warped_forest")[1:], (NETHER, 64))
        self.assertEqual(target("end_barrens")[1:], (END, 64))
        self.assertEqual(center(-1, -9, NETHER), (-1, -2))
        self.assertEqual(center(-1, -9, END), (100, 0))
        for biome in (None, {}, "the_void", "pale_garden", "x:desert", "desert\nstop", "desert run say bad"):
            self.assertRaises(ValueError, config, {"biome": biome})
        for biome, y in (("lush_caves", -65), ("forest", 320), ("river", False),
                         ("basalt_deltas", -1), ("the_end", 256)):
            self.assertRaises(ValueError, config, {"biome": biome, "y": y})

    def test_certification_is_strict(self):
        cells = {(x, z): (64, "minecraft:desert") for x in range(-2, 3) for z in range(-2, 3)}
        for p in ((0, 0), (1, 0), (-1, -1)):
            cells[p] = (64, "minecraft:river")
        comp, closed, clipped = certify(cells, (0, 0), (0, 64, 0), 30, "minecraft:river")
        self.assertEqual(comp, {(0, 0), (1, 0)})
        self.assertTrue(closed)
        self.assertFalse(clipped)
        self.assertFalse(certify(cells, (0, 0), (0, 64, 0), 30)[0])

    def test_masks_match_vanilla(self):
        fixtures = json.loads((Path(__file__).parent / "fixtures/vanilla.json").read_text())
        dimensions = set()
        for case in fixtures:
            if "mask" not in case:
                continue
            with Sampler(int(case["seed"]), case["biome"], case["y"]) as sampler:
                dimensions.add(sampler.dimension)
                x, z = case["point"]
                side = case["side"]
                mask = sampler.tile(x - side//2, z - side//2, side, side, 1, case["radius"], True, 1)
                self.assertEqual(mask, bytes(map(int, case["mask"])), (case["biome"], x, z))
        self.assertEqual(dimensions, {OVERWORLD, NETHER, END})

    def test_old_database_and_scoped_rankings(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "hunter.sqlite"
            search = Search(path)
            opts = dict(mode="manual", seed="42", radius=6000, strides=[128, 32], fine_tiles=8)
            with closing(connect(path)) as db:
                for request in ({}, {"biome": "forest"}, {"biome": "forest", "y": 64}):
                    search.control("start", opts | request)
                    search.seed(one(db, "SELECT * FROM runs ORDER BY id DESC LIMIT 1"))
                with db:
                    db.execute("UPDATE runs SET config=json_remove(config,'$.biome','$.y') WHERE id=1")
                initialize(path)
                for biome, y in [(DEFAULT_BIOME, None), ("minecraft:forest", None), ("minecraft:forest", 64)]:
                    found = records(db, biome, y)
                    self.assertTrue(found)
                    self.assertTrue(all((r["config"]["biome"], r["config"]["y"]) == (biome, y) for r in found))
