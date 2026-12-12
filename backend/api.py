import csv
import ctypes
import io
from contextlib import closing
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import sqlite3
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from .config import DEFAULT
from .biomes import BIOMES, target, teleport
from .lease import Lease
from .telemetry import Telemetry
from .packing import Codec
from .search import Search
from .store import connect, one, records
from verifier.verify import verify
from scripts.build import HOME

ROOT = Path(__file__).resolve().parents[1]


def rss():
    if os.name != "nt":
        try:
            return int(Path("/proc/self/statm").read_text().split()[1])*os.sysconf("SC_PAGE_SIZE")
        except OSError:
            return None

    class Counters(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("faults", ctypes.c_ulong)]+[(s, ctypes.c_size_t)
                                                                         for s in ("peak", "working", "a", "b", "c", "d", "e", "f")]
    c = Counters()
    c.cb = ctypes.sizeof(c)
    try:
        if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), ctypes.byref(c), c.cb):
            return c.working
    except OSError:
        return None


class App:
    def __init__(self, path):
        self.lease = Lease(path)
        self.search = Search(path)
        self.telemetry = Telemetry()
        self.directory = Path(path).resolve().parent/(Path(path).stem+"-worlds")
        self.job = {"state": "idle"}
        self.lock = threading.Lock()
        self.cancel = threading.Event()
        self.thread = None
        self.pin = json.loads((ROOT/"engine/upstream.json").read_text())["commit"]

    def snapshot(self):
        with closing(connect(self.search.path)) as db, db:
            run = one(db, "SELECT * FROM runs ORDER BY id DESC LIMIT 1")
            if run:
                run["config"] = json.loads(run["config"])
                end = run["updated"] if run["state"] in ("finished", "stopped") else None
                run["elapsed"] = db.execute(
                    "SELECT strftime('%s',coalesce(?,'now'))-strftime('%s',?)", (end, run["created"])).fetchone()[0]
                run["partial"] = db.execute(
                    "SELECT COUNT(*) FROM scans WHERE run=? AND status='partial'", (run["id"],)).fetchone()[0]
            targets = [dict(row) for row in db.execute("""
                SELECT json_extract(u.config,'$.biome') AS biome, json_extract(u.config,'$.y') AS y,
                       count(*) AS count, max(r.area) AS best, max(r.exact_area) AS exact
                FROM records r JOIN scans s ON s.id=r.scan JOIN runs u ON u.id=s.run
                GROUP BY biome,y ORDER BY biome,y""")]
            active = run["config"] if run else DEFAULT
            ranks = next((t for t in targets if t["biome"] == active["biome"] and t["y"] == active["y"]),
                         dict(count=0, best=None, exact=None))
        return dict(run=run, stats=ranks, live=self.search.live, gpu=self.search.gpu_info, memory=rss(), job=self.job,
                    defaults=DEFAULT, engine=self.pin, telemetry=self.telemetry.snapshot(), targets=targets)

    def verify_record(self, rid, accepted):
        if accepted is not True:
            raise ValueError("Accept the Minecraft EULA before verification")
        with self.lock:
            if self.thread and self.thread.is_alive():
                raise ValueError("Verification already in progress")
            with closing(connect(self.search.path)) as db, db:
                row = one(db, """SELECT s.seed,u.config,r.geometry FROM records r JOIN scans s ON s.id=r.scan
                       JOIN runs u ON u.id=s.run WHERE r.id=?""", rid)
                if not row:
                    raise ValueError("Unknown record")
                db.execute("INSERT INTO verification_pins VALUES (?)", (rid,))
            self.cancel.clear()
            self.job = dict(state="running", record=rid)

            def work():
                try:
                    c = json.loads(row["config"])
                    dest = self.directory/str(rid)
                    result = verify(int(row["seed"]), json.loads(row["geometry"])["point"], c["radius"], c["verify_side"],
                                    dest, HOME/".cache/mojang", True, self.cancel, c["disk_mb"],
                                    biome=c["biome"], y=c["y"])
                    summary = {k: v for k, v in result.items() if k != "samples"}
                    with closing(connect(self.search.path)) as db, db:
                        db.execute("UPDATE records SET status=?,evidence=?,exact_area=? WHERE id=?",
                                   (result["status"], json.dumps(summary), result["exact_area"], rid))
                    self.job = dict(state="done", record=rid)
                except Exception as e:
                    self.job = dict(state="error", record=rid, error=str(e))
                finally:
                    with closing(connect(self.search.path)) as db, db:
                        db.execute("DELETE FROM verification_pins WHERE record=?", (rid,))
            self.thread = threading.Thread(target=work, daemon=True)
            self.thread.start()

    def close(self):
        self.cancel.set()
        self.search.close()
        if self.thread:
            self.thread.join()
        self.lease.close()


class Handler(BaseHTTPRequestHandler):
    server_version = "BiomeHunter/1"

    def log_message(self, *_):
        pass

    @property
    def app(self):
        return self.server.app

    def reply(self, status, body, mime="application/json; charset=utf-8", name=None):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if name:
            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
        self.end_headers()
        self.wfile.write(data)

    def host_ok(self):
        return self.headers.get("Host", "").split(":")[0] in ("localhost", "127.0.0.1")

    def do_GET(self):
        try:
            if not self.host_ok():
                return self.reply(403, {"error": "Loopback only"})
            path = urlsplit(self.path).path
            if path in ("/", "/app.js", "/style.css"):
                name = {"/": "index.html", "/app.js": "app.js", "/style.css": "style.css"}[path]
                mime = {"html": "text/html", "js": "text/javascript", "css": "text/css"}[name.split(".")[-1]]
                return self.reply(200, (ROOT/"frontend"/name).read_bytes(), mime+"; charset=utf-8")
            if path == "/api/state":
                return self.reply(200, self.app.snapshot())
            if path == "/api/biomes":
                return self.reply(200, BIOMES)
            if path == "/api/events":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                for _ in range(120):
                    self.wfile.write(("retry: 1500\ndata: "+json.dumps(self.app.snapshot())+"\n\n").encode())
                    self.wfile.flush()
                    if self.app.search.shutdown.wait(1):
                        break
                return
            with closing(connect(self.app.search.path)) as db, db:
                if path in ("/api/records", "/api/records.csv"):
                    query = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    biome = y = None
                    if "biome" in query:
                        level = query.get("y", ["surface"])[0]
                        biome, _, y = target(query["biome"][0], None if level == "surface" else int(level))
                    rows = records(db, biome, y)
                    if path.endswith(".csv"):
                        out = io.StringIO()
                        w = csv.writer(out)
                        w.writerow(["seed_decimal", "estimated_blocks2", "exact_blocks2",
                                   "x", "z", "stride", "status", "timestamp_utc", "biome", "dimension", "y"])
                        for r in rows:
                            c = r["config"]
                            w.writerow([r["seed"], r["area"], r["exact_area"], *r["geometry"]["point"],
                                        r["geometry"]["stride"], r["status"], r["created"], c["biome"],
                                        BIOMES[c["biome"]]["dimension"], c["y"] if c["y"] is not None else "surface"])
                        return self.reply(200, out.getvalue().encode(), "text/csv", "biomehunter.csv")
                    return self.reply(200, rows)
                m = re.fullmatch(r"/api/record/(\d+)/(map|json|world|log|evidence)(?:/(-?\d+)/(-?\d+))?", path)
                if m:
                    rid = int(m[1])
                    r = one(db, """SELECT r.*,s.seed,s.sx,s.sz,u.config FROM records r JOIN scans s ON s.id=r.scan
                             JOIN runs u ON u.id=s.run WHERE r.id=?""", rid)
                    if not r:
                        return self.reply(404, {"error": "Unknown record"})
                    c = json.loads(r["config"])
                    dimension = BIOMES[c["biome"]]["dimension"]
                    if m[2] == "map":
                        if m[3] is not None:
                            row = one(db, "SELECT data FROM tiles WHERE scan=? AND stage=? AND tx=? AND tz=?",
                                      r["scan"], r["stage"], int(m[3]), int(m[4]))
                            if not row:
                                return self.reply(404, {"error": "Unsampled tile"})
                            return self.reply(200, Codec.unpack(zlib.decompress(row["data"]), c["tile"]**2), "application/octet-stream")
                        keys = [list(v) for v in db.execute(
                            "SELECT tx,tz FROM tiles WHERE scan=? AND stage=?", (r["scan"], r["stage"]))]
                        passes = [dict(v) for v in db.execute(
                            "SELECT stage,count(*) AS tiles,sum(queries) AS sampled FROM tiles WHERE scan=? GROUP BY stage", (r["scan"],))]
                        for item in passes:
                            stride = c["strides"][item["stage"]]
                            radius = c["radius"]
                            total = 0
                            for j in range(-((radius-r["sz"])//stride), (r["sz"]+radius)//stride+1):
                                delta = math.isqrt(radius*radius-(j*stride-r["sz"])**2)
                                total += (r["sx"]+delta)//stride+(delta-r["sx"])//stride+1
                            item.update(stride=stride, eligible=total, skipped=total-item["sampled"])
                        geom = json.loads(r["geometry"])
                        x, z = geom["point"]
                        tp = teleport(dimension, x, c["y"] if c["y"] is not None else "~", z)
                        return self.reply(200, dict(keys=keys, tile=c["tile"], stride=c["strides"][r["stage"]], radius=c["radius"],
                                                    spawn=[r["sx"], r["sz"]], geometry=geom, passes=passes,
                                                    biome=c["biome"], dimension=dimension, y=c["y"], tp=tp))
                    if m[2] == "json":
                        r.update(biome=c["biome"], dimension=dimension, y=c["y"])
                        for k in ("geometry", "config", "evidence"):
                            r[k] = json.loads(r[k]) if r[k] else None
                        return self.reply(200, r, name="record.json")
                    name = {"world": "world.zip", "log": "console.log", "evidence": "evidence.json"}[m[2]]
                    artifact = self.app.directory/str(rid)/name
                    if not r["evidence"] or not artifact.is_file():
                        return self.reply(404, {"error": "Verification evidence unavailable"})
                    if m[2] == "world":
                        self.send_response(200)
                        self.send_header("Content-Type", "application/zip")
                        self.send_header("Content-Length", str(artifact.stat().st_size))
                        self.send_header("Content-Disposition", f'attachment; filename="BiomeHunter-{rid}.zip"')
                        self.end_headers()
                        with artifact.open("rb") as f:
                            shutil.copyfileobj(f, self.wfile)
                        return
                    return self.reply(200, artifact.read_bytes(), "application/json" if m[2] == "evidence" else "text/plain; charset=utf-8")
            self.reply(404, {"error": "Unknown route"})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return
        except (ValueError, OSError, sqlite3.Error) as e:
            self.reply(400, {"error": str(e)})

    def do_POST(self):
        try:
            origin = self.headers.get("Origin")
            if not self.host_ok() or (origin and origin != "http://"+self.headers["Host"]):
                return self.reply(403, {"error": "Local origin required"})
            if self.headers.get_content_type() != "application/json":
                return self.reply(415, {"error": "Expected JSON"})
            n = int(self.headers.get("Content-Length", "0"))
            if not 1 <= n <= 8192:
                return self.reply(400, {"error": "Invalid request size"})
            body = json.loads(self.rfile.read(n))
            if not isinstance(body, dict):
                raise ValueError("Expected object")
            path = urlsplit(self.path).path
            m = re.fullmatch(r"/api/(start|stop|pause|resume)", path)
            if m:
                self.app.search.control(m[1], body)
            elif path == "/api/verify" and type(body.get("id")) == int:
                self.app.verify_record(body["id"], body.get("accept_eula"))
            elif path == "/api/cancel-verification":
                self.app.cancel.set()
            elif path == "/api/delete" and type(body.get("id")) == int:
                with self.app.lock, closing(connect(self.app.search.path)) as db, db:
                    rid = body["id"]
                    if self.app.job == {"state": "running", "record": rid}:
                        raise ValueError("Verification running")
                    db.execute("DELETE FROM records WHERE id=?", (rid,))
                    folder = self.app.directory/str(rid)
                    if folder.is_dir():
                        shutil.rmtree(folder)
            else:
                return self.reply(404, {"error": "Unknown action"})
            self.reply(200, {"ok": True})
        except (ValueError, OSError, sqlite3.Error) as e:
            self.reply(400, {"error": str(e)})


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def serve(path, port):
    with LocalServer(("127.0.0.1", port), Handler) as server:
        server.app = App(path)
        server.app.search.launch()
        print(f"BiomeHunter · http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.app.close()
