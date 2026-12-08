"""Step 07: build the topic graph over the chunk index, publish it, and export the topic tree.

    python scripts/07_topics.py              # inspect, plan, ask, build, verify, publish, export
    python scripts/07_topics.py --yes        # approve the plan cards without prompting
    python scripts/07_topics.py --export     # only re-export topics from the published build

What happens:
  1. Fetch Microsoft's Foundry IQ skills plugin (pinned) and let it set up its own runtime in .cache/.
  2. `inspect` reads the chunk index Search made in step 05 and checks its vectors are usable.
  3. `plan` prices the build and prints an approval card. Nothing is written until you approve it.
  4. `apply` runs the native topic builder: it clusters every chunk vector into a hierarchy of topics,
     names each topic with your chat deployment, and uploads the result into a new topic index.
  5. `verify` reads every document back; `publish` points local readers at this generation.
  6. `plan-retrieval` / `configure-retrieval` bind the topic index to the chunk index's vector field,
     so a query can ask Search for topic-diverse results. The stored default stays off.
  7. The topic tree and each topic's member chunks are exported to artifacts/topics/ for the explorer.

The topic graph is computed from the same chunk vectors as hybrid search. It does not read the entity
graph; topics and entities are two independent lenses on the same chunks.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lab import foundry_iq, state  # noqa: E402
from lab.foundry_iq import CliError  # noqa: E402
from lab.graph import chunk_key  # noqa: E402
from lab.runlog import note, run, step  # noqa: E402

STATE_DIR = foundry_iq.CACHE / "topicgraph-state"
MEMBERS_PER_TOPIC = 1000
SITEMAP_MAX_NODES = 2000  # the consumer CLI's ceiling
EXPORT_WORKERS = 4  # each call shells out to `az` for a token; many at once can time out


def tenant_id() -> str:
    return subprocess.run(["az.cmd" if sys.platform == "win32" else "az", "account", "show", "--query", "tenantId",
                           "-o", "tsv"], capture_output=True, text=True, check=True).stdout.strip()


def approve(card: str, yes: bool) -> None:
    print("\n" + "\n".join(f"   | {line}" for line in card.strip().splitlines()) + "\n")
    if yes:
        print("   Approved with --yes")
        return
    answer = input("   Approve this plan? [y/N] ").strip().lower()
    if answer not in ("y", "yes"):
        raise SystemExit("Stopped at the approval card; nothing was written.")
    print("   Approved")


def card_text(result: dict) -> str:
    card = result.get("approval_card") or {}
    return card.get("text") if isinstance(card, dict) else str(card)


def build(cfg: dict, build_flags: list[str], short: str, args) -> str:
    step("Is this machine ready?")
    doctor = foundry_iq.cli("topicgraph", "topic-graph-build", *build_flags, "doctor", show=f"{short} doctor")
    for check in doctor.get("checks", []):
        print(f"   {check.get('status', '?'):<5} {check.get('name', ''):<20} {str(check.get('detail', ''))[:90]}")

    step(f"Inspect the source index {cfg['chunkIndex']}")
    inspect = foundry_iq.cli("topicgraph", "topic-graph-build", *build_flags, "inspect", show=f"{short} inspect")
    vector, room = inspect["vector"], inspect["headroom"]
    print(f"   {inspect['document_count']:,} chunks, vector field {vector['name']} ({vector['dimension']} dims, "
          f"{vector['metric']} {vector['algorithm']}, stored={vector['stored']})")
    print(f"   preflight: {inspect['native_source_preflight']['status']}; index slots free "
          f"{room['free_index_slots']}/{room['index_quota']}")
    for warning in inspect.get("warnings", []):
        note(f"Warning from the builder: {warning}")
    note("The builder clusters the chunk vectors Search already stored. Nothing is re-embedded, and the "
         "source index is read in place.")

    step("Plan the build")
    model = ["--model-endpoint", cfg["openAiEndpoint"], "--model-deployment", args.chat_deployment,
             "--model-name", args.chat_model]
    plan = foundry_iq.cli("topicgraph", "topic-graph-build", *build_flags, "plan", *model,
                          show=f"{short} plan --model-deployment {args.chat_deployment}")
    state.save_artifact("topics/plan", {k: v for k, v in plan.items() if k not in ("apply_command",)})
    print(f"   plan {plan['plan_id']}")
    note(f"Topic names come from {args.chat_deployment} on {cfg['foundryName']}. The card shows the most model "
         "calls the build may make.")
    approve(card_text(plan), args.yes)

    step("Build the topic graph (native builder, a few minutes)")
    applied = foundry_iq.cli("topicgraph", "topic-graph-build", "--state-dir", str(STATE_DIR), "--json", "apply",
                             "--plan-id", plan["plan_id"], "--confirm-writes",
                             show=f"topic-graph-build apply --plan-id {plan['plan_id']} --confirm-writes")
    print(f"   {applied.get('summary') or applied.get('status') or 'applied'}")

    step("Verify every document in the new topic index")
    verified = foundry_iq.cli("topicgraph", "topic-graph-build", "--state-dir", str(STATE_DIR), "--json", "verify",
                              show="topic-graph-build verify")
    generation = verified.get("generation_id") or (verified.get("generation") or {}).get("id")
    state.save_artifact("topics/verify", verified)
    counts = verified.get("counts") or {}
    print(f"   generation {generation}: {counts.get('topics', '?')} topics in {counts.get('documents', '?')} "
          "topic-index documents, all read back")

    step("Publish the generation for local readers")
    approve(card_text(verified), args.yes)
    published = foundry_iq.cli("topicgraph", "topic-graph-build", "--state-dir", str(STATE_DIR), "--json", "publish",
                               "--generation-id", generation, "--approve-publish",
                               show=f"topic-graph-build publish --generation-id {generation} --approve-publish")
    note("Publishing is local: it records which generation the topic readers (CLI, MCP, explorer) should use.")
    state.update(topicGeneration=generation, topicDescriptor=published.get("descriptor"))
    return generation


def retrieval(cfg: dict, generation: str, args) -> None:
    step("Bind topics to the chunk index for retrieval")
    common = ["--state-dir", str(STATE_DIR), "--json"]
    plan = foundry_iq.cli("topicgraph", "topic-graph-build", *common, "plan-retrieval", "--generation-id", generation,
                          "--topic-diversity", "off",
                          show=f"topic-graph-build plan-retrieval --generation-id {generation} --topic-diversity off")
    note("This adds a topicGraphProfile to the chunk index's vector field. With the default 'off', ordinary "
         "queries are unchanged; a query opts in with topicGraph: {kind: balanced}.")
    approve(card_text(plan), args.yes)
    foundry_iq.cli("topicgraph", "topic-graph-build", *common, "configure-retrieval", "--plan-id", plan["plan_id"],
                   "--confirm-writes", show=f"topic-graph-build configure-retrieval --plan-id {plan['plan_id']}")
    check = foundry_iq.cli("topicgraph", "topic-graph-build", *common, "verify-retrieval", "--plan-id", plan["plan_id"],
                           show=f"topic-graph-build verify-retrieval --plan-id {plan['plan_id']}")
    state.save_artifact("topics/retrieval", check)
    print(f"   {check.get('summary') or check.get('state')}")
    state.update(topicRetrieval=True)
    note("The hybrid_topics arm (scripts/08, explorer compare) now sends topicGraph: {kind: balanced}.")


def consume(*args: str, show: str) -> dict:
    """topic-graph-consume wraps every answer as {"result": ..., "schema_version": ...}."""
    out = foundry_iq.cli("topicgraph", "topic-graph-consume", "--json", *args, show=show)
    return out.get("result", out)


def leaf_members(topic: str) -> list[dict]:
    """Page through one leaf topic's member chunks (each call is a separate CLI run, about 15 s)."""
    rows, cursor = [], None
    while True:
        extra = ["--cursor", cursor] if cursor else []
        for attempt in range(3):
            try:
                page = consume("list-members", topic, "--page-size", "1000", *extra,
                               show=f"topic-graph-consume list-members {topic}")
                break
            except CliError as e:
                if attempt == 2 or "Failed to invoke the Azure CLI" not in str(e):
                    raise
                print(f"   ... {topic}: the az CLI token call timed out, retrying")
        rows += page.get("items") or []
        cursor = page.get("next_cursor")
        if not cursor or len(rows) >= MEMBERS_PER_TOPIC:
            break
    return [{"chunk": chunk_key(m["chunk_id"]), "rank": m.get("rank"), "score": m.get("score")} for m in rows]


def export(cfg: dict) -> None:
    step("Export the topic tree and members")
    status = consume("status", show="topic-graph-consume status")
    sitemap = consume("sitemap", "--max-nodes", str(SITEMAP_MAX_NODES),
                      show=f"topic-graph-consume sitemap --max-nodes {SITEMAP_MAX_NODES}")
    nodes = sitemap.get("nodes", [])
    print(f"   {len(nodes)} topics; per level {status.get('topics_per_level')}; "
          f"{status.get('indexed_chunks', '?')} chunks; browse level {status.get('browse_level')}")
    if sitemap.get("truncated"):
        note("The sitemap was truncated at the consumer's ceiling.")

    parent = {child: n["topic_id"] for n in nodes for child in n.get("children") or []}
    tree = {"generation": status.get("generation_id"), "levels": len(status.get("topics_per_level") or {}) or None,
            "topics": [{"id": n["topic_id"], "label": n.get("title") or n["topic_id"], "summary": n.get("description"),
                        "level": n.get("level", 0), "parent": parent.get(n["topic_id"]),
                        "memberCount": n.get("member_count") or 0, "coverage": n.get("coverage"), "keywords": []}
                       for n in nodes]}

    leaves = [n["topic_id"] for n in nodes if not n.get("children")]
    note(f"Listing the members of {len(leaves)} leaf topics, {EXPORT_WORKERS} CLI calls at a time.")
    with ThreadPoolExecutor(EXPORT_WORKERS) as pool:
        members = dict(zip(leaves, pool.map(leaf_members, leaves)))
    print(f"   members exported for {len(members)} leaf topics "
          f"({sum(len(v) for v in members.values()):,} chunk assignments)")

    top = sorted((t for t in tree["topics"] if t["parent"] is None), key=lambda t: -t["memberCount"])
    print("\n   Top-level topics, largest first")
    for t in top:
        print(f"     {t['memberCount']:>5}  {t['label']}")
    note("Topics are computed bottom-up from vector similarity, then named by the chat model from member "
         "chunks. They are not tied to the ontology: a topic can span many entities and vice versa.")

    for name, payload in (("topics/status", status), ("topics/sitemap", sitemap), ("topics/tree", tree),
                          ("topics/members", members)):
        print(f"   {state.save_artifact(name, payload).relative_to(state.ROOT)}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--yes", action="store_true", help="approve the plan cards without prompting")
    p.add_argument("--export", action="store_true", help="only re-export the published topics")
    p.add_argument("--chat-deployment", default=None, help="chat deployment that names topics")
    p.add_argument("--chat-model", default=None, help="model name behind --chat-deployment")
    args = p.parse_args()

    cfg = state.load()
    args.chat_deployment = args.chat_deployment or cfg["chatDeployment"]
    args.chat_model = args.chat_model or args.chat_deployment
    build_flags = ["--state-dir", str(STATE_DIR), "--tenant-id", tenant_id(), "--subscription-id", cfg["subscriptionId"],
                   "--resource-group", cfg["resourceGroup"], "--search-service", cfg["searchName"],
                   "--source-index", cfg["chunkIndex"], "--dataset", "earnings", "--key-field", "uid",
                   "--text-field", "snippet", "--source-field", "blob_url", "--vector-field", "snippet_vector",
                   "--embedding-model-id", cfg.get("embeddingModel", "text-embedding-3-large"), "--json"]
    short = "topic-graph-build <service and source flags>"

    with run("07_topics_export" if args.export else "07_topics", "Topic graph over the chunk index"):
        step("Fetch the Foundry IQ skills plugin and set up its topic runtime")
        root = foundry_iq.plugin_root()
        ready = foundry_iq.setup("topicgraph")
        print(f"   plugin {root.relative_to(state.ROOT) if root.is_relative_to(state.ROOT) else root.name}; "
              f"runtime {ready['status']}")
        print(f"   global flags: --source-index {cfg['chunkIndex']} --key-field uid --text-field snippet "
              "--source-field blob_url --vector-field snippet_vector")
        note("Global flags go before the verb and are repeated on every build command. Tenant and subscription "
             "come from your az login.")
        try:
            if not args.export:
                generation = build(cfg, build_flags, short, args)
                retrieval(cfg, generation, args)
            export(cfg)
        except CliError as exc:
            print(f"   CLI error: {exc}")
            step_hint = exc.result.get("next_step")
            if step_hint:
                note(f"next step: {step_hint}")
            raise


if __name__ == "__main__":
    main()
