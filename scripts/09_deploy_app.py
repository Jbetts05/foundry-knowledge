"""Step 09: publish the explorer app on Azure Container Apps.

Run it twice: first without flags to see the plan (nothing is created), then with --apply.

    python scripts/09_deploy_app.py              # show the plan
    python scripts/09_deploy_app.py --apply      # build the image in Azure and deploy it (safe to re-run)
    python scripts/09_deploy_app.py --apply --no-live   # snapshots only: the app never calls Azure
    python scripts/09_deploy_app.py --apply --app-location northeurope   # host the app in another region
    python scripts/09_deploy_app.py --apply --image explorer:mine        # deploy an image you pushed yourself

Adds to the lab's resource group (infra/app.bicep): a container registry (Basic), a user-assigned
managed identity with read-only roles (pull the image, query Search, call the chat model), a
Container Apps environment and one container app that scales to zero when idle. ACR Tasks builds the
image in Azure, so Docker isn't needed locally.

The app only calls public endpoints (Search, Azure OpenAI, Blob), so it can run in a different region
from the lab. If Azure answers ManagedEnvironmentCapacityHeavyUsageError, Container Apps is out of
capacity in that region: re-run with --app-location <region>. The choice is remembered in .lab/state.json.

The image bakes in the current artifacts/, runs/, scripts/ and docs/, so re-run this script after
re-running any lab script. With live mode on (the default), anyone who has the URL can run queries
that spend Search and Azure OpenAI capacity; the app has no sign-in.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lab import state  # noqa: E402
from lab.runlog import console, note, run, step  # noqa: E402

AZ = shutil.which("az") or "az"
BICEP = state.ROOT / "infra" / "app.bicep"
DEPLOYMENT = "foundry-iq-graph-explorer"


def az(*args: str) -> str:
    result = subprocess.run([AZ, *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode:
        raise SystemExit(f"az {' '.join(args[:3])} failed:\n{result.stderr.strip()}")
    return result.stdout.strip()


def deploy(rg: str, params: dict) -> dict:
    try:
        out = az("deployment", "group", "create", "--resource-group", rg, "--name", DEPLOYMENT,
                 "--template-file", str(BICEP), "--parameters", *[f"{k}={v}" for k, v in params.items()],
                 "--query", "properties.outputs", "-o", "json")
    except SystemExit as exc:
        if "CapacityHeavyUsage" in str(exc):
            raise SystemExit(f"Container Apps has no capacity for new environments in {params['appLocation']} "
                             "right now. Re-run with --app-location <another region>, e.g. northeurope.") from exc
        raise
    return {k: v["value"] for k, v in json.loads(out).items()}


def clear_failed_environment(rg: str, name: str, location: str) -> None:
    """A Failed environment (or one in another region) blocks a retry, so delete it first."""
    found = subprocess.run([AZ, "resource", "show", "-g", rg, "-n", name, "--resource-type",
                            "Microsoft.App/managedEnvironments", "--query",
                            "{status: properties.provisioningState, location: location}", "-o", "json"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    if found.returncode:
        return
    # JSON, not TSV: the location can be a display name with a space ("North Europe").
    env = json.loads(found.stdout or "{}")
    status, where = env.get("status") or "", env.get("location") or ""
    if status == "Failed" or where.replace(" ", "").lower() != location:
        note(f"Deleting environment {name} ({status}, {where}) so it can be created in {location}.")
        az("resource", "delete", "-g", rg, "-n", name, "--resource-type", "Microsoft.App/managedEnvironments")


def build_log(registry: str, run_id: str) -> list[str]:
    """Download an ACR run's log as UTF-8. (`az acr task logs` streams through the Windows console
    encoding and can crash on characters such as vite's check mark.)"""
    cfg = state.load()
    url = (f"https://management.azure.com/subscriptions/{cfg['subscriptionId']}/resourceGroups/{cfg['resourceGroup']}"
           f"/providers/Microsoft.ContainerRegistry/registries/{registry}/runs/{run_id}/listLogSasUrl"
           "?api-version=2019-06-01-preview")
    try:
        link = json.loads(az("rest", "--method", "post", "--url", url))["logLink"]
        with urllib.request.urlopen(link, timeout=60) as resp:
            return resp.read().decode("utf-8", errors="replace").splitlines()
    except (SystemExit, KeyError, ValueError, urllib.error.URLError) as exc:
        return [f"(could not download the build log: {str(exc)[:200]})"]


def build_image(registry: str, image: str) -> None:
    """az acr build uploads the repo (minus .dockerignore) and runs app/Dockerfile in Azure."""
    note("Uploading the build context and building in ACR Tasks (about 5 minutes; the log follows when it ends).")
    result = subprocess.run([AZ, "acr", "build", "--registry", registry, "--image", image, "--file", "app/Dockerfile",
                             "--platform", "linux/amd64", "--no-logs", "-o", "json", "."],
                            cwd=state.ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    queued = re.search(r"Queued a build with ID: (\S+)", result.stderr)
    try:
        status = json.loads(result.stdout).get("status") if result.stdout.strip() else None
    except ValueError:
        status = None
    log = build_log(registry, queued.group(1)) if queued else []
    for line in log:
        console("   | " + line.rstrip())  # the full build log goes to the screen only
    if result.returncode or status != "Succeeded":
        raise SystemExit(f"ACR build {queued.group(1) if queued else '(not queued)'} ended {status or 'with an error'}:"
                         f"\n{result.stderr.strip()[-1500:]}\nIf ACR Tasks is unavailable in your subscription, "
                         "build and push with Docker, then re-run with --image: see app/README.md.")
    print(f"   run {queued.group(1)} succeeded. Last lines of the build log:")
    for line in [ln for ln in log if ln.strip()][-6:]:
        print(f"   | {line.rstrip()}")


def get(url: str, body: dict | None = None, timeout: int = 60) -> tuple[int, str]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError) as exc:
        return 0, str(exc)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--apply", action="store_true", help="actually build and deploy")
    p.add_argument("--no-live", action="store_true", help="publish saved snapshots only (no live queries)")
    p.add_argument("--app-location", help="region for the Container Apps environment (default: the lab's "
                   "region, or the one used last time)")
    p.add_argument("--image", help="deploy explorer:<tag> that you built and pushed to the lab registry yourself "
                   "(skips ACR Tasks)")
    args = p.parse_args()

    with run("09_deploy_app", "Publish the explorer on Azure Container Apps", atomic=True):
        s = state.load()
        rg = s["resourceGroup"]
        suffix = s["searchName"].rsplit("-", 1)[-1]
        live = "0" if args.no_live else "1"
        app_location = (args.app_location or s.get("appLocation") or s["location"]).replace(" ", "").lower()

        bad_logs = []
        for log_path in sorted(state.RUNS.glob("*.log")):
            if log_path.stem.startswith("_"):
                continue
            lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
            last = next((ln for ln in reversed(lines) if ln.strip()), "")
            if not last.startswith("# finished OK"):
                bad_logs.append((log_path.name, last[:100] or "(empty)"))
        if bad_logs:
            details = "\n".join(f"   - {n}: {msg}" for n, msg in bad_logs)
            raise SystemExit(f"Refusing to deploy with failed or incomplete run logs in runs/:\n{details}")

        step("Plan")
        for line in (
            f"Container registry  crfiqgraph{suffix}           Basic, no admin user (pulls use the identity)",
            f"Managed identity    id-fiqgraph-explorer-{suffix}  AcrPull, Search Index Data Reader, "
            "Cognitive Services OpenAI User",
            f"Container Apps env  cae-fiqgraph-{suffix}          Consumption, public ingress, {app_location}",
            "Container app       ca-fiqgraph-explorer         0.5 vCPU / 1 GiB, scales 0..1",
            f"Live queries        {'ON: visitors can run GQL and compare questions' if live == '1' else 'OFF'}",
        ):
            print(f"   + {line}")
        note("The registry bills a small daily fee. The app bills only while it serves requests; "
             "live questions also spend Search and Azure OpenAI capacity.")
        if not args.apply:
            print("\nNothing created. Re-run with --apply to deploy.")
            return

        params = {
            "suffix": suffix, "searchName": s["searchName"], "foundryName": s["foundryName"],
            "storageName": s["storageName"], "containerName": s["containerName"],
            "chatDeployment": s["chatDeployment"], "knowledgeSource": s["knowledgeSource"],
            "plainKnowledgeSource": s.get("plainKnowledgeSource", "ks-earnings-plain"),
            "semanticConfig": s.get("semanticConfig") or f"{s['knowledgeSource']}-semantic-configuration",
            "kbGraph": s.get("kbGraph", "kb-earnings-graph"), "kbPlain": s.get("kbPlain", "kb-earnings-plain"),
            "liveQueries": live, "topicRetrieval": "1" if s.get("topicRetrieval") else "0",
            "appLocation": app_location,
        }

        step("Registry, identity and environment (infra/app.bicep, deployApp=false)")
        clear_failed_environment(rg, f"cae-fiqgraph-{suffix}", app_location)
        outputs = deploy(rg, {**params, "deployApp": "false"})
        state.update(appLocation=app_location)
        for key in ("registryServer", "identityName"):
            print(f"   {key:16} {outputs[key]}")

        step("Build the image in Azure (ACR Tasks)")
        if args.image:
            image = args.image
            print(f"   using {image} (pushed by you to {outputs['registryServer']}; no build)")
        else:
            image = f"explorer:{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
            note("Uploads the repo minus .dockerignore (.lab/, data/, .venv/ never leave your machine).")
            build_image(outputs["registryName"], image)

        step("Deploy the container app (deployApp=true)")
        outputs = deploy(rg, {**params, "deployApp": "true", "image": f"{outputs['registryServer']}/{image}"})
        url = outputs["appUrl"]
        state.update(appUrl=url, registryName=outputs["registryName"])
        print(f"   image  {image}")
        # The URL stays out of runs/ (which is committed): with live mode on, anyone holding it can spend capacity.
        print("   url    saved to .lab/state.json as appUrl")
        console(f"   url    {url}")

        step("Check it answers")
        note("The app scales to zero, so the first request after a quiet spell takes a few seconds.")
        deadline = time.time() + 300
        status, body = 0, ""
        while time.time() < deadline:
            status, body = get(f"{url}/api/health")
            if status == 200:
                break
            time.sleep(10)
        print(f"   GET /api/health    -> {status} {body[:60]}")
        if status != 200:
            raise SystemExit("The app did not become healthy. Check the revision's logs: "
                             f"az containerapp logs show -g {rg} -n ca-fiqgraph-explorer")
        status, body = get(f"{url}/api/manifest")
        info = json.loads(body) if status == 200 else {}
        print(f"   GET /api/manifest  -> {status}: {len(info.get('artifacts', []))} artifacts, "
              f"{len(info.get('logs', []))} run logs, live={info.get('live')}")
        if live == "1":
            note("Role assignments can take a few minutes to apply, so a 502 here usually clears on its own.")
            gql = "MATCH (p:Person)-[r:`worksFor`]->(o:Organization) RETURN p.name AS person LIMIT 3"
            status, body = 0, ""
            for _ in range(12):
                status, body = get(f"{url}/api/live/gql", {"gql": gql})
                if status == 200:
                    break
                time.sleep(15)
            rows = len(json.loads(body).get("value", [])) if status == 200 else 0
            print(f"   POST /api/live/gql -> {status}" + (f": {rows} rows" if status == 200 else f" {body[:200]}"))

        console(f"\nOpen {url}")


if __name__ == "__main__":
    main()
