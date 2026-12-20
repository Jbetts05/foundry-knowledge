# Findings

Evaluation of Foundry IQ Entity Graphs and Topic Graphs on 49 Microsoft earnings-call transcripts (FY14 Q4–FY26 Q4, 1,545 chunks), using `gpt-5.6-luna` and `text-embedding-3-large` in Sweden Central.

## When to use what

| Question pattern | Recommended retrieval | Observed performance | Trade-off |
| --- | --- | --- | --- |
| Single period or named document | **Hybrid / RAG + metadata filter** | `kb_plain_scoped` **86.7% correct** (10.9 s); `hybrid_scoped` **73.3%** at **4.2K tokens** (8.3 s) | Needs a filterable period/document field |
| Direct factual Q&A across calls | **RAG + Entities** | **8/9 correct** (0.944 recall, −25% query tokens vs. RAG) | Higher query latency (**24.0 s** vs. 8.4 s) + 50-min extraction build |
| Broad cross-corpus thematic synthesis | **RAG + Entities + Topics** | **75.0% evidence recall** vs. 58.3% RAG (−41% query tokens) | Tested on 1 cross-call theme (3 trials); grounding tokens rise |
| False-premise or negative checks | **Plain RAG (passages)** | **2/2 premises rejected** vs. 0/2 on graph arms | Graphs only assert positive relationships |

## Active setup (`earnings-v2`)

- **Ontology (`ontology/earnings-v2.jsonld`):** 9 entity classes (`Person`, `Organization`, `Product`, `BusinessSegment`, `ReportingPeriod`, `MetricObservation`, `CapacityConstraint`, `CapacityAction`, `AllocationPriority`), 18 relationships, 7 attributes. All schema comments are generic domain definitions; `lab/ontology.py` enforces zero orphan classes.
- **Chunk call-context injection (`scripts/05_entity_graph.py`):** Azure AI Search's default 2,000-character `SplitSkill` strips transcript headers from mid-call chunks. Wiring built-in `MergeSkill` to append `[Earnings call transcript: Microsoft FYxxQy]` to pages sent into `TripleExtractionSkill` preserves byte-identical chunk snippets (keeping RAG and topic-centroid parity) while enabling reliable period linking (**14,786 triples, 2,651 entities, 4,552 distinct edges, 0 unused schema terms**).
- **Topic graph (`scripts/07_topics.py`):** 62 topics on 2 levels (16 top-level, 46 subtopics), bound to `snippet_vector` with `defaultKind: none` so only topic-enabled queries request `topicGraph: balanced`.
- **Token accounting (`lab/retrieval.py`):** Reported KB tokens sum planner, agentic reasoning, and nested `graphSearchArguments` input/output counters.

---

## 1. Thematic evidence recall (step 11)

Follows Microsoft's [Foundry IQ earnings-call experiment](https://techcommunity.microsoft.com/blog/azure-ai-foundry-blog/knowledge-graphs-in-foundry-iq-improve-evidence-recall-with-fewer-tokens/4573663): one cross-call AI-capacity question scored against 24 locally sourced, transcript-grounded claims (`eval/capacity_evidence.json`) **before answer generation**, across 3 rotating trials per configuration (`artifacts/experiments/earnings-v2/capacity-evidence.json`).

| Configuration | Facts / trial (of 24) | Mean facts | Mean recall | Exact spans (no judge) | Graph rows | Grounding tokens (est.) | KB tokens (reported) | Total tokens |
| --- | --- | --: | --: | --: | --: | --: | --: | --: |
| RAG | 10, 17, 15 | 14.0 | 58.3% | 54.2% | — | 26,622 | 56,654 | 83,277 |
| RAG + Entities | 18, 15, 18 | 17.0 | 70.8% | 63.9% | 3/3 (4–12) | 34,291 | 15,085 | 49,376 (−41%) |
| RAG + Entities + Topics | 18, 19, 17 | **18.0** | **75.0%** | **66.7%** | 3/3 (4) | 34,411 | 14,895 | **49,306 (−41%)** |

- **Directional match with Microsoft's blog:** Mean evidence recall rose **58.3% → 70.8% → 75.0%** while reported query tokens dropped **41%**, matching the direction of Microsoft's `64.2% → 81.2% → 92.0%` (−52%). Because this is a single cross-call theme across 3 trials (plain RAG ranged `10/24–17/24`), treat it as a directional validation rather than a statistical benchmark.
- **Real graph contribution:** All 6 graph trials succeeded, returning structured `CapacityConstraint` rows plus 4 hydrated `graph-provenance` passages directly supplying 2 credited facts per trial.
- **Cost & budget accounting:** `kb_graph` (`azureBlob`) returned 85–86 total sources per trial vs. 66–71 for `kb_plain` (`searchIndex`), and its grounding payload was larger (`34.3K` vs. `26.6K` tokens); the −41% query-token drop comes from lower reported KB reasoning tokens (`15K` vs. `56.7K`). Query tokens exclude the one-time **~50-minute LLM triple-extraction cost** across 1,545 chunks and the **~2.5× higher query latency** (`~24s` vs. `8–11s` in step 08).

---

## 2. Answer quality across 30 questions (step 08)

All 8 retrieval arms evaluated against the active `earnings-v2` graph (`artifacts/eval/results.json`, `runs/08_evaluate.log`, 0 errors).

### Direct earnings questions (E1–E9)

Single-call factual questions on reported revenue, margins, guidance, and management explanations (`eval/earnings_questions.json`):

| Configuration | Correct | Recall | Total tokens | Latency |
| --- | --: | --: | --: | --: |
| RAG (`kb_plain`) | 7/9 (77.8%) | 0.833 | 71,744 | 8.4 s |
| **RAG + Entities (`kb_graph`)** | **8/9 (88.9%)** | **0.944** | **53,979 (−25%)** | 24.0 s |
| RAG + Entities + Topics (`kb_graph_topics`) | 6/9 (66.7%) | 0.778 | 56,353 (−21%) | 25.1 s |
| Hybrid search (`hybrid`) | 6/9 (66.7%) | 0.722 | 4,046 | 5.1 s |
| Hybrid + Topics (`hybrid_topics`) | 5/9 (55.6%) | 0.611 | 4,071 | 6.1 s |

### Structured relationship stress test (20Q)

Cross-call analyst rosters, shared connections, source tracing, counting, and false premises (`eval/lab_questions.json`):

| Configuration | Correct | Recall | Total tokens | Latency |
| --- | --: | --: | --: | --: |
| RAG (`kb_plain`) | 5/20 (25.0%) | 0.392 | 77,012 | 10.7 s |
| RAG + Entities (`kb_graph`) | 2/20 (10.0%) | 0.424 | 31,773 (−59%) | 24.2 s |
| **RAG + Entities + Topics (`kb_graph_topics`)** | **5/20 (25.0%)** | **0.635** | **30,945 (−60%)** | 21.4 s |
| Hybrid search (`hybrid`) | 3/20 (15.0%) | 0.236 | 4,110 | 5.2 s |
| Hybrid + Topics (`hybrid_topics`) | 1/20 (5.0%) | 0.295 | 4,168 | 6.7 s |

### Call-scoped lab experiments (15 scope questions)

One model call maps natural-language periods ("the January 2025 call", "calendar year 2024") to transcript IDs via `artifacts/calls.json` (**15/15 resolved accurately**, 2.8 s mean), then restricts retrieval:

| Configuration | Correct | Recall | Precision | Total tokens | Latency |
| --- | --: | --: | --: | --: | --: |
| Hybrid + call filter (`hybrid_scoped`) | 11/15 (73.3%) | 0.917 | 1.00 | **4,213** | 8.3 s |
| **RAG + call filter (`kb_plain_scoped`)** | **13/15 (86.7%)** | **0.966** | **1.00** | 41,418 | 10.9 s |
| RAG + Entities + triple check (`graph_scoped`) | 8/15 (53.3%) | 0.642 | 1.00 | 23,494 | 26.4 s |

---

## 3. Ontology evolution: v1 vs. auto-generated draft vs. refined v2 (step 10)

Head-to-head comparison across all 29 main-suite questions (`artifacts/experiments/earnings-v2/results.json`):

| Ontology | Structure | Direct earnings `RAG + Entities` | Stress `RAG + Entities` | Step 11 graph hits |
| --- | --- | --: | --: | --: |
| Hand-written `v1` | 4 classes, 8 edges | 4/9 (0.500 recall) | 5/20 (0.437 recall) | — |
| Auto-generated draft | 45 classes (19 orphans), 48 edges | — | 0/20 (0.075 recall) | 0/6 (`EmptyResults`) |
| **Refined `v2` + call context** | **9 classes (0 orphans), 18 edges** | **7/9 (0.935 recall)** | **5/20 (0.521 recall)** | **6/6 (`Success`)** |

---

## Key engineering lessons

1. **Compact, connected ontologies beat sprawling auto-generated schemas.** The 45-class auto-generated draft left 19 classes unreferenced by any property and forced the GQL planner into 4-hop joins (`Organization → EarningsCall ← Question ← Answer`) where only 5 `occursDuringCall` edges existed across 49 transcripts. Trimming to 9 connected classes with 1–2 hop paths brought graph success from 0/6 to 6/6.
2. **Preserve document context at extraction time.** Fixed 2,000-char chunking drops headers and dates, leaving mid-transcript chunks unable to link facts to reporting periods. Injecting `call_id` into `TripleExtractionSkill` via `MergeSkill` fixed period linking without altering chunk embeddings or RAG parity.
3. **Inspect the Knowledge Base activity log.** Three service details matter in practice: set `hydrateDocuments.select` so provenance fits `maxOutputSize`; retry HTTP 206 partial responses when internal GQL generation hits 429; and sum nested `graphSearchArguments` tokens alongside top-level planner/reasoning counters.
4. **Ignore nullable-column projection warnings, disable schedules on static corpora.** Both v1 and v2 indexers emit 400 capped `Projection.IndexProjections` warnings for null typed columns (`object_bool`, `object_double`, `object_datetime`); every warned triple is still indexed. Clearing the default daily `P1D` schedule prevents silent partial re-indexing.
5. **Pair graphs with metadata filters for period-specific questions.** `filterAddOn` works on `searchIndex` sources (lifting scoped accuracy to 86.7% at 1.00 precision) and is rejected by `azureBlob` graph sources, requiring post-filtering on triple provenance (`graph_scoped`).

## Known limits

- **Entity resolution splits:** `06_explore_graph.py` flags **356 near-duplicate pairs** (`Satya` vs. `Satya Nadella`, `FY25 Q4` vs. `FY25Q4`, `BRENT THILL` vs. `BRENT THIL`), which distort exact counts and aggregations.
- **Extraction direction errors:** Passive or noun-phrase phrasing occasionally flips subject and object (6 of 50 `acquired` rows in `ks-earnings-v2-graph-index` inverted `Microsoft` as the acquired target). Always verify graph rows via passage provenance.
- **No negative claims:** Ontologies record asserted facts, not absences; graph arms failed both false-premise questions (`0/2`) where plain RAG succeeded (`2/2`).
- **Rebuild cost on ontology changes:** Without an enrichment cache, changing the ontology requires recreating the knowledge source and re-running full LLM extraction (~50 min for 1,545 chunks at 8× parallelism).
