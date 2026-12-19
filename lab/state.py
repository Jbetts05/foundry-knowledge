"""Where the lab remembers what it created.

`01_provision.py` writes `.lab/state.json`; every later script reads it. It holds resource names
and endpoints only. Authentication is always Microsoft Entra ID, so there are no keys to store.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / ".lab" / "state.json"
ARTIFACTS = ROOT / "artifacts"  # JSON snapshots the explorer app reads; committed on purpose
RUNS = ROOT / "runs"  # one log per script run; committed on purpose
CORPUS = ROOT / "data" / "corpus"


def load() -> dict:
    if not STATE_FILE.exists():
        raise SystemExit("No .lab/state.json yet. Run scripts/01_provision.py --apply first.")
    return json.loads(STATE_FILE.read_text(encoding="utf-8"))


def update(**values) -> dict:
    state = json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {}
    state.update(values)
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    return state


def save_artifact(name: str, payload) -> Path:
    """Write artifacts/<name>.json with subscription paths and emails masked (see lab/redact.py)."""
    from .redact import redact

    path = ARTIFACTS / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    path.write_text(redact(text, all_guids=False), encoding="utf-8")
    return path


def load_artifact(name: str):
    return json.loads((ARTIFACTS / f"{name}.json").read_text(encoding="utf-8"))
