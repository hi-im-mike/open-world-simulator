# Millbrook Atlas: Azure Blob saves

For [private Cloudflare hosting](cloudflare/README.md), Azure Blob Storage is
the only durable store. The container can be replaced without mounting a disk.
There's no S3, R2 or local save fallback. The regular Windows launcher and
`compose.yaml` remain offline and separate. No automatic upload.

## Initialize once

1. Create a standard general-purpose v2 account with **Hot LRS**, HTTPS required,
   anonymous access disabled, and a dedicated private container per environment.
   The Azure HTTPS endpoint must be reachable from Cloudflare Containers.
   Leave hierarchical namespace off. Enable soft delete and retain a separate
   backup before upgrades. Do not apply automatic expiry to `v1/`.
2. Issue a time-limited, HTTPS-only **container** SAS, preferably a
   [user delegation SAS](https://learn.microsoft.com/azure/storage/blobs/storage-blob-user-delegation-sas-create-cli).
   Use read/create/write (`rcw`; write covers append). No list or delete required.
   Schedule rotation before expiry; user delegation keys last at most seven days.
   Never put the SAS in a URL shared with a browser, a Docker build, a tracked
   file or a command line. Anyone with it can read or change the entire save.
3. From the repository root in Bash with Python 3.11+ including SQLite
   serialization support, set the URL **without** query parameters. Supply the
   SAS query string separately using a secret manager or the hidden prompt:

   ```bash
   export OWS_STORAGE=azure
   export OWS_AZURE_CONTAINER_URL=https://ACCOUNT.blob.core.windows.net/CONTAINER
   read -rs -p 'Container SAS: ' OWS_AZURE_SAS; echo
   export OWS_AZURE_SAS
   ```

   Choose **one** initialization command:

   ```bash
   python3 -m simulator init-azure
   # OR import a trusted, stopped simulator's SQLite save, including all worlds:
   python3 -m simulator init-azure --from-db /absolute/path/to/worlds.sqlite3
   ```

   Import opens the source read-only. Meshes are regenerated from saved designs
   when the village starts. Initialization never replaces an existing checkpoint.
   If a request times out, check with `show` before trying again.

4. For the Cloudflare Foundry profile only, [initialize the private spend
   meter](#foundry-spending-controls) before starting paid decisions.
   Verify and [configure the Worker and Access](cloudflare/README.md#opt-in):

   ```bash
   python3 -m simulator show --world millbrook-atlas --agent juniper
   unset OWS_AZURE_SAS OWS_AZURE_CONTAINER_URL OWS_STORAGE
   ```

   The Worker supplies the Azure settings to the container at startup.
   The Cloudflare profile uses paid Microsoft Foundry decisions; the standalone
   Azure Compose staging profile uses deterministic rules (`OWS_MODEL=off`).
   `show` and `watch --world millbrook-atlas` restore read-only projections;
   the live viewer's built-in story replay is still a separate sample.

## Staging or moving the clock home

With the same environment variables, use **a separate test container** to
exercise restart recovery before deploying. `compose.azure.yaml` is standalone,
with a read-only root filesystem, disposable `/tmp`, and just the viewer on
loopback. It does not inherit the normal Compose save volume.

```bash
docker compose -f compose.azure.yaml up --build -d
# Visit http://127.0.0.1:8081/live/status and note the turn, then recreate:
docker compose -f compose.azure.yaml up -d --force-recreate
# Verify the turn did not regress, then stop this staging clock:
docker compose -f compose.azure.yaml down
```

Run **one writer** per container. To move to a home host later, disable the
Worker route and cron, confirm the cloud instance has stopped, then start the
same release against the same Azure save. Keep the viewer private. If using
a Tunnel later, enforce Access and configure `OWS_PUBLIC_ORIGIN` for the
exact HTTPS host before enabling remote controls. Never publish port 8084.

## Recovery and limits

- SQLite runs in memory. Before a turn returns, its command and receipt are
  appended to `v1/events/<id>.jsonl` with the current ETag and byte offset.
  An ambiguous or conflicting write stops the writer. Check the storage account,
  SAS expiry and competing instances, reopen, then verify the turn and event
  before repeating any manual intervention. Restart does not restore UI pause
  preferences, in-flight model work or elapsed wall-clock time.
- Every 512 events (or earlier near 16 MiB) the next write first seals the log
  and conditionally replaces `v1/checkpoint.gz`. The checkpoint contains the
  active log name and compressed SQLite image, including complete event history.
  A crash during rotation leaves either the previous sealed log or the new
  checkpoint recoverable. Old logs are retained. Do not edit blobs by hand or
  restore a checkpoint alone: back up the entire container with the writer
  stopped, and test restoration into a separate container.
- On startup two reads recover the checkpoint and active log. The engine
  reapplies and verifies subsequent receipts. A missing or incompatible save
  stops startup. Revert to the matching simulator version if replay fails.
  The uncompressed database is capped at 96 MiB and an event at 256 KiB;
  monitor growth and archive or migrate before the limit. This profile is
  for one small world, not an indefinitely growing high-rate simulation.
- GLBs are cached under `v1/meshes/<design-hash>.glb`. The ephemeral scratch
  directory is for Sculta and fast viewer reads. If a mesh is unavailable,
  the viewer can still draw its parts from the saved design.

## Budget

Illustrative USD retail rates, not a billing cap. For 730 hours/month and
otherwise unused allowances:

| Item | Estimate |
| --- | ---: |
| Workers Paid | $5/month |
| One always-on `basic` container: 1 GiB memory + 4 GB disk | $6.35 + $0.69/month |
| Active CPU beyond 375 included vCPU-minutes | $0.000020/vCPU-second |
| Azure East US Hot LRS | $0.0208/GB-month, $0.05/10k writes, $0.004/10k reads |

That's about **$12/month before variable usage**. A 1,243-turn run uses
about 1,300 writes including checkpoints and a few dozen meshes (under one
cent in write operations). At one accepted turn every five seconds nonstop,
525,600 appends would cost about $2.63 in writes alone, before checkpoints
and any capacity upgrades. A settled world stops writing turns, but the
five-minute keepalive still incurs hosting costs. Remove the cron for
on-demand operation. Budget separately for Worker and Durable Object usage,
egress, logs, backups, other account usage and [Foundry inference](https://azure.microsoft.com/pricing/details/cognitive-services/openai-service/).
The live Cloudflare profile sends one request for a choice between alternatives
(up to 400 completion tokens) or a creative design or supply notice (up to 900).
For the GPT-5.4 nano Global Standard deployment, estimate inference USD from
Azure Monitor's `ProcessedPromptTokens` × $0.20 and `GeneratedTokens` × $1.25,
divided by one million (uncached retail rates; verify against the current
[Azure retail API](https://prices.azure.com/api/retail/prices?$filter=contains(meterName,%20%275.4%20nano%27))).
Use the whole time range, including partial hours. These metrics can lag;
use Cost Management for posted charges. Actual token usage depends on menus,
explorer activity, clock speed and manual controls.

### Foundry spending controls

Two independent controls apply to the deployed Atlas:

- Azure Cost Management budget `atlas-foundry-monthly`: USD 100 monthly,
  filtered by ResourceId to the dedicated Foundry account. Enabled actual-cost
  emails at **≥50%** and **≥75%** go to the owner. These are billing alerts,
  not an Azure spending cap; delivery depends on Azure posting and evaluating
  charges. Provision this separately if moving to a different resource.
- The Worker passes `OWS_FOUNDRY_BUDGET_USD=100` to the simulator. Before each
  Atlas village call, a conditional write reserves 16,384 prompt tokens and the full
  completion allowance at the above rates. Reported token usage replaces the
  reservation, including invalid decisions; uncertain usage stays reserved.
  If the next call doesn't fit or the meter cannot be read or updated, the
  world continues with rules. A new Azure calendar month opens a fresh allowance
  on the next request. This meter covers Atlas and its Minecraft adapter, not other clients,
  tax, storage or hosting. Check model and rates before switching deployments.

With the storage environment from initialization, create `v1/foundry-budget.json`
**once**, before enabling inference. Use zero only for a new account with no
usage this month. For an existing account, substitute the month's prompt and
completion totals from Azure Monitor (allow for reporting lag). This is a
create-only write; never reset the meter when restoring a world.

```bash
python3 -c 'from simulator import blob, budget; blob.configured().put(budget.KEY, budget.encode(budget.month(), budget.cost(0, 0)))'
```

`spent_nusd` is the running estimate in billionths of USD, including outstanding
reservations. A paid village decision adds one Blob read and up to two writes. Offline
profiles don't need the meter; the public viewer never receives its contents.

The [Minecraft adapter](minecraft/README.md) checks both this meter and its
own $7 meter before every call. To limit writes, it prepays up to one cent at
a time on **both** ledgers with conditional writes. Only the live writer can
spend the credit. It sets aside each call's full worst case and reuses only
the confirmed unused portion in the same month. A restart discards leftover
credit; partial writes and uncertain calls stay charged. Never restore credit
from a save or reset either meter. Use Azure Monitor for actual token usage.

Rates: [Cloudflare Containers](https://developers.cloudflare.com/containers/platform/pricing/),
[Azure Blob pricing](https://azure.microsoft.com/pricing/details/storage/blobs/),
[Azure retail API](https://prices.azure.com/api/retail/prices?$filter=serviceName%20eq%20%27Storage%27%20and%20armRegionName%20eq%20%27eastus%27%20and%20skuName%20eq%20%27Hot%20LRS%27%20and%20productName%20eq%20%27General%20Block%20Blob%20v2%27).
