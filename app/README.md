# Graph lab explorer

A small web app for browsing everything the lab scripts produced: the ontology, the
generated ingestion pipeline, the extracted entity graph, the saved GQL queries, the topic
graph and the retrieval comparison. Every view reads the JSON snapshots in `artifacts/`
and the run logs in `runs/`, so it works offline once the scripts have run. Views whose
inputs are missing tell you which script produces them.

It is a learning aid, not production software: there is no authentication. Run locally,
live queries are off unless you turn them on; `scripts/09_deploy_app.py` turns them on
unless you pass `--no-live`.

```
app/
  api/main.py     FastAPI backend: serves artifacts, chunks, logs, scripts and the built UI
  web/            Vite + React + TypeScript single-page app (hand-written CSS, Cytoscape graphs)
  Dockerfile      two-stage image (node builds the UI, python serves it); build from repo root
```

## Run locally

From the repository root, with the lab's virtual environment
(`requirements.txt` already includes `fastapi` and `uvicorn`):

```powershell
npm --prefix app/web install
npm --prefix app/web run build
.\.venv\Scripts\python.exe -m uvicorn app.api.main:app --reload
```

Open http://127.0.0.1:8000. The API is under `/api` (try `/api/manifest` or `/docs`).

### Working on the UI

Run the API as above, then start Vite's dev server in a second terminal. It proxies
`/api` to port 8000 and reloads on save:

```powershell
npm --prefix app/web run dev
```

Open http://127.0.0.1:5173.

## API

| Route | Returns |
| --- | --- |
| `GET /api/health` | `{"ok": true}` |
| `GET /api/manifest` | which artifacts, logs and scripts exist, run outcomes, corpus counts, whether live mode is on |
| `GET /api/artifacts/{path}` | a JSON file under `artifacts/` (only `.json`; no path traversal) |
| `GET /api/chunks/{key}`, `POST /api/chunks` | chunk text by key (e.g. `FY14Q4#0`, URL-encoded as `FY14Q4%230`); POST `{"keys": [...]}` for a batch |
| `GET /api/logs`, `GET /api/logs/{name}` | `runs/<name>.log` |
| `GET /api/scripts`, `GET /api/scripts/{name}` | `scripts/<name>.py` |
| `GET /api/docs/{name}` | `docs/<name>.md`, if present |
| `GET /api/license` | the corpus data licence |
| `POST /api/live/gql` | live mode only: runs a read-only GQL query against the graph index |
| `POST /api/live/compare` | live mode only: `{"question": "...", "calls": [...]}` through every retrieval arm, as `scripts/08_evaluate.py` runs them (no judge). Omit `calls` to let the scope resolver pick the calls, send `[]` for the whole collection, or list call IDs (`"FY25Q2"`) to pick them yourself |

## Live mode

By default the explorer only shows saved snapshots. To let visitors run their own GQL
queries and ask their own questions, set these before starting the server:

```powershell
$env:LIVE_QUERIES = "1"
$env:SEARCH_ENDPOINT = "https://<your-search-service>.search.windows.net"
$env:GRAPH_INDEX = "ks-earnings-v1-graph-index"   # default
.\.venv\Scripts\python.exe -m uvicorn app.api.main:app
```

Next to the scripts, live compare reads every resource name from `.lab/state.json`. In a
container it reads app settings instead (`lab.retrieval.Config.from_env`): `SEARCH_ENDPOINT`,
`OPENAI_ENDPOINT`, `BLOB_CONTAINER_URL` (required), and optionally `CHAT_DEPLOYMENT`,
`KNOWLEDGE_SOURCE`, `PLAIN_KNOWLEDGE_SOURCE`, `SEMANTIC_CONFIG`, `KB_GRAPH`, `KB_PLAIN`,
`TOPIC_RETRIEVAL=1`. `scripts/09_deploy_app.py`
sets them for you. At most `LIVE_COMPARE_CONCURRENCY` (default 2) comparisons run at once;
extra requests get HTTP 429.

The backend signs requests with `DefaultAzureCredential` (your `az login` locally, a
managed identity when deployed). That identity needs **Search Index Data Reader** on the
search service and **Cognitive Services OpenAI User** on the Foundry resource (the answer
model). Queries containing `CREATE`, `DELETE`, `SET`, `MERGE`, `REMOVE`, `DROP` or
`INSERT` are rejected before they reach Azure.

`LAB_ROOT` overrides where the backend looks for `artifacts/`, `runs/`, `scripts/` and
friends (default: the repository root).

## Container

```powershell
docker build -f app/Dockerfile -t graph-lab-explorer .
docker run --rm -p 8000:8000 graph-lab-explorer
```

The image bakes in the current `artifacts/`, `runs/`, `scripts/`, `ontology/`, `eval/` and
`docs/`, so rebuild it after re-running the scripts. Ignore rules are in the root
`.dockerignore`, which keeps `.lab/` and the raw corpus out of the image.

To publish it on Azure Container Apps, run `scripts/09_deploy_app.py` (it builds the image
in Azure with ACR Tasks, so Docker isn't needed locally). If Container Apps has no capacity
in the lab's region (`ManagedEnvironmentCapacityHeavyUsageError`), add
`--app-location <region>`: the app only calls public endpoints, so any region works, and
the choice is remembered for later runs.

If your subscription doesn't allow ACR Tasks, run the script once so it creates the
registry (the build step will fail), then build and push yourself and deploy that tag:

```powershell
az acr login --name <registry>                     # crfiqgraph<suffix>, printed by the script
docker build -f app/Dockerfile -t <registry>.azurecr.io/explorer:mine .
docker push <registry>.azurecr.io/explorer:mine
python scripts/09_deploy_app.py --apply --image explorer:mine
```

## Data

The corpus is Microsoft earnings-call transcripts from
[Azure-Samples/azure-search-sample-data](https://github.com/Azure-Samples/azure-search-sample-data),
licensed under the Community Data License Agreement – Permissive 2.0
(see `artifacts/DATA-LICENSE.txt`). Extracted facts can be wrong; the explorer always
links them back to the passage they came from so you can check.
