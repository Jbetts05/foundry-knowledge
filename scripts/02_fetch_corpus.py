"""Step 02: download the Microsoft earnings-call corpus and verify it.

    python scripts/02_fetch_corpus.py

The corpus is 49 quarterly earnings-call transcripts (FY14 Q4 onward, about 2.5 MB), published by
Microsoft under CDLA-Permissive-2.0 in Azure-Samples/azure-search-sample-data. We download each file,
check its SHA-256 against data/corpus_manifest.json, and keep it in data/corpus/ (git-ignored).

Why this corpus: the Foundry IQ graph blog evaluates on it, so our results are comparable. Why it
suits graphs: the same people, products and metrics recur across many calls, and many questions need
facts from several calls at once.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lab import state  # noqa: E402
from lab.runlog import note, run, step  # noqa: E402

MANIFEST = state.ROOT / "data" / "corpus_manifest.json"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fetch(url: str, dest: Path, expected_sha: str) -> str:
    if dest.exists() and sha256(dest.read_bytes()) == expected_sha:
        return "cached"
    response = requests.get(url, timeout=60)
    response.raise_for_status()
    if sha256(response.content) != expected_sha:
        raise SystemExit(f"Checksum mismatch for {dest.name}: the upstream file changed.")
    dest.write_bytes(response.content)
    return "downloaded"


def main() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    base = manifest["source"]["raw_base_url"]
    with run("02_fetch_corpus", "Download and verify the earnings-call corpus"):
        step("Source")
        print(f"   repository : {manifest['source']['repository']}")
        print(f"   license    : {manifest['license']['id']}")
        note("Every file is checked against a pinned SHA-256, so everyone runs the lab on identical text.")

        state.CORPUS.mkdir(parents=True, exist_ok=True)
        step("License")
        license_status = fetch(f"{base}/{manifest['license']['file']}", state.CORPUS / "LICENSE", manifest["license"]["sha256"])
        print(f"   LICENSE  {license_status}")

        step(f"Transcripts ({len(manifest['transcripts'])})")
        total = 0
        for item in manifest["transcripts"]:
            dest = state.CORPUS / item["file"]
            status = fetch(f"{base}/{manifest['source']['transcripts_path']}/{item['file']}", dest, item["sha256"])
            total += dest.stat().st_size
            print(f"   {item['id']:<8} {dest.stat().st_size:>8,} bytes  {status}")

        step("Sample")
        first = (state.CORPUS / manifest["transcripts"][-1]["file"]).read_text(encoding="utf-8")
        print("\n".join(("   " + line).rstrip() for line in first[:600].splitlines()))
        note(f"{len(manifest['transcripts'])} files, {total / 1e6:.2f} MB of plain text. Step 03 uploads them to blob storage.")


if __name__ == "__main__":
    main()
