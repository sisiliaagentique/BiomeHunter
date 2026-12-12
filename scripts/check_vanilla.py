"""Replay official-world fixtures after personal EULA acceptance. Output is temporary."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
from verifier.verify import verify
from scripts.build import ROOT
from backend.biomes import DEFAULT_BIOME


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--accept-eula", action="store_true", required=True)
    args = p.parse_args()
    cases = json.loads((ROOT/"tests/fixtures/vanilla.json").read_text())
    scratch = ROOT/"data"
    scratch.mkdir(exist_ok=True)
    for case in cases:
        with tempfile.TemporaryDirectory(dir=scratch) as d:
            evidence = verify(int(case["seed"]), case["point"], case.get("radius", 6000), case["side"],
                              Path(d), ROOT/".cache/mojang", args.accept_eula,
                              biome=case.get("biome", DEFAULT_BIOME), y=case.get("y"))
            digest = hashlib.sha256(json.dumps(evidence["samples"], separators=(",", ":")).encode()).hexdigest()
            if digest != case["sample_digest"] or evidence["spawn"] != case["spawn"] or evidence["status"] != case["status"] or evidence["exact_area"] != case.get("exact_area"):
                raise RuntimeError(f"Vanilla fixture mismatch at {case['point']}")
            print(case["seed"], case["point"], case["queries"], case["status"], flush=True)


if __name__ == "__main__":
    main()
