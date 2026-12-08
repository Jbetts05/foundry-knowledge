# What we found

Is graph retrieval worth it on this corpus? This page reads the committed run of step 08
(`artifacts/eval/results.json`, log in `runs/08_evaluate.log`): 10 questions through 6 retrieval arms
over 49 Microsoft earnings-call transcripts. The explorer's **Compare** view shows the same data,
answer by answer.

**Short version.** The graph earns its keep on questions that need structure across many documents
("which Goldman Sachs analysts, across every call?"). Scoped to the right call, it ties for the best
recall while handing the answer model the fewest tokens. But a plain metadata filter on hybrid search
does as well on questions that name a call, at a quarter of the latency. And the graph can only
answer what the ontology models: a question about *calls* fails because calls aren't entities.

Read every number here as one run of ten questions, judged by an LLM. It shows *where* each approach
breaks; it is not a benchmark.

## How the evaluation works

**Questions.** Q1–Q5 are the sample questions shipped with Microsoft's
[earnings-call dataset](https://github.com/Azure-Samples/azure-search-sample-data) (one call,
who-asked-whom, a false premise). L1–L5 were written for this lab to test what a graph should be good
at: an older call, aggregation over all 49 calls, an analyst who changed firms, and a second false
premise. Each question has a list of expected items.

**Arms.** Six ways to retrieve, described in the [walkthrough](walkthrough.md#08--evaluate-is-the-graph-worth-it):
`hybrid`, `hybrid_scoped` (hybrid filtered to the named calls), `hybrid_topics` (topic-balanced
hybrid), `kb_plain` (knowledge base over chunks), `kb_graph` (knowledge base with `graph_search`) and
`graph_scoped` (`kb_graph` with the graph rows kept only if the named calls' own triples state them).
Every arm only retrieves. The same prompt and model (gpt-5.6-luna) write every answer, so differences
come from what each arm found.

**Metrics.**

| Metric | Meaning |
| --- | --- |
| Recall | Share of the expected items the LLM judge found in the answer |
| Premise | On the two false-premise questions (Q5, L5): did the answer correct the premise? |
| Evidence hit | For questions that name calls: share of those calls' transcripts that at least one retrieved passage came from |
| On-call precision | For the same questions: share of retrieved passages that came from the named calls |
| Latency | Retrieval plus answer, seconds |
| Grounding tokens | Tokens of retrieved text handed to the answer model |
| KB tokens | Tokens the knowledge base reports in its activity log (see [cost](#7-latency-and-tokens)) |

### Ground truth for L1–L5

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

## Scoreboard

| Arm | Recall | Premise | Evidence hit | On-call precision | Latency | Grounding tokens | KB tokens |
| --- | --: | :-: | --: | --: | --: | --: | --: |
| `hybrid` | 0.16 | 1/2 | 0.67 | 0.07 | 8.7 s | 4,133 | – |
| `hybrid_scoped` | 0.49 | 2/2 | 1.00 | 1.00 | 7.4 s | 4,367 | – |
| `hybrid_topics` | 0.23 | 1/2 | 0.50 | 0.05 | 10.2 s | 4,210 | – |
| `kb_plain` | 0.36 | 1/2 | 0.83 | 0.04 | 15.5 s | 22,447 | 55,384 |
| `kb_graph` | 0.49 | 0/2 | 0.67 | 0.02 | 33.1 s | 14,605 | 1,423 |
| `graph_scoped` | **0.54** | 1/2 | 1.00 | 1.00 | 30.2 s | **3,597** | 1,423 |

The two graph arms made 10 GQL calls each, one per question.

### Recall by question type

| Arm | One call (Q1–Q3, L1) | Several calls (Q4) | Whole collection (L2–L4) | Wrong premise (Q5, L5) |
| --- | --: | --: | --: | --: |
| `hybrid` | 0.08 | 0.17 | 0.36 | 0.00 |
| `hybrid_scoped` | 0.75 | **0.83** | 0.36 | 0.00 |
| `hybrid_topics` | 0.05 | 0.00 | **0.69** | 0.00 |
| `kb_plain` | 0.11 | 0.17 | 0.67 | **0.50** |
| `kb_graph` | 0.55 | 0.67 | 0.67 | 0.00 |
| `graph_scoped` | 0.72 | 0.50 | 0.67 | 0.00 |

### Per question

Recall per answer. On the false-premise questions, ✓ means the answer corrected the premise and
✗ means it didn't.

| | Question | `hybrid` | `hybrid_scoped` | `hybrid_topics` | `kb_plain` | `kb_graph` | `graph_scoped` |
| --- | --- | --: | --: | --: | --: | --: | --: |
| Q1 | FY24 Q4: who asked, who answered | .20 | 1.0 | .20 | .30 | 1.0 | 1.0 |
| Q2 | FY24 Q4: firms and analysts | .12 | .75 | 0 | .12 | .88 | 1.0 |
| Q3 | FY24 Q4: answered by Amy Hood only vs both | 0 | .33 | 0 | 0 | .33 | 0 |
| Q4 | FY24 Q4 + FY25 Q1: products discussed | .17 | .83 | 0 | .17 | .67 | .50 |
| Q5 | Goldman analyst who asked about "AWS acquiring GitHub" | 0 ✗ | 0 ✓ | 0 ✗ | 0 ✗ | 0 ✗ | 0 ✓ |
| L1 | FY15 Q4: who asked | 0 | .90 | 0 | 0 | 0 | .90 |
| L2 | All calls: Goldman Sachs analysts | .33 | .33 | .67 | 1.0 | 1.0 | 1.0 |
| L3 | All calls: Keirstead's and Thill's firms | .75 | .75 | .75 | 1.0 | 1.0 | 1.0 |
| L4 | All calls: three most frequent analysts | 0 | 0 | .67 | 0 | 0 | 0 |
| L5 | When Keith Weiss "first asked as Goldman Sachs" | 0 ✓ | 0 ✓ | 0 ✓ | 1.0 ✓ | 0 ✗ | 0 ✗ |

## What we learned

### 1. Scoping is the biggest lever, for search and graph alike

Most questions name a call. Plain `hybrid` returns the ten best-matching passages from any of 49
very similar transcripts: only 7% came from the right call, and recall was 0.16. Filtering to the
named call's transcript (`hybrid_scoped`) took recall to 0.49.

The graph has the same problem in a different form. Entities are merged across the whole collection,
so "who asked questions on the FY15 Q4 call?" comes back as every analyst on every call. On **L1**
`kb_graph` got 75 rows. In this run the answer model noticed they spanned many calls and declined
(recall 0); in two earlier runs it listed them all and scored 0.90 and 1.0, because recall doesn't
penalise extra names. `graph_scoped` kept the 11 rows that FY15 Q4's own triples support and scored
0.90, the right names for the right reason. The one it missed, Brent Thill, is the extraction gap
step 06 flags. On **Q2**, scoping cut 156 rows to 16: `graph_scoped` scored 1.0 in both runs of the
current code, while unscoped `kb_graph` swung between 0 and 1.0.

Scoped, the graph gave the best overall recall (0.54) and the smallest prompt of any arm (3,597
grounding tokens), with every passage from the right call.

| Question | Graph rows kept | Relationships checked | Calls |
| --- | --- | --- | --- |
| Q1 | 11 of 88 | `answeredQuestionFrom`, `worksFor` | FY24 Q4 |
| Q2 | 16 of 156 | `answeredQuestionFrom`, `worksFor` | FY24 Q4 |
| Q3 | 5 of 42 | `answeredQuestionFrom` | FY24 Q4 |
| Q4 | 13 of 337 | `discussed` | FY24 Q4, FY25 Q1 |
| L1 | 11 of 75 | `answeredQuestionFrom`, `worksFor` | FY15 Q4 |

### 2. A metadata filter is a hard baseline to beat

`hybrid_scoped` is one Search query with a filter: 7 seconds, about 4,400 tokens, no graph. It
matched or beat the graph arms on every question that names a call except Q2, and handled both false
premises. If your questions name the document they're about, try a filter before building a graph.

The catch: someone (or something) has to map "the FY24 fourth quarter call" to a filter. Here a
small regex does it. The graph needs no such mapping for questions that span the collection.

### 3. Aggregation across documents is where structure wins

"Which Goldman Sachs analysts asked questions, across every call?" (**L2**) has no single passage
that answers it. `hybrid` returned ten passages all featuring Heather Bellini and stopped there
(0.33). Both graph arms answered it fully from one GQL query over `worksFor`, and likewise for the
firms Karl Keirstead and Brent Thill have represented (**L3**).

`kb_plain` also scored 1.0 on both, by planning several sub-queries. It needed 22,000 grounding tokens
to the graph arms' 3,600–14,600, and reported 55,000 reasoning tokens. The graph's advantage here is
efficiency, not exclusive capability.

### 4. The graph only knows what the ontology models

**L4** asks which analysts appeared on the most calls. Calls aren't entities in our ontology
(`ontology/earnings-v1.jsonld` has Person, Organization, Product and BusinessSegment), so there's
nothing to count. The generated GQL tried `count(DISTINCT r.parent_id)`, but GQL edges are logical
(merged across chunks) and `parent_id` is null on them, so every analyst got "0 calls". The answer
even listed Amy Hood, Microsoft's CFO, as an analyst.

`hybrid_topics` scored 0.67 here and in every earlier run: spreading its passages across topics
reliably surfaces Keith Weiss and Mark Moerdler, though the answer says it can't rank them. The others
scored 0 to 0.33. Counting needs something to count. That is a modelling decision, not a retrieval
one: add a `Call` class (see [next](#what-wed-try-next)).

### 5. "Only" and "never" are wrong over merged entities

**Q3** splits FY24 Q4's analysts into those answered by Amy Hood only and those answered by both
executives. The GQL found "Amy Hood only" with `NOT EXISTS` a Satya Nadella edge, but the merged
entities span all 49 calls, and over that many calls both executives have answered every regular
analyst at some point. So the real names, Brent Thill included, all came back as "both".

The "Amy Hood only" rows `kb_graph` did get were *Heather*, *Alex*, *PHIL*, *MICHAEL NEMEROFF*,
*KARL KIERSTEAD* and *BRENT THIL*: first names, misspellings and truncations that extraction left as
separate entities, which simply never picked up a Satya edge. Its 0.33 credits Keirstead and Thill
through those misspellings: the right answer for the wrong reason. `graph_scoped` kept five FY24 Q4
rows, all from the "both" branch, and scored 0; scoping removes rows but can't fix the logic that
produced them. Negation and exclusivity need the per-call context the merged graph doesn't keep.

### 6. An empty graph result doesn't correct a false premise

Q5 asks which Goldman analyst asked about "AWS acquiring GitHub"; L5 asks when Morgan Stanley's
Keith Weiss "first asked as a Goldman Sachs analyst". Neither happened. When GQL finds no matching
rows the knowledge base reports `EmptyResults`, and the answer model said the sources were
insufficient instead of correcting the premise: `kb_graph` handled 0 of 2, despite 61 passages
alongside the empty graph result on Q5. `graph_scoped`'s one premise credit (Q5) came from two FY24
Q4 passages that mention Microsoft's acquisition of GitHub, not from the graph.

Passages do better here, because they show what *did* happen: every call introduces Keith Weiss as
Morgan Stanley. In this run `kb_plain` corrected L5 fully and `hybrid_scoped` flagged both premises.
Which passage arm gets L5 varies from run to run, but across three full runs neither graph arm ever
did. No arm scored recall on Q5 in any run: the judge wanted both the explicit correction (GitHub
belongs to Microsoft) and what Kash Rangan actually asked about (AI capex and the cloud transition),
and credited neither, even in answers it agreed had rejected the premise. It's a strict grader; read
the answers in Compare.

### 7. Latency and tokens

| | `hybrid*` | `kb_plain` | `kb_graph` / `graph_scoped` |
| --- | --- | --- | --- |
| Mean latency | 7–10 s | 15.5 s | 30–33 s |
| Grounding tokens | ~4,200 | 22,447 | 14,605 / 3,597 |

The graph arms are about three times slower than hybrid: query planning, a GQL-generation model
call, the graph query, provenance hydration, then the answer.

Microsoft's post headlines *fewer tokens*. We see that in **grounding tokens**, the evidence the answer
model reads: 14,605 for `kb_graph` against 22,447 for `kb_plain`, and 3,597 once scoped.

Be careful with the **KB tokens** column. `kb_plain`'s 55,384 is almost entirely the `agenticReasoning`
activity entry (Search reasoning over the passages it retrieved). The graph knowledge base reports 0
there, and its `graph_search` step, which calls your model to write GQL, reports no token count at
all. So 1,423 is query planning only and under-counts what the graph arms spend.

### 8. The plumbing decides the result

Three service behaviours each silently cost the graph arm points before we caught them. All three
show only in the knowledge base's **activity** log, so read it on every call.

- **Dropped graph results.** If a `graph_search` result doesn't fit `maxOutputSize` it's dropped, with
  a warning. Provenance hydration was returning whole chunk documents, vectors included, until we set
  `hydrateDocuments.select` (as Microsoft's example does). Before that, the graph contributed nothing
  on most questions.
- **Throttling inside the knowledge base.** When the service's own GQL-generation call is throttled,
  the retrieve returns HTTP 206 with an empty graph step and an `error` in its activity entry. The lab
  retries; otherwise the graph arm is scored on no graph at all.
- **50 evidence items per row.** Per-row provenance is capped, and an edge stated on every call ("Amy
  Hood worksFor Microsoft") fills the cap before the call the question is about. That's why
  `graph_scoped` checks rows against the triples rather than relying on provenance.

### 9. How much to trust these numbers

Not to the second decimal. We compared this run with two earlier full runs during development (same
questions and arms, with small fixes to our scoping and retry code in between):

- **Stable:** `hybrid_scoped` scored the same on nine of ten questions; L2 and L3 scored the same
  for every arm; `hybrid_topics` got 0.67 on L4 every time; nobody scored on Q5; neither graph arm
  ever scored on L5.
- **Unstable:** L5 full credit went to a different passage arm each run, and unscoped `kb_graph`
  swung on named-call questions (L1: 0.90, 1.0, 0; Q2: 1.0, 0, 0.88). That's why mean recall moved:
  `hybrid_scoped` 0.59, 0.59, 0.49 (all of it L5) and `kb_graph` 0.62, 0.52, 0.49.

So treat mean differences under about 0.1 as noise and the top three arms as tied. Each question ran
once, an LLM judged it, and an LLM built the graph. Recall also doesn't penalise extra items: an
answer that lists every analyst ever scores well on "who asked on FY15 Q4". Read the answers, not
just the numbers.

## What we'd try next

- **Model calls as entities.** Add a `Call` class with `askedQuestionOn` and `presentedOn`
  relationships. Per-call questions (Q1–Q3, L1) and counting (L4) become plain GQL, and scoping moves
  from our code into the graph.
- **Merge near-duplicate names** ("SATYA NADELL", "KARL KIERSTEAD") before counting. Step 06 lists 62
  such pairs.
- **Route by question type.** A filter when the question names a call; the graph for aggregation;
  passages when the graph comes back empty, so false premises get corrected.
- **Run each question several times** and report the spread, with a second judge.
- **A bigger corpus.** 1,545 chunks is below the topic builder's recommended 2,000, which is one
  reason `hybrid_topics` helped only on whole-collection questions.

## Reproduce

```powershell
python scripts/08_evaluate.py                     # about 7 minutes
python scripts/08_evaluate.py --questions L1,L4   # re-run some questions; results are merged
```

Results go to `artifacts/eval/results.json` and the log to `runs/08_evaluate.log`. Expect different
numbers from ours: see [section 9](#9-how-much-to-trust-these-numbers).
