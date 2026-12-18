"""Explorer API: read-only access to everything the lab scripts produced.

The explorer never talks to Azure by default. It reads the files the numbered scripts wrote:

    artifacts/**/*.json   JSON snapshots: ontology, entity graph, GQL examples, topics, evaluation
    runs/<script>.log     what each script printed ("show your working")
    scripts/<script>.py   the code that produced them
    docs/<name>.md        optional notes per step

Live mode is opt-in. With LIVE_QUERIES=1, visitors can run read-only GQL against the graph index
(POST /api/live/gql, needs SEARCH_ENDPOINT) and ask their own question of every retrieval arm
(POST /api/live/compare). Compare reads resource names from .lab/state.json when it runs beside the
scripts, otherwise from app settings (see lab.retrieval.Config.from_env). Authentication is Microsoft
Entra ID (managed identity when deployed, `az login` locally), so there are no keys here.

Run from the repo root:  python -m uvicorn app.api.main:app --reload
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel

CODE_ROOT = Path(__file__).resolve().parents[2]  # repo root: app/api/main.py -> app/api -> app -> root
ROOT = Path(os.environ.get("LAB_ROOT") or CODE_ROOT).resolve()
ARTIFACTS = ROOT / "artifacts"
RUNS = ROOT / "runs"
SCRIPTS = ROOT / "scripts"
DOCS = ROOT / "docs"
DIST = (CODE_ROOT / "app" / "web" / "dist").resolve()

LIVE = os.environ.get("LIVE_QUERIES") == "1"
SEARCH_ENDPOINT = os.environ.get("SEARCH_ENDPOINT", "")
KNOWLEDGE_SOURCE = os.environ.get("KNOWLEDGE_SOURCE", "ks-earnings-v2")
GRAPH_INDEX = os.environ.get("GRAPH_INDEX") or f"{KNOWLEDGE_SOURCE}-graph-index"

# The live console is read-only: refuse anything that could change the graph.
WRITE_KEYWORDS = re.compile(r"\b(CREATE|DELETE|SET|MERGE|REMOVE|DROP|INSERT)\b", re.IGNORECASE)
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
MAX_BATCH = 500

if str(CODE_ROOT) not in sys.path:
    sys.path.insert(0, str(CODE_ROOT))  # so `lab` (the scripts' helper package) imports in live mode

app = FastAPI(title="Foundry IQ lab explorer", docs_url="/api/swagger", redoc_url=None,
              openapi_url="/api/openapi.json")
app.add_middleware(GZipMiddleware, minimum_size=2048)


# ---------------------------------------------------------------- helpers

def transcript_order(name: str) -> tuple:
    """'FY14Q4' -> (14, 4) so transcripts sort by fiscal quarter, not alphabetically."""
    m = re.match(r"FY(\d+)Q(\d)", name)
    return (int(m.group(1)), int(m.group(2)), name) if m else (999, 9, name)


_chunk_cache: dict = {"mtime": None, "data": {}}


def chunks() -> dict[str, str]:
    """artifacts/chunks.json maps 'FY24Q4#21' -> chunk text. Re-read only when the file changes."""
    path = ARTIFACTS / "chunks.json"
    if not path.is_file():
        return {}
    mtime = path.stat().st_mtime
    if _chunk_cache["mtime"] != mtime:
        _chunk_cache.update(mtime=mtime, data=json.loads(path.read_text(encoding="utf-8")))
    return _chunk_cache["data"]


def chunk_row(key: str, text: str | None) -> dict:
    return {"key": key, "transcript": key.split("#")[0], "text": text}


def names(folder: Path, suffix: str) -> list[str]:
    if not folder.is_dir():
        return []
    return sorted(p.stem for p in folder.glob(f"*{suffix}") if p.is_file() and not p.stem.startswith("_"))


def first_line_of_docstring(path: Path) -> str:
    match = re.search(r'"""(.*?)(?:\n|""")', path.read_text(encoding="utf-8", errors="replace"))
    return match.group(1).strip() if match else ""


def log_info(name: str) -> dict:
    """Header and outcome of runs/<name>.log, as written by lab/runlog.py."""
    lines = (RUNS / f"{name}.log").read_text(encoding="utf-8", errors="replace").splitlines()
    title = started = ""
    # Composed logs (several runs joined) open with a "######## part 1 of N" banner, so look past it.
    for line in lines[:8]:
        if line.startswith("# started "):
            started = line.removeprefix("# started ").strip()
        elif line.startswith("# ") and ":" in line and not title:
            title = line.split(":", 1)[1].strip()
    last = next((line for line in reversed(lines) if line.strip()), "")
    status = "ok" if last.startswith("# finished OK") else "failed" if last.startswith("# FAILED") else "incomplete"
    return {"name": name, "title": title, "started": started, "status": status,
            "outcome": last.lstrip("# ").strip() if status != "incomplete" else ""}


def read_text(folder: Path, name: str, suffix: str) -> PlainTextResponse:
    if not SAFE_NAME.match(name):
        raise HTTPException(400, "Names may only contain letters, digits, '_', '-' and '.'.")
    path = folder / f"{name}{suffix}"
    if not path.is_file():
        raise HTTPException(404, f"{folder.name}/{name}{suffix} does not exist.")
    return PlainTextResponse(path.read_text(encoding="utf-8", errors="replace"))


# ---------------------------------------------------------------- read-only API

@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/manifest")
def manifest():
    """What exists right now, so each view can show an empty state instead of failing."""
    corpus = chunks()
    logs = names(RUNS, ".log")
    artifacts = sorted(p.relative_to(ARTIFACTS).as_posix() for p in ARTIFACTS.rglob("*.json")) \
        if ARTIFACTS.is_dir() else []
    return {
        "artifacts": artifacts,
        "logs": logs,
        "scripts": names(SCRIPTS, ".py"),
        "docs": names(DOCS, ".md"),
        "live": LIVE,
        "corpus": {"chunks": len(corpus),
                   "transcripts": sorted({k.split("#")[0] for k in corpus}, key=transcript_order)},
        "runs": {name: log_info(name) for name in logs},
        "license": (ARTIFACTS / "DATA-LICENSE.txt").is_file(),
    }


@app.get("/api/artifacts/{path:path}")
def artifact(path: str):
    target = (ARTIFACTS / path).resolve()
    if target.suffix != ".json" or not target.is_relative_to(ARTIFACTS.resolve()):
        raise HTTPException(400, "Only .json files under artifacts/ can be read.")
    if not target.is_file():
        raise HTTPException(404, f"artifacts/{path} does not exist yet.")
    return FileResponse(target, media_type="application/json", headers={"Cache-Control": "no-cache"})


@app.get("/api/license", response_class=PlainTextResponse)
def data_license():
    path = ARTIFACTS / "DATA-LICENSE.txt"
    if not path.is_file():
        raise HTTPException(404, "artifacts/DATA-LICENSE.txt is copied by scripts/06_explore_graph.py.")
    return path.read_text(encoding="utf-8", errors="replace")


@app.get("/api/chunks/{key}")
def chunk(key: str):
    """One chunk by key, e.g. /api/chunks/FY24Q4%2321 (the '#' must be URL-encoded)."""
    text = chunks().get(key)
    if text is None:
        raise HTTPException(404, f"No chunk {key} in artifacts/chunks.json.")
    return chunk_row(key, text)


class ChunkRequest(BaseModel):
    keys: list[str]


@app.post("/api/chunks")
def chunk_batch(req: ChunkRequest):
    """Batch fetch for evidence lists and topic members. Unknown keys come back with text null."""
    data = chunks()
    return [chunk_row(k, data.get(k)) for k in req.keys[:MAX_BATCH]]


@app.get("/api/logs")
def list_logs():
    return [log_info(name) for name in names(RUNS, ".log")]


@app.get("/api/logs/{name}", response_class=PlainTextResponse)
def get_log(name: str):
    return read_text(RUNS, name, ".log")


@app.get("/api/scripts")
def list_scripts():
    return [{"name": name, "summary": first_line_of_docstring(SCRIPTS / f"{name}.py")}
            for name in names(SCRIPTS, ".py")]


@app.get("/api/scripts/{name}", response_class=PlainTextResponse)
def get_script(name: str):
    return read_text(SCRIPTS, name, ".py")


@app.get("/api/docs/{name}", response_class=PlainTextResponse)
def get_doc(name: str):
    return read_text(DOCS, name, ".md")


# ---------------------------------------------------------------- live mode (opt-in)

class GqlRequest(BaseModel):
    gql: str


@app.post("/api/live/gql")
def live_gql(req: GqlRequest):
    """Run one read-only GQL query against the graph index and return Search's raw response."""
    if not LIVE:
        raise HTTPException(403, "Live queries are off. Start the API with LIVE_QUERIES=1 and SEARCH_ENDPOINT.")
    if not SEARCH_ENDPOINT:
        raise HTTPException(503, "LIVE_QUERIES=1 but SEARCH_ENDPOINT is not set.")
    query = req.gql.strip()
    if not query or len(query) > 4000:
        raise HTTPException(400, "Send a GQL query between 1 and 4000 characters.")
    write = WRITE_KEYWORDS.search(query)
    if write:
        raise HTTPException(400, f"Only read queries are allowed: '{write.group(1).upper()}' is a write keyword.")

    from lab.search import Search, SearchError  # imported lazily: only live mode needs Azure credentials

    body = {"gql": query, "provenance": {"kind": "ids"}, "includeStatistics": True, "includeDiagnostics": True}
    try:
        # Search.post signs the request with an Entra ID bearer token (DefaultAzureCredential).
        return Search(SEARCH_ENDPOINT, verbose=False).post(
            f"/indexes('{GRAPH_INDEX}')/docs/search.graph", body, api_version="2026-11-01-preview")
    except SearchError as exc:
        return JSONResponse(status_code=400 if exc.status == 400 else 502,
                            content={"detail": f"Azure AI Search returned HTTP {exc.status}.", "body": exc.body[:4000]})
    except Exception as exc:  # usually a credential problem
        raise HTTPException(502, f"{type(exc).__name__}: {exc}") from exc


class CompareRequest(BaseModel):
    question: str
    # None: the scope resolver decides which calls the question means. [] : the whole collection.
    # ["FY25Q2", ...]: these calls, as a person picking them in a filter would.
    calls: list[str] | None = None
    # Also run the lab experiments (scope resolver + call filters). Off: Microsoft's set-ups and baselines only.
    lab: bool = False


# Every compare call spends Azure OpenAI and Search capacity; cap how many run at once.
_compare_slots = threading.BoundedSemaphore(int(os.environ.get("LIVE_COMPARE_CONCURRENCY", "2")))
_live_config = None


def live_config():
    """Resource names: .lab/state.json when running beside the scripts, app settings when deployed."""
    global _live_config
    if _live_config is None:
        from lab.retrieval import Config

        ontology = ARTIFACTS / "ontology.json"
        summary = json.loads(ontology.read_text(encoding="utf-8"))["summary"] if ontology.is_file() else None
        state_file = ROOT / ".lab" / "state.json"
        if state_file.is_file():
            _live_config = Config.from_state(json.loads(state_file.read_text(encoding="utf-8")), summary)
        else:
            try:
                _live_config = Config.from_env(dict(os.environ), summary)
            except KeyError as exc:
                raise HTTPException(503, f"Live compare needs the app setting {exc.args[0]}.") from exc
    return _live_config


@app.post("/api/live/compare")
def live_compare(req: CompareRequest):
    """Run one question through every retrieval arm, exactly as scripts/08_evaluate.py does (minus the judge,
    since there is no expected answer). Returns the shape of one artifacts/eval/results.json question, plus
    the scope the lab experiments used (null when they were not asked for)."""
    if not LIVE:
        raise HTTPException(403, "Live queries are off. Start the API with LIVE_QUERIES=1.")
    question = req.question.strip()
    if not question or len(question) > 500:
        raise HTTPException(400, "Ask a question between 1 and 500 characters.")
    from lab.calls import load_catalog

    known = [c["id"] for c in load_catalog()]
    if req.calls is not None:
        unknown = sorted(set(req.calls) - set(known))
        if unknown:
            raise HTTPException(400, f"Not calls in this collection: {', '.join(unknown)}.")
    if not _compare_slots.acquire(blocking=False):
        raise HTTPException(429, "Other comparisons are running; try again in a minute.")
    try:
        from lab.retrieval import ARMS, LAB, run_arm, scope_for
        from lab.search import Search

        cfg = live_config()
        search = Search(cfg.search_endpoint, verbose=False)
        arms = [a for a in ARMS if (not a.needs_topics or cfg.topics) and (req.lab or a.group != LAB)]
        cache: dict = {}
        if req.calls is not None:
            picked = [c for c in known if c in set(req.calls)]
            cache["scope"] = {"calls": picked, "ms": 0, "source": "user",
                              "reason": "Chosen by you." if picked else "You chose the whole collection."}

        def lane(arm_ids: list[str]) -> dict:
            # Each scope-first arm runs after its twin, so it can reuse the twin's result when the scope
            # is the whole collection; graph_scoped also reuses kb_graph's Knowledge Base call.
            out = {}
            for arm_id in arm_ids:
                try:
                    out[arm_id] = run_arm(search, cfg, arm_id, question, cache)
                except Exception as exc:  # keep the other arms' results
                    out[arm_id] = {"error": f"{type(exc).__name__}: {exc}", "sources": [], "graphQueries": []}
            return out

        ids = {a.id for a in arms}
        lanes = [[a.id] + [b.id for b in arms if b.twin == a.id] for a in arms if not a.twin]
        lanes += [[a.id] for a in arms if a.twin and a.twin not in ids]
        results: dict = {}
        with ThreadPoolExecutor(len(lanes) + 1) as pool:
            # The resolver runs beside the unscoped arms, so it is usually done before a scoped arm needs it.
            resolving = pool.submit(scope_for, cfg, question, cache) if req.lab else None
            for part in pool.map(lane, lanes):
                results.update(part)
            scope = resolving.result() if resolving else None
        return {"question": question,
                "arms": [{"id": a.id, "label": a.label, "description": a.description, "group": a.group,
                          "basis": a.basis, "docs": a.docs, "twin": a.twin} for a in arms],
                "scope": {k: scope[k] for k in ("calls", "reason", "ms", "source")} if scope else None,
                "results": {a.id: results[a.id] for a in arms}}
    finally:
        _compare_slots.release()


# ---------------------------------------------------------------- the built web app

@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    """Serve app/web/dist; any unknown non-API path falls back to index.html (hash routing)."""
    if path == "api" or path.startswith("api/"):
        raise HTTPException(404, "Unknown API route.")
    index = DIST / "index.html"
    if not index.is_file():
        return PlainTextResponse("The explorer UI is not built. Run `npm --prefix app/web install` and "
                                 "`npm --prefix app/web run build`. The API is available under /api.", status_code=404)
    if path:
        target = (DIST / path).resolve()
        if target.is_file() and target.is_relative_to(DIST):
            return FileResponse(target)
        if "." in path.rsplit("/", 1)[-1]:  # a missing asset, not a client-side route
            raise HTTPException(404, "Not found.")
    return FileResponse(index, headers={"Cache-Control": "no-cache"})
