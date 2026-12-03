#!/usr/bin/env python3
"""Compare the pushed BioMysteryBench repo against the local package.

Checks, per task directory: the set of relative paths is identical and every
file has the same byte size. Also checks the three top-level metadata files.
"""
from __future__ import annotations

import json
import time
import urllib.request
from pathlib import Path

TOKEN_FILE = Path.home() / ".cache" / "huggingface" / "stored_tokens"
REPO = "scalingX/hardened-biomystery-harbor"
LOCAL = Path("/Users/max/codebase/rsi/hardened-bio-bench/_pkg_biomystery")


def token() -> str:
    for line in TOKEN_FILE.read_text().splitlines():
        if line.startswith("hf_token"):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def remote_tree() -> dict[str, int]:
    """Page through the tree API; it returns at most 1000 entries per call."""
    out: dict[str, int] = {}
    url = f"https://huggingface.co/api/datasets/{REPO}/tree/main?recursive=1&limit=1000"
    while url:
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token()}"})
        for attempt in range(5):
            try:
                with urllib.request.urlopen(req, timeout=180) as r:
                    rows = json.load(r)
                    link = r.headers.get("Link", "")
                break
            except Exception as e:  # noqa: BLE001 - the endpoint drops TLS handshakes
                if attempt == 4:
                    raise
                print(f"  ! retry tree page ({e})")
                time.sleep(3)
        for x in rows:
            if x["type"] == "file":
                out[x["path"]] = x.get("size", 0)
        url = ""
        if 'rel="next"' in link:
            url = link.split("<", 1)[1].split(">", 1)[0]
    return out


def main() -> None:
    remote = remote_tree()
    local = {
        str(p.relative_to(LOCAL)): p.stat().st_size
        for p in LOCAL.rglob("*")
        if p.is_file()
    }
    missing = sorted(set(local) - set(remote))
    extra = sorted(set(remote) - set(local))
    size_bad = sorted(k for k in local if k in remote and remote[k] != local[k])
    print(f"local files {len(local)}  remote files {len(remote)}")
    print(f"missing on remote: {len(missing)} {missing[:5]}")
    print(f"extra on remote:   {len(extra)} {extra[:5]}")
    print(f"size mismatches:   {len(size_bad)} {size_bad[:5]}")
    print(f"local bytes {sum(local.values())/1e9:.2f} GB  remote bytes {sum(v for k,v in remote.items() if k in local)/1e9:.2f} GB")


if __name__ == "__main__":
    main()
