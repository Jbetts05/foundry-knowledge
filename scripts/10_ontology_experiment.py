"""Compare an exported ontology with the active one without switching the explorer.

    python scripts/10_ontology_experiment.py --ontology ontology/earnings-v2.jsonld
    python scripts/10_ontology_experiment.py --ontology ontology/earnings-v2.jsonld --phase build
    python scripts/10_ontology_experiment.py --ontology ontology/earnings-v2.jsonld --phase evaluate

Creates a separate managed knowledge source and Knowledge Bases. Reuses steps 05 and 08:
same corpus, extraction model, retrieval settings, answerer, judge and main-suite questions.
Runs fresh RAG and RAG + Entities for both ontologies; topics and lab scoping are excluded.
Saves checkpoints under artifacts/experiments/<ontology-name>/, never artifacts/eval/results.json.
Re-running resumes missing or failed answers. It does not refine the ontology on the test questions.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, replace
from datetime import datetime, timezone
import hashlib
import importlib
import json
from pathlib import Path
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lab import ontology, state  # noqa: E402
from lab.graph import page_through  # noqa: E402
from lab.retrieval import ANSWER_PROMPT, JUDGE_PROMPT, Config, schema_hint  # noqa: E402
from lab.runlog import note, run, step  # noqa: E402
from lab.search import Search, SearchError  # noqa: E402

build = importlib.import_module("scripts.05_entity_graph")
evaluate = importlib.import_module("scripts.08_evaluate")
ARMS = ["kb_plain", "kb_graph"]


def digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def candidate_config(base: Config, name: str, created: dict, summary: dict) -> Config:
    cfg = replace(
        base, chunk_index=created["index"], graph_index=created["graphIndex"],
        graph_knowledge_source=f"ks-{name}", plain_knowledge_source=f"ks-{name}-plain",
        kb_graph=f"kb-{name}-graph", kb_plain=f"kb-{name}-plain",
        semantic_config=f"ks-{name}-semantic-configuration", topics=False,
        schema_hint=schema_hint(summary),
    )
    for field in ("chunk_index", "graph_index", "graph_knowledge_source", "plain_knowledge_source",
                  "kb_graph", "kb_plain"):
        if getattr(cfg, field) == getattr(base, field):
            raise ValueError(f"Experiment would reuse the active {field}; choose a new ontology name.")
    return cfg


def disable_schedule(search: Search, indexer_name: str) -> bool:
    """Clear the default daily P1D schedule on static-corpus experiment indexers to avoid drift."""
    path = f"/indexers('{indexer_name}')"
    indexer = {k: v for k, v in search.get(path, show_body=False).items() if not k.startswith("@odata.")}
    if indexer.get("schedule") is None:
        return False
    indexer["schedule"] = None
    search.put(path, indexer, show_body=False)
    return True


def ensure_call_context_skill(search: Search, skillset_name: str) -> bool:
    """Feed each chunk's call_id into TripleExtractionSkill without altering indexed chunk snippets."""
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


def reset_and_run(search: Search, indexer_name: str) -> None:
    """Pause any active run, reset while disabled (race-free), then re-enable and run."""
    path = f"/indexers('{indexer_name}')"
    indexer = {k: v for k, v in search.get(path, show_body=False).items() if not k.startswith("@odata.")}
    if not indexer.get("disabled"):
        indexer["disabled"] = True
        search.put(path, indexer, show_body=False)
    for _ in range(36):
        if (search.get(f"{path}/status", show_body=False).get("lastResult") or {}).get("status") != "inProgress":
            break
        time.sleep(5)
    search.post(path + "/reset", {}, ok=(200, 202, 204), show_body=False)
    indexer = {k: v for k, v in search.get(path, show_body=False).items() if not k.startswith("@odata.")}
    indexer["disabled"] = False
    search.put(path, indexer, show_body=False)
    try:
        search.post(path + "/run", {}, ok=(200, 202, 204), show_body=False)
    except SearchError as exc:
        if exc.status != 409:
            raise


def delete_candidate(search: Search, name: str) -> None:
    step(f"Delete existing isolated candidate {name}")
    for path in (f"/knowledgebases('kb-{name}-graph')", f"/knowledgebases('kb-{name}-plain')",
                 f"/knowledgesources('ks-{name}-plain')", f"/knowledgesources('ks-{name}')"):
        search.delete(path, show_body=False)


def prepare(search: Search, st: dict, name: str, document: dict, compact: str,
            prefix: str, timeout: float, *, create: bool, replace_existing: bool = False,
            parallelism: int = 8) -> dict:
    path = f"/knowledgesources('ks-{name}')"
    if f"ks-{name}" == st["knowledgeSource"]:
        raise ValueError("The candidate cannot be the active ontology.")
    if replace_existing and create:
        delete_candidate(search, name)
    created_new = False
    try:
        ks = search.get(path, show_body=False)
    except SearchError as exc:
        if exc.status != 404 or not create:
            raise
        step(f"Create isolated knowledge source ks-{name}")
        source = search.get(f"/knowledgesources('{st['knowledgeSource']}')", show_body=False)
        params = source["azureBlobParameters"]
        body = {
            "name": f"ks-{name}", "kind": "azureBlob", "resultsProcessing": source["resultsProcessing"],
            "description": f"Isolated ontology experiment: {name}",
            "azureBlobParameters": {
                "connectionString": f"ResourceId={st['storageId']}",
                "containerName": params["containerName"],
                "ingestionParameters": params["ingestionParameters"],
                "graphExtraction": {
                    **params["graphExtraction"],
                    "pageDegreeOfParallelism": parallelism,
                    "ontology": {"kind": "inline", "name": name, "value": compact},
                },
            },
        }
        search.put(path, body, show_body=False)
        ks = search.get(path, show_body=False)
        created_new = True
    params = ks["azureBlobParameters"]
    if json.loads(params["graphExtraction"]["ontology"]["value"]) != document:
        raise ValueError("Existing experiment source uses another ontology; pass --replace to rebuild in place.")
    original = search.get(f"/knowledgesources('{st['knowledgeSource']}')", show_body=False)["azureBlobParameters"]
    for key in ("connectionString", "containerName", "ingestionParameters"):
        if params[key] != original[key]:
            raise ValueError(f"Candidate and original differ in {key}; this would confound the comparison.")
    settings = lambda p: {k: v for k, v in p["graphExtraction"].items() if k not in ("ontology", "pageDegreeOfParallelism")}
    if settings(params) != settings(original):
        raise ValueError("Candidate and original differ in graph extraction settings beyond the ontology.")
    created = params["createdResources"]
    pipeline_changed = False
    if create:
        if disable_schedule(search, created["indexer"]):
            note(f"Disabled daily schedule on {created['indexer']}.")
        if build.ensure_metadata_projection(search, created):
            pipeline_changed = True
        if ensure_call_context_skill(search, created["skillset"]):
            note(f"Wired call_id context into TripleExtractionSkill on {created['skillset']} (chunk snippets unchanged).")
            pipeline_changed = True
    state.save_artifact(f"{prefix}/pipeline/knowledge_source", ks)
    for kind, key in build.GENERATED:
        if created.get(key):
            state.save_artifact(f"{prefix}/pipeline/{key}", search.get(f"/{kind}('{created[key]}')"))
    total = len(json.loads((state.ROOT / "data" / "corpus_manifest.json").read_text())["transcripts"])
    indexer_def = search.get(f"/indexers('{created['indexer']}')", show_body=False)
    if create and (pipeline_changed or indexer_def.get("disabled")):
        step(f"Reindex {created['indexer']} with call_id context and metadata projection")
        reset_and_run(search, created["indexer"])
    status = build.wait(search, path, created, total, timeout * 60)
    state.save_artifact(f"{prefix}/pipeline/status", status)
    last = search.get(f"/indexers('{created['indexer']}')/status")["lastResult"]
    warnings = last.get("warnings") or []
    state.save_artifact(f"{prefix}/pipeline/indexer_diagnostics", {
        "status": last["status"], "itemsProcessed": last.get("itemsProcessed"),
        "itemsFailed": last.get("itemsFailed"), "errors": last.get("errors"),
        "returnedWarningCount": len(warnings),
        "warningNames": dict(Counter(w.get("name", "unknown") for w in warnings)),
        "warningSamples": warnings[:5],
    })
    if warnings:
        note(f"Indexer status returned {len(warnings)} warning records; counts and examples saved with the experiment.")
    counts = {"chunks": build.count(search, created["index"]),
              "triples": build.count(search, created["graphIndex"])}
    if not counts["chunks"] or not counts["triples"]:
        raise RuntimeError(f"Extraction produced an empty index: {counts}")
    state.save_artifact(f"{prefix}/pipeline/counts", counts)
    print(f"   Candidate: {counts['chunks']:,} chunks, {counts['triples']:,} triples")
    return created


def verify_passages(search: Search, base: Config, candidate: Config) -> dict:
    step("Verify identical source passages")
    sets = {}
    for name, cfg in (("v1", base), ("v2", candidate)):
        rows = page_through(search, cfg.chunk_index, "uid,blob_url,snippet", "uid")
        sets[name] = Counter((r["blob_url"], r["snippet"]) for r in rows)
    if sets["v1"] != sets["v2"]:
        raise RuntimeError("The two chunk indexes differ in content or multiplicity; do not score as ontology-only.")
    report = {"identical": True, "chunks": sets["v1"].total(),
              "transcripts": len({url for url, _ in sets["v1"]})}
    print(f"   Identical: {report['chunks']:,} passages across {report['transcripts']} transcripts")
    return report


def verify_retrieval_settings(search: Search, base: Config, candidate: Config) -> None:
    for field in ("kb_plain", "kb_graph"):
        original = search.get(f"/knowledgebases('{getattr(base, field)}')")
        generated = search.get(f"/knowledgebases('{getattr(candidate, field)}')")
        for key in ("models", "outputMode", "retrievalReasoningEffort", "retrievalInstructions"):
            if original.get(key) != generated.get(key):
                raise ValueError(f"The two {field} resources differ in {key}; do not compare yet.")


def run_evaluation(search: Search, configs: dict[str, Config], questions: list[dict], prefix: str,
                   identity: dict, workers: int, wanted: set[str] | None) -> dict:
    artifact = f"{prefix}/results"
    previous = state.load_artifact(artifact) if (state.ARTIFACTS / f"{artifact}.json").exists() else {}
    if previous and previous.get("identity") != identity:
        raise ValueError("Experiment inputs changed; use a new experiment instead of merging incompatible answers.")
    results = previous.get("results", {})
    payload = {
        "identity": identity, "startedAt": previous.get("startedAt") or datetime.now(timezone.utc).isoformat(),
        "questions": questions, "arms": ARMS, "results": results,
    }

    def save() -> None:
        payload["aggregate"] = {version: evaluate.aggregate(questions, cells, ARMS)
                                for version, cells in results.items()}
        payload["graphDiagnostics"] = {}
        for version, questions_results in results.items():
            graph = [cells["kb_graph"] for cells in questions_results.values()
                     if cells.get("kb_graph") and not cells["kb_graph"].get("error")]
            payload["graphDiagnostics"][version] = {
                "answersWithGraphSources": sum(any(s["via"] == "graph" for s in r["sources"]) for r in graph),
                "queryOutcomes": dict(Counter(g.get("outcome") or "unspecified" for r in graph
                                              for g in r.get("graphQueries", []))),
            }
        payload["updatedAt"] = datetime.now(timezone.utc).isoformat()
        state.save_artifact(artifact, payload)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {}
        for q in questions:
            if wanted and q["id"] not in wanted:
                continue
            for version, cfg in configs.items():
                saved = results.setdefault(version, {}).setdefault(q["id"], {})
                missing = [arm for arm in ARMS if not saved.get(arm) or saved[arm].get("error")]
                if missing:
                    futures[pool.submit(evaluate.ask, search, cfg, q, missing)] = (version, q, missing)
        print(f"   {len(futures)} question/ontology jobs ({workers} at a time)")
        for future in as_completed(futures):
            version, q, missing_arms = futures[future]
            try:
                cells, _ = future.result()
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
                results[version][q["id"]].update({arm: {"error": error} for arm in missing_arms})
                print(f"   {version}/{q['id']} FAILED: {error}")
                save()
                continue
            results[version][q["id"]].update(cells)
            save()
            print(f"   {version}/{q['id']} saved")
            evaluate.report(q, cells, None)
    save()
    missing = [(v, q["id"], a) for v in configs for q in questions for a in ARMS
               if not results.get(v, {}).get(q["id"], {}).get(a)
               or results[v][q["id"]][a].get("error")]
    payload["complete"] = not missing
    payload["missingOrFailed"] = missing
    save()
    if missing and not wanted:
        raise RuntimeError(f"Evaluation incomplete: {missing}. Re-run to retry only missing/failed cells.")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ontology", type=Path, required=True)
    parser.add_argument("--phase", choices=("all", "build", "evaluate"), default="all")
    parser.add_argument("--replace", action="store_true",
                        help="delete and rebuild an existing isolated candidate in place")
    parser.add_argument("--parallelism", type=int, default=8,
                        help="pageDegreeOfParallelism for triple extraction")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--questions", help="optional comma-separated main-suite IDs for a smoke run")
    parser.add_argument("--timeout-minutes", type=float, default=180)
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be positive")
    name = args.ontology.stem
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,40}", name):
        parser.error("ontology filename must be a lowercase resource-safe name")
    protected = [state.STATE_FILE, state.ARTIFACTS / "ontology.json", state.ARTIFACTS / "eval/results.json"]
    before = {p: file_hash(p) for p in protected}
    with run("10_ontology_experiment", f"Isolated test of {name}", append=True):
        try:
            st = state.load()
            document, summary, _ = ontology.load(args.ontology)
            extraction_document = ontology.for_search(document)
            compact = json.dumps(extraction_document, separators=(",", ":"), ensure_ascii=False)
            base = replace(Config.from_state(st, state.load_artifact("ontology")["summary"]), topics=False)
            questions = [q for q in evaluate.load_questions() if "main" in q["suite"]]
            wanted = set(args.questions.split(",")) if args.questions else None
            if wanted and wanted - {q["id"] for q in questions}:
                raise ValueError(f"Unknown main-suite questions: {sorted(wanted - {q['id'] for q in questions})}")
            prefix = f"experiments/{name}"
            state.save_artifact(f"{prefix}/ontology", {
                "document": document, "summary": summary, "submittedDocument": extraction_document,
                "serialization": "Version header omitted; local names mapped to the documented inline namespace. "
                                 "All class/property declarations, descriptions and ranges preserved.",
            })
            note(f"Candidate has {len(summary['classes'])} entity types, {len(summary['relationships'])} "
                 f"relationships and {len(summary['attributes'])} attributes. Inline serialization changes "
                 "identifiers and omits the export version header, not the extraction definitions.")
            search = Search(base.search_endpoint, verbose=False)
            created = prepare(search, st, name, extraction_document, compact, prefix, args.timeout_minutes,
                              create=args.phase != "evaluate", replace_existing=args.replace,
                              parallelism=args.parallelism)
            candidate = candidate_config(base, name, created, summary)
            passages = verify_passages(search, base, candidate)
            evaluate.ensure_resources(search, candidate, persist=False)
            verify_retrieval_settings(search, base, candidate)
            if args.phase == "build":
                return
            configs = {"v1": base, "v2": candidate}
            identity = {
                "ontologySha256": file_hash(args.ontology),
                "submittedOntologySha256": digest(extraction_document),
                "baselineOntologySha256": file_hash(state.ARTIFACTS / "ontology.json"),
                "questionsSha256": digest(questions), "answerPromptSha256": digest(ANSWER_PROMPT),
                "judgePromptSha256": digest(JUDGE_PROMPT),
                "retrievalCodeSha256": file_hash(state.ROOT / "lab" / "retrieval.py"),
                "evaluatorCodeSha256": file_hash(state.ROOT / "scripts" / "08_evaluate.py"),
                "configSha256": digest({v: asdict(c) for v, c in configs.items()}),
                "model": base.chat_deployment, "ontologyVersion": name, "passages": passages,
                "scope": "20 main-suite questions; fresh RAG and RAG + Entities; no topics or scope extensions",
            }
            note("The ontology was generated without these test questions. No question-driven refinement yet.")
            out = run_evaluation(search, configs, questions, prefix, identity, args.workers, wanted)
            step("Head-to-head")
            for version in configs:
                for arm, metrics in out["aggregate"][version].items():
                    print(f"   {version}/{arm}: correct={metrics['correct']}, "
                          f"recall={metrics['meanRecall']}, errors={metrics['errors']}, "
                          f"completed={metrics['mainQuestions']}/{len(questions)}")
            print(f"   Complete: {out['complete']}; artifacts/{prefix}/results.json")
        finally:
            if changed := [str(p.relative_to(state.ROOT)) for p, sha in before.items() if file_hash(p) != sha]:
                raise RuntimeError(f"Active lab files changed during the experiment: {changed}")


if __name__ == "__main__":
    main()
