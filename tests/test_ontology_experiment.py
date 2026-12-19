import copy
import importlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lab import ontology
from lab.retrieval import Config

experiment = importlib.import_module("scripts.10_ontology_experiment")
evaluate = importlib.import_module("scripts.08_evaluate")
ROOT = Path(__file__).resolve().parents[1]


class OntologyExperimentTests(unittest.TestCase):
    def test_native_export_keeps_all_definitions_and_bytes(self):
        path = ROOT / "ontology" / "earnings-v2.jsonld"
        before = path.read_bytes()
        document, summary, _ = ontology.load(path)
        self.assertIn("CapacityConstraint", [c["name"] for c in summary["classes"]])
        self.assertIn("ReportingPeriod", [c["name"] for c in summary["classes"]])
        non_headers = [e for e in document["@graph"] if e.get("@type") != "owl:Ontology"]
        self.assertEqual(len(non_headers),
                         sum(len(summary[k]) for k in ("classes", "relationships", "attributes")))
        classes = {c["name"] for c in summary["classes"]}
        self.assertTrue(all(r["domain"] in classes and r["range"] in classes
                            for r in summary["relationships"]))
        self.assertEqual(before, path.read_bytes())

    def test_duplicate_headers_and_imports_are_rejected(self):
        original, _, _ = ontology.load(ROOT / "ontology" / "earnings-v2.jsonld")
        header = {"@id": "urn:ontology:test#", "@type": "owl:Ontology"}
        duplicate = copy.deepcopy(original)
        duplicate["@graph"] = [header, copy.deepcopy(header), *duplicate["@graph"]]
        with self.assertRaisesRegex(ValueError, "at most one"):
            ontology.validate(duplicate)
        bad_header = copy.deepcopy(original)
        bad_header["@graph"] = [{**header, "owl:imports": "https://example.test/other"}, *bad_header["@graph"]]
        with self.assertRaisesRegex(ValueError, "ontology header"):
            ontology.validate(bad_header)

    def test_orphan_classes_are_rejected(self):
        original, _, _ = ontology.load(ROOT / "ontology" / "earnings-v2.jsonld")
        with_orphan = copy.deepcopy(original)
        with_orphan["@graph"].append({"@id": "ex:UnusedThing", "@type": "owl:Class"})
        with self.assertRaisesRegex(ValueError, "orphan class.*UnusedThing"):
            ontology.validate(with_orphan)

    def test_refined_ontology_does_not_leak_capacity_benchmark_answers(self):
        text = (ROOT / "ontology" / "earnings-v2.jsonld").read_text(encoding="utf-8").casefold()
        for forbidden in ("power and space", "end-of-life", "28% to 29%", "$19 billion",
                          "coreweave", "oracle", "gigawatt", "pull-in", "fy24 q4", "fy25 q2",
                          "fy25 q3", "fy25 q4", "fy26 q1", "july 2024", "january 2025"):
            self.assertNotIn(forbidden, text, f"Leaked benchmark phrase in ontology: {forbidden!r}")

    def test_original_prefixed_ontology_remains_valid(self):
        _, summary, _ = ontology.load(ROOT / "ontology" / "earnings-v1.jsonld")
        self.assertIn({"name": "worksFor", "domain": "Person", "range": "Organization"},
                      [{k: r[k] for k in ("name", "domain", "range")} for r in summary["relationships"]])

    def test_inline_serialization_preserves_every_schema_definition(self):
        source, before, _ = ontology.load(ROOT / "ontology" / "earnings-v2.jsonld")
        original = copy.deepcopy(source)
        converted = ontology.for_search(source)
        after = ontology.validate(converted)
        for key in ("classes", "relationships", "attributes"):
            self.assertEqual(before[key], after[key])
        self.assertEqual(source, original)
        non_headers = [e for e in source["@graph"] if e.get("@type") != "owl:Ontology"]
        self.assertEqual(len(non_headers), len(converted["@graph"]))
        self.assertTrue(all(e["@id"].startswith("ex:") for e in converted["@graph"]))

    def test_namespace_mismatch_does_not_turn_into_a_datatype(self):
        source, _, _ = ontology.load(ROOT / "ontology" / "earnings-v1.jsonld")
        relation = next(e for e in source["@graph"] if e["@type"] == "owl:ObjectProperty")
        relation["rdfs:range"]["@id"] = "other:Organization"
        with self.assertRaisesRegex(ValueError, "not a declared identifier"):
            ontology.for_search(source)

    def test_resource_setup_can_avoid_active_state_writes(self):
        cfg = Config(*["test"] * 11)
        with patch.object(evaluate, "ensure"), patch.object(evaluate.state, "update") as update:
            evaluate.ensure_resources(None, cfg, persist=False)
            update.assert_not_called()
            evaluate.ensure_resources(None, cfg)
            update.assert_called_once()

    def test_passage_multiplicity_is_checked(self):
        cfg = Config(*["test"] * 11)
        row = {"uid": "1", "blob_url": "call", "snippet": "text"}
        with patch.object(experiment, "page_through", side_effect=[[row, row], [row]]):
            with self.assertRaisesRegex(RuntimeError, "multiplicity"):
                experiment.verify_passages(None, cfg, cfg)

    def test_candidate_config_does_not_change_base_or_read_active_state(self):
        base = Config(*["original"] * 11)
        before = copy.deepcopy(base)
        _, summary, _ = ontology.load(ROOT / "ontology" / "earnings-v2.jsonld")
        with patch.object(experiment.state, "load") as load:
            candidate = experiment.candidate_config(
                base, "earnings-v2", {"index": "v2-index", "graphIndex": "v2-graph"}, summary)
            load.assert_not_called()
        self.assertEqual(base, before)
        self.assertEqual(candidate.chat_deployment, base.chat_deployment)
        self.assertNotEqual(candidate.kb_graph, base.kb_graph)
        self.assertIn("CapacityConstraint", candidate.schema_hint)

    def test_call_context_skill_and_schedule_hardening(self):
        skillset = {
            "name": "ks-v2-skillset",
            "skills": [
                {"@odata.type": "#Microsoft.Skills.Text.SplitSkill", "name": "SplitSkill"},
                {"@odata.type": "#Microsoft.Skills.Graph.TripleExtractionSkill", "name": "Triple",
                 "inputs": [{"name": "text", "source": "/document/pages/*"}]},
            ],
        }
        indexer = {"name": "ks-v2-indexer", "schedule": {"interval": "P1D"}}
        class FakeSearch:
            def __init__(self):
                self.puts = []
            def get(self, path, **kw):
                return copy.deepcopy(skillset if "skillsets" in path else indexer)
            def put(self, path, body, **kw):
                self.puts.append((path, body))
                if "skillsets" in path:
                    skillset.clear(); skillset.update(body)
                else:
                    indexer.clear(); indexer.update(body)
        fake = FakeSearch()
        self.assertTrue(experiment.disable_schedule(fake, "ks-v2-indexer"))
        self.assertIsNone(indexer["schedule"])
        self.assertFalse(experiment.disable_schedule(fake, "ks-v2-indexer"))
        self.assertTrue(experiment.ensure_call_context_skill(fake, "ks-v2-skillset"))
        names = [s["name"] for s in skillset["skills"]]
        self.assertEqual(names, ["SplitSkill", "CallIdAsList", "AttachCallContext", "Triple"])
        self.assertEqual(skillset["skills"][-1]["inputs"][0]["source"], "/document/pages/*/contextualized_page")
        self.assertFalse(experiment.ensure_call_context_skill(fake, "ks-v2-skillset"))

    def test_failed_jobs_preserve_other_results_and_resume_only_failures(self):
        cfg = Config(*["test"] * 11)
        questions = [{"id": "Q1"}]
        success = {a: {"sources": []} for a in experiment.ARMS}
        with TemporaryDirectory() as temp, \
                patch.object(experiment.state, "ARTIFACTS", Path(temp)), \
                patch.object(evaluate, "aggregate", return_value={}), \
                patch.object(evaluate, "report"):
            configs = {"v1": cfg, "v2": cfg}
            with patch.object(evaluate, "ask", side_effect=[RuntimeError("throttled"), (success, None)]):
                with self.assertRaisesRegex(RuntimeError, "Evaluation incomplete"):
                    experiment.run_evaluation(None, configs, questions, "trial", {}, 1, None)
            saved = json.loads((Path(temp) / "trial/results.json").read_text())
            self.assertIn("error", saved["results"]["v1"]["Q1"]["kb_graph"])
            self.assertEqual(saved["results"]["v2"]["Q1"], success)
            with patch.object(evaluate, "ask", return_value=(success, None)) as ask:
                resumed = experiment.run_evaluation(None, configs, questions, "trial", {}, 1, None)
                self.assertTrue(resumed["complete"])
                ask.assert_called_once()
            with patch.object(evaluate, "ask") as ask:
                experiment.run_evaluation(None, configs, questions, "trial", {}, 1, None)
                ask.assert_not_called()
                with self.assertRaisesRegex(ValueError, "inputs changed"):
                    experiment.run_evaluation(None, configs, questions, "trial", {"changed": True}, 1, None)


if __name__ == "__main__":
    unittest.main()
