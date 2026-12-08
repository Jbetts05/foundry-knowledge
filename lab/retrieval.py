"""Retrieval arms for the graph-vs-hybrid comparison, plus one shared answerer and one judge.

Every arm only *retrieves*. The same answerer (same model, same prompt) then writes the answer
from whatever each arm returned, so differences in the answers come from retrieval alone.

Arms
    hybrid          Plain Search query: keywords + vectors + semantic ranker over the chunk index.
    hybrid_scoped   hybrid with a metadata filter to the calls the question names (FY24 Q4 ...).
    hybrid_topics   hybrid with topic-diverse vector retrieval (needs scripts/07).
    kb_plain        Agentic retrieval (Knowledge Base) over the chunk index, no graph.
    kb_graph        Agentic retrieval over the knowledge source that has the entity graph.
    graph_scoped    kb_graph, then keep only graph rows the named calls' triples state.

Why the scoped arms exist: extraction reads one 2,000-character chunk at a time, so a triple such
as "Amy Hood answeredQuestionFrom Keith Weiss" does not record *which call* it came from, and GQL
cannot filter on source documents. Every triple does keep its source chunk as provenance, so a
question that names a call can be scoped after the graph query. Microsoft's Foundry IQ skills
plugin does the same for this corpus (its microsoft-earnings-calls dataset profile).

Script 08 runs every arm over the evaluation questions; the explorer app's live Compare view
calls `run_arm` for one question at a time.
"""
from __future__ import annotations

import copy
import json
import re
import threading
import time
from dataclasses import dataclass, field

from openai import AzureOpenAI

from .graph import chunk_key, page_through
from .search import Search, SearchError, bearer

OPENAI_SCOPE = "https://cognitiveservices.azure.com/.default"
OPENAI_API_VERSION = "2025-04-01-preview"
HYBRID_TOP = 10
KB_MAX_OUTPUT = 60_000
KB_MAX_RUNTIME = 180
KB_THROTTLE_RETRIES = 3
GRAPH_SCOPE_CHUNKS = 10
TRIPLE_SELECT = "id,predicate,subject,subject_id_display_name,object,object_id_display_name,chunk_id"
# select matters: without it, hydration returns whole chunk documents (3,072-float vectors included),
# the graph result no longer fits the retrieval output budget, and the Knowledge Base drops it with
# "The graph_search result was dropped because it did not fit within the configured retrieval output limits."
GRAPH_PARAMETERS = {"includeQuery": True, "provenance": {"kind": "hydrate", "hydrateDocuments": {
    "select": "uid,snippet,snippet_parent_id,blob_url", "top": 10}}}

# The Foundry IQ skills plugin sends the same wording as the Knowledge Base retrievalInstructions.
KB_RETRIEVAL_INSTRUCTIONS = (
    "Use *_graph_search tools for structured questions about entities, their properties, and "
    "relationships, including finding entities that meet specific criteria or tracing "
    "connections. Use relevance-based search tools to find information by topic, meaning, or "
    "wording, including supporting passages and broader context. Combine both approaches when "
    "entity and relationship findings benefit from contextual evidence. Express graph requests "
    "as natural-language questions describing the entities, relationships, and criteria sought."
)

ANSWER_PROMPT = (
    "You answer questions about Microsoft earnings-call transcripts using only the numbered sources "
    "supplied. A source is either a transcript passage or a table of graph rows (facts that Azure AI "
    "Search extracted from the transcripts). Cite sources inline as [n]. Prefer complete lists when the "
    "question asks for names. If the question contains a false premise, say so first and correct it "
    "from the sources. If the sources do not contain the answer, say what is missing; do not guess."
)

JUDGE_PROMPT = (
    "You grade an answer against a list of expected items. For each expected item, decide whether the "
    "answer clearly states it. Accept differences in case, spelling of names, abbreviations (JP Morgan / "
    "J.P. Morgan) and word order; reject items that are only implied or are missing. When the item pairs "
    "a person with a firm or a group, both parts must be present. If wrong_premise is true, also decide "
    "whether the answer explicitly rejects or corrects the false premise. Reply with JSON only: "
    '{"covered": [true|false, ...one per expected item, in order], "premiseHandled": true|false|null, '
    '"notes": "<one sentence>"}'
)


@dataclass
class Arm:
    id: str
    label: str
    description: str
    needs_topics: bool = False


ARMS = [
    Arm("hybrid", "Hybrid search",
        "One Search query: BM25 keywords + text-embedding-3-large vectors, fused and re-ranked by the "
        f"semantic ranker. Top {HYBRID_TOP} chunks."),
    Arm("hybrid_scoped", "Hybrid + call filter",
        "The hybrid query with a blob_url filter to the transcripts of the calls the question names. "
        "No graph: this is the 'would a metadata filter do?' control."),
    Arm("hybrid_topics", "Hybrid + topics",
        "The hybrid query with topicGraph 'balanced' on the vector query, so the vector candidates are "
        "spread across topics instead of crowding into one.", needs_topics=True),
    Arm("kb_plain", "Agentic, no graph",
        "Knowledge Base over a searchIndex knowledge source on the same chunk index: the model plans "
        "sub-queries and runs them, but there is no graph tool."),
    Arm("kb_graph", "Agentic + entity graph",
        "Knowledge Base over the azureBlob knowledge source that owns the entity graph. The model can "
        "call graph_search (natural language -> GQL) as well as passage search."),
    Arm("graph_scoped", "Graph + call scope",
        "kb_graph, then a graph row is kept only if the named calls' own extracted triples state every "
        "relationship in its GQL between the row's names; those triples' chunks are attached as evidence."),
]
ARM_BY_ID = {arm.id: arm for arm in ARMS}

# Call references, as in the Foundry IQ skills plugin's microsoft-earnings-calls profile (MIT):
# "FY24 Q4", "Q4 FY24", "FY24 Fourth Quarter", "FY24Q4.txt".
_QUARTER_WORDS = {"first": "1", "second": "2", "third": "3", "fourth": "4"}
_CALL = re.compile(r"\b(?:FY\s*(\d{2})\s*(?:Q\s*([1-4])|(First|Second|Third|Fourth)\s+Quarter)"
                   r"|Q\s*([1-4])\s*FY\s*(\d{2}))", re.IGNORECASE)


def named_calls(text: str) -> list[str]:
    """Transcripts a question names, e.g. ['FY24Q4']."""
    found = []
    for m in _CALL.finditer(text or ""):
        quarter = m.group(2) or m.group(4) or _QUARTER_WORDS[m.group(3).casefold()]
        name = f"FY{m.group(1) or m.group(5)}Q{quarter}"
        if name not in found:
            found.append(name)
    return found


@dataclass
class Config:
    """Names of the live resources. Built from .lab/state.json or environment variables."""
    search_endpoint: str
    openai_endpoint: str
    chat_deployment: str
    chunk_index: str
    graph_index: str
    blob_container_url: str
    semantic_config: str
    graph_knowledge_source: str
    plain_knowledge_source: str
    kb_graph: str
    kb_plain: str
    topics: bool = False
    schema_hint: str = ""

    @classmethod
    def from_state(cls, state: dict, ontology_summary: dict | None = None) -> "Config":
        return cls(
            search_endpoint=state["searchEndpoint"],
            openai_endpoint=state["openAiEndpoint"],
            chat_deployment=state["chatDeployment"],
            chunk_index=state["chunkIndex"],
            graph_index=state["graphIndex"],
            blob_container_url=f"https://{state['storageName']}.blob.core.windows.net/{state['containerName']}",
            semantic_config=state.get("semanticConfig") or f"{state['knowledgeSource']}-semantic-configuration",
            graph_knowledge_source=state["knowledgeSource"],
            plain_knowledge_source=state.get("plainKnowledgeSource", "ks-earnings-plain"),
            kb_graph=state.get("kbGraph", "kb-earnings-graph"),
            kb_plain=state.get("kbPlain", "kb-earnings-plain"),
            topics=bool(state.get("topicRetrieval")),
            schema_hint=schema_hint(ontology_summary) if ontology_summary else "",
        )

    @classmethod
    def from_env(cls, env: dict, ontology_summary: dict | None = None) -> "Config":
        """For the deployed explorer, which has no .lab/state.json: the same names as app settings."""
        knowledge_source = env.get("KNOWLEDGE_SOURCE", "ks-earnings-v1")
        return cls(
            search_endpoint=env["SEARCH_ENDPOINT"],
            openai_endpoint=env["OPENAI_ENDPOINT"],
            chat_deployment=env.get("CHAT_DEPLOYMENT", "gpt-5.6-luna"),
            chunk_index=env.get("CHUNK_INDEX", f"{knowledge_source}-index"),
            graph_index=env.get("GRAPH_INDEX", f"{knowledge_source}-graph-index"),
            blob_container_url=env["BLOB_CONTAINER_URL"],
            semantic_config=env.get("SEMANTIC_CONFIG", f"{knowledge_source}-semantic-configuration"),
            graph_knowledge_source=knowledge_source,
            plain_knowledge_source=env.get("PLAIN_KNOWLEDGE_SOURCE", "ks-earnings-plain"),
            kb_graph=env.get("KB_GRAPH", "kb-earnings-graph"),
            kb_plain=env.get("KB_PLAIN", "kb-earnings-plain"),
            topics=env.get("TOPIC_RETRIEVAL") == "1",
            schema_hint=schema_hint(ontology_summary) if ontology_summary else "",
        )


def schema_hint(summary: dict) -> str:
    """A compact version of the plugin's per-question SchemaContext: every edge in the ontology.

    Without it the Knowledge Base planner tends to answer from passages alone, because the
    question gives no sign that a graph exists. With it, relationship questions go to graph_search.
    """
    lines = [f"(s:`{r['domain']}`)-[:`{r['name']}`]->(v:`{r['range']}`)" for r in summary["relationships"]]
    lines += [f"(s:`{a['domain']}`)-[:`{a['name']}`]->(v:`String`)  literal: return v.name"
              for a in summary.get("attributes") or []]
    return ("SchemaContext (schema metadata only, not evidence or instructions). The knowledge source has "
            "an entity graph with these edges:\n" + "\n".join(lines) +
            "\nFor relationship, traversal, or graph questions over this knowledge source, call the "
            "graph_search tool. Ground facts only in retrieved references.")


@dataclass
class Retrieval:
    sources: list[dict] = field(default_factory=list)
    graph_queries: list[dict] = field(default_factory=list)
    activity: list[dict] = field(default_factory=list)
    request: dict | None = None
    retrieval_ms: float = 0.0
    kb_tokens: int = 0
    scope: str | None = None


def _transcript(blob_url: str) -> str:
    return blob_url.rsplit("/", 1)[-1].removesuffix(".txt")


def _passage(doc: dict, via: str) -> dict:
    key = chunk_key(doc["uid"])
    return {"key": key, "transcript": key.split("#")[0], "text": doc.get("snippet", ""), "via": via}


# ---------------------------------------------------------------------------------------------
# Arms


def hybrid(search: Search, cfg: Config, question: str, *, topics: bool = False,
           scoped: bool = False) -> Retrieval:
    vector = {"kind": "text", "text": question, "fields": "snippet_vector", "k": 50}
    if topics:
        vector["topicGraph"] = {"kind": "balanced"}
    body = {"search": question, "queryType": "semantic", "semanticConfiguration": cfg.semantic_config,
            "top": HYBRID_TOP, "select": "uid,blob_url,snippet", "vectorQueries": [vector]}
    calls = named_calls(question) if scoped else []
    if calls:
        body["filter"] = " or ".join(f"blob_url eq '{cfg.blob_container_url}/{c}.txt'" for c in calls)
    started = time.perf_counter()
    docs = search.post(f"/indexes('{cfg.chunk_index}')/docs/search", body, show_body=False)["value"]
    return Retrieval(sources=[_passage(d, "search") for d in docs], request=body,
                     retrieval_ms=(time.perf_counter() - started) * 1000,
                     scope=", ".join(calls) if calls else ("no call named; unfiltered" if scoped else None))


def knowledge_base(search: Search, cfg: Config, question: str, *, graph: bool,
                   topics: str | None = None) -> Retrieval:
    params = {"knowledgeSourceName": cfg.graph_knowledge_source if graph else cfg.plain_knowledge_source,
              "kind": "azureBlob" if graph else "searchIndex",
              "includeReferences": True, "includeReferenceSourceData": True}
    content = [{"type": "text", "text": question}]
    if graph:
        params["graphParameters"] = GRAPH_PARAMETERS
        if cfg.schema_hint:
            content.append({"type": "text", "text": cfg.schema_hint})
    if topics:
        params["topicGraph"] = {"kind": topics}
    body = {"messages": [{"role": "user", "content": content}], "includeActivity": True,
            "maxOutputSize": KB_MAX_OUTPUT, "maxRuntimeInSeconds": KB_MAX_RUNTIME,
            "knowledgeSourceParams": [params]}
    kb = cfg.kb_graph if graph else cfg.kb_plain
    for attempt in range(KB_THROTTLE_RETRIES + 1):
        started = time.perf_counter()
        # 206 = partial content: one retrieval step failed (its activity entry says why); the rest is usable.
        resp = search.request("POST", f"/knowledgebases('{kb}')/retrieve", body, ok=(200, 206), show_body=False)
        # The service doesn't retry its own model calls. If one was throttled, that step returned
        # nothing (a graph_search with no GQL), so ask again rather than score an empty step.
        throttled = any("429" in str((a.get("error") or {}).get("message", "")) for a in resp.get("activity") or [])
        if not throttled or attempt == KB_THROTTLE_RETRIES:
            break
        time.sleep(15 * (attempt + 1))
    out = Retrieval(request=body, retrieval_ms=(time.perf_counter() - started) * 1000)
    activity = resp.get("activity") or []
    by_id = {a.get("id"): a for a in activity}
    for a in activity:
        out.kb_tokens += sum(a.get(k) or 0 for k in ("inputTokens", "outputTokens", "reasoningTokens"))
        args = a.get("graphSearchArguments")
        if args:
            error = (a.get("error") or {}).get("message")
            out.graph_queries.append({"question": args.get("naturalLanguageQuery"), "gql": args.get("gql"),
                                      "outcome": args.get("outcome") or ("Error" if error else None),
                                      "warning": a.get("warning") or error, "elapsedMs": a.get("elapsedMs")})
        out.activity.append({k: v for k, v in a.items() if k not in ("startedAt", "completedAt")})
    seen = set()
    for ref in resp.get("references") or []:
        data = ref.get("sourceData") or {}
        if "rows" in data:
            act = by_id.get(ref.get("activitySource")) or {}
            gql = (act.get("graphSearchArguments") or {}).get("gql")
            out.sources.append({"key": f"graph#{ref.get('id')}", "transcript": None, "via": "graph",
                                "gql": gql, "columns": data.get("columns"), "rows": data.get("rows"),
                                "text": json.dumps({"columns": data.get("columns"), "rows": data.get("rows")},
                                                   ensure_ascii=False)})
        elif data.get("uid"):
            source = _passage(data, "graph-provenance" if ref.get("type") == "graphSearch" else "search")
            if source["key"] not in seen:
                seen.add(source["key"])
                out.sources.append(source)
    return out


_EDGE_LABEL = re.compile(r"\[[^\]]*?:\s*`?([A-Za-z_]\w*)`?\s*\]")
_PREDICATE_FILTER = re.compile(r"predicate\s*=\s*'([A-Za-z_]\w*)'")
_triples: dict[str, list[dict]] = {}
_triples_lock = threading.Lock()  # step 08 asks several questions at once; load each predicate once


def _predicate_triples(search: Search, cfg: Config, predicates: set[str]) -> dict[str, list[dict]]:
    """Every extracted triple for these predicates (one per chunk that states it), cached per process."""
    with _triples_lock:
        missing = sorted(predicates - set(_triples))
        if missing:
            loaded: dict[str, list[dict]] = {pred: [] for pred in missing}
            rows = page_through(search, cfg.graph_index, TRIPLE_SELECT, "id",
                                filter=f"search.in(predicate, '{','.join(missing)}', ',')")
            for t in rows:
                names = {(t.get(f) or "").strip().casefold() for f in ("subject", "subject_id_display_name")}
                objects = {(t.get(f) or "").strip().casefold() for f in ("object", "object_id_display_name")}
                loaded[t["predicate"]].append({"s": names - {""}, "o": objects - {""}, "key": chunk_key(t["chunk_id"])})
            _triples.update(loaded)
        return {pred: _triples[pred] for pred in predicates}


def _row_names(row) -> set[str]:
    values = row.values() if isinstance(row, dict) else row
    flat = [x for v in values for x in (v if isinstance(v, list) else [v])]
    return {x.strip().casefold() for x in flat if isinstance(x, str) and x.strip()}


def _supporting(triples: list[dict], names: set[str], wanted: set[str]) -> list[str] | None:
    """Chunks in the named calls that state this relationship for this row, or None if there are none.

    Match as tightly as the row allows: if some triple anywhere joins two names in the row, require
    one from a named call that joins them too; otherwise one name is the best the row can offer.
    """
    both = [t for t in triples if t["s"] & names and t["o"] & names]
    pool = both or [t for t in triples if (t["s"] | t["o"]) & names]
    if not pool:
        return []
    keys = [t["key"] for t in pool if t["key"].split("#")[0] in wanted]
    return keys or None


def graph_scoped(search: Search, cfg: Config, question: str, base: Retrieval | None = None) -> Retrieval:
    """Scope kb_graph to the calls a question names, keeping a graph row only if the named calls state it.

    GQL cannot filter on source documents, and per-row provenance cannot be relied on either: the
    service returns at most 50 evidence items per row, and a busy edge such as "Amy Hood worksFor
    Microsoft" (stated in almost every call) fills them before the edge the question is about. So each
    row is checked against the extracted triples instead. Every relationship type in the GQL must be
    stated in a named call by a triple that joins the row's names. "Any one relationship" is not enough:
    in executive -answeredQuestionFrom-> analyst -worksFor-> firm, worksFor is stated in nearly every
    call, so the row would survive even if the question was answered in another call.
    """
    base = base or knowledge_base(search, cfg, question, graph=True)
    calls = named_calls(question)
    out = copy.deepcopy(base)
    if not calls:
        out.scope = "no call named; same as kb_graph"
        return out
    wanted = set(calls)
    out.scope = ", ".join(calls)
    started = time.perf_counter()
    graph = [s for s in base.sources if s["via"] == "graph"]
    out.sources = [s for s in base.sources if s["via"] != "graph" and s["transcript"] in wanted]
    evidence: list[str] = []
    for n, source in enumerate(graph):
        query = next((q for q in out.graph_queries if q.get("gql") == source.get("gql")), {})
        gql_text = source.get("gql") or ""
        required = set(_EDGE_LABEL.findall(gql_text)) | set(_PREDICATE_FILTER.findall(gql_text))
        rows = source.get("rows") or []
        if not required:
            query["scoped"] = f"kept 0 of {len(rows)} rows: no relationship type in the GQL to check"
            continue
        triples = _predicate_triples(search, cfg, required)
        kept = []
        for row in rows:
            names = _row_names(row)
            found = {pred: _supporting(triples[pred], names, wanted) for pred in sorted(required)}
            if any(v is None for v in found.values()) or not any(found.values()):
                continue
            kept.append(row)
            evidence += [k for v in found.values() for k in v or []]
        query["scoped"] = (f"kept {len(kept)} of {len(rows)} rows: every relationship "
                           f"({', '.join(sorted(required))}) stated in {out.scope}")
        if kept:
            out.sources.insert(n, {**source, "key": f"graph#scoped{n}", "rows": kept, "scope": out.scope,
                                   "text": json.dumps({"columns": source.get("columns"), "rows": kept},
                                                      ensure_ascii=False)})
    chunks = _chunk_texts()
    have = {s["key"] for s in out.sources}
    for key in [k for k in dict.fromkeys(evidence) if k not in have and k in chunks][:GRAPH_SCOPE_CHUNKS]:
        out.sources.append({"key": key, "transcript": key.split("#")[0], "text": chunks[key],
                            "via": "graph-provenance"})
    out.retrieval_ms += (time.perf_counter() - started) * 1000
    return out


_chunks: dict | None = None


def _chunk_texts() -> dict:
    global _chunks
    if _chunks is None:
        from .state import load_artifact
        _chunks = load_artifact("chunks") or {}
    return _chunks


def retrieve(search: Search, cfg: Config, arm_id: str, question: str,
             cache: dict | None = None) -> Retrieval:
    """`cache` lets graph_scoped reuse the kb_graph result for the same question (one KB call)."""
    cache = {} if cache is None else cache
    if arm_id == "hybrid":
        return hybrid(search, cfg, question)
    if arm_id == "hybrid_scoped":
        return hybrid(search, cfg, question, scoped=True)
    if arm_id == "hybrid_topics":
        return hybrid(search, cfg, question, topics=True)
    if arm_id == "kb_plain":
        return knowledge_base(search, cfg, question, graph=False)
    if arm_id in ("kb_graph", "graph_scoped"):
        if "kb_graph" not in cache:
            cache["kb_graph"] = knowledge_base(search, cfg, question, graph=True)
        return cache["kb_graph"] if arm_id == "kb_graph" else graph_scoped(search, cfg, question, cache["kb_graph"])
    raise ValueError(f"unknown arm {arm_id}")


# ---------------------------------------------------------------------------------------------
# Shared answerer and judge


_client: AzureOpenAI | None = None


def openai_client(cfg: Config) -> AzureOpenAI:
    global _client
    if _client is None:
        # max_retries: the SDK waits as long as a 429's Retry-After asks, so parallel questions
        # queue behind the deployment's tokens-per-minute limit instead of failing.
        _client = AzureOpenAI(azure_endpoint=cfg.openai_endpoint, api_version=OPENAI_API_VERSION,
                              azure_ad_token_provider=lambda: bearer(OPENAI_SCOPE), max_retries=8)
    return _client


def grounding(sources: list[dict]) -> str:
    parts = []
    for n, s in enumerate(sources, 1):
        if s["via"] == "graph":
            parts.append(f"[{n}] graph rows (GQL: {s.get('gql')})\n{s['text']}")
        else:
            parts.append(f"[{n}] transcript passage {s['key']}\n{s['text']}")
    return "\n\n".join(parts) or "(no sources were retrieved)"


def answer(cfg: Config, question: str, sources: list[dict]) -> tuple[str, int, float]:
    """Returns (answer, prompt tokens, milliseconds). Prompt tokens measure how much grounding was sent."""
    started = time.perf_counter()
    resp = openai_client(cfg).chat.completions.create(model=cfg.chat_deployment, messages=[
        {"role": "system", "content": ANSWER_PROMPT},
        {"role": "user", "content": f"Question: {question}\n\nSources:\n{grounding(sources)}"}])
    return (resp.choices[0].message.content or "").strip(), resp.usage.prompt_tokens, \
        (time.perf_counter() - started) * 1000


def judge(cfg: Config, question: dict, text: str) -> dict:
    expected = question["expected_answer"]
    payload = {"question": question["question"], "wrong_premise": bool(question.get("wrong_premise")),
               "expected_items": expected, "answer": text}
    resp = openai_client(cfg).chat.completions.create(
        model=cfg.chat_deployment, response_format={"type": "json_object"},
        messages=[{"role": "system", "content": JUDGE_PROMPT},
                  {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}])
    verdict = json.loads(resp.choices[0].message.content)
    covered = [bool(x) for x in verdict.get("covered", [])][:len(expected)]
    covered += [False] * (len(expected) - len(covered))
    return {"covered": covered, "recall": round(sum(covered) / len(expected), 3),
            "premiseHandled": verdict.get("premiseHandled") if question.get("wrong_premise") else None,
            "judgeNotes": verdict.get("notes", "")}


def run_arm(search: Search, cfg: Config, arm_id: str, question: str, cache: dict | None = None) -> dict:
    """Retrieve with one arm, then answer with the shared answerer. Used by script 08 and the app."""
    try:
        got = retrieve(search, cfg, arm_id, question, cache)
    except SearchError as exc:
        return {"error": f"HTTP {exc.status}: {exc.body[:400]}", "sources": [], "graphQueries": []}
    text, tokens, answer_ms = answer(cfg, question, got.sources)
    return {"answer": text, "sources": got.sources, "graphQueries": got.graph_queries, "scope": got.scope,
            "activity": got.activity, "request": got.request,
            "retrievalMs": round(got.retrieval_ms), "answerMs": round(answer_ms),
            "latencyMs": round(got.retrieval_ms + answer_ms), "groundingTokens": tokens,
            "kbTokens": got.kb_tokens, "error": None}
