# Foundry IQ Graph Lab

<p align="center">
  <img src="docs/assets/pipeline.svg" alt="Pipeline: transcripts and an ontology flow through Azure AI Search managed ingestion into a chunk index and entity graph; a topic graph clusters the chunks; retrieval strategies are compared in the explorer app." width="100%">
</p>

End-to-end lab and interactive explorer for **Entity Graphs** and **Topic Graphs** in Foundry IQ (Azure AI Search), built over 49 Microsoft earnings-call transcripts (FY14 Q4–FY26 Q4).

Inspired by Microsoft's [Knowledge graphs in Foundry IQ](https://techcommunity.microsoft.com/blog/azure-ai-foundry-blog/knowledge-graphs-in-foundry-iq-improve-evidence-recall-with-fewer-tokens/4573663) and [Foundry IQ skills plugin](https://github.com/microsoft/GitHub-Copilot-for-Azure/tree/main/plugins/foundry-iq-skills). All run logs (`runs/`) and snapshots (`artifacts/`) are committed with account identifiers masked, so the explorer works locally without an Azure subscription.

## Contents

- [Run locally (no Azure)](#run-locally-no-azure)
- [Deploy your own lab](#deploy-your-own-lab)
- [Pipeline steps](#pipeline-steps)
- [Explorer views](#explorer-views)
- [Benchmark results](#benchmark-results)
- [Cost and clean-up](#cost-and-clean-up)
- [Repository layout](#repository-layout)

## Run locally (no Azure)

Requires Python 3.11+ and Node 20+:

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

Open `http://127.0.0.1:8000`. Live queries are off by default.

## Deploy your own lab

**Prerequisites:** Azure subscription (Owner, or Contributor + User Access Administrator), Azure CLI 2.60+ (`az login`), Azure AI Search Basic (entity-graph preview region, e.g. `swedencentral`), and Azure OpenAI quota for `gpt-5.6-luna` + `text-embedding-3-large`. If Azure Policy disables public Blob access, see [docs/storage-network.md](docs/storage-network.md).

```powershell
az login
python scripts/01_provision.py --apply    # ~10 min
python scripts/02_fetch_corpus.py
python scripts/03_upload_corpus.py
python scripts/04_ontology.py
python scripts/05_entity_graph.py         # ~50 min
python scripts/06_explore_graph.py
python scripts/07_topics.py               # approves plan cards
python scripts/08_evaluate.py             # ~5 min
python scripts/11_capacity_evidence.py    # ~3 min
python scripts/09_deploy_app.py --apply   # prints explorer URL
```

Scripts are idempotent, print plans before creating resources, and log every REST call to `runs/<script>.log`.

## Pipeline steps

| Step | Script | Purpose | Explorer view |
| --- | --- | --- | --- |
| 01 | `01_provision.py` | Search (Basic), Foundry (`gpt-5.6-luna`, `text-embedding-3-large`), Storage, upload VNet, Entra RBAC | `runs/01_provision.log` |
| 02 | `02_fetch_corpus.py` | Downloads and hash-checks the 49 transcripts | `data/corpus/` |
| 03 | `03_upload_corpus.py` | Uploads transcripts over Private Endpoint with `fiscal_year` and `call_id` Blob metadata | `runs/03_upload_corpus.log` |
| 04 | `04_ontology.py` | Validates the 9-class, 18-relationship, 7-attribute JSON-LD ontology (`earnings-v2.jsonld`) | **Ontology** |
| 05 | `05_entity_graph.py` | Creates managed ingestion (split → embed → `MergeSkill` call context → triple extraction) and projects chunk metadata | **Ingestion** |
| 06 | `06_explore_graph.py` | Exports entities, edges, evidence chunks, and worked GQL queries | **Entities**, **Graph**, **Queries** |
| 07 | `07_topics.py` | Clusters chunk vectors into a 2-level topic hierarchy and binds `topicGraph: balanced` | **Topics** |
| 08 | `08_evaluate.py` | Evaluates 8 retrieval arms on direct earnings questions (E1–E9) and structured relationship questions (20Q) | **Compare** |
| 09 | `09_deploy_app.py` | Builds and deploys the explorer to Azure Container Apps (`--no-live` for snapshots only) | Live app |
| 10 | `10_ontology_experiment.py` | Side-by-side ontology benchmark (`--replace` to rebuild an isolated candidate) | `artifacts/experiments/` |
| 11 | `11_capacity_evidence.py` | Pre-answer thematic evidence recall (3 trials × 3 arms, 24 capacity facts) | **Compare** |

Full step-by-step reference: [docs/walkthrough.md](docs/walkthrough.md).

## Explorer views

<table>
  <tr>
    <td width="50%"><img src="docs/assets/explorer-entity.png" alt="Entities view"></td>
    <td width="50%"><img src="docs/assets/explorer-topics.png" alt="Topics view"></td>
  </tr>
  <tr>
    <td><b>Entities.</b> Resolved entities, merged aliases, calls, and neighbours linked to source chunks.</td>
    <td><b>Topics.</b> Two-level topic hierarchy mapped back to member passages.</td>
  </tr>
  <tr>
    <td><img src="docs/assets/explorer-graph.png" alt="Graph view"></td>
    <td><img src="docs/assets/explorer-compare.png" alt="Compare view"></td>
  </tr>
  <tr>
    <td><b>Graph.</b> Interactive graph filtered by type, relationship, and degree.</td>
    <td><b>Compare.</b> Thematic evidence recall, answer-quality scoreboards, and live query mode.</td>
  </tr>
</table>

Live mode (default when deployed; no auth) lets visitors run read-only GQL and live retrieval comparisons. Deploy with `--no-live` for read-only snapshots. See [app/README.md](app/README.md).

## Benchmark results

### Thematic evidence recall (step 11)

AI-capacity question across all 49 calls, graded against 24 transcript-grounded claims before answer synthesis (3 trials per arm, `earnings-v2`):

| Configuration | Facts / trial (of 24) | Mean recall | Graph rows | Total tokens |
| --- | --- | --: | --: | --: |
| RAG | 10, 17, 15 | 58.3% | — | 83,277 |
| RAG + Entities | 18, 15, 18 | 70.8% | 3/3 | 49,376 (−41%) |
| RAG + Entities + Topics | 18, 19, 17 | **75.0%** | 3/3 | **49,306 (−41%)** |

### Answer quality (step 08, active `earnings-v2`)

29 main-suite questions + 15 call-scoped questions, `gpt-5.6-luna`, 0 errors:

| Benchmark | RAG | RAG + Entities | RAG + Entities + Topics | Best call-scoped arm |
| --- | --: | --: | --: | --: |
| Direct earnings (E1–E9) | 7/9 (0.833 recall) | **8/9 (0.944 recall, −25% tok)** | 6/9 (0.778 recall) | — |
| Structured stress (20Q) | 5/20 (0.392 recall) | 2/20 (0.424 recall, −59% tok) | **5/20 (0.635 recall, −60% tok)** | — |
| Call-scoped suite (15Q) | — | — | — | **13/15 (`kb_plain_scoped`, 0.966 recall)** |

Full breakdown and ontology comparison (`v1` vs. `v2`): [docs/findings.md](docs/findings.md).

## Cost and clean-up

Idle cost is Azure AI Search Basic, NAT gateway + public IP, private endpoint, and ACR Basic (Container App scales to zero).

```powershell
az group delete --name rg-foundry-iq-graph-lab --yes
az cognitiveservices account list-deleted --query "[].name" -o tsv
az cognitiveservices account purge --location swedencentral --resource-group rg-foundry-iq-graph-lab --name <foundry-name>
```

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `InsufficientQuota` in step 01 | Change `--location` or lower capacities in `infra/lab.bicep` |
| Step 01 stops on storage policy waiver | Wait up to 30 min for Azure Policy scan and re-run; see [docs/storage-network.md](docs/storage-network.md) |
| `403` right after step 01 | Wait 2–3 min for Entra RBAC propagation and re-run |
| Step 07 warns `< 2,000 chunks` | Expected for 49 transcripts (1,545 chunks); topics are broader |
| `ManagedEnvironmentCapacityHeavyUsageError` in step 09 | Re-run with `--app-location northeurope` |

## Repository layout

```
scripts/      numbered lab scripts (01–11)
lab/          shared modules: state, run logs, redaction, Search REST, graph export, retrieval
ontology/     earnings-v1.jsonld (baseline) and earnings-v2.jsonld (active 9-class schema)
eval/         structured stress questions, direct earnings questions, and 24 capacity claims
infra/        Bicep templates for lab resources, private upload container, and explorer app
app/          FastAPI backend (api/) and Vite + React + Cytoscape UI (web/)
artifacts/    committed JSON snapshots served by the explorer
runs/         redacted script run logs
docs/         walkthrough, findings, storage networking
tests/        unit tests for ontology validation, metadata projection, and evaluation
```

## Credits and licences

- **Corpus:** Microsoft earnings-call transcripts from [Azure-Samples/azure-search-sample-data](https://github.com/Azure-Samples/azure-search-sample-data) (CDLA-Permissive-2.0, `artifacts/DATA-LICENSE.txt`).
- **Foundry IQ skills plugin:** [microsoft/GitHub-Copilot-for-Azure](https://github.com/microsoft/GitHub-Copilot-for-Azure/tree/main/plugins/foundry-iq-skills).
