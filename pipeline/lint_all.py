#!/usr/bin/env python3
"""Lint each hardened variant and its upstream task separately, then diff.

A variant is accepted only if the set of lint findings (message codes) is a
subset of the findings on the unmodified upstream task. Since tests/ and
solution/ are byte-identical, any new finding would have to come from the
rewritten prompt or the added decoys.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

BASE = Path("/Users/max/codebase/rsi/hardened-bio-bench")
OUT = BASE / "dataset"
CWD = Path("/Users/max/codebase/rsi")

CODE_RE = re.compile(r"\[([a-z\-]+)\]")


def lint_one(path: Path) -> set[str]:
    try:
        p = subprocess.run(
            ["harbor", "lint", str(path.relative_to(CWD))],
            capture_output=True, text=True, timeout=180, cwd=CWD,
        )
    except subprocess.TimeoutExpired:
        return {"timeout"}
    out = set()
    for line in (p.stdout + p.stderr).splitlines():
        s = line.strip()
        if not s or s.startswith("Usage:") or "Try '" in s:
            continue
        m = CODE_RE.search(s)
        msg = s.split("]", 1)[-1].strip()
        out.add(f"{m.group(1) if m else 'x'}|{msg}")
    return out


def main() -> None:
    man = [json.loads(l) for l in (OUT / "manifest.jsonl").read_text().splitlines()]
    src_cache: dict[str, set[str]] = {}
    introduced, clean, preexisting = [], 0, 0

    for i, m in enumerate(man, 1):
        v = OUT / m["path"]
        s = Path(m["source_path"])
        if str(s) not in src_cache:
            src_cache[str(s)] = lint_one(s)
        sf = src_cache[str(s)]
        vf = lint_one(v)
        new = vf - sf
        preexisting += len(vf & sf)
        if not vf:
            clean += 1
        if new:
            introduced.append({"variant": m["path"], "new": sorted(new)[:3]})
        if i % 100 == 0:
            print(f"  {i}/{len(man)} checked, introduced so far {len(introduced)}",
                  flush=True)

    report = {
        "variants": len(man),
        "variants_clean": clean,
        "findings_shared_with_upstream": preexisting,
        "variants_with_new_findings": len(introduced),
        "new_findings": introduced,
    }
    (OUT / "lint_report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps({k: v for k, v in report.items() if k != "new_findings"}, indent=2))
    for x in introduced[:12]:
        print(" ", x["variant"], "|", x["new"][0][:110])


if __name__ == "__main__":
    sys.exit(main())
