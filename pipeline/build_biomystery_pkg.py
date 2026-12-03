#!/usr/bin/env python3
"""Assemble the hardened BioMysteryBench variants into a publishable dataset tree.

Layout mirrors the main hardened dataset:

  <pkg>/tasks/biomysterybench/<pid>-hard/
  <pkg>/tasks/biomysterybench/<pid>-adversarial/
  <pkg>/manifest.jsonl
  <pkg>/verification_report.json
  <pkg>/README.md
"""
from __future__ import annotations

import csv
import hashlib
import json
import shutil
from pathlib import Path

BASE = Path("/Users/max/codebase/rsi/hardened-bio-bench")
SRC = BASE / "_src" / "biomystery"
WRAPPED = BASE / "_wrapped" / "biomystery"
PKG = BASE / "_pkg_biomystery"
GROUP = "biomysterybench"


def tree_hash(path: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(p for p in path.rglob("*") if p.is_file()):
        h.update(str(f.relative_to(path)).encode())
        h.update(hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()


def main() -> None:
    rows = {r["id"]: r for r in csv.DictReader((SRC / "problems.csv").open())}
    tasks = PKG / "tasks" / GROUP
    if PKG.exists():
        shutil.rmtree(PKG)
    tasks.mkdir(parents=True)

    manifest, checks = [], []
    for d in sorted((WRAPPED / "_hardened").iterdir()):
        pid, level = d.name.rsplit("-", 1)
        dst = tasks / d.name
        shutil.copytree(d, dst)
        meta = json.loads((dst / "HARDENING.json").read_text())
        base = WRAPPED / pid
        before = (base / "instruction.md").stat().st_size
        after = (dst / "instruction.md").stat().st_size
        rubric_up = rows[pid]["answer_rubric"].strip() + "\n"
        rubric_ok = (dst / "tests" / "rubric.txt").read_text() == rubric_up
        tests_same = tree_hash(dst / "tests") == tree_hash(base / "tests")
        rec = {
            "source": "biomysterybench",
            "source_task": pid,
            "variant": level,
            "path": f"tasks/{GROUP}/{d.name}",
            "level": level,
            "prompt_chars_before": before,
            "prompt_chars_after": after,
            "coverage": meta.get("coverage"),
            "decoys": len(meta.get("decoys", [])),
            "human_solvable": rows[pid]["human_solvable"],
            "data_bytes": sum(f.stat().st_size for f in (dst / "environment" / "data").rglob("*") if f.is_file()),
        }
        manifest.append(rec)
        checks.append({"task": d.name, "rubric_verbatim": rubric_ok, "tests_unchanged": tests_same})

    with (PKG / "manifest.jsonl").open("w") as f:
        for r in manifest:
            f.write(json.dumps(r) + "\n")

    report = {
        "variants": len(manifest),
        "problems": len({r["source_task"] for r in manifest}),
        "rubric_verbatim_failures": [c["task"] for c in checks if not c["rubric_verbatim"]],
        "tests_tree_changed": [c["task"] for c in checks if not c["tests_unchanged"]],
        "coverage_min": min(r["coverage"] for r in manifest),
        "prompt_inflation_avg": round(
            sum(r["prompt_chars_after"] / r["prompt_chars_before"] for r in manifest) / len(manifest), 2
        ),
        "with_decoys": sum(1 for r in manifest if r["decoys"]),
        "total_data_gb": round(sum(r["data_bytes"] for r in manifest) / 1e9, 2),
    }
    (PKG / "verification_report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
