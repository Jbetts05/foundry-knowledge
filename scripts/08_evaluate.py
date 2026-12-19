"""Step 08: is the graph worth it? Ask the same questions with and without it.

    python scripts/08_evaluate.py                       # every arm, every question
    python scripts/08_evaluate.py --questions Q1,L1     # a subset (merged into the saved results)
    python scripts/08_evaluate.py --arms hybrid,kb_graph
    python scripts/08_evaluate.py --rejudge             # re-grade the saved answers only (no retrieval)
    python scripts/08_evaluate.py --summary             # reprint the scoreboard (no model calls)

What it does
    1. Builds the call catalog (artifacts/calls.json): one row per transcript with its fiscal quarter
       and the date the call was held, read from each transcript's first lines. The scope resolver
       uses it to turn "the January 2025 call" or "the most recent call" into transcripts.
    2. Makes sure the comparison resources exist:
         ks-earnings-plain   a searchIndex knowledge source over the SAME chunk index, with no graph
         kb-earnings-plain   a Knowledge Base over it
         kb-earnings-graph   a Knowledge Base over the graph knowledge source from step 05
    3. Runs each question through the retrieval arms (lab/retrieval.py) its suite asks for. "main"
       questions run on Microsoft's three set-ups (RAG, RAG + Entities, RAG + Entities + Topics) and
       the search baselines; "scope" questions also run on the lab experiments, which resolve the
       question's calls once and filter to them. Each arm only retrieves; one shared prompt and
       model answer from what was retrieved, so the arms differ only in what they found.
    4. Grades each answer against the expected items with an LLM judge. An answer is correct when
       it states every expected item, adds no wrong items to a complete list, and corrects a false
       premise. Also measures evidence (did it read the right transcripts?), tokens and latency, and
       scores the resolver against each question's expected_scope.
    5. Saves artifacts/eval/results.json for the explorer app.

    --rejudge re-grades the answers already saved, with the current JUDGE_PROMPT, without retrieving or
    answering again: a cheap way to try a different grading rule (a few seconds per answer).
    --summary recomputes the scoreboard from the saved results and prints it.

Questions
    eval/seed_questions.json   Q1-Q5, from Microsoft's Foundry IQ skills plugin (CDLA-Permissive-2.0),
                               kept verbatim; the lab's category and expected_scope for them live
                               in lab_questions.json under seed_annotations
    eval/lab_questions.json    L1-L16, written for this lab; this original set is a structured
                               stress test dominated by analyst rosters and cross-call relationships
    eval/earnings_questions.json  E1-E9, direct questions about reported results, outlook and
                               management explanations, each grounded in one transcript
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
from lab.calls import build_catalog  # noqa: E402
from lab.retrieval import ARM_BY_ID, ARMS, BASELINES, LAB, MICROSOFT, Config, judge, run_arm  # noqa: E402
from lab.runlog import note, run, step  # noqa: E402
from lab.search import Search, SearchError  # noqa: E402

QUESTION_FILES = ["eval/seed_questions.json", "eval/lab_questions.json", "eval/earnings_questions.json"]
BENCHMARKS = {"structured_stress", "earnings_facts"}
RETRIEVAL_INSTRUCTIONS = (
    # The wording Microsoft's Foundry IQ skills plugin gives a Knowledge Base that has a graph source.
    "Use *_graph_search tools for structured questions about entities, their properties, and relationships, "
    "including finding entities that meet specific criteria or tracing connections. Use relevance-based search "
    "tools to find information by topic, meaning, or wording, including supporting passages and broader "
    "context. Combine both approaches when entity and relationship findings benefit from contextual evidence. "
    "Express graph requests as natural-language questions describing the entities, relationships, and "
    "criteria sought."
)


# Microsoft's question classes (Foundry IQ knowledge-graph blog), plus the lab's false-premise class.
CATEGORIES = ["Direct lookup", "Counting and calculating", "Source tracing", "Patterns and outliers",
              "Shared connections", "Gaps and differences", "Thematic", "False premise"]
SUITES = {"main": [a.id for a in ARMS if a.group in (MICROSOFT, BASELINES)],
          "scope": [a.id for a in ARMS if a.group == LAB]}


def category(q: dict) -> str:
    return q["category"]


def load_questions() -> list[dict]:
    """Both question files, with the lab's annotations merged onto the verbatim seed questions."""
    files = {path: json.loads((state.ROOT / path).read_text(encoding="utf-8")) for path in QUESTION_FILES}
    notes = {k: v for f in files.values() for k, v in (f.get("seed_annotations") or {}).items()
             if not k.startswith("_")}
    questions = []
    for path, data in files.items():
        for q in data["questions"]:
            q = {**q, **notes.get(q["id"], {}), "source": path}
            q.setdefault("scoring_note", None)
            if (q.get("category") not in CATEGORIES or not set(q.get("suite") or []) <= set(SUITES)
                    or not q.get("suite") or "expected_scope" not in q or "complete_list" not in q
                    or q.get("benchmark") not in BENCHMARKS):
                raise ValueError(f"{q['id']} needs a category ({', '.join(CATEGORIES)}), a suite "
                                 f"({', '.join(SUITES)}), benchmark ({', '.join(sorted(BENCHMARKS))}), "
                                 "expected_scope and complete_list")
            questions.append(q)
    return questions


def arms_for(q: dict, available: list[str]) -> list[str]:
    """The arms a question's suites ask for, in ARMS order; a lab arm also brings its twin."""
    wanted = {a for suite in q["suite"] for a in SUITES[suite]}
    wanted |= {ARM_BY_ID[a].twin for a in wanted if ARM_BY_ID[a].twin}
    return [a for a in available if a in wanted]


def is_correct(q: dict, r: dict) -> bool:
    """Every expected item, no wrong items on a complete list, and a false premise corrected."""
    return (r.get("recall") == 1 and not (q.get("complete_list") and r.get("extra"))
            and (not q.get("wrong_premise") or bool(r.get("premiseHandled"))))


def total_tokens(r: dict) -> int:
    return (r.get("groundingTokens") or 0) + (r.get("kbTokens") or 0)


def write_catalog() -> list[dict]:
    step("Call catalog")
    chunks = state.load_artifact("chunks")
    calls = build_catalog(chunks)
    state.save_artifact("calls", {
        "source": "Each transcript's first chunk: its file name gives the fiscal quarter, its header line "
                  "the date the call was held. Microsoft's fiscal year starts on 1 July.",
        "calls": calls})
    note(f"{len(calls)} calls, {calls[0]['label']} ({calls[0]['heldOn']}) to {calls[-1]['label']} "
         f"({calls[-1]['heldOn']}). The scope resolver reads this list; your own index would store these "
         "as filterable fields (fiscal_year and call_id) on every chunk; the transcript catalog "
         "continues to provide call dates and quarter descriptions.")
    undated = [c["id"] for c in calls if not c["heldOn"]]
    if undated:
        note(f"No call date found for {', '.join(undated)}: the resolver can still match them by quarter.")
    return calls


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


def ensure_resources(search: Search, cfg: Config, *, persist: bool = True) -> None:
    step("Comparison resources")
    ensure(search, f"/knowledgesources('{cfg.plain_knowledge_source}')", {
        "name": cfg.plain_knowledge_source, "kind": "searchIndex",
        "description": "Same chunk index, no graph.",
        "searchIndexParameters": {
            "searchIndexName": cfg.chunk_index, "semanticConfigurationName": cfg.semantic_config,
            "sourceDataFields": [{"name": "uid"}, {"name": "blob_url"}, {"name": "snippet"},
                                 {"name": "fiscal_year"}, {"name": "call_id"}],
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
    if persist:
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


def ask(search: Search, cfg: Config, q: dict, arm_ids: list[str]) -> tuple[dict, dict | None]:
    """Every arm on one question, in ARMS order so each scope-first arm finds its twin's result.

    Returns (results by arm, the resolved scope or None if no scope-first arm ran)."""
    cache: dict = {}
    results = {}
    for arm_id in arm_ids:
        res = run_arm(search, cfg, arm_id, q["question"], cache)
        # A scope-first arm whose scope is the whole collection copies its twin, judge marks included.
        if not res.get("error") and "recall" not in res:
            res.update(judge(cfg, q, res["answer"]))
        if not res.get("error"):
            res["evidenceHit"], res["scopePrecision"] = evidence_scores(q, res["sources"])
        results[arm_id] = res
    scope = cache.get("scope")
    if scope is not None:
        scope = {"calls": scope["calls"], "reason": scope["reason"], "ms": scope["ms"],
                 "expected": q["expected_scope"], "correct": sorted(scope["calls"]) == sorted(q["expected_scope"])}
    return results, scope


def report(q: dict, results: dict, scope: dict | None) -> None:
    step(f"{q['id']} [{category(q)}] {q['question']}")
    if scope:
        print(f"   scope {'OK   ' if scope['correct'] else 'WRONG'} {scope['calls'] or 'whole collection'}"
              f"  ({scope['ms'] / 1000:.1f}s) {scope['reason'][:140]}"
              + ("" if scope["correct"] else f"  expected {scope['expected'] or 'whole collection'}"))
    for arm_id, res in results.items():
        if res.get("error"):
            print(f"   {arm_id:<16} ERROR {res['error'][:200]}")
            continue
        kinds = {}
        for s in res["sources"]:
            kinds[s["via"]] = kinds.get(s["via"], 0) + 1
        transcripts = sorted({s["transcript"] for s in res["sources"] if s.get("transcript")})
        premise = "" if res.get("premiseHandled") is None else f"  premise {'OK' if res['premiseHandled'] else 'MISSED'}"
        same = f"  (= {res['sameAs']}: no filter needed)" if res.get("sameAs") else ""
        if res.get("precision") is not None:
            premise += f"  precision {res['precision']:.2f}"
        print(f"   {arm_id:<16} {'CORRECT' if is_correct(q, res) else 'wrong  '} recall {res['recall']:.2f}{premise}  {res['latencyMs'] / 1000:5.1f}s  "
              f"grounding {res['groundingTokens']:>6} tok  kb {res['kbTokens']:>6} tok  sources {kinds}{same}")
        print(f"   {'':<16} transcripts {', '.join(transcripts[:8])}{' ...' if len(transcripts) > 8 else ''}"
              + (f"  scope: {res['scope']}" if res.get("scope") else ""))
        for gq in res.get("graphQueries") or []:
            print(f"   {'':<16} GQL [{gq.get('outcome')}] {(gq.get('gql') or '')[:160]}")
            if gq.get("warning"):
                print(f"   {'':<16}     warning: {gq['warning'][:160]}")
            if gq.get("scoped"):
                print(f"   {'':<16}     scoped: {gq['scoped']}")
        missed = [item for item, ok in zip(q["expected_answer"], res["covered"]) if not ok]
        if missed:
            print(f"   {'':<16} missed: {', '.join(missed)[:200]}")
        if res.get("extra"):
            print(f"   {'':<16} extra:  {', '.join(res['extra'])[:200]}")


VERDICT_FIELDS = ("covered", "recall", "extra", "precision", "premiseHandled", "judgeNotes")


def rejudge_one(cfg: Config, q: dict, saved: dict, arm_ids: list[str]) -> dict:
    """Re-grade one question's saved answers. An arm marked sameAs gets its twin's new verdict."""
    out = {}
    for arm_id in arm_ids:
        res = saved.get(arm_id)
        if not res or res.get("error"):
            continue
        res = dict(res)
        twin = out.get(res.get("sameAs") or "")
        res.update({k: twin.get(k) for k in VERDICT_FIELDS} if twin else judge(cfg, q, res["answer"]))
        out[arm_id] = res
    return out


def aggregate(questions: list[dict], results: dict, arm_ids: list[str]) -> dict:
    def mean(values):
        values = [v for v in values if v is not None]
        return round(statistics.mean(values), 3) if values else None

    out = {}
    for arm_id in arm_ids:
        cells = [(q, results[q["id"]][arm_id]) for q in questions
                 if arm_id in results.get(q["id"], {})]
        ok = [(q, r) for q, r in cells if not r.get("error")]
        main = [(q, r) for q, r in ok if "main" in q["suite"]]
        # score an arm on the comparison it belongs to: Microsoft's set-ups and the baselines on the
        # main suite, lab experiments on every question they ran
        scored = main if arm_id in SUITES["main"] else ok
        premise = [r["premiseHandled"] for q, r in scored if q.get("wrong_premise")]
        lists = [r for q, r in scored if q.get("complete_list")]
        out[arm_id] = {
            "questions": len(cells), "errors": len(cells) - len(ok),
            "mainQuestions": len(main),
            # Microsoft's headline metric: share of answers that are fully right (main suite only)
            "correct": mean(float(is_correct(q, r)) for q, r in main),
            "correctByCategory": {c: mean(float(is_correct(q, r)) for q, r in main if category(q) == c)
                                  for c in CATEGORIES if any(category(q) == c for q, _ in main)},
            "meanTotalTokens": mean(total_tokens(r) for _, r in main),
            "meanRecall": mean(r["recall"] for _, r in scored),
            # complete_list questions only: share of the items an answer gave that were right
            "meanPrecision": mean(r.get("precision") for r in lists),
            # an answer that names nothing ("the sources don't say") has no precision; count those apart
            "listsAnswered": f"{sum(r.get('precision') is not None for r in lists)}/{len(lists)}" if lists else None,
            "wrongItems": sum(len(r.get("extra") or []) for r in lists) if lists else None,
            "recallByCategory": {c: mean(r["recall"] for q, r in scored if category(q) == c)
                                 for c in CATEGORIES if any(category(q) == c for q, _ in scored)},
            "premiseHandled": f"{sum(bool(p) for p in premise)}/{len(premise)}" if premise else None,
            "meanEvidenceHit": mean(r.get("evidenceHit") for _, r in scored),
            "meanScopePrecision": mean(r.get("scopePrecision") for _, r in scored),
            "meanLatencyMs": mean(r["latencyMs"] for _, r in scored),
            "meanGroundingTokens": mean(r["groundingTokens"] for _, r in scored),
            "meanKbTokens": mean(r["kbTokens"] for _, r in scored),
            "graphQueries": sum(len(r.get("graphQueries") or []) for _, r in ok),
        }
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--questions", help="comma-separated question ids (default: all)")
    parser.add_argument("--arms", help="comma-separated arm ids (default: all available)")
    parser.add_argument("--workers", type=int, default=3, help="questions to run in parallel")
    parser.add_argument("--rejudge", action="store_true",
                        help="re-grade the saved answers with the current judge; no retrieval")
    parser.add_argument("--summary", action="store_true",
                        help="recompute and print the scoreboard from the saved results; no model calls")
    args = parser.parse_args()

    # partial re-runs merge into the saved results, so they add to the log rather than replace it
    partial = bool(args.questions or args.arms or args.rejudge or args.summary)
    with run("08_evaluate", "Graph vs no graph on the same questions", append=partial):
        st = state.load()
        cfg = Config.from_state(st, state.load_artifact("ontology")["summary"])
        search = Search(cfg.search_endpoint)

        if args.rejudge:
            rejudge(cfg, args)
            return
        if args.summary:
            summarise(*save(load_questions(), {}, cfg))
            return

        write_catalog()

        step("Questions and arms")
        questions = load_questions()
        wanted = set(args.questions.split(",")) if args.questions else None
        todo = [q for q in questions if not wanted or q["id"] in wanted]
        arm_ids = [a.id for a in ARMS if (not a.needs_topics or cfg.topics)]
        if args.arms:
            picked = set(args.arms.split(","))
            arm_ids = [a for a in arm_ids if a in picked]  # ARMS order: twins before lab arms
        for q in todo:
            print(f"   {q['id']:<4} {q['category']:<24} {'+'.join(q['suite']):<10} {q['question']}")
        for arm_id in arm_ids:
            arm = ARM_BY_ID[arm_id]
            print(f"   arm {arm_id:<16} [{arm.group}, {arm.basis}] {arm.description}")
        skipped = [a.id for a in ARMS if a.needs_topics and not cfg.topics]
        if skipped:
            note(f"Skipping {', '.join(skipped)}: topic retrieval is not configured yet (scripts/07_topics.py).")

        ensure_resources(search, cfg)

        runs = sum(len(arms_for(q, arm_ids)) for q in todo)
        step(f"Run {len(todo)} questions, {runs} question-arm pairs ({args.workers} questions at a time)")
        note("Each arm retrieves; the same prompt and model answer; a judge marks each expected item.")
        note("Lab experiments ask the resolver which calls the question is about (once per question), then "
             "filter to those transcripts. When it says 'whole collection' they reuse their twin's result.")
        note("Each question is saved as soon as it finishes, so an interrupted run keeps its progress.")
        quiet = Search(cfg.search_endpoint, verbose=False)
        new, failed = {}, []
        with ThreadPoolExecutor(args.workers) as pool:
            futures = {pool.submit(ask, quiet, cfg, q, arms_for(q, arm_ids)): q for q in todo}
            for fut in as_completed(futures):
                q = futures[fut]
                try:
                    new[q["id"]] = fut.result()
                except Exception as e:  # keep the other questions going
                    failed.append(q["id"])
                    print(f"   {q['id']} FAILED: {type(e).__name__}: {str(e)[:200]}")
                    continue
                save(questions, {q["id"]: new[q["id"]][0]}, cfg, {q["id"]: new[q["id"]][1]})
                print(f"   {q['id']} done ({len(new)}/{len(todo)}), saved")
        for q in todo:
            if q["id"] in new:
                report(q, *new[q["id"]])

        summary, path = save(questions, {}, cfg)
        summarise(summary, path)
        if failed:
            raise RuntimeError(f"{len(failed)} question(s) failed: re-run them with --questions {','.join(failed)}")


def rejudge(cfg: Config, args) -> None:
    step("Re-grade saved answers")
    note("Retrieval and answers are kept as saved; only the judge runs again, with the current JUDGE_PROMPT.")
    questions = load_questions()
    saved = {q["id"]: q.get("results", {}) for q in state.load_artifact("eval/results").get("questions", [])}
    wanted = set(args.questions.split(",")) if args.questions else None
    todo = [q for q in questions if q["id"] in saved and (not wanted or q["id"] in wanted)]
    picked = set(args.arms.split(",")) if args.arms else None
    arm_ids = [a.id for a in ARMS if not picked or a.id in picked]
    new = {}
    with ThreadPoolExecutor(args.workers) as pool:
        futures = {pool.submit(rejudge_one, cfg, q, saved[q["id"]], arm_ids): q for q in todo}
        for fut in as_completed(futures):
            q = futures[fut]
            new[q["id"]] = fut.result()
            before = {a: saved[q["id"]][a].get("recall") for a in new[q["id"]]}
            changed = [f"{a} {before[a]}->{r['recall']}" for a, r in new[q["id"]].items() if before[a] != r["recall"]]
            print(f"   {q['id']} re-graded {len(new[q['id']])} answers"
                  + (f"; recall changed: {', '.join(changed)}" if changed else ""))
    summary, path = save(questions, new, cfg)
    summarise(summary, path)


def summarise(summary: dict, path: Path) -> None:
    step("Summary")
    scopes = state.load_artifact("eval/results").get("scopeResolution") or {}
    if scopes:
        right = [qid for qid, sc in scopes.items() if sc["correct"]]
        wrong = [qid for qid, sc in scopes.items() if not sc["correct"]]
        mean_ms = statistics.mean(sc["ms"] for sc in scopes.values())
        print(f"   scope resolver: {len(right)}/{len(scopes)} questions resolved to the expected calls, "
              f"{mean_ms / 1000:.1f}s on average" + (f"; wrong on {', '.join(sorted(wrong))}" if wrong else ""))
    print(f"   {'arm':<16} {'correct':>7} {'tokens':>7} {'recall':>6} {'prec':>5} {'lists':>5} {'wrong':>5} {'premise':>7} {'evidence':>8} {'on-call':>7} "
          f"{'latency':>8} {'grounding':>9} {'kb tok':>7} {'GQL':>4}")
    for arm_id, a in summary.items():
        def fmt(v, spec):
            return format(v, spec) if v is not None else "-"
        print(f"   {arm_id:<16} {fmt(a.get('correct'), '7.2f')} {fmt(a.get('meanTotalTokens'), '7.0f')} {fmt(a['meanRecall'], '6.2f')} {fmt(a['meanPrecision'], '5.2f')} "
              f"{a.get('listsAnswered') or '-':>5} {fmt(a.get('wrongItems'), '5d')} "
              f"{a['premiseHandled'] or '-':>7} "
              f"{fmt(a['meanEvidenceHit'], '8.2f')} {fmt(a['meanScopePrecision'], '7.2f')} "
              f"{fmt(a['meanLatencyMs'] and a['meanLatencyMs'] / 1000, '7.1f')}s "
              f"{fmt(a['meanGroundingTokens'], '9.0f')} {fmt(a['meanKbTokens'], '7.0f')} {a['graphQueries']:>4}")
        print(f"   {'':<16} correct by category: " + ", ".join(
            f"{c} {v:.2f}" for c, v in (a.get("correctByCategory") or {}).items() if v is not None))
    saved = state.load_artifact("eval/results")
    saved_results = {q["id"]: q.get("results", {}) for q in saved.get("questions", [])}
    definitions = load_questions()
    for benchmark in sorted({q["benchmark"] for q in definitions}):
        cohort = [q for q in definitions if q["benchmark"] == benchmark]
        cohort_scores = aggregate(cohort, saved_results, list(summary))
        print(f"   {benchmark} benchmark:")
        for arm_id in SUITES["main"]:
            metrics = cohort_scores.get(arm_id)
            if not metrics or not metrics["mainQuestions"]:
                continue
            n = metrics["mainQuestions"]
            correct = round((metrics["correct"] or 0) * n)
            print(f"     {arm_id:<16} correct {correct}/{n} "
                  f"recall {metrics['meanRecall']:.2f} tokens {metrics['meanTotalTokens']:.0f}")
    note("correct = share of main-suite answers with every expected item, no wrong items on a complete "
         "list and any false premise corrected (Microsoft's headline metric); tokens = mean grounding + "
         "Knowledge Base tokens per main-suite answer.")
    note("recall = share of expected items the judge found in the answer; prec = on complete-list "
         "questions, share of the items given that were expected (answers that named nothing are left "
         "out: lists = how many named something; wrong = unexpected items named); evidence = share of the expected "
         "transcripts retrieved; on-call = share of passages from those transcripts.")
    print(f"   saved {path.relative_to(state.ROOT)}")


def save(questions: list[dict], new: dict, cfg: Config, scopes: dict | None = None) -> tuple[dict, Path]:
    """Merge new results into artifacts/eval/results.json and recompute the scoreboard."""
    previous = state.load_artifact("eval/results") if (state.ARTIFACTS / "eval/results.json").exists() else {}
    results = {q["id"]: dict(q.get("results", {})) for q in previous.get("questions", [])}
    for qid, arms in new.items():
        results.setdefault(qid, {}).update(arms)
    current = {q["id"] for q in questions}
    resolved = {qid: sc for qid, sc in (previous.get("scopeResolution") or {}).items() if qid in current}
    resolved.update({qid: sc for qid, sc in (scopes or {}).items() if sc is not None})
    all_arms = [a.id for a in ARMS if any(a.id in r for r in results.values())]
    summary = aggregate(questions, results, all_arms)
    payload = {
        "arms": [{"id": a.id, "label": a.label, "description": a.description, "group": a.group,
                  "basis": a.basis, "docs": a.docs, "twin": a.twin} for a in ARMS if a.id in all_arms],
        "categories": CATEGORIES,
        "suites": SUITES,
        "questions": [{k: q[k] for k in ("id", "question", "category", "benchmark", "scoring_note",
                                          "suite", "period", "expected_scope",
                                          "complete_list",
                                          "expected_answer",
                                          "expected_evidence", "hops", "wrong_premise", "source")}
                      | {"results": {a: {**r, "correct": is_correct(q, r), "totalTokens": total_tokens(r)}
                                   if not r.get("error") else r for a, r in results.get(q["id"], {}).items()}}
                      for q in questions if q["id"] in results],
        "scopeResolution": {qid: resolved[qid] for qid in sorted(resolved, key=lambda k: (k[0], int(k[1:])))},
        "aggregate": summary,
        "model": cfg.chat_deployment,
    }
    return summary, state.save_artifact("eval/results", payload)


if __name__ == "__main__":
    main()
