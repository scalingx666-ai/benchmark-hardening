#!/usr/bin/env python3
"""Survey candidate Harbor task directories and classify verifier type."""
import json
import re
import sys
from pathlib import Path

ROOTS = {
    "terminal-bench-science": Path("/Users/max/codebase/rsi/terminal-bench-science/tasks"),
    "scienceagentbench": Path("/Users/max/codebase/rsi/hardened-bio-bench/_src/scienceagentbench_scienceagentbench"),
    "bioml-bench": Path("/Users/max/codebase/rsi/hardened-bio-bench/_src/nextflow-frontier_bioml-bench"),
    "drugtargetbench": Path("/Users/max/codebase/rsi/hardened-bio-bench/_src/drugtargetbench_drugtargetbench"),
    "medagentbench": Path("/Users/max/codebase/rsi/hardened-bio-bench/_src/stanford_medagentbench"),
    "labbench": Path("/Users/max/codebase/rsi/hardened-bio-bench/_src/futurehouse_labbench"),
    "scientific-data-analysis": Path("/Users/max/codebase/rsi/hardened-bio-bench/_src/reactive-labs_scientific-data-analysis"),
    "physician-bench": Path("/Users/max/codebase/rsi/hardened-bio-bench/_src/josancamon19_physician-bench"),
    "frontierbioml": Path("/Users/max/codebase/rsi/hardened-bio-bench/_src/valenlabs_frontierbioml"),
    "biopharma-bench": Path("/Users/max/codebase/rsi/hardened-bio-bench/_src/biopharma-bench"),
}

BIO_HINT = re.compile(
    r"bio|genom|cell|rna|dna|protein|clinic|medic|patient|drug|omics|micro|neuro|"
    r"chip|seq|histol|patho|health|tumor|cancer|chem",
    re.I,
)


def classify(task: Path) -> dict:
    toml = (task / "task.toml")
    text = toml.read_text(errors="ignore") if toml.exists() else ""
    tests = task / "tests"
    tfiles = [p.name for p in tests.iterdir()] if tests.is_dir() else []
    judge = (
        (tests / "RUBRIC.json").exists()
        or "prompt_sha256" in text
        or "llm_judge" in text
        or "judge" in " ".join(tfiles)
    )
    env = task / "environment"
    has_data = env.is_dir() and any(
        p.is_dir() and p.name in ("data", "input", "workspace", "canonical", "world_files")
        for p in env.iterdir()
    )
    desc = re.search(r'^\s*description\s*=\s*"([^"]*)"', text, re.M)
    name = re.search(r'^\s*name\s*=\s*"([^"]*)"', text, re.M)
    return {
        "task": str(task),
        "name": name.group(1) if name else task.name,
        "slug": task.name,
        "has_instruction": (task / "instruction.md").exists(),
        "judge": judge,
        "tests_files": sorted(tfiles)[:8],
        "has_env_data": has_data,
        "description": (desc.group(1)[:160] if desc else ""),
    }


def main() -> None:
    out = []
    for src, root in ROOTS.items():
        if not root.exists():
            continue
        tasks = sorted({p.parent for p in root.rglob("task.toml")})
        for t in tasks:
            info = classify(t)
            info["source"] = src
            blobby = f"{info['name']} {info['description']}"
            info["bio_relevant"] = bool(BIO_HINT.search(blobby))
            out.append(info)
    json.dump(out, sys.stdout, indent=2)


if __name__ == "__main__":
    main()
