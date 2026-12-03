#!/usr/bin/env python3
"""Verify packaged FrontierDrugBench variants without Docker.

Every variant is checked in a fresh interpreter: tests/ is copied into a scratch
job directory exactly as tests/test.sh lays it out, the upstream scorer is
imported from there, and the package's own reference answer is scored.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path("/Users/max/codebase/rsi/hardened-bio-bench")
ROOT = BASE / "dataset" / "tasks" / "frontierdrugbench"

CHILD = """
import importlib.util, json, sys
from pathlib import Path
job = Path(sys.argv[1])
nested = job / "tests" / "_packages.zip"
if nested.exists():
    sys.path.insert(0, str(nested))
spec = importlib.util.spec_from_file_location("sc", job / "tests" / "score.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
answer = json.loads((job / "tests" / "answer.json").read_text())["answer"]
tries = []
if isinstance(answer, str):
    tries.append(answer)
if isinstance(answer, list) and all(isinstance(x, str) for x in answer):
    tries.append(",".join(answer))
tries.append(json.dumps(answer))
best = None
err = ""
for payload in tries:
    try:
        v = float(mod.score(payload))
    except Exception as exc:
        err = "%s: %s" % (type(exc).__name__, exc)
        continue
    best = v if best is None else max(best, v)
    if best >= 1.0:
        break
print(json.dumps({"score": best, "error": "" if best is not None else err}))
"""


def check(name: str) -> dict:
    d = ROOT / name
    tmp = Path(tempfile.mkdtemp(prefix="fdbv_")) / "job"
    try:
        shutil.copytree(d / "tests", tmp / "tests")
        if (tmp / "tests" / "inputs").exists():
            shutil.copytree(tmp / "tests" / "inputs", tmp / "inputs")
        if (tmp / "tests" / "_packages").exists():
            shutil.copytree(tmp / "tests" / "_packages", tmp.parent / "_packages")
        proc = subprocess.run([sys.executable, "-c", CHILD, str(tmp)],
                              capture_output=True, text=True, timeout=180)
        out = (proc.stdout or "").strip().splitlines()
        res = json.loads(out[-1]) if out else {"score": None, "error": (proc.stderr or "")[-200:]}
    finally:
        shutil.rmtree(tmp.parent, ignore_errors=True)
    src = BASE / "_src" / "frontierdrugbench" / "tasks" / name.rsplit("-", 1)[0] / "instruction.md"
    text = (d / "instruction.md").read_text()
    res["prefix"] = text.startswith(src.read_text()) if src.exists() else None
    res["task"] = name
    return res


def main() -> None:
    names = sorted(p.name for p in ROOT.iterdir() if p.is_dir())
    rows = []
    for i, n in enumerate(names, 1):
        rows.append(check(n))
        if i % 200 == 0:
            print("  %d checked" % i, flush=True)
    ok = [r for r in rows if r.get("score") is not None]
    judge = [r for r in rows if r.get("score") is None and "LLM" in (r.get("error") or "")]
    low = [r for r in ok if r["score"] < 0.5]
    dead = [r for r in rows if r.get("score") is None and "LLM" not in (r.get("error") or "")]
    prefix_bad = [r for r in rows if r.get("prefix") is False]
    print("variants %d scored %d judge-required %d unscored %d"
          % (len(rows), len(ok), len(judge), len(dead)))
    print("score < 0.5: %d %s" % (len(low), [(r["task"], r["score"]) for r in low[:5]]))
    print("unscored: %d %s" % (len(dead), [(r["task"], (r["error"] or "")[:70]) for r in dead[:4]]))
    print("prefix violations: %d" % len(prefix_bad))
    (BASE / "_fdb_verify.json").write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
