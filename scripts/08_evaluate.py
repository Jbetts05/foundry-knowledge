"""Step 08: is the graph worth it? Ask the same questions with and without it.

    python scripts/08_evaluate.py                       # every arm, every question
    python scripts/08_evaluate.py --questions Q1,L1     # a subset (merged into the saved results)
    python scripts/08_evaluate.py --arms hybrid,kb_graph

What it does
    1. Makes sure the comparison resources exist:
         ks-earnings-plain   a searchIndex knowledge source over the SAME chunk index, with no graph
         kb-earnings-plain   a Knowledge Base over it
         kb-earnings-graph   a Knowledge Base over the graph knowledge source from step 05
    2. Runs every question through every retrieval arm (lab/retrieval.py). Each arm only retrieves;
       one shared prompt and model answer from what was retrieved, so the arms differ only in
       what they found.
    3. Grades each answer against the expected items with an LLM judge, and measures
       evidence (did it read the right transcripts?), grounding tokens and latency.
    4. Saves artifacts/eval/results.json for the explorer app.

Questions
    eval/seed_questions.json   Q1-Q5, from Microsoft's Foundry IQ skills plugin (CDLA-Permissive-2.0)
    eval/lab_questions.json    L1-L5, written for this lab: an older call, cross-call aggregation
                               and a second false premise
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lab import state  # noqa: E402
from lab.retrieval import ARM_BY_ID, ARMS, Config, judge, named_calls, run_arm  # noqa: E402
from lab.runlog import note, run, step  # noqa: E402
from lab.search import Search, SearchError  # noqa: E402

QUESTION_FILES = ["eval/seed_questions.json", "eval/lab_questions.json"]
RETRIEVAL_INSTRUCTIONS = (
    # The wording Microsoft's Foundry IQ skills plugin gives a Knowledge Base that has a graph source.
    "Use *_graph_search tools for structured questions about entities, their properties, and relationships, "
    "including finding entities that meet specific criteria or tracing connections. Use relevance-based search "
    "tools to find information by topic, meaning, or wording, including supporting passages and broader "
    "context. Combine both approaches when entity and relationship findings benefit from contextual evidence. "
    "Express graph requests as natural-language questions describing the entities, relationships, and "
    "criteria sought."
)


def category(q: dict) -> str:
    if q.get("wrong_premise"):
        return "wrong premise"
    return "one call" if len(named_calls(q["question"])) == 1 else (
        "several calls" if named_calls(q["question"]) else "whole collection")


def model(cfg: Config) -> dict:
    return {"kind": "azureOpenAI", "azureOpenAIParameters": {
        "resourceUri": cfg.openai_endpoint.rstrip("/"), "deploymentId": cfg.chat_deployment,
        "modelName": cfg.chat_deployment}}


def _clean(value):
    """Drop nulls the service fills in, so a definition can be compared with what we would PUT."""
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if v is not None and not k.startswith("@")}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


def ensure(search: Search, path: str, body: dict, why: str) -> None:
    try:
        current = _clean(search.get(path, show_body=False))
    except SearchError as exc:
        if exc.status != 404:
            raise
        current = None
    wanted = _clean({k: v for k, v in body.items() if k != "name"})
    if current and all(current.get(k) == v for k, v in wanted.items()):
        note(f"{body['name']} already matches; leaving it. {why}")
        return
    note(f"{'Updating' if current else 'Creating'} {body['name']}. {why}")
    search.put(path, body)


def ensure_resources(search: Search, cfg: Config) -> None:
    step("Comparison resources")
    ensure(search, f"/knowledgesources('{cfg.plain_knowledge_source}')", {
        "name": cfg.plain_knowledge_source, "kind": "searchIndex",
        "description": "Same chunk index, no graph.",
        "searchIndexParameters": {
            "searchIndexName": cfg.chunk_index, "semanticConfigurationName": cfg.semantic_config,
            "sourceDataFields": [{"name": "uid"}, {"name": "blob_url"}, {"name": "snippet"}],
            "searchFields": [{"name": "snippet"}]}},
        "A searchIndex knowledge source reads an existing index and adds nothing to it, so the "
        "'no graph' Knowledge Base sees exactly the chunks the graph one does.")
    common = {"outputMode": "extractiveData", "models": [model(cfg)], "retrievalReasoningEffort": {"kind": "low"}}
    ensure(search, f"/knowledgebases('{cfg.kb_plain}')", {
        "name": cfg.kb_plain, "knowledgeSources": [{"name": cfg.plain_knowledge_source}], **common},
        "extractiveData returns retrieved content, not an answer: the lab answers it with the shared prompt.")
    ensure(search, f"/knowledgebases('{cfg.kb_graph}')", {
        "name": cfg.kb_graph, "knowledgeSources": [{"name": cfg.graph_knowledge_source}],
        "retrievalInstructions": RETRIEVAL_INSTRUCTIONS, **common},
        "retrievalInstructions tell the planner when graph_search is the right tool.")
    state.update(plainKnowledgeSource=cfg.plain_knowledge_source, kbPlain=cfg.kb_plain,
                 kbGraph=cfg.kb_graph, semanticConfig=cfg.semantic_config)


def evidence_scores(q: dict, sources: list[dict]) -> tuple[float | None, float | None]:
    """(evidenceHit, scopePrecision) for questions about specific transcripts.

    evidenceHit     share of the expected transcripts that at least one passage came from
    scopePrecision  share of passages that came from an expected transcript (off-call noise)
    """
    expected = {e.removesuffix(".txt") for e in q.get("expected_evidence") or []}
    passages = [s for s in sources if s.get("transcript")]
    if not expected:
        return None, None
    got = {s["transcript"] for s in passages}
    hit = len(expected & got) / len(expected)
    precision = sum(s["transcript"] in expected for s in passages) / len(passages) if passages else 0.0
    return round(hit, 3), round(precision, 3)


def ask(search: Search, cfg: Config, q: dict, arm_ids: list[str]) -> dict:
    cache: dict = {}
    results = {}
    for arm_id in arm_ids:
        res = run_arm(search, cfg, arm_id, q["question"], cache)
        if not res.get("error"):
            res.update(judge(cfg, q, res["answer"]))
            res["evidenceHit"], res["scopePrecision"] = evidence_scores(q, res["sources"])
        results[arm_id] = res
    return results


def report(q: dict, results: dict) -> None:
    step(f"{q['id']} [{category(q)}] {q['question']}")
    for arm_id, res in results.items():
        if res.get("error"):
            print(f"   {arm_id:<14} ERROR {res['error'][:200]}")
            continue
        kinds = {}
        for s in res["sources"]:
            kinds[s["via"]] = kinds.get(s["via"], 0) + 1
        transcripts = sorted({s["transcript"] for s in res["sources"] if s.get("transcript")})
        premise = "" if res.get("premiseHandled") is None else f"  premise {'OK' if res['premiseHandled'] else 'MISSED'}"
        print(f"   {arm_id:<14} recall {res['recall']:.2f}{premise}  {res['latencyMs'] / 1000:5.1f}s  "
              f"grounding {res['groundingTokens']:>6} tok  kb {res['kbTokens']:>6} tok  sources {kinds}")
        print(f"   {'':<14} transcripts {', '.join(transcripts[:8])}{' ...' if len(transcripts) > 8 else ''}"
              + (f"  scope: {res['scope']}" if res.get("scope") else ""))
        for gq in res.get("graphQueries") or []:
            print(f"   {'':<14} GQL [{gq.get('outcome')}] {(gq.get('gql') or '')[:160]}")
            if gq.get("warning"):
                print(f"   {'':<14}     warning: {gq['warning'][:160]}")
            if gq.get("scoped"):
                print(f"   {'':<14}     scoped: {gq['scoped']}")
        missed = [item for item, ok in zip(q["expected_answer"], res["covered"]) if not ok]
        if missed:
            print(f"   {'':<14} missed: {', '.join(missed)[:200]}")


def aggregate(questions: list[dict], results: dict, arm_ids: list[str]) -> dict:
    def mean(values):
        values = [v for v in values if v is not None]
        return round(statistics.mean(values), 3) if values else None

    out = {}
    for arm_id in arm_ids:
        cells = [(q, results[q["id"]][arm_id]) for q in questions
                 if arm_id in results.get(q["id"], {})]
        ok = [(q, r) for q, r in cells if not r.get("error")]
        premise = [r["premiseHandled"] for q, r in ok if q.get("wrong_premise")]
        out[arm_id] = {
            "questions": len(cells), "errors": len(cells) - len(ok),
            "meanRecall": mean(r["recall"] for _, r in ok),
            "recallByCategory": {c: mean(r["recall"] for q, r in ok if category(q) == c)
                                 for c in sorted({category(q) for q, _ in ok})},
            "premiseHandled": f"{sum(bool(p) for p in premise)}/{len(premise)}" if premise else None,
            "meanEvidenceHit": mean(r.get("evidenceHit") for _, r in ok),
            "meanScopePrecision": mean(r.get("scopePrecision") for _, r in ok),
            "meanLatencyMs": mean(r["latencyMs"] for _, r in ok),
            "meanGroundingTokens": mean(r["groundingTokens"] for _, r in ok),
            "meanKbTokens": mean(r["kbTokens"] for _, r in ok),
            "graphQueries": sum(len(r.get("graphQueries") or []) for _, r in ok),
        }
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--questions", help="comma-separated question ids (default: all)")
    parser.add_argument("--arms", help="comma-separated arm ids (default: all available)")
    parser.add_argument("--workers", type=int, default=3, help="questions to run in parallel")
    args = parser.parse_args()

    with run("08_evaluate", "Graph vs no graph on the same questions"):
        st = state.load()
        cfg = Config.from_state(st, state.load_artifact("ontology")["summary"])
        search = Search(cfg.search_endpoint)

        step("Questions and arms")
        questions = []
        for path in QUESTION_FILES:
            data = json.loads((state.ROOT / path).read_text(encoding="utf-8"))
            for q in data["questions"]:
                questions.append({**q, "source": path, "category": category(q)})
        wanted = set(args.questions.split(",")) if args.questions else None
        todo = [q for q in questions if not wanted or q["id"] in wanted]
        arm_ids = [a.id for a in ARMS if (not a.needs_topics or cfg.topics)]
        if args.arms:
            arm_ids = [a for a in args.arms.split(",") if a in ARM_BY_ID]
        for q in todo:
            print(f"   {q['id']:<4} {q['category']:<17} {q['question']}")
        for arm_id in arm_ids:
            print(f"   arm {arm_id:<14} {ARM_BY_ID[arm_id].description}")
        skipped = [a.id for a in ARMS if a.needs_topics and not cfg.topics]
        if skipped:
            note(f"Skipping {', '.join(skipped)}: topic retrieval is not configured yet (scripts/07_topics.py).")

        ensure_resources(search, cfg)

        step(f"Run {len(todo)} questions x {len(arm_ids)} arms ({args.workers} questions at a time)")
        note("Each arm retrieves; the same prompt and model answer; a judge marks each expected item.")
        note("Each question is saved as soon as it finishes, so an interrupted run keeps its progress.")
        quiet = Search(cfg.search_endpoint, verbose=False)
        new, failed = {}, []
        with ThreadPoolExecutor(args.workers) as pool:
            futures = {pool.submit(ask, quiet, cfg, q, arm_ids): q for q in todo}
            for fut in as_completed(futures):
                q = futures[fut]
                try:
                    new[q["id"]] = fut.result()
                except Exception as e:  # keep the other questions going
                    failed.append(q["id"])
                    print(f"   {q['id']} FAILED: {type(e).__name__}: {str(e)[:200]}")
                    continue
                save(questions, {q["id"]: new[q["id"]]}, cfg)
                print(f"   {q['id']} done ({len(new)}/{len(todo)}), saved")
        for q in todo:
            if q["id"] in new:
                report(q, new[q["id"]])

        summary, path = save(questions, {}, cfg)

        step("Summary")
        print(f"   {'arm':<14} {'recall':>6} {'premise':>7} {'evidence':>8} {'on-call':>7} "
              f"{'latency':>8} {'grounding':>9} {'kb tok':>7} {'GQL':>4}")
        for arm_id, a in summary.items():
            def fmt(v, spec):
                return format(v, spec) if v is not None else "-"
            print(f"   {arm_id:<14} {fmt(a['meanRecall'], '6.2f')} {a['premiseHandled'] or '-':>7} "
                  f"{fmt(a['meanEvidenceHit'], '8.2f')} {fmt(a['meanScopePrecision'], '7.2f')} "
                  f"{fmt(a['meanLatencyMs'] and a['meanLatencyMs'] / 1000, '7.1f')}s "
                  f"{fmt(a['meanGroundingTokens'], '9.0f')} {fmt(a['meanKbTokens'], '7.0f')} {a['graphQueries']:>4}")
            print(f"   {'':<14} by category: " + ", ".join(
                f"{c} {v:.2f}" for c, v in a["recallByCategory"].items() if v is not None))
        note("recall = share of expected items the judge found in the answer; evidence = share of the "
             "expected transcripts retrieved; on-call = share of passages from those transcripts.")
        print(f"   saved {path.relative_to(state.ROOT)}")
        if failed:
            raise RuntimeError(f"{len(failed)} question(s) failed: re-run them with --questions {','.join(failed)}")


def save(questions: list[dict], new: dict, cfg: Config) -> tuple[dict, Path]:
    """Merge new results into artifacts/eval/results.json and recompute the scoreboard."""
    previous = state.load_artifact("eval/results") if (state.ARTIFACTS / "eval/results.json").exists() else {}
    results = {q["id"]: dict(q.get("results", {})) for q in previous.get("questions", [])}
    for qid, arms in new.items():
        results.setdefault(qid, {}).update(arms)
    all_arms = [a.id for a in ARMS if any(a.id in r for r in results.values())]
    summary = aggregate(questions, results, all_arms)
    payload = {
        "arms": [{"id": a.id, "label": a.label, "description": a.description} for a in ARMS if a.id in all_arms],
        "questions": [{k: q[k] for k in ("id", "question", "category", "expected_answer", "expected_evidence",
                                          "hops", "wrong_premise", "source")} | {"results": results.get(q["id"], {})}
                      for q in questions if q["id"] in results],
        "aggregate": summary,
        "model": cfg.chat_deployment,
    }
    return summary, state.save_artifact("eval/results", payload)


if __name__ == "__main__":
    main()
