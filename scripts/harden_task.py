#!/usr/bin/env python3
"""Harden one task's instruction.md. See ../SKILL.md for the operator rules."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine import analyse, check, harden  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True, help="upstream instruction.md")
    ap.add_argument("--out", required=True, help="where to write the hardened prompt")
    ap.add_argument("--level", default="hard", choices=("hard", "adversarial"))
    ap.add_argument("--id", default="", help="task id, used as the perturbation seed")
    ap.add_argument("--force", action="store_true", help="write even if a check fails")
    a = ap.parse_args()

    before = Path(a.source).read_text()
    after, ops = harden(before, a.level, a.id or Path(a.source).parent.name)
    problems = check(before, after)
    if problems and not a.force:
        print(json.dumps({"written": False, "ops": ops, "problems": problems}, indent=1))
        return 1
    Path(a.out).write_text(after)
    print(json.dumps({
        "written": True,
        "ops": ops,
        "chars_before": len(before),
        "chars_after": len(after),
        "blocks": len(analyse(before).blocks),
    }, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
