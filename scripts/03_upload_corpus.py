"""Step 03: upload the corpus to Blob from inside the lab VNet, then verify it.

    python scripts/03_upload_corpus.py

Your laptop can't reach the storage account (its firewall admits only the Search service), so this
script deploys a one-shot Azure Container Instance into the lab VNet (infra/upload-run.bicep). The
container downloads the same public transcripts as step 02, checks each SHA-256 against
data/corpus_manifest.json, uploads them through the Blob private endpoint with its own managed
identity, sets filterable call metadata on each blob, reads every blob back to verify content and
metadata, and exits. The script prints the container's log (also saved to runs/03_upload_corpus.log)
and deletes the container. Unchanged content is not re-uploaded; metadata is changed only when
needed. See docs/storage-network.md for why the network is set up this way.
"""
import json
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lab import state
from lab.runlog import note, run


def main():
    cfg = state.load()
    with run("03_upload_corpus", "Upload and verify the corpus inside the VNet"):
        name = "upload-" + uuid.uuid4().hex[:12]
        fields = ("storageName", "containerName", "location", "uploadSubnetId", "uploadIdentityName", "endpointSubnet")
        if missing := [key for key in fields if not cfg.get(key)]:
            raise SystemExit(f"Provision the private network first; missing: {', '.join(missing)}")
        target = ["--subscription", cfg["subscriptionId"], "-g", cfg["resourceGroup"], "-n", name]
        az = shutil.which("az") or "az"
        print(f"   private container: {name}", flush=True)
        try:
            subprocess.run(
                [az, "deployment", "group", "create", *target, "--template-file", str(state.ROOT / "infra" / "upload-run.bicep"),
                 "--parameters", f"name={name}", *(f"{key}={cfg[key]}" for key in fields), "-o", "none"], check=True
            )
            deadline = time.monotonic() + 900
            while time.monotonic() < deadline:
                details = subprocess.check_output(
                    [az, "container", "show", *target, "--query", "containers[0].instanceView.currentState", "-o", "json"],
                    text=True
                )
                current = json.loads(details) if details.strip() else {}
                if current and current.get("state") == "Terminated":
                    print(subprocess.check_output([az, "container", "logs", *target], text=True))
                    if current.get("exitCode") != 0:
                        raise RuntimeError(f"Private uploader failed: {current}")
                    note("The uploader verified private DNS and every blob's SHA-256.")
                    return
                time.sleep(10)
            raise TimeoutError(f"No terminal status after 15 minutes for {name}.")
        finally:
            subprocess.run([az, "container", "delete", *target, "--yes", "-o", "none"], check=True)


if __name__ == "__main__":
    main()
