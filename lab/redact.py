"""Keep account identifiers out of anything the lab writes to disk.

Run logs and artifacts are committed so readers can follow along without an Azure account. They
should teach the API, not leak whose subscription ran it, so identifiers are masked before saving:
subscription and tenant IDs and names, emails, and local paths (your home folder and this checkout).
Resource names and endpoints stay: they are Entra-only and useless without a role assignment.

Re-scrub everything already on disk (for example after upgrading this file) with:

    python -m lab.redact
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOME = Path.home()

GUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
SUBSCRIPTION = re.compile(r"/subscriptions/[0-9a-fA-F-]{36}", re.IGNORECASE)
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
# "Subscription: <display name> · Resource group: ..." on approval cards.
SUBSCRIPTION_LINE = re.compile(r"(Subscription:\s*)[^·|\n\"\\]+?(?=\s*(?:·|\||\n|\"|\\|$))")
# JSON fields that name the account rather than the lab: {"tenant_id": "...", "subscription": "..."}.
ACCOUNT_FIELD = re.compile(
    r"(\"(?:subscription|subscription_?(?:id|name|display_?name)|tenant|tenant_?(?:id|name|display_?name)|"
    r"user_?name|principal_?(?:id|name)|client_?id)\"\s*:\s*)\"[^\"]*\"",
    re.IGNORECASE)


def _path_variants(path: Path) -> list[str]:
    if len(path.parts) < 3:  # never mask "/" or "/root"-style paths: they would hit ordinary text
        return []
    raw = str(path)
    variants = {raw, raw.replace("\\", "\\\\"), raw.replace("\\", "/")}
    return sorted(variants, key=len, reverse=True)


PATHS = [(v, ".") for v in _path_variants(ROOT)] + [(v, "~") for v in _path_variants(HOME)]


def redact(text: str, *, all_guids: bool = True) -> str:
    for raw, alias in PATHS:
        text = re.sub(re.escape(raw), alias, text, flags=re.IGNORECASE)
    text = SUBSCRIPTION.sub("/subscriptions/<subscription-id>", text)
    text = EMAIL.sub("<email>", text)
    text = SUBSCRIPTION_LINE.sub(r"\1<subscription>", text)
    text = ACCOUNT_FIELD.sub(r'\1"<redacted>"', text)
    return GUID.sub("<guid>", text) if all_guids else text


def scrub() -> None:
    """Re-apply redact() to every committed run log and artifact."""
    targets = [(p, True) for p in (ROOT / "runs").glob("*.log")]
    targets += [(p, False) for p in (ROOT / "artifacts").rglob("*.json")]
    changed = 0
    for path, all_guids in targets:
        text = path.read_text(encoding="utf-8")
        clean = redact(text, all_guids=all_guids)
        if clean != text:
            path.write_text(clean, encoding="utf-8")
            changed += 1
            print(f"scrubbed {path.relative_to(ROOT)}")
    print(f"{changed} of {len(targets)} files changed")


if __name__ == "__main__":
    scrub()
