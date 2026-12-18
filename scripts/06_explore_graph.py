"""Step 06: look inside the entity graph - entities, relationships, evidence and GQL.

    python scripts/06_explore_graph.py

Reads every triple from the graph index and every chunk from the chunk index, then saves:

    artifacts/graph/summary.json      counts by entity type, relationship and transcript, and
                                      near-identical names that were not merged
    artifacts/graph/entities.json     one row per entity: type, attributes, degree, transcripts
    artifacts/graph/edges.json        one row per distinct (subject, relationship, object), with the
                                      chunks that support it
    artifacts/graph/gql.json          worked GQL queries with their rows, statistics and evidence
    artifacts/chunks.json             chunk text keyed as "FY24Q4#21" so evidence can be read

The explorer app is built entirely from these files.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lab import state  # noqa: E402
from lab.graph import chunk_key, gql, page_through  # noqa: E402
from lab.runlog import note, run, step  # noqa: E402
from lab.search import Search, SearchError  # noqa: E402

TRIPLE_FIELDS = ("id,subject,subject_type,subject_id,predicate,object,object_type,object_id,object_string,"
                 "chunk_id,subject_id_display_name,object_id_display_name")
MAX_EVIDENCE = 6

# Each query teaches one GQL idea and maps to an evaluation question where it can.
QUERIES = [
    ("Analysts and their firms (Q2)",
     "One hop with a relationship label. Backticks quote labels; node labels are ontology classes.",
     "MATCH (p:Person)-[r:`worksFor`]->(o:Organization) RETURN p.name AS person, o.name AS organization LIMIT 200"),
    ("Who answered whom (Q1, Q3)",
     "The relationship the ontology added for earnings calls: executive -> analyst.",
     "MATCH (e:Person)-[r:`answeredQuestionFrom`]->(a:Person) RETURN e.name AS executive, a.name AS analyst LIMIT 300"),
    ("Two hops: executive -> analyst -> firm",
     "Chain patterns to join facts that sit in different chunks.",
     "MATCH (e:Person)-[:`answeredQuestionFrom`]->(a:Person)-[:`worksFor`]->(o:Organization) "
     "RETURN e.name AS executive, a.name AS analyst, o.name AS firm LIMIT 300"),
    ("What Satya Nadella discussed (Q4)",
     "Filter a node by name with WHERE.",
     "MATCH (p:Person)-[:`discussed`]->(x:Product) WHERE p.name = 'Satya Nadella' RETURN x.name AS product LIMIT 200"),
    ("Products by reporting segment",
     "Product -> BusinessSegment, the structure behind segment revenue.",
     "MATCH (x:Product)-[:`reportedIn`]->(s:BusinessSegment) RETURN s.name AS segment, x.name AS product LIMIT 300"),
    ("Acquisitions",
     "Organizations acquired by Microsoft, ordered alphabetically with source chunks.",
     "MATCH (a:Organization)-[:`acquired`]->(b:Organization) WHERE a.name = 'Microsoft' RETURN a.name AS acquirer, b.name AS acquired ORDER BY acquired ASC LIMIT 200"),
    ("Who acquired GitHub? (Q5 wrong premise)",
     "Q5 claims AWS acquired GitHub. The graph should say otherwise.",
     "MATCH (a:Organization)-[:`acquired`]->(b:Organization) WHERE b.name = 'GitHub' RETURN a.name AS acquirer LIMIT 20"),
    ("Capacity constraints and expected relief",
     "Dated supply constraints linked to their reported call period and forecast relief horizon.",
     "MATCH (c:`CapacityConstraint`)-[:`constraintReportedIn`]->(reported:`ReportingPeriod`) "
     "RETURN c.name AS constraint, reported.name AS period, c.bottleneckCause AS cause, c.reliefOutlook AS outlook LIMIT 100"),
    ("Capacity relief timeline",
     "Track how expected supply-demand balance shifts across fiscal periods.",
     "MATCH (c:`CapacityConstraint`)-[:`expectedReliefPeriod`]->(relief:`ReportingPeriod`) "
     "RETURN c.name AS constraint, relief.name AS expected_relief, c.reliefOutlook AS outlook LIMIT 100"),
    ("Capacity actions and allocation priorities",
     "Connect infrastructure investments and operational responses to the workloads they serve.",
     "MATCH (a:`CapacityAction`)-[:`allocatesCapacityTo`]->(p:`AllocationPriority`) "
     "RETURN a.name AS action, p.name AS priority, a.actionSummary AS summary LIMIT 100"),
    ("Partners",
     "Organization -> Organization relationships.",
     "MATCH (a:Organization)-[:`partnersWith`]->(b:Organization) RETURN a.name AS organization, b.name AS partner LIMIT 200"),
]


def normalise(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def is_literal(t: dict) -> bool:
    """Attribute triples arrive as predicate 'prop:<name>' with an 'xsd:*' object type."""
    return t["predicate"].startswith("prop:") or str(t.get("object_type", "")).startswith("xsd:")


def predicate_name(t: dict) -> str:
    return t["predicate"].removeprefix("prop:")


def near_duplicates(rows: list[dict], threshold: float = 0.9) -> list[dict]:
    """Pairs of same-type nodes whose names are almost identical (truncations, typos, spacing)."""
    buckets = defaultdict(list)
    for e in rows:
        n = normalise(e["name"])
        buckets[(e["type"], n[:3])].append((n, e))
    pairs = []
    for items in buckets.values():
        for i, (a, ea) in enumerate(items):
            for b, eb in items[i + 1:]:
                ratio = SequenceMatcher(None, a, b).ratio()
                if a == b or ratio >= threshold:
                    pairs.append({"type": ea["type"], "names": [ea["name"], eb["name"]], "ids": [ea["id"], eb["id"]],
                                  "degrees": [ea["degree"], eb["degree"]], "similarity": round(ratio, 3)})
    return sorted(pairs, key=lambda p: (-sum(p["degrees"]), p["names"][0]))


def build(triples: list[dict]) -> tuple[dict, dict]:
    entities: dict[str, dict] = {}
    edges: dict[tuple, dict] = {}

    def entity(eid: str, name: str, etype: str) -> dict:
        row = entities.setdefault(eid, {"id": eid, "name": name, "type": etype, "attributes": defaultdict(Counter),
                                        "surface": Counter(), "transcripts": set(), "mentions": 0, "edges": set()})
        row["mentions"] += 1
        return row

    for t in triples:
        key = chunk_key(t["chunk_id"])
        transcript = key.split("#")[0]
        subject = entity(t["subject_id"], t.get("subject_id_display_name") or t["subject"], t["subject_type"])
        subject["surface"][t["subject"]] += 1
        subject["transcripts"].add(transcript)
        if is_literal(t):
            value = t.get("object_string") or t["object"]
            subject["attributes"][predicate_name(t)][value] += 1
            continue
        obj = entity(t["object_id"], t.get("object_id_display_name") or t["object"], t["object_type"])
        obj["surface"][t["object"]] += 1
        obj["transcripts"].add(transcript)
        edge = edges.setdefault((t["subject_id"], t["predicate"], t["object_id"]), {
            "source": t["subject_id"], "predicate": t["predicate"], "target": t["object_id"],
            "count": 0, "transcripts": set(), "evidence": []})
        edge["count"] += 1
        edge["transcripts"].add(transcript)
        if key not in edge["evidence"] and len(edge["evidence"]) < MAX_EVIDENCE:
            edge["evidence"].append(key)
        subject["edges"].add(edge["source"] + edge["predicate"] + edge["target"])
        obj["edges"].add(edge["source"] + edge["predicate"] + edge["target"])
    return entities, edges


def main() -> None:
    cfg = state.load()
    search = Search(cfg["searchEndpoint"], verbose=False)
    graph_index, chunk_index = cfg["graphIndex"], cfg["chunkIndex"]
    ontology = state.load_artifact("ontology")

    with run("06_explore_graph", "Explore the entity graph"):
        step(f"Read every triple from {graph_index}")
        print(f"   POST /indexes('{graph_index}')/docs/search  (search=*, orderby=id, pages of 1000)")
        triples = page_through(search, graph_index, TRIPLE_FIELDS, "id")
        print(f"   {len(triples):,} triples")
        note("Each document in the graph index is one extracted triple: subject, predicate, object, their types "
             "and IDs, and chunk_id - the exact chunk the model read when it extracted it.")
        sample = {k: v for k, v in triples[0].items() if not k.startswith("@")}
        print("   " + json.dumps(sample, indent=2).replace("\n", "\n   "))

        step(f"Read every chunk from {chunk_index}")
        chunks_raw = page_through(search, chunk_index, "uid,snippet", "uid")
        chunks = {chunk_key(c["uid"]): c["snippet"] for c in chunks_raw}
        ordered = dict(sorted(chunks.items(), key=lambda kv: (kv[0].split("#")[0], int(kv[0].split("#")[1]))))
        print(f"   {len(chunks):,} chunks across {len({k.split('#')[0] for k in chunks})} transcripts")

        step("Group triples into entities and distinct relationships")
        entities, edges = build(triples)
        literal = sum(1 for t in triples if is_literal(t))
        print(f"   {len(entities):,} entities, {len(edges):,} distinct relationships, {literal:,} attribute values")
        note("Entity IDs look like 'ungrounded:v2:<hash>': names are resolved within this graph, not linked to an "
             "external knowledge base. The same entity mentioned in 30 calls is one node with 30 transcripts.")
        note("Attributes come back as predicate 'prop:<name>' with an 'xsd:string' object. They are folded into "
             "the subject's attributes here instead of becoming nodes.")

        by_type = Counter(e["type"] for e in entities.values())
        by_predicate = Counter(predicate_name(t) for t in triples)
        distinct_by_predicate = Counter(e["predicate"] for e in edges.values())
        per_transcript = Counter(chunk_key(t["chunk_id"]).split("#")[0] for t in triples)
        print("\n   Entities by type")
        for name, n in by_type.most_common():
            print(f"     {name:<18} {n:>6,}")
        print("\n   Relationships          triples   distinct")
        for name, n in by_predicate.most_common():
            print(f"     {name:<22} {n:>6,}   {distinct_by_predicate.get(name, 0):>6,}")
        declared = {r["name"] for r in ontology["summary"]["relationships"]} | \
                   {a["name"] for a in ontology["summary"]["attributes"]}
        unused = sorted(declared - set(by_predicate))
        off_ontology = sorted(set(by_predicate) - declared)
        if unused:
            note(f"Declared but never extracted: {', '.join(unused)}")
        if off_ontology:
            note(f"Extracted but not in the ontology: {', '.join(off_ontology)}")

        def public(e: dict) -> dict:
            return {"id": e["id"], "name": e["name"], "type": e["type"], "degree": len(e["edges"]),
                    "mentions": e["mentions"], "transcripts": sorted(e["transcripts"]),
                    "aliases": [s for s, _ in e["surface"].most_common(5) if s != e["name"]],
                    "attributes": {k: [v for v, _ in c.most_common(5)] for k, c in e["attributes"].items()}}

        rows = sorted((public(e) for e in entities.values()), key=lambda e: (-e["degree"], e["name"]))
        print("\n   Most connected entities")
        for e in rows[:15]:
            title = f"  ({e['attributes']['jobTitle'][0]})" if e["attributes"].get("jobTitle") else ""
            print(f"     {e['name']:<28} {e['type']:<15} degree {e['degree']:>4}  in {len(e['transcripts']):>2} calls{title}")

        step("How well did entity resolution work?")
        merged = [e for e in rows if e["aliases"]]
        print(f"   {len(merged)} nodes absorbed more than one surface form, for example:")
        for e in merged[:5]:
            print(f"     {e['name']:<28} <- {', '.join(e['aliases'][:3])}")
        split = near_duplicates(rows)
        print(f"\n   {len(split)} pairs of nodes have near-identical names and were NOT merged, for example:")
        for s in split[:8]:
            print(f"     {s['type']:<13} {s['names'][0]!r:<28} vs {s['names'][1]!r:<28} degrees {s['degrees']}")
        note("Resolution merges case and spelling variants it is confident about. Transcript artefacts such as a "
             "truncated speaker name can still become a separate node - the explorer lists these pairs.")

        edge_rows = [{**e, "transcripts": sorted(e["transcripts"])} for e in edges.values()]
        edge_rows.sort(key=lambda e: (-e["count"], e["predicate"]))

        step("Worked GQL queries with provenance")
        examples = []
        for title, lesson, query in QUERIES:
            print(f"\n   {title}\n   {query}")
            try:
                result = gql(search, graph_index, query)
            except SearchError as exc:
                print(f"   -> HTTP {exc.status}: {exc.body[:300]}")
                examples.append({"title": title, "lesson": lesson, "gql": query, "error": exc.body[:2000]})
                continue
            values = result.get("value") or []
            out = []
            for row in values:
                prov = row.get("@search.graphProvenance") or {}
                out.append({"row": {k: v for k, v in row.items() if not k.startswith("@")},
                            "evidence": [chunk_key(e["chunkId"]) for e in prov.get("evidence", [])],
                            "evidenceCount": (prov.get("evidenceCount") or {}).get("value")})
            stats = result.get("@search.graphStats") or {}
            print(f"   -> {len(values)} rows in {stats.get('totalMs', '?')} ms")
            for item in out[:5]:
                print(f"      {item['row']}  evidence {item['evidence'][:2]}")
            examples.append({"title": title, "lesson": lesson, "gql": query, "rows": out, "statistics": stats,
                             "diagnostics": [d for d in result.get("@search.graphDiagnostics") or []
                                             if d.get("severity") != "info"]})

        step("Save artifacts for the explorer")
        summary = {"graphIndex": graph_index, "chunkIndex": chunk_index, "triples": len(triples),
                   "entities": len(entities), "relationships": len(edges), "attributeValues": literal,
                   "chunks": len(chunks), "byType": dict(by_type.most_common()),
                   "byPredicate": {k: {"triples": v, "distinct": distinct_by_predicate.get(k, 0)}
                                   for k, v in by_predicate.most_common()},
                   "perTranscript": dict(sorted(per_transcript.items())), "unused": unused,
                   "offOntology": off_ontology, "mergedNodes": len(merged), "splitNames": split,
                   "sampleTriple": sample}
        for name, payload in (("graph/summary", summary), ("graph/entities", rows), ("graph/edges", edge_rows),
                              ("graph/gql", examples), ("chunks", ordered)):
            print(f"   {state.save_artifact(name, payload).relative_to(state.ROOT)}")
        licence = state.CORPUS / "LICENSE"
        if licence.exists():
            shutil.copyfile(licence, state.ARTIFACTS / "DATA-LICENSE.txt")
            print("   artifacts/DATA-LICENSE.txt (CDLA-Permissive-2.0, travels with the chunk text)")
        state.update(tripleCount=len(triples), entityCount=len(entities))


if __name__ == "__main__":
    main()
