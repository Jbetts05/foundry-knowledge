# What we found

Is graph retrieval worth it on this corpus, and what would it take to use it for real? This page reads
the committed run of step 08 (`artifacts/eval/results.json`, log in `runs/08_evaluate.log`): 14
questions through 7 retrieval arms over 49 Microsoft earnings-call transcripts. The explorer's
**Compare** view shows the same data, answer by answer.

**Short version.**

- **Real questions don't name documents.** People ask about "the January 2025 call" or "the most
  recent call", not `FY25Q2.txt`. Out of the box, no arm turns that into the right transcripts: on
  those questions every unscoped arm scored between 0 and 0.06.
- **Scope first is the biggest lever.** One small model call reads the question and a 49-row call
  catalog and picks the calls (14 of 14 right, about 1.3 s typically). A documented filter then does
  the rest. Agentic retrieval went from 0.28 to 0.77 recall, hybrid from 0.19 to 0.61.
- **The graph's real win is aggregation.** "Which Goldman Sachs analysts, across every call?" is one
  GQL query: full marks with about 4,600 tokens of evidence, where agentic retrieval over passages
  needed 31,000 to 39,000. Scoped to a described period, the graph was the best arm (0.98).
- **The graph needs scope and a matching ontology.** Unscoped, merged entities pad answers with
  people from other calls (14 wrong names). It can't count what the ontology doesn't model, and an
  empty graph result never corrected a false premise.

Read every number here as one run of 14 questions, judged by an LLM. It shows *where* each approach
breaks; it is not a benchmark.

## How the evaluation works

### Questions

Q1–Q5 come from Microsoft's
[Foundry IQ skills plugin](https://github.com/microsoft/GitHub-Copilot-for-Azure/tree/main/plugins/foundry-iq-skills)
(`eval/seed_questions.json`, kept verbatim). L1–L9 were written for this lab
(`eval/lab_questions.json`). Each question has a **category**: how it picks its calls, which is what
decides whether scoping can help.

| Category | Questions | What the question does |
| --- | --- | --- |
| Named calls | Q1–Q4, L1 | Names a fiscal quarter: "the FY24 fourth quarter call" |
| Described period | L6–L8 | Describes calls in words: "the January 2025 call", "the most recent call", "calls held in calendar 2024" |
| Whole collection | L2–L4, L9 | Needs every call: "which Goldman Sachs analysts, across all calls?" |
| Wrong premise | Q5, L5 | Contains a false claim the answer should correct |

Each question also lists its expected items, the calls a correct resolver should pick
(`expected_scope`), and whether the expected items are the *whole* answer (`complete_list`), so
padding can be caught.

### Arms

Seven ways to retrieve, in two groups. Every arm only retrieves; the same prompt and model
(gpt-5.6-luna) write every answer, so differences come from what each arm found. The
[walkthrough](walkthrough.md#08--evaluate-is-the-graph-worth-it) has the details.

| Group | Arm | What it does | Basis |
| --- | --- | --- | --- |
| Out of the box | `hybrid` | One hybrid query (BM25 + vectors + semantic ranker), top 10 chunks | [Documented](https://learn.microsoft.com/azure/search/hybrid-search-how-to-query) |
| | `hybrid_topics` | The same with `topicGraph: balanced` on the vector query | [Documented, preview](https://learn.microsoft.com/azure/search/vector-search-how-to-topic-graph) |
| | `kb_plain` | A knowledge base over a searchIndex knowledge source on the same chunks; no graph | [Documented](https://learn.microsoft.com/azure/search/agentic-retrieval-how-to-retrieve) |
| | `kb_graph` | A knowledge base over the entity-graph knowledge source: `graph_search` (question → GQL) plus passages | [Documented, preview](https://learn.microsoft.com/azure/search/agentic-knowledge-source-how-to-entity-graph) |
| Scope first | `hybrid_scoped` | Resolver, then `hybrid` with a `filter` to the chosen transcripts | [Documented filter](https://learn.microsoft.com/azure/search/search-filters) + lab resolver |
| | `kb_plain_scoped` | Resolver, then `kb_plain` with `filterAddOn` on the knowledge source | [Documented filter](https://learn.microsoft.com/azure/search/agentic-retrieval-how-to-retrieve#filter-search-index-knowledge-sources-at-query-time) + lab resolver |
| | `graph_scoped` | Resolver, then `kb_graph`, keeping only graph rows the chosen calls' own triples state | Lab extension |

**The scope resolver** is one model call. It reads the question and the call catalog
(`artifacts/calls.json`: one row per transcript with its fiscal quarter, the months it covers and the
date the call was held) and returns the calls the question means, or none for the whole collection.
When it says "whole collection", a scope-first arm reuses its twin's result (shown as "same as" in
Compare).

**Why the graph arm needs a lab extension.** Graph knowledge sources reject `filterAddOn` (HTTP 400,
"Property 'filterAddOn' is not allowed"), and GQL can't filter on the source document, because
entities are merged across all 49 calls. So `graph_scoped` checks each returned row after retrieval:
every relationship type in the GQL must be stated, between that row's names, in a chunk of a chosen
call.

### Metrics

| Metric | Meaning |
| --- | --- |
| Recall | Share of the expected items the LLM judge found in the answer |
| Precision | On complete-list questions: of the items the answer listed, the share that were expected |
| Answered / wrong | Complete-list questions where the answer named anything, and the unexpected items it named in total. An answer that says "the sources don't say" has no precision, so read precision together with these |
| Premise | On the two false-premise questions: did the answer correct the premise? |
| Evidence hit | Questions with expected calls: share of those transcripts that at least one retrieved passage came from |
| On-call | The same questions: share of retrieved passages that came from the expected calls |
| Latency | Scope resolution (scope-first arms) + retrieval + answer, seconds |
| Grounding tokens | Tokens of retrieved text handed to the answer model |
| KB tokens | Tokens the knowledge base reports in its activity log (see [latency and tokens](#9-latency-and-tokens)) |

### Ground truth for L1–L9

Transcripts label every speaker (`BRENT THILL, UBS:`) and the operator introduces each analyst with
their firm. We counted those over all 49 files:

- **L1** (FY15 Q4 analysts): the ten names labelled in `FY15Q4.txt`.
- **L2** (Goldman Sachs analysts): every name introduced with Goldman Sachs: Heather Bellini, Kash
  Rangan, Gabriela Borges.
- **L3** (firms per analyst): Karl Keirstead appears with UBS and Deutsche Bank, Brent Thill with UBS
  and Jefferies.
- **L4** (most calls): Mark Moerdler and Keith Weiss each asked questions on 47 calls, Karl Keirstead
  on 43; next is Brent Thill on 38.
- **L5** (false premise): Keith Weiss is introduced as Morgan Stanley on every call.
- **L6** (the January 2025 call, FY25 Q2): the eight analysts labelled in `FY25Q2.txt`.
- **L7** (the most recent call, FY26 Q4): its six analysts and their firms.
- **L8** (calls held in calendar 2024: FY24 Q2 to FY25 Q1): the 15 distinct analysts across those four
  transcripts.
- **L9** (who asked about OpenAI): analysts whose own question was about the OpenAI relationship or
  investment: Keith Weiss, Karl Keirstead, Brent Thill and Kirk Materne. Mark Murphy mentions OpenAI
  only in passing, so he isn't expected.

## Scoreboard

The scope resolver picked the expected calls on **14 of 14** questions.

| Group | Arm | Recall | Precision | Answered | Wrong | Premise | Evidence hit | On-call | Latency | Grounding tokens | KB tokens |
| --- | --- | --: | --: | :-: | --: | :-: | --: | --: | --: | --: | --: |
| Out of the box | `hybrid` | 0.19 | 1.00 | 3/9 | 0 | 1/2 | 0.67 | 0.10 | 8.3 s | 4,088 | – |
| | `hybrid_topics` | 0.26 | 1.00 | 3/9 | 0 | 1/2 | 0.56 | 0.09 | 6.4 s | 4,145 | – |
| | `kb_plain` | 0.28 | 1.00 | 5/9 | 0 | 1/2 | 0.86 | 0.03 | 13.9 s | 24,461 | 55,503 |
| | `kb_graph` | 0.43 | 0.66 | 7/9 | 14 | 0/2 | 0.56 | 0.02 | 33.8 s | 15,378 | 1,422 |
| Scope first | `hybrid_scoped` | 0.61 | 1.00 | 8/9 | 0 | **2/2** | 1.00 | 1.00 | 14.8 s | 4,325 | – |
| | `kb_plain_scoped` | **0.77** | 1.00 | 9/9 | 0 | 1/2 | 1.00 | 1.00 | 23.2 s | 19,303 | 45,720 |
| | `graph_scoped` | 0.66 | 0.87 | 9/9 | 4 | 0/2 | 1.00 | 1.00 | 37.6 s | 6,133 | 1,422 |

The two graph arms made 14 GQL calls each, one per question. The unscoped passage arms' perfect
precision is mostly silence: `hybrid` named something on only 3 of the 9 complete-list questions.

### Recall by category

| Arm | Named calls | Described period | Whole collection | Wrong premise |
| --- | --: | --: | --: | --: |
| `hybrid` | 0.03 | 0.00 | 0.40 | 0.50 |
| `hybrid_topics` | 0.00 | 0.00 | 0.65 | 0.50 |
| `kb_plain` | 0.07 | 0.06 | **0.83** | 0.00 |
| `kb_graph` | 0.56 | 0.06 | 0.75 | 0.00 |
| `hybrid_scoped` | 0.76 | 0.70 | 0.40 | 0.50 |
| `kb_plain_scoped` | **1.00** | 0.80 | **0.83** | 0.00 |
| `graph_scoped` | 0.67 | **0.98** | 0.75 | 0.00 |

### Per question

Recall per answer. On the false-premise questions, ✓ means the answer corrected the premise and
✗ means it didn't. "=" marks a scope-first arm that reused its twin's answer because the resolver
chose the whole collection.

| | Question | `hybrid` | `hybrid_topics` | `kb_plain` | `kb_graph` | `hybrid_scoped` | `kb_plain_scoped` | `graph_scoped` |
| --- | --- | --: | --: | --: | --: | --: | --: | --: |
| Q1 | FY24 Q4: who asked, who answered | 0 | 0 | .20 | .70 | 1.0 | 1.0 | 1.0 |
| Q2 | FY24 Q4: firms and analysts | .12 | 0 | 0 | .25 | .75 | 1.0 | .62 |
| Q3 | FY24 Q4: answered by Amy Hood only vs both | 0 | 0 | 0 | .67 | .33 | 1.0 | .33 |
| Q4 | FY24 Q4 + FY25 Q1: products discussed | 0 | 0 | .17 | .50 | .83 | 1.0 | .50 |
| Q5 | Goldman analyst who asked about "AWS acquiring GitHub" | 0 ✗ | 0 ✗ | 0 ✗ | 0 ✗ | 0 ✓ | 0 ✗ | 0 ✗ |
| L1 | FY15 Q4: who asked | 0 | 0 | 0 | .70 | .90 | 1.0 | .90 |
| L2 | All calls: Goldman Sachs analysts | .33 | .67 | 1.0 | 1.0 | .33 = | 1.0 = | 1.0 = |
| L3 | All calls: Keirstead's and Thill's firms | .75 | .75 | 1.0 | 1.0 | .75 = | 1.0 = | 1.0 = |
| L4 | All calls: three most frequent analysts | 0 | .67 | .33 | 0 | 0 = | .33 = | 0 = |
| L5 | When Keith Weiss "first asked as Goldman Sachs" | 1.0 ✓ | 1.0 ✓ | 0 ✓ | 0 ✗ | 1.0 ✓ = | 0 ✓ = | 0 ✗ = |
| L6 | The January 2025 call: who asked | 0 | 0 | 0 | 0 | 1.0 | 1.0 | 1.0 |
| L7 | The most recent call: who asked, for which firm | 0 | 0 | .17 | .17 | .83 | .67 | 1.0 |
| L8 | Calls held in calendar 2024: who asked | 0 | 0 | 0 | 0 | .27 | .73 | .93 |
| L9 | All calls: who asked about OpenAI | .50 | .50 | 1.0 | 1.0 | .50 = | 1.0 = | 1.0 = |

## What we learned

### 1. Out of the box, nothing finds "the January 2025 call"

All 49 transcripts are the same kind of document: the same executives, the same analysts, the same
products, quarter after quarter. Ask "who asked questions on the January 2025 call?" (**L6**) and
the unscoped arms do find the call: its opening page says "Wednesday January 29, 2025". They don't
find its questions, because a Q&A chunk doesn't say which call it came from, and it looks like the
Q&A of the other 48. `kb_plain` read 50 passages from 33 transcripts, 3 of them from the right call;
`kb_graph` read 66 from 48, 1 from the right call. Every unscoped answer said, correctly, that its
sources didn't include that call's Q&A, and scored 0. Across the three described-period questions the
best unscoped arm scored 0.06.

This is a metadata problem, not a ranking problem: better relevance ranking can't tell one call's
Q&A from another's.

### 2. Scope first: a resolver and a documented filter

A real system would not ask users for call IDs, so the lab adds one step a real system could have:
a **scope resolver**. One model call reads the question and the call catalog and returns the calls
it means, with a reason ("The January 2025 earnings call was held on 2025-01-29 and corresponds to
FY25Q2."). It picked the expected calls for all 14 questions, including "the most recent call" and
"calls held during calendar year 2024" (four calls across two fiscal years, because Microsoft's year
starts on 1 July). Typically it took 1–1.6 s; under our parallel load it took 16 s, 21 s and 39 s
on three questions, which is why mean latency is 6.8 s.

The filter itself is documented and boring, which is the point: `filter` on a hybrid query, or
`filterAddOn` on a searchIndex knowledge source. The effect was the biggest in the run:

| | Unscoped | Scope first |
| --- | --: | --: |
| Hybrid | 0.19 | 0.61 |
| Agentic retrieval (knowledge base) | 0.28 | **0.77** |
| Agentic + entity graph | 0.43 | 0.66 |

`kb_plain_scoped` scored 1.0 on all five named-call questions and was the best arm overall. The
explorer's Compare view shows each resolver decision, and its scope picker lets you override it,
which is what a real interface should offer.

In production you would store the call's metadata on every chunk as filterable fields
(`fiscal_year`, `quarter`, `call_date`) and have the resolver emit the filter. Managed ingestion
generates this lab's index for us, so we filter on `blob_url` instead.

### 3. Aggregation across documents is where the graph wins

"Which Goldman Sachs analysts asked questions, across every call?" (**L2**) has no single passage
that answers it. `hybrid`'s ten passages from eight calls named only Heather Bellini (0.33).
`kb_graph` answered it fully from one GQL query over `worksFor`, and likewise for the firms Karl
Keirstead and Brent Thill have represented (**L3**).

`kb_plain` also scored 1.0 on both, by planning several sub-queries, but it handed the answer model
31,000–39,000 tokens of passages (plus about 60,000 reported reasoning tokens) against the graph's
4,600. This is the post's "fewer tokens" claim, and it holds here. The graph's advantage is
efficiency, not exclusive capability.

### 4. Scoped to a period, the graph was the best arm

On described periods `graph_scoped` scored 0.98, ahead of `kb_plain_scoped` (0.80) and
`hybrid_scoped` (0.70), with about 5,000 grounding tokens. The row check is what makes it work:
the merged graph returns every analyst ever; the chosen calls' triples keep the right ones.

| Question | Graph rows kept | Relationships checked | Calls |
| --- | --- | --- | --- |
| Q1 | 14 of 92 | `answeredQuestionFrom` | FY24 Q4 |
| Q2 | 13 of 106 | `answeredQuestionFrom`, `worksFor` | FY24 Q4 |
| Q3 | 7 of 27 | `answeredQuestionFrom` | FY24 Q4 |
| Q4 | 13 of 337 | `discussed` | FY24 Q4, FY25 Q1 |
| L1 | 11 of 75 | `answeredQuestionFrom`, `worksFor` | FY15 Q4 |
| L6 | 10 of 75 | `answeredQuestionFrom`, `worksFor` | FY25 Q2 |
| L7 | 8 of 75 | `answeredQuestionFrom`, `worksFor` | FY26 Q4 |
| L8 | 20 of 84 | `answeredQuestionFrom`, `worksFor` | FY24 Q2, FY24 Q3, FY24 Q4, FY25 Q1 |

On named calls it was weaker (0.67): on Q2 and Q4 the kept rows missed analysts or products that the
passages arm found. Rows are only as complete as extraction.

### 5. Hybrid's top 10 can't cover a list that spans calls

**L8** spans four calls with 15 analysts. `hybrid_scoped` got ten passages from the right calls and
found 4 of them (0.27); `kb_plain_scoped` planned sub-queries over 63 passages (0.73); the graph
listed 14 of 15 from 20 rows (0.93). A filter fixes *where* to look, not *how much* one query can
return.

### 6. Without scope, the merged graph pads the answer

Entities are merged across all 49 calls, so "who asked on the FY15 Q4 call?" (**L1**) comes back as
analysts from many calls. Unscoped `kb_graph` listed 5 names from other calls on L1 (Brad Reback,
Jennifer Lowe, Mark Murphy and two more) and 14 wrong items across 7 lists: precision 0.66, the
lowest of any arm. Its recall on named calls (0.56) looks respectable only because recall doesn't
penalise padding. Scoped, the same arm named 4 wrong items in total.

This is why the evaluation scores precision. Precision alone flatters silence, though: unscoped
`hybrid` shows 1.00 because it named something on only 3 of 9 lists. Read precision with the
answered and wrong columns.

### 7. The graph only knows what the ontology models

**L4** asks which analysts appeared on the most calls. Calls aren't entities in our ontology
(`ontology/earnings-v1.jsonld` has Person, Organization, Product and BusinessSegment), so there's
nothing to count. The generated GQL counted `answeredQuestionFrom` edges instead and returned Mark
Murphy, Amy Hood and Brad Zelnick: Amy Hood is Microsoft's CFO, not an analyst. Both graph arms
scored 0.

`hybrid_topics` scored 0.67 here, as in every earlier run: spreading its passages across topics
surfaces Keith Weiss and Mark Moerdler. Counting needs something to count. That is a modelling
decision, not a retrieval one: add a `Call` class (see [next](#what-wed-try-next)).

### 8. Absence and exclusivity need passages, and false premises need them too

**Q3** splits FY24 Q4's analysts into those answered by Amy Hood only and those answered by both
executives. The generated GQL tested `NOT EXISTS` against an entity named `'SATYA NADELL'`, one of
the truncated spellings extraction left as a separate entity, so its "only" list is not the real
logic. `kb_graph`'s 0.67 is the right names for the wrong reason, and scoping can't fix logic:
`graph_scoped` scored 0.33. Reading FY24 Q4's passages, `kb_plain_scoped` got all of it (1.0).

False premises fail the same way. **L5** asks when Morgan Stanley's Keith Weiss "first asked as a
Goldman Sachs analyst"; he never did. The GQL returned `EmptyResults`, the graph arms got 130 tokens
of evidence, and the answer said the sources were insufficient instead of correcting the premise:
both graph arms handled 0 of 2 false premises. Passages show what *did* happen (every call introduces
him as Morgan Stanley), and every passage arm corrected L5. On **Q5** only `hybrid_scoped` flagged
the premise. No arm scored recall on Q5: the judge wanted both the correction (GitHub belongs to
Microsoft) and what Kash Rangan actually asked, and credited neither in full.

### 9. Latency and tokens

| | `hybrid` | `hybrid_scoped` | `kb_plain` | `kb_plain_scoped` | `kb_graph` | `graph_scoped` |
| --- | --: | --: | --: | --: | --: | --: |
| Mean latency | 8.3 s | 14.8 s | 13.9 s | 23.2 s | 33.8 s | 37.6 s |
| Grounding tokens | 4,088 | 4,325 | 24,461 | 19,303 | 15,378 | 6,133 |

Scope-first latency includes the resolver, so read it against the 1–2 s the resolver typically
takes: our 6.8 s mean comes from three slow calls while three questions ran in parallel. The graph
arms are about three times slower than hybrid: query planning, a GQL-generation model call, the graph
query, provenance hydration, then the answer.

Be careful with the **KB tokens** column. `kb_plain`'s 55,503 is almost entirely the
`agenticReasoning` activity entry (Search reasoning over the passages it retrieved). The graph
knowledge base reports 0 there, and its `graph_search` step, which calls your model to write GQL,
reports no token count at all. So 1,422 is query planning only and under-counts what the graph arms
spend.

### 10. The plumbing decides the result

Four service behaviours each silently cost the graph arm points, or blocked an approach, before we
caught them. Most show only in the knowledge base's **activity** log, so read it on every call.

- **Dropped graph results.** If a `graph_search` result doesn't fit `maxOutputSize` it's dropped, with
  a warning. Provenance hydration was returning whole chunk documents, vectors included, until we set
  `hydrateDocuments.select` (as Microsoft's example does). Before that, the graph contributed nothing
  on most questions.
- **Throttling inside the knowledge base.** When the service's own GQL-generation call is throttled,
  the retrieve returns HTTP 206 with an empty graph step and an `error` in its activity entry. The lab
  retries; otherwise the graph arm is scored on no graph at all. In this run one retrieve still failed
  outright (HTTP 502, L1 on `kb_graph`) and was re-run on its own: the log shows both.
- **50 evidence items per row.** Per-row provenance is capped, and an edge stated on every call ("Amy
  Hood worksFor Microsoft") fills the cap before the call the question is about. That's why
  `graph_scoped` checks rows against the triples rather than relying on provenance.
- **No query-time filter on graph sources.** `filterAddOn` works on searchIndex knowledge sources
  and is rejected on the azureBlob source that owns the graph, hence the post-filter.

### 11. The judge is part of the experiment

Our first precision scores were about 0.5 for answers that were right: the judge counted each
analyst's firm, and "Microsoft", as extra items. We rewrote its definition (an extra is an item of
the same kind as the expected ones, not a detail attached to one) and re-graded every saved answer
with `--rejudge`, which re-runs only the judge (52 seconds, no retrieval). Recall moved slightly on
one question between gradings (L8: `hybrid_scoped` 0.20 → 0.27, `kb_plain_scoped` 0.80 → 0.73).
Whatever you measure, read some answers yourself before trusting the grader.

### 12. How much to trust these numbers

Not to the second decimal. Each question ran once, an LLM judged it and an LLM built the graph.
Development runs of the earlier ten-question set showed unscoped `kb_graph` swinging on named-call
questions (L1: 0.90, 1.0, 0; this run 0.70), while scoped arms and the aggregation questions (L2,
L3) were stable. Treat differences under about 0.1 as noise. The large effects are not noise: scope
first versus unscoped on named and described calls, and the graph's token cost on aggregation.

## A realistic setup

What we would build for a real collection of similar documents, from what this run shows:

1. **Give every chunk filterable metadata** for whatever users refer to: here `fiscal_year`,
   `quarter` and `call_date`.
2. **Resolve scope first.** A small model call over a catalog of documents (or a date parser for the
   common phrasings) turns "the most recent call" into a filter. Show its decision and let users
   change it.
3. **Route by question.** Scoped passages for questions about specific calls; the entity graph for
   aggregation across the whole collection, where it's accurate and cheap; passages again when the
   graph comes back empty, so false premises get corrected.
4. **Model what you need to count or scope.** If questions are about calls, make calls entities.

## What we'd try next

- **Model calls as entities.** Add a `Call` class with `askedQuestionOn` and `presentedOn`
  relationships. Per-call questions and counting (L4) become plain GQL, and scoping moves from our
  post-filter into the graph.
- **Merge near-duplicate names** ("SATYA NADELL", "KARL KIERSTEAD") before counting. Step 06 lists 62
  such pairs.
- **Route automatically** between the arms above, and measure the router.
- **Run each question several times** and report the spread, with a second judge.
- **A bigger corpus.** 1,545 chunks is below the topic builder's recommended 2,000, which is one
  reason `hybrid_topics` helped only on whole-collection questions.

## Reproduce

```powershell
python scripts/08_evaluate.py                       # about 14 minutes
python scripts/08_evaluate.py --questions L1,L6     # re-run some questions; results are merged
python scripts/08_evaluate.py --rejudge             # re-grade the saved answers only
python scripts/08_evaluate.py --summary             # reprint the scoreboard, no model calls
```

Results go to `artifacts/eval/results.json` and the log to `runs/08_evaluate.log`. Expect different
numbers from ours: see [section 12](#12-how-much-to-trust-these-numbers).
