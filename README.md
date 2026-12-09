# Foundry IQ graph lab

<p align="center">
  <img src="docs/assets/pipeline.svg" alt="Pipeline: transcripts and an ontology go through Azure AI Search managed ingestion into a chunk index and an entity graph; a topic graph is clustered from the chunks; seven retrieval arms are compared in an explorer app." width="100%">
</p>

A hands-on lab for the **entity graph** and **topic graph** that Foundry IQ (Azure AI Search) can
build for you. Nine numbered scripts take 49 Microsoft earnings-call transcripts from a blob container
to a queryable knowledge graph, then measure whether graph retrieval actually beats plain hybrid search.
An explorer app lets you see every step: the ontology, the pipeline Search generated, every entity and
the passage it came from, the topics, and the answers side by side.

It is a learning lab, not a reference architecture: minimal infrastructure, no sign-in on the app,
no production hardening. Everything is transparent on purpose.

**You will learn**

- how an **ontology** (JSON-LD) steers what graph extraction can and can't find;
- what **managed ingestion** generates from one knowledge-source `PUT`: split, embed and
  triple-extraction skills writing a chunk index and a graph index;
- how to read a graph with **GQL** and trace every fact to its **evidence** chunk;
- what a **topic graph** is, how it is clustered from the same vectors, and how
  `topicGraph: balanced` changes hybrid results;
- why real questions ("the most recent call") need a **scope** step before any retrieval, and how to
  add one with documented filters;
- where the graph helps (aggregating across calls, compact evidence once scoped) and where it doesn't
  (false premises, anything the ontology doesn't model, unmerged names, latency), measured against six
  other retrieval strategies.

Our own run is committed (`runs/` logs and `artifacts/` JSON, with account identifiers masked), so you
can read everything and open the explorer **without an Azure subscription**.

> Inspired by Microsoft's post
> [Knowledge graphs in Foundry IQ: improve evidence recall with fewer tokens](https://techcommunity.microsoft.com/blog/azure-ai-foundry-blog/knowledge-graphs-in-foundry-iq-improve-evidence-recall-with-fewer-tokens/4573663)
> and its [Foundry IQ skills plugin](https://github.com/microsoft/GitHub-Copilot-for-Azure/tree/main/plugins/foundry-iq-skills).
> Entity and topic graphs are preview features; API versions and behaviour may change.

## Contents

- [Look without deploying](#look-without-deploying)
- [Prerequisites](#prerequisites)
- [Quick start](#quick-start)
- [The steps](#the-steps)
- [The explorer](#the-explorer)
- [What we found](#what-we-found)
- [Cost and clean-up](#cost-and-clean-up)
- [Troubleshooting](#troubleshooting)
- [Repository layout](#repository-layout)
- [Credits and licences](#credits-and-licences)

## Look without deploying

The explorer runs locally on the committed snapshots. You need Python 3.11+ and Node 20+:

```powershell
git clone https://github.com/Jbetts05/foundry-knowledge.git
cd foundry-knowledge
python -m venv .venv
.\.venv\Scripts\Activate.ps1            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
npm --prefix app/web install
npm --prefix app/web run build
python -m uvicorn app.api.main:app
```

Open http://127.0.0.1:8000. Live queries are off, so nothing calls Azure.

## Prerequisites

To build your own lab:

| You need | Notes |
| --- | --- |
| An Azure subscription where you are **Owner** (or Contributor + User Access Administrator) | The scripts create role assignments |
| Azure OpenAI quota in your region for `gpt-5.6-luna` (GlobalStandard, 100K TPM) and `text-embedding-3-large` (Standard, 100K TPM) | Lower capacity works but step 05 gets slower |
| Azure AI Search **Basic** in the same region, with the entity-graph preview available | We used **Sweden Central** |
| [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli) 2.60+, signed in with `az login` | Every script uses your `az` identity; no keys |
| Python 3.11+ and Node 20+ | Node only for the explorer app |

Setup is the same as above: create the virtual environment and `pip install -r requirements.txt`.
If your organisation's policy disables public network access on storage accounts, read
[docs/storage-network.md](docs/storage-network.md) before step 01.

## Quick start

```powershell
az login
python scripts/01_provision.py            # read the plan
python scripts/01_provision.py --apply    # ~10 min
python scripts/02_fetch_corpus.py
python scripts/03_upload_corpus.py
python scripts/04_ontology.py
python scripts/05_entity_graph.py         # ~70 min: go and get lunch
python scripts/06_explore_graph.py
python scripts/07_topics.py               # asks you to approve each plan card
python scripts/08_evaluate.py             # ~14 min
python scripts/09_deploy_app.py           # read the plan
python scripts/09_deploy_app.py --apply   # prints the explorer URL
```

Every script can be re-run safely, and anything that creates resources shows a plan before
`--apply`. Each one prints what it is doing and mirrors it to `runs/<script>.log`.

## The steps

| Step | Script | What happens | You look at |
| --- | --- | --- | --- |
| 01 | `01_provision.py` | Search (Basic), Foundry with two model deployments, Storage, a tiny VNet for uploads, Entra role assignments | `runs/01_provision.log` |
| 02 | `02_fetch_corpus.py` | Downloads and hash-checks the 49 transcripts | `data/corpus/` |
| 03 | `03_upload_corpus.py` | A one-shot container uploads them to Blob through a private endpoint, then is deleted | `runs/03_upload_corpus.log` |
| 04 | `04_ontology.py` | Validates the ontology: 4 classes, 8 relationships, 1 attribute | **Ontology** view |
| 05 | `05_entity_graph.py` | One knowledge-source `PUT`; Search generates and runs split → embed → triple extraction | **Ingestion** view |
| 06 | `06_explore_graph.py` | Exports entities, relationships, evidence and worked GQL queries | **Entities**, **Graph**, **Queries** |
| 07 | `07_topics.py` | Clusters the chunk vectors into named topics and enables topic-balanced retrieval | **Topics** view |
| 08 | `08_evaluate.py` | 14 questions × 7 retrieval arms (4 out of the box, 3 scope first), one answer model, LLM-judged | **Compare** view |
| 09 | `09_deploy_app.py` | Builds and deploys the explorer to Azure Container Apps | the app |

The [walkthrough](docs/walkthrough.md) explains each step in depth: what to look for and what it
teaches.

## The explorer

<table>
  <tr>
    <td width="50%"><img src="docs/assets/explorer-entity.png" alt="Entities view: Amy Hood selected, with merged aliases, the calls that mention her and her graph neighbourhood"></td>
    <td width="50%"><img src="docs/assets/explorer-topics.png" alt="Topics view: the topic tree with one topic open, showing its summary, the calls it comes up in and its member passages"></td>
  </tr>
  <tr>
    <td><b>Entities.</b> Each entity with its merged spellings, the calls it appears in and its neighbours.</td>
    <td><b>Topics.</b> The topic tree. Each topic traces back to its passages.</td>
  </tr>
  <tr>
    <td><img src="docs/assets/explorer-graph.png" alt="Graph view: the whole entity graph, coloured by type, with type and relationship filters"></td>
    <td><img src="docs/assets/explorer-compare.png" alt="Compare view: seven retrieval arms in two groups, out of the box and scope first, with recall, precision, answered and wrong items, evidence, latency, token columns and recall by question category"></td>
  </tr>
  <tr>
    <td><b>Graph.</b> The whole entity graph, filtered by type, relationship and degree.</td>
    <td><b>Compare.</b> Seven retrieval arms scored on the same questions.</td>
  </tr>
</table>

| View | Shows |
| --- | --- |
| Overview | Corpus, counts, run outcomes |
| Ontology | Classes, relationships and the questions each relationship serves |
| Ingestion | The data source, indexer, skillset and indexes Search generated, and the indexer history |
| Entities | Every entity with its facts; each fact links to the passage it came from |
| Graph | The whole entity graph, filterable by type, relationship and degree |
| Queries | Worked GQL queries with rows and evidence; run your own in live mode |
| Topics | The topic hierarchy and each topic's member passages |
| Compare | The evaluation scoreboard and every arm's answer side by side, with the scope each question resolved to; ask your own question in live mode and override its scope |
| Run logs | Every `runs/*.log` and the script that wrote it |

Run it locally (above) or publish it with step 09. **Live mode** (on by default when deployed) lets
visitors run GQL and comparisons against your lab. The app has no sign-in, so anyone with the URL
spends your Search and Azure OpenAI capacity. Deploy with `--no-live` for snapshots only. More in
[app/README.md](app/README.md).

## What we found

Fourteen questions, seven retrieval arms, one answer model, an LLM judge. One run, so read it as where
each approach breaks rather than as a benchmark.

| Arm | Recall | Wrong items | Latency | Tokens to the answer model |
| --- | --: | --: | --: | --: |
| Hybrid search | 0.19 | 0 | 8 s | 4,100 |
| Knowledge base (agentic retrieval), no graph | 0.28 | 0 | 14 s | 24,500 |
| Knowledge base + entity graph | 0.43 | 14 | 34 s | 15,400 |
| Scope first → hybrid + filter | 0.61 | 0 | 15 s | 4,300 |
| Scope first → knowledge base + `filterAddOn` | **0.77** | 0 | 23 s | 19,300 |
| Scope first → entity graph, rows checked against the calls | 0.66 | 4 | 38 s | 6,100 |

(The seventh arm, topic-balanced hybrid, scored 0.26.) "Scope first" means one small model call reads
the question and a catalog of the 49 calls, picks the calls it means (14 of 14 right), and a filter
does the rest.

- **Real questions don't name documents.** "Who asked questions on the January 2025 call?" defeats
  every unscoped arm: they find the call's opening page but not its Q&A, which looks like every other
  call's. On the three questions that describe a period in words, the best unscoped arm scored 0.06.
- **Scope first is the biggest lever.** It took agentic retrieval from 0.28 to 0.77 and hybrid from
  0.19 to 0.61, using only documented filters. Scoped to a described period, the graph was best (0.98).
- **Aggregation across documents is the graph's win.** "Which Goldman Sachs analysts asked questions,
  across every call?" is one GQL query: full marks with 4,600 tokens of evidence, where agentic
  retrieval over passages needed 39,000.
- **Unscoped, the merged graph pads answers** with people from other calls (14 wrong names), it can't
  count what the ontology doesn't model ("who asked on the most calls?" scored 0, calls aren't
  entities), and an empty graph result never corrected a false premise.
- **Read the activity log.** Dropped graph results, internal throttling (HTTP 206) and a 50-evidence
  cap each cost the graph arm silently before we caught them.

Full results, per question and per arm, and what we'd build for real:
[docs/findings.md](docs/findings.md).

## Cost and clean-up

While idle the lab costs roughly what Search Basic, the NAT gateway with its public IP, the private
endpoint, and (after step 09) the container registry cost per day. Model calls are pay-per-token: step
05 is the big one (an extraction call per chunk), steps 07 and 08 are small. The container app scales
to zero. Check current prices for your region in the Azure pricing calculator.

Delete everything when you're done:

```powershell
az group delete --name rg-foundry-iq-graph-lab --yes
az cognitiveservices account list-deleted --query "[].name" -o tsv   # the Foundry resource is soft-deleted
az cognitiveservices account purge --location swedencentral --resource-group rg-foundry-iq-graph-lab --name <foundry-name>
```

If step 01 created a policy waiver, it is scoped to the storage account and goes with it.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| Step 01: `InsufficientQuota` or the model isn't offered | Pick a region with quota for both models (`--location`), or lower `chatCapacity` / `embeddingCapacity` in `infra/lab.bicep` |
| Step 01 stops with "No compliance record names the policy yet" | Azure Policy hasn't scanned the new storage account yet. Wait up to 30 minutes and re-run. See [storage-network.md](docs/storage-network.md) |
| `403` from Search or Azure OpenAI right after step 01 | Role assignments take a few minutes to propagate. Re-run the step |
| Step 05 looks stuck | It isn't: about a minute per transcript. `--no-wait` returns immediately, and re-running resumes watching |
| Step 07 warns the corpus is below 2,000 chunks | Expected for 49 transcripts. Topics will be broad |
| Step 09: `ManagedEnvironmentCapacityHeavyUsageError` | Container Apps is full in that region. Re-run with `--app-location northeurope` (or another region) |

## Repository layout

```
scripts/      the numbered steps (start here)
lab/          shared helpers: state, run logs, redaction, Search REST, graph export, retrieval arms
ontology/     earnings-v1.jsonld, the extraction schema
eval/         evaluation questions and expected answers
infra/        Bicep: the lab, the upload network and container, the explorer app
app/          the explorer: FastAPI backend (api/) and React front end (web/)
artifacts/    JSON snapshots each step saves; the explorer reads only these (plus runs/)
runs/         one log per script, from our run
docs/         walkthrough, findings, storage networking
data/         corpus manifest (the transcripts themselves are downloaded, not committed)
```

`.lab/state.json` (git-ignored) holds your deployment's resource names. Delete it to start fresh
in a new resource group.

## Credits and licences

- **Corpus**: Microsoft earnings-call transcripts from
  [Azure-Samples/azure-search-sample-data](https://github.com/Azure-Samples/azure-search-sample-data),
  under the Community Data License Agreement – Permissive 2.0
  ([artifacts/DATA-LICENSE.txt](artifacts/DATA-LICENSE.txt)). `artifacts/chunks.json` contains
  passages from it.
- **Seed questions** Q1–Q5 come from the same sample data.
- **Topic builder**: step 07 downloads Microsoft's
  [foundry-iq-skills plugin](https://github.com/microsoft/GitHub-Copilot-for-Azure/tree/main/plugins/foundry-iq-skills)
  (MIT) at a pinned commit and runs it; it isn't vendored here.
- **Docs**: [Create and query an entity graph](https://learn.microsoft.com/azure/search/agentic-knowledge-source-how-to-entity-graph)
  on Microsoft Learn.

This repository's own code doesn't have a licence yet.
