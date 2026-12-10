"""Local CLI. The web server starts idle."""
import argparse
from contextlib import closing
import json
from pathlib import Path
from backend.api import App, serve
from backend.store import connect, one, records


def main():
    p = argparse.ArgumentParser(description="BiomeHunter · Minecraft Java 1.21.1")
    p.add_argument("--db", type=Path, default=Path(__file__).resolve().parent/"data/hunter.sqlite")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=8765)
    s = sub.add_parser("scan")
    s.add_argument("--config", required=True, type=Path)
    s = sub.add_parser("verify")
    s.add_argument("id", type=int)
    s.add_argument("--accept-eula", action="store_true")
    args = p.parse_args()
    if args.cmd == "serve":
        return serve(args.db, args.port)
    app = App(args.db)
    if args.cmd == "verify":
        app.verify_record(args.id, args.accept_eula)
        app.thread.join()
        print(json.dumps(app.job))
        if app.job["state"] != "done":
            raise SystemExit(1)
    else:
        c = json.loads(args.config.read_text(encoding="utf-8"))
        app.search.control("start", c)
        try:
            with closing(connect(args.db)) as db, db:
                while (r := one(db, "SELECT * FROM runs ORDER BY id DESC LIMIT 1"))["state"] == "running":
                    app.search.seed(r)
                print(json.dumps({"run": r, "compute": app.search.gpu_info,
                      "records": len(records(db))}, indent=2))
        except KeyboardInterrupt:
            app.search.control("pause")


if __name__ == "__main__":
    main()
