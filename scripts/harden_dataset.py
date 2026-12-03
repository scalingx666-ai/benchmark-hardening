#!/usr/bin/env python3
"""Re-harden a whole Harbor task tree, per task, from the upstream originals.

Reads manifest.jsonl, locates each variant's upstream instruction.md, applies the
skill's planner at the variant's tier, and overwrites only that variant's
instruction.md. tests/, solution/ and environment/ are never opened for writing.

    python3 harden_dataset.py --dataset <dir> --report report.json [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine import check, harden  # noqa: E402

BASE = Path(os.environ.get("HARDEN_BASE",
                           "/Users/max/codebase/rsi/hardened-bio-bench"))


def upstream_path(row: dict, base: Path) -> Path | None:
    src = row["source"]
    if src == "frontierdrugbench":
        return base / "_src" / "frontierdrugbench" / "tasks" / row["source_task"] / "instruction.md"
    if src == "biomysterybench":
        return base / "_wrapped" / "biomystery" / row["source_task"] / "instruction.md"
    sp = row.get("source_path")
    return Path(sp) / "instruction.md" if sp else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=str(BASE), help="workspace holding _src/ and _wrapped/")
    ap.add_argument("--dataset", default="")
    ap.add_argument("--report", default="v2_report.json")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    ds = Path(a.dataset or Path(a.base) / "dataset")
    rows = [json.loads(line) for line in (ds / "manifest.jsonl").open()]
    out_rows, problems, op_counter = [], [], Counter()

    for row in rows:
        up = upstream_path(row, Path(a.base))
        target = ds / row["path"] / "instruction.md"
        if not up or not up.exists():
            problems.append({"task": row["path"], "problem": "upstream instruction.md not found"})
            continue
        before = up.read_text()
        level = row.get("level") or row.get("variant", "hard")
        after, ops = harden(before, level, f"{row['source']}:{row['source_task']}")
        bad = check(before, after)
        if bad:
            problems.append({"task": row["path"], "problem": "; ".join(bad)})
            continue
        if not a.dry_run:
            target.write_text(after)
        for o in ops:
            op_counter[o.split("(")[0]] += 1
        out_rows.append({
            "path": row["path"],
            "level": level,
            "prompt_chars_before": len(before),
            "prompt_chars_after": len(after),
            "ops": ops,
        })

    Path(a.report).write_text(json.dumps({"rows": out_rows, "problems": problems}, indent=1))
    print(f"rewritten {len(out_rows)}/{len(rows)}  problems {len(problems)}")
    print("operators:", dict(op_counter))
    if problems:
        print("first problems:", problems[:3])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
