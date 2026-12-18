"""Retrieval arms for the comparison, plus one shared answerer and one judge.

Every arm only *retrieves*. The same answerer (same model, same prompt) then writes the answer
from whatever each arm returned, so differences in the answers come from retrieval alone.

Microsoft's comparison (the three set-ups in the Foundry IQ knowledge-graph blog, same names)
    kb_plain         RAG: a Knowledge Base over a searchIndex knowledge source (hybrid + semantic ranker).
    kb_graph         RAG + Entities: the Knowledge Base over the knowledge source with the entity graph.
    kb_graph_topics  RAG + Entities + Topics: kb_graph with topicGraph on the knowledge source.

Search baselines (one documented Search query, no Knowledge Base)
    hybrid           keywords + vectors + semantic ranker over the chunk index.
    hybrid_topics    hybrid with topicGraph on the vector query (preview; needs scripts/07).

Lab experiments (a resolver decides which calls the question is about, then retrieval is narrowed)
    hybrid_scoped    hybrid with a `filter` to those calls' transcripts.
    kb_plain_scoped  kb_plain with `filterAddOn` (the documented query-time filter) on the source.
    graph_scoped     kb_graph, then keep only graph rows the resolved calls' own triples state.

Why scope at all: questions about earnings calls are usually about some of them ("the January 2025
call", "the most recent call", "calls in 2024"), and the same analysts and executives appear on
almost every call, so unscoped retrieval mixes calls. A real assistant has to work out which calls
are meant without the user naming files. `resolve_scope` does that with one model call over the
call catalog (lab/calls.py), so phrasing like "last quarter" works, not just "FY24 Q4".

Why the graph arm needs a lab extension: azureBlob knowledge sources reject filterAddOn (HTTP 400,
"Property 'filterAddOn' is not allowed"), GQL cannot filter on source documents, and extraction
reads one 2,000-character chunk at a time, so a triple such as "Amy Hood answeredQuestionFrom Keith
Weiss" does not record which call it came from. Every triple keeps its source chunk, so graph rows
can be checked against the resolved calls after the query. Microsoft's Foundry IQ skills plugin does
the same for this corpus (its microsoft-earnings-calls dataset profile).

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

from .calls import call_filter, catalog_lines, load_catalog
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
    "a person with a firm or a group, both parts must be present. If complete_list is true, the expected "
    "items are the whole correct answer: also list in extra every answer item the answer gives that "
    "matches no expected item. An answer item is something of the same kind as the expected items, "
    "offered as an answer to the question: when the expected items are analysts, an extra is another "
    "person presented as an analyst who asked. Details attached to an answer item are not extras (a "
    "listed analyst's firm, title, topic or call), nor is context the answer mentions in passing (the "
    "company, the call, the period), nor anything the answer itself sets aside (executives noted as "
    "answering rather than asking). Count each extra once. If complete_list is false, "
    "return an empty extra list. If wrong_premise is true, also decide whether the answer explicitly "
    "rejects or corrects the false premise. Reply with JSON only: "
    '{"covered": [true|false, ...one per expected item, in order], "extra": ["..."], '
    '"premiseHandled": true|false|null, "notes": "<one sentence>"}'
)


RESOLVER_PROMPT = (
    "You decide which Microsoft earnings calls a question is about, so that search can be limited to "
    "their transcripts. The collection holds exactly the calls listed below; Microsoft's fiscal year "
    "starts on 1 July. Rules:\n"
    "- A call named by fiscal quarter (FY24 Q4, fourth quarter of fiscal 2024, Q4 FY24) is that call.\n"
    "- A call named by when it was held (the January 2025 call) is the call held in that month.\n"
    "- A quarter named by calendar months (the quarter ending December 2022) is the call covering it.\n"
    "- Latest, most recent, last quarter, this quarter and the last call all mean the newest call in the "
    "list (the most recently reported quarter), not a date relative to today. The previous quarter is "
    "the call before it.\n"
    "- A range (calls in 2024, the last four calls, since FY23) includes every call in it. A bare year "
    "means calls held in that calendar year unless the question says fiscal or FY.\n"
    "- If the question is about the whole collection, a trend across the whole history, or names no call "
    "or period, return an empty list (never list every call): the whole collection is searched.\n"
    "- Never infer a call from a topic, product, event or person; only from an explicit reference to "
    "a call, quarter or period.\n"
    'Reply with JSON only: {"calls": ["FY24Q4", ...], "reason": "<one short sentence>"}'
)


@dataclass
class Arm:
    id: str
    label: str
    description: str
    group: str  # MICROSOFT, BASELINES or LAB
    basis: str  # what the arm is built from: documented API, preview API, or something this lab adds
    docs: str = ""
    needs_topics: bool = False
    twin: str | None = None  # the unscoped arm a scoped arm narrows; its result is reused when scope is []


MICROSOFT, BASELINES, LAB = "Microsoft's comparison", "Search baselines", "Lab experiments"
LEARN = "https://learn.microsoft.com/azure/search/"
ARMS = [
    Arm("kb_plain", "RAG",
        "A Knowledge Base over a searchIndex knowledge source on the chunk index: the model plans "
        "sub-queries and runs hybrid + semantic-ranker searches. No graph. Microsoft's baseline.",
        MICROSOFT, "Documented: Knowledge Base retrieve", LEARN + "agentic-retrieval-how-to-retrieve"),
    Arm("kb_graph", "RAG + Entities",
        "The Knowledge Base over the azureBlob knowledge source that owns the entity graph. The model can "
        "call graph_search (natural language -> GQL over extracted entities and relationships) as well as "
        "passage search.",
        MICROSOFT, "Documented, preview: entity graph knowledge source. Adds the Foundry IQ plugin's "
        "retrievalInstructions and schema hint", LEARN + "agentic-knowledge-source-how-to-entity-graph"),
    Arm("kb_graph_topics", "RAG + Entities + Topics",
        "RAG + Entities with topicGraph 'balanced' on the knowledge source, so passage candidates are "
        "spread across topics instead of crowding into one. Microsoft's best set-up for thematic questions.",
        MICROSOFT, "Documented, preview: entity graph + topicGraph on the knowledge source",
        LEARN + "vector-search-how-to-topic-graph", needs_topics=True),
    Arm("hybrid", "Hybrid search",
        "One Search query: BM25 keywords + text-embedding-3-large vectors, fused and re-ranked by the "
        f"semantic ranker. Top {HYBRID_TOP} chunks. No Knowledge Base, no planning.",
        BASELINES, "Documented: hybrid query + semantic ranker", LEARN + "hybrid-search-how-to-query"),
    Arm("hybrid_topics", "Hybrid + topics",
        "The hybrid query with topicGraph 'balanced' on the vector query.",
        BASELINES, "Documented, preview: topicGraph on a vector query",
        LEARN + "vector-search-how-to-topic-graph", needs_topics=True),
    Arm("hybrid_scoped", "Hybrid + call filter",
        "The resolver picks the calls the question means; the hybrid query then runs with a filter on "
        "their transcripts. The 'would a metadata filter do?' control.",
        LAB, "Documented: filter on a hybrid query. Adds the lab's scope resolver",
        LEARN + "search-filters", twin="hybrid"),
    Arm("kb_plain_scoped", "RAG + call filter",
        "The resolver picks the calls; the Knowledge Base then retrieves with filterAddOn on the "
        "searchIndex knowledge source, so every sub-query is limited to those transcripts.",
        LAB, "Documented: filterAddOn at query time. Adds the lab's scope resolver",
        LEARN + "agentic-retrieval-how-to-retrieve#filter-search-index-knowledge-sources-at-query-time",
        twin="kb_plain"),
    Arm("graph_scoped", "RAG + Entities + call check",
        "RAG + Entities, then a graph row is kept only if the resolved calls' own extracted triples state "
        "every relationship in its GQL between the row's names. Graph knowledge sources reject "
        "filterAddOn, so this check runs after retrieval.",
        LAB, "Lab extension: post-filter on triple provenance, as the Foundry IQ plugin's "
        "dataset profile does. Adds the lab's scope resolver", twin="kb_graph"),
]
ARM_BY_ID = {arm.id: arm for arm in ARMS}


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
           calls: list[str] | None = None) -> Retrieval:
    vector = {"kind": "text", "text": question, "fields": "snippet_vector", "k": 50}
    if topics:
        vector["topicGraph"] = {"kind": "balanced"}
    body = {"search": question, "queryType": "semantic", "semanticConfiguration": cfg.semantic_config,
            "top": HYBRID_TOP, "select": "uid,blob_url,snippet", "vectorQueries": [vector]}
    if calls:
        body["filter"] = call_filter(calls)
    started = time.perf_counter()
    docs = search.post(f"/indexes('{cfg.chunk_index}')/docs/search", body, show_body=False)["value"]
    return Retrieval(sources=[_passage(d, "search") for d in docs], request=body,
                     retrieval_ms=(time.perf_counter() - started) * 1000,
                     scope=", ".join(calls) if calls else None)


def activity_tokens(activity: list[dict]) -> int:
    """Sum token counters in a Knowledge Base activity log, including nested graph_search counters."""
    total = 0
    for a in activity or []:
        total += sum(a.get(k) or 0 for k in ("inputTokens", "outputTokens", "reasoningTokens"))
        args = a.get("graphSearchArguments")
        if isinstance(args, dict):
            total += sum(args.get(k) or 0 for k in ("inputTokens", "outputTokens", "reasoningTokens"))
    return total


def knowledge_base(search: Search, cfg: Config, question: str, *, graph: bool,
                   topics: str | None = None, calls: list[str] | None = None) -> Retrieval:
    params = {"knowledgeSourceName": cfg.graph_knowledge_source if graph else cfg.plain_knowledge_source,
              "kind": "azureBlob" if graph else "searchIndex",
              "includeReferences": True, "includeReferenceSourceData": True}
    if calls:
        if graph:
            # The service answers HTTP 400: "Property 'filterAddOn' is not allowed" for kind azureBlob.
            raise ValueError("filterAddOn only applies to searchIndex knowledge sources; use graph_scoped")
        params["filterAddOn"] = call_filter(calls)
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
    out = Retrieval(request=body, retrieval_ms=(time.perf_counter() - started) * 1000,
                    scope=", ".join(calls) if calls else None)
    activity = resp.get("activity") or []
    by_id = {a.get("id"): a for a in activity}
    out.kb_tokens = activity_tokens(activity)
    for a in activity:
        args = a.get("graphSearchArguments")
        if args:
            error = (a.get("error") or {}).get("message")
            entry = {"question": args.get("naturalLanguageQuery"), "gql": args.get("gql"),
                     "outcome": args.get("outcome") or ("Error" if error else None),
                     "warning": a.get("warning") or error, "elapsedMs": a.get("elapsedMs")}
            for k in ("attempts", "inputTokens", "outputTokens"):
                if args.get(k) is not None:
                    entry[k] = args[k]
            out.graph_queries.append(entry)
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
    """Chunks in the chosen calls that state this relationship for this row, or None if there are none.

    Match as tightly as the row allows: if some triple anywhere joins two names in the row, require
    one from a chosen call that joins them too; otherwise one name is the best the row can offer.
    """
    both = [t for t in triples if t["s"] & names and t["o"] & names]
    pool = both or [t for t in triples if (t["s"] | t["o"]) & names]
    if not pool:
        return []
    keys = [t["key"] for t in pool if t["key"].split("#")[0] in wanted]
    return keys or None


def graph_scoped(search: Search, cfg: Config, question: str, calls: list[str],
                 base: Retrieval | None = None) -> Retrieval:
    """Scope kb_graph to the resolved calls, keeping a graph row only if those calls state it.

    GQL cannot filter on source documents, and per-row provenance cannot be relied on either: the
    service returns at most 50 evidence items per row, and a busy edge such as "Amy Hood worksFor
    Microsoft" (stated in almost every call) fills them before the edge the question is about. So each
    row is checked against the extracted triples instead. Every relationship type in the GQL must be
    stated in a resolved call by a triple that joins the row's names. "Any one relationship" is not enough:
    in executive -answeredQuestionFrom-> analyst -worksFor-> firm, worksFor is stated in nearly every
    call, so the row would survive even if the question was answered in another call.
    """
    base = base or knowledge_base(search, cfg, question, graph=True)
    out = copy.deepcopy(base)
    if not calls:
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
             cache: dict | None = None, calls: list[str] | None = None) -> Retrieval:
    """`calls` is the resolved scope for the scope-first arms. `cache` lets graph_scoped reuse the
    kb_graph result for the same question (one Knowledge Base call for both)."""
    cache = {} if cache is None else cache
    if arm_id == "hybrid":
        return hybrid(search, cfg, question)
    if arm_id == "hybrid_scoped":
        return hybrid(search, cfg, question, calls=calls)
    if arm_id == "hybrid_topics":
        return hybrid(search, cfg, question, topics=True)
    if arm_id == "kb_plain":
        return knowledge_base(search, cfg, question, graph=False)
    if arm_id == "kb_plain_scoped":
        return knowledge_base(search, cfg, question, graph=False, calls=calls)
    if arm_id == "kb_graph_topics":
        return knowledge_base(search, cfg, question, graph=True, topics="balanced")
    if arm_id in ("kb_graph", "graph_scoped"):
        with cache.setdefault("_kb_graph_lock", threading.Lock()):
            if "kb_graph" not in cache:
                cache["kb_graph"] = knowledge_base(search, cfg, question, graph=True)
        if arm_id == "kb_graph":
            return cache["kb_graph"]
        return graph_scoped(search, cfg, question, calls or [], cache["kb_graph"])
    raise ValueError(f"unknown arm {arm_id}")


# ---------------------------------------------------------------------------------------------
# Shared scope resolver, answerer and judge


_client: AzureOpenAI | None = None


def openai_client(cfg: Config) -> AzureOpenAI:
    global _client
    if _client is None:
        # max_retries: the SDK waits as long as a 429's Retry-After asks, so parallel questions
        # queue behind the deployment's tokens-per-minute limit instead of failing.
        _client = AzureOpenAI(azure_endpoint=cfg.openai_endpoint, api_version=OPENAI_API_VERSION,
                              azure_ad_token_provider=lambda: bearer(OPENAI_SCOPE), max_retries=8)
    return _client


def resolve_scope(cfg: Config, question: str, catalog: list[dict] | None = None) -> dict:
    """Which calls a question is about, from one model call over the call catalog.

    Returns {"calls": ["FY25Q2"], "reason": "...", "ms": 1234, "source": "resolver"}. An empty list
    means the whole collection. If the model fails or names calls that don't exist, the scope falls
    back towards the whole collection: a missed filter costs precision, a wrong one loses the answer.
    """
    catalog = catalog or load_catalog()
    known = [c["id"] for c in catalog]
    started = time.perf_counter()
    try:
        resp = openai_client(cfg).chat.completions.create(
            model=cfg.chat_deployment, response_format={"type": "json_object"},
            messages=[{"role": "system", "content": f"{RESOLVER_PROMPT}\n\nCalls in the collection, oldest first:\n"
                                                    f"{catalog_lines(catalog)}"},
                      {"role": "user", "content": question}])
        data = json.loads(resp.choices[0].message.content or "{}")
        picked = {str(c).upper().replace(" ", "").removesuffix(".TXT") for c in data.get("calls") or []}
        calls = [c for c in known if c in picked]
        reason = str(data.get("reason") or "").strip()
        if picked - set(known):
            reason += f" (ignored calls not in the collection: {', '.join(sorted(picked - set(known)))})"
        if len(calls) == len(known):  # every call is the whole collection: no filter needed
            calls = []
    except Exception as exc:  # the arms still run, unscoped
        calls, reason = [], f"The resolver failed ({type(exc).__name__}), so the whole collection is searched."
    return {"calls": calls, "reason": reason, "ms": round((time.perf_counter() - started) * 1000),
            "source": "resolver"}


def scope_for(cfg: Config, question: str, cache: dict) -> dict:
    """The scope for this question, resolved once and shared by every scope-first arm (and thread)."""
    with cache.setdefault("_scope_lock", threading.Lock()):
        if "scope" not in cache:
            cache["scope"] = resolve_scope(cfg, question)
    return cache["scope"]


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
    """Recall against the expected items; for complete_list questions also precision, so an answer
    that lists every analyst who ever asked a question does not score well on a one-call question."""
    expected = question["expected_answer"]
    closed = bool(question.get("complete_list"))
    payload = {"question": question["question"], "wrong_premise": bool(question.get("wrong_premise")),
               "complete_list": closed, "expected_items": expected, "answer": text}
    resp = openai_client(cfg).chat.completions.create(
        model=cfg.chat_deployment, response_format={"type": "json_object"},
        messages=[{"role": "system", "content": JUDGE_PROMPT},
                  {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}])
    verdict = json.loads(resp.choices[0].message.content)
    covered = [bool(x) for x in verdict.get("covered", [])][:len(expected)]
    covered += [False] * (len(expected) - len(covered))
    extra = [str(x) for x in verdict.get("extra") or []] if closed else []
    given = sum(covered) + len(extra)
    return {"covered": covered, "recall": round(sum(covered) / len(expected), 3),
            "extra": extra if closed else None,
            "precision": round(sum(covered) / given, 3) if closed and given else None,
            "premiseHandled": verdict.get("premiseHandled") if question.get("wrong_premise") else None,
            "judgeNotes": verdict.get("notes", "")}


def run_arm(search: Search, cfg: Config, arm_id: str, question: str, cache: dict | None = None) -> dict:
    """Retrieve with one arm, then answer with the shared answerer. Used by script 08 and the app.

    Scope-first arms resolve the scope first (once per question, through `cache`; put a
    {"calls": [...], "source": "user"} dict in cache["scope"] to choose it yourself). When the scope is
    the whole collection there is nothing to narrow, so the arm returns its twin's result, marked
    sameAs, plus the time the resolver took.
    """
    cache = {} if cache is None else cache
    arm = ARM_BY_ID[arm_id]
    scope = scope_for(cfg, question, cache) if arm.twin else None
    scope_ms = scope.get("ms", 0) if scope else 0
    try:
        if scope is not None and not scope["calls"]:
            twin = cache.get(f"result:{arm.twin}")
            if twin is None or twin.get("error"):
                twin = run_arm(search, cfg, arm.twin, question, cache)
            res = copy.deepcopy(twin)
            if not res.get("error"):
                res.update(sameAs=arm.twin, scope="whole collection (no filter)", scopeMs=scope_ms,
                           retrievalMs=res["retrievalMs"] + scope_ms, latencyMs=res["latencyMs"] + scope_ms)
            cache[f"result:{arm_id}"] = res
            return res
        got = retrieve(search, cfg, arm_id, question, cache, scope["calls"] if scope else None)
    except SearchError as exc:
        return {"error": f"HTTP {exc.status}: {exc.body[:400]}", "sources": [], "graphQueries": []}
    text, tokens, answer_ms = answer(cfg, question, got.sources)
    retrieval_ms = got.retrieval_ms + scope_ms
    res = {"answer": text, "sources": got.sources, "graphQueries": got.graph_queries, "scope": got.scope,
           "scopeMs": scope_ms if scope else None, "sameAs": None,
           "activity": got.activity, "request": got.request,
           "retrievalMs": round(retrieval_ms), "answerMs": round(answer_ms),
           "latencyMs": round(retrieval_ms + answer_ms), "groundingTokens": tokens,
           "kbTokens": got.kb_tokens, "error": None}
    cache[f"result:{arm_id}"] = res
    return res
