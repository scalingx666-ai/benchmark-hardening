#!/usr/bin/env python3
"""Wrap BioMysteryBench problems into Harbor tasks, then harden them.

Upstream gives, per problem: a natural-language question, an answer rubric, a set
of anonymised data files. There is no harness. This adapter supplies the harness
and keeps the rubric byte-identical:

  environment/data/   <- unzipped upstream data/<id>.zip
  instruction.md      <- upstream question, plus the mechanical "where to write"
                         convention the harness needs (no change to the question)
  tests/rubric.txt    <- upstream answer_rubric, verbatim
  tests/judge.py      <- scores answer.txt against rubric.txt with an LLM judge

No reference solution exists upstream, so these tasks have no oracle.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from harden import harden_task  # noqa: E402

BASE = Path("/Users/max/codebase/rsi/hardened-bio-bench")
SRC = BASE / "_src" / "biomystery"
REPO = "Anthropic/BioMysteryBench-full"
HF = "https://huggingface.co"

DOCKERFILE = """FROM python:3.12-slim
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \\
        bash ca-certificates curl unzip file less \\
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir numpy==2.1.3 pandas==2.2.3 scipy==1.14.1 \
        scikit-learn==1.5.2 matplotlib==3.9.2 biopython==1.84
WORKDIR /app
COPY data /app/data
RUN mkdir -p /app/output
"""

JUDGE = '''#!/usr/bin/env python3
"""Score /app/answer.txt against the upstream rubric, verbatim.

The rubric text is upstream's answer_rubric and must not be edited. The judge is
an OpenAI-compatible chat completion; set OPENAI_API_KEY (and optionally
OPENAI_BASE_URL). If no key is configured the verifier fails loudly rather than
guessing.
"""
import json
import os
import re
import sys
from pathlib import Path

RUBRIC = Path(__file__).with_name("rubric.txt").read_text()
ANSWER = Path("/app/answer.txt")

def main() -> int:
    if not ANSWER.exists():
        Path("/logs/verifier/reward.txt").write_text("0.0")
        return 0
    answer = ANSWER.read_text(errors="ignore")[:60000]
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        print("OPENAI_API_KEY is not set: cannot apply the rubric", file=sys.stderr)
        return 2
    from openai import OpenAI
    client = OpenAI(api_key=key, base_url=os.environ.get("OPENAI_BASE_URL") or None)
    prompt = (
        "You are grading a bioinformatics mystery answer against a rubric that was "
        "written by the benchmark authors. Apply the rubric exactly as written.\\n\\n"
        f"RUBRIC:\\n{RUBRIC}\\n\\nANSWER GIVEN BY THE MODEL:\\n{answer}\\n\\n"
        "Return only a JSON object: {\\"score\\": <float between 0 and 1>, "
        "\\"reason\\": <one sentence>}"
    )
    r = client.chat.completions.create(
        model=os.environ.get("JUDGE_MODEL", "gpt-4o-mini"),
        messages=[{"role": "user", "content": prompt}],
        temperature=0,
    )
    text = r.choices[0].message.content or ""
    m = re.search(r"\\{.*\\}", text, re.S)
    score = 0.0
    if m:
        try:
            score = float(json.loads(m.group(0)).get("score", 0.0))
        except Exception:
            score = 0.0
    Path("/logs/verifier/reward.txt").write_text(f"{max(0.0, min(1.0, score)):.4f}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
'''

TEST_SH = """#!/bin/bash
set -euo pipefail
python3 /tests/judge.py
"""

TASK_TOML = """schema_version = "1.0"
artifacts = ["/app/answer.txt"]

[task]
name = "biomystery/{pid}"
description = "{desc}"
keywords = ["bioinformatics", "mystery", "rubric", "biomysterybench"]

[metadata]
source_dataset = "Anthropic/BioMysteryBench-full"
source_problem = "{pid}"
human_solvable = "{hs}"

[verifier]
environment_mode = "separate"
timeout_sec = 1800.0

[verifier.environment]
network_mode = "public"
cpus = 2
memory_mb = 4096

[agent]
timeout_sec = 21600.0

[environment]
build_timeout_sec = 900.0
cpus = 4
memory_mb = 16384
storage_mb = 40960
network_mode = "public"
"""


def token() -> str:
    for line in Path.home().joinpath(".cache/huggingface/stored_tokens").read_text().splitlines():
        if line.startswith("hf_token"):
            return line.split("=", 1)[1].strip()
    return ""


def download(pid: str, dest: Path) -> Path | None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    url = f"{HF}/datasets/{REPO}/resolve/main/data/{pid}.zip"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token()}"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r, open(dest, "wb") as f:
            shutil.copyfileobj(r, f)
        return dest
    except Exception as e:
        print(f"  ! download failed for {pid}: {e}")
        return None


def build_one(row: dict, out_dir: Path, work: Path) -> bool:
    pid = row["id"]
    zpath = download(pid, work / f"{pid}.zip")
    if not zpath:
        return False
    task = out_dir / pid
    if task.exists():
        shutil.rmtree(task)
    data = task / "environment" / "data"
    data.mkdir(parents=True)
    try:
        with zipfile.ZipFile(zpath) as z:
            z.extractall(data)
    except Exception as e:
        print(f"  ! unzip failed for {pid}: {e}")
        return False
    # flatten a single top-level directory, if present
    entries = list(data.iterdir())
    if len(entries) == 1 and entries[0].is_dir():
        inner = entries[0]
        for item in inner.iterdir():
            shutil.move(str(item), data / item.name)
        inner.rmdir()

    (task / "environment" / "Dockerfile").write_text(DOCKERFILE)

    q = row["question"].strip()
    instruction = f"""# Task: answer the question from the data

The material for this problem is under `/app/data`, already extracted. Nothing else
about the source of the data is provided, and identifying the original study,
accession or publication in order to look up the answer is not allowed. Standard
bioinformatics resources (gene identifiers, sequence annotation, reference genomes,
BLAST) may be used.

## Question

{q}

## What to hand in

Write your answer, with the reasoning that supports it, to `/app/answer.txt`.
State the answer itself in the first line; supporting analysis can follow.
"""
    (task / "instruction.md").write_text(instruction)

    tests = task / "tests"
    tests.mkdir()
    (tests / "rubric.txt").write_text(row["answer_rubric"].strip() + "\n")
    (tests / "judge.py").write_text(JUDGE)
    (tests / "test.sh").write_text(TEST_SH)
    (tests / "test.sh").chmod(0o755)
    (tests / "Dockerfile").write_text(
        "FROM python:3.12-slim\nRUN pip install --no-cache-dir openai==1.54.4\n"
        "COPY . /tests\nRUN chmod +x /tests/test.sh\n"
    )

    desc = q.replace("\n", " ")[:200].replace('"', "'")
    (task / "task.toml").write_text(
        TASK_TOML.format(pid=pid, desc=desc, hs=row["human_solvable"])
    )
    return True


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=3, help="how many problems (smallest data first)")
    ap.add_argument("--max-mb", type=int, default=0, help="only problems whose zip is <= this size")
    ap.add_argument("--ids", default="", help="comma-separated problem ids; overrides --n/--max-mb")
    ap.add_argument("--out", default=str(BASE / "_wrapped" / "biomystery"))
    args = ap.parse_args()

    rows = list(csv.DictReader((SRC / "problems.csv").open()))
    sizes = {}
    tree = json.load(open("/tmp/bmb.json")) if Path("/tmp/bmb.json").exists() else []
    for x in tree:
        if x["type"] == "file":
            sizes[Path(x["path"]).stem] = x["size"]
    rows.sort(key=lambda r: sizes.get(r["id"], 10**12))
    if args.ids:
        want = [x.strip() for x in args.ids.split(",") if x.strip()]
        picked = [r for r in rows if r["id"] in set(want)]
    elif args.max_mb:
        picked = [r for r in rows if sizes.get(r["id"], 10**18) <= args.max_mb * 10**6]
    else:
        picked = rows[: args.n]

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    work = SRC / "zips"
    work.mkdir(parents=True, exist_ok=True)
    print(f"[fetch] {len(picked)} problems, {sum(sizes.get(r['id'], 0) for r in picked)/1e9:.2f} GB")
    with ThreadPoolExecutor(max_workers=8) as ex:
        for _ in ex.map(lambda r: download(r["id"], work / f"{r['id']}.zip"), picked):
            pass
    ok = []
    for r in picked:
        print(f"[wrap] {r['id']} ({sizes.get(r['id'], 0)/1e6:.1f} MB)")
        if build_one(r, out_dir, work):
            ok.append(r["id"])
    print(f"wrapped {len(ok)}/{len(picked)}: {ok}")

    # harden each wrapped task, both tiers
    hard_out = Path(args.out) / "_hardened"
    for pid in ok:
        for lvl in ("hard", "adversarial"):
            res = harden_task(out_dir / pid, hard_out, lvl, lvl == "adversarial")
            print(f"  {pid}-{lvl}: ok={res.ok} cov={res.meta.get('coverage')} "
                  f"decoys={len(res.meta.get('decoys', []))} err={res.errors[:2]}")


if __name__ == "__main__":
    main()
