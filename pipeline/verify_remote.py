#!/usr/bin/env python3
"""Compare the uploaded dataset against the local tree, per source group."""
from __future__ import annotations

import os
import sys
from collections import defaultdict
from pathlib import Path

os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"

from huggingface_hub import HfApi  # noqa: E402

REPO = "scalingX/hardened-life-science-harbor"
LOCAL = Path("/Users/max/codebase/rsi/hardened-bio-bench/dataset")


def main() -> None:
    token = ""
    for line in Path.home().joinpath(".cache/huggingface/stored_tokens").read_text().splitlines():
        if line.startswith("hf_token"):
            token = line.split("=", 1)[1].strip()
    api = HfApi(endpoint="https://hf-mirror.com", token=token)

    remote: dict[str, tuple[int, int]] = defaultdict(lambda: (0, 0))
    for item in api.list_repo_tree(REPO, repo_type="dataset", recursive=True):
        path = getattr(item, "path", None)
        size = getattr(item, "size", None)
        if path is None or size is None:
            continue
        parts = path.split("/")
        key = parts[1] if parts[0] == "tasks" and len(parts) > 1 else "(root)"
        n, b = remote[key]
        remote[key] = (n + 1, b + size)

    local: dict[str, tuple[int, int]] = defaultdict(lambda: (0, 0))
    for p in (LOCAL / "tasks").rglob("*"):
        if p.is_file():
            n, b = local[p.relative_to(LOCAL / "tasks").parts[0]]
            local[p.relative_to(LOCAL / "tasks").parts[0]] = (n + 1, b + p.stat().st_size)
    for p in LOCAL.glob("*.*"):
        if p.is_file():
            local["(root)"] = (local["(root)"][0] + 1, local["(root)"][1] + p.stat().st_size)

    ok = True
    print(f"{'group':28s} {'local files':>12s} {'remote':>8s}  {'local MB':>9s} {'remote MB':>9s}")
    for key in sorted(set(local) | set(remote)):
        ln, lb = local.get(key, (0, 0))
        rn, rb = remote.get(key, (0, 0))
        flag = "" if (ln == rn and abs(lb - rb) <= max(1024, lb * 0.001)) else "  <-- MISMATCH"
        if flag:
            ok = False
        print(f"{key:28s} {ln:12d} {rn:8d}  {lb/1e6:9.1f} {rb/1e6:9.1f}{flag}")
    print("\nRESULT:", "complete" if ok else "incomplete")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
