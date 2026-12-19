# Walkthrough

Step-by-step reference for running the lab end to end. Every script prints its REST calls, writes a redacted log to `runs/<script>.log`, saves JSON snapshots to `artifacts/`, and can be re-run safely.

| Step | Script | Typical time | Explorer view |
| --- | --- | --- | --- |
| 01 | `01_provision.py` | ~10 min | Overview |
| 02 | `02_fetch_corpus.py` | < 10 s | Overview |
| 03 | `03_upload_corpus.py` | ~2 min | Run logs |
| 04 | `04_ontology.py` | instant | Ontology |
| 05 | `05_entity_graph.py` | ~50 min | Ingestion |
| 06 | `06_explore_graph.py` | < 1 min | Entities, Graph, Queries |
| 07 | `07_topics.py` | ~15 min | Topics |
| 08 | `08_evaluate.py` | ~5 min | Compare |
| 09 | `09_deploy_app.py` | ~8 min | Live app |
| 10 | `10_ontology_experiment.py` | ~55 min | `artifacts/experiments/` |
| 11 | `11_capacity_evidence.py` | ~3 min | Compare |

---

## 01 · Provision

```powershell
python scripts/01_provision.py            # print plan
python scripts/01_provision.py --apply    # deploy rg-foundry-iq-graph-lab
```

Deploys Azure AI Search (Basic, semantic ranker enabled), Microsoft Foundry (`gpt-5.6-luna` + `text-embedding-3-large`), Storage (`earnings-calls` container, shared keys off), an upload VNet with a Blob private endpoint, and Entra ID RBAC assignments. Resource names are stored in `.lab/state.json` (git-ignored). See [storage-network.md](storage-network.md) for the storage firewall and Azure Policy waiver flow.

## 02 · Fetch the corpus

```powershell
python scripts/02_fetch_corpus.py
```

Downloads the 49 Microsoft earnings-call transcripts (FY14 Q4–FY26 Q4) into `data/corpus/` and verifies every SHA-256 against `data/corpus_manifest.json`.

## 03 · Upload the corpus

```powershell
python scripts/03_upload_corpus.py
```

Runs a one-shot container inside the lab VNet to upload the transcripts over the private endpoint and attach `fiscal_year` and `call_id` Blob metadata, verifies readback, then deletes the container. Optional smoke test: `python scripts/verify_ingestion.py`.

## 04 · Ontology

```powershell
python scripts/04_ontology.py
```

Validates `ontology/earnings-v2.jsonld` against Azure AI Search limits (flat `@graph`, ≤ 128 declarations, ≤ 65,536 UTF-16 code units, zero orphan classes) and saves `artifacts/ontology.json`.

| Classes (9) | Relationships (18) | Attributes (7) |
| --- | --- | --- |
| `Person`, `Organization`, `Product`, `BusinessSegment`, `ReportingPeriod`, `MetricObservation`, `CapacityConstraint`, `CapacityAction`, `AllocationPriority` | `worksFor`, `answeredQuestionFrom`, `askedDuringPeriod`, `discussed`, `offers`, `reportedIn`, `partnersWith`, `acquired`, `competesWith`, `metricForProduct`, `metricForSegment`, `metricForPeriod`, `constraintReportedIn`, `expectedReliefPeriod`, `affectsProduct`, `addressedBy`, `actionInPeriod`, `allocatesCapacityTo` | `jobTitle`, `calendarDate`, `metricKind`, `metricValue`, `bottleneckCause`, `reliefOutlook`, `actionSummary` |

## 05 · Entity graph

```powershell
python scripts/05_entity_graph.py               # create, configure, and wait
python scripts/05_entity_graph.py --no-wait     # return immediately
python scripts/05_entity_graph.py --reindex     # force a full reset and run
```

Creates the `azureBlob` knowledge source (`ks-earnings-v2`) with managed graph extraction, then applies three pipeline enhancements:

1. Projects `fiscal_year` and `call_id` Blob metadata onto every chunk in the search index.
2. Wires built-in `CallIdAsList` + `AttachCallContext` (`MergeSkill`) to append `[Earnings call transcript: Microsoft FYxxQy]` to pages sent into `TripleExtractionSkill`, while keeping indexed chunk snippets untouched.
3. Clears the default daily `P1D` indexer schedule so static transcripts do not partially re-index.

```
Blob → SplitSkill (2,000 chars) → EmbeddingSkill ────────────────────► ks-earnings-v2-index (chunks)
                                 └─► MergeSkill (+call_id) ─► TripleExtractionSkill ─► ks-earnings-v2-graph-index
```

Saves generated pipeline definitions to `artifacts/pipeline/`. Output: **1,545 chunks and 14,786 triples, 0 failures**.

## 06 · Explore the graph

```powershell
python scripts/06_explore_graph.py
```

Pages through all triples and chunks, groups resolved entities and distinct edges, runs 11 worked GQL queries with passage provenance, and writes `artifacts/graph/{summary,entities,edges,gql}.json` plus `artifacts/chunks.json`. Output: **2,651 entities, 4,552 distinct edges, 0 unused schema predicates**.

## 07 · Topic graph

```powershell
python scripts/07_topics.py           # plan, approve, build, publish, bind, export
python scripts/07_topics.py --yes     # auto-approve plan cards
```

Uses the pinned Foundry IQ skills plugin (`.cache/`) to cluster the chunk embeddings into a 2-level topic hierarchy (**62 topics: 16 top-level, 46 subtopics**), binds the topic index to `snippet_vector` with `defaultKind: none` (so only queries requesting `topicGraph: balanced` use it), and exports `artifacts/topics/`.

## 08 · Evaluate retrieval

```powershell
python scripts/08_evaluate.py                        # all 30 questions, 8 arms
python scripts/08_evaluate.py --questions E1,L2      # subset merge
python scripts/08_evaluate.py --rejudge              # re-grade saved answers only
python scripts/08_evaluate.py --summary              # reprint scoreboard
```

Compares 8 retrieval arms using the same answer model (`gpt-5.6-luna`) and prompt:

- **Knowledge Base arms:** `kb_plain` (RAG), `kb_graph` (RAG + Entities), `kb_graph_topics` (RAG + Entities + Topics).
- **Search baselines:** `hybrid`, `hybrid_topics` (single Search query, top 10 chunks).
- **Call-scoped lab arms:** `hybrid_scoped`, `kb_plain_scoped` (`filterAddOn`), `graph_scoped` (triple-provenance post-filter after resolving call periods via `artifacts/calls.json`).

Scores two separate benchmarks in `artifacts/eval/results.json`: **20 structured relationship questions** (`eval/lab_questions.json`) and **9 direct earnings questions** (`eval/earnings_questions.json`), plus 1 scope-only calendar-year question (`L8`).

## 09 · Deploy the explorer

```powershell
python scripts/09_deploy_app.py                     # print plan
python scripts/09_deploy_app.py --apply             # build in ACR Tasks and deploy
python scripts/09_deploy_app.py --apply --no-live   # static snapshots only
```

Deploys `infra/app.bicep` (ACR Basic, user-assigned managed identity with read-only Search and OpenAI roles, Consumption Container App scaling `0..1`). The image bakes in `artifacts/`, `runs/`, `scripts/`, and `docs/`. Pass `--app-location <region>` if Container Apps lacks capacity in your primary region.

## 10 · Side-by-side ontology experiment

```powershell
python scripts/10_ontology_experiment.py --ontology ontology/earnings-v2.jsonld --phase build --replace
python scripts/10_ontology_experiment.py --ontology ontology/earnings-v2.jsonld --phase evaluate --workers 4
```

Builds or replaces an isolated knowledge source (`ks-<name>`), verifies byte-identical chunk parity with the active index, and runs a fresh head-to-head `RAG` vs `RAG + Entities` comparison across all 29 main-suite questions. Results go to `artifacts/experiments/<name>/`.

## 11 · Thematic evidence recall

```powershell
python scripts/11_capacity_evidence.py                # 3 fresh trials per arm
python scripts/11_capacity_evidence.py --bind-topics  # bind step 07 centroids first if unbound
```

Evaluates `RAG`, `RAG + Entities`, and `RAG + Entities + Topics` on a cross-call AI-capacity question (`eval/capacity_evidence.json`, 24 transcript-grounded claims) **before answer synthesis**, rotating arm order across 3 trials. Exact reference spans from the target call receive automatic credit; remaining claims are checked by the judge with mandatory verbatim citations from returned evidence. Outputs `artifacts/experiments/earnings-v2/capacity-evidence.json`.

See [findings.md](findings.md) for all benchmark results and analysis.
