#!/usr/bin/env python3
"""Build the hardened life-science Harbor dataset from every collected source."""

from __future__ import annotations

import json
import re
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from harden import harden_task  # noqa: E402

BASE = Path("/Users/max/codebase/rsi/hardened-bio-bench")
SRC = BASE / "_src"
OUT = BASE / "dataset"
TASKS = OUT / "tasks"

TB = Path("/Users/max/codebase/rsi/terminal-bench-science/tasks")


def has_tag(task_dir: Path, tag: str) -> bool:
    p = task_dir / "task.toml"
    if not p.exists():
        return False
    m = re.search(r"^tags\s*=\s*\[(.*?)\]", p.read_text(errors="ignore"), re.M | re.S)
    return bool(m and re.search(rf'"{re.escape(tag)}"', m.group(1)))


def bio_filter(task_dir: Path) -> bool:
    txt = (task_dir / "task.toml").read_text(errors="ignore").lower()
    kw = ["enzyme", "cell", "assay", "protein", "bio", "tissue", "blood", "serum",
          "kinetic", "inhibit", "microb", "gene", "clinical"]
    return any(k in txt for k in kw)


SOURCES = [
    # (label, root, predicate, levels)
    ("terminal-bench-science", TB, lambda d: "life-sciences" in d.parts, ["hard", "adv"]),
    ("scienceagentbench", SRC / "scienceagentbench_scienceagentbench",
     lambda d: has_tag(d, "Bioinformatics"), ["hard"]),
    ("drugtargetbench", SRC / "drugtargetbench_drugtargetbench", lambda d: True, ["hard", "adv"]),
    ("bioml-bench", SRC / "nextflow-frontier_bioml-bench", lambda d: True, ["hard", "adv"]),
    ("frontierbioml", SRC / "valenlabs_frontierbioml", lambda d: True, ["hard"]),
    ("medagentbench", SRC / "stanford_medagentbench", lambda d: True, ["hard"]),
    ("physician-bench", SRC / "josancamon19_physician-bench", lambda d: True, ["hard"]),
    ("scientific-data-analysis", SRC / "reactive-labs_scientific-data-analysis",
     bio_filter, ["hard"]),
]

SKIP_SOURCES = {
    "biopharma-bench": "LLM-judge verifier with a pinned prompt_sha256; rewriting the "
                       "prompt would invalidate the grader.",
    "labbench": "instruction.md is a 132-byte stub - the real prompt is generated at "
                "container startup from templates, so there is nothing safe to rewrite.",
}


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    TASKS.mkdir(parents=True)
    manifest = []
    failures = []
    t0 = time.time()

    for label, root, pred, levels in SOURCES:
        if not root.exists():
            failures.append({"source": label, "error": "root missing"})
            continue
        task_dirs = sorted({p.parent for p in root.rglob("task.toml")})
        picked = [d for d in task_dirs if pred(d)]
        print(f"[{label}] {len(picked)}/{len(task_dirs)} tasks selected", flush=True)
        for d in picked:
            for lv in levels:
                lvl = "hard" if lv == "hard" else "adversarial"
                suffix = "hard" if lv == "hard" else "adversarial"
                r = harden_task(d, TASKS / label, lvl, lv == "adv")
                if r.ok:
                    manifest.append({
                        "source": label,
                        "source_task": r.task,
                        "source_path": str(d),
                        "variant": f"{r.task}-{suffix}",
                        "path": str((TASKS / label / f"{r.task}-{suffix}").relative_to(OUT)),
                        "level": lvl,
                        "prompt_chars_before": r.meta["chars_before"],
                        "prompt_chars_after": r.meta["chars_after"],
                        "coverage": r.meta["coverage"],
                        "decoys": len(r.meta.get("decoys", [])),
                        "tests_digest": r.meta.get("tests_sha256"),
                    })
                else:
                    failures.append({"source": label, "task": str(d),
                                     "level": lvl, "errors": r.errors})
        print(f"[{label}] done, elapsed {time.time()-t0:.0f}s", flush=True)

    (OUT / "manifest.jsonl").write_text(
        "\n".join(json.dumps(m, ensure_ascii=False) for m in manifest) + "\n"
    )
    (OUT / "failures.json").write_text(json.dumps(failures, indent=2, ensure_ascii=False))
    print(f"\nbuilt {len(manifest)} variants, {len(failures)} failures, "
          f"{time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
