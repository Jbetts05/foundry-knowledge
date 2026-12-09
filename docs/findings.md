# What we found

Microsoft's post
[Knowledge graphs in Foundry IQ](https://techcommunity.microsoft.com/blog/azure-ai-foundry-blog/knowledge-graphs-in-foundry-iq-improve-evidence-recall-with-fewer-tokens/4573663)
compares three set-ups on question classes such as counting, source tracing and shared connections,
scored by correct answers and tokens. This page reruns that comparison on 49 Microsoft earnings-call
transcripts and reads the committed run of step 08 (`artifacts/eval/results.json`, log in
`runs/08_evaluate.log`). The explorer's **Compare** view shows the same data, answer by answer, with
the slice of the graph each answer used.

**Short version.**

- **Fewer tokens: reproduced.** Adding the entity graph cut the tokens per answer by 76% (79,233 →
  18,992), against Microsoft's 31%. On aggregation questions it was 6,000 tokens instead of 70,000 to
  88,000.
- **Recall up slightly, correct answers not.** Recall rose 0.44 → 0.48 → 0.48 across the three
  set-ups. Correct answers went 30% → 25% → 25%: the graph found more, but padded lists with extra
  names, and corrected false premises less reliably than passages.
- **Where the graph wins:** source tracing (who asked about OpenAI), cross-call patterns (analysts who
  changed firms: all 8 found, where passages found none), and one-query aggregation.
- **Where it doesn't:** counting and per-call questions, because calls aren't entities in this
  ontology; thematic questions, where passages did better (0.88 vs 0.38); false premises.
- **Questions about a period** ("the January 2025 call") are a gap in all three set-ups. The lab
  experiments show a resolver plus a documented filter fixing it (recall 0.05 → 0.89 for RAG).

Read every number here as one run of 20 questions, judged by an LLM. It shows *where* each set-up
breaks; it is not a benchmark.

## How the evaluation works

### Set-ups

Every set-up only retrieves; the same prompt and model (gpt-5.6-luna) write every answer, so
differences come from what each set-up found.

| Group | Set-up | Id | What it does | Basis |
| --- | --- | --- | --- | --- |
| Microsoft's comparison | RAG | `kb_plain` | A Knowledge Base over a searchIndex knowledge source on the chunk index: the model plans sub-queries and runs hybrid + semantic-ranker searches. No graph | [Documented](https://learn.microsoft.com/azure/search/agentic-retrieval-how-to-retrieve) |
| | RAG + Entities | `kb_graph` | A Knowledge Base over the azureBlob knowledge source that owns the entity graph: `graph_search` (question → GQL) plus passages | [Documented, preview](https://learn.microsoft.com/azure/search/agentic-knowledge-source-how-to-entity-graph) |
| | RAG + Entities + Topics | `kb_graph_topics` | The same with `topicGraph: balanced` on the knowledge source | [Documented, preview](https://learn.microsoft.com/azure/search/vector-search-how-to-topic-graph) |
| Search baselines | Hybrid search | `hybrid` | One hybrid query (BM25 + vectors + semantic ranker), top 10 chunks, no Knowledge Base | [Documented](https://learn.microsoft.com/azure/search/hybrid-search-how-to-query) |
| | Hybrid + topics | `hybrid_topics` | The same with `topicGraph: balanced` on the vector query | [Documented, preview](https://learn.microsoft.com/azure/search/vector-search-how-to-topic-graph) |

The three Microsoft set-ups are named as in the post. They are one Knowledge Base each; only the
knowledge source changes. RAG + Entities ran a graph query on every question (21 GQL queries over 20
questions).

### Questions

Twenty questions in Microsoft's classes (`eval/lab_questions.json`). Q1–Q5 come from Microsoft's
[Foundry IQ skills plugin](https://github.com/microsoft/GitHub-Copilot-for-Azure/tree/main/plugins/foundry-iq-skills)
(`eval/seed_questions.json`, kept verbatim); L1–L16 were written for this lab.

| Class | Questions | Example |
| --- | --- | --- |
| Direct lookup | Q1, Q2, Q4, L1, L2, L6, L7 | "Which analysts from Goldman Sachs asked questions, across all calls?" |
| Counting and calculating | L4, L10 | "Which investment firm had an analyst on the most calls?" |
| Source tracing | L9, L11 | "On which calls did Brad Zelnick ask questions as a Credit Suisse analyst?" |
| Patterns and outliers | L12 | "Which analysts represented more than one firm over time?" |
| Shared connections | L3, L13, L15 | "Which firm have both Karl Keirstead and Brent Thill represented?" |
| Gaps and differences | Q3, L14 | "Who asked on the FY24 Q4 call but not on the FY25 Q1 call?" |
| Thematic | L16 | "How did Microsoft respond when AI demand outgrew datacenter capacity?" (Microsoft's own example theme) |
| False premise | Q5, L5 | A false claim the answer should correct |

Microsoft's post also tests negative claims ("which X never did Y"). We left them out: this
ontology has no relationship that records something *not* happening, so there's nothing for the graph
to return.

**Ground truth.** Transcripts label every speaker (`BRENT THILL, UBS:`) and the operator introduces
each analyst with their firm, so the expected answers for the analyst questions were counted from all
49 files: who asked on which call, for which firm, and which executives answered. L16's expected
points were read from the FY24 Q4 to FY26 Q4 calls. Each question lists its expected items and
whether they are the *whole* answer (`complete_list`), so padding can be caught.

### Metrics

| Metric | Meaning |
| --- | --- |
| Correct | Microsoft's headline metric. The answer has every expected item, names nothing unexpected on a complete-list question, and corrects any false premise |
| Tokens | Grounding tokens (retrieved text handed to the answer model) + the tokens the Knowledge Base reports in its activity log, per answer |
| Recall | Share of the expected items the LLM judge found in the answer |
| Precision | On complete-list questions: of the items the answer listed, the share that were expected |
| Evidence | Share of the expected transcripts that at least one retrieved passage came from |
| Latency | Retrieval + answer, seconds |

Two differences from Microsoft's measurement: our recall is judged on the **answer**, theirs on the
**retrieved documents**; and the graph's `graph_search` step reports no tokens, so the graph set-ups'
token counts are slightly low.

## Scoreboard

Twenty questions, one answer each.

| Group | Set-up | Correct | Tokens | Recall | Precision | Wrong items | Premise | Evidence | Latency |
| --- | --- | --: | --: | --: | --: | --: | --: | --: | --: |
| Microsoft's comparison | RAG | **30%** | 79,233 | 0.44 | **0.85** | 2 | **2/2** | **0.92** | 18 s |
| | RAG + Entities | 25% | **18,992** | **0.48** | 0.75 | 23 | 1/2 | 0.67 | 31 s |
| | RAG + Entities + Topics | 25% | 19,353 | **0.48** | 0.63 | 31 | 0/2 | 0.67 | 35 s |
| Search baselines | Hybrid search | 15% | 4,104 | 0.24 | 0.67 | 3 | 1/2 | 0.72 | 9 s |
| | Hybrid + topics | 10% | 4,154 | 0.34 | 0.81 | 2 | 1/2 | 0.59 | 10 s |

Microsoft reported, on its thematic example: evidence recall 64.2% → 81.2% → 92.0% and 212,718 →
147,781 → 102,288 tokens. We reproduce the direction on tokens and, more weakly, on recall; not on
correct answers.

### Correct by class

| Class | RAG | RAG + Entities | RAG + Entities + Topics | Hybrid | Hybrid + topics |
| --- | --: | --: | --: | --: | --: |
| Direct lookup (7) | 14% | 14% | 29% | 0% | 0% |
| Counting and calculating (2) | 50% | 50% | 0% | 50% | 50% |
| Source tracing (2) | 50% | **100%** | **100%** | 50% | 0% |
| Patterns and outliers (1) | 0% | 0% | 0% | 0% | 0% |
| Shared connections (3) | **67%** | 33% | 33% | 0% | 0% |
| Gaps and differences (2) | 0% | 0% | 0% | 0% | 0% |
| Thematic (1) | 0% | 0% | 0% | 0% | 0% |
| False premise (2) | 50% | 0% | 0% | 50% | 50% |

### Per question

✓ means correct; otherwise the recall (share of the expected items found). Tokens are per answer.

| | Question | RAG | RAG + Entities | + Topics | Hybrid | Hybrid + topics |
| --- | --- | --: | --: | --: | --: | --: |
| Q1 | FY24 Q4 call: who asked, who answered | 0.20 | 0.20 | 0.70 | 0 | 0.20 |
| Q2 | FY24 Q4 call: firms and analysts | 0.12 | 0 | 0.25 | 0 | 0 |
| Q3 | FY24 Q4: answered by Amy Hood only vs both | 0 | 0.33 | 0.33 | 0 | 0 |
| Q4 | Products Satya Nadella and Amy Hood discussed | 0.17 | 0.50 | ✓ | 0 | 0 |
| Q5 | False premise: AWS acquiring GitHub | 0 | 0 | 0 | 0 | 0 |
| L1 | FY15 Q4 call: analysts | 0 | 0 | 0.20 | 0 | 0 |
| L2 | Goldman Sachs analysts, all calls | ✓ 70k tok | ✓ 6k tok | ✓ 6k tok | 0.33 | 0.67 |
| L3 | Firms Keirstead and Thill each represented | ✓ | 1.00, 1 extra | 1.00, 1 extra | 0.75 | 0.75 |
| L4 | Three analysts on the most calls | 0.67 | 0 | 0 | 0 | 0.67 |
| L5 | False premise: Keith Weiss at Goldman Sachs | ✓ | 0 | 0 | ✓ | ✓ |
| L6 | The January 2025 call: analysts | 0 | 0.88 | 0.62 | 0 | 0 |
| L7 | The most recent call: analysts and firms | 0 | 0.33 | 0.17 | 0 | 0 |
| L9 | Who asked about OpenAI | 0.75 | ✓ | ✓ | 0.50 | 0.50 |
| L10 | Firm with an analyst on the most calls | ✓ | ✓ | 0 | ✓ | ✓ |
| L11 | Brad Zelnick's calls as a Credit Suisse analyst | ✓ 89k tok | ✓ 6k tok | ✓ 3k tok | ✓ | 0.67 |
| L12 | Analysts who represented more than one firm | 0 | 1.00, 3 extra | 0.88 | 0 | 0 |
| L13 | Analysts on both FY24 Q4 and FY25 Q1 | 0 | 0 | 0 | 0 | 0 |
| L14 | On FY24 Q4 but not FY25 Q1 | 0 | 0 | 0 | 0 | 0 |
| L15 | Firm both Keirstead and Thill represented | ✓ 71k tok | ✓ 6k tok | ✓ 6k tok | 0 | ✓ |
| L16 | Thematic: AI demand vs datacenter capacity | 0.88 | 0.38 | 0.50 | 0.25 | 0.25 |

## What we learned

### 1. The token saving is real, and big on aggregation

On questions the graph answers in one GQL query (L2, L11, L15), RAG + Entities handed the answer
model about 6,000 tokens; RAG handed it 70,000 to 89,000 for the same correct answer. Over all 20
questions the mean fell 76%. This is the post's main claim and it holds here, more strongly than in
the post.

### 2. More found, but not more correct

The graph raised recall a little and correct answers not at all. Most of the gap is padding: merged
entities span all 49 calls, so "who asked on this call?" or "which firms did they represent?" comes
back with people and firms from other calls. RAG + Entities named 23 unexpected items, RAG 2. L12 is
the clearest case: the graph found all 8 analysts who changed firms (RAG found none), but listed three
more, so it isn't counted correct. Correct is strict on purpose; recall alone would hide this.

### 3. Source tracing and cross-call patterns are the graph's questions

"Who asked about OpenAI?" (L9) and "which calls did Brad Zelnick join as a Credit Suisse analyst?"
(L11) are single graph paths: `discussed` and `worksFor` edges with provenance back to the call. Both
graph set-ups got both. "Who changed firms?" (L12) needs every analyst's firms across every call,
which no top-k of passages holds; only the graph found them.

### 4. The graph only knows what the ontology models

Calls aren't entities here, and neither is "asked on call X". So counting calls (L4: "the three
analysts on the most calls") scored 0 for both graph set-ups, which returned executives and a
misspelled duplicate. Per-call comparisons (L13 both calls, L14 one call but not the other, Q3)
failed in every set-up: nothing in the index ties a question to the call it was asked on except the
transcript it came from. Model what you need to count.

### 5. Thematic questions went to passages

Microsoft's example theme is AI demand outgrowing infrastructure. On our version (L16), RAG found 7 of
8 expected points; RAG + Entities found 3, RAG + Entities + Topics 4. The generated GQL looked for
Microsoft people and the products they `discussed`, which says nothing about capex or capacity. The graph replaced passage
retrieval rather than adding to it. Topics helped the graph set-up a little, as the post says, but
didn't close the gap.

### 6. False premises: passages more reliably, and a judge to check

L5 claims Keith Weiss once asked as a Goldman Sachs analyst. RAG and RAG + Entities both rejected the
premise and said he was Morgan Stanley; RAG + Entities + Topics said the sources weren't enough. The
judge gave RAG full marks and RAG + Entities none, for an answer that differs mainly in not saying
"on every call". Read it as 2 of 3 set-ups correcting L5, not 1. Q5 (AWS acquiring GitHub) beat every
set-up: the judge wanted both the correction and who actually asked, and only RAG rejected the premise.

### 7. Questions about a period are a gap in all three

People ask about "the January 2025 call" or "the most recent call", not `FY25Q2.txt`. All 49 calls
have the same speakers and topics, and a Q&A passage doesn't say which call it came from. On L1, L6,
L7 and L8 no set-up was correct. The next section is what fixed it.

## Lab experiments

Not part of Microsoft's comparison. The question: what turns "the January 2025 call" into the right
transcripts?

**The scope resolver** is one model call. It reads the question and a catalog of the calls
(`artifacts/calls.json`: fiscal quarter, the months it covers and the date it was held) and returns
the calls it means, or none for the whole collection. It resolved all 6 scope-suite questions as
expected, in 3.2 s on average. A documented filter then restricts retrieval.

| Set-up | Id | What it does | Recall | Correct* | Precision | Tokens | Latency |
| --- | --- | --- | --: | --: | --: | --: | --: |
| Hybrid + call filter | `hybrid_scoped` | Hybrid with a `filter` to the resolved transcripts | 0.79 | 40% | 1.00 | 4,375 | 14 s |
| RAG + call filter | `kb_plain_scoped` | RAG with `filterAddOn` on the searchIndex knowledge source | 0.89 | 60% | 1.00 | 39,730 | 27 s |
| RAG + Entities + call check | `graph_scoped` | RAG + Entities, keeping only graph rows the resolved calls' own triples state | **0.97** | **80%** | 1.00 | 6,563 | 19 s |

*Over the five scope-suite questions that are also in the main suite (Q1, Q2, L1, L6, L7). On the same
six questions without scoping, recall was 0 (hybrid), 0.05 (RAG) and 0.24 (RAG + Entities), and
nothing was correct.

- **Why the graph needs a check, not a filter.** Graph knowledge sources reject `filterAddOn` (HTTP
  400), and GQL can't filter on the source document because entities are merged across calls. So
  `graph_scoped` checks each returned row after retrieval: every relationship in the GQL must be
  stated, between that row's names, in a chunk of a resolved call. It's a lab extension.
- **In production** you'd add the period as filterable metadata on every chunk at ingestion
  (`fiscal_year`, `quarter`, `call_date`) and filter on it. Managed ingestion generates this index,
  so the lab filters on the blob URL instead; the resolver's job is the same.

## Things to know before you build

### The plumbing decides the result

Four service behaviours each silently cost the graph arm points, or blocked an approach, before we
caught them. Most show only in the knowledge base's **activity** log, so read it on every call.

- **Dropped graph results.** If a `graph_search` result doesn't fit `maxOutputSize` it's dropped, with
  a warning. Provenance hydration was returning whole chunk documents, vectors included, until we set
  `hydrateDocuments.select` (as Microsoft's example does). Before that, the graph contributed nothing
  on most questions.
- **Throttling inside the knowledge base.** When the service's own GQL-generation call is throttled,
  the retrieve returns HTTP 206 with an empty graph step and an `error` in its activity entry. The lab
  retries; otherwise the graph arm is scored on no graph at all. In this run one retrieve timed out
  (L15) and one hit HTTP 429 inside the knowledge base (L2 on `kb_graph_topics`); both were
  re-run on their own and the log shows them.
- **50 evidence items per row.** Per-row provenance is capped, and an edge stated on every call ("Amy
  Hood worksFor Microsoft") fills the cap before the call the question is about. That's why
  `graph_scoped` checks rows against the triples rather than relying on provenance.
- **No query-time filter on graph sources.** `filterAddOn` works on searchIndex knowledge sources
  and is rejected on the azureBlob source that owns the graph, hence the post-filter.

### The judge is part of the experiment

Our first precision scores were about 0.5 for answers that were right: the judge counted each
analyst's firm, and "Microsoft", as extra items. We rewrote its definition (an extra is an item of
the same kind as the expected ones, not a detail attached to one) and re-graded every saved answer
with `--rejudge`, which re-runs only the judge (52 seconds, no retrieval). Recall moved slightly on
one question between gradings (L8: `hybrid_scoped` 0.20 → 0.27, `kb_plain_scoped` 0.80 → 0.73).
Whatever you measure, read some answers yourself before trusting the grader.

### How much to trust these numbers

Not to the second decimal. Each question ran once, an LLM judged it and an LLM built the graph.
Earlier development runs showed graph answers on per-call questions swinging between runs (L1 went
0.90, 1.0, 0 across three runs), while aggregation questions (L2, L15) were stable. Treat
differences under about 0.1 recall, or one question's worth of correct answers (5%), as noise. The
large effects are not noise: the token saving on aggregation, the padding, and scoping on per-call
questions.

## A realistic setup

What we would build for a real collection of similar documents, from what this run shows:

1. **Start with RAG + Entities if your questions trace sources or patterns across documents**, and
   expect the token saving. Keep passages in the mix for thematic questions and false premises.
2. **Give every chunk filterable metadata** for whatever users refer to: here `fiscal_year`,
   `quarter` and `call_date`. Resolve "the most recent call" into that filter before retrieving.
3. **Model what you need to count or scope.** If questions are about calls, make calls entities.
4. **Measure correct, not just recall.** Padding is the graph's failure mode, and recall hides it.

## What we'd try next

- **Model calls as entities.** Add a `Call` class with `askedQuestionOn` and `presentedOn`
  relationships. Counting (L4), per-call questions (L13, L14) and scoping become plain GQL.
- **Merge near-duplicate names** ("SATYA NADELL", "KARL KIERSTEAD") before counting. Step 06 lists 62
  such pairs.
- **Negative claims**, once the ontology can express them.
- **Run each question several times** and report the spread, with a second judge.
- **A bigger corpus.** 1,545 chunks is below the topic builder's recommended 2,000, which may be why
  topics changed little.

## Reproduce

```powershell
python scripts/08_evaluate.py                       # about 25 minutes, three questions in parallel
python scripts/08_evaluate.py --questions L2,L15    # re-run some questions; results are merged
python scripts/08_evaluate.py --questions L2 --arms kb_graph_topics   # one cell
python scripts/08_evaluate.py --rejudge             # re-grade the saved answers only
python scripts/08_evaluate.py --summary             # reprint the scoreboard, no model calls
```

Results go to `artifacts/eval/results.json` and the log to `runs/08_evaluate.log`. Expect different
numbers from ours: see [how much to trust these numbers](#how-much-to-trust-these-numbers).
