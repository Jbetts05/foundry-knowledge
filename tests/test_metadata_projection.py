import copy
import importlib
import unittest
from unittest.mock import patch

from lab.calls import call_filter
from lab.retrieval import Config

entity_graph = importlib.import_module("scripts.05_entity_graph")
evaluate = importlib.import_module("scripts.08_evaluate")
private_upload = importlib.import_module("scripts.private_upload")


class MetadataProjectionTests(unittest.TestCase):
    def test_blob_metadata_is_derived_from_manifest_call_id(self):
        self.assertEqual(private_upload.metadata_for({"id": "FY24Q4", "file": "FY24Q4.txt"}),
                         {"fiscal_year": "2024", "call_id": "FY24Q4"})
        with self.assertRaisesRegex(ValueError, "invalid transcript identity"):
            private_upload.metadata_for({"id": "FY24Q5", "file": "FY24Q5.txt"})

    def test_call_scope_filter_uses_custom_metadata(self):
        self.assertEqual(call_filter(["FY24Q4", "FY25Q1"]),
                         "search.in(call_id, 'FY24Q4,FY25Q1', ',')")
        with self.assertRaisesRegex(ValueError, "valid transcript IDs"):
            call_filter(["FY24Q4' or call_id ne ''"])

    def test_generated_resources_are_extended_once(self):
        class FakeSearch:
            def __init__(self):
                self.resources = {
                    "/indexes('chunks')": {"name": "chunks", "fields": [
                        {"name": "uid", "type": "Edm.String", "key": True},
                    ]},
                    "/indexers('chunks-indexer')": {"name": "chunks-indexer", "fieldMappings": []},
                    "/skillsets('chunks-skillset')": {
                        "name": "chunks-skillset",
                        "indexProjections": {"selectors": [{
                            "targetIndexName": "chunks", "mappings": [],
                        }]},
                    },
                }
                self.writes = []

            def get(self, path, **_):
                return copy.deepcopy(self.resources[path])

            def put(self, path, body, **_):
                self.resources[path] = copy.deepcopy(body)
                self.writes.append(path)

        search = FakeSearch()
        created = {"index": "chunks", "indexer": "chunks-indexer", "skillset": "chunks-skillset"}
        self.assertTrue(entity_graph.ensure_metadata_projection(search, created))
        self.assertCountEqual(search.writes, search.resources.keys())
        index_fields = {field["name"]: field for field in search.resources["/indexes('chunks')"]["fields"]}
        self.assertTrue(index_fields["fiscal_year"]["filterable"])
        self.assertTrue(index_fields["call_id"]["retrievable"])
        indexer_mappings = search.resources["/indexers('chunks-indexer')"]["fieldMappings"]
        self.assertEqual({(m["sourceFieldName"], m["targetFieldName"]) for m in indexer_mappings},
                         {("fiscal_year", "fiscal_year"), ("call_id", "call_id")})
        projection = search.resources["/skillsets('chunks-skillset')"]["indexProjections"]["selectors"][0]
        self.assertEqual({(m["name"], m["source"]) for m in projection["mappings"]},
                         {("fiscal_year", "/document/fiscal_year"), ("call_id", "/document/call_id")})

        writes_before = len(search.writes)
        self.assertFalse(entity_graph.ensure_metadata_projection(search, created))
        self.assertEqual(len(search.writes), writes_before)

    def test_existing_nonfilterable_metadata_field_is_rejected(self):
        class FakeSearch:
            def get(self, path, **_):
                if path == "/indexes('chunks')":
                    return {"fields": [{"name": "fiscal_year", "type": "Edm.String",
                                        "filterable": False, "retrievable": True}]}
                raise AssertionError(f"unexpected read: {path}")

        with self.assertRaisesRegex(ValueError, "filterable and retrievable"):
            entity_graph.ensure_metadata_projection(
                FakeSearch(), {"index": "chunks", "indexer": "i", "skillset": "s"})

    def test_conflicting_projection_source_is_rejected(self):
        class FakeSearch:
            def get(self, path, **_):
                if path == "/indexes('chunks')":
                    return {"fields": [
                        {"name": name, "type": "Edm.String", "filterable": True, "retrievable": True}
                        for name in ("fiscal_year", "call_id")
                    ]}
                if path == "/indexers('i')":
                    return {"fieldMappings": [
                        {"sourceFieldName": name, "targetFieldName": name}
                        for name in ("fiscal_year", "call_id")
                    ]}
                if path == "/skillsets('s')":
                    return {"indexProjections": {"selectors": [{
                        "targetIndexName": "chunks",
                        "mappings": [{"name": "fiscal_year", "source": "/document/other"}],
                    }]}}
                raise AssertionError(f"unexpected read: {path}")

            def put(self, *_args, **_kwargs):
                raise AssertionError("conflicting projection must not be written")

        with self.assertRaisesRegex(ValueError, "must be projected from"):
            entity_graph.ensure_metadata_projection(
                FakeSearch(), {"index": "chunks", "indexer": "i", "skillset": "s"})

    def test_comparison_knowledge_source_exposes_metadata_filter_fields(self):
        cfg = Config(*["test"] * 11)
        with patch.object(evaluate, "ensure") as ensure:
            evaluate.ensure_resources(object(), cfg, persist=False)
        fields = ensure.call_args_list[0].args[2]["searchIndexParameters"]["sourceDataFields"]
        self.assertIn({"name": "fiscal_year"}, fields)
        self.assertIn({"name": "call_id"}, fields)


if __name__ == "__main__":
    unittest.main()
