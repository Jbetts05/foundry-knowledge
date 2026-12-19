"""The call catalog: which earnings call each transcript is, and when it was held.

People rarely name a file when they ask about a call. They say "the January 2025 call", "the most
recent call" or "the calls in 2024". To scope retrieval to the right transcripts, something has to
know, for every document, the fiscal quarter it reports and the date the call was held.

The lab stores fiscal_year and call_id as custom Blob metadata. The managed ingestion pipeline
projects them into filterable fields on every chunk; the catalog still supplies call dates and
human-readable quarter descriptions for the scope resolver.

The catalog is derived, not typed in: the file name gives the fiscal quarter (FY24Q4.txt) and the
transcript header gives the call date ("Tuesday, July 30, 2024"). Microsoft's fiscal year starts on
1 July, so FY24 Q4 covers April to June 2024 and its call is held in late July 2024.
"""
from __future__ import annotations

import re
from datetime import date

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December"]
_DATE = re.compile(r"\b(" + "|".join(MONTHS) + r")\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})")
_ID = re.compile(r"^FY(\d{2})Q([1-4])$")
QUARTER_MONTHS = {1: (7, 9), 2: (10, 12), 3: (1, 3), 4: (4, 6)}  # fiscal year starts 1 July


def describe(call_id: str, held_on: str | None) -> dict:
    """One catalog entry: {"id": "FY24Q4", "label": "FY24 Q4", "covers": "Apr-Jun 2024", ...}."""
    m = _ID.match(call_id)
    if not m:
        raise ValueError(f"not a call id: {call_id}")
    fy, q = 2000 + int(m.group(1)), int(m.group(2))
    first, last = QUARTER_MONTHS[q]
    year = fy - 1 if q in (1, 2) else fy
    return {"id": call_id, "fiscalYear": fy, "quarter": q, "label": f"FY{fy % 100:02d} Q{q}",
            "covers": f"{MONTHS[first - 1][:3]}-{MONTHS[last - 1][:3]} {year}", "heldOn": held_on,
            "file": f"{call_id}.txt"}


def held_on(header: str) -> str | None:
    """The call date in a transcript header, as YYYY-MM-DD ('Thursday April 27th, 2017' included)."""
    m = _DATE.search(header)
    if not m:
        return None
    return date(int(m.group(3)), MONTHS.index(m.group(1)) + 1, int(m.group(2))).isoformat()


def build_catalog(chunks: dict) -> list[dict]:
    """Every call in chunks.json ({"FY24Q4#0": text, ...}), oldest first, dated from its first chunk."""
    firsts = {key.split("#")[0]: text for key, text in chunks.items() if key.endswith("#0")}
    calls = [describe(call_id, held_on(text[:600])) for call_id, text in firsts.items() if _ID.match(call_id)]
    return sorted(calls, key=lambda c: (c["fiscalYear"], c["quarter"]))


_catalog: list[dict] | None = None


def load_catalog() -> list[dict]:
    """artifacts/calls.json (written by script 08), or the same thing built from artifacts/chunks.json."""
    global _catalog
    if _catalog is None:
        from .state import ARTIFACTS, load_artifact

        if (ARTIFACTS / "calls.json").exists():
            _catalog = load_artifact("calls")["calls"]
        else:
            _catalog = build_catalog(load_artifact("chunks"))
    return _catalog


def catalog_lines(catalog: list[dict]) -> str:
    """What the scope resolver sees: one line per call."""
    return "\n".join(f"{c['id']}: fiscal {c['label']}, covers {c['covers']}, call held {c['heldOn'] or 'unknown'}"
                     for c in catalog)


def call_filter(calls: list[str]) -> str:
    """An OData filter for these calls' chunks using their indexed Blob metadata."""
    if any(not _ID.fullmatch(call_id) for call_id in calls):
        raise ValueError("call filters must contain valid transcript IDs")
    return f"search.in(call_id, '{','.join(calls)}', ',')"
