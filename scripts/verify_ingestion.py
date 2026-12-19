"""Verify that Search can ingest the whole corpus with a managed Blob knowledge source.

    python scripts/verify_ingestion.py

Creates a uniquely named temporary knowledge source over the corpus container, waits for it to
synchronise, checks every transcript was processed with no failures and that real chunks are
searchable, then deletes it (and the index, indexer, skillset and data source it generated).
This checks networking and permissions, not graph extraction or retrieval quality.
"""
import json
import sys
import time
import uuid
from contextlib import ExitStack
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lab import state
from lab.runlog import note, run, step
from lab.search import Search


def wait(description, read, timeout=2400):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = read()
        if result is not None:
            return result
        time.sleep(15)
    raise TimeoutError(f"Timed out waiting for {description}")


def main():
    cfg = state.load()
    files = {item["file"] for item in json.loads((state.ROOT / "data" / "corpus_manifest.json").read_text())["transcripts"]}
    search = Search(cfg["searchEndpoint"])
    name = "ingestcheck-" + uuid.uuid4().hex[:12]
    path = f"/knowledgesources('{name}')"
    with run("verify_ingestion", "Managed Blob ingestion over the whole corpus"), ExitStack() as cleanup:
        step("Create a temporary managed knowledge source")
        note("No networkAccessMode: Search reaches Blob's public endpoint, where only this service is admitted.")
        search.put(path, {"name": name, "kind": "azureBlob", "azureBlobParameters": {
            "connectionString": f"ResourceId={cfg['storageId']}", "containerName": cfg["containerName"],
            "ingestionParameters": {"contentExtractionMode": "minimal", "disableImageVerbalization": True,
                                    "embeddingModel": {"kind": "azureOpenAI", "azureOpenAIParameters": {
                                        "resourceUri": cfg["openAiEndpoint"], "deploymentId": cfg["embeddingDeployment"],
                                        "modelName": "text-embedding-3-large"}}}}})
        created = {}

        def remove():
            search.delete(path)
            for kind, key in (("indexers", "indexer"), ("skillsets", "skillset"),
                              ("datasources", "datasource"), ("indexes", "index")):
                if created.get(key):
                    search.delete(f"/{kind}('{created[key]}')")
        cleanup.callback(remove)

        step(f"Wait for synchronisation of {len(files)} transcripts")

        def completed():
            status = search.get(path + "/status")
            last = status.get("lastSynchronizationState") or {}
            if not last.get("endTime") or status.get("currentSynchronizationState"):
                return None
            if last.get("itemsUpdatesFailed") != 0 or last.get("errors"):
                raise RuntimeError(f"Managed ingestion failed: {last}")
            return last

        result = wait("managed ingestion", completed)
        created.update(search.get(path)["azureBlobParameters"]["createdResources"])
        indexed = search.get(f"/indexers('{created['indexer']}')/status")["lastResult"]
        if indexed.get("itemsProcessed") != len(files) or indexed.get("itemsFailed") != 0:
            raise RuntimeError(f"Expected {len(files)} source blobs on the first run, got {indexed}")

        step("Read real content back")
        hits = wait("indexed content", lambda: search.post(
            f"/indexes('{created['index']}')/docs/search",
            {"search": "*", "top": 0, "count": True}).get("@odata.count") or None)
        print(f"   Ingested {len(files)} transcripts into {hits} chunks; finished {result['endTime']}.")


if __name__ == "__main__":
    main()
