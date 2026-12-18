"""Load and check an ontology before Search sees it.

Search accepts a *constrained* JSON-LD document: a flat list of classes, object properties
(entity -> entity) and datatype properties (entity -> literal). These checks mirror the documented
limits so a mistake fails here, with a readable message, instead of deep inside an indexer run.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

TYPES = {"owl:Class": "class", "owl:ObjectProperty": "relationship", "owl:DatatypeProperty": "attribute"}
XSD_RANGES = {"string", "double", "decimal", "integer", "boolean", "date", "dateTime"}
ALLOWED_KEYS = {"@id", "@type", "rdfs:comment", "rdfs:label", "rdfs:domain", "rdfs:range"}
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def local(iri: str) -> str:
    return iri.rsplit("#", 1)[-1].rsplit("/", 1)[-1].rsplit(":", 1)[-1]


def validate(document: dict) -> dict:
    """Return a readable summary, or raise ValueError naming the first problem."""
    if set(document) != {"@context", "@graph"}:
        raise ValueError("the document must contain only @context and @graph")
    graph = document["@graph"]
    if not isinstance(graph, list) or not 1 <= len(graph) <= 128:
        raise ValueError("@graph must be a list of 1 to 128 declarations")
    compact = json.dumps(document, separators=(",", ":"), ensure_ascii=False)
    if len(compact.encode("utf-16-le")) // 2 > 65536:
        raise ValueError("the serialised ontology exceeds 65,536 UTF-16 code units")

    classes, relationships, attributes, seen = {}, [], [], set()
    headers = 0
    for entry in graph:
        if entry.get("@type") == "owl:Ontology":
            headers += 1
            if headers > 1:
                raise ValueError("at most one owl:Ontology header is allowed")
            allowed = {"@id", "@type", "rdfs:label", "rdfs:comment", "owl:versionInfo"}
            if not entry.get("@id") or set(entry) - allowed:
                raise ValueError("an ontology header needs @id and only label, comment or versionInfo")
            continue
        kind = TYPES.get(entry.get("@type"))
        if kind is None:
            raise ValueError(f"{entry.get('@id')}: @type must be one of {sorted(TYPES)}")
        if extra := set(entry) - ALLOWED_KEYS:
            raise ValueError(f"{entry['@id']}: unsupported keys {sorted(extra)}")
        name = local(entry["@id"])
        if not NAME.fullmatch(name) or name.casefold() in seen:
            raise ValueError(f"{entry['@id']}: names must be simple identifiers, unique ignoring case")
        seen.add(name.casefold())
        if kind == "class":
            if "rdfs:domain" in entry or "rdfs:range" in entry:
                raise ValueError(f"{name}: a class cannot have a domain or range")
            classes[name] = entry.get("rdfs:comment", "")
    for entry in graph:
        if entry.get("@type") == "owl:Ontology":
            continue
        kind = TYPES[entry["@type"]]
        if kind == "class":
            continue
        name = local(entry["@id"])
        domain = local(entry.get("rdfs:domain", {}).get("@id", ""))
        target = local(entry.get("rdfs:range", {}).get("@id", ""))
        if domain and domain not in classes:
            raise ValueError(f"{name}: domain {domain!r} is not a declared class")
        item = {"name": name, "domain": domain or None, "range": target or None,
                "comment": entry.get("rdfs:comment", "")}
        if kind == "relationship":
            if target and target not in classes:
                raise ValueError(f"{name}: range {target!r} is not a declared class")
            relationships.append(item)
        else:
            if target not in XSD_RANGES:
                raise ValueError(f"{name}: a datatype property needs one xsd range from {sorted(XSD_RANGES)}")
            attributes.append(item)
    if not classes or not (relationships or attributes):
        raise ValueError("declare at least one class and one property")
    referenced = ({r["domain"] for r in relationships} | {r["range"] for r in relationships}
                  | {a["domain"] for a in attributes}) - {None}
    if orphans := sorted(set(classes) - referenced):
        raise ValueError(f"orphan class(es) with no properties: {', '.join(orphans)}")
    return {"classes": [{"name": k, "comment": v} for k, v in classes.items()],
            "relationships": relationships, "attributes": attributes, "characters": len(compact)}


def load(path: Path) -> tuple[dict, dict, str]:
    """Return (document, summary, compact string to send as ontology.value)."""
    document = json.loads(path.read_text(encoding="utf-8"))
    summary = validate(document)
    return document, summary, json.dumps(document, separators=(",", ":"), ensure_ascii=False)


def for_search(document: dict) -> dict:
    """Keep declarations intact, using the documented inline namespace rather than export URNs.

    The version header stays in the original file; it isn't an extraction declaration.
    """
    validate(document)
    entries = [e for e in document["@graph"] if e["@type"] != "owl:Ontology"]
    ids = {e["@id"]: f"ex:{local(e['@id'])}" for e in entries}
    graph = []
    for entry in entries:
        item = {**entry, "@id": ids[entry["@id"]]}
        for field in ("rdfs:domain", "rdfs:range"):
            if field in entry:
                iri = entry[field]["@id"]
                if iri in ids:
                    target = ids[iri]
                elif (field == "rdfs:range" and entry["@type"] == "owl:DatatypeProperty"
                      and iri.startswith(("xsd:", "http://www.w3.org/2001/XMLSchema#"))):
                    target = f"xsd:{local(iri)}"
                else:
                    raise ValueError(f"{entry['@id']}: reference {iri!r} is not a declared identifier")
                item[field] = {"@id": target}
        graph.append(item)
    result = {
        "@context": {
            "owl": "http://www.w3.org/2002/07/owl#",
            "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
            "xsd": "http://www.w3.org/2001/XMLSchema#",
            "ex": "https://schema.search.azure.com/entities#",
        },
        "@graph": graph,
    }
    validate(result)
    return result
