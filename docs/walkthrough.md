# Walkthrough

This is the long version of the README's step table. For each script it says what to run, what
happens in Azure, what to look at afterwards and what it teaches. Every script:

- prints what it is doing, including each REST call it makes, and mirrors that to `runs/<script>.log`
  with subscription and tenant IDs, names, emails and local paths masked (`lab/redact.py`);
- saves what it learned as JSON under `artifacts/`, which the explorer app reads;
- is safe to re-run: it picks up where it left off or skips work that is already done.

The logs and artifacts from our own run are committed, so you can read every step (or open the
explorer) without an Azure subscription.

| Step | Script | Time | Explorer view |
| --- | --- | --- | --- |
| 01 | `01_provision.py` | ~10 min first run, ~2 min re-run | Overview |
| 02 | `02_fetch_corpus.py` | seconds | Overview |
| 03 | `03_upload_corpus.py` | ~2 min | Run logs |
| (check) | `verify_ingestion.py` | ~7 min | Run logs |
| 04 | `04_ontology.py` | instant | Ontology |
| 05 | `05_entity_graph.py` | ~70 min | Ingestion |
| 06 | `06_explore_graph.py` | < 1 min | Entities, Graph, Queries |
| 07 | `07_topics.py` | ~15 min | Topics |
| 08 | `08_evaluate.py` | ~14 min | Compare |
| 09 | `09_deploy_app.py` | ~10 min | (publishes the explorer) |

Times are from our run in Sweden Central. Step 05 dominates: extraction calls the chat model for
every chunk, two pages at a time.

---

## 01 · Provision

```powershell
python scripts/01_provision.py            # print the plan; nothing is created
python scripts/01_provision.py --apply    # create or update it
```

**What happens.** One resource group (`rg-foundry-iq-graph-lab`, in `swedencentral` unless you pass
`--location`) gets:

| Resource | Why |
| --- | --- |
| Azure AI Search, **Basic**, semantic ranker on | Hosts the knowledge source, the chunk index, the graph index, the topic index and the knowledge bases |
| Foundry resource with `gpt-5.6-luna` (GlobalStandard) and `text-embedding-3-large` | The chat model extracts triples, names topics, plans KB queries and answers; the embedding model vectorises chunks |
| Storage account with an `earnings-calls` container | The transcripts. Shared keys and anonymous access are off |
| Small VNet, Blob private endpoint, private DNS, NAT gateway | Only used by step 03's one-shot upload container |
| Role assignments | Search reads Blob and calls the models with its own identity; you get the data-plane roles the other scripts need |

No keys or connection strings are created or stored. Resource names and endpoints go to
`.lab/state.json` (git-ignored), which every later script reads.

**Look at.** `runs/01_provision.log`, then the resource group in the portal.

**Learn.**
- Everything is Entra ID: the Search service's managed identity reads Blob and calls Azure OpenAI.
- Graph extraction is a *managed ingestion* feature. If Blob's public endpoint is disabled, managed
  ingestion needs private mode, which needs Search S2 or above. The lab keeps the public endpoint on
  but firewalls it to this Search service only. If a policy forces it off, the script adds a
  narrowly scoped waiver. Details and the reasoning: [storage-network.md](storage-network.md).

## 02 · Fetch the corpus

```powershell
python scripts/02_fetch_corpus.py
```

Downloads the 49 Microsoft earnings-call transcripts (FY14 Q4 onward, about 2.5 MB) from
[Azure-Samples/azure-search-sample-data](https://github.com/Azure-Samples/azure-search-sample-data)
into `data/corpus/` and checks every SHA-256 against `data/corpus_manifest.json`. This copy is for you
to read; step 03 uploads its own.

**Learn.** Why this corpus: the Foundry IQ graph blog evaluates on it, and the same analysts,
executives and products recur across dozens of calls, which is exactly where a graph should help.

## 03 · Upload the corpus

```powershell
python scripts/03_upload_corpus.py
```

Your laptop can't reach the storage account, so the script deploys a one-shot container into the lab
VNet. It downloads the same files, verifies them, uploads them through the private endpoint with its
own managed identity, reads each blob back and exits. The script prints the container's log, then
deletes the container.

Optional: `python scripts/verify_ingestion.py` creates a throwaway knowledge source over the container,
waits for every transcript to be processed, checks real chunks are searchable, then deletes everything
it made. Run it if you changed the networking.

## 04 · Ontology

```powershell
python scripts/04_ontology.py
```

`ontology/earnings-v1.jsonld` is the schema that tells extraction what to look for:

| Classes | Relationships | Attribute |
| --- | --- | --- |
| Person, Organization, Product, BusinessSegment | worksFor, answeredQuestionFrom, discussed, offers, reportedIn, partnersWith, acquired, competesWith | jobTitle |

The script validates it against the limits Search enforces, prints it as tables, maps each
relationship to the evaluation questions it should help with, and saves `artifacts/ontology.json`.
No Azure calls.

**Explorer:** *Ontology*.

**Learn.**
- An ontology is just OWL classes and object properties in JSON-LD. Extraction only produces triples
  whose subject, relationship and object fit it, so the ontology is where you decide what the graph
  can ever answer.
- Design it from the questions. `answeredQuestionFrom` exists because "who answered which analyst" is
  a seed question. Without it, no amount of retrieval can recover that from the graph.
- You can't change the ontology of an existing knowledge source without a reprocessing cache, so the
  version is part of its name (`earnings-v1` → `ks-earnings-v1`). To try your own, copy the file and
  run steps 04–06 with `--ontology ontology/my-v2.jsonld`.

## 05 · Entity graph

```powershell
python scripts/05_entity_graph.py               # create and wait (resumes watching if it exists)
python scripts/05_entity_graph.py --no-wait     # create and return; re-run later to keep watching
```

**What happens.** One `PUT /knowledgesources('ks-earnings-v1')` with `graphExtraction` set. Search
then generates and runs a whole pipeline for you:

```
data source → indexer → skillset: SplitSkill → AzureOpenAIEmbeddingSkill → TripleExtractionSkill
                                   │                                         │
                                   ▼                                         ▼
                   ks-earnings-v1-index (chunks + vectors)     ks-earnings-v1-graph-index (triples)
```

The script saves every generated definition to `artifacts/pipeline/` and polls the indexer until all
49 transcripts are processed. Our run: **1,545 chunks and 6,801 triples, 0 failures, 67 minutes**.

**Explorer:** *Ingestion* shows the generated resources, the skillset and the indexer history.

**Learn.**
- You write no extraction code and no prompts. Read `artifacts/pipeline/skillset.json` to see what
  Search built: 2,000-character pages with 200 overlap, 3,072-dimension embeddings, and a
  `TripleExtractionSkill` whose settings you can read (extraction at temperature 0.3, then an
  *alignment* pass in `lenient` mode that maps extracted predicates onto the ontology when it is at
  least 0.5 confident). Then see how pages and triples are projected into two indexes.
- Each triple keeps a pointer to the chunk it came from. That provenance is what makes the graph
  checkable, and what step 08 uses to scope answers to specific calls.

## 06 · Explore the graph

```powershell
python scripts/06_explore_graph.py
```

Reads every triple and chunk back, merges them into entities, and runs a set of worked GQL queries
with their evidence. Saves `artifacts/graph/{summary,entities,edges,gql}.json` and `artifacts/chunks.json`.

Our graph: **1,001 entities** (764 products, 160 organisations, 69 people, 7 business segments) and
1,740 distinct relationships. The busiest relationship is `discussed` (2,497 triples), then `offers`,
`worksFor`, `reportedIn` and `answeredQuestionFrom`. It found the LinkedIn, Nuance, GitHub, Citus Data
and Affirmed Networks acquisitions.

**Explorer:** *Entities* (search, filter by type, open an entity to see every fact and the passage it
came from), *Graph* (neighbourhood view), *Queries* (each GQL query, its rows and evidence).

**Learn: read the data-quality panel.** Extraction is an LLM reading transcripts, and it shows:
- **Near-duplicates are not merged.** The summary lists 62 pairs such as "Satya Nadella" / "SATYA
  NADELL" and "Karl Keirstead" / "KARL KIERSTEAD" (transcripts shout speaker names in capitals and
  sometimes truncate them). Count-style questions ("on how many calls…") inherit these splits.
- **Direction errors.** For FY15 Q4 the graph says *Mark Moerdler answeredQuestionFrom Satya Nadella*
  (and Amy Hood), the reverse of what happened; Keith Weiss gets edges in both directions.
- **Gaps.** FY15 Q4 had 10 analysts. Brent Thill (UBS) is in the graph for that call through
  `worksFor`, but no `answeredQuestionFrom` edge mentions him, so a "who asked questions" traversal
  misses him.
- **Off-ontology leftovers.** Lenient alignment lets the odd triple through that doesn't quite fit
  (one `discussed` edge with a malformed object type, one entity of type `Unknown`).

None of this is hidden by the explorer: every fact links to its evidence chunk so you can judge it.

## 07 · Topic graph

```powershell
python scripts/07_topics.py           # inspect, plan, approve, build, verify, publish, export
python scripts/07_topics.py --yes     # approve the plan cards without prompting
```

**What happens.** The script fetches Microsoft's Foundry IQ skills plugin (pinned commit, into
`.cache/`) and drives its native topic-graph builder over the chunk index from step 05:

1. `inspect` checks the chunk vectors are usable.
2. `plan` prices the build and prints an approval card; nothing is written until you approve.
3. `apply` clusters every chunk vector into a hierarchy, names each topic with your chat deployment,
   and writes a topic index.
4. `verify` reads it back; `publish` makes it the current generation.
5. `configure-retrieval` binds the topic index to the chunk index's vector field, so a hybrid query
   can ask for **topic-balanced** results (`topicGraph: balanced`). The stored default stays off.
6. The tree and each topic's member chunks are exported to `artifacts/topics/`.

**Explorer:** *Topics*.

Our run: **62 topics on two levels (16 top-level topics, 46 subtopics)**, named by gpt-5.6-luna.
The build itself took 7 minutes; the whole step, including setup, plan cards and retrieval binding,
about 11. The member export (`--export` re-runs only that part) adds a few more minutes, as it
pages through each subtopic. The largest top-level topics are *Microsoft Cloud Growth and Economics*
(347 passages) and *Microsoft Quarterly Business Outlook* (160).

**Learn.**
- Topics are a second, independent lens on the same chunks. They come from the vectors, not the
  ontology or the entity graph. No schema to design, but also no typed relationships to query.
- The builder warns that 1,545 chunks is below its recommended 2,000 for clustering quality. With a
  small corpus expect broad topics; that's an honest result, not a bug.
- Topics describe what the calls *talk about* (guidance, cloud margins, gaming), which the
  ontology deliberately doesn't model. Entities describe *who and what* is involved. They complement
  each other; neither replaces the other.
- Our committed `runs/07_topics.log` ends in an error: an earlier version of the export asked for
  more sitemap nodes than the consumer allows (2,000). The build, verify, publish and retrieval
  binding before it had all succeeded, so `runs/07_topics_export.log` shows the export re-run on its own.

## 08 · Evaluate: is the graph worth it?

```powershell
python scripts/08_evaluate.py                        # every question through every arm
python scripts/08_evaluate.py --questions Q1,L6      # a subset (merged into saved results)
python scripts/08_evaluate.py --rejudge              # re-grade the saved answers, no retrieval
python scripts/08_evaluate.py --summary              # reprint the scoreboard, no model calls
```

Fourteen questions, seven retrieval arms. Each arm only retrieves; the same prompt and model answer
from whatever it found, and an LLM judge grades the answer against the expected items.

**Questions.** Q1–Q5 come from Microsoft's Foundry IQ skills plugin (`eval/seed_questions.json`:
one call, who-asked-whom, a false premise). L1–L9 were written for this lab
(`eval/lab_questions.json`). Each has a category for how it picks its calls, because that decides
whether scoping can help:

| Category | Questions | Example |
| --- | --- | --- |
| Named calls | Q1–Q4, L1 | "on the FY15 fourth quarter call" |
| Described period | L6–L8 | "the January 2025 call", "the most recent call", "calls held in calendar 2024" |
| Whole collection | L2–L4, L9 | "which Goldman Sachs analysts, across all calls?" |
| Wrong premise | Q5, L5 | a false claim the answer should correct |

**The scope resolver.** Step 08 first writes `artifacts/calls.json`, a catalog of the 49 calls:
fiscal year and quarter, the months the quarter covers, and the date the call was held (read from
each transcript's first lines). Microsoft's fiscal year starts on 1 July, so the January 2025 call
reports FY25 Q2. The resolver is one model call that reads the question and this catalog and
returns the calls it means, with a reason, or none for the whole collection. Nothing in it is
specific to the evaluation questions: it's what a search box with a date filter would do for a user.

**Arms.** Four use the service as documented with the question as it is; three add the resolver.

| Group | Arm | What it does |
| --- | --- | --- |
| Out of the box | `hybrid` | One Search query: BM25 + vectors, fused and semantically re-ranked. Top 10 chunks. |
| | `hybrid_topics` | Hybrid with `topicGraph: balanced`, so vector candidates are spread across topics. |
| | `kb_plain` | Knowledge base over a searchIndex knowledge source on the same chunk index: the model plans sub-queries, but has no graph tool. |
| | `kb_graph` | Knowledge base over the graph knowledge source: the model can also call `graph_search` (natural language → GQL). |
| Scope first | `hybrid_scoped` | Resolver, then `hybrid` with a `filter` on `blob_url` to the chosen transcripts. |
| | `kb_plain_scoped` | Resolver, then `kb_plain` with `filterAddOn` on the knowledge source, the documented query-time filter. |
| | `graph_scoped` | Resolver, then `kb_graph`, keeping only the graph rows the chosen calls' own triples state (see below). A lab extension. |

When the resolver picks the whole collection, a scope-first arm has nothing to filter and reuses its
twin's result. In a real index you'd add `fiscal_year`, `quarter` and `call_date` as filterable fields
on every chunk; managed ingestion generates this index, so the lab filters on the blob URL instead.

**What you'll see.** The run takes about 14 minutes (three questions in parallel) and ends with a
scoreboard: recall, precision, lists answered and wrong items, premise handling, evidence hit,
on-call share, latency and tokens, then recall by category. Each question also prints the
resolver's decision, the GQL the knowledge base generated, which transcripts each arm retrieved and
which expected items the judge found missing. `--rejudge` re-grades the saved answers when you
change the judge; `--summary` recomputes the scoreboard from `artifacts/eval/results.json`.

**What to learn.**

- Out of the box, nothing turns "the January 2025 call" into the right transcript. All 49 calls have
  the same speakers and topics, and a Q&A chunk doesn't say which call it came from. Scoping first,
  with documented filters, was the biggest improvement in the run.
- The graph only helps if its rows reach the answer. The knowledge base fits everything it
  retrieved into `maxOutputSize`, and if a `graph_search` result doesn't fit it is dropped, with a
  warning in that activity entry. Our first runs hit that on almost every question: provenance
  hydration returned whole chunk documents, 3,072-float vectors included. Setting
  `hydrateDocuments.select` to `uid,snippet,snippet_parent_id,blob_url` (as Microsoft's example
  does) fixed it. Always read the activity warnings.
- A knowledge base can answer with HTTP 206 (partial content): one step failed and the rest is
  usable. The lab accepts it, but reads the activity: when the service's own model call was
  throttled (a `graph_search` entry with an `error` and no GQL), the graph simply contributed
  nothing. The lab retries those, otherwise the graph arm is scored on an empty graph step.
- Merged entities lose *where* a fact was said. "Amy Hood answeredQuestionFrom Keith Weiss" is one
  edge for all the calls it happened in, and GQL can't filter on the source document. The graph
  knowledge source is an azureBlob source, which rejects `filterAddOn` (HTTP 400). So
  `graph_scoped` checks each row against the extracted triples: every relationship type in the GQL
  must be stated, between the row's names, in a chunk of a chosen call, as the Foundry IQ plugin's
  dataset profile does. Per-row provenance looked like the obvious tool, but the service returns at
  most 50 evidence items per row, and an edge stated in every call ("Amy Hood worksFor Microsoft")
  fills them before the edge the question is about.
- Score precision as well as recall. Unscoped, the merged graph pads "who asked on this call?" with
  analysts from other calls, and recall doesn't notice. And precision alone flatters an answer that
  names nothing, which is why the scoreboard also counts the lists each arm answered and the wrong
  items it named.

**Explorer:** *Compare* shows the scoreboard in its two groups, the resolver's decision for every
question, and each arm's answer, grade, evidence, tokens and latency side by side. With live mode on
you can type your own question and let the resolver pick its calls, search the whole collection, or
pick calls yourself.

The results and what we make of them: [findings.md](findings.md).

## 09 · Publish the explorer

```powershell
python scripts/09_deploy_app.py                               # print the plan
python scripts/09_deploy_app.py --apply                       # build in Azure and deploy
python scripts/09_deploy_app.py --apply --app-location northeurope
python scripts/09_deploy_app.py --apply --image explorer:mine   # no ACR Tasks: see app/README.md
```

Adds a container registry, a managed identity with read-only roles and a Container Apps environment
to the lab's resource group, builds the image with ACR Tasks (no local Docker) and deploys one
container app that scales to zero. The image bakes in `artifacts/` and `runs/`, so re-run it after
re-running any step. The URL is printed and saved to `.lab/state.json` as `appUrl`.

If Azure answers `ManagedEnvironmentCapacityHeavyUsageError`, Container Apps has no room for new
environments in that region; pass `--app-location` with another region (the app only calls public
endpoints, so it can live anywhere). Ours runs in North Europe for that reason.

**Live mode is on by default and the app has no sign-in**: anyone with the URL can run GQL and
comparisons that spend your Search and Azure OpenAI capacity. Use `--no-live` for a snapshot-only
app, or delete the app when you're done.

## Run the explorer locally instead

```powershell
npm --prefix app/web install
npm --prefix app/web run build
python -m uvicorn app.api.main:app
```

Open http://127.0.0.1:8000. Without any Azure resources it shows the committed snapshots; set
`LIVE_QUERIES=1` to query your own lab (see [app/README.md](../app/README.md)).
