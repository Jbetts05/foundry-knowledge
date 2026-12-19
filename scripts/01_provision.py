"""Step 01: provision the Azure resources for the lab.

Run it twice: first without flags to see the plan (nothing is created), then with --apply.

    python scripts/01_provision.py                       # show the plan
    python scripts/01_provision.py --apply               # create it (idempotent: safe to re-run)

Creates one resource group containing: Azure AI Search (Basic, with the semantic ranker), a Storage
account (blob soft delete on, versioning off), and a Foundry resource with a gpt-5.6-luna chat
deployment and a text-embedding-3-large deployment. Role assignments let the Search service read the
blobs and call the models, and let you run the other scripts. No keys anywhere.

It also creates a small VNet with a Blob private endpoint, private DNS and a NAT gateway, used only
by step 03's one-shot upload container (infra/private-upload.bicep).

Storage keeps its firewall closed to every network except this Search service. If an organisation
policy switches the public endpoint off, the script finds that policy, adds a waiver for this storage
account only, and switches it back on (see docs/storage-network.md).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lab import state  # noqa: E402
from lab.runlog import console, note, run, step  # noqa: E402

AZ = shutil.which("az") or "az"
BICEP = state.ROOT / "infra" / "lab.bicep"
EXEMPTION = "fiq-lab-storage-public-network"


def az(*args: str) -> str:
    result = subprocess.run([AZ, *args], capture_output=True, text=True)
    if result.returncode:
        raise SystemExit(f"az {' '.join(args[:3])} failed:\n{result.stderr.strip()}")
    return result.stdout.strip()


def storage_network(rg: str, name: str) -> dict:
    return json.loads(az("storage", "account", "show", "-g", rg, "-n", name, "--query",
                         "{publicNetworkAccess:publicNetworkAccess, defaultAction:networkRuleSet.defaultAction,"
                         " bypass:networkRuleSet.bypass, allowed:networkRuleSet.resourceAccessRules[].resourceId}",
                         "-o", "json"))


def exemption_expiry(storage_id: str) -> str | None:
    result = subprocess.run([AZ, "policy", "exemption", "show", "--name", EXEMPTION, "--scope", storage_id,
                             "--query", "expiresOn", "-o", "tsv"], capture_output=True, text=True)
    return (result.stdout.strip() or "never") if result.returncode == 0 else None


def find_policy(storage_id: str) -> tuple[str, str] | None:
    """Find the Modify policy that rewrites publicNetworkAccess on this account, from its compliance records.

    Records appear after Azure Policy's first scan of a new resource, which can take up to 30 minutes.
    """
    states = json.loads(az("policy", "state", "list", "--resource", storage_id, "--filter",
                           "policyDefinitionAction eq 'modify'", "-o", "json"))
    for item in states:
        name = f"{item.get('policyDefinitionName', '')} {item.get('policyDefinitionReferenceId', '')}".lower()
        if "publicnetwork" in name:
            reference = item.get("policyDefinitionReferenceId") or ""
            if reference and item.get("policySetDefinitionId"):
                # Compliance records lower-case the reference ID; use the initiative's own spelling.
                ids = json.loads(az("rest", "--method", "get", "--url",
                                    f"https://management.azure.com{item['policySetDefinitionId']}?api-version=2023-04-01",
                                    "--query", "properties.policyDefinitions[].policyDefinitionReferenceId", "-o", "json"))
                reference = next((r for r in ids if r.lower() == reference.lower()), reference)
            return item["policyAssignmentId"], reference
    return None


def open_storage_to_search(rg: str, storage_id: str, storage_name: str, search_name: str,
                           args: argparse.Namespace) -> None:
    """Keep the Search-only public endpoint on, adding a storage-scoped policy waiver if a policy turned it off."""
    current = storage_network(rg, storage_name)
    if current["publicNetworkAccess"] == "Enabled":
        expiry = exemption_expiry(storage_id)
        print(f"   Public endpoint held as Enabled. Waiver {EXEMPTION}: "
              + (f"present, expires {expiry}" if expiry else "none (no policy forced it off)"))
    else:
        note("A policy set publicNetworkAccess to Disabled. Managed graph ingestion on Basic needs it Enabled.")
        if args.no_waiver:
            raise SystemExit("Storage public access was forced off and --no-waiver is set. See docs/storage-network.md.")
        found = ((args.policy_assignment, args.policy_reference) if args.policy_assignment
                 else find_policy(storage_id))
        if not found:
            raise SystemExit("No compliance record names the policy yet (the first scan can take 30 minutes). "
                             "Re-run later, or pass --policy-assignment and --policy-reference. "
                             "See docs/storage-network.md.")
        assignment, reference = found
        print(f"   Policy: assignment {assignment.rsplit('/', 1)[-1]}, rule {reference or '(whole policy)'}")
        expires = (datetime.now(timezone.utc) + timedelta(days=args.exemption_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        extra = ["--policy-definition-reference-ids", reference] if reference else []
        az("policy", "exemption", "create", "--name", EXEMPTION, "--scope", storage_id,
           "--display-name", "Foundry IQ graph lab: allow Search-only public endpoint",
           "--description", "Firewall Deny, bypass None, Entra only; only the lab Search service is admitted.",
           "--exemption-category", "Waiver", "--policy-assignment", assignment, *extra,
           "--expires-on", expires, "-o", "none")
        print(f"   Waiver {EXEMPTION} on this storage account only, expires {expires}")
        az("storage", "account", "update", "-g", rg, "-n", storage_name, "--public-network-access", "Enabled",
           "--default-action", "Deny", "--bypass", "None", "-o", "none")
        current = storage_network(rg, storage_name)
    for key, value in current.items():
        print(f"   {key:20} {value}")
    admitted = [rid.rsplit("/", 1)[-1] for rid in current["allowed"] or []]
    if (current["publicNetworkAccess"] != "Enabled" or current["defaultAction"] != "Deny"
            or current["bypass"] != "None" or admitted != [search_name]):
        raise SystemExit("Storage network settings did not hold. See docs/storage-network.md.")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--apply", action="store_true", help="actually create the resources")
    p.add_argument("--subscription", help="subscription id (default: current az subscription)")
    p.add_argument("--location", default="swedencentral")
    p.add_argument("--resource-group", default="rg-foundry-iq-graph-lab")
    p.add_argument("--policy-assignment", default=os.environ.get("LAB_POLICY_ASSIGNMENT", ""),
                   help="policy assignment ID to waive (default: discovered from the storage account's compliance records)")
    p.add_argument("--policy-reference", default=os.environ.get("LAB_POLICY_REFERENCE", ""),
                   help="policy definition reference ID inside that initiative")
    p.add_argument("--no-waiver", action="store_true", help="never create a policy waiver")
    p.add_argument("--exemption-days", type=int, default=90)
    args = p.parse_args()

    with run("01_provision", "Provision Search + Storage + Foundry models"):
        step("Who and where")
        if args.subscription:
            az("account", "set", "--subscription", args.subscription)
        account = json.loads(az("account", "show", "-o", "json"))
        principal_id = az("ad", "signed-in-user", "show", "--query", "id", "-o", "tsv")
        suffix = hashlib.sha1(f"{account['id']}/{args.resource_group}".encode()).hexdigest()[:6]
        console(f"   subscription : {account['name']} ({account['id']})")
        console(f"   signed in as : {account['user']['name']}")
        print("   (subscription and account shown on screen only, not saved to this log)")
        print(f"   region       : {args.location}")
        print(f"   resource group: {args.resource_group}   name suffix: {suffix}")

        step("Plan")
        for line in (
            f"Azure AI Search     srch-fiqgraph-{suffix}   Basic (one unit), semantic ranker, Entra-only",
            f"Storage account     stfiqgraph{suffix}       soft delete ON, versioning OFF (graph requirement)",
            "Blob networking     Firewall denies all networks; admits only the lab Search service (Entra only)",
            "Policy waiver       Only if a policy forces Blob public access off: this account, "
            f"{args.exemption_days} days",
            "Private upload      One-shot container, outbound-only NAT, Blob endpoint and private DNS",
            f"Foundry resource    ai-fiqgraph-{suffix}     gpt-5.6-luna (GlobalStandard) + text-embedding-3-large (Standard)",
            "Role assignments    Search -> blobs (reader), Search -> models (OpenAI user), you -> all of the above",
        ):
            print(f"   + {line}")
        note("Search bills continuously. The private endpoint, NAT gateway, public egress IP and model usage also incur charges.")

        if not args.apply:
            print("\nNothing created. Re-run with --apply to provision.")
            return

        step("Create resource group")
        az("group", "create", "--name", args.resource_group, "--location", args.location,
           "--tags", "purpose=foundry-iq-graph-lab", "-o", "none")

        step("Deploy infra/lab.bicep (takes a few minutes)")
        out = az("deployment", "group", "create", "--resource-group", args.resource_group,
                 "--name", "foundry-iq-graph-lab", "--template-file", str(BICEP),
                 "--parameters", f"suffix={suffix}", f"principalId={principal_id}",
                 "--query", "properties.outputs", "-o", "json")
        outputs = {k: v["value"] for k, v in json.loads(out).items()}
        state.update(subscriptionId=account["id"], resourceGroup=args.resource_group,
                     location=args.location, **outputs)
        for key, value in outputs.items():
            print(f"   {key:22} {value}")
        note("Saved to .lab/state.json.")

        step("Open Blob Storage to the lab Search service only")
        open_storage_to_search(args.resource_group, outputs["storageId"], outputs["storageName"],
                               outputs["searchName"], args)


if __name__ == "__main__":
    main()
