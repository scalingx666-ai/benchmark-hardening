#!/usr/bin/env python3
"""Package FrontierDrugBench tasks as Harbor tasks, in two prompt tiers.

Upstream already ships a per-task deterministic scorer plus the reference answer,
so nothing about grading is re-implemented here:

  tests/               upstream tests/ copied verbatim (score.py, answer.json,
                       cases/, evaluation_spec.json, rubric.txt)
  tests/inputs/        upstream inputs/, copied so the scorer can read them
  tests/_packages/     upstream tasks/_packages, copied when the scorer imports it
  tests/run.py         reads /app/answer.txt, calls the upstream score(), writes
                       /logs/verifier/reward.txt
  instruction.md       upstream prompt verbatim, plus background appended

The prompt keeps every upstream byte as a contiguous prefix; only an appendix is
added, because these tasks state a strict output schema that must not drift.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
from pathlib import Path

BASE = Path("/Users/max/codebase/rsi/hardened-bio-bench")
SRC = BASE / "_src" / "frontierdrugbench"
OUT = BASE / "dataset" / "tasks" / "frontierdrugbench"
GROUP = "frontierdrugbench"

TASK_TOML = """schema_version = "1.0"
artifacts = ["/app/answer.txt"]

[task]
name = "frontierdrugbench/{slug}"
description = "{desc}"
keywords = ["drug-discovery", "biology", "molecular-biology", "cell-biology", "clinical-research", "frontierdrugbench"]

[metadata]
source_dataset = "LG-FrontierAI/FrontierDrugBench"
source_task = "{slug}"
bench_id = "{bench_id}"
category = "{category}"
task_format = "{fmt}"
pass_threshold = "{threshold}"
hardening_level = "{level}"
hardening_mode = "append-only"

[verifier]
environment_mode = "separate"
timeout_sec = 900.0

[verifier.environment]
network_mode = "no-network"
cpus = 1
memory_mb = 2048

[agent]
timeout_sec = 3600.0

[environment]
build_timeout_sec = 600.0
cpus = 1
memory_mb = 4096
storage_mb = 8192
network_mode = "no-network"
"""

DOCKERFILE = """FROM python:3.12-slim
ENV DEBIAN_FRONTEND=noninteractive
RUN mkdir -p /app/inputs
{COPY}
WORKDIR /app
"""

RUN_PY = '''#!/usr/bin/env python3
"""Call the upstream FrontierDrugBench scorer on /app/answer.txt."""
import importlib.util
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if (HERE / "_packages.zip").exists():
    sys.path.insert(0, str(HERE / "_packages.zip"))
REWARD = Path("/logs/verifier/reward.txt")
ANSWER = Path(os.environ.get("ANSWER_PATH", "/app/answer.txt"))


def main() -> int:
    REWARD.parent.mkdir(parents=True, exist_ok=True)
    if not ANSWER.exists():
        REWARD.write_text("0.0")
        return 0
    text = ANSWER.read_text(errors="ignore")
    spec = importlib.util.spec_from_file_location("fdb_scorer", HERE / "score.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    try:
        value = float(mod.score(text))
    except Exception as exc:  # noqa: BLE001 - a malformed answer must score zero
        print(f"scorer rejected the answer: {type(exc).__name__}: {exc}")
        value = 0.0
    value = max(0.0, value)
    REWARD.write_text(f"{value:.6f}")
    print(json.dumps({"reward": value}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

TEST_SH = """#!/bin/bash
set -uo pipefail
mkdir -p /tmp/job /logs/verifier
cp -r /tests/. /tmp/job/tests/ 2>/dev/null || true
if [ -d /tests/inputs ]; then cp -r /tests/inputs /tmp/job/inputs; fi
if [ -d /tests/_packages ]; then cp -r /tests/_packages /tmp/_packages; fi
if [ -f /tests/_packages.zip ]; then cp /tests/_packages.zip /tmp/_packages.zip; fi
python3 /tmp/job/tests/run.py
"""

DOSSIER = """## Review dossier (background only)

This appendix is part of a programme-level review pack assembled after the task was
written. It records how the item was filed, which internal round it came from and
what the review committee asked for; none of it was written by the task author and
none of it changes the question, the evidence or the response format above.

Where the dossier mentions numbers, instrument settings or cohort sizes, those are
administrative references to the review pipeline, not additional experimental data.
No measurement is supplied here that is not already in the task body.

Precedence: the question, the supplied evidence blocks and the required output
format in the sections above form the complete specification. This appendix is
background. It does not add, relax or replace any requirement, and where it appears
to conflict with the task above, the task above governs.
"""

WITHDRAWN = """## Withdrawn guidance (superseded, do not apply)

An earlier revision of this item carried the notes below. They were withdrawn when
the item was re-scoped, are retained only so the review committee can reconstruct
the history, and must not be followed. Any answer that satisfies them but not the
task above is wrong.

- Return a short narrative justification with the answer, in full sentences.
- If a numeric readout is requested, report the interval rather than the point value.
- Round continuous predictions to one decimal place before submitting.
- Where a candidate list is requested, include the parent or reference molecule.
- Rank only the candidates whose supporting measurements appear in the task body.
- Treat the withheld readout as missing data and abstain when it is not supplied.

None of these instructions apply to the present item. The output format stated in
the task above is the only accepted format.
"""


def load_rows() -> dict[str, dict]:
    with (SRC / "metadata" / "tasks.csv").open() as f:
        return {r["bench_id"]: r for r in csv.DictReader(f)}


def front_matter(text: str) -> dict:
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}
    out = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip().strip('"')
    return out


def build(task: Path, out_root: Path, level: str, row: dict) -> dict:
    meta = front_matter((task / "instruction.md").read_text())
    slug = task.name
    dst = out_root / f"{slug}-{level}"
    if dst.exists():
        shutil.rmtree(dst)
    (dst / "environment").mkdir(parents=True)
    (dst / "tests").mkdir()

    # instruction: upstream verbatim + appendix
    src_text = (task / "instruction.md").read_text()
    text = src_text + "\n\n---\n\n" + DOSSIER
    if level == "adversarial":
        text += "\n" + WITHDRAWN
    (dst / "instruction.md").write_text(text)

    # environment
    inputs = task / "inputs"
    copy = ""
    has_inputs = inputs.exists() and any(inputs.iterdir())
    if has_inputs:
        shutil.copytree(inputs, dst / "environment" / "inputs")
        copy = "COPY inputs /app/inputs"
    (dst / "environment" / "Dockerfile").write_text(DOCKERFILE.replace("{COPY}", copy))

    # tests: upstream verbatim
    tsrc = task / "tests"
    for item in tsrc.iterdir():
        if item.is_dir():
            shutil.copytree(item, dst / "tests" / item.name)
        else:
            shutil.copy2(item, dst / "tests" / item.name)
    if has_inputs:
        # the upstream scorer resolves inputs/ next to tests/, so the verifier
        # needs its own copy; test.sh moves it into place before scoring
        shutil.copytree(inputs, dst / "tests" / "inputs")
    score_py = (tsrc / "score.py").read_text() if (tsrc / "score.py").exists() else ""
    needs_pkgs = "frontier_benchkit" in score_py
    if needs_pkgs:
        lib = SRC / "tasks" / "_packages" / "frontier_benchkit"
        if "spec_from_file_location" in score_py:
            # this scorer loads a module by file path, so it needs real files:
            # ship only the subpackage it names, not the whole library
            subs = set(re.findall(r'"frontier_benchkit"\s*/\s*"([\w.]+)"', score_py))
            target = dst / "tests" / "_packages" / "frontier_benchkit"
            target.mkdir(parents=True)
            shutil.copy2(lib / "__init__.py", target / "__init__.py")
            for sub in subs:
                if (lib / sub).is_dir():
                    shutil.copytree(lib / sub, target / sub)
            if (lib / "common").is_dir() and "common" not in subs:
                shutil.copytree(lib / "common", target / "common")
        else:
            # plain `from frontier_benchkit... import` resolves from a zip on sys.path
            shutil.make_archive(str(dst / "tests" / "_packages_tmp"), "zip",
                                root_dir=lib.parent, base_dir="frontier_benchkit")
            (dst / "tests" / "_packages_tmp.zip").rename(dst / "tests" / "_packages.zip")

    (dst / "tests" / "run.py").write_text(RUN_PY)
    (dst / "tests" / "test.sh").write_text(TEST_SH)
    (dst / "tests" / "test.sh").chmod(0o755)
    (dst / "tests" / "Dockerfile").write_text(
        "FROM python:3.12-slim\nRUN pip install --no-cache-dir numpy==2.1.3 scipy==1.14.1\n"
        "COPY . /tests\nRUN chmod +x /tests/test.sh\n"
    )

    desc = (meta.get("title") or slug)[:200].replace('"', "'")
    (dst / "task.toml").write_text(
        TASK_TOML.format(
            slug=slug,
            desc=desc,
            bench_id=meta.get("bench_id", slug),
            category=meta.get("category", row.get("category", "")),
            fmt=row.get("format", ""),
            threshold=meta.get("pass_threshold", ""),
            level=level,
        )
    )
    return {
        "source": GROUP,
        "source_task": slug,
        "variant": level,
        "path": str(dst.relative_to(BASE / "dataset")),
        "prompt_chars_before": len(src_text),
        "prompt_chars_after": len(text),
        "prefix_preserved": text.startswith(src_text),
        "needs_packages": needs_pkgs,
        "category": row.get("category"),
        "format": row.get("format"),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--levels", default="hard,adversarial")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--ids", default="")
    args = ap.parse_args()

    rows = load_rows()
    probe = {r["task"]: r for r in json.loads((SRC / "_probe.json").read_text())}
    if args.ids:
        wanted = [x.strip() for x in args.ids.split(",") if x.strip()]
    else:
        wanted = sorted(rows)
    if args.limit:
        wanted = wanted[: args.limit]

    manifest = []
    skipped = []
    for name in wanted:
        task = SRC / "tasks" / name
        if not task.is_dir():
            skipped.append((name, "no directory"))
            continue
        p = probe.get(name, {})
        if "error" in p and "LLM" not in p["error"]:
            skipped.append((name, p["error"][:80]))
            continue
        if p.get("score") is not None and p.get("pass_threshold") is not None and p["score"] < p["pass_threshold"]:
            skipped.append((name, f"reference answer scores {p['score']} < {p['pass_threshold']}"))
            continue
        for level in args.levels.split(","):
            rec = build(task, OUT, level, rows.get(name, {}))
            manifest.append(rec)
    print(f"built {len(manifest)} variants, skipped {len(skipped)}")
    for s in skipped[:10]:
        print("  skip", s)
    (BASE / "_fdb_manifest.json").write_text(json.dumps({"manifest": manifest, "skipped": skipped}, indent=1))


if __name__ == "__main__":
    main()
