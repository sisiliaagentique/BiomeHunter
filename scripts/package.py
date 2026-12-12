"""Build BiomeHunter.exe: one file with Python, the engine and the dashboard.

Usage: python -m scripts.package   (needs `pip install pyinstaller`)

The engine is compiled for any x86-64 CPU so the file runs on other PCs; the GPU
kernel is compiled by the graphics driver at start-up as usual. The database,
verified worlds and Mojang downloads go next to the .exe, so copying the .exe into
this folder keeps the existing searches.
"""
import os
import shutil
import subprocess
import sys
from scripts.build import ROOT, build


def main():
    stage = ROOT / ".cache/package"
    shutil.rmtree(stage, ignore_errors=True)
    os.environ["BIOMEHUNTER_PORTABLE"] = "1"
    build(out=stage / "build")
    sep = os.pathsep
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--console",
           "--name", "BiomeHunter", "--distpath", str(ROOT / "dist"),
           "--workpath", str(stage / "work"), "--specpath", str(stage)]
    for source, folder in (("frontend", "frontend"), ("engine/gpu.cl", "engine"), ("engine/upstream.json", "engine")):
        cmd += ["--add-data", f"{ROOT / source}{sep}{folder}"]
    for lib in sorted((stage / "build").iterdir()):
        cmd += ["--add-binary", f"{lib}{sep}build"]
    subprocess.run([*cmd, str(ROOT / "hunt.py")], check=True, cwd=ROOT)
    print(ROOT / "dist" / ("BiomeHunter.exe" if os.name == "nt" else "BiomeHunter"))


if __name__ == "__main__":
    main()
