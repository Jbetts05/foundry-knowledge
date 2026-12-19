"""Helpers for reading the entity graph and the chunk index Search generated."""
from __future__ import annotations

import base64

from .search import Search


def page_through(search: Search, index: str, select: str, key: str, page: int = 1000,
                 filter: str | None = None) -> list[dict]:
    """Read every document in an index (or those matching `filter`), ordered by its key so paging is stable."""
    rows: list[dict] = []
    while True:
        body = {"search": "*", "select": select, "orderby": key, "top": page, "skip": len(rows)}
        if filter:
            body["filter"] = filter
        batch = search.post(f"/indexes('{index}')/docs/search", body, show_body=False)["value"]
        rows.extend(batch)
        if len(batch) < page:
            return rows


def blob_name(parent_id: str) -> str:
    """Generated parent IDs are URL-safe base64 of the blob URL plus a trailing padding-count digit."""
    encoded = parent_id[:-1] + "=" * int(parent_id[-1])
    return base64.urlsafe_b64decode(encoded).decode().rsplit("/", 1)[-1]


def chunk_key(chunk_id: str) -> str:
    """'<hash>_<parent>_pages_21' -> 'FY24Q4#21', a short readable pointer to one chunk."""
    head, _, number = chunk_id.rpartition("_pages_")
    parent = head.split("_", 1)[1]
    return f"{blob_name(parent).removesuffix('.txt')}#{number}"


def gql(search: Search, index: str, query: str, evidence: int = 3) -> dict:
    return search.post(f"/indexes('{index}')/docs/search.graph", {
        "gql": query, "includeStatistics": True, "includeDiagnostics": True,
        "provenance": {"kind": "ids", "maxEvidencePerRow": evidence}}, show_body=False)
