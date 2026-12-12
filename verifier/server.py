"""Lifecycle of an isolated official server. No player saves or RCON are accessed."""
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import threading
import time
import urllib.request
from zipfile import ZipFile

SHA1 = "59353fb40c36d304f2035d51e7d6e6baa98dc05c"
SIZE = 51627615
MANIFEST = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"


def official_jar(cache):
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / "server-1.21.1.jar"
    env = os.getenv("BIOMEHUNTER_SERVER")
    sources = ([Path(env)] if env else []) + [target, Path.home() /
                                              ".gradle/caches/fabric-loom/1.21.1/minecraft-server.jar"]
    for path in sources:
        if path.is_file():
            with path.open("rb") as source:
                digest = hashlib.file_digest(source, "sha1").hexdigest()
            if path.stat().st_size != SIZE or digest != SHA1:
                raise ValueError(f"Incorrect official server checksum: {path.name}")
            return path.resolve()
    with urllib.request.urlopen(MANIFEST, timeout=30) as f:
        version = next(v for v in json.load(f)["versions"] if v["id"] == "1.21.1")
    with urllib.request.urlopen(version["url"], timeout=30) as f:
        metadata = f.read()
    if hashlib.sha1(metadata).hexdigest() != version["sha1"]:
        raise ValueError("Invalid version metadata")
    spec = json.loads(metadata)["downloads"]["server"]
    if spec["sha1"] != SHA1 or spec["size"] != SIZE:
        raise ValueError("Unexpected server version")
    with urllib.request.urlopen(spec["url"], timeout=60) as f:
        data = f.read(SIZE+1)
    if len(data) != SIZE or hashlib.sha1(data).hexdigest() != SHA1:
        raise ValueError("Invalid server download")
    temp = target.with_suffix(".part")
    temp.write_bytes(data)
    temp.replace(target)
    return target


class Server:
    def __init__(self, base, jar, seed, accepted, cancel, disk_mb=1024, heap_mb=1024):
        if accepted is not True:
            raise PermissionError("Minecraft EULA acceptance required for this verification.")
        self.base, self.jar, self.seed = base, jar, seed
        self.cancel, self.disk_mb, self.heap_mb = cancel, disk_mb, heap_mb
        self.lines = queue.Queue()
        self.checked = 0
        self.proc = None

    def __enter__(self):
        self.base.mkdir(parents=True, exist_ok=True)
        version = subprocess.run(["java", "-version"], capture_output=True, text=True)
        if not re.search(r'version "21[."]', version.stderr + version.stdout):
            raise RuntimeError("Java 21 must be on PATH")
        (self.base / "eula.txt").write_text("eula=true\n", encoding="ascii")
        (self.base / "server.properties").write_text(
            f"level-seed={self.seed}\nlevel-name=world\nlevel-type=minecraft\\:normal\n"
            "server-ip=127.0.0.1\nserver-port=0\nenable-rcon=false\nenable-query=false\n"
            "view-distance=2\nsimulation-distance=3\nmax-players=1\nsync-chunk-writes=true\n"
            "spawn-protection=0\n", encoding="ascii")
        self.proc = subprocess.Popen(["java", f"-Xmx{self.heap_mb}M", "-Xms256M", "-XX:ActiveProcessorCount=4",
                                      "-jar", str(self.jar), "nogui"], cwd=self.base, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                     encoding="utf-8", errors="replace", bufsize=1)

        def reader():
            with (self.base/"console.log").open("a", encoding="utf-8") as log:
                for line in self.proc.stdout:
                    log.write(line)
                    self.lines.put(line.rstrip())
            self.lines.put(None)
        self.reader = threading.Thread(target=reader, daemon=True)
        self.reader.start()
        try:
            self.until(lambda line: 'Done (' in line and 'For help' in line, 180)
        except BaseException:
            self.close()
            raise
        return self

    def check(self):
        if self.cancel.is_set():
            raise InterruptedError("Verification cancelled")
        if time.monotonic() - self.checked > 2:
            self.checked = time.monotonic()
            size = sum(p.stat().st_size for p in self.base.rglob("*") if p.is_file())
            if size > self.disk_mb * 1024**2:
                raise RuntimeError("Verification disk budget reached")

    def send(self, command):
        self.proc.stdin.write(command + "\n")
        self.proc.stdin.flush()

    def until(self, condition, timeout):
        end = time.monotonic()+timeout
        last = ""
        while time.monotonic() < end:
            self.check()
            try:
                line = self.lines.get(timeout=0.25)
            except queue.Empty:
                continue
            if line is None:
                raise RuntimeError("Vanilla exited: " + last)
            last = line
            if condition(line):
                return line
        raise TimeoutError("Vanilla timed out: " + last)

    def load(self, bounds, dimension="minecraft:overworld"):
        x0, z0, x1, z1 = bounds
        self.send(f"execute in {dimension} run forceload add {x0} {z0} {x1} {z1}")
        deadline = time.monotonic()+90
        chunks = [(x, z) for z in range(z0//16, z1//16+1) for x in range(x0//16, x1//16+1)]
        pending = set(chunks)
        while pending:
            if time.monotonic() > deadline:
                raise TimeoutError("Chunks not ready")
            for x, z in sorted(pending):
                self.send(f"execute in {dimension} if loaded {x*16} 64 {z*16} run say BH_READY_{x}_{z}")
            self.send("say BH_BATCH_END")

            def check(line):
                m = re.search(r'\[Server\] BH_READY_(-?\d+)_(-?\d+)$', line)
                if m:
                    pending.discard(tuple(map(int, m.groups())))
                return line.endswith("[Server] BH_BATCH_END")
            self.until(check, 15)
            if pending:
                time.sleep(.25)

    def close(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.send("stop")
                self.proc.wait(timeout=45)
            except (OSError, subprocess.TimeoutExpired):
                self.proc.kill()
                self.proc.wait()
                raise RuntimeError("Vanilla did not shut down cleanly")
        if self.proc:
            self.reader.join(timeout=3)
            self.proc.stdin.close()
            self.proc.stdout.close()
            if self.proc.returncode:
                raise RuntimeError(f"Vanilla exit code {self.proc.returncode}")

    def __exit__(self, *_):
        self.close()
