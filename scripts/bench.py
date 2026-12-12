"""Benchmark the full CPU search with a fresh temporary database per trial."""
import argparse
from contextlib import closing
import json
import os
import platform
import tempfile
import time
from pathlib import Path
from backend.api import rss
from backend.search import Search
from backend.store import connect, one


def run(radius, steps):
    data = []
    for stride in steps:
        with tempfile.TemporaryDirectory() as d:
            s = Search(Path(d)/"bench.sqlite")
            settings = dict(mode="manual", seed="42", threads=min(4, os.cpu_count() or 1),
                            radius=radius, strides=[stride, 32, 8], tile=32, fine_tiles=64, gpu=True)
            s.control("start", settings)
            with closing(connect(s.path)) as db, db:
                t = time.perf_counter()
                s.seed(one(db, "SELECT * FROM runs"))
                elapsed = time.perf_counter()-t
                r = one(db, "SELECT * FROM runs")
                stages = [dict(row) for row in db.execute(
                    "SELECT stage,COUNT(*) AS tiles,SUM(queries) AS queries FROM tiles GROUP BY stage")]
                data.append(dict(radius=radius, seed="42", strides=settings["strides"], threads=settings["threads"],
                                 elapsed_s=round(elapsed, 4), tile_work_s=round(r["wall"], 4), cpu_tile_s=round(r["cpu"], 4),
                                 queries=r["queries"], end_to_end_per_s=round(r["queries"]/elapsed),
                                 rss_after_bytes=rss(), mask_benchmark=s.gpu_info, stages=stages))
            db.close()
    return dict(python=platform.python_version(), os=platform.platform(), results=data)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--radius", type=int, default=100000)
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    result = json.dumps(run(args.radius, [256, 128]), indent=2, ensure_ascii=False)
    if args.output:
        args.output.write_text(result+"\n", encoding="utf-8")
    print(result)
