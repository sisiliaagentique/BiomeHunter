from contextlib import closing
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from backend.api import App, Handler, LocalServer


class API(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.http = LocalServer(("127.0.0.1", 0), Handler)
        self.app = self.http.app = App(Path(self.temp.name)/"db.sqlite")
        self.base = f"http://127.0.0.1:{self.http.server_port}"
        self.app.search.launch()
        self.thread = threading.Thread(target=self.http.serve_forever)
        self.thread.start()

    def tearDown(self):
        self.http.shutdown()
        self.thread.join()
        self.app.close()
        self.http.server_close()
        self.temp.cleanup()

    def request(self, path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base+path, data=data,
                                     headers={"Content-Type": "application/json"} | (headers or {}))
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.read()

    def test_integration(self):
        self.assertIn(b"BiomeHunter", self.request("/"))
        self.assertIsNone(json.loads(self.request("/api/state"))["run"])
        self.request("/api/start", {"mode": "manual", "seed": "42",
                     "radius": 6000, "strides": [128, 32], "fine_tiles": 8})
        deadline = time.monotonic()+15
        while json.loads(self.request("/api/state"))["run"]["state"] == "running":
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.05)
        records = json.loads(self.request("/api/records"))
        self.assertGreater(len(records), 0)
        r = records[0]
        self.assertEqual(r["seed"], "42")
        prefix = "/api/record/"+str(r["id"])
        m = json.loads(self.request(prefix+"/map"))
        x, z = m["keys"][0]
        self.assertEqual(len(self.request(prefix+f"/map/{x}/{z}")), m["tile"]**2)
        self.assertIn(b"estimated_blocks2", self.request("/api/records.csv"))
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.request("/api/verify", {"id": r["id"], "accept_eula": False})
        self.assertEqual(e.exception.code, 400)

    def test_reject_invalid_settings_and_origin(self):
        for body, headers, code in [({"seed": 2**54}, {}, 400), ({"biome": "bad-id"}, {}, 400),
                                    ({}, {"Origin": "http://example.test"}, 403)]:
            with self.assertRaises(urllib.error.HTTPError) as err:
                self.request("/api/start", body, headers)
            self.assertEqual(code, err.exception.code)

    def test_biome_metadata_and_exports(self):
        catalog = json.loads(self.request("/api/biomes"))
        self.assertEqual(len(catalog), 63)
        self.request("/api/start", {"mode": "manual", "seed": "42", "radius": 6000,
                                     "biome": "crimson_forest", "strides": [128, 32], "fine_tiles": 8})
        deadline = time.monotonic() + 15
        while json.loads(self.request("/api/state"))["run"]["state"] == "running":
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.05)
        self.assertEqual(json.loads(self.request("/api/records?biome=desert")), [])
        row = json.loads(self.request("/api/records?biome=crimson_forest&y=64"))[0]
        prefix = f"/api/record/{row['id']}"
        for suffix in ("/map", "/json"):
            item = json.loads(self.request(prefix + suffix))
            self.assertEqual(item["biome"], "minecraft:crimson_forest")
            self.assertEqual(item["dimension"], "minecraft:the_nether")
            self.assertEqual(item["y"], 64)
        self.assertIn(b"minecraft:crimson_forest,minecraft:the_nether,64", self.request("/api/records.csv"))
        self.assertNotIn(b"crimson_forest", self.request("/api/records.csv?biome=desert"))
