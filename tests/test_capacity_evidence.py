import importlib
import unittest
from unittest.mock import Mock

from lab import state
from lab.retrieval import Config, activity_tokens, knowledge_base

study = importlib.import_module("scripts.11_capacity_evidence")


class CapacityEvidenceTests(unittest.TestCase):
    def test_reference_is_grounded_in_saved_corpus(self):
        study.checked_reference(state.load_artifact("chunks"))

    def test_wrong_quarter_does_not_get_automatic_credit_and_overlap_counts_once(self):
        facts = [{"id": "F1", "claim": "In Q2 supply was short.", "chunk": "FY25Q2#2", "span": "supply was short"},
                 {"id": "F2", "claim": "In Q2 growth was 20%.", "chunk": "FY25Q2#3", "span": "growth was 20%"}]
        sources = [{"key": f"FY25Q2#{i}", "transcript": "FY25Q2", "text": "Supply was short."} for i in [1, 2]]
        sources.append({"key": "FY24Q4#0", "transcript": "FY24Q4", "text": "Growth was 20%."})
        judge = Mock(return_value={"verdicts": [{"id": "F2", "source": None, "quote": None}]})
        marks = study.coverage(facts, sources, judge)
        self.assertEqual((marks["recall"], marks["missing"]), (0.5, ["F2"]))
        self.assertEqual(judge.call_args.args[0]["claims"], [{"id": "F2", "claim": facts[1]["claim"]}])

    def test_semantic_alternative_must_cite_real_evidence(self):
        facts = [{"id": "F1", "claim": "June forecast", "chunk": "FY25Q2#0", "span": "end of FY25"}]
        sources = [{"key": "graph#1", "transcript": None, "text": "January outlook: relief by June 2025"}]
        verdict = {"id": "F1", "source": 1, "quote": "January outlook: relief by June 2025"}
        marks = study.coverage(facts, sources, lambda _: {"verdicts": [verdict]})
        self.assertEqual(marks["citations"]["F1"]["source"], "graph#1")
        for invalid in ([], [verdict, verdict], [{**verdict, "source": 0}], [{**verdict, "quote": "by December"}]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                study.coverage(facts, sources, lambda _: {"verdicts": invalid})

    def test_empty_retrieval_cannot_get_credit_from_the_question(self):
        facts = [{"id": "F1", "claim": "a", "chunk": "FY25Q2#0", "span": "a"}]
        judge = Mock()
        self.assertEqual(study.coverage(facts, [], judge)["recall"], 0)
        judge.assert_not_called()

    def test_only_invalid_citations_get_one_repair_on_the_same_evidence(self):
        facts = [{"id": i, "claim": i, "chunk": "FY25Q2#2", "span": "unretrieved span"} for i in ("F1", "F2")]
        sources = [{"key": "FY25Q2#1", "transcript": "FY25Q2", "text": "Supply fell. Orders rose."}]
        good = {"id": "F1", "source": 1, "quote": "Supply fell"}
        bad = {"id": "F2", "source": 1, "quote": "more orders"}
        judge = Mock(side_effect=[{"verdicts": [good, bad]}, {"verdicts": [{**bad, "quote": "Orders rose"}]}])
        marks = study.coverage(facts, sources, judge)
        first, repair = (call.args[0] for call in judge.call_args_list)
        self.assertEqual(repair["claims"], [first["claims"][1]])
        self.assertEqual(repair["evidence"], first["evidence"])
        self.assertEqual(marks["found"], 2)

    def test_activity_tokens_and_knowledge_base_include_nested_graph_search_tokens(self):
        activity = [
            {"type": "modelQueryPlanning", "inputTokens": 2681, "outputTokens": 199},
            {"type": "graphSearch", "graphSearchArguments": {
                "naturalLanguageQuery": "capacity", "gql": "MATCH (n) RETURN n",
                "outcome": "EmptyResults", "attempts": 2, "inputTokens": 32350, "outputTokens": 1641}},
            {"type": "agenticReasoning", "reasoningTokens": 0},
        ]
        self.assertEqual(activity_tokens(activity), 2681 + 199 + 32350 + 1641)
        search = Mock()
        search.request.return_value = {"activity": activity, "references": []}
        cfg = Config(*["test"] * 11)
        out = knowledge_base(search, cfg, "q", graph=True)
        self.assertEqual(out.kb_tokens, 36871)
        self.assertEqual(out.graph_queries[0]["attempts"], 2)
        self.assertEqual(out.graph_queries[0]["inputTokens"], 32350)
        self.assertEqual(out.graph_queries[0]["outputTokens"], 1641)
