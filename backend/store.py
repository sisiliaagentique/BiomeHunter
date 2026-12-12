from contextlib import closing
import json
from pathlib import Path
import sqlite3
from .biomes import DEFAULT_BIOME

SCHEMA = """
CREATE TABLE runs(id INTEGER PRIMARY KEY, config TEXT NOT NULL, state TEXT NOT NULL,
 cursor TEXT NOT NULL, completed INTEGER DEFAULT 0, queries INTEGER DEFAULT 0, wall REAL DEFAULT 0,
 cpu REAL DEFAULT 0, error TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE scans(id INTEGER PRIMARY KEY, run INTEGER REFERENCES runs(id) ON DELETE CASCADE,
 idx TEXT, seed TEXT, sx INTEGER, sz INTEGER, stage INTEGER DEFAULT 0, status TEXT DEFAULT 'partial',
 UNIQUE(run,idx));
CREATE TABLE tiles(scan INTEGER REFERENCES scans(id) ON DELETE CASCADE, stage INTEGER,
 tx INTEGER,tz INTEGER, data BLOB, queries INTEGER, PRIMARY KEY(scan,stage,tx,tz));
CREATE TABLE stages(scan INTEGER REFERENCES scans(id) ON DELETE CASCADE, stage INTEGER, points TEXT,
 PRIMARY KEY(scan,stage));
CREATE TABLE records(id INTEGER PRIMARY KEY, scan INTEGER REFERENCES scans(id) ON DELETE CASCADE,
 geometry TEXT NOT NULL, area INTEGER, stage INTEGER, status TEXT DEFAULT 'estimated',
 evidence TEXT, exact_area INTEGER, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX ranks ON records(area DESC);
CREATE INDEX scans_state ON scans(run,status);
"""


def connect(path):
    c = sqlite3.connect(path, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    # In WAL mode, NORMAL skips the fsync on every commit but keeps the database consistent.
    # A power cut can only lose the last few tiles, which a resumed search samples again.
    c.execute("PRAGMA synchronous=NORMAL")
    return c


def initialize(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(path)) as db, db:
        db.execute("PRAGMA journal_mode=WAL")
        v = db.execute("PRAGMA user_version").fetchone()[0]
        if v == 0:
            db.executescript("BEGIN;\n"+SCHEMA+"\nPRAGMA user_version=1;\nCOMMIT;")
            v = 1
        if v == 1:
            db.executescript(
                "BEGIN; CREATE INDEX IF NOT EXISTS exact_ranks ON records(exact_area DESC); PRAGMA user_version=2; COMMIT;")
        elif v != 2:
            if v != 3:
                raise RuntimeError("Unsupported database schema")
        if v < 3:
            db.executescript("""BEGIN;
                CREATE TABLE verification_pins(record INTEGER PRIMARY KEY REFERENCES records(id) ON DELETE CASCADE);
                ALTER TABLE runs ADD COLUMN updated TEXT;
                CREATE TRIGGER run_timestamp AFTER UPDATE OF state,cursor ON runs BEGIN
                     UPDATE runs SET updated=CURRENT_TIMESTAMP WHERE id=NEW.id;
                END;
                PRAGMA user_version=3;
                COMMIT;""")
        db.execute("DELETE FROM verification_pins")
        # Older scans stored only desert masks from the surface sampler.
        db.execute("""UPDATE runs SET config=json_set(config,'$.biome',?,'$.y',NULL)
                   WHERE json_type(config,'$.biome') IS NULL""", (DEFAULT_BIOME,))
        db.execute("UPDATE runs SET state='paused' WHERE state='running'")


def one(db, sql, *params):
    r = db.execute(sql, params).fetchone()
    return dict(r) if r else None


def records(db, biome=None, y=None):
    result = []
    for row in db.execute("""SELECT r.*,s.seed,s.sx,s.sz,s.run,u.config FROM records r JOIN scans s
        ON s.id=r.scan JOIN runs u ON u.id=s.run
        WHERE (? IS NULL OR (json_extract(u.config,'$.biome')=? AND json_extract(u.config,'$.y') IS ?))
        ORDER BY r.area DESC,r.id LIMIT 10000""", (biome, biome, y)):
        item = dict(row)
        for k in ("geometry", "config", "evidence"):
            if item[k]:
                item[k] = json.loads(item[k])
        result.append(item)
    return result
