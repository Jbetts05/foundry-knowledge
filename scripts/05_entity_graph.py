"""Step 05: build the entity graph with a graph-enabled Blob knowledge source.

    python scripts/05_entity_graph.py                 # create (or resume watching) and wait
    python scripts/05_entity_graph.py --no-wait       # create and return; re-run later to keep watching
    python scripts/05_entity_graph.py --reindex       # force a full run after Blob metadata changes
    python scripts/05_entity_graph.py --delete        # delete the source and everything it generated

One PUT is the whole pipeline. Search reads every transcript in the container, splits it into
chunks, embeds each chunk, asks the chat model to extract triples that fit the ontology, and writes
two indexes: chunks (for hybrid search) and graph edges (for GQL). The script saves every generated
definition to artifacts/pipeline/ so you can read exactly what Search built for you. It also adds
filterable fiscal_year and call_id fields to the generated chunk index and projects Blob metadata
onto every chunk.

Ontology changes are not supported on a source created without a reprocessing cache, so the
knowledge-source name carries the ontology version (ontology/earnings-v1.jsonld -> ks-earnings-v1).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lab import ontology, state  # noqa: E402
from lab.runlog import console, note, run, step  # noqa: E402
from lab.search import Search, SearchError  # noqa: E402

DEFAULT = state.ROOT / "ontology" / "earnings-v2.jsonld"
GENERATED = (("datasources", "datasource"), ("skillsets", "skillset"), ("indexers", "indexer"),
             ("indexes", "index"), ("indexes", "graphIndex"))


def model(cfg: dict, deployment: str, name: str) -> dict:
    return {"kind": "azureOpenAI", "azureOpenAIParameters": {
        "resourceUri": cfg["openAiEndpoint"], "deploymentId": cfg[deployment], "modelName": name}}


def definition(cfg: dict, name: str, version: str, compact: str, parallelism: int) -> dict:
    return {
        "name": name, "kind": "azureBlob", "resultsProcessing": "none",
        "description": f"Microsoft earnings-call transcripts with an entity graph ({version} ontology).",
        "azureBlobParameters": {
            "connectionString": f"ResourceId={cfg['storageId']}",
            "containerName": cfg["containerName"],
            "ingestionParameters": {
                "contentExtractionMode": "minimal",
                "disableImageVerbalization": True,
                "chatCompletionModel": model(cfg, "chatDeployment", "gpt-5.6-luna"),
                "embeddingModel": model(cfg, "embeddingDeployment", "text-embedding-3-large"),
            },
            "graphExtraction": {
                "graphName": "earnings",
                "pageDegreeOfParallelism": parallelism,
                "ontology": {"kind": "inline", "name": version, "value": compact},
            },
        },
    }


def show(body: dict) -> None:
    trimmed = json.loads(json.dumps(body))
    value = trimmed["azureBlobParameters"]["graphExtraction"]["ontology"]["value"]
    trimmed["azureBlobParameters"]["graphExtraction"]["ontology"]["value"] = value[:80] + f"... ({len(value):,} chars)"
    print("   " + json.dumps(trimmed, indent=2).replace("\n", "\n   "))


def save_generated(search: Search, ks: dict) -> dict:
    created = ks["azureBlobParameters"].get("createdResources") or {}
    state.save_artifact("pipeline/knowledge_source", ks)
    for kind, key in GENERATED:
        if created.get(key):
            state.save_artifact(f"pipeline/{key}", search.get(f"/{kind}('{created[key]}')"))
    return created


def ensure_metadata_projection(search: Search, created: dict) -> bool:
    """Make Blob call metadata filterable on every projected chunk."""
    changed = False
    index_path = f"/indexes('{created['index']}')"
    index = search.get(index_path, show_body=False)
    index = {k: v for k, v in index.items() if not k.startswith("@odata.")}
    fields = {field["name"]: field for field in index["fields"]}
    for name in ("fiscal_year", "call_id"):
        field = fields.get(name)
        if field:
            if field.get("type") != "Edm.String" or not field.get("filterable") or not field.get("retrievable"):
                raise ValueError(f"{name} must be an Edm.String field that is filterable and retrievable")
        else:
            index["fields"].append({
                "name": name, "type": "Edm.String", "searchable": False, "filterable": True,
                "retrievable": True, "stored": True, "sortable": False, "facetable": False, "key": False,
            })
            changed = True
    if changed:
        search.put(index_path, index, show_body=False)
        note(f"Added filterable fields fiscal_year and call_id to {created['index']}.")

    indexer_path = f"/indexers('{created['indexer']}')"
    indexer = search.get(indexer_path, show_body=False)
    indexer = {k: v for k, v in indexer.items() if not k.startswith("@odata.")}
    mappings = indexer.setdefault("fieldMappings", [])
    indexer_changed = False
    for name in ("fiscal_year", "call_id"):
        if not any(m.get("sourceFieldName") == name and m.get("targetFieldName") == name for m in mappings):
            mappings.append({"sourceFieldName": name, "targetFieldName": name})
            indexer_changed = True
    for name in ("fiscal_year", "call_id"):
        if any(m.get("sourceFieldName") == name and m.get("targetFieldName") != name for m in mappings):
            raise ValueError(f"{name} must map to a field with its exact Blob metadata name")
        if any(m.get("targetFieldName") == name and m.get("sourceFieldName") != name for m in mappings):
            raise ValueError(f"{name} must map from the matching Blob metadata key")
    if indexer_changed:
        search.put(indexer_path, indexer, show_body=False)
        changed = True

    skillset_path = f"/skillsets('{created['skillset']}')"
    skillset = search.get(skillset_path, show_body=False)
    skillset = {k: v for k, v in skillset.items() if not k.startswith("@odata.")}
    selector = next((s for s in skillset.get("indexProjections", {}).get("selectors", [])
                     if s.get("targetIndexName") == created["index"]), None)
    if selector is None:
        raise ValueError(f"No chunk index projection targets {created['index']}")
    projection_mappings = selector.setdefault("mappings", [])
    skillset_changed = False
    for name in ("fiscal_year", "call_id"):
        matching = [m for m in projection_mappings if m.get("name") == name]
        if any(m.get("source") != f"/document/{name}" for m in matching):
            raise ValueError(f"{name} must be projected from /document/{name}")
        if not matching:
            projection_mappings.append({"name": name, "source": f"/document/{name}"})
            skillset_changed = True
    if skillset_changed:
        search.put(skillset_path, skillset, show_body=False)
        changed = True
    return changed


def disable_schedule(search: Search, indexer_name: str) -> bool:
    """Clear the default daily P1D schedule on a static corpus indexer."""
    path = f"/indexers('{indexer_name}')"
    indexer = {k: v for k, v in search.get(path, show_body=False).items() if not k.startswith("@odata.")}
    if indexer.get("schedule") is None:
        return False
    indexer["schedule"] = None
    search.put(path, indexer, show_body=False)
    return True


def ensure_call_context_skill(search: Search, skillset_name: str) -> bool:
    """Append each transcript's call_id to pages fed into TripleExtractionSkill without altering chunk snippets."""
    path = f"/skillsets('{skillset_name}')"
    skillset = {k: v for k, v in search.get(path, show_body=False).items() if not k.startswith("@odata.")}
    skills = skillset.get("skills") or []
    triple = next((s for s in skills if s.get("@odata.type") == "#Microsoft.Skills.Graph.TripleExtractionSkill"), None)
    if triple is None:
        raise ValueError(f"{skillset_name} has no TripleExtractionSkill")
    text_input = next((i for i in triple.get("inputs", []) if i.get("name") == "text"), None)
    if text_input is None:
        raise ValueError(f"{skillset_name} TripleExtractionSkill has no 'text' input")
    target_source = "/document/pages/*/contextualized_page"
    if (text_input.get("source") == target_source
            and any(s.get("name") == "CallIdAsList" for s in skills)
            and any(s.get("name") == "AttachCallContext" for s in skills)):
        return False
    skills = [s for s in skills if s.get("name") not in ("CallIdAsList", "AttachCallContext")]
    split_call = {
        "@odata.type": "#Microsoft.Skills.Text.SplitSkill",
        "name": "CallIdAsList",
        "description": "Wrap Blob call_id metadata in a single-item list for MergeSkill",
        "context": "/document",
        "defaultLanguageCode": "en",
        "textSplitMode": "pages",
        "maximumPageLength": 300,
        "pageOverlapLength": 0,
        "unit": "characters",
        "inputs": [{"name": "text", "source": "/document/call_id"}],
        "outputs": [{"name": "textItems", "targetName": "call_id_list"}],
    }
    merge_call = {
        "@odata.type": "#Microsoft.Skills.Text.MergeSkill",
        "name": "AttachCallContext",
        "description": "Append transcript call_id to each chunk for graph extraction only",
        "context": "/document/pages/*",
        "insertPreTag": "\n[Earnings call transcript: Microsoft ",
        "insertPostTag": "]",
        "inputs": [
            {"name": "text", "source": "/document/pages/*"},
            {"name": "itemsToInsert", "source": "/document/call_id_list"},
        ],
        "outputs": [{"name": "mergedText", "targetName": "contextualized_page"}],
    }
    triple_idx = next(i for i, s in enumerate(skills) if s.get("@odata.type") == "#Microsoft.Skills.Graph.TripleExtractionSkill")
    text_input["source"] = target_source
    skills[triple_idx:triple_idx] = [split_call, merge_call]
    skillset["skills"] = skills
    search.put(path, skillset, show_body=False)
    return True


def reindex(search: Search, indexer: str) -> None:
    path = f"/indexers('{indexer}')"
    indexer_def = {k: v for k, v in search.get(path, show_body=False).items() if not k.startswith("@odata.")}
    if not indexer_def.get("disabled"):
        indexer_def["disabled"] = True
        search.put(path, indexer_def, show_body=False)
    for _ in range(36):
        if (search.get(f"{path}/status", show_body=False).get("lastResult") or {}).get("status") != "inProgress":
            break
        time.sleep(5)
    search.post(path + "/reset", {}, ok=(200, 202, 204), show_body=False)
    indexer_def = {k: v for k, v in search.get(path, show_body=False).items() if not k.startswith("@odata.")}
    indexer_def["disabled"] = False
    search.put(path, indexer_def, show_body=False)
    try:
        search.post(path + "/run", {}, ok=(200, 202, 204), show_body=False)
    except SearchError as exc:
        if exc.status != 409:
            raise


def verify_metadata(search: Search, index: str) -> list[str]:
    manifest = json.loads((state.ROOT / "data" / "corpus_manifest.json").read_text())["transcripts"]
    missing = []
    for entry in manifest:
        match = re.fullmatch(r"FY(\d{2})Q[1-4]", entry["id"])
        if not match:
            raise ValueError(f"Invalid call id in corpus manifest: {entry['id']}")
        fiscal_year = str(2000 + int(match.group(1)))
        result = search.post(f"/indexes('{index}')/docs/search", {
            "search": "*", "top": 0, "count": True,
            "filter": f"call_id eq '{entry['id']}' and fiscal_year eq '{fiscal_year}'",
        }, show_body=False)
        if not result.get("@odata.count"):
            missing.append(entry["id"])
    return missing


def wait(search: Search, path: str, created: dict, total: int, timeout: float) -> dict:
    deadline, last_line, started = time.monotonic() + timeout, None, time.monotonic()
    print(f"   Polling GET {path}/status and GET /indexers('{created['indexer']}')/status every 30s")
    search = Search(search.endpoint, verbose=False)
    while time.monotonic() < deadline:
        status = search.get(path + "/status")
        result = search.get(f"/indexers('{created['indexer']}')/status").get("lastResult") or {}
        line = (f"indexer {result.get('status', 'pending')}: {result.get('itemsProcessed') or 0}/{total} "
                f"transcripts, {result.get('itemsFailed') or 0} failed")
        if line != last_line:
            print(f"   [{(time.monotonic() - started) / 60:5.1f} min] {line}", flush=True)
            last_line = line
        else:
            console(f"   ... {time.strftime('%H:%M:%S')} still {result.get('status', 'pending')}")
        last = status.get("lastSynchronizationState") or {}
        if last.get("endTime") and not status.get("currentSynchronizationState"):
            if last.get("itemsUpdatesFailed") or last.get("errors"):
                raise RuntimeError(f"Synchronisation finished with failures: {last}")
            return status
        time.sleep(30)
    raise TimeoutError("The graph is still building. Re-run this script to keep watching.")


def count(search: Search, index: str) -> int:
    return search.post(f"/indexes('{index}')/docs/search", {"search": "*", "top": 0, "count": True},
                       show_body=False)["@odata.count"]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ontology", type=Path, default=DEFAULT)
    p.add_argument("--parallelism", type=int, default=2, help="pageDegreeOfParallelism for extraction")
    p.add_argument("--no-wait", action="store_true")
    p.add_argument("--reindex", action="store_true",
                   help="force a full indexer reset and run (for changed Blob metadata)")
    p.add_argument("--delete", action="store_true")
    p.add_argument("--timeout-minutes", type=float, default=180)
    args = p.parse_args()

    cfg = state.load()
    search = Search(cfg["searchEndpoint"])
    version = args.ontology.stem
    name = f"ks-{version}"
    path = f"/knowledgesources('{name}')"
    total = len(json.loads((state.ROOT / "data" / "corpus_manifest.json").read_text())["transcripts"])

    if args.delete:
        with run("05_entity_graph_delete", f"Delete {name}"):
            note("Deleting a managed knowledge source also deletes the indexes, indexer, skillset and data source it made.")
            search.delete(path)
        return

    with run("05_entity_graph", f"Entity graph from {version}"):
        created_new = False
        step("Validate the ontology")
        document, summary, compact = ontology.load(args.ontology)
        print(f"   {len(summary['classes'])} entity types, {len(summary['relationships'])} relationships, "
              f"{len(summary['attributes'])} attributes")

        step(f"Create knowledge source {name}")
        try:
            existing = search.get(path, show_body=False)
        except SearchError as exc:
            if exc.status != 404:
                raise
            existing = None
        if existing:
            sent = existing["azureBlobParameters"]["graphExtraction"]["ontology"]["value"]
            if json.loads(sent) != document:
                raise SystemExit(f"{name} already exists with a different ontology. Save your changes as a new "
                                 "version (for example earnings-v2.jsonld) and pass --ontology.")
            note("Already exists with this ontology; watching it instead of recreating it. Its definition:")
            show({k: v for k, v in existing.items() if not k.startswith("@")})
        else:
            body = definition(cfg, name, version, compact, args.parallelism)
            note("chatCompletionModel extracts triples; embeddingModel vectorises chunks; graphExtraction turns "
                 "the graph on. Omitting networkAccessMode means Search uses Blob's public endpoint.")
            show(body)
            search.put(path, body, show_body=False)
            created_new = True
        ks = search.get(path)
        created = save_generated(search, ks)

        step("Configure metadata projection, call context, and indexer schedule")
        disable_schedule(search, created["indexer"])
        projection_changed = ensure_metadata_projection(search, created)
        context_changed = ensure_call_context_skill(search, created["skillset"])
        save_generated(search, search.get(path))

        step("What Search generated (saved to artifacts/pipeline/)")
        for key, value in created.items():
            print(f"   {key:<12} {value}")
        skills = state.load_artifact("pipeline/skillset")["skills"]
        for skill in skills:
            print(f"   skill: {skill['@odata.type'].rsplit('.', 1)[-1]:<28} {(skill.get('description') or '')[:70]}")
        note("Split into pages, embed each page, extract triples from each page, then project pages into the "
             "chunk index and triples into the graph index.")
        state.update(knowledgeSource=name, ontologyVersion=version, chunkIndex=created.get("index"),
                     graphIndex=created.get("graphIndex"))

        if args.no_wait:
            print("\n   Not waiting. Re-run without --no-wait to watch progress.")
            return

        needs_reindex = args.reindex or projection_changed or context_changed
        if needs_reindex:
            step("Reindex with call_id context and metadata projection")
            reindex(search, created["indexer"])
        step(f"Wait for extraction over {total} transcripts")
        status = wait(search, path, created, total, args.timeout_minutes * 60)
        missing = verify_metadata(search, created["index"])
        if missing and not needs_reindex:
            note("Metadata coverage is incomplete; resetting the indexer once to apply the projection.")
            reindex(search, created["indexer"])
            status = wait(search, path, created, total, args.timeout_minutes * 60)
            missing = verify_metadata(search, created["index"])
        if missing:
            raise RuntimeError(f"Metadata projection missing for {len(missing)} calls: {', '.join(missing)}")
        note(f"Verified fiscal_year and call_id on chunks from all {total} transcripts.")
        last = status["lastSynchronizationState"]
        print(f"   finished {last['endTime']}: {last['itemsUpdatesProcessed']} processed, "
              f"{last['itemsUpdatesFailed']} failed")
        state.save_artifact("pipeline/status", status)
        state.save_artifact("pipeline/indexer_status", search.get(f"/indexers('{created['indexer']}')/status"))

        step("Result")
        chunks, edges = count(search, created["index"]), count(search, created["graphIndex"])
        print(f"   {chunks:,} chunks in {created['index']}")
        print(f"   {edges:,} triples in {created['graphIndex']}")
        state.update(chunkCount=chunks, tripleCount=edges)
        note("Next: scripts/06_explore_graph.py exports entities and triples and runs GQL with provenance.")


if __name__ == "__main__":
    main()
