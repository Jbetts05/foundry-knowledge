# Blob Storage networking for the graph lab

The transcripts live in a storage account that **no network can reach except two callers**:
the lab's Azure AI Search service and a one-shot upload container inside the lab VNet. Storage
keys and anonymous access are off, so both callers also need an Entra identity with a Blob role.

| Caller | Route to Blob | Identity and purpose |
| --- | --- | --- |
| One-shot Azure Container Instance (`scripts/03_upload_corpus.py`) | Lab VNet → private DNS → Blob private endpoint | User-assigned identity, **Storage Blob Data Contributor** on `earnings-calls` only. Fetches the public sample from GitHub using outbound NAT, checks the manifest, sets `fiscal_year` and `call_id` custom metadata, then verifies each stored transcript's SHA-256 and metadata. |
| Search managed ingestion (knowledge sources, entity graph) | Blob public endpoint; the firewall admits only this Search service | Search system identity, **Storage Blob Data Reader** on the storage account. Knowledge sources omit `networkAccessMode` (the default, public mode). |

Storage settings: public network access **Enabled**, firewall default **Deny**, bypass **None**,
no IP or VNet rules, and one **resource instance rule** for the lab Search service.
"Enabled" only switches the public endpoint on; the firewall still rejects every other caller.

## Why not keep the public endpoint disabled?

The entity graph is built by Search's *managed* ingestion of a Blob knowledge source.
With Blob public access **Disabled**, managed ingestion has to run in private mode
(`networkAccessMode: "private"`), which needs Search **S2, S3, L1 or L2**. Basic, S1,
Serverless and S3 HD are not supported. Those tiers are often unavailable on trial and internal
subscriptions (the lab's had zero quota in every region), so the lab runs on **Basic** and uses
the public endpoint with the Search-only firewall rule instead. A topic graph alone would not need
this; it works from an existing index.

## If an organisation policy turns the public endpoint off

Many organisations assign a governance initiative with a **Modify** rule that rewrites
`publicNetworkAccess` to `Disabled` on every storage create or update. If yours does,
`scripts/01_provision.py --apply` handles it:

1. Deploys `infra/lab.bicep`, which asks for the Search-only configuration above.
2. If the endpoint was switched off, it finds the responsible assignment and rule in the storage
   account's compliance records (`az policy state list --resource <storage-id> --filter
   "policyDefinitionAction eq 'modify'"`), then creates a **Waiver** named
   `fiq-lab-storage-public-network` scoped to **this storage account only**, for that one rule,
   expiring after 90 days (`--exemption-days`). Every other policy still applies.
3. Switches the endpoint back on and fails unless public access, `Deny` and bypass `None` all hold.

Compliance records appear after Azure Policy first scans the new account, which can take up to
30 minutes. If step 01 stops with "No compliance record names the policy yet", wait and re-run it,
or name the policy yourself with `--policy-assignment` and `--policy-reference` (or the
`LAB_POLICY_ASSIGNMENT` and `LAB_POLICY_REFERENCE` environment variables). `--no-waiver` never
creates one.

Creating an exemption needs `Microsoft.Authorization/policyExemptions/write` on the storage
account **and** the `exempt/Action` permission on the policy assignment, which usually means Owner
at the scope where the policy is assigned. Your organisation may forbid waivers; if so, you need a
Search tier that supports private managed ingestion (S2 or above, see above). When the waiver
expires, the next storage update reverts to Disabled and graph ingestion stops; re-run step 01 to
renew it.

## Run it

1. `python scripts/01_provision.py` shows the plan; `python scripts/01_provision.py --apply`
   deploys it and applies the waiver if needed.
2. `python scripts/02_fetch_corpus.py` downloads a verified local copy for inspection.
   `python scripts/03_upload_corpus.py` submits the one-shot container through the Azure
   management plane. It uses the same manifest, rejects non-private DNS, skips unchanged blobs,
   saves the container log in `runs/03_upload_corpus.log`, and removes the container afterwards.
   No workstation credentials enter the VNet.
3. `python scripts/verify_ingestion.py` creates a temporary managed Blob knowledge source over
   the whole container and checks that every transcript was processed with no failures and that
   real chunks are searchable. It then deletes everything it created. This is a networking
   and permissions check, not graph extraction or a retrieval benchmark.

## Laptop access

An authenticated Blob request from a workstation should get **HTTP 403 AuthorizationFailure**
(a network block, not missing RBAC). Do not add your IP address to open it: on machines running
**Global Secure Access**, Azure traffic leaves through a different egress IP, so an IP rule for
your visible address does not match. Use the upload container and `verify_ingestion.py` instead.

The upload container is ephemeral. The Search service, private endpoint, private DNS, NAT gateway
and outbound IP persist and incur charges while idle.

References: [Blob knowledge-source prerequisites](https://learn.microsoft.com/azure/search/agentic-knowledge-source-how-to-blob#prerequisites),
[Search shared private link support matrix](https://learn.microsoft.com/azure/search/search-indexer-howto-access-private#supported-search-tiers-and-configurations),
[Storage resource instance rules](https://learn.microsoft.com/azure/storage/common/storage-network-security),
[Azure Policy exemptions](https://learn.microsoft.com/azure/governance/policy/concepts/exemption-structure),
[Blob private endpoints and DNS](https://learn.microsoft.com/azure/storage/common/storage-private-endpoints).
