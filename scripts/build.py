"""Build the native sampler with GCC/OpenMP. Verify cached or downloaded upstream files."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
# Writable files (database, worlds, downloads) sit next to BiomeHunter.exe when packaged;
# ROOT is then the read-only folder the executable unpacks.
HOME = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else ROOT
PIN = json.loads((ROOT / "engine/upstream.json").read_text())
LIB = {"Windows": "hunter_v5.dll", "Darwin": "libhunter_v5.dylib", "Linux": "libhunter_v5.so"}


def build(source=None, out=None):
    cc = os.environ.get("CC", "gcc")
    if not shutil.which(cc):
        raise SystemExit("Install GCC with OpenMP (Windows: MSYS2 UCRT64 GCC) and add its bin directory to PATH.")
    base = source or ROOT / ".cache/cubiomes" / PIN["commit"]
    for name, digest in PIN["blobs"].items():
        path = base / name
        if not path.exists():
            if source:
                raise SystemExit(f"Missing upstream file {path}")
            url = f"https://raw.githubusercontent.com/Cubitect/cubiomes/{PIN['commit']}/{name}"
            raw = urllib.request.urlopen(url, timeout=60).read()
        else:
            raw = path.read_bytes()
        if hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest() != digest:
            raise SystemExit(f"Unexpected Cubiomes blob: {name}")
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
    out = Path(out or ROOT / "build")
    out.mkdir(parents=True, exist_ok=True)
    lib = out / LIB[platform.system()]
    # -march=native tunes the DLL for this CPU; -ffp-contract=off keeps the results bit-identical.
    native = [] if os.environ.get("BIOMEHUNTER_PORTABLE") else ["-march=native"]
    cmd = [cc, "-std=c11", "-O3", *native, "-fwrapv", "-ffp-contract=off", "-fopenmp", "-shared", "-I", str(base)]
    if os.name != "nt":
        cmd.append("-fPIC")
    units = ["biomes", "biomenoise", "finders", "generator", "layers", "noise", "util", "quadbase"]
    subprocess.run([*cmd, str(ROOT / "engine/sampler.c"), *(str(base / (n+".c"))
                   for n in units), "-lm", "-o", str(lib)], check=True)
    if os.name == "nt":
        for name in ("libgomp-1.dll", "libwinpthread-1.dll", "libgcc_s_seh-1.dll", "libdl.dll"):
            path = Path(subprocess.check_output([cc, "-print-file-name=" + name], text=True).strip())
            if not path.is_file():
                path = Path(shutil.which(cc)).parent / name
            target = out / name
            # A running server keeps these DLLs locked; skip identical copies.
            if path.is_file() and not (target.is_file() and target.read_bytes() == path.read_bytes()):
                shutil.copyfile(path, target)
    print(lib)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--source", type=Path, help="offline checkout of exact pinned Cubiomes")
    build(p.parse_args().source)
